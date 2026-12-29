"""Agent brain: open-ended, multi-angle and "why / reason" questions, answered from the vendor's own rows.

Think -> Tool -> Grounded reply:
  1. PLAN  - the local model (ziddu-tanglish) picks which read-only tools to run (TOOL_PLAN JSON). Only the tools this
             tab may see are offered; a broken plan falls back to all of them.
  2. TOOLS - fixed read-only SELECTs over the session's vendor-scoped TEMPORARY tables (Secretary._apply_scope), so
             every row is this vendor's. Each tool reads only the tables this tab can see. Nothing is ever written.
  3. REPLY - the model writes 2-3 spoken sentences from the tool JSON only. The reply is CHECKED
             (conversation.check): every number must be in the data, the language must match, no made-up dish / day.
             A "why" with no reason / note recorded gets an honest "no reason was recorded in Ziddu" - never a guess.

None is returned whenever the model is off or its words fail the check: the caller's usual answer stands.
"""
from __future__ import annotations

import datetime as _dt
import decimal
import json
import re

import config as C
import conversation
import language as L

# "yen", "why", "karanam enna", "ஏன்": a reason is asked
WHY_RE = re.compile(r"\b(yen|yean|why|how\s+come|reason\w*|kaaranam\w*|karanam\w*)\b|ஏன்|காரணம்", re.I)
# open, many-sided questions: "overall eppadi poguthu", "business analysis", "full report", "compare pannu"
OPEN_RE = re.compile(r"\b(overall|over\s*all|analy[sz]\w*|insights?|full\s+report|nilamai|nilavaram|"
                     r"eppadi\s+(?:poguthu|pogudhu)|how\s+(?:is|are)\s+(?:my|the|our)\s+(?:business|shop|staff|team)\s+doing|"
                     r"explain\w*)\b|நிலைமை|எப்படி\s*போகுது", re.I)
# (improve ideas, "compare", "summary" have their own rule answers: not here)
# a reason / note the rows hold ("leave_reason": "Emergency", "note": "...")
_REASON_KEYS = re.compile(r"(reason|note|notes|remark|remarks|comment|comments|end_reason)$", re.I)


# ---------------------------------------------------------------- read-only tools
def _rows(cur, sql: str, args=None) -> list[dict]:
    cur.execute(sql, args)                # args None: "%Y-%m-01" in the SQL is not a placeholder
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _one(cur, sql: str, args=None):
    rows = _rows(cur, sql, args)
    return rows[0] if rows else {}


def _clean(v):
    if isinstance(v, decimal.Decimal):
        v = float(v)
    if isinstance(v, float) and v.is_integer():
        return int(v)                     # "4 job posts", never "4.0"
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.strftime("%d %b %Y")
    if isinstance(v, _dt.timedelta):
        return str(v)
    if isinstance(v, bytes):
        return v.decode("utf-8", "ignore")
    return v


def _tidy(x):
    if isinstance(x, dict):
        return {k: _tidy(v) for k, v in x.items() if v not in (None, "", [], {})}
    if isinstance(x, list):
        return [_tidy(v) for v in x]
    return _clean(x)


def _has(cols: dict, table: str, col: str | None = None) -> bool:
    return table in cols and (col is None or col in cols[table])


def _safe(fn):
    """A tool part that fails (a column this database does not have) is left out, never an error."""
    def run(cur, cols):
        try:
            return fn(cur, cols)
        except Exception:
            return None
    return run


def query_sales_insights(cur, cols: dict) -> dict:
    out = {}
    if _has(cols, "bills"):
        paid = "payment_status = 'paid'"
        for key, cond in (("today", "DATE(created_at) = CURDATE()"),
                          ("yesterday", "DATE(created_at) = CURDATE() - INTERVAL 1 DAY"),
                          ("this_month", "created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')"),
                          ("last_month", "created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') "
                                         "AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')"),
                          ("all_time", "1")):
            r = _one(cur, f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS sales FROM bills WHERE {paid} AND {cond}")
            out[f"sales_{key}"] = r
        # dishes sold, from the bills' item lists
        sold: dict = {}
        for r in _rows(cur, f"SELECT products FROM bills WHERE {paid} ORDER BY id DESC LIMIT 500"):
            try:
                for it in json.loads(r["products"] or "[]"):
                    sold[it.get("item_id")] = sold.get(it.get("item_id"), 0) + int(it.get("quantity") or 1)
            except Exception:
                continue
        if sold and _has(cols, "menu_items"):
            names = {r["id"]: r["product_name"] for r in _rows(cur, "SELECT id, product_name FROM menu_items")}
            ranked = sorted(((names[i], n) for i, n in sold.items() if i in names), key=lambda x: -x[1])
            out["top_dishes"] = [{"dish": d, "sold": n} for d, n in ranked[:3]]
            out["slow_dishes"] = [{"dish": d, "sold": n} for d, n in ranked[-3:]] if len(ranked) > 3 else []
            out["dishes_never_sold"] = len(names) - len(ranked)
    if _has(cols, "vendor_reviews"):
        out["rating"] = _one(cur, "SELECT ROUND(AVG(rating), 1) AS average, COUNT(*) AS reviews FROM vendor_reviews "
                                  "WHERE COALESCE(is_hidden, 0) = 0")
        out["latest_reviews"] = _rows(cur, "SELECT rating, comment, created_at FROM vendor_reviews WHERE COALESCE(is_hidden, 0) = 0 "
                                           "ORDER BY created_at DESC LIMIT 4")
    return out


def query_hr_attendance_details(cur, cols: dict) -> dict:
    out = {}
    name = "(SELECT e.name FROM employees e WHERE e.id = s.employee_id)" if _has(cols, "employees") else "NULL"
    if _has(cols, "staff"):
        out["staff"] = _rows(cur, f"SELECT s.id, {name} AS name, s.role, s.staff_type FROM staff s ORDER BY s.id LIMIT 30")
    if _has(cols, "attendance"):
        out["today"] = _one(cur, "SELECT COUNT(*) AS marked, SUM(is_leave = 1) AS on_leave FROM attendance "
                                 "WHERE attendance_date = CURDATE()")
        out["last_marked_day"] = _one(cur, "SELECT MAX(attendance_date) AS day FROM attendance").get("day")
        reason = "a.leave_reason" if _has(cols, "attendance", "leave_reason") else "NULL"
        sname = f"(SELECT e.name FROM staff s JOIN employees e ON e.id = s.employee_id WHERE s.id = a.staff_id)" \
            if _has(cols, "employees") and _has(cols, "staff") else "a.staff_id"
        out["recent_leaves"] = _rows(cur, f"SELECT {sname} AS name, a.attendance_date AS day, {reason} AS leave_reason "
                                          "FROM attendance a WHERE a.is_leave = 1 ORDER BY a.attendance_date DESC LIMIT 6")
        out["last_30_days"] = _one(cur, "SELECT SUM(is_leave = 0) AS present_marks, SUM(is_leave = 1) AS leave_marks "
                                        "FROM attendance WHERE attendance_date >= CURDATE() - INTERVAL 30 DAY")
    for t in ("employee_layoff", "employee_resignation"):
        if _has(cols, t, "reason"):
            out[t] = _rows(cur, f"SELECT reason, created_at FROM {t} ORDER BY created_at DESC LIMIT 3")
    if _has(cols, "hiring_posts"):
        out["jobs"] = _one(cur, "SELECT COUNT(*) AS posted, SUM(is_jobavailable = 1) AS open_now FROM hiring_posts")
    if _has(cols, "applicants"):
        out["applicants"] = _rows(cur, "SELECT selection_status AS status, COUNT(*) AS n FROM applicants GROUP BY selection_status")
    return out


def query_menu_offers_db(cur, cols: dict) -> dict:
    out = {}
    if _has(cols, "menu_items"):
        out["dishes"] = _one(cur, "SELECT COUNT(*) AS total, SUM(is_available = 0) AS out_of_stock, "
                                  "SUM(is_bestseller = 1) AS bestsellers, MIN(NULLIF(price, 0)) AS cheapest, MAX(price) AS costliest "
                                  "FROM menu_items")
        out["out_of_stock"] = [r["product_name"] for r in _rows(cur, "SELECT product_name FROM menu_items WHERE is_available = 0 LIMIT 8")]
        out["bestsellers"] = [r["product_name"] for r in _rows(cur, "SELECT product_name FROM menu_items WHERE is_bestseller = 1 LIMIT 8")]
        if _has(cols, "menu_categories"):
            out["categories"] = _rows(cur, "SELECT c.category_name AS category, COUNT(m.id) AS dishes FROM menu_categories c "
                                           "LEFT JOIN menu_items m ON m.menu_category_id = c.id GROUP BY c.id, c.category_name "
                                           "ORDER BY dishes DESC LIMIT 8")
        out["no_description"] = _one(cur, "SELECT COUNT(*) AS n FROM menu_items WHERE COALESCE(description, '') = ''").get("n")
    if _has(cols, "offers"):
        out["offers"] = _one(cur, "SELECT SUM(validity_to >= NOW()) AS active, SUM(validity_to < NOW()) AS ended FROM offers")
        target = ("(SELECT m.product_name FROM menu_items m WHERE m.id = o.offer_target_id AND o.offer_target_type = 'item')"
                  if _has(cols, "menu_items") else "o.offer_target_type")
        out["active_offers"] = _rows(cur, f"SELECT {target} AS on_dish, o.offer_type, o.offer_value, o.validity_to AS till "
                                          "FROM offers o WHERE o.validity_to >= NOW() ORDER BY o.validity_to LIMIT 5")
    if _has(cols, "posts"):
        out["posts"] = _rows(cur, "SELECT post_type, COUNT(*) AS n FROM posts GROUP BY post_type")
    if _has(cols, "feed_post_metrics"):
        out["post_reach"] = _one(cur, "SELECT COALESCE(SUM(views), 0) AS views, COALESCE(SUM(likes), 0) AS likes, "
                                      "COALESCE(SUM(shares), 0) AS shares, COALESCE(SUM(comments), 0) AS comments FROM feed_post_metrics")
    if _has(cols, "vendors"):
        out["shop"] = _one(cur, "SELECT business_name, business_category, status FROM vendors LIMIT 1")
    return out


def query_accounting_summary(cur, cols: dict) -> dict:
    out = {}
    if _has(cols, "staff"):
        name = "(SELECT e.name FROM employees e WHERE e.id = s.employee_id)" if _has(cols, "employees") else "s.id"
        out["salaries"] = _rows(cur, f"SELECT {name} AS name, s.role, s.salary_type, s.salary_amount FROM staff s LIMIT 20")
    if _has(cols, "bills"):
        out["pending_bills"] = _one(cur, "SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS amount FROM bills "
                                         "WHERE payment_status = 'pending'")
        out["paid_by_method_this_month"] = _rows(cur, "SELECT COALESCE(payment_method, 'not recorded') AS method, COUNT(*) AS bills, "
                                                      "COALESCE(SUM(total_price), 0) AS amount FROM bills WHERE payment_status = 'paid' "
                                                      "AND created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01') GROUP BY method")
        out["paid_today"] = _one(cur, "SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS amount FROM bills "
                                      "WHERE payment_status = 'paid' AND DATE(created_at) = CURDATE()")
    if _has(cols, "staff_salary_payments"):
        out["salary_paid"] = _rows(cur, "SELECT amount, period, paid_at FROM staff_salary_payments ORDER BY paid_at DESC LIMIT 4")
    for t in ("vendor_payments", "vendor_employee_payment_history"):
        if _has(cols, t, "note"):
            amt = "amount_paise / 100" if "amount_paise" in cols[t] else "NULL"
            out[t] = _rows(cur, f"SELECT purpose, {amt} AS amount, status, note, paid_at FROM {t} ORDER BY id DESC LIMIT 4")
    if _has(cols, "vendor_subscription_payment_history"):
        out["subscription_payments"] = _rows(cur, "SELECT plan_name, amount_paise / 100 AS amount, status, note, paid_at "
                                                  "FROM vendor_subscription_payment_history ORDER BY id DESC LIMIT 3")
    return out


def query_admin_overview(cur, cols: dict) -> dict:
    out = {}
    if _has(cols, "vendors"):
        v = _one(cur, "SELECT business_name, status, business_category, address, working_days FROM vendors LIMIT 1")
        try:
            days = json.loads(v.pop("working_days", None) or "{}")
            v["closed_days"] = [d for d, x in days.items() if not x.get("enabled")]
        except Exception:
            pass
        out["shop"] = v
    if _has(cols, "vendor_onboarding_payment_status"):
        out["plan"] = _one(cur, "SELECT plan_type, payment_status, started_at, expired_at, poster_posts_used, poster_posts_limit, "
                                "video_posts_used, video_post_limit FROM vendor_onboarding_payment_status ORDER BY id DESC LIMIT 1") \
            or {"plan": "no subscription plan"}
    for t, key in (("walkin", "walk_ins"), ("follows", "followers"), ("vendor_profile_visits", "profile_visits"),
                   ("get_direction", "directions"), ("shares", "shares")):
        if _has(cols, t):
            out[key] = _one(cur, f"SELECT COUNT(*) AS total, SUM(created_at >= CURDATE()) AS today, "
                                 f"SUM(created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')) AS this_month FROM {t}")
    return out


TOOLS = {
    "query_sales_insights": (query_sales_insights, ("bills", "vendor_reviews"),
                             "sales today / yesterday / this month / last month, bills, top and slow dishes, rating, review comments"),
    "query_hr_attendance_details": (query_hr_attendance_details, ("staff", "attendance", "hiring_posts", "applicants"),
                                    "staff, today's and recent attendance, leaves with their reasons, layoffs / resignations, jobs"),
    "query_menu_offers_db": (query_menu_offers_db, ("menu_items", "offers", "posts"),
                             "dishes, prices, categories, stock, active offers, posts and their views / likes"),
    "query_accounting_summary": (query_accounting_summary, ("bills", "staff_salary_payments", "vendor_payments", "staff"),
                                 "salaries, pending bills, cash vs UPI, salary / subscription payments with notes"),
    "query_admin_overview": (query_admin_overview, ("vendors", "walkin", "follows", "vendor_onboarding_payment_status"),
                             "shop details, closed days, verification status, subscription plan, walk-ins, followers, visits"),
}
# each tab's own manager tool first; another tool is offered only when this tab can see its tables
OWN_TOOL = {"sales": "query_sales_insights", "marketing": "query_sales_insights", "hr": "query_hr_attendance_details", "secretary": "query_menu_offers_db",
            "accounting": "query_accounting_summary", "admin": "query_admin_overview"}


def tools_for(role: str, cols: dict) -> list[str]:
    own = OWN_TOOL.get(role)
    names = [own] if own else []
    for n, (_, tables, _) in TOOLS.items():
        if n != own and any(t in cols for t in tables) and role in ("accounting", "admin"):
            names.append(n)               # accounting sees staff / attendance; admin sees the shop row
    return [n for n in names if n]


def run_tools(cur, cols: dict, names: list[str]) -> dict:
    out = {}
    for n in names:
        fn = TOOLS.get(n, (None,))[0]
        if fn:
            got = _safe(fn)(cur, cols)
            if got:
                out[n] = _tidy(got)
    return out


# ---------------------------------------------------------------- facts, reasons, the model
def fact_lines(data: dict) -> list[str]:
    lines = []

    def walk(prefix, v):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix}.{k}" if prefix else k, x)
        elif isinstance(v, list):
            for i, x in enumerate(v[:8], 1):
                walk(f"{prefix}[{i}]", x)
        else:
            lines.append(f"{prefix}: {v}")
    for tool, d in data.items():
        walk(tool.replace("query_", ""), d)
    return lines[:120]


def reasons_in(data: dict) -> list[str]:
    """Every reason / note / remark / comment value the rows hold."""
    found = []

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if _REASON_KEYS.search(str(k)) and isinstance(x, str) and x.strip():
                    found.append(x.strip())
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(data)
    return found


_NO_REASON = {
    L.EN: "No reason has been recorded for this in your Ziddu data.",
    L.TA: "இதுக்கு காரணம் எதுவும் Ziddu data-ல பதிவு ஆகல.",
    L.TANGLISH: "Idhukku kaaranam edhuvum Ziddu data la record aagala boss.",
}
_CAUSE_WORDS = re.compile(r"\b(because|due\s+to|since|reason|kaaranam\w*|karanam\w*|yenna|yen\s*na|adhanaala|athanala|"
                          r"rain|mazhai|weather|festival|competition|holiday|sick|fever|udambu)\b|ஏன்னா|காரணம்|அதனால",
                          re.I)
# warm spoken words a re-wording may add without changing the facts
_FILLERS = {"boss", "sir", "nga", "inga", "ippo", "aana", "and", "also", "the", "your", "you", "have", "has", "with", "for",
            "now", "right", "so", "but", "unga", "ungalukku", "namma", "irukku", "irukkanga", "irukkaanga", "dhaan", "thaan",
            "pathi", "sollanumna", "paatha", "konjam", "nalla", "romba", "indha", "athu", "adhu", "is", "are", "was", "there",
            "உங்க", "இப்போ", "ஆனா", "இருக்கு", "தான்", "இந்த", "நம்ம"}
# the voice of every reply: a warm colleague talking, read aloud by the phone's TTS
TONE_RULE = ("Talk like a warm, casual colleague of the owner - call them boss or sir (பாஸ் / சார்) - in short spoken "
             "sentences, never bookish or formal. Plain text only: no markdown, no **, no #, no bullets, no ~~.")
_LANG_RULE = {L.EN: "Reply in simple English. " + TONE_RULE,
              L.TA: "Reply in spoken Tamil script only (இருக்கு, வேணும், சொல்லுங்க - not உள்ளது, வேண்டும், சொல்லுங்கள்). " + TONE_RULE,
              L.TANGLISH: "Reply in Tanglish (Tamil words written in English letters), like a Chennai shop manager. " + TONE_RULE}


def plan(question: str, role: str, allowed: list[str], convo: list, chat) -> list[str]:
    """Step 1 (THINK): which tools. One tool for this tab -> it. Several -> the model picks (TOOL_PLAN JSON), with the
    words of the question as the fallback, then every allowed tool."""
    if len(allowed) <= 1:
        return allowed
    hint = [n for n, rx in _TOOL_WORDS.items() if n in allowed and re.search(rx, question or "", re.I)]
    if chat is not None:
        menu = "\n".join(f"- {n}: {TOOLS[n][2]}" for n in allowed)
        msgs = [{"role": "system", "content": "You choose data tools for a restaurant manager assistant. Reply with JSON only: "
                                             '{"tools": ["tool_name"]}. Pick 1 or 2 tools.\nTools:\n' + menu},
                {"role": "user", "content": question}]
        try:
            got = json.loads(chat(msgs, 0.0, fmt="json", model=C.MODEL))
            names = [n for n in got.get("tools", []) if n in allowed and (n == allowed[0] or n in hint)]
            if names:
                return list(dict.fromkeys(names + hint))
        except Exception:
            pass
    return hint or allowed[:1]


_TOOL_WORDS = {
    "query_sales_insights": r"\b(sales|vyabaram|bills?|dish\w*|review\w*|rating|vith\w*|customers?)\b|விற்பனை",
    "query_hr_attendance_details": r"\b(staff|leave\w*|attendance|absent|varala|job\w*|applicants?|layoff|resign\w*)\b|லீவ்|ஊழியர்",
    "query_menu_offers_db": r"\b(menu|dish\w*|offers?|posts?|poster\w*|videos?|stock|price|vilai)\b|மெனு|ஆஃபர்",
    "query_accounting_summary": r"\b(salary|sambalam|pending|cash|upi|gpay|payment\w*|selavu|paid)\b|சம்பள",
    "query_admin_overview": r"\b(plan|subscription|verif\w*|kyc|walk\s*-?ins?|followers?|visits?|shop|kadai)\b|சந்தா",
}


def _t(lang, en, ta, tg):
    return {L.EN: en, L.TA: ta}.get(lang, tg)


def _rs(v) -> str:
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        return str(v)
    return f"Rs.{f:,.0f}" if f == int(f) else f"Rs.{f:,.2f}"


def compose(question: str, lang: str, data: dict, order: list[str] | None = None) -> list[str]:
    """Step 3a (GROUNDED REPLY): 2-3 sentences built only from the tool rows, aimed at what the question asks:
    the tools in plan order (this tab's own first), and inside one tool the sentence the question names first."""
    q = question or ""
    blocks: dict = {}
    out = []
    s = data.get("query_sales_insights") or {}
    h = data.get("query_hr_attendance_details") or {}
    m = data.get("query_menu_offers_db") or {}
    a = data.get("query_accounting_summary") or {}
    d = data.get("query_admin_overview") or {}
    out = blocks.setdefault('query_hr_attendance_details', [])
    if h:
        t, last = h.get("today") or {}, h.get("last_marked_day")
        leaves = h.get("recent_leaves") or []
        if re.search(r"leave|லீவ்|absent|varala|reason|kaaranam|ஏன்|yen|why", q, re.I) and leaves:
            named = [x for x in leaves if not _who(q) or (x.get("name") or "").lower() in _who(q)] or leaves
            x = named[0]
            r = x.get("leave_reason")
            out.append(_t(lang, f"{x.get('name')} was on leave on {x.get('day')}" + (f" - reason recorded: {r}." if r else "."),
                          f"{x.get('name')} {x.get('day')} அன்று லீவ்" + (f" - பதிவான காரணம்: {r}." if r else "."),
                          f"{x.get('name')} {x.get('day')} la leave" + (f" - record aana kaaranam: {r}." if r else ".")))
        if t.get("marked"):
            out.append(_t(lang, f"Today attendance is marked for {t['marked']} staff, {t.get('on_leave') or 0} on leave.",
                          f"இன்னைக்கு {t['marked']} பேருக்கு attendance போட்டாச்சு, {t.get('on_leave') or 0} பேர் லீவ்.",
                          f"Inniku {t['marked']} per ku attendance pottaachu, {t.get('on_leave') or 0} per leave."))
        else:
            out.append(_t(lang, f"Today's attendance is not marked yet" + (f"; it was last marked on {last}." if last else "."),
                          "இன்னைக்கு attendance இன்னும் போடல" + (f"; கடைசியா {last} அன்று போட்டது." if last else "."),
                          "Inniku attendance innum podala" + (f"; kadaisiya {last} la pottadhu." if last else ".")))
        n = len(h.get("staff") or [])
        if n and len(out) < 3:
            j = h.get("jobs") or {}
            out.append(_t(lang, f"You have {n} staff" + (f" and {j.get('open_now')} open job posts." if j.get("open_now") else "."),
                          f"உங்களுக்கு {n} staff இருக்காங்க" + (f", {j.get('open_now')} job post open-ல இருக்கு." if j.get("open_now") else "."),
                          f"Unga kitta {n} staff irukkanga" + (f", {j.get('open_now')} job post open la irukku." if j.get("open_now") else ".")))
    out = blocks.setdefault('query_sales_insights', [])
    if s:
        td, mo, lm, al = (s.get(k) or {} for k in ("sales_today", "sales_this_month", "sales_last_month", "sales_all_time"))
        out.append(_t(lang, f"Today {td.get('bills', 0)} bills ({_rs(td.get('sales'))}); this month {_rs(mo.get('sales'))} against "
                            f"{_rs(lm.get('sales'))} last month.",
                      f"இன்னைக்கு {td.get('bills', 0)} பில் ({_rs(td.get('sales'))}); இந்த மாசம் {_rs(mo.get('sales'))}, போன மாசம் {_rs(lm.get('sales'))}.",
                      f"Inniku {td.get('bills', 0)} bills ({_rs(td.get('sales'))}); indha maasam {_rs(mo.get('sales'))}, pona maasam {_rs(lm.get('sales'))}."))
        top = s.get("top_dishes") or []
        if top:
            out.append(_t(lang, f"Your top seller is {top[0]['dish']} ({top[0]['sold']} sold) out of {al.get('bills', 0)} paid bills.",
                          f"அதிகம் விற்றது {top[0]['dish']} ({top[0]['sold']}), மொத்தம் {al.get('bills', 0)} பில்களில்.",
                          f"Adhigam vithadhu {top[0]['dish']} ({top[0]['sold']}), motham {al.get('bills', 0)} paid bills la."))
        rt = s.get("rating") or {}
        if rt.get("reviews") and (re.search(r"review|rating|customer|feedback", q, re.I) or len(out) < 2):
            low = [x for x in (s.get("latest_reviews") or []) if (x.get("rating") or 5) <= 2 and x.get("comment")]
            out.append(_t(lang, f"Rating is {rt.get('average')} from {rt['reviews']} reviews" + (f"; a low review says \"{low[0]['comment'][:60]}\"." if low else "."),
                          f"ரேட்டிங் {rt.get('average')} ({rt['reviews']} reviews)" + (f"; ஒரு குறைந்த review: \"{low[0]['comment'][:60]}\"." if low else "."),
                          f"Rating {rt.get('average')} ({rt['reviews']} reviews)" + (f"; oru low review: \"{low[0]['comment'][:60]}\"." if low else ".")))
    out = blocks.setdefault('query_accounting_summary', [])
    if a:
        pb = a.get("pending_bills") or {}
        if pb:
            out.append(_t(lang, f"{pb.get('bills', 0)} bills are pending, {_rs(pb.get('amount'))} in all.",
                          f"{pb.get('bills', 0)} பில் pending, மொத்தம் {_rs(pb.get('amount'))}.",
                          f"{pb.get('bills', 0)} bills pending, motham {_rs(pb.get('amount'))}."))
        sal = a.get("salaries") or []
        if sal and (re.search(r"salary|sambalam|சம்பள|staff", q, re.I) or len(out) < 2):
            monthly = sum(float(x.get("salary_amount") or 0) for x in sal if (x.get("salary_type") or "").lower().startswith("month"))
            out.append(_t(lang, f"{len(sal)} staff are on salary; monthly salaries add up to {_rs(monthly)}.",
                          f"{len(sal)} பேருக்கு சம்பளம்; மாத சம்பளம் மொத்தம் {_rs(monthly)}.",
                          f"{len(sal)} per ku salary; maasa salary motham {_rs(monthly)}."))
        pt = a.get("paid_today") or {}
        if pt and len(out) < 3:
            out.append(_t(lang, f"Paid today: {pt.get('bills', 0)} bills, {_rs(pt.get('amount'))}.",
                          f"இன்னைக்கு கட்டியது: {pt.get('bills', 0)} பில், {_rs(pt.get('amount'))}.",
                          f"Inniku paid: {pt.get('bills', 0)} bills, {_rs(pt.get('amount'))}."))
    out = blocks.setdefault('query_menu_offers_db', [])
    if m:
        dd, of = m.get("dishes") or {}, m.get("offers") or {}
        out.append(_t(lang, f"Your menu has {dd.get('total', 0)} dishes, {dd.get('out_of_stock') or 0} out of stock; "
                            f"{of.get('active') or 0} offer is active now.",
                      f"மெனுவில் {dd.get('total', 0)} டிஷ், {dd.get('out_of_stock') or 0} ஸ்டாக் இல்லை; இப்போ {of.get('active') or 0} ஆஃபர் active.",
                      f"Menu la {dd.get('total', 0)} dishes, {dd.get('out_of_stock') or 0} out of stock; ippo {of.get('active') or 0} offer active."))
        cats = m.get("categories") or []
        if cats:
            out.append(_t(lang, f"The biggest category is {cats[0]['category']} with {cats[0]['dishes']} dishes.",
                          f"பெரிய category {cats[0]['category']} ({cats[0]['dishes']} டிஷ்).",
                          f"Periya category {cats[0]['category']} ({cats[0]['dishes']} dishes)."))
        pr = m.get("post_reach") or {}
        if pr and len(out) < 3:
            out.append(_t(lang, f"Your posts have {pr.get('views', 0)} views and {pr.get('likes', 0)} likes.",
                          f"உங்க posts-க்கு {pr.get('views', 0)} views, {pr.get('likes', 0)} likes.",
                          f"Unga posts ku {pr.get('views', 0)} views, {pr.get('likes', 0)} likes."))
    out = blocks.setdefault('query_admin_overview', [])
    if d:
        sh, pl = d.get("shop") or {}, d.get("plan") or {}
        if sh:
            out.append(_t(lang, f"Your shop is {sh.get('status', 'not verified')}" +
                          (f" and closed on {', '.join(sh['closed_days'])}." if sh.get("closed_days") else "."),
                          f"உங்க கடை {sh.get('status', 'not verified')}" + (f", {', '.join(sh['closed_days'])} விடுமுறை." if sh.get("closed_days") else "."),
                          f"Unga kadai {sh.get('status', 'not verified')}" + (f", {', '.join(sh['closed_days'])} leave." if sh.get("closed_days") else ".")))
        if pl.get("expired_at") or pl.get("plan_type"):
            out.append(_t(lang, f"Plan {pl.get('plan_type')} ends on {pl.get('expired_at')}.",
                          f"{pl.get('plan_type')} plan {pl.get('expired_at')} அன்று முடியும்.",
                          f"{pl.get('plan_type')} plan {pl.get('expired_at')} la mudiyum."))
        else:
            out.append(_t(lang, "There is no active subscription plan right now.", "இப்போ active subscription plan எதுவும் இல்லை.",
                          "Ippo active subscription plan edhuvum illa."))
        w, f = d.get("walk_ins") or {}, d.get("followers") or {}
        if (w or f) and len(out) < 3:
            out.append(_t(lang, f"{w.get('this_month') or 0} walk-ins this month and {f.get('total') or 0} followers.",
                          f"இந்த மாசம் {w.get('this_month') or 0} walk-ins, {f.get('total') or 0} followers.",
                          f"Indha maasam {w.get('this_month') or 0} walk-ins, {f.get('total') or 0} followers."))
    want = {"query_sales_insights": r"rating|review|feedback|customer", "query_accounting_summary": r"salary|sambalam|சம்பள",
            "query_admin_overview": r"walk|follower|plan|subscription|verif"}
    seq = [t for t in (order or []) if t in blocks] + [t for t in blocks if t not in (order or [])]
    lines = []
    for t in seq:
        b = blocks[t]
        rx = want.get(t)
        if rx and re.search(rx, q, re.I):         # "why is my rating low": the rating sentence first
            b = sorted(b, key=lambda x: 0 if re.search(rx, x, re.I) else 1)
        lines += b
    return lines[:3]


def _who(question: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-z]{3,}", question or "")}


def reply(question: str, lang: str, role_name: str, shop: str, data: dict, convo: list, chat,
          dishes: list[str] = ()) -> str | None:
    """Step 3 (GROUNDED REPLY): the fixed sentences from the rows; the model may only re-say them more warmly, and its
    words are used only when they keep every number, the language and pass conversation.check."""
    base = compose(question, lang, data, list(data))
    if not base:
        return None
    why = bool(WHY_RE.search(question))
    reasons = reasons_in(data)
    said_reason = any(r and r.lower() in " ".join(base).lower() for r in reasons)
    lead = _NO_REASON[lang] + " " if why and not said_reason else ""
    text = lead + " ".join(base)
    if chat is None:
        return text
    facts = fact_lines(data)
    msgs = [{"role": "system", "content": f"You are the {role_name} of '{shop}', an experienced, warm human manager talking to "
                                          f"the owner. {_LANG_RULE[lang]} Re-say the ANSWER below in 2-3 natural spoken sentences. "
                                          "Keep every number and name exactly. Add nothing new: no reason, no number, no advice "
                                          "that is not in the ANSWER.\nANSWER: " + text},
            {"role": "user", "content": question}]
    try:
        raw = chat(msgs, 0.2, model=C.MODEL)
    except Exception:
        return text
    good = conversation.check(raw, lang, facts + [text], convo, question, list(dishes))
    if not good or not conversation._nums(text) <= conversation._nums(good):
        return text                       # a number dropped or changed: the fixed words
    if lang == L.TANGLISH and L.detect(good) != L.TANGLISH:
        return text
    words = lambda x: {w.lower() for w in re.findall(r"[^\W\d_]{3,}", x)}      # noqa: E731
    known, said = words(text + " " + question) | _FILLERS, words(good)
    if not said or len(said - known) > 0.3 * len(said) or len(words(text) & said) < 0.6 * len(words(text)):
        return text                       # new words the answer never had, or most of it lost: the fixed words
    if lang == L.TA and len(re.findall(r"[\u0B80-\u0BFF]", good)) < len(good) * 0.4:
        return text
    if (_CAUSE_WORDS.search(good) and not _CAUSE_WORDS.search(text)) or (lead and not re.search(
            r"record|பதிவு|kaaranam|காரணம்|reason", good, re.I)):
        return text                       # a cause the rows do not hold, or the honest "no reason" was dropped
    return good


def answer(question: str, lang: str, role: str, role_name: str, shop: str, cur, cols: dict, convo: list, chat,
           dishes: list[str] = ()) -> str | None:
    """Think -> Tool -> Grounded reply. None when no tool has rows for this tab."""
    allowed = tools_for(role, cols)
    if not allowed:
        return None
    names = plan(question, role, allowed, convo, chat)
    data = run_tools(cur, cols, names)
    if not data and names != allowed:
        data = run_tools(cur, cols, allowed)
    return reply(question, lang, role_name, shop, data, convo, chat, dishes) if data else None


SEMANTIC_INTENTS = {
    "help", "daily_summary", "priority_plan", "risk_radar", "bills_sales", "walkin",
    "online_orders", "pending_bills", "bill_priority", "expenses_summary", "staff_list",
    "absent_today", "salary_breakdown", "leave_mark", "leave_cancel", "job_create",
    "menu_list", "menu_price", "menu_add", "menu_stock_toggle", "feedback_list",
    "feedback_reply", "offers_list", "offer_create", "offer_poster", "offer_video",
    "campaign_analytics", "out_of_domain", "unknown",
}


def semantic_parse(question: str, role: str, convo: list, chat_fn, model: str | None = None) -> dict | None:
    """7B Semantic Intent & Slot Parser: classify casual Tamil/Tanglish/English speech into a verified intent + slots."""
    if not (question or "").strip():
        return None
    recent = "\n".join(f"User: {q}\nAssistant: {a[:140]}" for q, a in (convo or [])[-3:])
    prompt = (
        "You are a fast semantic intent & slot classifier for a restaurant/shop vendor assistant.\n"
        f"Active tab role: {role}\n"
        "Supported intents: help, daily_summary, priority_plan, risk_radar, bills_sales, walkin, "
        "online_orders, pending_bills, bill_priority, expenses_summary, staff_list, absent_today, "
        "salary_breakdown, leave_mark, leave_cancel, job_create, menu_list, menu_price, menu_add, "
        "menu_stock_toggle, feedback_list, feedback_reply, offers_list, offer_create, offer_poster, "
        "offer_video, campaign_analytics, out_of_domain, unknown.\n"
        "Output ONLY valid JSON with keys: "
        '{"intent":"...", "dish":null, "staff_name":null, "amount":null, "discount_pct":null, '
        '"duration":null, "media_type":null, "target_role":null, "available":null}.\n'
        "Use target_role in (secretary, hr, admin, marketing, accounting) only when intent is out_of_domain. "
        "For chit-chat/off-topic (jokes, weather, coding), output intent='unknown'."
    )
    user_msg = (f"Recent turns:\n{recent}\n\n" if recent else "") + f"Message: {question}"
    try:
        raw = chat_fn([{"role": "system", "content": prompt}, {"role": "user", "content": user_msg}],
                      0.0, fmt="json", model=model or C.MODEL)
    except Exception:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", str(raw), re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except ValueError:
            return None
    if not isinstance(data, dict):
        return None
    intent = str(data.get("intent") or "").strip().lower()
    if intent not in SEMANTIC_INTENTS or intent == "unknown":
        return None
    data["intent"] = intent
    return data

