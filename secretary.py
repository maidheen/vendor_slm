"""Vendor SLM - the "Personal Secretary".

A small local language model (via Ollama) that answers questions about vendor
data. Pipeline per question:
  1. model writes ONE read-only SELECT (or says the question is out of scope)
  2. the SQL is validated (SELECT only, vendor tables only) and run with a
     read-only DB account that physically cannot see anything else
  3. the model turns the rows into a short, professional answer
"""
from __future__ import annotations

import os
import datetime as dt
import decimal
import re

import pymysql
import understand
import requests
import time

import config as C
import intents
import language as L
import qa_handlers as H
import nicknames
import tanglish_normalizer
import agent_brain
import hr_jobpost
import hr_screens
import hr_quick
import agent_router
import talk_route
import page_reader
import step_interpreter
import conversation
import warmth as W
import smalltalk
import hr_editor
import media_bridge
import offer_editor
from menu_editor import ADDED_BEFORE_RE, EDIT_RE, NOT_MENU_RE, PLAIN_ADD_RE, REMOVE_RE, MenuEditor, looks_like_menu_change

NAME = "Personal Secretary"

# ---- questions no rule understood (the role's refusal / "please rephrase" reply), for adding Tanglish later
import json as _json
import os as _os
import threading as _threading

_UNRECOGNIZED_LOCK = _threading.Lock()


def unrecognized_log_path() -> str:
    return _os.getenv("SLM_UNRECOGNIZED_LOG") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "logs",
                                                               "unrecognized_tanglish.jsonl")


def _fallback_replies(role: str) -> list[str]:
    out = []
    for key in (f"refusal_{role}", f"clarify_{role}"):
        for text in (L.MSG.get(key) or {}).values():
            if isinstance(text, str) and "{" not in text[:60]:
                out.append(text[:60])
    return out


def scrub(query: str) -> str:
    """No personal data in the log: phone numbers / long numbers, e-mail addresses, UPI ids and links are masked."""
    q = re.sub(r"\S+@\S+", "<email>", query or "")
    q = re.sub(r"https?://\S+", "<link>", q)
    q = re.sub(r"(?<!\d)(?:\+?\d[\d\s-]{7,}\d)(?!\d)", "<number>", q)
    return q[:300]


def log_unrecognized(role: str, query: str, answer: str) -> bool:
    """Appends {"timestamp", "role", "lang", "query"} when the answer is the role's generic fallback. True if logged."""
    if not answer or not any(answer.startswith(f) for f in _fallback_replies(role)):
        return False
    entry = {"timestamp": dt.datetime.now().isoformat(timespec="seconds"), "role": role,
             "lang": L.detect(query) if re.search(r"\S", query or "") else L.EN, "query": scrub(query)}
    try:
        path = unrecognized_log_path()
        with _UNRECOGNIZED_LOCK:
            _os.makedirs(_os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(_json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        return False                              # logging never breaks a reply
    return True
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

def _greet_lang(question: str) -> str | None:
    """The language a greeting is said in, from the greeting word itself."""
    q = (question or "").strip().lower()
    if re.search(r"[\u0B80-\u0BFF]", q):
        return L.TA
    if re.match(r"(?:vanakk?am|vannakam|vanakam|hey+|vaanga|vanga|vaango)\b", q):
        return L.TANGLISH
    if re.match(r"(?:hi+|hello+|helo|hlo|hai|hy)[\s,!.]+(?:da|di|dei|machan|machi|nga|anna|akka|pa|ma)\b", q):
        return L.TANGLISH                    # "hi da", "hello nga": a Tanglish word with the hello -> Tanglish
    if re.match(r"(?:hi+|hello+|helo|hlo|hai|hy|good (?:morning|afternoon|evening)|gm)\b", q):
        return L.EN
    return None


GREETING_RE = re.compile(r"^\s*(?:(?:hi+|hello+|helo|hlo|hey+|hai|hy|vanakkam|vanakam|vannakam|vaanga|vanga|vaango|good (morning|afternoon|evening)|"
                         r"gm|who are you)\b|காலை வணக்கம்|மாலை வணக்கம்|வணக்கம்|நீங்கள் யார்|ஹலோ|ஹல்லோ|ஹாய்|ஹாய|ஹை|ஹேய்)"
                         # a voice / casual hello: "ஹலோ.", "hello da", "hi bro", "ஹாய் சார்"
                         r"(?:[\s\W]*(?:da|di|dei|bro|boss|nga|sir|madam|anna|akka|ji|pa|ma|machan|all|there|"
                         r"டா|பா|ங்க|சார்|மா|அண்ணா))*[\s\W]*", re.I)
# handlers that only answer when the question names a staff member / dish / category
_TTS_STRIKE = re.compile(r"~~\s*(?:Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)\s*~~\s*(?:->|→)\s*(?:Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)(?:\s*\(Offer Active\))?")


def clean_tts_text(text: str, lang: str | None = None) -> str:
    """The answer as a phone's TTS should read it: no markdown (**, ###, __, ---, "* ", "• "), and an offer price
    "~~Rs.250~~ -> Rs.200" said in words ("பழைய விலை 250 ரூபாய், இப்போ ஆஃபர் விலை 200 ரூபாய்")."""
    if not text:
        return text or ""
    lang = lang or L.detect(text)

    def strike(m):
        old, new = m.group(1), m.group(2)
        if lang == L.TA:
            return f"பழைய விலை {old} ரூபாய், இப்போ ஆஃபர் விலை {new} ரூபாய்"
        if lang == L.EN:
            return f"was Rs.{old}, now offer price Rs.{new}"
        return f"pazhaya vilai Rs.{old}, ippo offer vilai Rs.{new}"
    t = _TTS_STRIKE.sub(strike, text)
    t = re.sub(r"~~([^~]*)~~", r"\1", t)
    t = re.sub(r"(?m)^\s*(?:-{3,}|_{3,}|\*{3,}|={3,})\s*$", "", t)        # --- rules
    t = re.sub(r"(?m)^\s*#{1,6}\s*", "", t)                                 # ### headings
    t = re.sub(r"(?m)^(\s*)(?:[*•●▪◦]|-(?=\s))\s+", r"\1", t)             # "* ", "• ", "- " bullets
    t = re.sub(r"\*\*|__", "", t)                                           # **bold**, __bold__
    t = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", t)    # *italic*
    t = t.replace("•", "")
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t.strip()


NAME_HANDLERS = {"staff_person", "dish_price", "dish_sold", "category_dishes", "dish_exists", "dish_description", "job_applicants", "joined"}

# ---- bare casual follow-ups ----
WHO_RE = re.compile(r"\s*((unga|un|ungaloda|your|ur)\s+(peru|peyar|per|pēru|name)\s*(enna|ena|sollu)?|what('?s| is)\s+(your|ur|ya)\s+name|who\s+are\s+you|"
                    # shorthand: "nee yru", "ne yru", "yru nee", "who r u", "hu r u", "whos this"
                    r"(nee|ne|ni|neenga|nenga|neega)\s+(yru|yr|yaru|yaaru|yaar|yar|yaro)\s*(da|di|nga|pa|bro)?|"
                    r"(yru|yr|yaru|yaaru|yaar|yar)\s+(nee|ne|ni|neenga|nenga)\s*(da|di|nga|pa|bro)?|"
                    r"(who|hu|hoo)\s+(r|are|ar)\s+(u|you|ya)|who\s*(is|'?s)\s+this|who\s+u|"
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
FU_LIST = re.compile(r"\b(avanga|avangaloda|avangalukku|their|them|they|names?|peru|per|peyar|list|details?|"
                     r"yaa?r[u]?\s+(yaa?ru?|ellam|ellaam)|enna|edhu\s+edhu|ethu\s+ethu|which\s+ones?|who\s+are\s+they|"
                     r"which\s+(bills?|ones?|dishes|items?)|"
                     r"show\s+them|ellaarum|ellarum|kaattu|sollu)\b|அவர்க\S*|பெயர்\S*|பட்டியல்\S*|யார் யார்|"
                     r"எவை எவை|காட்டு\S*|விவர\S*", re.I)        # Tamil words with their endings (பெயர்கள்)
# only "list kaattu" / "list send pannu" / "full list": no topic named at all
BARE_LIST = re.compile(r"(?=.*(\blist\b|பட்டியல்))\s*((full|all|whole|motha|motham|the|me|please|pls|enakku|enaku|antha|andha|"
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
ASKING_MEDIA = media_bridge.ASKING        # a question, not an answer to the poster / video flow
_APP_ONLY_RE = re.compile(
    r"\b(?:timing|timings|hours|time)\b(?:-ai)?.{0,40}?\b(?:change|maath\w*|maatt\w*|update|extend)\b|"
    r"\b(?:change|update|extend)\s+(?:the\s+)?(?:shop\s+)?(?:timing|timings|hours)\b|"
    r"\b(?:offers?|aafar\w*)\b.{0,20}?\b(?:close|stop|end|delete|remove|niruthu\w*)\b|"
    r"\b(?:close|stop|end|delete)\s+(?:the\s+)?(?:running\s+|active\s+)?offers?\b", re.I)
_SHOP_NAME_CHANGE_RE = re.compile(
    r"\b(?:shop|kadai|store|business|hotel)\b.{0,30}\b(?:name|peru|peyar)\b.{0,30}\b(?:change|maath\w*|maatt\w*|math\w*|update|edit|rename)\b|"
    r"\b(?:change|maath\w*|maatt\w*|math\w*|update|edit|rename)\b.{0,25}\b(?:shop|kadai|store|business|hotel)\b.{0,15}\b(?:name|peru|peyar)\b|"
    r"(?:கடை|ஷாப்).{0,25}(?:பெயர்|பேரு|நேம்|நெம்).{0,25}(?:மாத்த|மாற்ற|மாற்று)", re.I)
# "sari enna pannalam", "ippo enna pannanum", "staff kammiya irukku enna pannalam": what should I do now?
_WHAT_NOW_RE = re.compile(r"\W*(?:(?:sari|seri|ok\w*|hmm+|appo|so|boss)\s+)*(?:ippo\s+)?(?:.{0,40}?\s)?(?:naan\s+|naa\s+|naama\s+)?"
                          r"(?:enna|ena)\s+(?:pannalam|pannalaam|pannanum|panlam|seyyalam|seyyanum|pannatum)(?:\W+\w+){0,5}\W*|"
                          r"\W*what\s+(?:should|can)\s+i\s+do(?:\s+now)?\W*|\W*(?:சரி\s+)?என்ன\s+(?:பண்ணலாம்|பண்ணனும்|செய்யலாம்)\W*", re.I)
# a follow-up that points back or leans on the last turn: "athu?", "evlo?", "mutton?", "yaar kitta", "arun ku mattum"
_PRONOUN_OR_SHORT_RE = re.compile(r"\b(athu|atha|athai|athoda|adhu|adha|adhai|avanga\w*|ithu|itha|athula|adhula|mattum|"
                                  r"kitta|evlo|evalo|enna|yaar\w*|eppo|nethu|apram)\b|\?\s*$|அது|அதை|அவங்க", re.I)
# "endha dish nu theriyala nee sollu" while a poster waits for its dish: "you choose", not a new question
_ASK_ME_RE = re.compile(r"\b(theriyala|teriyala|nee\s+sollu|neenga\s+sollunga|nee\s+select|suggest\w*|unga\s+choice|"
                        r"any\s+dish)\b|தெரியல|நீ\s*சொல்லு", re.I)
# a yes word followed by a question back ("sari enna offer?", "ok entha dish ku?"): the vendor asks, not agrees
_ASKS_BACK_RE = re.compile(r"\?|\b(?:enna|ena|entha|endha|ethu|edhu|evlo|eppadi|epdi|which|what|how|yaaru)\b|"
                           r"என்ன|எந்த|எது|எவ்வளவு", re.I)
BARE_NO_RE = re.compile(r"\W*(?:(?:naan|nan|na|நான்)\s+)?(?:no+|cancel|stop|கேன்சல்|nope|nah|no\s+thanks?|not\s+now|illa+|illai|ille|venam|vendam|venaam|vendaam|"
                        r"vaenam|vaendam|venaa|vena|இல்லை|இல்ல|வேண்டாம்|வேணாம்|வேணா|நோ)"
                        # "no vena", "வேணாம் சொன்னேன்", "naan vendaam nu sonnen"
                        r"(?:\s+(?:no|vena|venaa|venam|vendaam|வேணா|வேணாம்|வேண்டாம்))?"
                        r"(?:\s+(?:nu\s+)?(?:sonnen|sonnene|sonnaen|solren|solrene|சொன்னேன்|சொன்னேனே|சொன்னே|சொல்றேன்))?"
                        r"(?:\s+(?:da|bro|boss|pa|ma|nga|sir|thanks?|nandri|ippo|டா|பா|ங்க))?\W*", re.I)
NO_ROWS = {L.EN: "No matching records were found.", L.TA: "பொருந்தும் விவரம் எதுவும் இல்லை.",
           L.TANGLISH: "Match aagura details edhuvum illa."}
# flow steps that take free text ("velaiku olunga varala" as the layoff reason, "price ah 120 aakku" as the change)
FREE_TEXT_STEPS = {"reason", "change", "change_value"}
# steps where a NEW name / free text is typed: never spelling-corrected ("Mushroom Briyani" stays as typed)
VERBATIM_STEPS = FREE_TEXT_STEPS | {"name", "ename", "role", "jrole", "jcity", "category", "add_category", "phone", "cphone"}
# a question word: what makes "today sales evlo" a question and "Chicken 65" an answer inside a flow
FLOW_ASK_RE = re.compile(r"\b(evlo|evvalavu|evalavu|ethana|ethanai|ethanna|enna|ennenna|yaaru|yaar|evvalo|how\s+many|"
                         r"how\s+much|what|which|who|when|show|list|kaattu|kaatu|sollu|count|irukka|irukkaa|"
                         r"irukkanga|irukaanga|peru|per|vandhanga|vanthanga|varala|pending|today|inniku|innaiku|"
                         r"nethu|yesterday|this\s+month|indha\s+maasam|how\s+many|today)\b|\?|எவ்வளவு|எத்தனை|என்ன|"
                         r"காட்டு|யார்|how\s+much|today", re.I)
# "enna problem", "what happened", "why failed": asked right after a poster / video could not be made
WHY_FAILED_RE = re.compile(r"\b(enna\s+(problem|prachanai|prachana|aachu|achu|issue|error)|problem\s+enna|what\s+(happened|went\s+wrong|is\s+the\s+(problem|issue|error))|"
                           r"why\s+(did\s+it\s+)?(fail\w*|not\s+work\w*|error)|why\s+no\s+(video|poster)|y\s+fail\w*|yen\s+(fail\w*|varala|aagala)|"
                           r"enn?a\s+aach(u|chu)|error\s+enna|failed\s+why)\b|என்ன\s*(பிரச்சனை|ஆச்சு|ஆனது)", re.I)
NO_LOGO_RE = re.compile(r"\b(without\s+(a\s+|the\s+)?logo|no\s+logo|skip\s+(the\s+)?logo|logo\s+(venam|vendam|venaam|vendaam|"
                        r"illama|illaama|illamal|illa|not\s+needed|no\s+need|vendaa|paravala|paravaillai)|"
                        r"paravala\s+logo\s+(venam|vendam|venaam)|logo\s+illamal?\s+pannu)\b|லோகோ\s*(வேண்டாம்|இல்லாமல்)", re.I)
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


# (HR) every applicant: "ellaryum kattu", "10aplications kattu", "10 appliants details kudu", "all applicants", "applicants list"
_APPLICANT_WORD = r"(?:\b|(?<=\d))ap+l[a-z]*?(?:cants?|cations?|ants?|iants?)\b"
ALL_APPLICANTS_RE = re.compile(
    rf"{_APPLICANT_WORD}.*\b(kattu|kaattu|kaatu|kudu|kodu|details?|list|show|sollu)\b|"
    rf"\b(all|ellaa?|ellam|ellaame)\s+{_APPLICANT_WORD}|^\W*(?:\d+\s*)?{_APPLICANT_WORD}\W*$|"
    r"^\W*(ellar\w*|ellor\w*|ellaraiy\w*|everyone|everybody)\s+(details?\s+)?(kattu|kaattu|kaatu|kudu|kodu|sollu|show|list)\W*$", re.I)


def split_questions(text: str) -> list[str]:
    """Several questions in one message (one per line, numbered, or each ending in '?') -> the separate questions."""
    parts = []
    for line in text.splitlines():
        line = _ARROW.sub("", re.sub(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+", "", line)).strip()
        parts += [p.strip() for p in re.split(r"(?<=\?)\s+", line) if p.strip(" ?.!\"'")]
    out = []
    for p in parts:
        out += split_inline(p)
    return out


# "inniku sales evlo apram top selling dish ethu", "biryani price enna and active offers enna", "job post podu and candidate add pannu"
_JOINER = re.compile(r"\s*(?:,|;|\?|\s\b(?:and|apram|appuram|aprom|apparam|aprm|koodave|kooda|also|then|matrum)\b)\s*", re.I)
# a piece that can stand alone: it asks something or tells me to do something
_COMPLETE = re.compile(r"\b(evlo|evalo|evvalavu|ethana|ethanai|enna|ena|ethu|edhu|endha|entha|yaaru|yaar|yaarellam|eppo|engey|enga|irukka|iruka|"
                       r"kaattu|kattu|kaatu|sollu|sollunga|kudu|kodu|list|how|what|which|who|when|where|show|tell|give|"
                       r"pannu\w*|pannid\w*|pannanum|podu|podunga|podanum|poda|pottu\w*|add|remove|delete|create|maathu|maattu|set|venum|"
                       r"vandhuchu|vandhaanga|vandhangala|varala)\b|எத்தனை|எவ்வளவு|என்ன|யார்|எது|காட்டு|சொல்லு", re.I)


def split_inline(text: str) -> list[str]:
    """One line with several questions / commands joined by 'and', 'apram', ',', ... -> the pieces.
    A piece that cannot stand alone stays with its neighbour, so "poster and video podu", "cash and upi evlo",
    "Maidheen, Mani and Suhil ku interview" and "Buy 1 Get 1" are kept whole."""
    # "poster and video", "video & poster": one request, never two
    guarded = re.sub(r"\b(posters?|videos?|reels?)\s+(and|&|um|matrum)\s+(?=(posters?|videos?|reels?)\b)",
                     lambda m: m.group(1) + "\x00" + m.group(2) + "\x00", text, flags=re.I)
    if guarded != text:
        return [p.replace("\x00", " ") for p in split_inline(guarded)]
    bits = re.split(f"({_JOINER.pattern})", text, flags=re.I)
    pieces = [(bits[i].strip(), bits[i - 1] if i else "") for i in range(0, len(bits), 2)]   # (piece, joiner before it)
    pieces = [(p, j) for p, j in pieces if p.strip(" .!?")]
    if len(pieces) < 2:
        return [text.strip()]
    merged: list[str] = []
    carry = ""
    for p, j in pieces:
        cur = (carry + (j if j.strip() else " ") + p).strip() if carry else p
        if _COMPLETE.search(p) and len(cur.split()) >= 2:
            merged.append(cur.strip(" .!,;"))
            carry = ""
        else:
            carry = cur                         # waits for the piece that completes it, joined as it was written
    if carry:
        if merged:
            merged[-1] = merged[-1] + " " + carry
        else:
            merged.append(carry)
    if len(merged) < 2:
        return [text.strip()]
    return [re.sub(r"^(?:and|apram|appuram|aprom|apparam|aprm|also|then|matrum)\b[\s,]*", "", m, flags=re.I).strip()
            for m in merged if m.strip()]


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
def _drop_unasked_filters(sql: str, question: str) -> str | None:
    """'... WHERE s.staff_type = 'ziddu' AND s.role LIKE '%cook%' ...' for "anybody working as a cook" ->
    '... WHERE s.role LIKE '%cook%' ...': equality filters on text values the question never mentions are removed.
    Only AND-joined conditions are touched; None when there is nothing to drop."""
    q = (question or "").lower()
    cond = r"`?\w+`?(?:\.`?\w+`?)?\s*=\s*'([^']*)'"
    changed = False

    def drop(m: re.Match) -> str:
        nonlocal changed
        value = m.group(1).lower().replace("_", " ")
        if value and (value in q or value.replace(" ", "") in q.replace(" ", "")):
            return m.group(0)
        changed = True
        return "1=1"
    out = re.sub(cond, drop, sql)
    if not changed or re.search(r"\bOR\b", sql, re.I):            # OR logic: leave the query as the model wrote it
        return None
    out = re.sub(r"\b1=1\s+AND\s+|\s+AND\s+1=1\b", " ", out)
    return re.sub(r"\s{2,}", " ", out).strip()


# question words -> the column / table words that can answer them (for checking a model-written query)
_RELATED = {
    "money": "sales total price amount bills payment", "earn": "sales total price bills", "earning": "sales total bills",
    "make": "sales total bills", "making": "sales total bills", "made": "sales total bills", "income": "sales total bills",
    "revenue": "sales total price bills", "profit": "sales total salary expense", "spend": "salary payment amount",
    "working": "staff role employees", "work": "staff role employees", "worker": "staff role", "workers": "staff role",
    "employee": "staff employees role", "employees": "staff employees", "people": "staff employees applicants",
    "cook": "role staff", "chef": "role staff", "cashier": "role staff", "waiter": "role staff", "manager": "role staff",
    "came": "attendance check", "present": "attendance", "absent": "attendance leave", "customer": "bills reviews",
    "customers": "bills reviews", "paid": "payment paid salary", "pay": "payment salary paid", "cost": "price",
    "costly": "price", "cheap": "price", "expensive": "price", "food": "menu product items", "item": "menu product items",
    "items": "menu product items sold", "dish": "menu product", "dishes": "menu product", "like": "sold rating reviews",
    "popular": "sold rating", "favourite": "sold rating", "favorite": "sold rating", "best": "sold rating",
    "location": "geo address latitude longitude", "where": "address geo", "open": "working days timings status",
    "visit": "visits walkin", "visitors": "visits walkin", "hire": "hiring applicants job", "hiring": "hiring job",
    "job": "hiring job", "jobs": "hiring job", "plan": "plan subscription", "rating": "rating reviews",
    "orders": "bills order", "order": "bills order", "sold": "sold bills", "sell": "sold bills", "selling": "sold bills",
}
_STOPWORDS = set("the a an is are am was were do does did i me my we our us you your what which who whom how many much "
                 "when for of to in on at by with from and or not any anybody anyone someone there this that these those "
                 "be been have has had can could will would shall should please tell show give list all some me as it its "
                 "yet lately recently now today yesterday month week year enna evlo ethana yaaru sollu kaattu".split())


def _model_sql_relevant(question: str, sql: str) -> bool:
    """Does a model-written query read something the question asked about? ("delivery radius" answered with the
    shop's longitude: no). At least one content word of the question (or a word it implies) must appear among the
    query's tables, columns or text values. Rule-based queries are never checked here."""
    import tanglish_normalizer
    q = tanglish_normalizer.normalize(question or "")
    if L.TAMIL_SCRIPT_RE.search(q):
        q += " " + L.tamil_to_english(q)
    words = {w for w in re.findall(r"[a-z]{3,}", q.lower()) if w not in _STOPWORDS}
    if not words:
        return True                                    # nothing to check against (a follow-up): trust the query
    ident = set()
    for tok in re.findall(r"[A-Za-z_]{3,}", sql or ""):
        ident.update(p for p in tok.lower().split("_") if len(p) >= 3)
    want = set(words)
    for w in words:
        want.update(_RELATED.get(w, "").split())
    return any(w[:5] == i[:5] or (len(w) >= 4 and (w in i or i in w)) for w in want for i in ident
               if i not in ("select", "from", "where", "limit", "count", "coalesce", "group", "order", "desc", "and", "sum"))


_model_seen = [0.0, False]


def model_online() -> bool:
    """Is the local model (Ollama) answering? Checked at most every 30 s."""
    now = time.time()
    if now - _model_seen[0] > 30:
        try:
            _model_seen[1] = requests.get(f"{C.OLLAMA_URL}/api/tags", timeout=1.5).status_code == 200
        except requests.RequestException:
            _model_seen[1] = False
        _model_seen[0] = now
    return _model_seen[1]


# "<period> evlo vithathu" with no dish named = the sales total of that period
_SOLD_SEG = (r"(?:(?:intha|indha|inda|ee|this|inniku|innaiku|inaikku|today|nethu|netru|yesterday|pona|last|motham|"
             r"total|maasam|masam|month|vaaram|varam|week|varusam|year)\s+)*(?:evlo|evvalavu|ethana|how\s+much|how\s+many)\s+"
             r"(?:vith\w*|vikk\w*|sold|sale\s+aach\w*|poch\w*)")
# (a follow-up arrives joined to the last topic: "evlo vithathu inniku evlo vithathu")
SOLD_TOTAL_RE = re.compile(rf"^\W*{_SOLD_SEG}(?:\s+{_SOLD_SEG})*(?:\s+(?:boss|da|pa|sollu|sollunga))?\W*$", re.I)


def _period_of(sql: str) -> str:
    """The period a sales query covers, in words the period labels know ('' = all time)."""
    s = sql or ""
    if re.search(r"DATE\(created_at\)\s*=\s*CURDATE\(\)\s*-\s*INTERVAL 1 DAY", s):
        return "yesterday"
    if re.search(r"DATE\(created_at\)\s*=\s*CURDATE\(\)(?!\s*-)", s):
        return "today"
    if "YEARWEEK(created_at, 1) = YEARWEEK(CURDATE(), 1)" in s:
        return "this week"
    if "DATE_FORMAT(CURDATE(), '%Y-%m-01')" in s and "INTERVAL 1 MONTH" not in s:
        return "this month"
    return ""


_model_missing: set[str] = set()      # models Ollama said it does not have: the base model answers instead


def chat(messages: list[dict], temperature: float = 0.1, fmt: str | None = None, model: str | None = None) -> str:
    """model: C.MODEL (ziddu-tanglish) for understanding Tamil / Tanglish; by default C.SQL_MODEL."""
    model = model or C.SQL_MODEL
    model = model if model not in _model_missing else C.BASE_MODEL
    body = {"model": model, "messages": messages, "stream": False, "think": False,
            "options": {"temperature": temperature, "num_ctx": C.OLLAMA_NUM_CTX,
                        "num_predict": 400, "repeat_penalty": 1.15}}   # cap length: no runaway answers
    if fmt:
        body["format"] = fmt
    r = requests.post(f"{C.OLLAMA_URL}/api/chat", timeout=(5, C.OLLAMA_TIMEOUT_S), json=body)
    if r.status_code == 404 and model != C.BASE_MODEL:    # "model not found": ziddu-tanglish not created yet
        _model_missing.add(model)
        body["model"] = C.BASE_MODEL
        r = requests.post(f"{C.OLLAMA_URL}/api/chat", timeout=(5, C.OLLAMA_TIMEOUT_S), json=body)
    r.raise_for_status()
    text = r.json()["message"]["content"]
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


class Secretary:
    def __init__(self, vendor_id: int | None = None, role: str = C.DEFAULT_ROLE):
        """vendor_id=None -> all vendors (local admin CLI). Otherwise only that vendor's data is visible.
        role: one of config.ROLES - this instance can read ONLY that role's tables (no mingling)."""
        role = C.ROLE_ALIASES.get(role, role)
        if role not in C.ROLES:
            raise ValueError(f"Unknown role '{role}'. Use one of: {', '.join(C.ROLES)}")
        self.role = role
        self.allowed = set(C.ROLES[role])
        self.conn = connect()
        self.schema = "\n".join(l for l in load_schema(self.conn).splitlines() if l.split("(")[0] in self.allowed)
        self.columns = {t: c for t, c in load_columns(self.conn).items() if t in self.allowed}
        self.history: list[tuple[str, str]] = []   # (question, answer) for follow-ups
        self.convo: list[tuple[str, str]] = []     # the last 4 turns as the vendor saw them (conversation.py)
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
        self.last_dish = None           # the dish last added / edited / given a poster or video (this conversation)
        self.menu = MenuEditor(self.vendor_id, chat) if (self.vendor_id is not None
                                                         and role in C.MENU_EDIT_ROLES) else None
        self.last_answer: str | None = None
        # HR changes by chat: HR tab only, and only on the test copy of the database (config.HR_EDIT_DB)
        self.hr = hr_editor.HrEditor(self.vendor_id) if (self.vendor_id is not None and role == "hr" and hr_editor.enabled()) else None
        # offers by chat: Marketing Manager and Personal Secretary (master)
        self.offer = offer_editor.OfferEditor(self.vendor_id) if (self.vendor_id is not None and role in C.MEDIA_ROLES) else None
        # offer poster / video, asked step by step when a detail is missing: Personal Secretary only
        self.media_flow = media_bridge.OfferMediaFlow(self.vendor_id) \
            if (self.vendor_id is not None and role in C.MEDIA_ROLES) else None
        if self.media_flow and self.menu:            # a dish missing from the menu is added with the menu editor
            self.media_flow.adder, self.media_flow.categories = self.menu.add_dish, self.menu.categories

    @property
    def awaiting_confirm(self) -> bool:
        return bool(self.menu and self.menu.awaiting_confirm) or bool(getattr(self, "hr", None) and self.hr.awaiting_confirm) \
            or bool(getattr(self, "offer", None) and self.offer.awaiting_confirm) \
            or bool(getattr(self, "media_flow", None) and self.media_flow.awaiting_yes_no) \
            or bool(getattr(self, "_media_confirm", None)) \
            or bool((getattr(self, "_next", None) or {}).get("idea"))       # "... offer poster podalaama? (Yes / No)"

    @property
    def form_data(self) -> dict | None:
        """The step-by-step change being filled in (dish, offer, job post, leave, ...), for the app's live form; else None."""
        mf = getattr(self, "media_flow", None)
        if mf and mf.pending:
            return mf.form_data()            # offer poster / video: {"form_type": "offer_media", ...}
        mc = getattr(self, "_media_confirm", None)
        if mc:                               # one-sentence request said back, waiting for Yes / No
            return {"form_type": "offer_media", "fields": {"dish": mc.get("dish"), "media_type": mc.get("kind"),
                    "offer": media_bridge.offer_label(mc), "discount": mc.get("discount"), "offer_text": mc.get("offer_text"),
                    "format": mc.get("format"), "new_dish": None}, "step": "confirm", "completed": True}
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

    def take_media(self) -> dict | None:
        """{"type": "poster" | "video", "url": ...} made by the last question (handed out once), or None."""
        m, self.last_media = getattr(self, "last_media", None), None
        return m

    def take_media_items(self) -> list[dict]:
        """Every poster / video made by the last question ("poster and video": both), handed out once."""
        items, self.last_media_items = list(getattr(self, "last_media_items", None) or []), []
        return items

    def _media(self, cmd: dict, lang: str, ask_first: bool = False) -> str:
        """An offer poster / video, made by the Poster / Video microservices (Personal Secretary only).
        ask_first: a whole request in one sentence ("chicken biryani ku 20% video") is said back and made only after
        a Yes - a misheard voice request must never become a wrong poster."""
        if self.role not in C.MEDIA_ROLES:
            return L.wrong_role(self.role, "marketing", lang)      # Marketing Manager owns AI poster / video
        self.last_english, self.last_sql = None, f"(media: {cmd['kind']})"
        if not media_bridge.is_complete(cmd):
            # a detail is missing ("offer poster podu"): ask for it step by step
            mf = getattr(self, "media_flow", None)
            # no dish named ("video create pannu", "idhukku video podu"): offer the dish just worked on
            last = getattr(self, "last_dish", None) if not cmd.get("dish") else None
            return self._media_flow_result(mf.start("", lang, cmd, last_dish=last), lang) if mf \
                else media_bridge.need_details_text(cmd, lang)
        mb = media_bridge.bridge()
        mf = getattr(self, "media_flow", None)
        if mf:
            mf.last_offer = {"discount": cmd.get("discount"), "offer_text": cmd.get("offer_text")}
        menu_name = None
        if mf and not (mf.pending and mf.pending.get("added")) and not cmd.get("on_menu"):
            try:
                # "Chicken Biryani Vassu" (voice talk stuck to the name): the menu dish inside it, not a new dish
                cmd["dish"] = mf._menu_dish_in(cmd["dish"], cmd["dish"]) or cmd["dish"]
                on_menu = mb.find_dish(self.vendor_id, cmd["dish"])
            except Exception:
                on_menu = True                       # menu not readable here: the service checks the dish itself
            if on_menu is None:                      # not on the menu: offer to add it, then make the poster / video
                return self._media_flow_result(mf.start_add(cmd, lang), lang)
            if isinstance(on_menu, dict):
                menu_name = on_menu.get("product_name")
                disc_r, txt_r, _ = media_bridge.resolve_price_offer(
                    on_menu.get("price"), cmd.get("discount"), cmd.get("offer_text"),
                    getattr(self, "_raw_media_text", "") or "")
                cmd["discount"], cmd["offer_text"] = disc_r, txt_r
        if ask_first:
            dish = menu_name or cmd["dish"]
            what = {"poster": "poster", "video": "video", "both": "poster + video"}[cmd["kind"]]
            line = " - ".join(x for x in (dish, media_bridge.offer_label(cmd), what) if x)
            self._media_confirm = dict(cmd, dish=dish, lang=lang, on_menu=True)   # checked (or just added): not again
            return _t3(lang, f"I understood: {line}. Shall I create it? (Yes / No)",
                       f"நான் புரிஞ்சுக்கிட்டது: {line}. உருவாக்கவா? (ஆமா / வேண்டாம்)",
                       f"Naan purinjadhu: {line}. Create pannava? (Yes / No)")
        kinds = ["poster", "video"] if cmd["kind"] == "both" else [cmd["kind"]]   # "poster and video": both, poster first
        texts, items, failed = [], [], None
        for kind in kinds:
            if kind == "poster":
                res = mb.create_offer_poster(self.vendor_id, cmd["dish"], cmd.get("discount"), cmd.get("language") or lang,
                                             cmd.get("format"), reply_lang=lang, offer_text=cmd.get("offer_text"))
            else:
                res = mb.create_offer_video(self.vendor_id, cmd["dish"], cmd.get("discount"), lang,
                                            offer_text=cmd.get("offer_text"))
            texts.append(res["text"])
            if res.get("media"):
                items.append(res["media"])
            if not res.get("ok"):
                failed = {"kind": kind, "dish": cmd["dish"], "text": res["text"], "reason": res.get("reason"),
                          "cmd": dict(cmd, kind=kind)}
        # kept for "enna problem" right after a failure; a success clears it
        self._last_error = failed
        if items:                                    # remembered for a later "video create pannu" with no dish
            self.last_dish = menu_name or (items[0].get("refresh") or {}).get("dish") or cmd["dish"]
            if self.vendor_id and (cmd.get("discount") or cmd.get("offer_text")):
                offer_editor.sync_offer_to_menu(self.vendor_id, self.last_dish, cmd.get("discount"), cmd.get("offer_text"))
        self.last_media = items[0] if items else None
        self.last_media_items = items
        return "\n\n".join(texts)

    def _media_flow_result(self, res: dict, lang: str) -> str:
        """One step of the guided offer poster / video (media_bridge.OfferMediaFlow)."""
        self.last_english, self.last_sql = None, "(media: guided offer)"
        note = res.get("note")                       # "Done! 'Peking Duck' is now on your menu ..."
        if "generate" in res:                        # the last answer: said back first, made only after Yes
            made = self._media(res["generate"], lang, ask_first=not res.get("direct"))
            if getattr(self, "_media_confirm", None) and getattr(self, "media_flow", None):
                self.media_flow.pending = None       # the steps are done: only the Yes / No is open now
            return f"{note}\n{made}" if note else made
        if note and res.get("text"):
            return f"{note}\n{res['text']}"
        if res.get("cancelled") and res.get("error"):    # e.g. the dish could not be added to the menu
            self._last_error = {"kind": "menu", "dish": res.get("dish"), "text": res["cancelled"], "reason": res["error"]}
        if res.get("idea_please"):                   # "endha dish nu theriyala, nee sollu": an idea from the data
            idea = self._offer_idea("offer idea sollu", lang)
            if idea:
                return idea
        if "app_offer" in res:                       # only an offer in the app, no poster / video: offer_editor
            dish = res.get("app_offer")
            text = res.get("app_offer_cmd") or (
                f"{dish} ku offer podu" if dish else "ellaa items ku offer podu" if res.get("whole_menu")
                else "oru offer podu")
            started = self.offer.start(text, lang) if getattr(self, "offer", None) else None
            if started and res.get("offer_type_reply") and self.offer.pending:
                return self.offer.reply(res["offer_type_reply"], lang)     # "fixed": answers the type question
            return started or L.msg("anything_else", lang)
        return res.get("text") or res.get("cancelled") or ""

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
            if not intents._time_filter(tt, "created_at"):         # a follow-up kept the last period: label it so
                tt += " " + _period_of(sql)
            render = lambda lg: intents.sales_sentence(tt, *rows[0], lg)
        elif len(rows) == 1 and intents.count_sentence(cols, rows[0], L.EN):   # counts: fixed, clear wording
            render = lambda lg: intents.count_sentence(cols, rows[0], lg)
        elif len(rows) > 1 or getattr(self, "_from_rules", False):   # lists (even of 1) come straight from data
            rules = getattr(self, "_from_rules", False)
            best = self._best_label(sql, cols, rows, original) if rules else None
            if not best and "menu_items" in sql.lower() and "product_name" in cols and "price" in cols:
                with self.conn.cursor() as cur:
                    rows = H.apply_active_offers_to_rows(cur, cols, rows)
            limit = None
            render = lambda lg: self._render_rows(cols, rows, lg, 0, limit, best)
            where = re.search(r"\bWHERE (.*?) (?:GROUP|ORDER) BY", sql) if {"present_days", "unpaid_days", "check_in"} & set(cols) else None
            if rules and where:                              # days without a check-in are only assumed to be worked
                with self.conn.cursor() as cur:
                    notes = {lg: H.checkin_note(cur, lg, where.group(1)) for lg in (L.EN, L.TA, L.TANGLISH)}
                plain = render
                render = lambda lg: plain(lg) + notes[lg]
        if render and len(rows) == 1:
            render = self._warm_rule(sql, cols, rows[0], render)
        if render:
            self._turn["render"] = render       # "tamil la sollu" rebuilds the same answer, no model translation
            self._answer_en = render(L.EN)
            return render(lang)
        table = " | ".join(cols) + "\n" + "\n".join(" | ".join(r) for r in rows) if rows else "(no rows)"
        system = (
            f"You are the {NAME}, a warm and trusted business partner of a small restaurant owner in Tamil Nadu. "
            "Answer the question using ONLY the query result given, like a friendly human assistant talking - "
            "never like a database. Start with the key fact, in plain words. Then, only if it helps, add ONE short, "
            "useful next step (for example offering to show a list). Reply in 2 to 4 short sentences that sound "
            "natural when read aloud: no tables, no bullet points, no markdown. Copy every number, name and amount "
            "exactly from the result and never write a number that is not in it (no totals or percentages you work "
            "out yourself). Use rupees (Rs.) for money. If there are no rows, say kindly that no matching records "
            "were found. Do not mention SQL, tables, queries or databases. Do not invent data. Do not discuss "
            "unrelated topics. You can only READ information: never say that anything was added, created, changed "
            "or deleted."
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
        # clean-Tamil guarantee: Tamil script never comes from the model - the verified values are rendered with
        # the fixed Tamil labels instead ("tamil la sollu" later does the same)
        self._turn["render"] = lambda lg, e=english: e if lg == L.EN else (
            self._render_single(cols, rows[0], lg) if rows else NO_ROWS[lg])
        if lang == L.TA:
            return self._render_single(cols, rows[0], L.TA) if rows else NO_ROWS[L.TA]
        # facts first in English (most reliable), then rewrite in the vendor's language
        if lang == L.EN:
            return english
        translated = self._translate(english, lang)
        if L.TAMIL_SCRIPT_RE.search(translated or "") or not (translated or "").strip() or (
                rows and not self._numbers_ok(translated, rows)):
            # Tamil script (or nothing, or a wrong number) from the model: the verified values, fixed wording
            return self._render_single(cols, rows[0], lang) if rows else NO_ROWS[lang]
        return translated

    # ---------------------------------------------------------------- warm, business-partner layer (warmth.py)
    def _warmed(self, render, build):
        """render(lg) followed by the insight / next step that build(cursor) returns. Never in a multi-question
        reply (each part stays short), never for the all-vendor admin view, and a failure keeps the plain answer."""
        if getattr(self, "_in_several", False) or self.vendor_id is None:
            return render
        try:
            self._ensure_conn()
            with self.conn.cursor() as cur:
                w = build(cur)
        except Exception as e:
            self._log_error("(warm layer)", e)
            return render
        if not w:
            return render
        # a person says the same tip once: "But overall you made Rs.70,196..." after every sales answer reads like a robot
        try:
            said_key = w.extra(L.EN)
        except Exception:
            said_key = None
        said = self.__dict__.setdefault("_warm_said", [])
        if said_key and said_key in said:
            return render
        if said_key:
            said.append(said_key)
            del said[:-6]
        self._turn["next"] = w.next

        def out(lg: str) -> str:
            base = render(lg)
            try:
                extra = w.extra(lg)
            except Exception:
                return base
            if not extra:
                return base
            if "\n" in base and not extra.startswith("\n"):     # after a list: the comment on its own line
                extra = "\n" + extra.lstrip()
            return base + extra
        return out

    def _warm_rule(self, sql: str, cols: list[str], row: tuple, render):
        """Fixed-query answers: sales totals (Sales), staff count (HR), pending money (Accounting)."""
        if self.role in ("sales", "marketing") and cols == ["bills", "total_sales"]:
            return self._warmed(render, lambda cur: W.sales_total(cur, sql, *row))
        if self.role == "hr" and cols == ["staff"]:
            return self._warmed(render, lambda cur: W.staff_overview(cur, int(float(row[0] or 0))))
        if self.role == "accounting" and cols == ["pending_bills", "pending_amount"]:
            return self._warmed(render, lambda cur: W.pending(cur, *row))
        return render

    def _warm_handler(self, name: str, kw: dict, run):
        """Python-handler answers: staff list / attendance (HR), accounts (Accounting), profile (Admin), offers."""
        if self.role == "hr" and name == "staff_list":
            return self._warmed(run, lambda cur: W.staff_overview(cur))
        if self.role == "hr" and name == "attendance_day":
            return self._warmed(run, lambda cur: W.staff_overview(cur, with_today=False))
        if self.role == "accounting" and name == "accounts_summary":
            return self._warmed(run, lambda cur: W.accounts(cur))
        if self.role == "admin" and name == "profile_status":
            def build(cur):
                text = run(L.EN)
                if "\n- " not in text:
                    return None
                missing = re.findall(r"^- (.+?): missing$", text, re.M)
                prof = dict(self._turn.get("profile") or {})
                if not prof.get("business_name"):
                    prof["business_name"] = (H._rows(cur, "SELECT business_name FROM vendors LIMIT 1") or [[None]])[0][0]
                return W.profile(prof, "Verification" not in missing, missing)
            return self._warmed(run, build)
        if self.role == "secretary" and name == "offers" and kw.get("which") == "active":
            def offer_warm(cur):
                en = run(L.EN)
                block = en.split("\n\n")[0]                   # the active offers, not the ended ones
                dishes = {d.strip() for d in re.findall(r"^\d+\. .+? - (.+?) \(till ", block, re.M)}
                if len(dishes) == 1:                          # "seri offer ready pannu" next means this dish
                    self.last_dish = dishes.pop()
                return W.offers(0 if re.search(r"no active offers", en, re.I) else 1)
            return self._warmed(run, offer_warm)
        return run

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
                    return H.compare_months(cur, lg, kw.get("back", 0))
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
                if name == "attendance_day":
                    return H.attendance_day(cur, lg, kw["cond"], intents.period_label(
                        typed, lg, {"en": "Today", "ta": "இன்று", "tanglish": "Inniku"}), kw.get("mode", "present"))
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
                if name == "bank_balance":
                    return H.bank_balance(lg)
                if name in ("accounts_summary", "account_status"):
                    return getattr(H, name)(cur, lg)
                if name == "profit_info":
                    return H.profit_info(cur, lg, kw["cond"], intents.period_label(typed, lg, all_time))
                if name == "vendor_id":
                    nm = (H._rows(cur, "SELECT business_name FROM vendors LIMIT 1") or [[None]])[0][0] or ""
                    shop = f" ({nm})" if nm else ""
                    return H._t(lg, f"Your vendor ID is {self.vendor_id}{shop}.", f"உங்கள் விற்பனையாளர் எண் {self.vendor_id}{shop}.",
                                f"Unga vendor ID {self.vendor_id}{shop}.")
                if name == "profile_status":
                    if "profile" not in self._turn:
                        try:
                            self._turn["profile"] = media_bridge.bridge().vendor_profile(self.vendor_id)
                        except Exception:
                            self._turn["profile"] = None
                    prof = dict(self._turn["profile"] or {})
                    prof["status"] = (H._rows(cur, "SELECT status FROM vendors LIMIT 1") or [[None]])[0][0]
                    return H.profile_status(lg, prof)
                if name in ("daily_summary", "campaign_analytics", "bill_priority", "risk_radar", "expenses_summary"):
                    return getattr(H, name)(cur, lg)
                if name == "how_to_check":
                    return H.how_to_check(lg, self.role)
                if name == "priority_plan":
                    out, top_dish = H.priority_plan(cur, lg)
                    cmd = f"{top_dish} ku 15% offer poster podu"
                    self._turn["next"] = {"role": "secretary", "idea": True, "do": {L.EN: cmd, L.TA: cmd, L.TANGLISH: cmd}}
                    return out
                if name == "feedback_reply":
                    return H.feedback_reply(cur, lg, kw.get("cond"))
                if name == "reviews_summary":
                    return H.reviews_summary(cur, lg, kw.get("cond"))
                if name == "shop_ratings":
                    return H.shop_ratings(cur, lg)
                if name == "salary_breakdown":
                    self._turn["kind"] = "person"
                    return H.salary_breakdown(cur, text, lg, kw.get("cond"),
                                              intents.period_label(typed, lg, this_month), ctx=self._turn)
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
                    answer, _total = H.offers(cur, lg, kw["which"], kw["count"], text, 0, None)
                    return answer
            return None

        try:
            answer = run(lang)
            if answer is not None:
                warmed = self._warm_handler(name, kw, run)
                if warmed is not run:
                    run, answer = warmed, warmed(lang)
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
        if self.role == "marketing" and SOLD_TOTAL_RE.match(question):
            # "intha maasam evlo vithathu": no dish named = that period's sales (never left to the model's guess)
            tf = intents._time_filter(intents.time_text(question, english), "created_at")
            self.last_english = english
            return "sql", (f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills "
                           f"WHERE {PAID}" + (f" AND {tf[0]}" if tf else ""))
        while True:
            sql = intents.match(question, english, skip)
            if sql is None:
                return None, None
            allowed_roles = intents.owner(sql, text)
            if self.role != "secretary" and self.role not in allowed_roles:
                if self.role == "marketing" and isinstance(sql, tuple) and sql[1] in ("staff_person", "salary_breakdown", "salary_due"):
                    return "reply", L.wrong_role(self.role, "hr", lang)
                if isinstance(sql, tuple) and sql[1] in NAME_HANDLERS:
                    if self.role != "hr" and sql[1] == "staff_person" and (intents.LEAVE.search(text) or intents.ATTENDANCE.search(text)) and not intents.REVIEWS.search(text):
                        return "reply", L.wrong_role(self.role, "hr", lang)
                    if sql[1] == "dish_price" and re.search(r"\b(price|vilai|rate|cost)\b|விலை|ரேட்", text, re.I):
                        return "reply", L.wrong_role(self.role, "admin", lang)
                    # needs a staff / dish name and reads another role's tables: never run it here, try the
                    # next rule ("endha naal la sales adhigam" is a sales question, not about a person)
                    skip.add(sql[1])
                    continue
                target = "marketing" if allowed_roles == {"marketing", "accounting"} else sorted(allowed_roles)[0]
                return "reply", L.wrong_role(self.role, target, lang)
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
                    {"role": "user", "content": L.gloss(text)}], 0.0, model=C.MODEL)   # ziddu-tanglish: the glossary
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

        # plan follow-up: "en plan enna" -> "eppo mudiyum" = when does it expire
        if re.search(r"\bplan|subscription|பிளான்", prev, re.I) and len(words) <= 4 and re.search(
                r"\b(?:eppo|epo|eppa|when|ennaikku|ennikku)\b.*\b(?:mudiy\w*|expire\w*|end\w*|mudinj\w*)\b|எப்போ\s*முடி\S*", q, re.I):
            return ("rewrite", "when does my plan expire")
        # a short "who has the most?" right after a list = inside that list ("yaarukku adhigam", "edhu kammi")
        if ctx.get("rows") and not FU_REF.search(q) and re.fullmatch(
                r"\s*(?:(?:yaar\w*|edhu|ethu|which|who)\s+(?:has\s+(?:the\s+)?)?(?:adhigam|athigam|most|highest|kammi|least|lowest)|"
                r"(?:adhigam|athigam|kammi)\s+(?:yaar\w*|edhu|ethu)|(?:யாருக்கு|எது)\s*(?:அதிகம்|கம்மி|குறைவு))"
                r"(?:\s+(?:irukku|da|nga|boss|pa))?\s*[?.!]*\s*", q, re.I):
            ans = self._answer_from_list("athula " + q, ctx["cols"], ctx["rows"], lang)
            if ans:
                return ("answer", ans)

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

    def _own_words(self) -> set[str]:
        """This vendor's own words (lower case) from the tables this role may read: menu dish words (4+ letters) and
        staff / applicant names (3+ letters: "Rif"). They keep their spelling and a case ending is cut from them ("Arunkuu" -> "Arun kuu").
        Cached for two minutes; nothing (fail closed) when the role cannot see a table or the database is down."""
        import time
        cached = getattr(self, "_own_words_cache", None)
        if cached and time.time() - cached[0] < 120:
            return cached[1]
        words: set[str] = set()
        if self.vendor_id is not None:
            try:
                self._ensure_conn()
                self._apply_scope()
                with self.conn.cursor() as cur:
                    for table, col in (("menu_items", "product_name"), ("employees", "name")):
                        if table in getattr(self, "columns", {}):
                            cur.execute(f"SELECT `{col}` FROM `{table}`")
                            for r in cur.fetchall() or []:
                                v = r.get(col) if isinstance(r, dict) else r[0]
                                words |= {w for w in re.findall(r"[a-z]+", str(v or "").lower())
                                          if len(w) >= (3 if table == "employees" else 4)}
            except Exception:
                words = set()
            mf = getattr(self, "media_flow", None)     # the menu the poster / video flow matches dishes on
            if mf:
                try:
                    words |= {w for r in mf.mb.menu_items(self.vendor_id) for w in
                              re.findall(r"[a-z]+", str(r.get("product_name") or "").lower()) if len(w) >= 4}
                except Exception:
                    pass
        self._own_words_cache = (time.time(), words)
        return words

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

    def _db_reachable(self) -> bool:
        """False only when the vendor's database really cannot be reached (a test's mock connection is left alone)."""
        conn = getattr(self, "conn", None)
        if self.vendor_id is None or conn is None or not hasattr(conn, "ping"):
            return True
        try:
            conn.ping(reconnect=False)
            return True
        except Exception:
            pass
        try:
            self.conn = connect()
            return True
        except Exception as e:
            self._log_error("(database reconnect)", e)
            return False

    def _log_error(self, question: str, e: Exception) -> None:
        """Full details go to a local file for fixing - never to the vendor."""
        self._had_error = True              # this turn hit an error: no agent-brain retry on top of it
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

    def ask(self, question: str, show_sql: bool = False, lang: str | None = None, page_context: str | None = None) -> str:
        """lang: answer in this language whatever the words look like (a suggestion accepted in another tab).
        The vendor's question and the answer are remembered (last 4 turns) for follow-ups."""
        depth = getattr(self, "_depth", 0)
        self._depth = depth + 1
        if depth == 0:
            self._resolved_question = None
            self._had_error = False
            self._force_lang = None
            self.ui = {}                         # the app's screen / action fields for this answer (web.answer)
            if page_context is not None:         # the screen the app has open now ("" / unknown = none)
                self.page_context = page_context if page_context in page_reader.PAGES else None
            if getattr(self, "hr", None):
                self.hr.screen = None
            if not self._db_reachable():         # never a wrong hand-over / "didn't get it" when the data is down
                self._depth = depth
                self.switch_to = self.switch_question = None
                lang_now = L.TA if L.TAMIL_SCRIPT_RE.search(question or "") else self._talk_lang(question)
                self.last_lang, self.last_sql, self.last_english = lang_now, "(database unreachable)", None
                return L.spoken_tamil(_t3(lang_now, "Sorry boss, I can't reach the shop data right now. Nothing was changed - "
                                                    "please try again in a minute.",
                                          "சாரி பாஸ், இப்போ கடை டேட்டாவை எடுக்க முடியல. எதுவும் மாத்தல - "
                                          "ஒரு நிமிஷம் கழிச்சு மறுபடி கேளுங்க.",
                                          "Sorry boss, ippo kadai data va edukka mudiyala. Edhuvum maathala - "
                                          "oru nimisham kazhichu marubadi kelunga."))
        try:
            routed = self._talk_route(question) if depth == 0 else None
            if routed and routed[0] == "REWRITE":           # "post podanum" in HR = a new job post
                if lang is None and L.TAMIL_SCRIPT_RE.search(question or ""):
                    lang = L.TA                             # "ஜாப் போஸ்ட் போடணும்": the flow talks Tamil
                question, routed = routed[2], None
            hr_ui = routed[0] if routed else (self._can_do(question) or self._read_page(question) or self._hr_quick(question)
                     or self._hr_screen(question)) if depth == 0 else None
            if hr_ui is not None:                # answered here at once: no hand-over left from an earlier turn
                self.switch_to = self.switch_question = None
                if routed and routed[1]:          # "HR manager kitta pesnum": that manager's tab takes over
                    self.switch_to, self.switch_question, self.switch_lang = routed[1], routed[2], self.last_lang
            answer = hr_ui if hr_ui is not None else self._ask_turn(question, show_sql, lang)
            if depth == 0 and hr_ui is None:
                retried = self._tamil_retry(question, answer, show_sql)
                if retried == answer:            # the Latin re-read answered it: the first miss must not undo that
                    answer = self._understand(question, answer)
                else:
                    answer = retried
                answer = self._semantic_on_miss(question, answer)
                answer = self._brain_on_miss(question, answer)
                answer = self._short_follow_up_miss(question, answer)
        finally:
            self._depth = depth
        if depth == 0:
            self._set_screen(question)
            resolved = self.__dict__.pop("_resolved_question", None)
            if resolved and getattr(self, "switch_to", None) and not getattr(self, "switch_question", None):
                self.switch_question = resolved      # the other tab gets "Chicken biriyani ku ...", not "athukku ..."
            answer = L.spoken_tamil(answer)          # every Tamil answer in spoken, colleague-style Tamil
            conversation.remember(self.convo, question, answer)
        return answer

    # ---------------------------------------------------------------- mobile app screens (hr_screens.py)
    _PAY_SCREEN_RE = re.compile(r"attendance|atendans|present|absent|varala|salary|salari|selary|sambalam|"
                                r"அட்டெண்டன்ஸ்|அட்டென்டன்ஸ்|வருகை|வரல|சேலரி|சம்பளம்", re.I)

    def _can_do(self, question: str) -> str | None:
        """"nee enna pannuva?" = "naa unkitta ennalam kekalam?": the same warm "Naan idhellaam pannuven boss" reply."""
        if self._busy() or getattr(self, "_media_confirm", None) or not L.CAN_DO_RE.search(question or "") \
                or len((question or "").split()) > 9:
            return None
        lang = L.TA if (L.TAMIL_SCRIPT_RE.search(question) or self._talk_lang(question) == L.TANGLISH) else L.EN
        self.last_lang, self.last_sql, self.last_english = lang, "(help: what I do)", None
        return L.CAN_DO.get(self.role, L.CAN_DO["secretary"]).get(lang) or L.CAN_DO["secretary"][L.TA]

    def _talk_route(self, question: str):
        """Switch / stay / go back (agent_router.py), who are you, talk to the X manager, a new job post (talk_route.py)."""
        self.switch_kind = self.switch_sales = None
        lang = L.TA if (L.TAMIL_SCRIPT_RE.search(question or "") or self._talk_lang(question) == L.TANGLISH) else L.EN
        got = self._agent_command(question, lang)          # 1. switch  2. stay: even in the middle of a flow
        if got:
            self.last_sql, self.last_english = "(talk: agent command)", None
            return got
        if self._busy() or getattr(self, "_media_confirm", None):
            return None
        try:                                     # a nickname the vendor gave: the old reply says it ("Naan Lov ...")
            named = bool(nicknames.get(self.vendor_id, self.role) or nicknames.parse(question or ""))
        except Exception:
            named = False
        got = talk_route.route(self.role, tanglish_normalizer.fix_voice_words(question or ""), lang, identity_ok=not named)
        if got and got[0] != "REWRITE":
            self.last_lang, self.last_sql, self.last_english = lang, "(talk: route)", None
            if got[1]:                                      # a hand-over: asked for by name, or a job post outside HR
                self.switch_kind = "manual" if talk_route.wanted_manager(question or "") else "auto"
            return got
        if got:                                             # ("REWRITE", None, new question): asked again as that
            return got
        owner = agent_router.task_owner(self.role, question) if getattr(self, "delegate_tasks", False) else None
        if owner and owner != self.role:                    # 3. the task's owner takes it, with the request as said
            self.switch_kind = "auto"
            self.last_lang, self.last_sql, self.last_english = lang, "(talk: task owner)", None
            return talk_route.handoff(owner, lang), owner, question
        return None

    def _agent_command(self, question: str, lang: str):
        """"Marketing Manager-க்கு மாறு" / "HR Manager-லேயே இரு" / "munnadi irundha manager ku po"."""
        cmd = agent_router.command(question)
        if not cmd:
            return None
        kind, target = cmd
        self.last_lang = lang                               # Tanglish talk gets the Tamil-script reply (as talk_route)
        job_flow = self.role == "hr" and self._busy()
        if job_flow and kind == "switch" and agent_router.is_job_field_edit(question):
            return None                                     # "role ah HR manager ku maathu": a job-post field edit
        if kind == "stay":
            if target != self.role:
                return None                                 # "stay with HR" said to another agent: a switch instead
            return agent_router.staying(self.role, lang), None, None
        if kind == "back":
            target = getattr(self, "previous_role", None)
            if not target or target == self.role:
                return agent_router.no_previous(self.role, lang), None, None
        if target == self.role:
            return agent_router.staying(self.role, lang), None, None
        task = "vanakkam"                                   # a bare switch: the new agent greets, nothing else is run
        if target == "hr" and (talk_route.JOB_RE.search(question) or
                               (talk_route.POST_RE.search(question) and not talk_route._OFFERISH.search(question))):
            task = "job post podu"
        elif target == "marketing" and agent_router.task_owner("secretary", question):
            task = question                                 # "Marketing manager kitta poster podu sollu": that task
        self.switch_kind, self.switch_sales = "manual", agent_router.asked_sales(question)
        return talk_route.handoff(target, lang), target, task

    def _hr_quick(self, question: str) -> str | None:
        """HR: "ippo enna panna sollu", who took most leave, the owner's own leave, interview status, "en ... kamikara"."""
        if self.role != "hr" or self.vendor_id is None or self._busy() or getattr(self, "_media_confirm", None):
            return None
        text = tanglish_normalizer.fix_voice_words(question or "")
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(question) else self._talk_lang(question)
        try:
            with self.conn.cursor() as cur:
                reply = hr_quick.reply(cur, self.vendor_id, text, lang)
        except Exception as e:
            self._log_error(question, e)
            return None
        if reply:
            self.last_lang, self.last_sql, self.last_english = lang, "(hr: quick)", None
        return reply

    def _read_page(self, question: str) -> str | None:
        """"idhu enna page?" / "idha read pannu" / "இதை வாசி": the open screen's live data (page_context)."""
        page = getattr(self, "page_context", None)
        if not page or self.vendor_id is None or self._busy() or not page_reader.wants_read(question):
            return None
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(question) else self._talk_lang(question)
        try:
            with self.conn.cursor() as cur:
                reply = page_reader.read(cur, self.vendor_id, page, lang)
        except Exception as e:
            self._log_error(question, e)
            return None
        if reply:
            self.ui = {"screen": page}
            self.last_lang, self.last_sql, self.last_english = lang, f"(page: {page})", None
        return reply

    def _hr_screen(self, question: str) -> str | None:
        """HR: resume screening and trial calls (with screen / action fields for the app); None = not one of those."""
        if self.role != "hr" or self.vendor_id is None or self._busy() or getattr(self, "_media_confirm", None):
            return None
        q = question or ""
        pick = getattr(self, "_applicant_pick", None)
        self._applicant_pick = None                  # a "which job?" question is answered by the very next message only
        editing = bool(self._HR_EDIT_WORDS.search(q))
        named_ask = not editing and bool(hr_screens.OPEN_RE.search(q) or hr_screens.ASSESS_RE.search(q)
                                         or hr_screens.DETAIL_RE.search(q))
        if not (pick or named_ask or hr_screens.CALL_RE.search(q) or hr_screens.SCREEN_RE.search(q)
                or hr_screens.SHORT_RE.search(q)):
            return None
        if pick and not named_ask and not re.fullmatch(r"\W*\d{1,2}\W*", q) and not any(
                x["role"] and x["role"].lower() in q.lower() for x in pick) and not (
                hr_screens.CALL_RE.search(q) or hr_screens.SCREEN_RE.search(q) or hr_screens.SHORT_RE.search(q)):
            return None
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(question) else self._talk_lang(question)
        if lang == L.EN and re.search(r"\b\w+(?:aangalaa|aangala|angalaa|aaguma|aagumaa|alaa|pannu\w*|kaattu|paaru)\b|"
                                      r"\b(?:enna|evlo|ethana|ku|kku|indha)\b", q, re.I):
            lang = L.TANGLISH                        # "Mani suit aaguvaangalaa" is Tanglish, not English
        resumes = getattr(self, "resume_data", None) or {}
        try:
            with self.conn.cursor() as cur:
                got = None
                if pick or named_ask:                # one named applicant: resume / screening / details
                    one = hr_screens.named(cur, self.vendor_id, q, lang, resumes, pick)
                    if one:
                        reply, ui, more = one
                        self._applicant_pick = more
                        got = (reply, ui)
                if not got:
                    got = hr_screens.call(cur, self.vendor_id, q, lang, resumes) or \
                        (hr_screens.screening(cur, self.vendor_id, q, lang) if not named_ask or hr_screens.SCREEN_RE.search(q) else None)
        except Exception as e:
            self._log_error(question, e)
            return None
        if not got:
            return None
        reply, self.ui = got
        self.last_lang, self.last_sql, self.last_english = lang, "(hr: applicants / call)", None
        return reply

    # "Anifa number maathu" / "Anifa peru change" is an HR edit (hr_editor), never a resume lookup
    _HR_EDIT_WORDS = re.compile(r"\b(maath\w*|maatt\w*|change\w*|update\w*|correct\w*|edit\w*|add\w*|podu|pottu|sethu|"
                                r"shortlist\w*|reject\w*|hire\w*|interview\s+(?:vai|vaiyu|fix|set)\w*)\b|மாத்து|மாற்று", re.I)

    def _set_screen(self, question: str) -> None:
        """screen for the answer just given: the job post form, the Job Post List after posting, attendance / pay."""
        hr = getattr(self, "hr", None)
        if hr and getattr(hr, "screen", None):
            self.ui["screen"] = hr.screen
            if hr.screen == "job_post_list" and getattr(hr, "last_job_post_id", None):
                self.ui["job_post_id"] = hr.last_job_post_id
                hr.last_job_post_id = None
        elif hr and hr.pending and hr.pending.action in ("shortlist", "reject", "interview", "hire") \
                and (hr.pending.data or {}).get("app"):
            self.ui.setdefault("applicant_id", hr.pending.data["app"].get("id"))
        elif hr and hr.pending and hr.pending.action == "job_create":
            self.ui["screen"] = None             # the 10 questions: the app stays on the mic screen (no page jump)
        elif "screen" not in self.ui and self.role == "admin" and self.menu and self.menu.pending:
            self.ui["screen"] = "menu"
        elif "screen" not in self.ui and self.role in ("hr", "accounting") and not getattr(self, "switch_to", None) \
                and self._PAY_SCREEN_RE.search(question or "") and not self._busy():
            self.ui["screen"] = "attendance_pay"

    _REPEAT_RE = re.compile(
        r"\W*(?:(?:please|konjam|bro|boss|sir|naan|naa|na|நான்)\s+)*"
        r"(?:repeat(?:\s+(?:that|it|last\s+answer|pannu\w*|that\s+again))?|say\s+(?:that|it)\s+again|"
        r"thirumba\s+sollu\w*|marubadiyum\s+sollu\w*|innoru\s+thadava\s+sollu\w*|"
        r"(?:(?:கேட்டத|கிடல|சொன்னத|அத|இத)\s+)?(?:திரும்ப|மறுபடியும்)\s*சொல்லு\S*)\W*", re.I)

    def _repeat_last(self, question: str) -> str | None:
        if not self._busy() and self._REPEAT_RE.fullmatch(question or ""):
            if self.convo:
                return self.convo[-1][1]
            lang = L.TA if L.TAMIL_SCRIPT_RE.search(question) else self._talk_lang(question)
            self.last_lang = lang
            return _t3(lang, "You haven't asked anything yet.",
                       "நீங்கள் இன்னும் எதுவும் கேட்கவில்லை.",
                       "Neenga innum edhuvum kekkala boss.")
        return None

    # "X vendaam, Y ah maathu" / "X வேண்டாம், Y-ஆ மாற்று": a correction inside a flow, not a cancel
    _CORRECTION_RE = re.compile(
        r"(?:vendaam|vendam|venaam|venam|venda|வேண்டாம்|வேணாம்)\W+\S+.*?(?:\s*-?\s*(?:ah|aa|a|ஆ|ஆக|ஆவே|ஆ))?\s*"
        r"(?:maath\w*|maatt?ru\w*|maaththu\w*|podu\w*|vei\b|vaiyu\w*|venum|வேணும்|வேண்டும்|மாற்று\S*|மாத்து\S*|போடு\S*|வை\S*)\W*$",
        re.I)
    _SPOKEN_CANCEL_RE = re.compile(
        r"\b(?:cancel|stop|niruthu\w*|vendam|venam|venaam|vendaam|pannatha\w*|podatha\w*|thappa\s+purinjikitta\w*)\b|"
        r"கேன்சல்|நிறுத்து|வேண்டாம்|வேணாம்|பண்ணாத\S*|போடாத\S*|தப்பா\s*புரிஞ்சு\S*", re.I)

    def _cancel_active_flow(self, question: str) -> str | None:
        has_confirm = bool(getattr(self, "_media_confirm", None))
        if not (self._busy() or has_confirm):
            return None
        q = (question or "").strip()
        mf = getattr(self, "media_flow", None)
        if re.search(r"\b(?:vera|another|different|change|maath\w*)\s+(?:offer|discount)\b|வேற\s*ஆஃபர்", q, re.I) \
                and (self.role in C.MEDIA_ROLES or (mf and mf.pending) or getattr(self, "_last_media_dish", None) or (getattr(self, "ctx", None) or {}).get("dish")):
            return None
        if self.hr and self.hr.pending and (self.hr.pending.data or {}).get("queue"):
            return None                      # multi-person HR queue: "venam" drops only the current person
        if self._waiting_for() in hr_jobpost.STEPS and hr_jobpost.accepts(self._waiting_for(), q):
            return None                      # "illa" at "food, stay, bonus tharuveengalaa?" = no benefits, not cancel
        if self.hr and self.hr.pending and self._CORRECTION_RE.search(q) and not re.search(
                r"\b(?:cancel|stop|niruthu\w*)\b|கேன்சல்|நிறுத்து|முழுசா|முழுவதும்|full\s*ah?", q, re.I):
            return None                      # "Manager வேண்டாம், Cook-ஆ மாற்று": change that field, keep the job post
        at_own_no = has_confirm or bool(mf and (mf.awaiting_yes_no or (mf.pending and (
            mf.pending.get("waiting", "").startswith("add_")
            or mf.pending.get("suggest")))))   # "'Mutton Biryani' ku poster pannava, illa vera dish?" -> "no" = which dish
        if at_own_no and L.NO_RE.match(q):
            return None
        is_cancel = (not at_own_no and bool(BARE_NO_RE.fullmatch(q))) or (
            len(q.split()) <= 8 and bool(self._SPOKEN_CANCEL_RE.search(q))
        )
        if not is_cancel:
            return None
        if self.menu and self.menu.pending:
            self.menu.cancel()
        if getattr(self, "offer", None) and self.offer.pending:
            self.offer.cancel()
        if getattr(self, "media_flow", None) and self.media_flow.pending:
            self.media_flow.cancel()
        if self.hr and self.hr.pending:
            self.hr.cancel()
        self._media_confirm = None
        self._action_queue = []
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(q) else self._talk_lang(q)
        self.last_lang = lang
        return _t3(lang, "Okay, cancelled. Nothing was created or changed.",
                   "சரி பாஸ், கேன்சல் பண்ணிட்டேன். எதுவும் கிரியேட் பண்ணல, மாத்தல.",
                   "Sari, cancel pannitten. Edhuvum create/change pannala.")

    _HELP_ASK_RE = re.compile(r"\b(help|enna\s+(?:ellam\s+|lam\s+)?kek\w*|what\s+can\s+i\s+ask|enna\s+panna\s+mudiyum)\b|"
                              r"உதவி|என்ன\s*(?:வெல்லாம்|எல்லாம்|லாம்)?\s*கேட்க\S*|என்னெல்லாம்\s*கேட்க\S*",
                              re.I)

    def _short_follow_up_miss(self, question: str, answer: str) -> str:
        """A short follow-up ("evlo?", "yaar kitta", "mutton?") that the rules missed gets a question back about the
        topic just discussed - the tab's help menu is only for "help" / "enna kekalam"."""
        if not self.convo or self._busy() or self.switch_to or len(re.findall(r"\w+", question or "")) > 4 \
                or self._HELP_ASK_RE.search(question or "") or not self._missed_text(answer):
            return answer
        if (L.MSG.get(f"refusal_{self.role}", {}).get(L.EN, "")[:30] and any(
                L.msg(f"refusal_{self.role}", lg).split(".")[0][:40] in answer for lg in (L.EN, L.TA, L.TANGLISH))) \
                and not (_PRONOUN_OR_SHORT_RE.search(question or "")):
            return answer                        # "tell me a joke": the polite "I only help with ..." stays
        last_q = self.convo[-1][0]
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(question) else self._talk_lang(question)
        self.last_lang = lang
        return _t3(lang, f'Tell me a little more - is this about "{last_q}"? Say it in full and I will answer.',
                   f'இன்னும் கொஞ்சம் சொல்லுங்க - "{last_q}" பத்தியா கேக்குறீங்க? முழுசா சொன்னா சொல்றேன்.',
                   f'Konjam full-aa sollunga boss - "{last_q}" pathi dhaan kekkureengala? Muzhusaa sonna solren.')

    def _missed_text(self, answer: str) -> int:
        """How many "sorry, I didn't get it" / "I can only help with" messages an answer holds (any language)."""
        n = 0
        for key in (f"refusal_{self.role}", f"clarify_{self.role}"):
            for lg in (L.EN, L.TA, L.TANGLISH):
                try:
                    n += (answer or "").count(L.msg(key, lg).split(".")[0][:40])
                except Exception:
                    pass
        return n

    def _tamil_retry(self, question: str, answer: str, show_sql: bool) -> str:
        """A question typed / spoken in Tamil script that the rules missed: read it again as Latin Tanglish
        ("சிக்கன் பிரியாணி விலையை ₹260-ஆ மாத்து" -> "chicken biryani price ₹260-aa change") and answer in Tamil."""
        if self.vendor_id is None or self._busy() or self.switch_to or not L.TAMIL_SCRIPT_RE.search(question or ""):
            return answer
        missed = self._missed_text(answer)
        if not missed:
            return answer
        latin = tanglish_normalizer.from_tamil_script(question)
        if not latin or latin == question or L.TAMIL_SCRIPT_RE.search(latin):
            return answer
        again = self._ask_turn(latin, show_sql, L.TA)
        if again and self._missed_text(again) < missed:
            return again
        self.switch_to = None                     # the Latin try must not leave a hand-over behind
        return answer

    def _understand(self, question: str, answer: str) -> str:
        """The rules did not get it ("Sorry, I didn't quite get that", "I can only help with ...") or sent it to
        another tab: find the known question it MEANS (understand.match) and answer that - here if it is this
        agent's work, else hand it to the agent that owns it. Unsure -> "did you mean ...?" with a yes to run it."""
        if self.vendor_id is None or self._busy() or not answer:
            return answer
        try:                                     # a poster / video / offer request is a request, never a question
            fixed = tanglish_normalizer.fix_voice_words(question)
            if media_bridge.parse_media_command(fixed) or offer_editor.OfferEditor.is_offer_create(fixed) \
                    or media_bridge.starts_guided_offer(fixed):
                return answer
        except Exception:
            pass
        last = (getattr(L._last, "value", None) or ("",))[0] if hasattr(L, "_last") else ""
        # the last message key can be left over from an inner try that missed; the answer itself must show the miss
        missed = last in (f"refusal_{self.role}", f"clarify_{self.role}") and self._missed_text(answer) > 0
        handed = bool(self.switch_to)
        if not (missed or handed):
            return answer
        try:
            m = understand.match(question)
        except Exception:
            return answer
        if not m:
            return answer
        if handed and not (m.role == self.role and m.score >= 0.7
                               and not (understand.ROLE_CONCEPTS.get(self.switch_to, set()) & understand.concepts(question))):
            return answer                       # the rules' hand-over stands unless this tab clearly owns it
        lang = getattr(self, "last_lang", None) or L.detect(question)
        if m.score < understand.SURE:
            ask_q = m.question_tg if lang != L.EN else m.question_en
            self._next = {"role": m.role, "lang": lang, "do": {L.EN: m.question_en, L.TANGLISH: m.question_tg,
                                                                 L.TA: m.question_tg}}
            return _t3(lang, f'Did you mean "{ask_q}"? Say yes and I will tell you.',
                       f'"{ask_q}" என்று கேட்கிறீர்களா? ஆம் என்றால் சொல்கிறேன்.',
                       f'"{ask_q}" nu kekkureengala? Aama nu sonna solren.')
        if m.role == self.role:
            self.switch_to = None
            out = self.ask(m.question_en, lang=lang)
            return out
        self.switch_to, self.switch_question, self.switch_lang = m.role, m.question_en, lang
        return L.msg("handoff", lang, there=L.ROLE_NAMES[m.role][lang])

    def _model_choose(self, question: str, lang: str) -> str | None:
        """Rules and matcher missed: the model picks a known question / action (understand.extract, checked JSON).
        A question is answered (here or by the agent that owns it); an action is never done straight away - it is
        offered with a Yes / No first ("Chicken biriyani ku 20% offer poster create pannava?")."""
        try:
            menu = []
            if self.role in C.MEDIA_ROLES:
                with self.conn.cursor() as cur:
                    cur.execute("SELECT product_name FROM menu_items")
                    menu = [r[0] for r in cur.fetchall() if r[0]]
            got = understand.extract(question, menu, lambda m, t, f, mo: chat(m, t, f, mo), C.BASE_MODEL)
        except Exception:
            return None
        if not got:
            return None
        if got.get("question"):
            if self.role != "secretary" and got["role"] != self.role:
                text = L.wrong_role(self.role, got["role"], lang)
                self.switch_question, self.switch_lang = got["question"], lang
                return text
            self._meant = True
            try:
                self._force_lang = lang
                return self._ask(got["question"], False)
            finally:
                self._meant = False
        if self.role not in C.MEDIA_ROLES:
            return None
        kind = "video" if got["action"] == "offer_video" else "poster"
        pct = f"{got['percent']:g}% " if got.get("percent") else ""
        cmd = f"{got['dish']} ku {pct}offer {kind} podu"
        self._turn["next"] = {"role": "secretary", "do": {L.EN: cmd, L.TANGLISH: cmd, L.TA: cmd}}
        what = f"{got['dish']} ku {pct}offer {kind}"
        return _t3(lang, f"Did you mean: {what}? Say yes and I will make it.",
                   f"{what} உருவாக்கட்டுமா? ஆம் என்று சொல்லுங்கள்.",
                   f"{what} create pannava? Aama nu sonna panren.")

    def _resolve_followup(self, question: str) -> str | None:
        """'athukku 20% offer podu' -> 'Chicken biriyani ku 20% offer podu' (the dish of the last answer)."""
        if not self.convo or not conversation.PRONOUN.search(question) or not conversation.OFFERISH.search(question):
            return None
        try:
            self._ensure_conn()
            self._apply_scope()
            with self.conn.cursor() as cur:
                cur.execute("SELECT product_name FROM menu_items")
                names = [r[0] for r in cur.fetchall() if r[0]]
        except Exception:
            return None
        return conversation.resolve_pronoun(question, self.convo, names, getattr(self, "_advice_dish", None))

    def _app_only(self, question: str, typed_q0: str) -> str | None:
        """Shop timing, shop name and closing an offer are done in the Ziddu app: said so, never guessed."""
        norm_q = tanglish_normalizer.fix_voice_words(question)
        if _SHOP_NAME_CHANGE_RE.search(norm_q) and self.vendor_id is not None and not self._busy():
            lang = self._force_lang if getattr(self, "_force_lang", None) in (L.EN, L.TA, L.TANGLISH) else (
                L.TA if L.TAMIL_SCRIPT_RE.search(typed_q0) else self._talk_lang(typed_q0))
            self.last_lang = lang
            if self.role != "admin":
                self.switch_to, self.switch_question, self.switch_lang = "admin", typed_q0, lang
                return L.msg("handoff", lang, there=L.ROLE_NAMES["admin"][lang])
            return _t3(lang, "I can't change the shop name from here. Open the Ziddu app -> Profile -> Business details to change it.",
                       "கடை பெயரை இங்கிருந்து மாத்த முடியாது. Ziddu ஆப் -> Profile -> Business details-ல மாத்துங்க.",
                       "Kadai name-ai inga irundhu maaththa mudiyaadhu boss. Ziddu app -> Profile -> Business details la maathunga.")
        app_only = _APP_ONLY_RE.search(norm_q)
        if not (app_only and self.role in C.MEDIA_ROLES and self.vendor_id is not None and not self._busy()):
            return None
        lang = self._force_lang if getattr(self, "_force_lang", None) in (L.EN, L.TA, L.TANGLISH) else (
            L.TA if L.TAMIL_SCRIPT_RE.search(typed_q0) else self._talk_lang(typed_q0))
        self.last_lang = lang
        if re.search(r"offer", app_only.group(0), re.I):
            return _t3(lang, "I can't close or delete an offer from here. Open the Ziddu app -> Offers, and end it there.",
                       "ஆஃபரை இங்கிருந்து close பண்ண முடியாது. Ziddu ஆப் -> Offers-ல போய் நிறுத்துங்க.",
                       "Offer-ai inga irundhu close panna mudiyaadhu boss. Ziddu app -> Offers la poyi stop pannunga.")
        return _t3(lang, "I can't change the shop timing from here. Open the Ziddu app -> Profile -> Business hours to change it.",
                   "கடை டைமிங்கை இங்கிருந்து மாத்த முடியாது. Ziddu ஆப் -> Profile -> Business hours-ல மாத்துங்க.",
                   "Kadai timing-ai inga irundhu maaththa mudiyaadhu boss. Ziddu app -> Profile -> Business hours la maathunga.")

    def _brain_wanted(self, question: str) -> bool:
        if self.vendor_id is None or os.getenv("SLM_AGENT_BRAIN", "1") == "0":
            return False
        if self.role in C.MEDIA_ROLES and self._IDEA_ASK.search(question or ""):
            return False                         # offer ideas come from offer_ideas, with a Yes / No
        m = intents.match(question or "", question or "")
        if isinstance(m, tuple) and m[1] in ("daily_summary", "priority_plan", "risk_radar", "help"):
            return False
        return bool(agent_brain.WHY_RE.search(question or "") or agent_brain.OPEN_RE.search(question or "")) \
            and model_online()

    def _brain(self, question: str, typed: str | None = None) -> str | None:
        """agent_brain.answer on this tab's vendor-scoped tables; None = the usual answer."""
        typed = typed or question
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(typed) else (
            self._force_lang if getattr(self, "_force_lang", None) in (L.EN, L.TA, L.TANGLISH) else self._talk_lang(typed))
        try:
            self._ensure_conn()
            self._apply_scope()
            with self.conn.cursor() as cur:
                dishes = []
                if "menu_items" in self.columns:
                    cur.execute("SELECT product_name FROM menu_items")
                    dishes = [r[0] for r in cur.fetchall() if r[0]]
                out = agent_brain.answer(typed if L.TAMIL_SCRIPT_RE.search(typed) else question, lang, self.role,
                                         L.ROLE_NAMES[self.role][L.EN], self.vendor_name, cur, self.columns,
                                         self.convo, chat, dishes)
        except Exception as e:
            self._log_error(question, e)
            return None
        if out:
            self.last_lang = lang
            self.last_sql = "(agent brain: read-only tools)"
            if self.role == "secretary" and agent_brain.WHY_RE.search(question) \
                    and re.search(r"\b(sales?|vyabaram|vyaparam|orders?|bills?)\b|விற்பனை|சேல்ஸ்", question, re.I):
                dish = dishes[0] if dishes else "Chicken biriyani"
                cmd = f"{dish} ku 15% offer poster podu"
                self._next = {"role": "secretary", "idea": True, "lang": lang,
                              "do": {L.EN: cmd, L.TA: cmd, L.TANGLISH: cmd}}
                out += "\n\n" + _t3(lang,
                                    f"Shall I create a 15% Off offer poster for {dish} to boost sales? (Yes / No)",
                                    f"விற்பனையை அதிகரிக்க {dish}-க்கு 15% Off ஆஃபர் போஸ்டர் போடலாமா? (Yes / No)",
                                    f"Sales-ah boost panna {dish}-ku 15% Off offer poster podalama? (Yes / No)")
        return out

    def _semantic_on_miss(self, question: str, answer: str) -> str:
        """7B Semantic Intent & Slot fallback before 'Sorry, puriyala': classify casual Tamil/Tanglish and route
        into verified DB handlers/editors."""
        if getattr(self, "_in_semantic", False) or self.__dict__.get("_had_error"):
            return answer
        if self._busy() or getattr(self, "switch_to", None) or not self._missed_text(answer) or self.vendor_id is None \
                or os.getenv("SLM_SEMANTIC_FALLBACK", "1") == "0" or not model_online():
            return answer
        if any(L.msg(f"refusal_{self.role}", lg).split(".")[0][:40] in answer for lg in (L.EN, L.TA, L.TANGLISH)):
            return answer
        parsed = agent_brain.semantic_parse(question, self.role, self.convo, chat, model=C.MODEL)
        if not parsed:
            return answer
        intent = parsed["intent"]
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(question or "") else self._talk_lang(question)
        dish = (parsed.get("dish") or "").strip()
        staff = (parsed.get("staff_name") or "").strip()
        amt = parsed.get("amount")
        pct = parsed.get("discount_pct")
        dur = str(parsed.get("duration") or "").strip()
        avail = parsed.get("available")
        target_role = (parsed.get("target_role") or "").strip().lower()
        if intent == "out_of_domain":
            if target_role in C.ROLES and target_role != self.role:
                self.last_lang = lang
                self.switch_to = target_role
                return L.wrong_role(self.role, target_role, lang)
            return answer
        if intent == "help":
            self.last_lang = lang
            return H.help_text(lang, self.role)
        offer_val = f"{pct}% " if pct else (f"Rs.{amt} " if amt else "")
        cmd_map = {
            "daily_summary": "daily summary",
            "priority_plan": "inniku enna pannalam?",
            "risk_radar": "risk check pannu",
            "bills_sales": "inniku sales evlo?",
            "walkin": "walkin evlo?",
            "online_orders": "online orders evlo?",
            "pending_bills": "pending bills list kaattu",
            "bill_priority": "bill priority sollu",
            "expenses_summary": "expenses enna?",
            "staff_list": "staff list kaattu",
            "absent_today": "inniku yaaru varala?",
            "salary_breakdown": f"{staff} salary calculation sollu" if staff else "net salary evlo?",
            "leave_mark": f"{staff} ku leave podu" if staff else "leave podu",
            "leave_cancel": f"{staff} leave cancel pannu" if staff else "leave cancel pannu",
            "job_create": "job post podu",
            "menu_list": "menu dishes list kaattu",
            "menu_price": f"{dish} price enna?" if dish else "menu dishes list kaattu",
            "menu_add": f"{dish} add pannu {amt or ''}".strip() if dish else "dish add pannu",
            "menu_stock_toggle": f"{dish} {'ready' if avail is True else 'sold out'}" if dish else "out of stock dishes kaattu",
            "feedback_list": "customer reviews list kaattu",
            "feedback_reply": "feedback reply suggest pannu",
            "offers_list": "active offers list kaattu",
            "offer_create": f"{dish} {offer_val}{dur} offer podu".strip(),
            "offer_poster": f"{dish} {offer_val}offer poster podu".strip(),
            "offer_video": f"{dish} {offer_val}offer video podu".strip(),
            "campaign_analytics": "campaign analytics",
        }
        cmd = cmd_map.get(intent)
        if not cmd:
            return answer
        self._in_semantic = True
        try:
            got = self._ask_turn(cmd, show_sql=False, lang=lang)
        except Exception:
            return answer
        finally:
            self._in_semantic = False
        if got and (not self._missed_text(got) or self.switch_to):
            return got
        return answer

    def _brain_on_miss(self, question: str, answer: str) -> str:
        """The rules said "didn't get it" to a question with this tab's own words: one try with the agent brain."""
        if self.__dict__.pop("_had_error", False):
            return answer                        # a database / code error: the polite apology stands
        if self._busy() or self.switch_to or not self._missed_text(answer) or self.vendor_id is None \
                or os.getenv("SLM_AGENT_BRAIN", "1") == "0" or not model_online():
            return answer
        if any(L.msg(f"refusal_{self.role}", lg).split(".")[0][:40] in answer for lg in (L.EN, L.TA, L.TANGLISH)):
            return answer                        # off-topic ("tell me a joke"): the polite refusal stays
        if self.role == "secretary" and re.search(
                r"\b(?:enna\s+pannalam\s+(?:suggestion|idea)|(?:^|\s)(?:suggestion|idea)\s+sollu)\b|என்ன\s*பண்ணலாம்.*(?:சொல்லு|suggestion)",
                question or "", re.I) and not re.search(r"\b(offers?|posters?|videos?)\b|ஆஃபர்|போஸ்டர்|வீடியோ", question or "", re.I):
            return None
        typed = tanglish_normalizer.from_tamil_script(question)
        if not understand.ROLE_CONCEPTS.get(self.role, set()) & understand.concepts(typed):
            return answer                        # nothing of this tab in it: the clarification stays
        return self._brain(question) or answer

    def _carry_topic(self, question: str):
        """conversation.carry with this tab's dish names; ("say", reply) or ("q", question) or None."""
        names = []
        if self.role in C.MEDIA_ROLES or self.role == "sales":
            try:
                self._ensure_conn()
                self._apply_scope()
                with self.conn.cursor() as cur:
                    cur.execute("SELECT product_name FROM menu_items")
                    names = [r[0] for r in cur.fetchall() if r[0]]
            except Exception:
                names = []
        try:
            got = conversation.carry(question, self.convo, self.role, names)
        except Exception as e:
            self._log_error(question, e)
            return None
        if not got or got[0] == "q":
            return got
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(question) else self._talk_lang(question)
        self.last_lang = lang
        key = got[1]
        if key == "name_for_attendance":
            return ("say", _t3(lang, "Tell me the names to mark (for example \"Arun leave today\"). Attendance itself is marked in the Ziddu app -> Attendance.",
                               "யாருக்கு போடணும்னு பேர் சொல்லுங்க (உதா: \"அருண் இன்னைக்கு லீவ்\"). Attendance-ஐ Ziddu ஆப் -> Attendance-ல mark பண்ணலாம்.",
                               "Yaarukku podanum nu peru sollunga boss (udharanam: \"Arun inniku leave\"). Attendance-a Ziddu app -> Attendance la mark pannalaam."))
        if key == "grow_followers":
            return ("say", _t3(lang, "To get more followers: post an offer poster or video every week, share your shop link on WhatsApp, and ask happy customers to follow you in the Ziddu app. Shall I suggest an offer? Ask the Personal Secretary \"enna offer podalam\".",
                               "Followers அதிகமாக: வாரம் ஒரு ஆஃபர் போஸ்டர் / வீடியோ போடுங்க, கடை லிங்கை WhatsApp-ல share பண்ணுங்க, வர்ற கஸ்டமர்களை Ziddu ஆப்-ல follow பண்ண சொல்லுங்க.",
                               "Followers athigamaaga: vaaram oru offer poster / video podunga, kadai link-a WhatsApp la share pannunga, varra customers-a Ziddu app la follow panna sollunga. Offer idea venumna Personal Secretary kitta \"enna offer podalam\" nu kelunga."))
        if key == "grow_rating":
            return ("say", _t3(lang, "To raise the rating: read the 1-2 star reviews and fix what they say (taste, waiting time), and ask happy customers to leave a review after the bill. Shall I show the bad reviews?",
                               "ரேட்டிங் அதிகமாக: 1-2 star review-களை படிச்சு அதுல சொன்னதை சரி பண்ணுங்க, சந்தோஷமான கஸ்டமர்களை bill-க்கு அப்புறம் review போட சொல்லுங்க.",
                               "Rating athigamaaga: 1-2 star reviews-a padichu adhula sonnadha sari pannunga (taste, wait time), happy customers-a bill apram review poda sollunga. Bad reviews kaattava?"))
        return None

    def _next_steps(self, lang: str) -> str:
        """'sari enna pannalam' in HR / Accounting / Admin: one or two next steps, then a Yes / No for the first."""
        self.last_lang = lang
        if self.role == "hr":
            ask, say = "applicants list", _t3(lang,
                "Mark today's attendance in the Ziddu app if it is not done. Short of staff? Post a job (say \"cook job post podu\"). Shall I show the applicants? (Yes / No)",
                "இன்னைக்கு attendance போடலைன்னா Ziddu ஆப்-ல mark பண்ணுங்க. Staff கம்மியா இருந்தா job post போடலாம் (\"cook job post போடு\"). Applicants list காட்டவா? (ஆமா / வேண்டாம்)",
                "Inniku attendance podalanna Ziddu app la mark pannunga. Staff kammiya irundha job post podalaam (\"cook job post podu\" nu sollunga). Applicants list kaattava? (Yes / No)")
        elif self.role == "accounting":
            ask, say = "pending bills list", _t3(lang,
                "First collect the pending bills, then check this month's salary dues. Shall I show the pending bills? (Yes / No)",
                "முதல்ல pending bills வசூல் பண்ணுங்க, அப்புறம் இந்த மாச சம்பள பாக்கி பாருங்க. Pending bills list காட்டவா? (ஆமா / வேண்டாம்)",
                "Mudhalla pending bills-a vasool pannunga, apram indha maasam salary baaki paarunga. Pending bills list kaattava? (Yes / No)")
        else:
            ask, say = "verification status", _t3(lang,
                "Keep your verification and plan active, and grow followers with weekly posts. Shall I check your verification? (Yes / No)",
                "Verification, plan active-ஆ இருக்கட்டும்; வாரம் ஒரு post போட்டு followers-ஐ அதிகமாக்குங்க. Verification check பண்ணவா? (ஆமா / வேண்டாம்)",
                "Verification-um plan-um active-aa irukkattum; vaaram oru post pottu followers-a athigam pannunga. Verification check pannava? (Yes / No)")
        nxt = {"role": self.role, "do": {L.EN: ask, L.TANGLISH: ask, L.TA: ask}}
        self._turn["next"] = nxt
        self._next = dict(nxt, lang=lang)
        return say

    def _converse(self, question: str) -> str | None:
        """'yen kammi aachu?', 'vera enna pannalam?': a natural 2-3 sentence answer by the local model, from this
        vendor's facts and the last turns. None (the usual answer then) when the model is off or its answer fails
        the check (a number not in the data, the wrong language, too long)."""
        if not self.convo or self.vendor_id is None or self._busy() or not model_online():
            return None
        if self.role in C.MEDIA_ROLES and self._IDEA_ASK.search(question):
            return None                    # "vera idea": the next offer idea from the data, never a free-written one
        lang = L.TA if L.TAMIL_SCRIPT_RE.search(question) else self._talk_lang(question)
        if lang == L.EN and getattr(self, "last_lang", L.EN) != L.EN:
            lang = self.last_lang                  # "why?" after a Tanglish talk stays Tanglish
        try:
            self._ensure_conn()
            self._apply_scope()
            with self.conn.cursor() as cur:
                lines = conversation.facts(cur, self.role)
                try:
                    cur.execute("SELECT product_name FROM menu_items")
                    dishes = [r[0] for r in cur.fetchall() if r[0]]
                except Exception:
                    dishes = []
        except Exception:
            return None
        if not lines:
            return None
        msgs = [{"role": "system", "content": conversation.prompt(L.ROLE_NAMES[self.role][L.EN], self.vendor_name, lang, lines)}]
        for q, a in self.convo[-conversation.TURNS:]:
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        msgs.append({"role": "user", "content": question})
        try:
            out = chat(msgs, 0.3, model=C.MODEL)
        except Exception:
            return None
        text = conversation.check(out, lang, lines, self.convo, question, dishes)
        self._converse_raw = out                   # for the test log
        if not text and conversation.WHY.match(question):
            text = conversation.why_answer(lines, lang)        # the model's words failed the check: the facts themselves
        if text:
            self.last_lang = lang
            self._answer_en = None
            self.last_sql = "(conversation: local model, checked against this vendor's facts)"
        return text

    def _ask_turn(self, question: str, show_sql: bool = False, lang: str | None = None) -> str:
        if lang in (L.EN, L.TA, L.TANGLISH):
            self._force_lang = lang
        self.switch_question = self.switch_lang = None   # with switch_to: what the other tab is asked, in which language
        self.switch_to = None                    # set when the whole reply is "ask the X tab": the web layer hands over
        self.last_media = None                   # a poster / video made by this question
        self.last_media_items = []
        mf = getattr(self, "media_flow", None)
        if mf and mf.pending and mf.pending.get("waiting") == "done":
            mf.cancel()                          # the finished form was shown with the last answer
        L.take_switch()
        L.reset_last()
        self._turn = {}
        self._answer_en = None
        self.last_sql = self.last_english = None
        self._from_rules = False
        question = tanglish_normalizer.fix_voice_words((question or "").strip())   # "redi" -> "ready", "சேலை" -> sales
        if not question:
            return L.msg(f"clarify_{self.role}", getattr(self, "last_lang", L.EN))
        rep = self._repeat_last(question)
        if rep is not None:
            return rep
        cancelled = self._cancel_active_flow(question)
        if cancelled is not None:
            return cancelled
        # Personal Secretary: Tanglish typed / spoken in Tamil script ("சிக்கன் பிரியாணிக்கு 20% ஆஃபர் போடு") is read as the
        # Latin Tanglish the rules know ("chicken biryani ku 20% offer podu"); the answer stays in Tamil. Plain Tamil
        # (no English word in it) is left as it is - it is understood natively.
        typed_q0 = question
        if self.vendor_id is not None and not self._busy() \
                and L.TAMIL_SCRIPT_RE.search(question) and os.getenv("SLM_TA_AS_TANGLISH", "1") != "0":
            latin = tanglish_normalizer.fix_voice_words(tanglish_normalizer.from_tamil_script(question))
            if latin and latin != question and not L.TAMIL_SCRIPT_RE.search(latin):
                std = L.fix_spelling(latin)
                if self.role in C.MEDIA_ROLES:      # the Secretary's own loose rewrites (address, posts, menu ...)
                    std = L.ta_latin_to_standard(std)
                elif not re.search(r"\b(leave|cash|upi|vithathu|vithuchu|subscription|plan)\b", std, re.I) \
                        or (re.search(r"\bleave\b", std, re.I) and not re.search(r"\b(inniku|naalaiku|naalaikku|nethu)\b", std, re.I)):
                    std = None                      # the other tabs read their Tamil natively; only these were missed
                if std:
                    question = L.casual_to_standard(std)   # "motham ethana dish irukku" -> standard
                    if self._depth <= 1 and re.fullmatch(r"[^?]+\?\s+[^?]+\?", question):   # two questions in one
                        return self.ask(question, show_sql, L.TA)
                    if getattr(self, "_force_lang", None) not in (L.EN, L.TA, L.TANGLISH):
                        self._force_lang = L.TA
        # "kadai timing-ai 11 mani varaikkum maaththa mudiyumaa", "odura offer-ai close pannu": done in the app, said so
        app_only_text = self._app_only(question, typed_q0)
        if app_only_text:
            return app_only_text
        # "Naan purinjadhu: Mutton Biryani - 20% OFF - video. Create pannava?" -> yes makes it, no drops it
        confirm = self.__dict__.pop("_media_confirm", None)
        if confirm and len(question.split()) <= 5:
            yes, no = bool(L.YES_RE.match(question)), bool(L.NO_RE.match(question))
            if not yes and not no and not media_bridge._kind_in(question):
                said = step_interpreter.confirm("Create this offer poster / video? (Yes / No)", question)
                yes, no = said is True, said is False          # by meaning ("seri boss pannidunga"), guarded
            cl = confirm.pop("lang", L.EN)
            k2 = media_bridge._kind_in(tanglish_normalizer.from_tamil_script(question))
            if k2 and k2 != confirm.get("kind") and not yes:     # "illa poster podhum": the same, as a poster
                confirm["kind"] = k2
                self.last_lang = cl
                return self._media(confirm, cl, ask_first=True)
            if no and not yes:
                self.last_lang = cl
                return _t3(cl, "Okay, not created. Say the dish and offer again whenever you like.",
                           "சரி, உருவாக்கல. எப்போ வேணும்னாலும் டிஷ்ஷும் ஆஃபரும் மறுபடி சொல்லுங்க.",
                           "Sari, create pannala. Eppo venumnaalum dish-um offer-um thirumba sollunga.")
            if yes and not no:
                self.last_lang = cl
                return self._media(confirm, cl)
        # the last answer ended with a suggestion ("Pending bills list kaattava?"): a plain yes runs it, a no is fine
        suggested, self._next = getattr(self, "_next", None), None
        if suggested and not self._busy() and len(question.split()) <= 4:
            yes = bool(L.YES_RE.match(question)) or bool(re.fullmatch(
                r"\W*(?:sari|seri|ok|okay|okey|aama)\s+(?:pannu\w*|podu\w*|pannidunga|pannidu|pannalam|pannalaam|seyyalam|do\s+it)\W*|"
                r"\W*(?:pannidunga|pannidu|pannunga)\W*", question, re.I))
            no = bool(L.NO_RE.match(question))
            if yes and _ASKS_BACK_RE.search(question):       # "sari enna offer podalam?" asks which one: not a yes
                yes = False
                self._next = suggested if not self._IDEA_ASK.search(question) else None
            sl = suggested["lang"]
            if no and not yes:
                self.last_lang = sl
                if suggested.get("idea"):
                    return _t3(sl, 'Okay, dropped it. Say "another idea" if you want a different one.',
                               'சரி, விட்டுட்டேன். வேற ஐடியா வேணும்னா "வேற ஐடியா" னு சொல்லுங்க.',
                               'Sari boss, vittutten. Vera idea venumna "vera idea" nu sollunga.')
                return W.no_reply(sl)
            if yes and not no:
                cmd = suggested["do"][sl]
                if suggested["role"] != self.role:      # another manager does it: the page hands it over
                    self.last_lang = sl
                    self.switch_to, self.switch_question, self.switch_lang = suggested["role"], cmd, sl
                    return W.yes_reply(sl, L.ROLE_NAMES[suggested["role"]][sl])
                question, self._force_lang = cmd, sl
                if suggested.get("idea"):
                    self._said_yes = True          # the vendor already said yes to exactly this poster
        # a bare "no" / "illa" / "venam" with nothing waiting: a friendly okay, never a refusal or a guessed list
        if not self._busy() and BARE_NO_RE.fullmatch(question):
            lg = L.TA if L.TAMIL_SCRIPT_RE.search(question) else (
                L.EN if re.fullmatch(r"\W*(no|nope|nah|no thanks?|not now)\W*", question, re.I)
                and getattr(self, "last_lang", L.EN) == L.EN else L.TANGLISH)
            self.last_lang = lg
            if re.search(r"sonn|solr|சொன்ன|சொல்ற", question, re.I):     # "I SAID no": sorry, and let it go
                return _t3(lg, "Sorry, got it - I've dropped it. Tell me whenever you need something.",
                           "மன்னிக்கவும், புரிஞ்சுது - விட்டுட்டேன். வேற ஏதாவது வேணும்னா சொல்லுங்க.",
                           "Sorry boss, purinjudhu - vittutten. Vera edhaavadhu venumna sollunga.")
            return W.no_reply(lg)
        # a follow-up that points back: "athukku 20% offer podu" -> the dish of the last answer
        if not self._busy() and self.vendor_id is not None:
            fixed = self._resolve_followup(question)
            if fixed:
                question = self._resolved_question = fixed
        # every tab: the topic of the last turn carried into "atha close pannu", "arun ku mattum?", "mutton?", "evlo?"
        if not self._busy() and self.vendor_id is not None and not self.__dict__.get("_resolved_question"):
            said = self._carry_topic(question)
            if said and said[0] == "say":
                return said[1]
            if said:
                if getattr(self, "_force_lang", None) not in (L.EN, L.TA, L.TANGLISH):
                    self._force_lang = L.TA if L.TAMIL_SCRIPT_RE.search(typed_q0) else self._talk_lang(typed_q0)
                question = self._resolved_question = said[1]
                app_only_text = self._app_only(question, typed_q0)
                if app_only_text:
                    return app_only_text
        # HR: "raja va remove pannu" = lay off Raja (the menu's "remove" is the Secretary's)
        if self.role == "hr" and not self._busy():
            m = re.fullmatch(r"\W*([a-z]{3,})\s+(?:va|vai|ai|a|ah)\s+(?:remove|thookk?\w*|anupp\w*|nikk?al\w*)\s*(?:pannu\w*|pannidu)?\W*",
                             question, re.I)
            if m and m.group(1).lower() not in ("staff", "aala", "aal", "avanga", "avangala", "worker", "employee", "ellaaraiyum",
                                                 "ellarayum", "job", "post", "applicant", "candidate"):
                self._force_lang = self._talk_lang(question)
                question = f"{m.group(1)} layoff"
        # "sari enna pannalam" in HR / Accounting / Admin: next steps from this tab's own data, never the help menu
        if not self._busy() and self.vendor_id is not None and self.role in ("hr", "accounting", "admin") \
                and _WHAT_NOW_RE.fullmatch(question) and not re.search(
                    r"\b(sales|vyabaram|offers?|menu|dish\w*|poster\w*|video\w*|business|bill\w*)\b", question, re.I):
            return self._next_steps(self._talk_lang(question) if not L.TAMIL_SCRIPT_RE.search(typed_q0) else L.TA)
        # "yen kammi aachu?", "vera enna pannalam?": answered naturally from the facts and the last turns
        # voice in Tamil script: "எனக்கு இந்த சபாத்தியை விஷயம் ரெமோ பண்ணிடு" = "chapathi remove pannidu" -> the menu
        # editor, before the words "விஷயம்" / "இந்த" can send it to posts / counts
        menu_asking = bool(self.menu and self.menu.pending and not self.menu.awaiting_confirm
                           and not (getattr(self, "offer", None) and self.offer.pending))
        if re.search(r"[\u0B80-\u0BFF]", question) and (not self._busy() or menu_asking):
            norm = tanglish_normalizer.from_tamil_script(question)
            if norm != question and REMOVE_RE.search(norm) and not COUNTING_RE.search(norm):
                if not self.menu:
                    if self.vendor_id is not None and self.role not in C.MENU_EDIT_ROLES:
                        return L.wrong_role(self.role, "admin", L.TA)
                elif (self.menu.parse_change(norm, norm) or {}).get("item"):
                    if menu_asking:
                        self.menu.cancel()            # a new dish named: the earlier "which dish?" is dropped
                    started = self.menu.start(norm, L.TA, question, typed=norm)
                    if started:
                        self.last_lang = L.TA
                        return started
        if not self._busy() and self.vendor_id is not None and intents.HELP.search(question) and len(question.split()) <= 18:
            lg = getattr(self, "_force_lang", None)
            if lg not in (L.EN, L.TA, L.TANGLISH):
                lg = L.TA if L.TAMIL_SCRIPT_RE.search(typed_q0) else self._talk_lang(question)
            self.last_lang = lg
            return H.help_text(lg, self.role)
        if re.search(r"\b(?:vera|another|different|change|maath\w*)\s+(?:offer|discount)\b|வேற\s*ஆஃபர்", question, re.I) \
                and self.role in C.MEDIA_ROLES and getattr(self, "media_flow", None):
            mf = self.media_flow
            dish = (mf.pending.get("dish") if mf.pending else None) or getattr(self, "_last_media_dish", None) \
                or (getattr(self, "ctx", None) or {}).get("dish") or getattr(self, "_advice_dish", None)
            kind = (mf.pending.get("kind") if mf.pending else None) or "poster"
            if dish:
                mf.pending = {"dish": dish, "kind": kind, "waiting": "offer"}
                lg = getattr(self, "_force_lang", None)
                if lg not in (L.EN, L.TA, L.TANGLISH):
                    lg = L.TA if L.TAMIL_SCRIPT_RE.search(typed_q0) else self._talk_lang(question)
                self.last_lang = lg
                return _t3(lg,
                           f"Sure, what other offer should we put for {dish}? (Example: 20% Off, Buy 1 Get 1, Rs.50 Off)",
                           f"சரி, {dish}-க்கு வேற என்ன ஆஃபர் போடலாம்? (உதா: 20% Off, Buy 1 Get 1, Rs.50 Off)",
                           f"Sari, {dish}-ku vera enna offer podalam? (Example: 20% Off, Buy 1 Get 1, Rs.50 Off)")
        # "yen arun leave?", "overall business eppadi poguthu?": the agent brain picks read-only tools, reads the
        # rows (reasons / notes too) and answers from them only; a "why" with no recorded reason says so honestly
        if not self._busy() and self._brain_wanted(question):
            got = self._brain(question, typed_q0)
            if got:
                self.__dict__.pop("_force_lang", None)
                return got
        if conversation.FOLLOW_UP.match(question) and not self._busy():
            talk = self._converse(question)
            if talk:
                self.__dict__.pop("_force_lang", None)
                return talk
        # before the multi-question splitter: "what is your name HR name and sales manager name ..." is ONE question
        # about the assistants (never "sales" figures), and "டேய் இருக்கிறாயா" is a hello, in every tab
        social = self._social(question) or self._smalltalk(question)
        if social:
            self.__dict__.pop("_force_lang", None)
            return social
        several = self._ask_several(question)
        if several:
            self.__dict__.pop("_force_lang", None)
            return several
        try:
            answer = self._ask(question, show_sql)
            if not isinstance(answer, str):
                raise TypeError(f"answer was {type(answer).__name__}")
            nxt = self._turn.get("next")         # the answer ends with a suggestion: remember it for a plain "yes"
            self._next = dict(nxt, lang=getattr(self, "last_lang", L.EN)) if nxt and not self._busy() else None
            log_unrecognized(self.role, question, answer)
            # lock the language of a flow at its first step; forget it once nothing is pending any more
            if self._busy():
                if not getattr(self, "_flow_lang", None):
                    self._flow_lang = getattr(self, "last_lang", L.EN)
            else:
                self._flow_lang = None
        except Exception as e:      # zero-crash: the vendor never sees an error, only a helpful clarification
            self.__dict__.pop("_escaped", None)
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
        escaped = self.__dict__.pop("_escaped", None)
        sw = L.take_switch()
        if sw and answer and answer.strip() == sw[0].strip() and sw[1] in C.ROLES and sw[1] != self.role:
            self.switch_to = sw[1]
            if escaped:
                there = L.ROLE_NAMES[sw[1]][escaped]
                return _t3(escaped, f"Sorry, I misunderstood! Asking your {there} now.",
                           f"சாரி பாஸ், தப்பா புரிஞ்சுகிட்டேன்! {there} கிட்ட கேக்குறேன்.",
                           f"Sorry, thappa purinjikitten! {there} kitta kekkuren.")
            return answer
        if escaped and answer:
            answer = _t3(escaped, "Sorry, I misunderstood!", "சாரி பாஸ், தப்பா புரிஞ்சுகிட்டேன்!",
                         "Sorry, thappa purinjikitten!") + "\n" + answer
        if answer and getattr(self, "hr", None) and not self.hr.pending:
            nudge = self.hr.result_nudge(getattr(self, "last_lang", L.EN))   # finished interviews with no result yet
            if nudge:
                answer += "\n\n" + nudge
        return self._drain_queue(question, answer)       # "job post podu and candidate add pannu": the next change

    def _ask_several(self, text: str) -> str | None:
        """More than one question in one message: answer each one. None = a single question."""
        if self.vendor_id is None or self._busy() or getattr(self, "_in_several", False):
            return None
        parts = split_questions(text)
        lang = L.detect(text)
        if len(parts) == 2 and any(talk_route.JOB_RE.search(p) for p in parts) \
                and any(hr_editor.hire_need(p, any_role=True) for p in parts):
            return None                              # "enakku waiter venum, job post podu": ONE job post for that role
        if len(parts) >= 2 and all(len(p.split()) >= 2 for p in parts):
            writes = [p for p in parts if self._is_write(p)]
            reads = [p for p in parts if p not in writes]
            self._in_several = True
            try:
                out, n = [], 0
                for p in reads[:10]:                 # questions first: each answered by the manager it belongs to
                    n += 1
                    out.append(f"{n}. {p}\n{self._answer_part(p)}")
                if len(reads) > 10:
                    out.append({L.EN: "(I answered the first 10. Please send the rest again.)",
                                L.TA: "(முதல் 10 கேள்விகளுக்கு பதில் சொன்னேன். மீதியை மறுபடி அனுப்புங்கள்.)",
                                L.TANGLISH: "(Mudhal 10 ku badhil sonnen. Meedhiya marupadi anuppunga.)"}[lang])
            finally:
                self._in_several = False
            self.switch_to = None
            if writes:                               # changes: the first one now, the rest one after another
                if self.role == "secretary":
                    hr_writes = [w for w in writes if self._is_hr_write(w)]
                    other_writes = [w for w in writes if w not in hr_writes]
                    for hw in hr_writes:
                        n += 1
                        if hr_editor.enabled():
                            peer = self._peer("hr")
                            h_ans = peer.ask(hw)
                            out.append(f"{n}. [HR Manager] {hw}\n{h_ans}")
                        else:
                            out.append(f"{n}. [HR Manager] {hw}\n" + _t3(
                                lang, "Queued for HR Manager: open the HR Manager tab to confirm this staff action.",
                                "HR மேலாளருக்கு அனுப்பப்பட்டது: இதை உறுதி செய்ய HR Manager டேப்பைப் பாருங்கள்.",
                                "HR Manager kitta assign pannitten: idha confirm panna HR Manager tab paarunga."))
                    if other_writes:
                        self._action_queue = list(other_writes[1:5])
                        first = self.ask(other_writes[0])
                        self.switch_to = None
                        n += 1
                        out.append(f"{n}. {other_writes[0]}\n{first}")
                        if self._action_queue and self._busy():
                            out.append(self._queue_note(lang))
                    return "\n\n".join(out)
                self._action_queue = list(writes[1:5])
                first = self.ask(writes[0])
                if self.switch_to:                   # a change for another tab: say so, never do it from here
                    self._action_queue = []
                n += 1
                out.append((f"{n}. {writes[0]}\n" if out or self._action_queue else "") + first)
                self.switch_to = None
                if self._action_queue and self._busy():
                    out.append(self._queue_note(lang))
            return "\n\n".join(out)
        if len(re.findall(r"→|->|=>", text)) >= 2 or (len(text.split()) > 30 and len(_ASKING.findall(text)) >= 4):
            return {L.EN: "There are many questions in one line. Please ask them one by one, or put each on its own line.",
                    L.TA: "ஒரே வரியில் பல கேள்விகள் உள்ளன. ஒவ்வொன்றாக கேளுங்கள், அல்லது ஒரு வரிக்கு ஒரு கேள்வி எழுதுங்கள்.",
                    L.TANGLISH: "Ore varila niraya questions irukku. Onnu onna kelunga, illa oru varikku oru question podunga."}[lang]
        return None

    # ------------------------------------------------------------ several questions / changes in one message
    def _busy(self) -> bool:
        """A step-by-step change is waiting for the vendor's answer (menu, offer, HR, poster / video)."""
        mf = getattr(self, "media_flow", None)
        return bool((self.menu and self.menu.pending) or (getattr(self, "offer", None) and self.offer.pending)
                    or (getattr(self, "hr", None) and self.hr.pending)
                    or (mf and mf.pending and mf.pending.get("waiting") != "done"))

    def _is_business_question(self, question: str) -> bool:
        """While a flow waits for a dish / price / offer / Yes-No: is this reply really a question or command for
        one of the managers ("inniku sales evlo", "staff ethana peru", "pending bills evlo", "offer podu")?
        Yes / no / cancel, a number, an offer value ("20% off"), a plain name and a fix are answers, not questions."""
        q = (question or "").strip()
        if not q or L.YES_RE.match(q) or L.NO_RE.match(q) or media_bridge.CANCEL.match(q):
            return False
        t = tanglish_normalizer.from_tamil_script(q)
        if re.fullmatch(r"[\s\d.,%₹/+-]*(?:rs\.?|rupees?|off)?[\s\d.,%₹/+-]*", t, re.I):
            return False                                    # "80", "Rs.50", "20%"
        if self._waiting_for() in FREE_TEXT_STEPS:
            return False                                    # a reason / what to change is free text, never a question
        if self._waiting_for() in hr_jobpost.STEPS and hr_jobpost.accepts(self._waiting_for(), q):
            return False                                    # "yaar venaalum" at the gender step: an answer
        mf = getattr(self, "media_flow", None)
        media_on = bool(mf and mf.active)
        if media_bridge.parse_offer(t) and media_on:
            return False                                    # "20% off" / "buy 1 get 1" answers the offer question
        if (self.menu and self.menu.pending and self.menu.is_correction(q)) or (
                getattr(self, "hr", None) and self.hr.pending and self.hr.is_correction(q)):
            return False
        # a new offer / poster while the menu / HR / offer form waits ("offer podu" at "vilai evlo?")
        if not media_on and (media_bridge.starts_guided_offer(t) or media_bridge.parse_media_command(t)):
            return True
        if not FLOW_ASK_RE.search(t) and not L.TAMIL_SCRIPT_RE.search(q):
            return False                                    # no question word: a dish / person / category name
        eng = L.tamil_to_english(q) if L.TAMIL_SCRIPT_RE.search(q) else t
        if L.TAMIL_SCRIPT_RE.search(q) and not FLOW_ASK_RE.search(eng + " " + t):
            return False
        std = L.casual_to_standard(L.fix_spelling(t))
        routed = tanglish_normalizer.normalize(std, for_routing=True)
        if not (intents.has_topic(routed) or intents.has_topic(eng)):
            return False
        # the flow's own subject is still an answer: "vilai evlo vekkalaam?" at the price step
        waiting = self._waiting_for()
        if waiting in ("price", "value") and re.search(r"\b(price|vilai|rate|cost)\b|விலை", routed + " " + eng, re.I) \
                and not re.search(r"\b(vith|vikk|sold|sales)", routed, re.I):
            return False
        try:
            return intents.match(routed, eng) is not None or intents.match(std, eng) is not None
        except Exception:
            return False

    def _waiting_for(self) -> str | None:
        for ed in (self.menu, getattr(self, "offer", None), getattr(self, "hr", None)):
            p = getattr(ed, "pending", None) if ed else None
            if p:
                return getattr(p, "waiting", None) or (p.get("waiting") if isinstance(p, dict) else None)
        mf = getattr(self, "media_flow", None)
        return mf.pending.get("waiting") if mf and mf.pending else None

    def _cancel_all(self) -> None:
        for ed in (self.menu, getattr(self, "offer", None), getattr(self, "hr", None), getattr(self, "media_flow", None)):
            try:
                if ed:
                    ed.cancel()
            except Exception:
                pass

    def _is_hr_write(self, part: str) -> bool:
        try:
            probe = hr_editor.HrEditor(self.vendor_id)
            probe.start(part, L.EN)
            if probe.pending is not None:
                return True
        except Exception:
            pass
        return bool(re.search(r"\b(leave|job\s*post|layoff|shortlist|interview|hire)\b", part, re.I)
                    and re.search(r"\b(pottu\w*|podu\w*|pannu\w*|mark|add|set)\b", part, re.I))

    def _is_write(self, part: str) -> bool:
        """This piece asks me to change something (a menu dish, an offer, a poster / video, an HR change)."""
        try:
            if looks_like_menu_change(part) or offer_editor.OfferEditor.is_offer_create(part):
                return True
            if media_bridge.parse_media_command(part):
                return True
            if getattr(self, "hr", None) or self.role == "secretary":
                return self._is_hr_write(part)
        except Exception:
            return False
        return False

    def _peer(self, role: str) -> "Secretary":
        """A read-only helper for another manager's question inside a multi-question message."""
        peers = self.__dict__.setdefault("_peers", {})
        if role not in peers:
            peers[role] = Secretary(self.vendor_id, role)
        return peers[role]

    def _answer_part(self, part: str) -> str:
        """One question of several: answered here, or by the manager it belongs to (Sales + Accounting in one message)."""
        ans = self.ask(part)
        to = self.switch_to
        self.switch_to = None
        if not to or to == self.role:
            return ans
        try:
            peer = self._peer(to)
            got = peer.ask(part)
            if peer._busy():                         # a change belongs in that tab: only point there
                peer._cancel_all()
                return ans
            return f"[{L.TAB_NAMES.get(to, to)}] {got}"
        except Exception:
            return ans

    def _queue_note(self, lang: str) -> str:
        rest = ", ".join(f'"{p}"' for p in self._action_queue)
        return {L.EN: f"(After this I will continue with: {rest})", L.TA: f"(இது முடிந்ததும் அடுத்து: {rest})",
                L.TANGLISH: f"(Idhu mudinjadhum adutha task: {rest})"}[lang]

    def _drain_queue(self, question: str, answer: str) -> str:
        """The change asked earlier in the same message is done (or was said no to): go on with the next one."""
        queue = getattr(self, "_action_queue", None)
        if not queue or self._busy() or getattr(self, "_in_several", False):
            return answer
        if L.NO_RE.match(question or "") or re.fullmatch(r"\s*(cancel|stop|niruthu\w*|vendaam|venam|vidu)\s*[.!]*", question or "", re.I):
            self._action_queue = []                  # "no" to the first change: the rest are dropped as well
            return answer
        nxt = queue.pop(0)
        lang = getattr(self, "last_lang", L.EN)
        head = {L.EN: f"Next: {nxt}", L.TA: f"அடுத்து: {nxt}", L.TANGLISH: f"Adutha task: {nxt}"}.get(lang, f"Next: {nxt}")
        follow = self.ask(nxt)
        self.switch_to = None
        return (answer + "\n\n" if answer else "") + head + "\n" + follow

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

    def _social(self, question: str) -> str | None:
        """Check-ins ("are you there", "டேய் இருக்கிறாயா") and the names of all five assistants, in any tab.
        Only when no change is half-done (a reply inside a flow is never taken for a hello)."""
        if self._busy() or self.vendor_id is None:
            return None
        lang = L.detect(question)
        if lang == L.EN and re.search(r"\b(dei|dey|da|di|iru\w*|irr\w*|uyir\w*|ella\w*|sollu\w*|peru|peyar|kekk?udha|machan)\b",
                                      question, re.I):
            lang = L.TANGLISH
        if lang == L.EN and getattr(self, "last_lang", L.EN) != L.EN and len(question.split()) <= 3:
            lang = self.last_lang
        if nicknames.asks_all_names(question):
            self.last_lang = lang
            names = nicknames.all_names(self.vendor_id)
            none = {L.EN: "no name given yet", L.TA: "இன்னும் பெயர் வைக்கவில்லை", L.TANGLISH: "innum peru vekkala"}[lang]
            lines = [f"{i}. {L.ROLE_NAMES[r][lang]}: " + (f"{names[r]}" if names[r] else none)
                     + (" " + {L.EN: "(this tab)", L.TA: "(இந்த டேப்)", L.TANGLISH: "(indha tab)"}[lang] if r == self.role else "")
                     for i, r in enumerate(names, 1)]
            head = {L.EN: "Your 5 assistants and their names:", L.TA: "உங்கள் 5 உதவியாளர்களும் அவர்களின் பெயர்களும்:",
                    L.TANGLISH: "Unga 5 assistants um avanga perum:"}[lang]
            tip = {L.EN: "\nTo give a name, open that tab and say: \"your name is Lov\".",
                   L.TA: "\nபெயர் வைக்க, அந்த டேப்பைத் திறந்து சொல்லுங்கள்: \"உன் பெயர் லவ்\".",
                   L.TANGLISH: "\nPeru vekka, andha tab la \"un peru Lov\" nu sollunga."}[lang]
            return head + "\n" + "\n".join(lines) + (tip if not all(names.values()) else "")
        nick = nicknames.get(self.vendor_id, self.role)
        if nick and nicknames.is_check_in(question, nick):
            return None                   # "bro irrukiya": called by its own name -> the nickname check-in answers
        if nicknames.CHECK_IN.fullmatch(question):
            self.last_lang = lang
            rn = L.ROLE_NAMES[self.role][lang]
            me = {L.EN: f"{nick}, your {rn}" if nick else f"your {rn}", L.TA: f"{nick}, உங்கள் {rn}" if nick else f"உங்கள் {rn}",
                  L.TANGLISH: f"{nick}, unga {rn}" if nick else f"unga {rn}"}[lang]
            return _t3(lang, f"Yes, I'm right here! I'm {me}. How can I help you?",
                       f"ஆமாம், இங்கேதான் இருக்கேன்! நான் {me}. சொல்லுங்கள், என்ன உதவி வேண்டும்?",
                       f"Aama, ingae dhaan irukken! Naan {me}. Sollunga, enna help venum?")
        return None

    # "offer create pannalaamaa?", "aidiyaa kudu", "enna offer podalaam", "vera idea": the Secretary suggests ONE offer
    # from its own data (menu + offers) and waits for Yes / No. Yes -> the offer poster flow for that dish.
    _IDEA_ASK = re.compile(
        r"\b(?:offers?|promo\w*|posters?|videos?|discount)\b.*\b(?:pannalaam\w*|pannalam\w*|podalaam\w*|podalam\w*|podlam\w*|podlamanu|podlama|"
        r"create\s+pannalaam\w*|seyyalaam\w*|idea\w*|aidiy\w*|suggest\w*|enna\s+pannalaam)|"
        r"\b(?:offer|promo|poster|video)\s+(?:idea|aidiy\w*|suggestion|yosanai)\w*\s*(?:kudu|kodu|sollu|tha|thaa|venum|kudunga|sollunga)?\b|"
        r"\b(?:shall|should|can)\s+(?:i|we)\s+(?:create|make|put|run|start)\s+(?:an?\s+|some\s+)?(?:new\s+)?(?:offer|promo|poster|video)|"
        r"\b(?:any|an|some|give\s+me\s+an?)\s+(?:offer\s+)?ideas?\b|\bsuggest\s+(?:an?\s+)?offer|"
        r"^\s*(?:vera|veru|innoru|another|next)\s+(?:idea|aidiy\w*|offer\s+idea|suggestion)\b|"
        r"\b(?:entha|endha|which|ethu|edhu)\s+(?:dish\w*|item\w*)\s*(?:ku|kku|for)?\s*(?:offer\s+|poster\s+)?(?:podalam\w*|podalaam\w*|"
        r"pannalam\w*|pannalaam\w*|podanum|best)|"
        r"ஆஃபர்\S*.*(?:போடலாமா|பண்ணலாமா|போடலாம்|பண்ணலாம்|ஐடியா)|வேற\s*ஐடியா", re.I)

    def _offer_idea(self, question: str, lang: str) -> str | None:
        if (self.role not in C.MEDIA_ROLES and self.role != "sales") or self.vendor_id is None or self._busy() \
                or not question:
            return None
        if not self._IDEA_ASK.search(question) or media_bridge.parse_offer(question):
            return None                                  # "chicken biryani ku 20% podalaamaa" names it: the normal flow
        again = bool(re.match(r"\s*(?:vera|veru|innoru|another|next|வேற)\b", question, re.I))
        dish = media_bridge._dish_from(question)
        talk = re.compile(r"(?i)^(?:enna|ena|sollra|solra|sollu|sollunga|any|ideas?|aidiy\w*|suggest\w*|yosanai|boss|da|pa|"
                          r"sari|seri|ok\w*|entha|endha|ethu|edhu|which|dish|dishes|item|nee|neenga|theriyala|"
                          r"avanga\w*|customers?|ellaarukkum|ellarukkum|"
                          r"kasdamar\w*|customers?\w*|izhukk\w*|izhuk\w*|attract\w*|inniku|innaiku|today|naalaikku|weekend|"
                          r"ethaavathu|edhavadhu|edhaavadhu|ethavathu|ethachum|edhachum|kudu|kodu|thaa|tha|venum|give|some|"
                          r"ஏதாவது|ஏதாச்சும்|போடலாமா|போடலாம்|பண்ணலாமா|பண்ணலாம்|ஐடியா|குடு|கொடு|தா|சொல்லு|என்ன|ஆஃபர்)$")
        dish = " ".join(w for w in dish.split() if not talk.match(w.strip("?.!,")))
        if dish and not again:
            # a dish is named: its own offer flow (or "not on the menu, add?"). A lone word that is not on the menu and
            # not marked as the target ("enna", "suggest", "ஏதாவது") is talk, not a dish.
            on_menu = bool(self.media_flow and self.media_flow.mb.menu_matches(self.vendor_id, dish))
            marked = re.search(rf"{re.escape(dish.split()[-1])}\S*\s*(?:ku|kku|kkum|க்கு)\b|\bfor\s+{re.escape(dish)}",
                               tanglish_normalizer.from_tamil_script(question), re.I)
            if on_menu or len(dish.split()) >= 2 or marked:
                return None
        queue = getattr(self, "_ideas", None)
        if not again or not queue:
            try:
                self._ensure_conn()
                self._apply_scope()                      # this vendor's rows only
                with self.conn.cursor() as cur:
                    queue = H.offer_ideas(cur)
            except Exception as e:
                self._log_error(question, e)
                return None
            if again and queue:
                queue = queue[1:] or queue
        if not queue:
            return _t3(lang, "Your menu has no dishes I can suggest an offer for yet. Add a dish first, then I can help.",
                       "ஆஃபர் சொல்ல உங்க மெனுவில் டிஷ் இல்லை. முதல்ல ஒரு டிஷ் சேருங்க.",
                       "Offer suggest panna unga menu la dish illa boss. Mudhalla oru dish add pannunga.")
        it, self._ideas = queue[0], queue[1:]
        d, p = it["dish"], it["pct"]
        why = it["why"][{L.EN: 0, L.TA: 1}.get(lang, 2)]
        cmd = f"{d} ku {p}% offer poster podu"
        nxt = {"role": "secretary", "idea": True, "do": {L.EN: cmd, L.TANGLISH: cmd, L.TA: cmd}}
        self._turn["next"] = nxt
        self._next = dict(nxt, lang=lang)          # also when answered before the turn's own bookkeeping
        self.last_lang = lang
        return _t3(lang, f"Sure, let's do one! {why} Shall I make a {p}% offer poster for {d}? (Yes / No)",
                   f"பண்ணலாம்! {why} {d} க்கு {p}% ஆஃபர் போஸ்டர் போடலாமா? (ஆமா / வேண்டாம்)",
                   f"Pannalaam boss! {why} {d} ku {p}% offer poster podalaama? (Yes / No)")

    def _talk_lang(self, question: str) -> str:
        lang = L.detect(question)
        if lang == L.EN and re.search(r"\b(dei|dey|da|di|machan|pa|nga|boss|eppadi|epdi|enna|panra|panringa|sollu\w*|"
                                      r"nalla|irukk?\w*|saa?pt\w*|potta\w*|pannalaa?m|podalaa?m\w*|kammi\w*|ku|kku|nee|naan|unakku|onakku|"
                                      r"thapp?\w*|puri\w*|theri\w*|sol(?:ra|ren|radhu|lradhu)|pes\w*)\b",
                                      question, re.I):
            lang = L.TANGLISH
        if lang == L.EN and getattr(self, "last_lang", L.EN) != L.EN and len(question.split()) <= 2:
            lang = self.last_lang
        return lang

    def briefing(self, lang: str = L.TANGLISH) -> str:
        """Proactive Chief-of-Staff live executive briefing + 1 concrete actionable suggestion."""
        if self.vendor_id is None:
            return L.msg(f"greeting_{self.role}", lang)
        try:
            self._ensure_conn()
            self._apply_scope()
            with self.conn.cursor() as cur:
                b_cnt, b_tot = H._rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price),0) FROM bills WHERE DATE(created_at)=CURDATE() AND payment_status IN ('paid','success')")[0]
                tot_cnt, tot_amt = H._rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price),0) FROM bills WHERE payment_status IN ('paid','success')")[0]
                pend_cnt, pend_tot = H._rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price),0) FROM bills WHERE payment_status='pending'")[0]
                staff_cnt = H._rows(cur, "SELECT COUNT(*) FROM staff")[0][0]
                att_p, att_l = H._rows(cur, "SELECT COALESCE(SUM(is_leave=0),0), COALESCE(SUM(is_leave=1),0) FROM attendance WHERE attendance_date=CURDATE()")[0]
                act_offers = H._rows(cur, "SELECT COUNT(*) FROM offers WHERE validity_to >= NOW()")[0][0]
                rev_cnt, avg_rat = H._rows(cur, "SELECT COUNT(*), ROUND(COALESCE(AVG(rating),0),2) FROM vendor_reviews WHERE is_hidden=0")[0]
                top_row = H._rows(cur, "SELECT product_name FROM menu_items WHERE is_available=1 ORDER BY is_bestseller DESC, id ASC LIMIT 1")
                dish = top_row[0][0] if top_row else "Chicken biriyani"
                pay_alert = hr_quick.salary_alert(cur, self.vendor_id, lang) if self.role == "hr" else None
        except Exception:
            return L.msg(f"greeting_{self.role}", lang)
        cmd = f"{dish} ku 15% offer poster podu"
        self._next = {"role": "secretary", "idea": True, "lang": lang,
                      "do": {L.EN: cmd, L.TA: cmd, L.TANGLISH: cmd}}
        self.last_lang = lang
        sales_txt_en = f"{int(b_cnt)} bills today (Rs.{H._money(b_tot)})" if int(b_cnt) else f"{int(tot_cnt)} total bills (Rs.{H._money(tot_amt)}), 0 today"
        sales_txt_ta = f"இன்று {int(b_cnt)} பில்கள் (ரூ.{H._money(b_tot)})" if int(b_cnt) else f"மொத்தம் {int(tot_cnt)} பில்கள் (ரூ.{H._money(tot_amt)}), இன்று 0"
        sales_txt_tg = f"inniku {int(b_cnt)} bills (Rs.{H._money(b_tot)})" if int(b_cnt) else f"motham {int(tot_cnt)} bills (Rs.{H._money(tot_amt)}), inniku 0"
        text = _t3(lang,
                   f"Welcome back! Live shop briefing for {self.vendor_name}:\n"
                   f"- Sales: {sales_txt_en} | Active offers: {int(act_offers)}\n"
                   f"- Staff: {int(staff_cnt)} total (today: {int(att_p)} present, {int(att_l)} leave)\n"
                   f"- Pending bills: {int(pend_cnt)} (Rs.{H._money(pend_tot)}) | Reviews: {int(rev_cnt)} ({avg_rat}/5)\n"
                   f"Suggestion: {dish} is a great pick — shall I create a 15% Off offer poster for {dish}? (Yes / No)",
                   f"வணக்கம்! {self.vendor_name} இன்றைய சுருக்கம்:\n"
                   f"- விற்பனை: {sales_txt_ta} | செயலில் உள்ள ஆஃபர்கள்: {int(act_offers)}\n"
                   f"- ஊழியர்கள்: {int(staff_cnt)} (இன்று: {int(att_p)} வருகை, {int(att_l)} விடுப்பு)\n"
                   f"- நிலுவை பில்கள்: {int(pend_cnt)} (ரூ.{H._money(pend_tot)}) | ரிவ்யூ: {int(rev_cnt)} ({avg_rat}/5)\n"
                   f"பரிந்துரை: {dish}-க்கு 15% ஆஃபர் போஸ்டர் போடலாமா? (ஆம் / இல்லை)",
                   f"Vanakkam boss! {self.vendor_name} live briefing:\n"
                   f"- Sales: {sales_txt_tg} | Active offers: {int(act_offers)}\n"
                   f"- Staff: {int(staff_cnt)} peru (inniku: {int(att_p)} present, {int(att_l)} leave)\n"
                   f"- Pending bills: {int(pend_cnt)} (Rs.{H._money(pend_tot)}) | Reviews: {int(rev_cnt)} ({avg_rat}/5)\n"
                   f"Suggestion: {dish} ku 15% Off offer poster podalama? (Yes / No)")
        if pay_alert:                    # HR home: salary days from a finished pay cycle still unpaid (hr_quick.salary_alert)
            head, _, last = text.rpartition("\n")
            text = f"{head}\n- {pay_alert}\n{last}"
        return text

    def _smalltalk(self, question: str) -> str | None:
        """'how are you' / 'enna panra' / 'எப்படி இருக்க' -> a warm reply and this manager's help. Business advice
        ('offer pottaa eppadi irukkum', 'sales kammiya enna pannalam') -> ideas from the real sales data (Marketing tab;
        the other tabs hand the question to Marketing, whose tables hold the figures)."""
        if self._busy() or self.vendor_id is None:
            return None
        if self.role == "secretary" and re.fullmatch(
                r"\W*(?:briefing(?:\s+kodu)?|inniku\s+ep+a?di\s+irukku\w*|epdi\s+irukku\w*)\W*", question or "", re.I):
            lang = L.TA if L.TAMIL_SCRIPT_RE.search(question) else self._talk_lang(question)
            return self.briefing(lang)
        if re.fullmatch(r"\s*call\.?\s*", question or "", re.I):
            lang = getattr(self, "last_lang", L.EN)
            if self.role == "secretary":
                return _t3(lang,
                           "Hello! I'm your Personal Secretary. How can I help you today?",
                           "வணக்கம்! நான் உங்கள் Personal Secretary. என்ன உதவி வேண்டும் சொல்லுங்கள்?",
                           "Vanakkam boss! Naan unga Personal Secretary. Enna help venum sollunga?")
            return smalltalk.reply("hi", self.role, lang, L.ROLE_NAMES[self.role][lang], nicknames.get(self.vendor_id, self.role))
        k = smalltalk.kind(question)
        if k:
            lang = self._talk_lang(question)
            self.last_lang = lang
            if self.role == "secretary" and k == "hi":
                return _t3(lang,
                           "Hello! I'm your Personal Secretary. How can I help you today?",
                           "வணக்கம்! நான் உங்கள் Personal Secretary. என்ன உதவி வேண்டும் சொல்லுங்கள்?",
                           "Vanakkam boss! Naan unga Personal Secretary. Enna help venum sollunga?")
            return smalltalk.reply(k, self.role, lang, L.ROLE_NAMES[self.role][lang], nicknames.get(self.vendor_id, self.role))
        if self.role == "secretary" and re.search(
                r"\b(?:enna\s+pannalam\s+(?:suggestion|idea)|(?:^|\s)(?:suggestion|idea)\s+sollu)\b|என்ன\s*பண்ணலாம்.*(?:சொல்லு|suggestion)",
                question or "", re.I) and not re.search(r"\b(offers?|posters?|videos?)\b|ஆஃபர்|போஸ்டர்|வீடியோ", question or "", re.I):
            return None
        typed = tanglish_normalizer.from_tamil_script(question)
        forced = getattr(self, "_force_lang", None)    # Tamil script read as Latin: the answer stays Tamil
        idea = self._offer_idea(question, forced if forced in (L.EN, L.TA, L.TANGLISH) else self._talk_lang(question))
        if idea:
            return idea
        if not (smalltalk.is_advice(question) or smalltalk.is_advice(typed)):
            return None
        bare_idea = bool(smalltalk.BARE_IDEA.search(question) or smalltalk.BARE_IDEA.search(typed))
        if self.role not in ("marketing", "secretary") and not bare_idea and not (smalltalk.is_dish_advice(question) or smalltalk.is_dish_advice(typed)):
            return None        # "business improve panna idea": this manager's own insight (warmth) answers it
        lang = self._talk_lang(question)
        self.last_lang = lang
        if self.role not in ("marketing", "secretary"):
            self.switch_to, self.switch_question, self.switch_lang = "marketing", question, lang
            return _t3(lang, "Good question! For that I need your sales figures - asking your Marketing Manager now.",
                       "நல்ல கேள்வி! இதற்கு உங்கள் விற்பனை விவரங்கள் வேண்டும் - மார்க்கெட்டிங் மேலாளரிடம் கேட்கிறேன்.",
                       "Nalla kelvi boss! Idhukku unga sales data paakanum - Marketing Manager kitta kekkuren.")
        ctx_dish = (getattr(self, "ctx", None) or {}).get("dish")

        def advice(lg: str):
            self._ensure_conn()
            self._apply_scope()                 # this vendor's rows only (fail closed: an error refuses below)
            with self.conn.cursor() as cur:
                return H.business_advice(cur, typed, lg, ctx_dish)
        render = lambda lg: advice(lg)[0]
        try:
            text, dish = advice(lang)
            with self.conn.cursor() as cur:
                facts, nums = H.business_facts(cur)
        except pymysql.MySQLError:
            return L.msg("no_access", lang)
        if dish and not H._CLEAN_NAME.fullmatch(dish.strip()):     # "aloo paratha / ... 58/" rows: offer the star dish
            top = re.search(r"Best sellers \(quantity sold\): (.+?) \d", facts)
            dish = top.group(1) if top else dish
        smart = self._smart_advice(question, lang, facts, nums, dish)
        lead = text.split(" - ")[0] + " - " + text.split(" - ")[1].split(".")[0] + "." if " - " in text else ""
        if smart and lead and len(lead) < 160:
            smart = lead + "\n" + smart            # the real figure first: "Chicken biriyani is your star dish - 60 sold."
        if smart:
            text = smart
            render = lambda lg, _r=render: (self._smart_advice(question, lg, facts, nums, dish) or _r(lg))
        self.last_reply = ("render", render)            # "tamil la sollu" re-renders the same advice
        self._turn["render"] = render
        if dish:                                         # "yes" -> the Personal Secretary starts that poster
            self._advice_dish = dish                     # "athukku 20% offer podu" means this dish
            self._next = {"role": "secretary", "lang": lang, "do": {
                L.EN: f"create an offer poster for {dish}", L.TANGLISH: f"{dish} ku offer poster create pannu",
                L.TA: f"{dish} ku offer poster create pannu"}}
        return text

    def _smart_advice(self, question: str, lang: str, facts: str, nums: set[float], dish: str | None) -> str | None:
        """'Business eppadi grow pannalam?': the model THINKS over this vendor's real figures and answers like a
        consultant. Every number it writes must be in the facts (or a plain offer percentage), else None and the
        data template answers. SLM_SMART_ADVICE=0 turns it off."""
        if os.getenv("SLM_SMART_ADVICE", "1") == "0":
            return None
        system = ("You are a friendly, sharp business consultant for a small food shop owner. Think about the owner's "
                  "question using ONLY the shop facts given. Give 3 short, practical ideas that fit THIS shop "
                  "(name the real dishes, days, hours from the facts), one sentence each. Do NOT write any price or "
                  "rupee amount. The only numbers allowed are ones copied from the facts and offer percentages like "
                  "10%, 15% or 20%. Never invent dishes, prices or customers. No headings. Reply in simple English.")
        model = os.getenv("SLM_ADVICE_MODEL", C.BASE_MODEL)   # qwen3 reasons best over the facts
        try:
            raw = chat([{"role": "system", "content": system},
                        {"role": "user", "content": f"Shop facts:\n{facts}\n\nOwner asks: {question}"}],
                       temperature=0.3, model=model)
        except Exception:                                   # Ollama down / slow: the template still answers
            return None
        ok = nums | {5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 1.0, 2.0, 3.0}

        def clean(sentence: str) -> bool:
            if re.search(r"\brs\.?|rupee|₹|\$|\bprice|yesterday|last week|online|\badd\b.*\bmenu", sentence, re.I):
                return False                               # prices / facts the data does not give
            for n in re.findall(r"\d[\d,]*(?:\.\d+)?", sentence):
                try:
                    if float(n.replace(",", "").rstrip(".")) not in ok:
                        return False
                except ValueError:
                    return False
            return True
        raw = re.sub(r"[*#`]+", "", raw or "")
        parts = [p.strip(" -•\t") for p in re.split(r"(?<=[.!?])\s+|\n+", raw) if p.strip(" -•\t")]
        keep = [p for p in parts if clean(p) and len(p) > 12]
        if len(keep) < 2:
            return None                                    # too little survived: the data template answers
        ideas = [re.sub(r"^\d+[.)]\s*", "", p) for p in keep]
        ideas = [i for i in ideas if len(i) > 12][:4]
        if len(ideas) < 2:
            return None
        head = _t3(lang, "I looked at your shop's data. My ideas:", "உங்கள் கடையின் தரவைப் பார்த்தேன். என் யோசனைகள்:",
                   "Unga kadai data paathen boss. En yosanai:")
        out = head + "\n" + "\n".join(f"{k}. {i}" for k, i in enumerate(ideas, 1))
        if len(out) > 1200:
            return None
        if dish:
            out += "\n" + _t3(lang, f"Shall I make an offer poster for {dish} right now?",
                       f"{dish} க்கு இப்போதே ஆஃபர் போஸ்டர் போடலாமா?", f"{dish} ku ippove offer poster ready pannava?")
        return out

    def _repeat_in(self, target: str) -> str:
        self._switching = True
        self.last_lang = target          # following short replies continue in this language
        if getattr(self, "_flow_lang", None):
            self._flow_lang = target     # an explicit switch also moves an unfinished flow to that language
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
            if target == L.TA:
                # never the model's Tamil: the facts of the last single-row answer with the fixed Tamil labels
                ctx = getattr(self, "ctx", None) or {}
                if ctx.get("cols") and len(ctx.get("rows") or []) == 1:
                    return self._render_single(ctx["cols"], ctx["rows"][0], L.TA)
                return "இதைத் தமிழில் சரியாகச் சொல்ல முடியவில்லை - ஆங்கிலத்தில்:\n" + value
            if target == L.EN:
                return value
            out = self._translate(value, target)
            return value if L.TAMIL_SCRIPT_RE.search(out or "") or not (out or "").strip() else out
        return L.msg("no_previous", target)

    def _ask(self, question: str, show_sql: bool) -> str:
        if not question:
            return ""
        # "tamil la sollu" -> repeat the previous answer in that language
        target = L.switch_request(question)
        if target:
            return self._repeat_in(target)

        self.prev_lang = getattr(self, "last_lang", L.EN)
        # typing typos and Tamil case endings, before any intent / flow / lookup: "briyanikuu 20% offr vidoe" ->
        # "biryani kuu 20% offer video", "Arunkuu salary" -> "Arun kuu salary" (also inside a flow, but never while a
        # new name or free text is being typed)
        typed_raw = question
        cleaned = tanglish_normalizer.clean_typing(question, self._own_words())
        if not (self._busy() and self._waiting_for() in VERBATIM_STEPS):
            question = cleaned
        elif cleaned != question and self._is_business_question(tanglish_normalizer.phonetic(cleaned)):
            question = cleaned       # "inniku sals evlo" while a new dish name is typed: a question, never the name
        # spoken sound-alikes ("yattana pedu irukanga", "ni yari", "நியாரு") -> the words the rules know; inside a
        # flow only the fixed phrases (a dish name / a person's name being typed is never "corrected")
        question = tanglish_normalizer.phonetic(question, fuzzy=not self._busy())
        lang = L.detect(question)
        cut = {w.lower() for w in question.split() if tanglish_normalizer.SUFFIX_TOKEN.match(w)} - \
            {w.lower() for w in typed_raw.split()}
        if lang == L.EN and cut:
            lang = L.TANGLISH                   # "Arunukku attendnce": the cut ending ("ukku") is Tanglish
        # "yes", "no", "180", "Main Course": too short to tell -> keep the conversation's language
        in_menu_flow = bool(self.menu and self.menu.pending)
        if lang == L.EN and (in_menu_flow or len(question.split()) == 1 or L.is_neutral(question)) \
                and getattr(self, "last_lang", L.EN) != L.EN:
            lang = self.last_lang
        # a multi-step flow (menu / offer / poster-video / HR) keeps the language it was started in, whatever the
        # replies look like: "mushroom biryani" or "120" after "I want to add a new dish" is still answered in English.
        # Only an explicit "tamil la sollu" / "in English please" changes it (_repeat_in).
        own_lang = lang                         # the language of THIS message (a question escaping a flow keeps it)
        flow_lang = getattr(self, "_flow_lang", None)
        if flow_lang and self._busy():
            lang = flow_lang
            if getattr(self, "hr", None) and self.hr.pending and self.hr.pending.action == "job_create" \
                    and L.TAMIL_SCRIPT_RE.search(typed_raw or question or ""):
                lang = self._flow_lang = L.TA        # the vendor speaks Tamil in the job post: it continues in Tamil
        forced = self.__dict__.pop("_force_lang", None)
        if forced:
            lang = forced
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

        # the vendor asked a real business question in the middle of a flow ("inniku sales evlo" while the menu
        # waits for a price): drop the flow, say sorry once and answer the question (in its own tab)
        if self._busy() and self._is_business_question(question) and not (
                getattr(self, "hr", None) and self.hr.holds(question)) and not (
                getattr(self, "media_flow", None) and self.media_flow.pending
                and self.media_flow.pending.get("waiting") == "dish" and _ASK_ME_RE.search(question)):
            self._cancel_all()
            if not L.is_neutral(question):      # "inniku attendnce" after an English "interview": answered in Tanglish
                lang = self.last_lang = own_lang
            self._escaped = lang
            in_menu_flow = False

        # an unfinished menu change (waiting for a price, a Yes/No, ...)
        if self.menu and self.menu.pending:
            waiting = self.menu.pending.waiting
            moved_on = (waiting == "confirm" and not (L.YES_RE.match(question) or L.NO_RE.match(question))) or (
                waiting in ("name", "which", "category", "price")
                and ("?" in question or len(question.split()) > 5 or COUNTING_RE.search(question))) \
                or self.menu.is_new_command(question)
            if moved_on and self.menu.is_correction(question):
                moved_on = False                  # "not maasam biryani it's mashroom biryani": a fix, not a new topic
            if moved_on:
                self.menu.cancel()            # vendor moved on to something else: drop the unfinished change
            else:
                # dish/category names are kept as typed; only free-form "what to change" is translated
                english = self._to_english(question, lang) if waiting == "change" else question
                self.menu.last_dish = ""                         # "": nothing was saved by this reply
                reply = self.menu.reply(question, english, lang)
                if self.role == "admin":
                    self.ui["screen"] = "menu"
                if self.menu.last_dish != "":
                    self.last_dish = self.menu.last_dish        # added / edited (None after a removal)
                return reply

        # an unfinished offer (waiting for the type, value, dish, last day, Yes/No)
        if getattr(self, "offer", None) and self.offer.pending:
            waiting = self.offer.pending.waiting
            if lang == L.EN and self.offer.pending.data.get("lang", L.EN) != L.EN:
                lang = self.last_lang = self.offer.pending.data["lang"]     # "Veg Biryani", "10": keep the offer's language
            moved_on = (waiting == "confirm" and not (L.YES_RE.match(question) or L.NO_RE.match(question))) or (
                waiting != "confirm" and (len(question.split()) > 8 or offer_editor.HOWTO.search(question)
                                          or offer_editor.ASKING.search(question) and not re.search(r"\d", question)))
            # "illa offer video venum" at "which one?": a poster / video now, not the app offer
            moved_on = moved_on or bool(media_bridge._kind_in(tanglish_normalizer.fix_voice_words(question)))
            if moved_on:
                d_off = getattr(self.offer.pending, "data", {}) or {}
                tgt = d_off.get("target")
                if isinstance(tgt, dict) and tgt.get("name"):
                    self._last_offer_info = {
                        "dish": tgt["name"],
                        "discount": float(d_off["value"]) if d_off.get("otype") == "percentage" and d_off.get("value") else None,
                        "offer_text": f"RS.{int(float(d_off['value']))} OFF" if d_off.get("otype") == "fixed" and d_off.get("value") else None,
                    }
                self.offer.cancel()
            else:
                res_off = self.offer.reply(question, lang)
                if getattr(self.offer, "pending", None):
                    d_off = self.offer.pending.data or {}
                    tgt = d_off.get("target")
                    if isinstance(tgt, dict) and tgt.get("name"):
                        self._last_offer_info = {
                            "dish": tgt["name"],
                            "discount": float(d_off["value"]) if d_off.get("otype") == "percentage" and d_off.get("value") else None,
                            "offer_text": f"RS.{int(float(d_off['value']))} OFF" if d_off.get("otype") == "fixed" and d_off.get("value") else None,
                        }
                return res_off

        # an unfinished offer poster / video (waiting for the dish, poster-or-video, the offer)
        mf = getattr(self, "media_flow", None)
        if mf and mf.active and mf.awaiting_yes_no and not mf.answers_confirm(question):
            mf.cancel()                  # "offer create pannu" / "hmm" at the Yes / No gate: a new message, no loop
        if mf and mf.active:
            if lang == L.EN and mf.pending.get("lang", L.EN) != L.EN:
                lang = self.last_lang = mf.pending["lang"]          # "Chicken Biryani", "2": keep the flow's language
            moved_on = len(question.split()) > 8 and ASKING_MEDIA.search(question) and not media_bridge.parse_offer(question)
            if moved_on:
                mf.cancel()
            else:
                return self._media_flow_result(mf.step(question, lang), lang)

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
            if moved_on and waiting in hr_jobpost.STEPS and (hr_jobpost.accepts(waiting, question) or self.hr.holds(question)):
                moved_on = False                       # "yaar venaalum" at the gender step, "twenty thousand?" at the salary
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
            if polite == L.EN and re.search(r"\b(nee|ne|ni|neenga|nenga|yru|yr|yaru|yaaru|yaar|yar|peru|peyar|un|unakku|onakku)\b",
                                            question, re.I):
                polite = L.TANGLISH                  # "nee yru", "yru nee": asked in Tanglish
            if nick and re.search(r"\b(name|peru|peyar|per)\b|பெயர்", question, re.I):
                return _t3(polite, f"My name is {nick}. I'm your {rn} for {shop}.", f"என் பெயர் {nick}. நான் {shop} கடையின் {rn}.",
                           f"En peru {nick}. Naan {shop} oda {rn}.")
            me = f"{nick}, your {rn}" if nick else f"your {rn}"
            return _t3(polite, f"I'm {me}, the assistant for {shop}. I answer only from your own Ziddu data.",
                       f"நான் {nick + ', ' if nick else ''}உங்கள் {rn}, {shop} கடைக்கான உதவியாளர். உங்கள் Ziddu விவரங்களில் இருந்து மட்டுமே பதில் சொல்வேன்.",
                       f"Naan {nick + ', ' if nick else ''}unga {rn}, {shop} ku assistant. Unga Ziddu data la irundhu mattum dhaan badhil solluven.") \
                + "\n\n" + H.help_text(polite, self.role)
        # "bro irrukiya", "hey bro", "bro": the vendor calls the assistant by the name they gave it -> a warm check-in
        if nick and nicknames.is_check_in(question, nick):
            c_lang = L.TA if re.search(r"[\u0B80-\u0BFF]", question) else L.TANGLISH if (
                polite == L.TANGLISH or re.search(r"\b(iru\w*|irr\w*|dei|dey|da|di|machan|pa|ma|kekk?udha)\b", question, re.I)) \
                else polite
            self.last_lang = c_lang
            called = re.sub(r"[^\w\u0B80-\u0BFF]", "", nick) or nick
            return _t3(c_lang, "I'm right here! How can I help you?",
                       "இருக்கேன்! சொல்லுங்கள், என்ன உதவி வேண்டும்?",
                       f"Irukken {called}! Sollunga, enna help venum?")
        if GREETING_RE.fullmatch(question) or WHO_RE.fullmatch(question):
            # the greeting word decides the language, even mid-talk: hello / hi -> English, vanakkam / hey -> Tanglish,
            # வணக்கம் -> Tamil (an earlier Tanglish turn does not turn "hello" into Tanglish)
            g = _greet_lang(question)
            if g:
                lang = g
                self.last_lang = g
            if self.role == "hr" and GREETING_RE.fullmatch(question):   # "hello" / "hi": the exact warm HR greeting
                lang = lang if g else (self._talk_lang(question) if lang == L.EN else lang)
                return _t3(lang, L.HR_GREETING[L.EN], L.HR_GREETING[L.TA], L.HR_GREETING[L.TANGLISH])
            if nick and self.role == "hr":           # "unga peru enna": the warm HR voice, with the vendor's name for it
                lang = self._talk_lang(question) if lang == L.EN else lang
                return _t3(lang, L.HR_GREETING[L.EN].replace("I'm your", f"I'm {nick}, your"),
                           L.HR_GREETING[L.TA].replace("நான் உங்க", f"நான் {nick}, உங்க"),
                           L.HR_GREETING[L.TANGLISH].replace("Naan unga", f"Naan {nick}, unga"))
            if nick:
                lang = lang if g else (self._talk_lang(question) if lang == L.EN else lang)
                return _t3(lang, f"Hello! I'm {nick}, your {L.ROLE_NAMES[self.role][L.EN]}. How can I help you today?",
                           f"வணக்கம்! நான் {nick}, உங்கள் {L.ROLE_NAMES[self.role][L.TA]}. என்ன உதவி வேண்டும் சொல்லுங்கள்?",
                           f"Vanakkam! Naan {nick}, unga {L.ROLE_NAMES[self.role][L.TANGLISH]}. Enna help venum sollunga?")
            return L.msg(f"greeting_{self.role}", lang if g else (self._talk_lang(question) if lang == L.EN else lang))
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
        # "enna problem", "what happened", "why failed": explain the last poster / video error, in the vendor's language
        last_err = getattr(self, "_last_error", None)
        # "paravala logo venam" / "without logo": a logo is never required - make the last failed one again
        # (a vendor without a logo gets the text badge made from the shop name)
        if last_err and last_err.get("cmd") and NO_LOGO_RE.search(question) and len(question.split()) <= 8:
            n_lang = L.TA if re.search(r"[\u0B80-\u0BFF]", question) else L.TANGLISH if re.search(
                r"\b(paravala|paravaillai|venam|vendam|illama|illaama|illa)\b", question, re.I) else polite
            self.last_lang = n_lang
            return self._media(last_err["cmd"], n_lang)
        if last_err and WHY_FAILED_RE.search(question) and len(question.split()) <= 7:
            e_lang = L.TA if re.search(r"[\u0B80-\u0BFF]", question) else L.TANGLISH if (
                polite == L.TANGLISH or re.search(r"\b(enna|aachu|achu|yen|yaen|problem\s+enna)\b", question, re.I)) \
                else polite
            self.last_lang = e_lang
            return media_bridge.explain_error(last_err, e_lang)
        # nothing failed: a bare "enna problem" / "what happened" gets a warm all-clear, not the refusal
        # ("what happened to sales yesterday" is a real question and goes on)
        if not last_err and WHY_FAILED_RE.search(question) and len(question.split()) <= 4:
            n_lang = L.TA if re.search(r"[\u0B80-\u0BFF]", question) else L.TANGLISH if (
                polite == L.TANGLISH or re.search(r"\b(enna|aachu|achu|yen|yaen|problem\s+enna)\b", question, re.I)) \
                else polite
            self.last_lang = n_lang
            return media_bridge.all_clear(n_lang)

        # "Chicken Biryani ku 20% offer poster podu", "Create a promo video for Mutton Biryani 10% off"
        idea = self._offer_idea(question, polite)
        if idea:
            return idea
        media_cmd = media_bridge.parse_media_command(question) if self.vendor_id is not None else None
        if media_cmd:
            if not media_cmd.get("dish") and re.search(r"\b(sonnen|solren|ketten|kettaen)\b", question, re.I) \
                    and getattr(self, "_last_offer_info", None):
                info = self._last_offer_info
                media_cmd["dish"] = info.get("dish") or ""
                if media_cmd.get("discount") is None and not media_cmd.get("offer_text"):
                    media_cmd["discount"] = info.get("discount")
                    media_cmd["offer_text"] = info.get("offer_text")
            m_lang = L.TANGLISH if polite == L.EN and re.search(r"\b(podu|podunga|pannu|pannunga|ku|kku|venum|oru)\b",
                                                                question, re.I) else polite
            self.last_lang = m_lang
            self._raw_media_text = question
            return self._media(media_cmd, m_lang, ask_first=not self.__dict__.pop("_said_yes", False))
        ambig = media_bridge.parse_ambiguous_offer(question) if self.vendor_id is not None else None
        if ambig:
            o_lang = L.TANGLISH if polite == L.EN and re.search(
                r"\b(oru|podu|podanum|poda|ku|kku|venum|pannu|pannanum|kudu|kudunga)\b", question, re.I) else polite
            if not getattr(self, "media_flow", None):
                return L.wrong_role(self.role, "marketing", o_lang)
            self.last_lang = o_lang
            return self._media_flow_result(self.media_flow.start_choice(ambig, o_lang), o_lang)
        # "oru offer podu", "offer create pannanum": no offer value yet -> dish, poster or video, offer, step by step
        # (with a value and no poster / video word, e.g. "biryani ku 10% discount podu", it stays an app offer below)
        if self.vendor_id is not None and media_bridge.starts_guided_offer(question):
            o_lang = L.TANGLISH if polite == L.EN and re.search(
                r"\b(oru|podu|podanum|poda|ku|kku|venum|pannu|pannanum|kudu|kudunga)\b", question, re.I) else polite
            if not getattr(self, "media_flow", None):
                return L.wrong_role(self.role, "marketing", o_lang)
            self.last_lang = o_lang
            # Tanglish heard in Tamil script ("இன்று காப்பிற்குப் போடு" -> "inniku offer podu"): the flow reads the
            # Tanglish text, so the Tamil words are never taken for a dish name
            flow_q = tanglish_normalizer.from_tamil_script(question)
            return self._media_flow_result(self.media_flow.start(flow_q, o_lang), o_lang)

        typed_question = question              # dish names are taken from exactly what was typed
        question = L.fix_spelling(question)   # "shop adress" -> "shop address"
        # friend-style phrases -> the standard question ("inniku vyabaram epdi pochu?" -> "inniku sales evlo?")
        question = L.casual_to_standard(L.casual_to_standard_ta(question))   # Tamil and Latin phrases, whatever the language
        # shop-talk / voice-to-text words the rules do not know ("galla" -> sales, "aalu" -> staff, "sambalam" ->
        # salary); typed_question keeps the original for dish names, lang was already detected from it
        question = tanglish_normalizer.normalize(question, for_routing=True)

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
        elif self.role in ("secretary", "admin") and self.vendor_id is not None and BARE_LIST.fullmatch(question):
            # nothing to follow up on: repeat an offers / posts question, otherwise the vendor means the menu
            prev = (getattr(self, "ctx", None) or {}).get("question", "")
            question = prev if re.search(r"\b(offers?|posts?)\b", prev, re.I) else (
                "மெனு உணவு பட்டியல் காட்டு" if lang == L.TA else "menu dishes list kaattu" if lang == L.TANGLISH
                else "show menu dishes list")
        self._turn["question"] = question

        english = self._det_english(question, lang)       # deterministic; the model translation only if needed

        # HR: "post live aggrichu pakkurthu", "open jobs": the live job posts (a list, never "open a closed job")
        if self.role == "hr" and self.vendor_id is not None and intents.LIVE_JOBS.search(question) \
                and not re.search(r"\b(pannu\w*|pannidu|podu|close|mudi\w*|niruthu\w*|create|podanum)\b", question, re.I):
            j_lang = L.TANGLISH if lang == L.EN and (L.detect(question) == L.TANGLISH or re.search(
                r"\b(aggi\w*|aagi\w*|pakk\w*|paak\w*|kaattu|enna|irukk\w*)\b", question, re.I)) else lang
            # the same list as "open jobs list" (role, salary, vacancies, posted date), never the "open a closed job" change
            question, lang = {L.TANGLISH: "open jobs list kaattu"}.get(j_lang, "open jobs list"), j_lang
            self._turn["question"] = question
            english = self._det_english(question, lang)
        # HR: "ellaryum kattu", "10aplications kattu", "10 appliants details kudu", "all applicants": every applicant at once
        if self.role == "hr" and self.vendor_id is not None and ALL_APPLICANTS_RE.search(question) \
                and not re.search(r"\b(shortlist\w*|hired?|reject\w*|interview\w*|selected|join\w*|cook|chef|waiter|cashier|manager|cleaner|"
                                  r"helper|master|staff\w*|evlo|ethana|count|how many|add|pannu\w*|podu)\b", question, re.I):
            a_lang = L.TANGLISH if lang == L.EN and (L.detect(question) == L.TANGLISH or re.search(
                r"\b(kattu|kaattu|kudu|ellar\w*|ellor\w*)\b", question, re.I)) else lang
            question, lang = {L.TANGLISH: "applicants list kaattu"}.get(a_lang, "applicants list"), a_lang
            self._turn["question"] = question
            english = self._det_english(question, lang)
        # "2 member hire pannum", "accounting 1 person add pannu", "waitera layoff pannu": asks to DO it, which only the app can
        if self.hr:                                 # test copy: the HR tab really makes the change (after a Yes)
            hr_lang = L.TANGLISH if lang == L.EN and (L.detect(question) == L.TANGLISH or getattr(self, "prev_lang", L.EN) == L.TANGLISH
                                                      or re.search(r"\b(pann\w*|panl\w*|pudhu|puthu|peru|aala|podu|podanum|poda)\b", question, re.I)) else lang
            started = self.hr.start(question, hr_lang)
            if started:
                self.last_lang = hr_lang
                return started
        # "oru offer podu", "biryani ku 10% discount podu": a new offer, step by step (Personal Secretary)
        if self.vendor_id is not None and offer_editor.OfferEditor.is_offer_create(question):
            if not getattr(self, "offer", None):
                return L.wrong_role(self.role, "marketing", lang)
            o_lang = L.TANGLISH if lang == L.EN and (L.detect(question) == L.TANGLISH or re.search(r"\b(oru|podu|podanum|poda|ku|kku|venum|pannu|kudu|kudunga|ellaa\w*|naal|vaaram|discount\s+podu)\b", question, re.I)) else lang
            started = self.offer.start(question, o_lang)
            if started:
                self.last_lang = o_lang
                if getattr(self.offer, "pending", None):
                    d_off = self.offer.pending.data or {}
                    tgt = d_off.get("target")
                    if isinstance(tgt, dict) and tgt.get("name"):
                        self._last_offer_info = {
                            "dish": tgt["name"],
                            "discount": float(d_off["value"]) if d_off.get("otype") == "percentage" and d_off.get("value") else None,
                            "offer_text": f"RS.{int(float(d_off['value']))} OFF" if d_off.get("otype") == "fixed" and d_off.get("value") else None,
                        }
                return started
        staff_word = STAFF_WORD_RE.search(question)
        if self.vendor_id is not None and staff_word and not ASKING_RE.search(question):
            kind = "hire_request" if HIRE_RE.search(question) else "layoff_request" if LAYOFF_RE.search(question) else None
            if kind:
                if self.role not in ("hr", "secretary"):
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
                    return L.wrong_role(self.role, "admin", lang)   # menu changes: Admin Manager / Personal Secretary
                return L.msg("need_vendor", lang)
            # read by a fixed parser from the typed words: works even when Ollama is not running
            ta_q = tanglish_normalizer.from_tamil_script(question) if lang == L.TA else question
            started = self.menu.start(ta_q if lang == L.TA else question, lang, question,
                                      typed=ta_q if lang == L.TA else typed_question)
            if started:
                if self.role == "admin":
                    self.ui["screen"] = "menu"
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
                            if self.role == "admin":
                                self.ui["screen"] = "menu"
                            return started
                    out = self.menu.start_blank(action, lang)
                    if self.role == "admin":
                        self.ui["screen"] = "menu"
                    return out

        # "staff eppdi hire pannurathu", "how to hire staff": how to do it in the app, not a refusal
        if HOWTO_RE.search(question) and HIRE_TOPIC_RE.search(question) and self.vendor_id is not None:
            return L.msg("howto_hr", lang) if self.role == "hr" else L.wrong_role(self.role, "hr", lang)
        # asked to create/change/delete something that is not a dish -> say so, never pretend
        if (WRITE_REQUEST_RE.search(english) or TANGLISH_WRITE_RE.search(question)) \
                and not QUESTION_RE.search(english) and not CANCELLED_PAST_RE.search(question):
            if getattr(self, "hr", None) and not (len(question.split()) <= 3 and re.search(
                    r"^\W*(?:ok\w*|sari|seri)\b", question, re.I)):   # test copy: the HR tab does make changes
                return hr_editor.HrEditor.help_text(lang)
            if len(question.split()) <= 3 and re.search(r"\b(podu|podunga|pannu|pannunga|pannidu|create|make|do\s+it)\b", question, re.I) \
                    and self.vendor_id is not None:          # "ok podu" with nothing before it: ask what, warmly
                lg = L.TANGLISH if lang == L.EN and re.search(r"\b(podu|podunga|pannu|pannunga|pannidu)\b", question, re.I) else lang
                self.last_lang = lg
                return _t3(lg, "Sure - what should I do? For example \"chicken biryani ku 20% offer poster\", \"masala dosa add pannu\".",
                           "சரி - என்ன பண்ணணும்? உதா: \"சிக்கன் பிரியாணிக்கு 20% ஆஃபர் போஸ்டர்\", \"மசாலா தோசை சேர்\".",
                           "Sari boss - enna pannanum? Udharanam: \"chicken biryani ku 20% offer poster\", \"masala dosa add pannu\".") \
                    if self.role in C.MEDIA_ROLES else _t3(lg, "Sure - what should I do? Tell me the person and the change.",
                                                           "சரி - என்ன பண்ணணும்? யாருக்கு, என்ன மாத்தம்னு சொல்லுங்க.",
                                                           "Sari boss - enna pannanum? Yaarukku, enna nu sollunga.") \
                    if self.role == "hr" else _t3(lg, "Sure - what would you like? I can show the details; changes are made in the Ziddu app.",
                                                  "சரி - என்ன வேணும்? விவரம் காட்டுவேன்; மாத்தம் Ziddu ஆப்-ல பண்ணலாம்.",
                                                  "Sari boss - enna venum? Details kaattuven; maatham Ziddu app la pannalaam.")
            if self.vendor_id is not None and self.role != "secretary":
                guess = intents.guess_role(question + " " + english)
                if guess and guess != self.role:
                    return L.wrong_role(self.role, guess, lang)
            return L.msg("only_menu_changes", lang) if self.role in C.MENU_EDIT_ROLES or self.vendor_id is None else L.read_only(self.role, lang)

        # shop profile (address, timings, name, category, status): answered straight from the vendor record
        pkey = intents.profile_key(question, english) if self.vendor_id is not None else None
        powner = intents.PROFILE_OWNER["timings" if pkey.startswith("day_") else pkey] if pkey else None
        if self.role != "secretary" and pkey and powner != self.role:
            return L.wrong_role(self.role, powner, lang)
        if pkey:
            self._ensure_conn()
            with self.conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute(f"SELECT business_name, business_category, business_type, status, address, working_days, geo_latitude, "
                            f"geo_longitude FROM `{C.DB_NAME}`.vendors WHERE id = %s", (self.vendor_id,))
                v = cur.fetchone() or {}
            self.last_english = english
            self.last_sql = f"(shop profile: {pkey})"
            self._turn["data"] = True
            render = lambda lg: intents.profile_answer(pkey, v, lg)
            if pkey == "details":
                render = self._warmed(render, lambda cur: W.shop_card())
            elif pkey == "status":
                render = self._warmed(render, lambda cur: W.verified_status((v.get("status") or "").lower() == "verified"))
            self._turn["render"] = render
            self._answer_en = render(L.EN)
            return render(lang)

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
        if kind is None and self.vendor_id is not None and not getattr(self, "_meant", False):
            # the rules missed it: a roundabout way of asking a known question ("en kitta vela seiyuravanga evlo
            # peru?") is answered as that question - before the model gets a chance to guess
            m = understand.match(question)
            if m and m.score >= understand.SURE:
                if self.role != "secretary" and m.role != self.role:
                    text = L.wrong_role(self.role, m.role, lang)
                    self.switch_question, self.switch_lang = m.question_en, lang
                    return text
                self._meant = True
                try:
                    self._force_lang = lang
                    return self._ask(m.question_en, show_sql)
                finally:
                    self._meant = False
        if kind is None and self.vendor_id is not None and not getattr(self, "_meant", False) \
                and self.role in C.MEDIA_ROLES and understand.ACTION_CUE.search(question) \
                and os.getenv("SLM_MODEL_CHOOSER", "1") != "0" and model_online() and len(question.split()) >= 2:
            picked = self._model_choose(question, lang)
            if picked:
                return picked
        if kind is None and lang == L.TANGLISH and L.detect(question) == L.TANGLISH and self.vendor_id is not None:
            model_english = self._to_english(question, lang)
            if model_english and model_english.lower() != english.lower():
                english = model_english
                kind, value = self._run_rules(question, english, lang)
        if kind == "reply":
            return value
        sql = value if kind == "sql" else None
        self._from_rules = sql is not None
        if sql is None and self.vendor_id is not None and self.role != "secretary":
            # nothing matched for this role: if the words clearly belong to another tab, send them there
            guess = intents.guess_role(question + " " + english)
            if not guess and intents.SHORT_LIST.fullmatch(question):
                guess = "admin"               # "list drinks" on another tab: a word of the menu, owned by Admin Manager
            if guess and guess != self.role and not intents.guess_role_has(self.role, question + " " + english):
                return L.wrong_role(self.role, guess, lang)
        if sql is None:
            if self.vendor_id is not None:
                # nothing matched and no business words at all -> refuse, without asking the model (consistent)
                text_all = f"{question} {english}"
                if not (DOMAIN_WORDS_RE.search(text_all) or intents.guess_role_has(self.role, text_all)):
                    # a paraphrase the rules do not know ("am I making money this month"): the local model gets
                    # ONLY this role's tables (self.schema) and this vendor's scoped rows, and may say OUT_OF_SCOPE.
                    # Without the model, or for clear small talk / off-topic, refuse as before (consistent).
                    if not (model_online() and len(question.split()) >= 3 and not intents.OFF_TOPIC.search(question)):
                        return L.msg(f"refusal_{self.role}", lang)
                    # not one shop idea in it ("naan solradhu unakku theriyudha"): the model only guessed a list
                    # (job posts, sales) for these - ask again with examples instead, like a person would
                    if not (understand.concepts(question) | understand.concepts(english)):
                        return L.msg(f"clarify_{self.role}", lang)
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
            self._had_error = True                  # the database refused: no agent-brain answer on top of it
            return L.msg(f"clarify_{self.role}", lang) + (f"\n[debug: {err}]" if show_sql else "")
        # a model-written query with a filter that found nothing: maybe the wrong column (role vs staff_type).
        # Ask once more with that hint, and use the new query only if it really finds rows.
        if not self._from_rules and not rows and re.search(r"\bwhere\b", sql, re.I):
            try:
                retry = self._make_sql(english, "the query ran but returned 0 rows. Keep ONLY the conditions the "
                                                "question itself asks for and remove every other filter (do not add "
                                                "staff_type, salary_type, status or date conditions that were not "
                                                "asked); match text with LIKE '%word%' on the right column", sql)
                if retry:
                    retry = validate_sql(retry, self.allowed)
                    cols2, rows2 = run_sql(self.conn, retry)
                    if rows2:
                        sql, cols, rows = retry, cols2, rows2
            except (ValueError, pymysql.MySQLError):
                pass
        # still nothing: the small model often adds filters nobody asked for ("... WHERE s.staff_type = 'ziddu' AND
        # s.salary_type = 'daily' AND s.role LIKE '%cook%'"). Drop every col = 'value' condition whose value is not
        # in the question and run it again (the vendor scope is the temporary tables, never a WHERE condition).
        if not self._from_rules and not rows:
            relaxed = _drop_unasked_filters(sql, f"{question} {english}")
            if relaxed and relaxed != sql:
                try:
                    relaxed = validate_sql(relaxed, self.allowed)
                    cols2, rows2 = run_sql(self.conn, relaxed)
                    if rows2:
                        sql, cols, rows = relaxed, cols2, rows2
                except (ValueError, pymysql.MySQLError):
                    pass
        # a model-written query that reads nothing the question is about is not an answer ("delivery radius enna" ->
        # the shop's longitude): say honestly that it is not kept, never show an unrelated figure
        if not self._from_rules and self.vendor_id is not None and not _model_sql_relevant(f"{question} {english}", sql):
            self.last_sql, self.last_english = f"(model query not used: {sql})", english
            return _t3(lang, "Sorry, that is not stored in your Ziddu data, so I cannot answer it.",
                       "மன்னிக்கவும், அந்த விவரம் உங்கள் Ziddu தரவில் இல்லை, அதனால் பதில் சொல்ல முடியாது.",
                       "Mannikkavum, andha vivaram unga Ziddu data la illa, adhanaala solla mudiyadhu.")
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
