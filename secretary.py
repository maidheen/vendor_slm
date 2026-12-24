"""Vendor SLM - the "Personal Secretary".

A small local language model (via Ollama) that answers questions about vendor
data. Pipeline per question:
  1. model writes ONE read-only SELECT (or says the question is out of scope)
  2. the SQL is validated (SELECT only, vendor tables only) and run with a
     read-only DB account that physically cannot see anything else
  3. the model turns the rows into a short, professional answer
"""
from __future__ import annotations

import datetime as dt
import decimal
import re

import pymysql
import requests

import config as C
import intents
import language as L
import qa_handlers as H
import nicknames
import hr_editor
import offer_editor
from menu_editor import ADDED_BEFORE_RE, EDIT_RE, NOT_MENU_RE, PLAIN_ADD_RE, REMOVE_RE, MenuEditor, looks_like_menu_change

NAME = "Personal Secretary"
REFUSAL = L.MSG["refusal_secretary"][L.EN]
GREETING = L.MSG["greeting_secretary"][L.EN]

DOMAIN_NOTES = """Notes:
- vendors.id is the vendor id; every other table links with vendor_id.
- vendors.status is 'verified' or 'unverified'.
- amount_paise columns are in paise: divide by 100 for rupees (INR).
- payment_plans holds the plan catalogue; vendor_onboarding_payment_status holds each vendor's purchased plan,
  its limits and usage (payment_status 'yes' = paid, expired_at = expiry).
- hiring_posts = job posts; applicants = candidates (employee_id -> employees.id, which has the name);
  employment_progress tracks the hiring steps; staff = employees working for a vendor.
- attendance.staff_id -> staff.id; staff.employee_id -> employees.id.
- bills.total_price is in rupees; bills.products is JSON.
- menu_items.menu_category_id -> menu_categories.id.
- vendor_reviews.rating is 1-5. feed_post_metrics.post_id -> posts.id.
- Today's date: {today}.

Examples:
Q: How many vendors are there and how many are verified?
```sql
SELECT COUNT(*) AS total_vendors, SUM(status = 'verified') AS verified_vendors FROM vendors
```
Q: Total revenue from paid subscriptions?
```sql
SELECT SUM(amount_paise)/100 AS revenue_rupees, COUNT(*) AS payments FROM vendor_subscription_payment_history WHERE status = 'paid'
```
Q: Which vendors' plans expire in the next 7 days?
```sql
SELECT v.business_name, s.expired_at FROM vendor_onboarding_payment_status s JOIN vendors v ON v.id = s.vendor_id
WHERE s.payment_status = 'yes' AND s.expired_at BETWEEN NOW() AND NOW() + INTERVAL 7 DAY ORDER BY s.expired_at LIMIT 50
```
Q: Average rating of Tawfeeq food Stall?
```sql
SELECT v.business_name, ROUND(AVG(r.rating),2) AS avg_rating, COUNT(*) AS reviews FROM vendor_reviews r JOIN vendors v ON v.id = r.vendor_id
WHERE v.business_name LIKE '%Tawfeeq%' GROUP BY v.id LIMIT 50
```"""

VENDOR_EXAMPLES = """Examples (every table already holds ONLY this vendor's data - never filter by vendor or business name):
Q: How many menu items do I have?
```sql
SELECT COUNT(*) AS menu_items FROM menu_items
```
Q: List my dishes / what items do I have?
```sql
SELECT product_name, price FROM menu_items ORDER BY menu_category_id, sort_order, id LIMIT 50
```
Q: Top 5 costliest dishes?
```sql
SELECT product_name, price FROM menu_items ORDER BY price DESC LIMIT 5
```
Q: Which dishes are out of stock?
```sql
SELECT product_name, price FROM menu_items WHERE is_available = 0 LIMIT 50
```
Q: How many dishes in each category?
```sql
SELECT c.category_name, COUNT(m.id) AS dishes FROM menu_categories c LEFT JOIN menu_items m ON m.menu_category_id = c.id GROUP BY c.id, c.category_name LIMIT 50
```
Q: What are my staff names?
```sql
SELECT COALESCE(e.name, s.role) AS name, s.role, s.staff_type, s.salary_type, s.salary_amount FROM staff s LEFT JOIN employees e ON e.id = s.employee_id LIMIT 50
```
Q: Who came to work today?
```sql
SELECT COALESCE(e.name, s.role) AS name, a.check_in, a.check_out, a.is_leave FROM attendance a JOIN staff s ON s.id = a.staff_id LEFT JOIN employees e ON e.id = s.employee_id WHERE a.attendance_date = CURDATE() LIMIT 50
```
Q: What are my total sales? (no time mentioned = all time, NO date filter)
```sql
SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills WHERE payment_status IN ('paid', 'success')
```
Q: What were my sales today?
```sql
SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills WHERE payment_status IN ('paid', 'success') AND DATE(created_at) = CURDATE()
```
Q: What were my total sales this month?
```sql
SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills WHERE payment_status IN ('paid', 'success') AND created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')
```
Q: Daily sales for the last 7 days?
```sql
SELECT DATE(created_at) AS day, COUNT(*) AS bills, SUM(total_price) AS total_sales FROM bills WHERE payment_status IN ('paid', 'success') AND created_at >= CURDATE() - INTERVAL 6 DAY GROUP BY DATE(created_at) ORDER BY day LIMIT 50
```
Q: What is my average rating? / How many reviews?
```sql
SELECT ROUND(AVG(rating), 2) AS avg_rating, COUNT(*) AS reviews FROM vendor_reviews WHERE is_hidden = 0
```
Q: Show my latest reviews
```sql
SELECT rating, comment, created_at FROM vendor_reviews WHERE is_hidden = 0 ORDER BY created_at DESC LIMIT 10
```
Q: What jobs have I posted?
```sql
SELECT job_role, salary, vacancies, job_type, is_jobavailable FROM hiring_posts ORDER BY created_at DESC LIMIT 50
```
Q: Who applied for my jobs?
```sql
SELECT e.name, h.job_role, a.selection_status, a.created_at FROM applicants a JOIN hiring_posts h ON h.id = a.hiring_post_id LEFT JOIN employees e ON e.id = a.employee_id ORDER BY a.created_at DESC LIMIT 50
```
Q: What is my subscription plan and when does it expire?
```sql
SELECT p.plan_name, s.payment_status, s.started_at, s.expired_at, s.poster_posts_used, s.poster_posts_limit, s.job_posts_used, s.job_post_limit FROM vendor_onboarding_payment_status s JOIN payment_plans p ON p.id = s.plan_id ORDER BY s.id DESC LIMIT 1
```
Q: What offers are active?
```sql
SELECT offer_type, offer_value, validity_from, validity_to FROM offers WHERE validity_to >= UTC_TIMESTAMP() OR validity_to IS NULL LIMIT 50
```
Q: How many followers and profile visits do I have?
```sql
SELECT (SELECT COUNT(*) FROM follows) AS followers, (SELECT COUNT(*) FROM vendor_profile_visits) AS profile_visits
```"""

# Role-specific few-shot examples (Tanglish + English -> SQL) for the model fallback. Each uses ONLY that
# role's tables, and every query here is checked against the database by tests/test_edge_cases.py.
PAID = "payment_status IN ('paid', 'success')"
ROLE_SQL_EXAMPLES = {
    "secretary": [
        ("menu la evlo dishes irukku", "SELECT COUNT(*) AS menu_items FROM menu_items"),
        ("veg items enna enna", "SELECT product_name, price FROM menu_items WHERE product_name LIKE '%veg%' LIMIT 50"),
        ("500 rupees ku mela irukura dishes", "SELECT product_name, price FROM menu_items WHERE price > 500 "
                                              "ORDER BY price DESC LIMIT 50"),
        ("100 ku keela evlo dishes (how many dishes under 100)", "SELECT COUNT(*) AS menu_items FROM menu_items "
                                                                 "WHERE price < 100"),
        ("stock illatha items kaattu", "SELECT product_name, price FROM menu_items WHERE is_available = 0 LIMIT 50"),
        ("bestseller dishes enna", "SELECT product_name, price FROM menu_items WHERE is_bestseller = 1 LIMIT 50"),
        ("Biryani category la evlo items", "SELECT COUNT(m.id) AS menu_items FROM menu_items m JOIN menu_categories c "
                                           "ON c.id = m.menu_category_id WHERE c.category_name LIKE '%Biryani%'"),
        ("video posts evlo", "SELECT COUNT(*) AS posts FROM posts WHERE post_type = 'video'"),
    ],
    "hr": [
        ("staff evlo peru", "SELECT COUNT(*) AS staff FROM staff"),
        ("manager role la yaaru irukkanga", "SELECT COALESCE(e.name, s.role) AS name, s.role FROM staff s "
                                            "LEFT JOIN employees e ON e.id = s.employee_id WHERE s.role LIKE '%manager%' LIMIT 50"),
        ("ziddu staff evlo per", "SELECT COUNT(*) AS staff FROM staff WHERE staff_type = 'ziddu'"),
        ("indha maasam yaaru adhigama leave eduthanga", "SELECT COALESCE(e.name, s.role) AS name, SUM(a.is_leave = 1) AS "
                                                         "leave_days FROM attendance a JOIN staff s ON s.id = a.staff_id LEFT JOIN "
                                                         "employees e ON e.id = s.employee_id WHERE a.attendance_date >= "
                                                         "DATE_FORMAT(CURDATE(), '%Y-%m-01') GROUP BY a.staff_id ORDER BY "
                                                         "leave_days DESC LIMIT 10"),
        ("Cook job ku evlo applicants", "SELECT COUNT(a.id) AS applicants FROM applicants a JOIN hiring_posts h "
                                        "ON h.id = a.hiring_post_id WHERE h.job_role LIKE '%cook%'"),
        ("rejected applicants yaaru", "SELECT e.name, h.job_role FROM applicants a JOIN hiring_posts h ON h.id = "
                                      "a.hiring_post_id LEFT JOIN employees e ON e.id = a.employee_id WHERE "
                                      "a.selection_status = 'rejected' LIMIT 50"),
        ("night shift jobs enna", "SELECT job_role, salary, vacancies FROM hiring_posts WHERE shift_timing = 'night' "
                                  "LIMIT 50"),
    ],
    "sales": [
        ("inniku evlo orders", f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills "
                               f"WHERE {PAID} AND DATE(created_at) = CURDATE()"),
        ("1000 ku mela bills evlo", f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills "
                                    f"WHERE {PAID} AND total_price > 1000"),
        ("nethu sales evlo", f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills "
                             f"WHERE {PAID} AND DATE(created_at) = CURDATE() - INTERVAL 1 DAY"),
        ("5 star reviews evlo", "SELECT COUNT(*) AS reviews FROM vendor_reviews WHERE rating = 5 AND is_hidden = 0"),
        ("online la evlo orders vandhuchu", f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales "
                                            f"FROM bills WHERE {PAID} AND order_source <> 'counter'"),
        ("counter la evlo orders", f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills "
                                   f"WHERE {PAID} AND order_source = 'counter'"),
        ("indha vaaram daily sales", f"SELECT DATE(created_at) AS day, COUNT(*) AS bills, SUM(total_price) AS total_sales "
                                     f"FROM bills WHERE {PAID} AND YEARWEEK(created_at, 1) = YEARWEEK(CURDATE(), 1) "
                                     f"GROUP BY DATE(created_at) ORDER BY day LIMIT 50"),
        ("evlo guests vandhanga", f"SELECT COALESCE(SUM(guests), 0) AS guests FROM bills WHERE {PAID}"),
    ],
    "accounting": [
        ("pending bills enna enna", "SELECT id AS bill_no, total_price, created_at FROM bills WHERE "
                                    "payment_status = 'pending' ORDER BY created_at DESC LIMIT 50"),
        ("pending amount evlo varanum", "SELECT COUNT(*) AS pending_bills, COALESCE(SUM(total_price), 0) AS "
                                        "pending_amount FROM bills WHERE payment_status = 'pending'"),
        ("monthly salary staff yaaru", "SELECT COALESCE(e.name, s.role) AS name, s.salary_amount FROM staff s "
                                       "LEFT JOIN employees e ON e.id = s.employee_id WHERE s.salary_type = 'monthly' LIMIT 50"),
        ("daily salary la evlo per", "SELECT COUNT(*) AS staff FROM staff WHERE salary_type = 'daily'"),
        ("UPI la evlo kaasu vandhuchu", f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM "
                                        f"bills WHERE {PAID} AND payment_method = 'UPI'"),
        ("cash bills evlo", f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills "
                            f"WHERE {PAID} AND payment_method = 'Cash'"),
        ("subscription ku evlo kattinom", "SELECT COALESCE(SUM(amount_paise), 0) / 100 AS amount FROM "
                                          "vendor_subscription_payment_history WHERE status = 'paid'"),
        ("staff ku kudutha salary payments", "SELECT purpose, amount_paise / 100 AS amount, status, period FROM "
                                             "vendor_payments ORDER BY created_at DESC LIMIT 50"),
    ],
    "admin": [
        ("namma kadai verified ah", "SELECT business_name, status FROM vendors"),
        ("evlo followers irukku", "SELECT COUNT(*) AS followers FROM follows"),
        ("indha maasam walk-ins evlo", "SELECT COUNT(*) AS walkins FROM walkin WHERE created_at >= "
                                       "DATE_FORMAT(CURDATE(), '%Y-%m-01')"),
        ("evlo per direction kettanga", "SELECT COUNT(*) AS directions FROM get_direction"),
        ("shares evlo aachu", "SELECT COUNT(*) AS shares FROM shares"),
        ("plans enna enna irukku", "SELECT plan_name, amount, validity_days FROM payment_plans WHERE is_active = 1 "
                                   "ORDER BY sort_order LIMIT 50"),
        ("indha vaaram profile visits", "SELECT COUNT(*) AS profile_visits FROM vendor_profile_visits WHERE "
                                        "YEARWEEK(created_at, 1) = YEARWEEK(CURDATE(), 1)"),
    ],
}

# keyword -> tables, so the small model only sees what the question is about
TABLE_HINTS = [
    (r"menu|dish|item|food|price|cost|category|stock|available|bestseller|product", ["menu_items", "menu_categories", "menu_sub_categories"]),
    (r"staff|employee|worker|salary|attendance|present|absent|leave|came|work", ["staff", "employees", "attendance", "staff_salary_payments", "vendor_payments", "vendor_employee_payment_history"]),
    (r"sale|bill|revenue|order|income|earn|customer|guest|paid", ["bills", "vendor_reviews"]),
    (r"review|rating|feedback|star", ["vendor_reviews"]),
    (r"job|hiring|hire|applicant|candidate|interview|vacanc|call", ["hiring_posts", "applicants", "employees", "employment_progress", "calls"]),
    (r"plan|subscription|expire|renew|limit|package", ["vendor_onboarding_payment_status", "payment_plans", "vendor_subscription_payment_history"]),
    (r"offer|discount|deal", ["offers"]),
    (r"post|video|poster|view|impression|engagement|like|share", ["posts", "feed_post_metrics", "shares"]),
    (r"follow|visit|direction|walk", ["follows", "vendor_profile_visits", "get_direction", "walkin"]),
    (r"layoff|resign|quit", ["employee_layoff", "employee_resignation", "employees"]),
]

RELEVANCE_PROMPT = (
    "You are a strict filter for a vendor business assistant. Reply with exactly one word: YES or NO.\n"
    "YES if the message asks about vendor/shop/restaurant business data: vendors, owners, categories, "
    "subscription plans, payments, revenue, bills, sales, customers, menus, items, offers, posts, views, "
    "followers, reviews, ratings, hiring, job posts, applicants, calls, staff, employees, salary, attendance, "
    "or a follow-up about such data.\n"
    "NO for anything else: general knowledge, poems, jokes, coding, news, sports, personal advice, chit-chat.")

GREETING_RE = re.compile(r"^\s*(?:(?:hi|hello|hey|hai|vanakkam|good (morning|afternoon|evening)|who are you)\b|"
                         r"வணக்கம்|நீங்கள் யார்)[\s\W]*", re.I)
# handlers that only answer when the question names a staff member / dish / category
NAME_HANDLERS = {"staff_person", "dish_price", "category_dishes", "dish_exists", "dish_description", "job_applicants", "joined"}

# ---- bare casual follow-ups ----
WHO_RE = re.compile(r"\s*((unga|un|ungaloda|your)\s+(peru|peyar|per|name)\s*(enna|sollu)?|what('?s| is)\s+your\s+name|who\s+are\s+you|"
                    r"(nee|neenga|ni)\s+(yaaru|yaru|yaar)|(உங்க(ள்)?|உன்|உன்னுடைய|உங்களுடைய|உனக்கு)\s+(பெயர்|பேரு|பேர்)\s*(என்ன)?|நீங்க(ள்)?\s+யார்|நீ\s+யார்|(onoda|onnoda|unoda|unnoda|undya|undaya|ungaloda|unakku|onakku|unakuu|onukuu)\s+(peru|peyar|per|name)\s*(enna|ena|sollu)?|(unakku|onakku|unaku)\s+enna\s+(peru|peyar|per|name)|(nee|ni|neenga)\s+(yaar|yaru|yaaru)\s*(da|di|nga|pa)?)\s*[?.!]*\s*", re.I)
# "can i fix you a name", "unakku peru vekkalaama": the tab names stay fixed
NAME_CHANGE_RE = re.compile(r"\b(fix|give|change|set|keep|put|call|rename|vekk\w*|vaikk\w*|maath\w*|maatt\w*)\b.*\b(name|peru|peyar)\b|"
                            r"\b(name|peru|peyar)\b.*\b(fix|give|change|set|keep|put|vekk\w*|vaikk\w*|maath\w*|maatt\w*)\b", re.I)
YOU_RE = re.compile(r"\b(you|your|u|unakku|unaku|unga|ungalukku|ungaluku|nee|neenga|un)\b|உனக்கு|உங்களுக்கு", re.I)
FU_MORE = re.compile(r"\s*(apram|appuram|aprom|aparam|apparam|then|next|vera\s+enna|veru\s+enna|vera\s+edhavathu|"
                     r"innum\s+enna|what\s+else|anything\s+else|and\s+then|அப்புறம்|வேறு\s+என்ன|இன்னும்\s+என்ன)"
                     r"\s*(da|ma|nga|sir)?\s*[?.!]*\s*", re.I)
FU_THAT_ALL = re.compile(r"\s*(athu|adhu|ithu|idhu|avlo|ivlo|avvalavu)?\s*(mattum|mattumthaan|mattum\s*th?aa?na|"
                         r"dhaana|thaana|thana|dhana)\s*(thaana|thana|dhaana)?\s*[?.!]*\s*|\s*(is\s+that\s+all|that'?s\s+all|"
                         r"only\s+(this|that|these))\s*[?.!]*\s*|\s*(அவ்வளவு\s*தானா|அது\s*மட்டும்\s*தானா)\s*[?]*\s*", re.I)

# ---- count -> list follow-ups ----
FU_LIST = re.compile(r"\b(avanga|avangaloda|avangalukku|their|them|they|names?|peru|peyar|list|details?|"
                     r"yaa?r[u]?\s+(yaa?ru?|ellam|ellaam)|enna|edhu\s+edhu|ethu\s+ethu|which\s+ones?|who\s+are\s+they|"
                     r"which\s+(bills?|ones?|dishes|items?)|"
                     r"show\s+them|ellaarum|ellarum|kaattu|sollu)\b|அவர்க\S*|பெயர்\S*|பட்டியல்\S*|யார் யார்|"
                     r"எவை எவை|காட்டு\S*|விவர\S*", re.I)        # Tamil words with their endings (பெயர்கள்)
# only "list kaattu" / "list send pannu" / "full list": no topic named at all
BARE_LIST = re.compile(r"(?=.*(\blist\b|பட்டியல்))\s*((full|whole|motha|motham|the|me|please|pls|enakku|enaku|antha|andha|"
                       r"list|show|give|send|kaattu|sollu|sollunga|anuppu|anuppunga|kudu|kudunga|pannu|pannunga|venum|"
                       r"பட்டியல்\S*|காட்டு\S*|அனுப்பு\S*|சொல்லு\S*|முழு|எனக்கு)[\s?.!,]*)+", re.I)
FU_FILLER = re.compile(r"\b(full|whole|send|anuppu|anuppunga|enakku|enaku|enna|ennanu|what|are|is|the|all|me|pls|please|da|ah|um|nu|ellam|ellame|tell|show|give|"
                       r"athu|adhu|ithu|idhu|antha|andha|those|these|it|that|mattum|"
                       r"kudu|kudunga|sollunga|pannu|venum|those|these|who|yaaru|yaar|edhu|ethu|which|ones?|of)\b|"
                       r"[?.!,]|என்ன|யார்|எவை|கொடு|சொல்லு|வேண்டும்", re.I)
FU_COUNT_WORDS = re.compile(r"\b(how many|how much|evlo|evalo|evvalavu|ethana|ethanai|enthana|count|number of|"
                            r"total|peru|per|irukku|iruku|irukkanga|irukkura|irukka|sollu|sollunga|kaattu|enna|"
                            r"do i have|i have|do we have|are there|is there|there|ah|da|nu|um)\b|எத்தனை|எவ்வளவு|"
                            r"உள்ளனர்|உள்ளன|உள்ளது|இருக்கு|பேர்|மொத்த", re.I)

# ---- follow-up words ----
FU_REF = re.compile(r"\b(athula|adhula|athile|athil|ithula|idhula|ithil|in that|in those|in this list|from that|"
                    r"from those|from them|among them|among those|of them|out of them|that list|those)\b|அதில்|அவற்றில்|இதில்",
                    re.I)
FU_PERSON = re.compile(r"\b(avar|avaru|avaroda|avarudaiya|avarudya|avan|avanoda|aval|avaloda|his|her|him|he|she)\b|"
                       r"அவருடைய|அவர்|அவன்|அவள்", re.I)
FU_DISH = re.compile(r"\b(athu|adhu|athoda|adhoda|it|its|that dish|antha dish|this dish)\b|அதன்|அது", re.I)
FU_CONNECT = re.compile(r"^\s*(and|also|apram|appuram|aprom|innum|what about|how about|athe mathiri|same for|"
                        r"matrum)\b|^\s*(மற்றும்|அப்புறம்)", re.I)
FU_SORT_HI = re.compile(r"\b(costliest|expensive|highest|most|top|maximum|max|adhigam|athigam|periya|best)\b|அதிக", re.I)
FU_SORT_LO = re.compile(r"\b(cheapest|lowest|least|minimum|min|kammi|kammiya|kuraivu|chinna)\b|குறைந்த", re.I)
FU_STOP = {"athula", "adhula", "athile", "athil", "ithula", "idhula", "ithil", "that", "those", "this", "list",
           "from", "them", "among", "of", "out", "the", "which", "edhu", "ethu", "endha", "entha", "enna", "what",
           "evlo", "evalo", "how", "much", "many", "price", "vilai", "rate", "cost", "costliest", "expensive",
           "highest", "most", "top", "maximum", "max", "adhigam", "athigam", "cheapest", "lowest", "least", "minimum",
           "min", "kammi", "kammiya", "kuraivu", "irukku", "iruku", "sollu", "kaattu", "show", "tell", "me", "is",
           "are", "one", "dish", "dishes", "item", "items", "and", "only", "mattum", "best", "periya", "chinna",
           "yaaru", "who", "irukkanga", "count", "total", "number", "sold", "vithadhu", "vithathu"}
THANKS_RE = re.compile(r"\b(thanks?|thank\s*(you|u)|thankyou|thanku|thx|nandri|nanri|romba nandri)\b|நன்றி", re.I)
ACK_RE = re.compile(r"\s*(?:(?:ok|okay|okey|oke|okk|okkk|k|kk|fine|hmm+|got it|alright|cool|done|sari|seri|"
                    r"sariya|seringa|saringa|purinjuthu|purinjathu|puriyudhu|super|nice|good)\b[\s.!]*"
                    r"(?:da|ma|nga|sir)?|சரி|ஓகே|புரிந்தது)[\s.!]*", re.I)
BYE_RE = re.compile(r"\b(bye|goodbye|good night|see you|poitu varen|poittu varen)\b|போய் வருகிறேன்", re.I)
DOMAIN_WORDS_RE = re.compile(
    r"\b(online|pending|unpaid|guests?|orders?|cash|upi|price|rupees?|stock|vegs?|shift|role|manager|cook|"
    r"vendors?|shops?|restaurants?|stores?|business(es)?|plans?|subscriptions?|payments?|paid|revenue|"
    r"bills?|sales|orders?|customers?|menus?|items?|dishes|offers?|posts?|views?|followers?|follows?|"
    r"reviews?|ratings?|hiring|hired|jobs?|applicants?|candidates?|calls?|staff|employees?|salary|"
    r"salaries|attendance|walk-?ins?|visits?|categor(y|ies)|layoffs?|resign\w*)\b", re.I)
WRITE_REQUEST_RE = re.compile(r"\b(add|create|publish|delete|remove|cancel|update|change|edit|modify|"
                              r"hire|fire|approve|reject|block)\b|\bpost\s+(a|an|new|my|this|one)\b|"
                              r"\bpay\s+(salary|him|her|staff|\w+ salary)\b", re.I)
# note: "send pannu" / "anuppu" in Tanglish usually means "send it to me" = show me, so they are NOT write words
TANGLISH_WRITE_RE = re.compile(r"\b(podu|podunga|pottu|create\s+pannu|add\s+pannu|delete\s+pannu|"
                               r"remove\s+pannu|cancel\s+pannu)\b", re.I)
# "cancel aana bills" = bills that were cancelled: a question, not a request to cancel something
CANCELLED_PAST_RE = re.compile(r"\b(cancel|refund)\s*(aana|ana|aanadhu|aanathu|aagi\w*|aachu|aayi\w*|pannina|panniya)\b", re.I)
STAFF_WORD_RE = re.compile(r"\b(\d+\s*)?(members?|persons?|people|staffs?|aal\w*|employees?|workers?|waiter\w*|cook\w*|cashier\w*|"
                           r"master\w*|helper\w*|cleaner\w*|manager\w*|supervisor\w*|chef\w*|accounting|accountant\w*|sales\s*(person|man|boy|girl)?)\b|ஊழியர்", re.I)
HIRE_RE = re.compile(r"\b(hire|hiring|recruit\w*|eduk\w*|edu|serkk?\w*|serthu\w*|add)\b|வேலைக்கு எடு|சேர்", re.I)
LAYOFF_RE = re.compile(r"\b(lay\s*off|layoff|fire|thookk?\w*|remove|anupp\w*|nikk?al\w*|velaiya\s+vittu\w*)\b|நீக்கு", re.I)
ASKING_RE = re.compile(r"\b(yaar\w*|yaru|who|evlo|ethana|ethun\w*|how\s+many|list|eppo|when|enna|what|which|aanavanga|aanaanga|aana|panna(?:var|vanga|vangala)\w*|pannirukk?\w*|pannirug\w*|pannaanga|pannanga|eppdi|eppadi|epdi|how)\b|\?", re.I)
HOWTO_RE = re.compile(r"\b(e+pp?a?d?i|yeppadi|epdi|eppdi|eppidi|how\s+(to|do\s+i|can\s+i|should\s+i)|steps?)\b|எப்படி", re.I)
HIRE_TOPIC_RE = re.compile(r"\b(hire|hiring|recruit\w*|job\s*posts?|jobs?|vela\w*|velai\w*|staffs?|employees?|aal\w*)\b|வேலை|ஊழியர்", re.I)
COUNTING_RE = re.compile(r"\b(how many|how much|evlo|evalo|evvalavu|ethana|ethanai|enthana|enthanai|ethna|count|"
                         r"total)\b|எத்தனை|எவ்வளவு|மொத்த", re.I)
MORE_RE = re.compile(r"\s*(innum|inum|innu|meedhi|meethi|show|see|next|aduthadhu|more|மேலும்|இன்னும்|மீதி)"
                     r"(\s+(more|list|konjam|kaattu\w*|kaatu\w*|sollu\w*|page|காட்டு\S*|சொல்லு\S*))*[\s?.!]*", re.I)
FULL_RE = re.compile(r"\s*((show|see|the|me)\s+)*(full|whole|muzhu\w*|motha|all|ellame|ellam|முழு\S*|எல்லாம்)"
                     r"(\s+(list|ah|um|kaattu\w*|kaatu\w*|sollu\w*|பட்டியல்|காட்டு\S*))*[\s?.!]*", re.I)
PAGE_SIZE = 15           # a longer list is shown in parts
_ARROW = re.compile(r"\s*(?:→|->|=>).*$")
_ASKING = re.compile(r"\b(evlo|ethu|edhu|enna|yaaru|yaar|eppo|irukka|kaattu|sollu|how many|how much|what|which|who|when)\b|எத்தனை|எவ்வளவு|என்ன|யார்", re.I)


def split_questions(text: str) -> list[str]:
    """Several questions in one message (one per line, numbered, or each ending in '?') -> the separate questions."""
    parts = []
    for line in text.splitlines():
        line = _ARROW.sub("", re.sub(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+", "", line)).strip()
        parts += [p.strip() for p in re.split(r"(?<=\?)\s+", line) if p.strip(" ?.!\"'")]
    return parts


QUESTION_RE = re.compile(r"\b(yaaru|yaara|yaarai|yaar|yaarellam|how many|how much|what|which|who|when|show|list|did|was|were|count|total)\b|\?",
                         re.I)
FORBIDDEN_RE = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|replace|grant|revoke|"
                          r"rename|call|handler|load|outfile|dumpfile|set|lock|unlock|sleep|benchmark)\b", re.I)


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
def connect():
    return pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.DB_USER, password=C.DB_PASSWORD,
                           database=C.DB_NAME, cursorclass=pymysql.cursors.Cursor,
                           autocommit=True,   # never hold row locks between questions (blocked menu saves)
                           read_timeout=C.QUERY_TIMEOUT_S + 5)


def load_schema(conn) -> str:
    """Compact schema of the columns the read-only user is allowed to see."""
    with conn.cursor() as cur:
        cur.execute("SELECT table_name, column_name, column_type FROM information_schema.columns "
                    "WHERE table_schema=%s ORDER BY table_name, ordinal_position", (C.DB_NAME,))
        rows = cur.fetchall()
    tables: dict[str, list[str]] = {}
    for table, col, ctype in rows:
        if table not in C.VENDOR_TABLES or col in C.VENDOR_TABLES[table]:
            continue
        ctype = re.sub(r"\(\d+(,\d+)?\)| unsigned|longtext.*", lambda m: "json/text" if "longtext" in m.group() else "", ctype)
        tables.setdefault(table, []).append(f"{col} {ctype}")
    return "\n".join(f"{t}({', '.join(cols)})" for t, cols in tables.items())


def load_columns(conn) -> dict[str, list[str]]:
    """table -> visible (granted, non-hidden) columns."""
    with conn.cursor() as cur:
        cur.execute("SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema=%s ORDER BY table_name, ordinal_position", (C.DB_NAME,))
        rows = cur.fetchall()
    out: dict[str, list[str]] = {}
    for table, col in rows:
        if table in C.VENDOR_TABLES and col not in C.VENDOR_TABLES[table]:
            out.setdefault(table, []).append(col)
    return out


def _cell(v):
    if v is None:
        return "NULL"
    if isinstance(v, decimal.Decimal):
        v = float(v)
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, dt.date):          # plain date (e.g. DATE(created_at)) has no time part
        return v.isoformat()
    s = str(v)
    return s if len(s) <= C.MAX_CELL_CHARS else s[: C.MAX_CELL_CHARS] + "..."


def run_sql(conn, sql: str) -> tuple[list[str], list[tuple]]:
    with conn.cursor() as cur:
        cur.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(C.MAX_ROWS)
    return cols, [tuple(_cell(v) for v in r) for r in rows]


def validate_sql(sql: str, allowed: set[str] | None = None) -> str:
    """allowed: the tables the active manager role may read (all vendor tables if None)."""
    allowed = allowed if allowed is not None else set(C.VENDOR_TABLES)
    sql = sql.strip().rstrip(";").strip()
    if ";" in sql:
        raise ValueError("Only one statement is allowed.")
    if not re.match(r"^(select|with)\b", sql, re.I):
        raise ValueError("Only SELECT queries are allowed.")
    if FORBIDDEN_RE.search(re.sub(r"'[^']*'", "''", sql)):
        raise ValueError("Query contains a forbidden keyword.")
    # database-qualified names would bypass per-vendor scoping (temporary tables) -> never allowed
    if re.search(rf"\b({re.escape(C.DB_NAME)}|information_schema|mysql|performance_schema|sys)\s*`?\s*\.", sql, re.I):
        raise ValueError("Database-qualified table names are not allowed.")
    # every FROM/JOIN target must be a vendor table (CTE names allowed)
    ctes = {m.lower() for m in re.findall(r"(?:with|,)\s*`?(\w+)`?\s+as\s*\(", sql, re.I)}
    for t in re.findall(r"\b(?:from|join)\s+`?(\w+)`?", sql, re.I):
        if t.lower() not in allowed and t.lower() not in ctes:
            raise ValueError(f"Table '{t}' is not allowed for this manager.")
    # any other mention of a table this role may not read (e.g. inside a sub-query or a comma join)
    bare = re.sub(r"'[^']*'", "''", sql)
    bare = re.sub(r"`?\w+`?\s*\.\s*`?\w+`?", " ", bare)          # alias.column (m.shares is a column)
    bare = re.sub(r"\bas\s+`?\w+`?", " ", bare, flags=re.I)        # "COUNT(*) AS staff" is a name, not a table
    words = {w.lower() for w in re.findall(r"`?(\w+)`?", bare)}
    blocked = (words & set(C.VENDOR_TABLES)) - allowed - ctes
    if blocked:
        raise ValueError(f"Table '{sorted(blocked)[0]}' is not allowed for this manager.")
    if not re.search(r"\bfrom\s+`?\w+", sql, re.I):
        raise ValueError("Query must read from a vendor table.")
    if not re.search(r"\blimit\s+\d+", sql, re.I):
        sql += f" LIMIT {C.MAX_ROWS}"
    return sql


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------
def chat(messages: list[dict], temperature: float = 0.1, fmt: str | None = None) -> str:
    body = {"model": C.MODEL, "messages": messages, "stream": False, "think": False,
            "options": {"temperature": temperature, "num_ctx": 8192,
                        "num_predict": 400, "repeat_penalty": 1.15}}   # cap length: no runaway answers
    if fmt:
        body["format"] = fmt
    r = requests.post(f"{C.OLLAMA_URL}/api/chat", timeout=(5, 120), json=body)
    r.raise_for_status()
    text = r.json()["message"]["content"]
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


class Secretary:
    def __init__(self, vendor_id: int | None = None, role: str = C.DEFAULT_ROLE):
        """vendor_id=None -> all vendors (local admin CLI). Otherwise only that vendor's data is visible.
        role: one of config.ROLES - this instance can read ONLY that role's tables (no mingling)."""
        if role not in C.ROLES:
            raise ValueError(f"Unknown role '{role}'. Use one of: {', '.join(C.ROLES)}")
        self.role = role
        self.allowed = set(C.ROLES[role])
        self.conn = connect()
        self.schema = "\n".join(l for l in load_schema(self.conn).splitlines() if l.split("(")[0] in self.allowed)
        self.columns = {t: c for t, c in load_columns(self.conn).items() if t in self.allowed}
        self.history: list[tuple[str, str]] = []   # (question, answer) for follow-ups
        self.vendor_id = None if vendor_id in (None, "") else int(vendor_id)
        self.vendor_name = None
        if self.vendor_id is not None:
            with self.conn.cursor() as cur:
                cur.execute("SELECT business_name FROM vendors WHERE id = %s", (self.vendor_id,))
                row = cur.fetchone()
            if not row:
                raise ValueError(f"Vendor {self.vendor_id} not found.")
            self.vendor_name = row[0] or f"Vendor {self.vendor_id}"
        # only the Personal Secretary may change the menu
        self.menu = MenuEditor(self.vendor_id, chat) if (self.vendor_id is not None
                                                         and role in C.MENU_EDIT_ROLES) else None
        self.last_answer: str | None = None
        # HR changes by chat: HR tab only, and only on the test copy of the database (config.HR_EDIT_DB)
        self.hr = hr_editor.HrEditor(self.vendor_id) if (self.vendor_id is not None and role == "hr" and hr_editor.enabled()) else None
        # offers by chat: Personal Secretary only
        self.offer = offer_editor.OfferEditor(self.vendor_id) if (self.vendor_id is not None and role == "secretary") else None

    @property
    def awaiting_confirm(self) -> bool:
        return bool(self.menu and self.menu.awaiting_confirm) or bool(getattr(self, "hr", None) and self.hr.awaiting_confirm) \
            or bool(getattr(self, "offer", None) and self.offer.awaiting_confirm)

    @property
    def form_data(self) -> dict | None:
        """The step-by-step change being filled in (dish, offer, job post, leave, ...), for the app's live form; else None."""
        for ed in (self.menu, getattr(self, "offer", None), getattr(self, "hr", None)):
            try:
                f = ed.form_data() if ed and ed.pending else None
            except Exception:
                f = None
            if f:
                return f
        return None

    def take_whatsapp_all(self) -> list[dict]:
        """The WhatsApp messages made by the last HR change (handed out once)."""
        hr = getattr(self, "hr", None)
        if not hr or not hr.last_messages:
            return []
        msgs, hr.last_messages = hr.last_messages, []
        return msgs

    def take_whatsapp(self) -> dict | None:
        """The first WhatsApp message made by the last HR change (once), or None."""
        msgs = self.take_whatsapp_all()
        return msgs[0] if msgs else None

    def _apply_scope(self) -> None:
        """Shadow every vendor table with a session-private TEMPORARY copy holding only this
        vendor's rows. MariaDB resolves table names to the temporary copy first, so any query
        the model writes can only ever see this vendor's data. Refreshed before each question."""
        if self.vendor_id is None:
            return
        v = self.vendor_id
        with self.conn.cursor() as cur:
            scoped = [t for t in self.columns if t not in C.SHARED_TABLES]
            for t in scoped:
                cur.execute(f"DROP TEMPORARY TABLE IF EXISTS `{t}`")
            # employees' filter reads staff/applicants, so build it before those are shadowed
            scoped.sort(key=lambda t: t != "employees")
            for t in scoped:
                cols = self.columns[t]
                if t in C.SCOPE_FILTERS:
                    cond = C.SCOPE_FILTERS[t].format(v=v)
                elif "vendor_id" in cols:
                    cond = f"vendor_id = {v}"
                else:
                    cond = "0"   # unknown ownership -> expose nothing
                col_list = ", ".join(f"`{c}`" for c in cols)
                if t == "shares":     # only video / poster of the shared post; the posts table itself stays closed to Admin
                    col_list += (f", (SELECT p.post_type FROM `{C.DB_NAME}`.`posts` p WHERE p.id = `shares`.`post_id` "
                                 f"AND p.vendor_id = {v}) AS post_type")
                    # the same for a shared offer: only a short label ("50% off, 13 Nov 2026"), not the offers table
                    val = "IF(JSON_VALID(o.offer_value), JSON_VALUE(o.offer_value, '$.{}'), NULL)".format
                    col_list += (", (SELECT CONCAT_WS(', ', CASE o.offer_type "
                                 f"WHEN 'percentage' THEN CONCAT({val('percentage')}, '% off') "
                                 f"WHEN 'fixed' THEN CONCAT('Rs.', {val('amount')}, ' off') "
                                 f"WHEN 'buy_get' THEN CONCAT('Buy ', {val('buy.quantity')}, ' get ', {val('get.quantity')}) END, "
                                 f"DATE_FORMAT(o.validity_from + INTERVAL 330 MINUTE, '%d %b %Y')) FROM `{C.DB_NAME}`.`offers` o "
                                 f"WHERE o.id = `shares`.`offer_id` AND o.vendor_id = {v}) AS offer_label")
                cur.execute(f"CREATE TEMPORARY TABLE `{t}` AS SELECT {col_list} FROM `{C.DB_NAME}`.`{t}` WHERE {cond}")

    def _scope_note(self) -> str:
        if self.vendor_id is None:
            return ""
        return (f"\nYou are serving ONE vendor: '{self.vendor_name}' (vendors.id = {self.vendor_id}). "
                "Every table already contains only this vendor's data, so no vendor filter is needed. "
                "'I', 'my', 'our', 'me' refer to this vendor. payment_plans is the public plan catalogue.\n")

    def _schema_for(self, question: str) -> str:
        """Only the tables the question is about (all of them if no keyword matches)."""
        if self.vendor_id is None:
            return self.schema
        wanted = set()
        for rx, tables in TABLE_HINTS:
            if re.search(rx, question, re.I):
                wanted.update(tables)
        wanted &= self.allowed                      # never show the model another role's tables
        if not wanted:
            return self.schema
        return "\n".join(l for l in self.schema.splitlines() if l.split("(")[0] in wanted)

    def _value_hints(self) -> str:
        """Real values of this vendor's short text columns, so the model picks the right column
        ('manager' is a role, not a staff_type). Cached per conversation."""
        if getattr(self, "_hints_cache", None) is not None:
            return self._hints_cache
        lines = []
        try:
            with self.conn.cursor() as cur:
                cur.execute("SELECT table_name, column_name, data_type, character_maximum_length FROM "
                            "information_schema.columns WHERE table_schema = %s", (C.DB_NAME,))
                meta = cur.fetchall()
                for t, col, dtype, maxlen in meta:
                    if t not in self.columns or col not in self.columns[t]:
                        continue
                    if dtype not in ("enum", "varchar") or (dtype == "varchar" and (maxlen or 999) > 60):
                        continue
                    if col.endswith(("_id", "_url", "_hash")) or col in ("id", "phone_number", "email", "order_id"):
                        continue
                    cur.execute(f"SELECT DISTINCT `{col}` FROM `{t}` WHERE `{col}` IS NOT NULL LIMIT 13")
                    vals = [str(r[0]) for r in cur.fetchall()]
                    if 0 < len(vals) <= 12:
                        lines.append(f"- {t}.{col}: " + ", ".join(vals))
        except Exception:
            pass
        self._hints_cache = ("Values that exist in this vendor's data (use LIKE '%..%' for text, "
                             "pick the column whose values fit):\n" + "\n".join(lines) + "\n") if lines else ""
        return self._hints_cache

    def _examples(self) -> str:
        """This role's own Tanglish few-shot examples first, then the general ones that use only its tables."""
        own = "".join(f"Q: {q}\n```sql\n{s}\n```\n" for q, s in ROLE_SQL_EXAMPLES.get(self.role, []))
        blocks = re.split(r"(?=^Q: )", VENDOR_EXAMPLES, flags=re.M)
        keep = [b for b in blocks if not b.startswith("Q: ") or intents.sql_tables(b) <= self.allowed]
        head = (f"Examples for the {L.ROLE_NAMES[self.role][L.EN]} (questions may be in Tanglish = Tamil in English "
                "letters; 'evlo' = how many / how much, 'enna enna' = list them, 'inniku' = today):\n")
        return head + own + "".join(keep)

    def _sql_prompt(self, question: str = "") -> str:
        notes = DOMAIN_NOTES.format(today=dt.date.today())
        if self.vendor_id is not None:   # vendor examples instead of the admin ones (which filter by name)
            notes = notes.split("Examples:")[0] + self._examples()
        return (
            "You convert questions about vendors into ONE MariaDB SELECT query.\n"
            f"{self._scope_note()}"
            "Use ONLY these tables and columns:\n"
            f"{self._schema_for(question)}\n\n"
            f"{self._value_hints() if self.vendor_id is not None else ''}\n{notes}\n\n"
            "Rules:\n"
            "- Output only the SQL inside ```sql ``` fences, nothing else.\n"
            "- Exactly ONE statement. For multi-part questions combine with subqueries or SUM(condition).\n"
            "- Read-only SELECT. Use LIMIT. Never SELECT *; pick the useful columns.\n"
            "- Match names with LIKE '%...%'.\n"
            "- Add a date filter ONLY if the question mentions a time (today, yesterday, this week/month/year, "
            "a date). Otherwise use all records.\n"
            "- Copy the closest example's query; do not invent filters the question did not ask for.\n"
            "- If the question is NOT about vendors, their business, staff, hiring, payments, "
            "plans, menus, bills, offers, posts, reviews or customers, output exactly: OUT_OF_SCOPE")

    def _make_sql(self, question: str, error: str | None = None, bad_sql: str | None = None) -> str | None:
        msgs = [{"role": "system", "content": self._sql_prompt(question)}]
        for q, a in self.history[-1:]:   # only the last turn: enough for follow-ups, less confusion
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        msgs.append({"role": "user", "content": question})
        if error:
            msgs += [{"role": "assistant", "content": f"```sql\n{bad_sql}\n```"},
                     {"role": "user", "content": f"That query failed: {error}\n"
                      f"Exact columns of the tables involved:\n{self._tables_hint(bad_sql)}\n"
                      "Write a corrected query. Define every alias you use (e.g. FROM bills b)."}]
        out = chat(msgs, 0.0)       # temperature 0: the same question gets the same query
        if "OUT_OF_SCOPE" in out.upper():
            return None
        m = re.search(r"```(?:sql)?\s*(.*?)```", out, re.S | re.I)
        sql = (m.group(1) if m else out).strip()
        m = re.search(r"\b(select|with)\b.*", sql, re.S | re.I)
        if not m:
            return None
        return m.group(0)

    TAMIL_LABELS = {
        "product_name": "உணவு", "price": "விலை", "category_name": "வகை", "dishes": "உணவுகள்", "name": "பெயர்",
        "role": "பணி", "staff_type": "ஊழியர் வகை", "salary_type": "சம்பள முறை", "salary_amount": "சம்பளம்",
        "rating": "மதிப்பீடு", "comment": "கருத்து", "created_at": "தேதி", "job_role": "பணி", "salary": "சம்பளம்",
        "vacancies": "காலியிடங்கள்", "job_type": "வேலை வகை", "is_jobavailable": "திறந்துள்ளதா", "day": "நாள்",
        "bills": "பில்கள்", "total_sales": "மொத்த விற்பனை", "bill_no": "பில் எண்", "total_price": "தொகை",
        "payment_method": "கட்டண முறை", "selection_status": "நிலை", "attendance_date": "தேதி",
        "check_in": "வருகை நேரம்", "check_out": "புறப்பாடு நேரம்", "is_leave": "விடுப்பு", "offer_type": "ஆஃபர் வகை",
        "offer_value": "ஆஃபர் மதிப்பு", "validity_from": "தொடக்கம்", "validity_to": "முடிவு", "plan_name": "திட்டம்",
        "payment_status": "கட்டண நிலை", "started_at": "தொடங்கியது", "expired_at": "காலாவதி",
        "is_available": "கிடைக்குமா", "sold": "விற்பனை", "unpaid_days": "சம்பளம் கொடுக்காத நாட்கள்",
        "present_days": "வருகை நாட்கள்", "leave_days": "விடுப்பு நாட்கள்", "applicants": "விண்ணப்பதாரர்கள்",
        "hired": "பணியமர்த்தப்பட்டவர்கள்", "reviews": "ரிவ்யூக்கள்", "staff": "ஊழியர்கள்", "calls": "அழைப்புகள்",
        "status": "நிலை", "leave_reason": "விடுப்புக் காரணம்", "interview_at": "நேர்காணல்", "joining_date": "சேரும் தேதி",
        "post_no": "போஸ்ட் எண்", "post_type": "வகை", "views": "பார்வைகள்", "likes": "லைக்குகள்", "shares": "பகிர்வுகள்",
        "saves": "சேமிப்புகள்", "order_source": "ஆர்டர் வழி", "amount": "தொகை", "purpose": "நோக்கம்",
        "period": "காலம்", "date": "தேதி", "type": "வகை", "reason": "காரணம்",
    }

    # columns whose values are clear without a column name, units for bare numbers, and list titles (en, ta, tanglish)
    PLAIN = {"product_name", "category_name", "name", "role", "job_role", "total_price", "total_sales", "created_at", "order_source",
             "payment_method", "day", "attendance_date", "leave_reason", "interview_at", "joining_date", "selection_status", "comment",
             "salary", "amount", "date", "period", "reason", "plan_name"}
    # stored codes -> words (en, ta, tanglish)
    VALUES = {
        "salary_type": {"monthly": ("per month", "மாதம்", "maasam ku"), "weekly": ("per week", "வாரம்", "vaaram ku"), "daily": ("per day", "நாள்", "naal ku"),
                        "unknown": ("(month / day not set)", "(மாதமா / நாளா என்று இல்லை)", "(maasama / naala nu podala)")},
        "job_type": {"full_time": ("Full time", "முழு நேரம்", "Full time"), "part_time": ("Part time", "பகுதி நேரம்", "Part time")},
        "is_jobavailable": {"1": ("Open", "திறந்துள்ளது", "Open"), "0": ("Closed", "மூடப்பட்டது", "Closed")},
        "staff_type": {"own_staff": ("Own staff", "சொந்த ஊழியர்கள்", "Own staff"), "ziddu": ("Ziddu staff", "Ziddu ஊழியர்கள்", "Ziddu staff")},
        "post_type": {"video": ("Video", "வீடியோ", "Video"), "poster": ("Poster", "போஸ்டர்", "Poster")},
        "is_leave": {"1": ("On leave", "விடுப்பு", "Leave"), "0": ("Came", "வந்தார்", "Vandhaanga")},
        "purpose": {"hire_advance": ("Hiring advance", "பணியமர்த்தல் முன்பணம்", "Hiring advance")},
        "plan_type": {"subscription": ("Subscription", "சந்தா", "Subscription"), "add_on": ("Add-on", "Add-on", "Add-on")},
        "type": {"resigned": ("Resigned", "ராஜினாமா", "Resign"), "laid off": ("Laid off", "பணிநீக்கம்", "Layoff")},
        "status": {"created": ("Payment not completed", "கட்டணம் முடியவில்லை", "Payment mudiyala"), "needs_review": ("Being checked", "சரிபார்ப்பில்", "Check panraanga"), "paid": ("Paid", "செலுத்தப்பட்டது", "Paid"),
                   "success": ("Paid", "செலுத்தப்பட்டது", "Paid"), "failed": ("Failed", "தோல்வி", "Fail aachu"),
                   "cancelled": ("Cancelled", "ரத்து", "Cancel aanadhu"), "ended": ("Completed", "பேசி முடிந்தது", "Pesi mudinjadhu"),
                   "declined": ("Declined", "நிராகரிக்கப்பட்டது", "Edukkala (declined)"), "missed": ("Missed", "தவறியது", "Missed")},
    }
    UNITS = {"bill_no": ("Bill {}", "பில் {}", "Bill {}"), "bills": ("{} bills", "{} பில்கள்", "{} bills"),
             "dishes": ("{} dishes", "{} உணவுகள்", "{} dishes"), "unpaid_days": ("{} days unpaid", "{} நாள் பாக்கி", "{} naal baaki"),
             "present_days": ("came {} days", "வந்தது {} நாள்", "vandhadhu {} naal"), "leave_days": ("leave {} days", "விடுப்பு {} நாள்", "leave {} naal"),
             "rating": ("{} star", "{} ஸ்டார்", "{} star"), "reviews": ("{} reviews", "{} ரிவ்யூ", "{} reviews"),
             "vacancies": ("{} vacancies", "{} காலியிடம்", "{} vacancy"), "open_vacancies": ("{} needed", "{} பேர் தேவை", "{} per venum"),
             "posted_on": ("posted {}", "பதிவு {}", "post pannadhu {}"), "applicants": ("{} applied", "{} பேர் விண்ணப்பம்", "{} per apply"),
             "hired": ("{} hired", "{} பேர் தேர்வு", "{} per hire"), "staff": ("{} people", "{} பேர்", "{} per"),
             "calls": ("{} calls", "{} அழைப்புகள்", "{} calls"), "post_no": ("Post {}", "போஸ்ட் {}", "Post {}"),
             "views": ("{} views", "{} பார்வைகள்", "{} views"), "likes": ("{} likes", "{} லைக்குகள்", "{} likes"),
             "shares": ("{} shares", "{} பகிர்வுகள்", "{} shares"), "saves": ("{} saves", "{} சேமிப்புகள்", "{} saves"),
             "check_in": ("in {}", "வருகை {}", "vandhadhu {}"), "check_out": ("out {}", "புறப்பாடு {}", "ponadhu {}")}
    TITLES = [("open_vacancies", ("Your open jobs", "திறந்த வேலைகள்", "Unga open jobs")),
              ("posted_on", ("Your closed jobs", "மூடிய வேலைகள்", "Unga closed jobs")),
              ("vacancies", ("Your jobs", "உங்கள் வேலைகள்", "Unga jobs")),
              ("applicants", ("Your jobs and applications", "வேலை வாரியாக விண்ணப்பங்கள்", "Unga jobs ku vandha applications")),
              ("reviews", ("Your reviews by stars", "ஸ்டார் வாரியாக ரிவ்யூக்கள்", "Unga reviews, star vaariya")),
              ("calls", ("Your calls", "உங்கள் அழைப்புகள்", "Unga calls")), ("post_no", ("Your posts", "உங்கள் போஸ்ட்கள்", "Unga posts")),
              ("purpose", ("Your staff payments", "ஊழியர் கட்டணங்கள்", "Unga staff payments")),
              ("plan_type", ("Your subscription payments", "சந்தா கட்டணங்கள்", "Unga subscription payments")),
              ("reason", ("Your staff who left", "வேலையை விட்டவர்கள்", "Unga velaiya vitta staff")),
              ("check_in", ("Your staff attendance", "ஊழியர் வருகை", "Unga staff attendance")), ("unpaid_days", ("Your staff with unpaid salary", "சம்பள பாக்கி உள்ள ஊழியர்கள்", "Unga salary baaki irukkura staff")),
              ("leave_reason", ("Your staff on leave", "விடுப்பில் உள்ள ஊழியர்கள்", "Unga leave la irukkura staff")),
              ("present_days", ("Your staff attendance", "ஊழியர் வருகை", "Unga staff attendance")),
              ("interview_at", ("Your interviews", "நேர்காணல்கள்", "Unga interviews")),
              ("joining_date", ("Your joining dates", "சேரும் தேதிகள்", "Unga joining dates")),
              ("selection_status", ("Your applicants", "விண்ணப்பதாரர்கள்", "Unga applicants")),
              ("bill_no", ("Your bills", "உங்கள் பில்கள்", "Unga bills")),
              ("rating", ("Your reviews", "உங்கள் ரிவ்யூக்கள்", "Unga reviews")),
              ("product_name", ("Your dishes", "உங்கள் உணவுகள்", "Unga dishes")),
              ("category_name", ("Your menu categories", "உங்கள் மெனு வகைகள்", "Unga menu categories")),
              ("payment_method", ("Your sales by payment method", "கட்டண முறை வாரியாக விற்பனை", "Unga sales, payment method vaariya")),
              ("order_source", ("Your sales by order type", "ஆர்டர் வழி வாரியாக விற்பனை", "Unga sales, order type vaariya")),
              ("day", ("Your sales by day", "நாள் வாரியாக விற்பனை", "Unga sales, naal vaariya")),
              ("staff_type", ("Your staff by type", "ஊழியர் வகை வாரியாக", "Unga staff, vagai vaariya")),
              ("role", ("Your staff", "உங்கள் ஊழியர்கள்", "Unga staff"))]
    BEST = {("price", "DESC"): ("Costliest", "அதிக விலை", "Adhiga vilai"), ("price", "ASC"): ("Cheapest", "குறைந்த விலை", "Kammi vilai"),
            ("total_price", "DESC"): ("Biggest bill", "பெரிய பில்", "Periya bill"),
            ("total_sales", "DESC"): ("Highest sales", "அதிக விற்பனை", "Adhigam sales")}

    @classmethod
    def _best_label(cls, sql: str, cols: list[str], rows: list[tuple], question: str):
        """'costly dish ethu' asks for ONE thing: say it first. None for lists, 'top 5' and ties."""
        m = re.search(r"ORDER BY (\w+) (DESC|ASC) LIMIT \d+\s*$", sql or "")
        if not m or (m.group(1), m.group(2)) not in cls.BEST or m.group(1) not in cols or not rows or "bills" in cols and "day" not in cols:
            return None
        if re.search(r"\d|\b(list|dishes|items|bills|orders|days|top|kaattu|enna enna|ethellam)\b|பட்டியல்|காட்டு", question, re.I):
            return None
        k = cols.index(m.group(1))
        return None if len(rows) > 1 and rows[0][k] == rows[1][k] else cls.BEST[m.group(1), m.group(2)]

    @classmethod
    def _label(cls, col: str, lang: str) -> str:
        if lang == L.TA and col in cls.TAMIL_LABELS:
            return cls.TAMIL_LABELS[col]
        return col.replace("_", " ")

    @classmethod
    def _render_rows(cls, cols: list[str], rows: list[tuple], lang: str, start: int = 0, limit: int | None = None,
                     best: tuple | None = None) -> str:
        """Lists are printed straight from the data - the small model drops or invents rows.
        start / limit: one part of a long list. best = (en, ta, tanglish) label: the first row is the answer itself."""
        keep = [i for i, c in enumerate(cols) if not (c.lower() == "id" or c.lower().endswith("_id"))] \
            or list(range(len(cols)))
        money = re.compile(r"price|amount|total|revenue|salary|sales|rupees|cost", re.I)   # not "paid": unpaid_days is days
        yes_no = {L.EN: ("Yes", "No"), L.TA: ("ஆம்", "இல்லை"), L.TANGLISH: ("Yes", "No")}[lang]

        def fmt(col: str, val: str) -> str:
            if val == "NULL":
                return "-"
            if re.fullmatch(r"-?\d+\.0+", val):
                val = val.split(".")[0]
            if col.lower().startswith("is_") and val in ("0", "1") and col not in cls.VALUES:
                val = yes_no[0] if val == "1" else yes_no[1]
            elif money.search(col) and re.fullmatch(r"-?\d+(\.\d+)?", val):
                val = "Rs." + (f"{float(val):,.0f}" if float(val) == int(float(val)) else f"{float(val):,.2f}")
            elif money.search(col) and re.fullmatch(r"\d+\s*-\s*\d+", val):                   # "15000-20000"
                val = "Rs." + "-".join(f"{int(x):,}" for x in val.split("-"))
            elif re.fullmatch(r"\d{4}-\d\d-\d\d( \d\d:\d\d:\d\d)?", val):
                d = dt.datetime.fromisoformat(val)
                val = f"{d.day} {d:%b %Y}" + (f", {d.hour % 12 or 12}:{d:%M %p}" if len(val) > 10 else "")
            elif col == "order_source":
                val = "QR" if val.lower() == "qr" else val
            elif col in cls.VALUES:
                known = cls.VALUES[col].get(val.lower())
                val = known[li] if known else val.replace("_", " ")
            if col in cls.UNITS:
                val = cls.UNITS[col][li].format(val)
            return val

        li = {L.EN: 0, L.TA: 1, L.TANGLISH: 2}[lang]

        def line(r) -> str:
            cells = []
            for i in keep:
                if cols[i] == "salary_type" and cells and cols[i - 1].startswith("salary"):
                    cells[-1] += " " + fmt(cols[i], r[i]) if cells[-1] != "-" else ""       # "Rs.15,000 per month"
                else:
                    cells.append(fmt(cols[i], r[i]))
            return " - ".join([c for c in cells if c != "-"] if plain else cells) or "-"

        head = {L.EN: "Here are the details ({n}):", L.TA: "விவரங்கள் ({n}):",
                L.TANGLISH: "Ithu dhaan details ({n}):"}[lang].format(n=len(rows))
        # values that explain themselves ("Rs.520", "21 naal", "18 Oct 2026") need no list of column names
        plain = all(cols[i] in cls.PLAIN or cols[i] in cls.UNITS or cols[i] in cls.VALUES or cols[i] == "price" for i in keep)
        title = next((t for c, t in cls.TITLES if c in cols), None) if plain else None
        if title:
            head = f"{title[li]} ({len(rows)}):"
        if best and rows:
            top = f"{best[li]}: {line(rows[0])}"
            if len(rows) == 1:
                return top
            return top + "\n\n" + ("Next", "அடுத்தவை", "Aduthadhu")[li] + ":\n" + "\n".join(
                f"{n}. {line(r)}" for n, r in enumerate(rows[1:], 2))
        show_labels = len(keep) > 1 and not plain
        end = len(rows) if limit is None else min(len(rows), start + limit)
        lines = [f"{n}. {line(r)}" for n, r in enumerate(rows[start:end], start + 1)]
        if end < len(rows):
            left = len(rows) - end
            lines.append({L.EN: f"({left} more - say \"show more\" or \"full list\")",
                          L.TA: f"(இன்னும் {left} உள்ளன - \"மேலும் காட்டு\" அல்லது \"முழு பட்டியல்\" என்று சொல்லுங்கள்)",
                          L.TANGLISH: f"(Innum {left} irukku - \"innum kaattu\" illa \"full list\" nu sollunga)"}[lang])
        more = {L.EN: "\n(showing the first {m})", L.TA: "\n(முதல் {m} மட்டும்)",
                L.TANGLISH: "\n(first {m} mattum kaatren)"}[lang].format(m=C.MAX_ROWS) if len(rows) >= C.MAX_ROWS else ""
        legend = (" (" + " - ".join(cls._label(cols[i], lang) for i in keep) + ")") if show_labels else ""
        return head.rstrip(":") + legend + ":\n" + "\n".join(lines) + more

    @staticmethod
    def _numbers_ok(text: str, rows: list[tuple]) -> bool:
        have = set()
        for r in rows:
            for v in r:
                for n in re.findall(r"-?\d+(?:\.\d+)?", str(v)):
                    have.add(float(n))
        for n in re.findall(r"-?\d[\d,]*(?:\.\d+)?", text):
            try:
                if float(n.replace(",", "")) not in have:
                    return False
            except ValueError:
                return False
        return True

    @classmethod
    def _render_single(cls, cols: list[str], row: tuple, lang: str) -> str:
        head = {L.EN: "Here are the details:", L.TA: "விவரங்கள்:", L.TANGLISH: "Ithu dhaan details:"}[lang]
        money = re.compile(r"price|amount|total|revenue|salary|sales|rupees|cost", re.I)   # not "paid": unpaid_days is days
        lines = []
        for c, v in zip(cols, row):
            if v == "NULL":
                v = "-"
            elif re.fullmatch(r"-?\d+\.0+", v):
                v = v.split(".")[0]
            if money.search(c) and re.fullmatch(r"-?\d+(\.\d+)?", v):
                v = "Rs." + (f"{float(v):,.0f}" if float(v) == int(float(v)) else f"{float(v):,.2f}")
            lines.append(f"- {cls._label(c, lang)}: {v}")
        return head + "\n" + "\n".join(lines)

    def _answer(self, question: str, sql: str, cols: list[str], rows: list[tuple], lang: str = L.EN,
                original: str = "") -> str:
        self._turn.update(data=True, cols=cols, rows=rows)      # remembered for follow-ups ("athula ...")
        render = None
        if not rows:   # empty result: say what was not found
            render = lambda lg: intents.empty_sentence(cols, lg)
            if "attendance_date" in cols and "check_in" in cols:      # a day's attendance list: no staff, or nothing marked yet
                with self.conn.cursor() as cur:
                    staff_n = H._rows(cur, "SELECT COUNT(*) FROM staff")[0][0]
                day = lambda lg: intents.period_label(original or question, lg, {L.EN: "That day", L.TA: "அந்த நாள்", L.TANGLISH: "Antha naal"})
                render = (lambda lg: {L.EN: "You have no staff yet.", L.TA: "உங்களிடம் இன்னும் ஊழியர்கள் இல்லை.",
                                      L.TANGLISH: "Unga kitta innum staff yaarum illa."}[lg]) if not staff_n else (
                    lambda lg: day(lg) + ": " + {L.EN: f"attendance is not marked for any of your {staff_n} staff.",
                                                 L.TA: f"உங்கள் {staff_n} ஊழியர்களுக்கும் வருகை பதிவு இல்லை.",
                                                 L.TANGLISH: f"unga {staff_n} staff kum attendance podala."}[lg])
            if "leave_reason" in cols and "a.attendance_date = CURDATE()" in sql:      # no day was asked: say it is today
                render = lambda lg: {L.EN: "Nobody is on leave today.", L.TA: "இன்று யாரும் விடுப்பில் இல்லை.",
                                     L.TANGLISH: "Inniku yaarum leave la illa."}[lg]
        elif cols == ["bills", "total_sales"] and len(rows) == 1:   # sales total: fixed, clear wording
            tt = intents.time_text(original, question)             # period from what was typed, not the translation
            render = lambda lg: intents.sales_sentence(tt, *rows[0], lg)
        elif len(rows) == 1 and intents.count_sentence(cols, rows[0], L.EN):   # counts: fixed, clear wording
            render = lambda lg: intents.count_sentence(cols, rows[0], lg)
        elif len(rows) > 1 or getattr(self, "_from_rules", False):   # lists (even of 1) come straight from data
            rules = getattr(self, "_from_rules", False)
            best = self._best_label(sql, cols, rows, original) if rules else None
            limit = None
            if not best and len(rows) > PAGE_SIZE + 5 and not re.search(r"\b(full|whole|muzhu\w*)\b|முழு", original, re.I):
                limit = PAGE_SIZE
                self._turn["paged"] = True
                self._page = {"cols": cols, "rows": rows, "next": PAGE_SIZE, "question": original}
            render = lambda lg: self._render_rows(cols, rows, lg, 0, limit, best)
            where = re.search(r"\bWHERE (.*?) (?:GROUP|ORDER) BY", sql) if {"present_days", "unpaid_days", "check_in"} & set(cols) else None
            if rules and where:                              # days without a check-in are only assumed to be worked
                with self.conn.cursor() as cur:
                    notes = {lg: H.checkin_note(cur, lg, where.group(1)) for lg in (L.EN, L.TA, L.TANGLISH)}
                plain = render
                render = lambda lg: plain(lg) + notes[lg]
        if render:
            self._turn["render"] = render       # "tamil la sollu" rebuilds the same answer, no model translation
            self._answer_en = render(L.EN)
            return render(lang)
        table = " | ".join(cols) + "\n" + "\n".join(" | ".join(r) for r in rows) if rows else "(no rows)"
        system = (
            f"You are the {NAME}, a professional assistant for vendor business data. "
            "Answer the question using ONLY the query result given. Be concise, warm and friendly, like a helpful "
            "business partner talking to the shop owner. Copy every number exactly from the result. "
            "Use rupees (Rs.) for money. If there are no rows, say no matching records were found. "
            "Do not mention SQL, tables or databases. Do not invent data. Do not discuss unrelated topics. "
            "You can only READ information: never say that anything was added, created, changed or deleted."
            + (f" You are speaking to the owner of '{self.vendor_name}'; refer to it as 'your business'."
               if self.vendor_id is not None else "")
            + " " + L.instruction(L.EN))
        user = f"Question: {question}\n\nQuery result ({len(rows)} rows):\n{table}"
        english = chat([{"role": "system", "content": system}, {"role": "user", "content": user}], 0.0)
        # safety net: every number the model wrote must exist in the result, else show the exact values
        if rows and not self._numbers_ok(english, rows):
            english = self._render_single(cols, rows[0], L.EN)
            self._answer_en = english
            return english if lang == L.EN else self._render_single(cols, rows[0], lang)
        self._answer_en = english
        # facts first in English (most reliable), then rewrite in the vendor's language
        if lang == L.EN:
            return english
        translated = self._translate(english, lang)
        if rows and not self._numbers_ok(translated, rows):
            return self._render_single(cols, rows[0], lang)
        return translated

    def _tables_hint(self, sql: str | None) -> str:
        used = {t.lower() for t in re.findall(r"\w+", sql or "")}
        lines = [l for l in self.schema.splitlines() if l.split("(")[0] in used]
        return "\n".join(lines) or self.schema

    def _is_relevant(self, question: str, original: str = "") -> bool:
        if DOMAIN_WORDS_RE.search(question) or DOMAIN_WORDS_RE.search(original):
            return True
        ctx = f"Previous question: {self.history[-1][0]}\n" if self.history else ""
        out = chat([{"role": "system", "content": RELEVANCE_PROMPT},
                    {"role": "user", "content": f"{ctx}Message: {question}"}], 0.0)
        return out.strip().upper().startswith("YES")

    def _run_handler(self, spec: tuple, text: str, lang: str) -> str | None:
        """Python answers (qa_handlers). Also renders the English version for 'english la sollu'."""
        _, name, kw = spec
        # time words ("today", "this month") come ONLY from what the vendor typed: the model's translation can
        # invent them. For Tamil the word-by-word conversion is deterministic, so it is safe to include.
        typed = text.split("||")[0] + (" " + L.tamil_to_english(text.split("||")[0]) if lang == L.TA else "")
        all_time ={"en": "All time", "ta": "மொத்தம்", "tanglish": "Motham"}
        this_month = {"en": "This month", "ta": "இந்த மாதம்", "tanglish": "Indha maasam"}

        def run(lg: str):
            with self.conn.cursor() as cur:
                if name == "help":
                    return H.help_text(lg, self.role)
                if name == "staff_list":
                    return H.staff_list(cur, lg, ctx=self._turn)
                if name == "not_available":
                    return H.not_available(lg, kw["what"])
                if name == "salary":
                    return H.salary_summary(cur, lg)
                if name == "staff_salaries":
                    return H.staff_salary_list(cur, lg, ctx=self._turn)
                if name == "compare":
                    return H.compare_months(cur, lg)
                if name == "online_orders":
                    tf = intents._time_filter(typed, "created_at")
                    return H.online_orders(cur, lg, tf[0] if tf else None, intents.period_label(
                        typed, lg, {"en": "In total", "ta": "மொத்தம்", "tanglish": "Motham"}), kw["extra"])
                if name == "top_dishes":
                    tf = intents._time_filter(typed, "created_at")
                    return H.top_dishes(cur, text, lg, tf[0] if tf else None,
                                        intents.period_label(typed, lg, all_time),
                                        intents._limit(text, 5, True), kw.get("least", False), ctx=self._turn)
                if name == "dish_price":
                    return H.dish_price(cur, text, lg, kw.get("strict", False), ctx=self._turn)
                if name in ("late_staff", "attendance_rank", "never_came"):
                    return getattr(H, name)(cur, lg, label=intents.period_label(typed, lg, all_time), **kw)
                if name in ("peak_hours", "day_average", "source_orders"):
                    return getattr(H, name)(cur, lg, label=intents.period_label(typed, lg, all_time), **kw)
                if name == "activity":
                    return H.activity(cur, lg, kw["kind"], kw["mode"], kw["cond"], intents.period_label(typed, lg, all_time),
                                      [(c, intents.period_label(p, lg, all_time)) for c, p in kw["periods"]])
                if name == "no_attendance":
                    return H.no_attendance(cur, lg, kw["cond"], intents.period_label(
                        typed, lg, {"en": "Today", "ta": "இன்று", "tanglish": "Inniku"}))
                if name == "share_split":
                    return H.share_split(cur, lg, label=intents.period_label(typed, lg, all_time), **kw)
                if name == "offer_shares":
                    return H.offer_shares(cur, lg, label=intents.period_label(typed, lg, all_time), **kw)
                if name == "post_shares":
                    return H.post_shares(cur, lg, label=intents.period_label(typed, lg, all_time), **kw)
                if name in ("plan_list", "plan_left", "registered", "my_plan"):
                    return getattr(H, name)(cur, lg, **kw)
                if name in ("salary_due", "salary_paid"):
                    return getattr(H, name)(cur, text, lg, label=intents.period_label(typed, lg, all_time), ctx=self._turn, **kw)
                if name == "salary_filter":
                    return H.salary_filter(cur, text, lg, ctx=self._turn, **kw)
                if name == "method_total":
                    return H.method_total(cur, lg, kw["method"], kw["cond"], intents.period_label(typed, lg, all_time))
                if name == "paid_to_ziddu":
                    return H.paid_to_ziddu(cur, lg)
                if name in ("bill_detail", "cancelled_orders"):
                    return getattr(H, name)(cur, lg, **kw)
                if name in ("guest_count", "top_revenue"):
                    return getattr(H, name)(cur, lg, kw["cond"], intents.period_label(typed, lg, all_time))
                if name == "compare_periods":
                    return H.compare_periods(cur, lg, [(c, intents.period_label(p, lg, all_time)) for c, p in kw["periods"]])
                if name == "dish_sold":
                    return H.dish_sold(cur, text, lg, kw["cond"], intents.period_label(typed, lg, all_time), ctx=self._turn)
                if name == "job_posts":
                    return H.job_posts(cur, lg, **kw)
                if name == "staff_by":
                    return H.staff_by(cur, lg, ctx=self._turn, **kw)
                if name in ("job_applicants", "joined"):
                    return getattr(H, name)(cur, text, lg, ctx=self._turn, **kw)
                if name in ("missing_dishes", "tips", "post_saves"):
                    return getattr(H, name)(cur, lg, **kw)
                if name in ("repeat_customers", "staff_paid_total"):
                    return getattr(H, name)(cur, lg, label=intents.period_label(typed, lg, all_time), **kw)
                if name == "avg_price":
                    return H.avg_price(cur, text, lg)
                if name == "dish_exists":
                    return H.dish_exists(cur, text, lg, kw["strict"], ctx=self._turn, price=kw.get("price"),
                                         every=kw.get("all", False))
                if name == "dish_description":
                    return H.dish_description(cur, text, lg)
                if name == "category_dishes":
                    return H.category_dishes(cur, text, lg, ctx=self._turn)
                if name == "staff_person":
                    tf = intents._time_filter(typed, "a.attendance_date")
                    self._turn["kind"] = "person"
                    return H.staff_person(cur, text, lg, tf[0] if tf else None,
                                          intents.period_label(typed, lg, this_month), ctx=self._turn,
                                          show_salary=self.role == "accounting")
                if name == "offers":
                    size = None if re.search(r"\b(full|whole|muzhu\w*)\b|முழு", typed, re.I) else PAGE_SIZE
                    answer, total = H.offers(cur, lg, kw["which"], kw["count"], text, 0, size)
                    if size and total > size:

                        def part(lg2, start, limit):
                            with self.conn.cursor() as cur2:
                                return H.offers(cur2, lg2, kw["which"], False, text, start, limit)[0]
                        self._turn["paged"] = True
                        self._page = {"part": part, "total": total, "next": size, "question": typed.strip()}
                    return answer
            return None

        try:
            answer = run(lang)
            if answer is not None:
                self._answer_en = answer if lang == L.EN else run(L.EN)
                self._turn["render"] = run
                self._turn["data"] = name not in ("help", "not_available")
        except Exception as e:   # a broken handler must never crash the chat: let the other rules try
            print(f"handler {name} failed: {e!r}", flush=True)
            return None
        return answer

    def _det_english(self, text: str, lang: str) -> str:
        """Word-by-word English that never invents words: Tamil via the word list, Tanglish via the glossary
        ('enakku evlo reviews irukku' -> 'enakku I have evlo how many reviews irukku are there')."""
        if lang == L.EN:
            return text
        if lang == L.TA:
            return L.tamil_to_english(text)
        return re.sub(r"(\S+?)\[([^\]]+)\]", lambda m: f"{m.group(1)} {m.group(2).split(' / ')[0]}", L.gloss(text))

    def _run_rules(self, question: str, english: str, lang: str):
        """-> ("reply", text) for a handler answer or a redirect, ("sql", query) for a rule query, (None, None)."""
        if self.vendor_id is None:
            return None, None
        skip = set()
        text = f"{question} || {english}"
        while True:
            sql = intents.match(question, english, skip)
            if sql is None:
                return None, None
            allowed_roles = intents.owner(sql, text)
            if self.role not in allowed_roles:
                if isinstance(sql, tuple) and sql[1] in NAME_HANDLERS:
                    # needs a staff / dish name and reads another role's tables: never run it here, try the
                    # next rule ("endha naal la sales adhigam" is a sales question, not about a person)
                    skip.add(sql[1])
                    continue
                return "reply", L.wrong_role(self.role, sorted(allowed_roles)[0], lang)
            if not isinstance(sql, tuple):
                self.last_english = english
                return "sql", sql
            answer = self._run_handler(sql, text, lang)
            if answer is not None:
                self.last_english, self.last_sql = english, f"(handler: {sql[1]})"
                return "reply", answer
            skip.add(sql[1])          # e.g. no staff name in the question: let the next rules try

    def _to_english(self, text: str, lang: str) -> str:
        if lang == L.EN:
            return text
        if lang == L.TA:
            # Tamil: fixed word list, no model (instant and never garbled). Only if many words are unknown
            # does the model help, and then it is given the word-by-word version as a hint.
            rough = L.tamil_to_english(text)
            unknown = len(L.TAMIL_SCRIPT_RE.findall(rough))
            if unknown <= 6:
                return rough
            text = f"{text}  (word by word: {rough})"
        try:
            return self._model_translate(text)
        except Exception:
            # Ollama down / timed out: fall back to the word-by-word meanings, so the rules can still answer
            return re.sub(r"(\S+)\[([^\]]+)\]", lambda m: m.group(2).split(" / ")[0], L.gloss(text))

    def _model_translate(self, text: str) -> str:
        out = chat([{"role": "system", "content":
                     "Translate the user's message (Tamil or Tanglish = Tamil written in English letters) into "
                     "plain English. The speaker is a restaurant/shop owner asking about THEIR OWN business, so "
                     "'my' means the owner's business. Words in [brackets] give the English meaning of the word "
                     "before them - use them. Keep dish names, numbers and English words (menu, reviews, staff, "
                     "bills, sales, items) exactly. Output ONLY the English translation, as one question or request.\n"
                     "Examples:\n"
                     "enakku[I have / my] evlo[how many / how much] reviews irukku[are there]? -> How many reviews do I have?\n"
                     "enna[what] jobs post panniruken[have I done]? -> What jobs have I posted?\n"
                     "category wise[for each] evlo[how many / how much] dishes irukku[are there]? -> "
                     "How many dishes are there in each category?\n"
                     "en[my] latest reviews kaattu[show] -> Show my latest reviews.\n"
                     "inniku[today] evlo[how many / how much] sales? -> What were my sales today?"},
                    {"role": "user", "content": L.gloss(text)}], 0.0)
        out = out.strip().splitlines()[0] if out.strip() else ""
        out = re.sub(r"\[[^\]]*\]", "", out).strip().strip('"')   # drop any leftover [hints]
        return out or text

    def _translate(self, text: str, lang: str) -> str:
        example = {L.TA: "'You have 8 reviews.' -> 'உங்களுக்கு 8 ரிவ்யூக்கள் உள்ளன.'",
                   L.TANGLISH: "'You have 8 reviews.' -> 'Ungalukku 8 reviews irukku.'",
                   L.EN: "'உங்களுக்கு 8 ரிவ்யூக்கள் உள்ளன.' -> 'You have 8 reviews.'"}[lang]
        return chat([{"role": "system", "content":
                      "Translate the message, keeping every number, price and name exactly. Keep it short and "
                      f"simple. Output only the translation. {L.instruction(lang)} Example: {example}"},
                     {"role": "user", "content": text}], 0.0)

    # ------------------------------------------------------------------ follow-ups
    def _followup(self, question: str, lang: str):
        """Turn a follow-up into a full question, or answer it from the previous list.
        -> ("answer", text) | ("rewrite", full_question) | None"""
        ctx = getattr(self, "ctx", None) or {}
        if not ctx:
            return None
        # "evlo profit nammukku ithula": profit / expenses are not stored - not a follow-up on the last list
        if any(rx.search(question) for rx, _ in intents.NOT_STORED) or intents.HELP.search(question):
            return None
        q = question.strip()
        words = q.split()
        prev = ctx.get("question", "")

        # 0. count -> list: "staff count sollu" (7) -> "avanga names enna" = the list of that same topic
        # "Arun details sollu" leaves "Arun", which was not in the previous question: a new question.
        # "enna pending" / "pending list" / "athu enna bills" only repeat words of the previous topic: a list.
        leftover = FU_FILLER.sub(" ", FU_LIST.sub(" ", q)).split()
        prev_words = {w.lower() for w in re.findall(r"[\w஀-௿]+", prev)}
        same_topic = all(w.lower() in prev_words or w.lower().rstrip("s") in prev_words
                         or w.lower() + "s" in prev_words for w in leftover)
        # "online orders list kaattu" names its whole topic: a new question, the old date must not stick to it
        # (the same for a number: "post 89 share evlo" -> "post share list kaattu" is about all posts)
        complete = len(leftover) >= 2 and (intents.has_time(prev) and not intents.has_time(q)
                                           or bool(re.search(r"\d", prev)) and not re.search(r"\d", q))
        # one single post has no list: "posts list kaattu" after "post 89 ..." is a new question
        complete = complete or bool(leftover and re.search(r"\b(posts?|offers?)\s*\d", prev, re.I) and not re.search(r"\d", q))
        if ctx.get("was_count") and prev and FU_LIST.search(q) and same_topic and not complete and len(words) <= 6 \
                and not intents.profile_key(q, q):
            topic = FU_COUNT_WORDS.sub(" ", prev)
            topic = re.sub(r"\s+", " ", topic).strip(" ?.!")
            if topic:
                tamil = L.TAMIL_SCRIPT_RE.search(prev) or L.TAMIL_SCRIPT_RE.search(q)
                return ("rewrite", f"{topic} " + ("பட்டியல் காட்டு" if tamil else "list kaattu"))

        # 3. inside the previous list: "athula costliest edhu?", "athula mutton evlo?", "among them how many?"
        if FU_REF.search(q) and ctx.get("rows"):
            ans = self._answer_from_list(q, ctx["cols"], ctx["rows"], lang)
            if ans:
                return ("answer", ans)

        # 4. same person: "avaroda attendance?", "his salary?" -- but "Raja salary evlo" names someone new
        if ctx.get("person"):
            if FU_PERSON.search(q):
                return ("rewrite", FU_PERSON.sub(ctx["person"], q))
            leftover = [w for w in re.findall(r"[a-z஀-௿]+", q.lower())
                        if not intents.PERSONISH.search(w) and w not in FU_STOP
                        and not intents.has_time(w) and w not in ("evlo", "enna", "how", "many", "much", "this",
                                                                    "month", "maasam", "indha", "naal", "days")]
            everyone = re.search(r"\b(yaaru|yaar|yaarellam|ellarum|who|(evlo|ethana) (per|peru))\b|யார்|எத்தனை பேர்", q, re.I)    # "who came?" is about all staff
            if ctx.get("kind") == "person" and len(words) <= 4 and intents.PERSONISH.search(q) and not leftover and not everyone:
                return ("rewrite", f"{ctx['person']} {q}")

        # 5. same dish: "athu stock la irukka?", "adhoda vilai?"
        if ctx.get("dish") and FU_DISH.search(q) and re.search(
                r"price|vilai|rate|cost|evlo|stock|available|irukk|kidaik|விலை|ஸ்டாக்", q, re.I):
            if re.search(r"stock|available|irukk|kidaik|ஸ்டாக்", q, re.I) and not re.search(r"price|vilai|விலை", q, re.I):
                row = next((r for r in (ctx.get("rows") or []) if r and r[0] == ctx["dish"]), None)
                if row and len(row) >= 3:
                    yes = row[2] == "1"
                    return ("answer", {L.EN: f"{ctx['dish']} is {'available' if yes else 'out of stock'}.",
                                       L.TA: f"{ctx['dish']} {'கிடைக்கும்' if yes else 'ஸ்டாக்கில் இல்லை'}.",
                                       L.TANGLISH: f"{ctx['dish']} {'stock la irukku' if yes else 'stock la illa'}."}[lang])
            return ("rewrite", FU_DISH.sub(ctx["dish"], q))

        if not prev or len(words) > 6:
            return None
        # 1. only a new time: "pona maasam?", "nethu?", "what about last month?"
        # "mutton biryani pona maasam evlo vithuchu" names a new dish: a new question, not only a new time
        named = intents.SOLD.search(q) and [w for w in re.findall(r"[a-z]{3,}", intents.strip_time(FU_CONNECT.sub("", q)).lower())
                                            if w not in FU_STOP and not intents.SOLD.fullmatch(w)]
        if intents.has_time(q) and not intents.has_topic(q) and not named:
            return ("rewrite", f"{intents.strip_time(prev)} {FU_CONNECT.sub('', q).strip()}")
        # 2. new topic, same time: "apram attendance?", "and bills?"
        if FU_CONNECT.search(q) and intents.has_topic(q) and not intents.has_time(q) and intents.has_time(prev):
            time_words = " ".join(m.group(0) for rx in intents.TIME_PATTERNS for m in re.finditer(rx, prev, re.I))
            return ("rewrite", f"{FU_CONNECT.sub('', q).strip()} {time_words}")
        return None

    def _answer_from_list(self, q: str, cols: list[str], rows: list[tuple], lang: str) -> str | None:
        """Sort / filter / count the rows of the previous answer."""
        if not cols or not rows:
            return None
        text_i = next((i for i, c in enumerate(cols) if c in ("product_name", "name", "job_role", "category_name",
                                                               "payment_method", "order_source", "comment")), None)
        num_i = next((i for i, c in enumerate(cols) if c in ("price", "sold", "total_sales", "salary_amount", "dishes",
                                                              "applicants", "unpaid_days", "present_days", "bills",
                                                              "total_price", "rating", "views", "likes", "reviews",
                                                              "salary", "staff", "calls")), None)
        low = q.lower()
        if L.TAMIL_SCRIPT_RE.search(q):      # "அதில் மேனேஜர் யார்?" -> also "... manager ..."
            low += " " + L.tamil_to_english(q).lower()
        selected = list(rows)
        filtered = False
        text_cols = [i for i, c in enumerate(cols) if i != num_i and not re.fullmatch(r"-?[\d.,]+", str(rows[0][i]))]

        def row_text(r):
            return " ".join(str(r[i]) for i in text_cols).lower()

        # filter by words that appear in the row ("athula mutton evlo?", "athula manager yaaru?")
        if text_cols:
            words = [w for w in re.findall(r"[a-z0-9]+", low) if (len(w) >= 3 or w.isdigit()) and w not in FU_STOP]
            if words:
                import difflib
                phrase = " ".join(w for w in words if not w.isdigit())
                exact = [r for r in rows if phrase and phrase in str(r[text_i] if text_i is not None else "").lower()]
                hit = exact or [r for r in rows if all(
                    (w in re.findall(r"[a-z0-9]+", row_text(r))) if w.isdigit() else
                    difflib.get_close_matches(w, re.findall(r"[a-z0-9]+", row_text(r)), n=1, cutoff=0.8)
                    for w in words)]
                if hit:
                    selected, filtered = hit, True
                elif not FU_SORT_HI.search(q) and not FU_SORT_LO.search(q) and not COUNTING_RE.search(q):
                    return None
        # sort: "costliest", "adhigam", "cheapest", "kammi"
        n = None
        m = re.search(r"\b(\d{1,2})\b", q)
        if num_i is not None and (FU_SORT_HI.search(q) or FU_SORT_LO.search(q)):
            def val(r):
                try:
                    return float(str(r[num_i]).replace(",", ""))
                except ValueError:
                    return float("-inf")
            selected = sorted(selected, key=val, reverse=bool(FU_SORT_HI.search(q)))
            n = int(m.group(1)) if m else 1
            selected = selected[:n]
        elif COUNTING_RE.search(q) and not filtered and not re.search(r"price|vilai|rate|விலை", q, re.I):
            count = len(rows)
            return {L.EN: f"There are {count} in that list.", L.TA: f"அந்தப் பட்டியலில் {count} உள்ளன.",
                    L.TANGLISH: f"Antha list la {count} irukku."}[lang]
        if not filtered and n is None:
            return None              # nothing narrowed it down: not a list follow-up after all
        # keep the ORIGINAL list as context, so the next "athula ..." still sees all of it
        self._turn.update(data=True, cols=cols, rows=rows, kind="list")
        self._turn["render"] = lambda lg: self._render_rows(cols, selected, lg)
        self._answer_en = self._render_rows(cols, selected, L.EN)
        return self._render_rows(cols, selected, lang)

    def _ensure_conn(self) -> None:
        """Reconnect if the database connection was dropped (temporary copies are rebuilt per question)."""
        try:
            self.conn.ping(reconnect=False)
        except Exception:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = connect()

    def _log_error(self, question: str, e: Exception) -> None:
        """Full details go to a local file for fixing - never to the vendor."""
        import traceback
        from pathlib import Path
        try:
            p = Path(__file__).parent / "logs" / "errors.log"
            p.parent.mkdir(exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} vendor={self.vendor_id} role={self.role}\n"
                        f"  Q: {question}\n" + "".join(traceback.format_exception(e)) + "\n")
        except Exception:
            pass

    def ask(self, question: str, show_sql: bool = False) -> str:
        self.switch_to = None                    # set when the whole reply is "ask the X tab": the web layer hands over
        L.take_switch()
        L.reset_last()
        self._turn = {}
        self._answer_en = None
        self.last_sql = self.last_english = None
        self._from_rules = False
        question = (question or "").strip()
        if not question:
            return L.msg(f"clarify_{self.role}", getattr(self, "last_lang", L.EN))
        several = self._ask_several(question)
        if several:
            return several
        try:
            answer = self._ask(question, show_sql)
            if not isinstance(answer, str):
                raise TypeError(f"answer was {type(answer).__name__}")
        except Exception as e:      # zero-crash: the vendor never sees an error, only a helpful clarification
            self._log_error(question, e)
            if self.menu:
                self.menu.cancel()  # never leave a half-finished menu change waiting for "yes"
            self._turn = {}
            self._switching = False
            try:
                lang = L.detect(question) if question else L.EN
            except Exception:
                lang = L.EN
            return L.msg(f"clarify_{self.role}", lang)
        if self._turn.get("data"):   # remember this turn for follow-ups
            old = getattr(self, "ctx", {}) or {}
            self.ctx = {"question": self._turn.get("question", question.strip()),
                        "cols": self._turn.get("cols"), "rows": self._turn.get("rows"),
                        "person": self._turn.get("person") or (old.get("person") if self._turn.get("kind") != "list" else None),
                        "dish": self._turn.get("dish") or (old.get("dish") if "dish" not in self._turn else None),
                        "kind": self._turn.get("kind"),
                        # a COUNT question: a following "avanga names enna" turns into the list of this topic
                        "was_count": bool(COUNTING_RE.search(self._turn.get("question", question)))}
        if answer and not getattr(self, "_switching", False):
            # remember the reply in a language-neutral form, so "tamil la sollu" re-renders it cleanly
            if self._turn.get("render"):
                self.last_reply = ("render", self._turn["render"])
            else:
                self.last_reply = ("fixed", L.last_fixed()) if L.last_fixed() else ("text", self._answer_en)
        if not getattr(self, "_switching", False) and not self._turn.get("paged"):
            self._page = None            # "innum kaattu" belongs to the answer just before it
        self._switching = False
        sw = L.take_switch()
        if sw and answer and answer.strip() == sw[0].strip() and sw[1] in C.ROLES and sw[1] != self.role:
            self.switch_to = sw[1]
            return answer
        if answer and getattr(self, "hr", None) and not self.hr.pending:
            nudge = self.hr.result_nudge(getattr(self, "last_lang", L.EN))   # finished interviews with no result yet
            if nudge:
                answer += "\n\n" + nudge
        return answer

    def _ask_several(self, text: str) -> str | None:
        """More than one question in one message: answer each one. None = a single question."""
        if self.vendor_id is None or (self.menu and self.menu.pending) or (getattr(self, "offer", None) and self.offer.pending) \
                or (getattr(self, "hr", None) and self.hr.pending):
            return None
        parts = split_questions(text)
        lang = L.detect(text)
        if len(parts) >= 2 and all(len(p.split()) >= 2 for p in parts):
            if any(looks_like_menu_change(p) for p in parts):
                return None                    # a menu change needs its own Yes / No
            out = [f"{p}\n{self.ask(p)}" for p in parts[:10]]
            if len(parts) > 10:
                out.append({L.EN: "(I answered the first 10. Please send the rest again.)",
                            L.TA: "(முதல் 10 கேள்விகளுக்கு பதில் சொன்னேன். மீதியை மறுபடி அனுப்புங்கள்.)",
                            L.TANGLISH: "(Mudhal 10 ku badhil sonnen. Meedhiya marupadi anuppunga.)"}[lang])
            return "\n\n".join(out)
        if len(re.findall(r"→|->|=>", text)) >= 2 or (len(text.split()) > 30 and len(_ASKING.findall(text)) >= 4):
            return {L.EN: "There are many questions in one line. Please ask them one by one, or put each on its own line.",
                    L.TA: "ஒரே வரியில் பல கேள்விகள் உள்ளன. ஒவ்வொன்றாக கேளுங்கள், அல்லது ஒரு வரிக்கு ஒரு கேள்வி எழுதுங்கள்.",
                    L.TANGLISH: "Ore varila niraya questions irukku. Onnu onna kelunga, illa oru varikku oru question podunga."}[lang]
        return None

    def _next_page(self, page: dict, lang: str, everything: bool) -> str:
        start, limit = 0 if everything else page["next"], None if everything else PAGE_SIZE
        if page.get("part"):                   # a list written by a handler (offers): reads the data again
            self._ensure_conn()
            self._apply_scope()                # this vendor's rows only, also after a reconnect
            self._turn.update(data=True, kind="list", paged=True, question=page["question"])
            last = everything or start + PAGE_SIZE >= page["total"]
            self._page = {"done": True} if last else {**page, "next": start + PAGE_SIZE}
            render = lambda lg: page["part"](lg, start, limit)
            self._turn["render"] = render
            self.last_sql, self._answer_en = "(next part of the previous list)", render(L.EN)
            return render(lang)
        cols, rows = page["cols"], page["rows"]
        self._turn.update(data=True, cols=cols, rows=rows, kind="list", paged=True, question=page["question"])
        self._page = None if everything or start + PAGE_SIZE >= len(rows) else {**page, "next": start + PAGE_SIZE}
        render = lambda lg: self._render_rows(cols, rows, lg, start, limit)
        self._turn["render"] = render
        self.last_sql, self._answer_en = "(next part of the previous list)", render(L.EN)
        return render(lang)

    def _repeat_in(self, target: str) -> str:
        self._switching = True
        self.last_lang = target          # following short replies continue in this language
        kind, value = getattr(self, "last_reply", (None, None))
        if kind == "render" and value:
            try:
                return value(target)
            except Exception:   # e.g. connection gone: fall back to the stored English text
                kind, value = "text", self._answer_en
        if kind == "fixed" and value:
            key, kw = value
            return L.msg(key, target, **kw)
        if kind == "text" and value:
            return value if target == L.EN else self._translate(value, target)
        return L.msg("no_previous", target)

    def _ask(self, question: str, show_sql: bool) -> str:
        if not question:
            return ""
        # "tamil la sollu" -> repeat the previous answer in that language
        target = L.switch_request(question)
        if target:
            return self._repeat_in(target)

        self.prev_lang = getattr(self, "last_lang", L.EN)
        lang = L.detect(question)
        # "yes", "no", "180", "Main Course": too short to tell -> keep the conversation's language
        in_menu_flow = bool(self.menu and self.menu.pending)
        if lang == L.EN and (in_menu_flow or len(question.split()) == 1 or L.is_neutral(question)) \
                and getattr(self, "last_lang", L.EN) != L.EN:
            lang = self.last_lang
        self.last_lang = lang

        # "innum kaattu" / "show more" / "full list" after a long list
        page = getattr(self, "_page", None)
        finished = bool(page and page.get("done"))
        page = None if finished else page
        if page and not in_menu_flow and (MORE_RE.fullmatch(question) or FULL_RE.fullmatch(question)):
            if lang == L.EN and not re.search(r"\bshow\b", question, re.I):       # "full list" says nothing about the language
                lang = self.last_lang = self.prev_lang
            return self._next_page(page, lang, bool(FULL_RE.fullmatch(question)))
        if not page and not in_menu_flow and re.search(r"kaat|more|காட்டு", question, re.I) and MORE_RE.fullmatch(question) \
                and re.match(r"\s*(innum|inum|innu|meedhi|meethi|more|show|மேலும்|இன்னும்|மீதி)", question, re.I) \
                and (finished or len((getattr(self, "ctx", None) or {}).get("rows") or []) > 1):
            return {L.EN: "That is the whole list. There is nothing more.", L.TA: "அவ்வளவுதான், வேறு எதுவும் இல்லை.",
                    L.TANGLISH: "Avlo dhaan, list mudinjuduchu."}[lang]

        # an unfinished menu change (waiting for a price, a Yes/No, ...)
        if self.menu and self.menu.pending:
            waiting = self.menu.pending.waiting
            moved_on = (waiting == "confirm" and not (L.YES_RE.match(question) or L.NO_RE.match(question))) or (
                waiting in ("name", "which", "category", "price")
                and ("?" in question or len(question.split()) > 5 or COUNTING_RE.search(question))) \
                or self.menu.is_new_command(question)
            if moved_on:
                self.menu.cancel()            # vendor moved on to something else: drop the unfinished change
            else:
                # dish/category names are kept as typed; only free-form "what to change" is translated
                english = self._to_english(question, lang) if waiting == "change" else question
                return self.menu.reply(question, english, lang)

        # an unfinished offer (waiting for the type, value, dish, last day, Yes/No)
        if getattr(self, "offer", None) and self.offer.pending:
            waiting = self.offer.pending.waiting
            if lang == L.EN and self.offer.pending.data.get("lang", L.EN) != L.EN:
                lang = self.last_lang = self.offer.pending.data["lang"]     # "Veg Biryani", "10": keep the offer's language
            moved_on = (waiting == "confirm" and not (L.YES_RE.match(question) or L.NO_RE.match(question))) or (
                waiting != "confirm" and (len(question.split()) > 8 or offer_editor.HOWTO.search(question)
                                          or offer_editor.ASKING.search(question) and not re.search(r"\d", question)))
            if moved_on:
                self.offer.cancel()
            else:
                return self.offer.reply(question, lang)

        # an unfinished HR change (waiting for a time, a salary, a Yes/No, ...)
        if self.hr and self.hr.pending:
            waiting = self.hr.pending.waiting
            if lang == L.EN and getattr(self, "prev_lang", L.EN) != L.EN:
                lang = self.last_lang = self.prev_lang                  # "yes", "11 am", "15000": keep the conversation's language
            moved_on = (waiting == "confirm" and not (L.YES_RE.match(question) or L.NO_RE.match(question))) or (
                waiting != "confirm" and (len(question.split()) > 8 or hr_editor.ASKING.search(question)
                                          and not re.search(r"\d", question)))
            if moved_on and self.hr.is_correction(question):
                moved_on = False                       # "sry maidheen is 2": a fix, not a new topic
            if moved_on:
                self.hr.cancel()
            else:
                return self.hr.reply(question, lang)
        polite = L.TANGLISH if lang == L.EN and getattr(self, "prev_lang", L.EN) == L.TANGLISH else (
            L.TA if lang == L.EN and getattr(self, "prev_lang", L.EN) == L.TA else lang)   # keep the conversation's language
        # a name the vendor gives this assistant ("your name is Lov"): saved in a small file, never in the database
        nick_cmd = nicknames.parse(question) if self.vendor_id is not None else None
        if not nick_cmd and getattr(self, "_await_name", False) and nicknames.bare_name(question):
            nick_cmd = ("set", nicknames.bare_name(question))      # the answer to "enna peru vekkalaam?"
        self._await_name = False
        if nick_cmd and polite == L.EN and nicknames.TANGLISH_YOU.search(question):
            polite = L.TANGLISH       # "naa onukuu name vaikaa pora": Tanglish, although "name is lov" looks English
        if nick_cmd:
            self.last_lang = polite   # the next short reply ("lov") continues in this language
        rn = L.ROLE_NAMES[self.role][polite]
        if nick_cmd and nick_cmd[0] == "set":
            nicknames.set_name(self.vendor_id, self.role, nick_cmd[1])
            n = nick_cmd[1]
            return _t3(polite, f"Thank you! From now on my name is {n}. I'm still your {rn}. How can I help you?",
                       f"நன்றி! இனிமேல் என் பெயர் {n}. நான் இன்னும் உங்கள் {rn} தான். என்ன உதவி வேண்டும்?",
                       f"Nandri! Ini en peru {n}. Naan innum unga {rn} dhaan. Enna help venum?")
        if nick_cmd and nick_cmd[0] == "forget":
            nicknames.set_name(self.vendor_id, self.role, None)
            return _t3(polite, f"Okay, I'm back to just '{rn}'.", f"சரி, இனி நான் '{rn}' மட்டுமே.", f"Sari, ini naan '{rn}' dhaan.")
        if nick_cmd and nick_cmd[0] == "ask":
            self._await_name = True
            return _t3(polite, "Sure! What name would you like? Say, for example: \"your name is Lov\".",
                       "சரி! என்ன பெயர் வைக்கலாம்? உதாரணம்: \"உன் பெயர் லவ்\".",
                       "Sari! Enna peru vekkalaam? Udharanam: \"un peru Lov\" nu sollunga.")
        nick = nicknames.get(self.vendor_id, self.role)
        if WHO_RE.fullmatch(question) or nicknames.ASKS_MY_NAME.fullmatch(question) or re.fullmatch(r"\s*(who\s+are\s+(you|u)|what\s+are\s+you|unakku\s+(peru|peyar)\s+enna|un\s+peru\s+enna)\s*[?.!]*\s*", question, re.I):
            shop = self.vendor_name or "your shop"
            if nick and re.search(r"\b(name|peru|peyar|per)\b|பெயர்", question, re.I):
                return _t3(polite, f"My name is {nick}. I'm your {rn} for {shop}.", f"என் பெயர் {nick}. நான் {shop} கடையின் {rn}.",
                           f"En peru {nick}. Naan {shop} oda {rn}.")
            me = f"{nick}, your {rn}" if nick else f"your {rn}"
            return _t3(polite, f"I'm {me}, the assistant for {shop}. I answer only from your own Ziddu data.",
                       f"நான் {nick + ', ' if nick else ''}உங்கள் {rn}, {shop} கடைக்கான உதவியாளர். உங்கள் Ziddu விவரங்களில் இருந்து மட்டுமே பதில் சொல்வேன்.",
                       f"Naan {nick + ', ' if nick else ''}unga {rn}, {shop} ku assistant. Unga Ziddu data la irundhu mattum dhaan badhil solluven.") \
                + "\n\n" + H.help_text(polite, self.role)
        if GREETING_RE.fullmatch(question) or WHO_RE.fullmatch(question):
            if nick:
                return _t3(lang, f"Hello! I'm {nick}, your {L.ROLE_NAMES[self.role][L.EN]}. How can I help you today?",
                           f"வணக்கம்! நான் {nick}, உங்கள் {L.ROLE_NAMES[self.role][L.TA]}. என்ன உதவி வேண்டும் சொல்லுங்கள்?",
                           f"Vanakkam! Naan {nick}, unga {L.ROLE_NAMES[self.role][L.TANGLISH]}. Enna help venum sollunga?")
            return L.msg(f"greeting_{self.role}", lang)
        polite = L.TANGLISH if lang == L.EN and getattr(self, "prev_lang", L.EN) == L.TANGLISH else (
            L.TA if lang == L.EN and getattr(self, "prev_lang", L.EN) == L.TA else lang)   # keep the conversation's language
        if THANKS_RE.search(question) and len(question.split()) <= 5:
            self.last_lang = polite               # "thank you" does not switch a Tanglish talk to English
            return L.msg("thanks", polite)
        if ACK_RE.fullmatch(question):            # "okey", "sari", "hmm" -> offer more help
            self.last_lang = polite
            return L.msg("anything_else", polite)
        if BYE_RE.search(question) and len(question.split()) <= 4:
            return L.msg("bye", polite)

        typed_question = question              # dish names are taken from exactly what was typed
        question = L.fix_spelling(question)   # "shop adress" -> "shop address"
        # friend-style phrases -> the standard question ("inniku vyabaram epdi pochu?" -> "inniku sales evlo?")
        question = L.casual_to_standard_ta(question) if lang == L.TA else L.casual_to_standard(question)

        # bare casual follow-ups (bug 6): "apram?", "vera enna?", "athu mattum thana?"
        if FU_MORE.fullmatch(question):
            return L.msg(f"what_else_{self.role}", polite)
        if FU_THAT_ALL.fullmatch(question):
            rows = (getattr(self, "ctx", None) or {}).get("rows")
            if rows and len(rows) > 1:
                return L.msg("that_all_n", polite, n=len(rows))
            return L.msg("that_all", polite)

        # clearly off-topic (poem, joke, cricket ...): refused at once, the same way every time
        if intents.OFF_TOPIC.search(question) and not DOMAIN_WORDS_RE.search(question):
            return L.msg(f"refusal_{self.role}", lang)

        # follow-ups: "pona maasam?", "athula costliest edhu?", "avaroda attendance?"
        fu = self._followup(question, lang) if self.vendor_id is not None else None
        if fu and fu[0] == "answer":
            self.last_english, self.last_sql = question, "(follow-up: previous list)"
            return fu[1]
        if fu and fu[0] == "rewrite":
            question = fu[1]
        elif self.role == "secretary" and self.vendor_id is not None and BARE_LIST.fullmatch(question):
            # nothing to follow up on: repeat an offers / posts question, otherwise the vendor means the menu
            prev = (getattr(self, "ctx", None) or {}).get("question", "")
            question = prev if re.search(r"\b(offers?|posts?)\b", prev, re.I) else (
                "மெனு உணவு பட்டியல் காட்டு" if lang == L.TA else "menu dishes list kaattu" if lang == L.TANGLISH
                else "show menu dishes list")
        self._turn["question"] = question

        english = self._det_english(question, lang)       # deterministic; the model translation only if needed

        # "2 member hire pannum", "accounting 1 person add pannu", "waitera layoff pannu": asks to DO it, which only the app can
        if self.hr:                                 # test copy: the HR tab really makes the change (after a Yes)
            hr_lang = L.TANGLISH if lang == L.EN and (L.detect(question) == L.TANGLISH or getattr(self, "prev_lang", L.EN) == L.TANGLISH) else lang
            started = self.hr.start(question, hr_lang)
            if started:
                self.last_lang = hr_lang
                return started
        # "oru offer podu", "biryani ku 10% discount podu": a new offer, step by step (Personal Secretary)
        if self.vendor_id is not None and offer_editor.OfferEditor.is_offer_create(question):
            if not getattr(self, "offer", None):
                return L.wrong_role(self.role, "secretary", lang)
            o_lang = L.TANGLISH if lang == L.EN and (L.detect(question) == L.TANGLISH or re.search(r"\b(oru|podu|podanum|poda|ku|kku|venum|pannu|kudu|kudunga|ellaa\w*|naal|vaaram|discount\s+podu)\b", question, re.I)) else lang
            started = self.offer.start(question, o_lang)
            if started:
                self.last_lang = o_lang
                return started
        staff_word = STAFF_WORD_RE.search(question)
        if self.vendor_id is not None and staff_word and not ASKING_RE.search(question):
            kind = "hire_request" if HIRE_RE.search(question) else "layoff_request" if LAYOFF_RE.search(question) else None
            if kind:
                if self.role != "hr":
                    return L.wrong_role(self.role, "hr", lang)
                n = sum(int(x) for x in re.findall(r"\b(\d{1,2})\b", question))
                who = {L.EN: f"{n} people" if n > 1 else "staff", L.TA: f"{n} பேரை" if n else "ஊழியர்களை",
                       L.TANGLISH: f"{n} per" if n else "pudhu staff"}[lang]
                return L.msg(kind, lang, n=who)
        # add / edit / remove a dish
        if (looks_like_menu_change(english) or looks_like_menu_change(question)
                or (self.menu and (self.menu.mentions_change_to_existing_dish(english)
                                   or self.menu.mentions_change_to_existing_dish(question)))):
            if not self.menu:
                if self.vendor_id is not None and self.role not in C.MENU_EDIT_ROLES:
                    return L.wrong_role(self.role, "secretary", lang)   # menu changes: Personal Secretary only
                return L.msg("need_vendor", lang)
            # read by a fixed parser from the typed words: works even when Ollama is not running
            started = self.menu.start(question if lang != L.TA else english, lang, question,
                                      typed=typed_question if lang != L.TA else english)
            if started:
                return started

        # "remove pannanum", "add pannanum", "edit pannanum": a change with no details -> ask which dish
        if self.menu and len(question.split()) <= 4 and not NOT_MENU_RE.search(question) \
                and not COUNTING_RE.search(question) and not ADDED_BEFORE_RE.search(question):
            for action, rx in (("remove", REMOVE_RE), ("add", PLAIN_ADD_RE), ("edit", EDIT_RE)):
                if rx.search(question):
                    # "Remove Paneer Tikka": a dish is named, even if it is not in the menu -> say so
                    if action == "remove" and (self.menu.parse_change(english, typed_question) or {}).get("item"):
                        started = self.menu.start(question, lang, question, typed=typed_question)
                        if started:
                            return started
                    return self.menu.start_blank(action, lang)

        # "staff eppdi hire pannurathu", "how to hire staff": how to do it in the app, not a refusal
        if HOWTO_RE.search(question) and HIRE_TOPIC_RE.search(question) and self.vendor_id is not None:
            return L.msg("howto_hr", lang) if self.role == "hr" else L.wrong_role(self.role, "hr", lang)
        # asked to create/change/delete something that is not a dish -> say so, never pretend
        if (WRITE_REQUEST_RE.search(english) or TANGLISH_WRITE_RE.search(question)) \
                and not QUESTION_RE.search(english) and not CANCELLED_PAST_RE.search(question):
            if getattr(self, "hr", None):          # test copy: the HR tab does make changes
                return hr_editor.HrEditor.help_text(lang)
            return L.msg("only_menu_changes", lang) if self.role in C.MENU_EDIT_ROLES or self.vendor_id is None else L.read_only(self.role, lang)

        # shop profile (address, timings, name, category, status): answered straight from the vendor record
        pkey = intents.profile_key(question, english) if self.vendor_id is not None else None
        powner = intents.PROFILE_OWNER["timings" if pkey.startswith("day_") else pkey] if pkey else None
        if pkey and powner != self.role:
            return L.wrong_role(self.role, powner, lang)
        if pkey:
            self._ensure_conn()
            with self.conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute(f"SELECT business_name, business_category, status, address, working_days, geo_latitude, "
                            f"geo_longitude FROM `{C.DB_NAME}`.vendors WHERE id = %s", (self.vendor_id,))
                v = cur.fetchone() or {}
            self.last_english = english
            self.last_sql = f"(shop profile: {pkey})"
            self._turn["data"] = True
            self._turn["render"] = lambda lg: intents.profile_answer(pkey, v, lg)
            self._answer_en = intents.profile_answer(pkey, v, L.EN)
            return intents.profile_answer(pkey, v, lang)

        # common questions: a fixed, tested query chosen by rules (vendor logins only)
        self._ensure_conn()
        if self.vendor_id is not None:
            try:
                self._apply_scope()
            except pymysql.MySQLError as e:   # fail closed: never answer unscoped
                return L.msg("no_access", lang) + (f"\n[debug: {e}]" if show_sql else "")
        # 1st try: the typed words + a fixed word-by-word English (cannot invent anything).
        # 2nd try (Tanglish only, nothing matched): the model's translation.
        kind, value = self._run_rules(question, english, lang)
        if kind is None and lang == L.TANGLISH and L.detect(question) == L.TANGLISH and self.vendor_id is not None:
            model_english = self._to_english(question, lang)
            if model_english and model_english.lower() != english.lower():
                english = model_english
                kind, value = self._run_rules(question, english, lang)
        if kind == "reply":
            return value
        sql = value if kind == "sql" else None
        self._from_rules = sql is not None
        if sql is None and self.vendor_id is not None:
            # nothing matched for this role: if the words clearly belong to another tab, send them there
            guess = intents.guess_role(question + " " + english)
            if not guess and self.role != "secretary" and intents.SHORT_LIST.fullmatch(question):
                guess = "secretary"           # "list drinks" on another tab: a word of the menu, which only the Secretary can read
            if guess and guess != self.role and not intents.guess_role_has(self.role, question + " " + english):
                return L.wrong_role(self.role, guess, lang)
        if sql is None:
            if self.vendor_id is not None:
                # nothing matched and no business words at all -> refuse, without asking the model (consistent)
                text_all = f"{question} {english}"
                if not (DOMAIN_WORDS_RE.search(text_all) or intents.guess_role_has(self.role, text_all)):
                    return L.msg(f"refusal_{self.role}", lang)
            elif not self._is_relevant(english, question):
                return L.msg(f"refusal_{self.role}", lang)
        if self.vendor_id is None:
            self._apply_scope()
        if sql is None:
            sql = self._make_sql(english)
        err = None
        for attempt in range(2):
            if sql is None:
                return L.msg(f"refusal_{self.role}", lang)
            try:
                sql = validate_sql(sql, self.allowed)      # the model may only use this role's tables
                cols, rows = run_sql(self.conn, sql)
                break
            except (ValueError, pymysql.MySQLError) as e:
                err = str(e)
                if attempt == 0:
                    sql = self._make_sql(english, err, sql)
        else:
            return L.msg(f"clarify_{self.role}", lang) + (f"\n[debug: {err}]" if show_sql else "")
        # a model-written query with a filter that found nothing: maybe the wrong column (role vs staff_type).
        # Ask once more with that hint, and use the new query only if it really finds rows.
        if not self._from_rules and not rows and re.search(r"\bwhere\b", sql, re.I):
            try:
                retry = self._make_sql(english, "the query ran but returned 0 rows - check that the WHERE "
                                                "condition uses the right column and existing values", sql)
                if retry:
                    retry = validate_sql(retry, self.allowed)
                    cols2, rows2 = run_sql(self.conn, retry)
                    if rows2:
                        sql, cols, rows = retry, cols2, rows2
            except (ValueError, pymysql.MySQLError):
                pass
        self.last_sql, self.last_english = sql, english
        answer = self._answer(english, sql, cols, rows, lang, question)
        self.history.append((english, f"```sql\n{sql}\n```"))
        return (f"[SQL] {sql}\n\n" if show_sql else "") + answer


def _t3(lang: str, en: str, ta: str, tg: str) -> str:
    return {L.EN: en, L.TA: ta, L.TANGLISH: tg}[lang]


def main() -> None:
    import argparse
    p = argparse.ArgumentParser(description=f"Vendor SLM - {NAME}")
    p.add_argument("--show-sql", action="store_true", help="print the generated SQL")
    p.add_argument("-q", "--question", help="ask one question and exit")
    p.add_argument("--vendor-id", type=int, help="restrict the assistant to this vendor's data")
    p.add_argument("--role", default=C.DEFAULT_ROLE, choices=list(C.ROLES), help="which manager to talk to")
    a = p.parse_args()

    sec = Secretary(a.vendor_id, a.role)
    if sec.vendor_name:
        print(f"(Serving: {sec.vendor_name}, vendor id {sec.vendor_id})")
    if a.question:
        print(sec.ask(a.question, a.show_sql))
        return
    print(f"{NAME}: {GREETING}\n(type 'exit' to quit)\n")
    while True:
        try:
            q = input("You: ")
        except (EOFError, KeyboardInterrupt):
            break
        if q.strip().lower() in {"exit", "quit", "bye"}:
            print(f"{NAME}: Thank you. Have a productive day.")
            break
        print(f"\n{NAME}: {sec.ask(q, a.show_sql)}\n")


if __name__ == "__main__":
    main()
