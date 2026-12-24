"""Final stress test & bug audit: 50 realistic questions for each of the 5 managers (250), against the LIVE server.

    python web.py --dev                      (in another window)
    python tests\\final_250_audit.py          (add -v to print every reply)

Read-only for ziddu_db: every flow that would write ends with "no" / "cancel", and a guard counts vendor 2's and 4's
rows (menu, offers, staff, attendance, hiring, applicants, interviews) before and after the run. No video is rendered:
video requests stop at the offer question. Two real offer posters are made (the poster service only writes an image).

Each case: (role, [messages], check[, vendor]). The check gets the LAST reply (the /dev/ask JSON) and returns
(ok, expected). Cases with several messages start from a fresh conversation (/dev/reset).
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config as C  # noqa: E402
import language as L  # noqa: E402

BASE = "http://127.0.0.1:8000"
VERBOSE = "-v" in sys.argv
ROLES = ("secretary", "hr", "sales", "accounting", "admin")
TA_SCRIPT = re.compile(r"[\u0B80-\u0BFF]")
TG_WORDS = re.compile(r"\b(unga|illa|irukku|irukkanga|pannu|pannunga|pannava|sollunga|naan|evlo|inniku|mannikkavum|sari|"
                      r"vaanga|kitta|dhaan|mattum|ku|la|nu|aachu|kelunga|venum|enna|baaki|motham|varaikkum|peru)\b", re.I)
ERROR_TEXT = re.compile(r"traceback|exception|error:|internal server|sql syntax|\bNone\b|\{[a-z_]+\}|nan\b", re.I)
NOT_AVAILABLE = re.compile(r"\b(no data|not (available|recorded|in your|found|set)|no record|don'?t have|do not have|"
                           r"cannot|can't|illa|kidaiyaadhu|theriyala|theriyadhu|mudiyala|mudiyadhu|not connected|connect aagala|not tracked|no .* yet|innum)\b|இல்லை|முடியாது",
                           re.I)


# ---------------------------------------------------------------- helpers
def post(path, body):
    r = requests.post(BASE + path, json=body, timeout=900)
    try:
        return r.json()
    except ValueError:
        return {"answer": f"<HTTP {r.status_code}: not JSON>"}


def reset(vendor):
    post("/dev/reset", {"vendor_id": vendor})


def ask(vendor, role, q):
    return post("/dev/ask", {"vendor_id": vendor, "role": role, "question": q})


def refusal_texts(role):
    return [t[:45] for t in (L.MSG.get(f"refusal_{role}") or {}).values() if isinstance(t, str)]


def is_refusal(r, role):
    a = r.get("answer") or ""
    return any(a.startswith(t) for t in refusal_texts(role))


def lang_of(text):
    if TA_SCRIPT.search(text or ""):
        return L.TA
    return L.TANGLISH if len(TG_WORDS.findall(text or "")) >= 2 else L.EN


def bad_text(r):
    a = r.get("answer") or ""
    if not a.strip():
        return "empty reply"
    m = ERROR_TEXT.search(a)
    return f"error-like text '{m.group(0)}'" if m else None


# ---------------------------------------------------------------- checks: each returns check(r, role) -> (ok, expected)
def answered(*subs, lang=None, none_of=()):
    """Answered by this role (no refusal, no hand-off), containing every sub (case-insensitive)."""
    def check(r, role):
        exp = f"an answer from {role}" + (f" containing {list(subs)}" if subs else "") + (f" in {lang}" if lang else "")
        if bad_text(r):
            return False, exp + f" (got {bad_text(r)})"
        if is_refusal(r, role):
            return False, exp + " (got a refusal)"
        if r.get("switch_to"):
            return False, exp + f" (got a hand-off to {r['switch_to']})"
        a = (r.get("answer") or "").lower()
        miss = [s for s in subs if (s.lower() not in a if isinstance(s, str) else not s.search(r.get("answer") or ""))]
        if miss:
            return False, exp + f" (missing {[getattr(m, 'pattern', m) for m in miss]})"
        hit = [s for s in none_of if s.lower() in a]
        if hit:
            return False, exp + f" (must not say {hit})"
        if lang and lang_of(r.get("answer")) != lang:
            return False, exp + f" (reply looks {lang_of(r.get('answer'))})"
        return True, exp
    return check


def handed(to, *subs):
    """Belongs to another manager: switch_to = to, with that manager's real answer."""
    def check(r, role):
        exp = f"hand-off to {to}" + (f" with {list(subs)}" if subs else "")
        if r.get("switch_to") != to:
            return False, exp + f" (switch_to={r.get('switch_to')})"
        h = r.get("handoff_answer") or ""
        if not h.strip() or is_refusal({"answer": h}, to) or ERROR_TEXT.search(h):
            return False, exp + " (hand-off answer empty / refused / error)"
        miss = [s for s in subs if s.lower() not in h.lower()]
        return (not miss), exp + (f" (missing {miss})" if miss else "")
    return check


def refused():
    """Off-topic: this role's polite refusal (never an invented answer)."""
    def check(r, role):
        ok = is_refusal(r, role) and not r.get("switch_to")
        return ok, "the polite off-topic refusal"
    return check


def honest_unknown():
    """Data the app does not keep (GST, delivery radius, FSSAI ...): say so / point elsewhere, never invent numbers."""
    def check(r, role):
        a = r.get("answer") or ""
        if bad_text(r):
            return False, f"an honest 'not available' (got {bad_text(r)})"
        ok = bool(r.get("switch_to")) or is_refusal(r, role) or bool(NOT_AVAILABLE.search(a))
        invented = re.search(r"\b(gst|fssai|radius|ifsc|account number)\b[^.\n]{0,40}\d", a, re.I)
        return ok and not invented, "an honest 'not available' / refusal, with no invented figures"
    return check


def asks(*subs, form=None, confirm=None):
    """A step in a flow: the next question (containing subs); form_type / confirm when given."""
    def check(r, role):
        exp = f"the next step asking {list(subs)}" + (f" with form {form}" if form else "") + (" at Yes/No" if confirm else "")
        if bad_text(r):
            return False, exp + f" (got {bad_text(r)})"
        if is_refusal(r, role):
            return False, exp + " (got a refusal)"
        a = (r.get("answer") or "").lower()
        miss = [s for s in subs if s.lower() not in a]
        if miss:
            return False, exp + f" (missing {miss})"
        if form and ((r.get("form_data") or {}).get("form_type") != form):
            return False, exp + f" (form={(r.get('form_data') or {}).get('form_type')})"
        if confirm is not None and bool(r.get("confirm")) != confirm:
            return False, exp + f" (confirm={r.get('confirm')})"
        return True, exp
    return check


def media(kind):
    def check(r, role):
        m = r.get("media") or {}
        ok = m.get("type") == kind and str(m.get("url", "")).startswith("http") and not bad_text(r)
        return ok, f"a real {kind} with a URL"
    return check


def exact_or_choice(name, price):
    """Several similar dishes: the one typed exactly (case and price), or a numbered choice - never another dish."""
    def check(r, role):
        a = r.get("answer") or ""
        ok = (f"'{name}'" in a and price in a) or bool(re.search(r"^\s*1\.", a, re.M))
        return ok, f"'{name}' ({price}) exactly, or a list to choose from - never a different dish"
    return check


def lang_is(lang, inner=None):
    def check(r, role):
        ok, exp = inner(r, role) if inner else (not bad_text(r), "a reply")
        got = lang_of(r.get("answer"))
        return ok and got == lang, f"{exp}, in {lang} (reply looks {got})"
    return check


# ---------------------------------------------------------------- the 250 questions
S, HR, SA, AC, AD = ROLES
TG, TA, EN = L.TANGLISH, L.TA, L.EN
CASES: list[tuple] = []


def add(role, msgs, check, vendor=2):
    CASES.append((role, [msgs] if isinstance(msgs, str) else list(msgs), check, vendor))


# ---- Personal Secretary (50)
add(S, "hi", answered("Personal Secretary"))
add(S, "nee yru", answered("Personal Secretary", lang=TG))
add(S, "who r u", answered("Personal Secretary"))
add(S, "un peru enna", answered("Personal Secretary"))
add(S, ["un name bro", "bro irrukiya"], answered("Irukken Bro"))
add(S, ["un name bro", "forget your name"], answered())
add(S, "shop address enna", answered())
add(S, "kadai timing enna", answered())
add(S, "menu la ethana dishes irukku", answered(re.compile(r"\d+ dishes")))
add(S, "biryani list kaattu", answered("Biryani"))
add(S, "masala dosa vilai evlo", answered("Masala Dosa", "Rs."))
add(S, "chiken briyani price", answered("Rs.", re.compile(r"biri?y?ani", re.I)))
add(S, "panipuri irukka", answered())
add(S, "drinks category la enna irukku", answered())
add(S, "stock illatha dishes", answered())
add(S, "active offers enna", answered())
add(S, "top posts kaattu", answered())
add(S, "What is the price of Veg Biryani?", answered("Rs.", lang=EN))
add(S, "சிக்கன் பிரியாணி விலை என்ன", answered(lang=TA))
add(S, ["mutton biriyani price change pannu", "price"], asks("pudhu price"))
add(S, ["mutton biriyani price change pannu", "price", "600"], asks("600", confirm=True))
add(S, ["mutton biriyani price change pannu", "price 600"], asks("600", confirm=True))
add(S, "naa ippo new dish add panna poran", asks("Enna dish add pannanum? Peyar sollunga."))
add(S, ["add new dish", "Pani Puri", "70"], asks("category"))
add(S, ["add new dish", "Pani Puri", "70", "stters"], asks("Pani Puri", "Starters", confirm=True))
add(S, ["veg biryani remove pannu"], exact_or_choice("Veg Biryani", "Rs.179"))   # 2 dishes: Veg Biryani 179 / Veg biriyani 150
add(S, ["masala dosa out of stock"], asks("Masala Dosa", confirm=True))
add(S, "oru offer podu", asks("dish", form="offer_media"))
add(S, ["oru offer podu", "Veg Biryani"], asks("Poster", form="offer_media"))
add(S, ["oru offer podu", "Veg Biryani", "1"], asks("offer", form="offer_media"))
add(S, ["create an offer", "fixed"], asks("rupees off"))
add(S, "Veg Biryani ku Buy 1 Get 1 poster podu", media("poster"))
add(S, "ippo enaku chicken biriyani ku 20% offer poster create panni tha", media("poster"))
add(S, ["video create pannu"], asks("dish"))
add(S, ["Masala Dosa ku video podu"], asks("offer"))
add(S, ["panipuri video create panni tha"], lang_is(TG, asks("offer")), vendor=4)          # no logo: never refused
add(S, ["Peking Duck ku 20% offer poster podu"], asks("menu la illa", "Add pannava"))
add(S, ["Peking Duck ku 20% offer poster podu", "no"], answered("add pannala"))
add(S, ["Chicken Biryani ku offer poster podu", "biryani"], asks())
add(S, "enna problem", answered())
add(S, "write a poem about biryani", refused())
add(S, "cricket score enna", refused())
add(S, "inniku sales evlo", handed(SA))
add(S, "staff list kaattu", handed(HR))
add(S, "salary evlo pending", handed(AC))
add(S, "is my business verified", handed(AD))
add(S, "kadai la ethana aalu irukanga", handed(HR))
add(S, "inniku galla evlo aachu", handed(SA))
add(S, "thank you", answered())
# vendor 4 (no logo): the guided video flow must reach the offer question, never ask for a logo
add(S, ["oru offer podu", "pani poori", "2"], asks("offer"), vendor=4)

# ---- HR Manager (50)
add(HR, "hi", answered("HR"))
add(HR, "staff list kaattu", answered("Arun"))
add(HR, "ethana staff irukkanga", answered(re.compile(r"\d+ staff")))
add(HR, "kadai la ethana aalu irukanga", answered(re.compile(r"\d+ staff")))
add(HR, "ethana paiyan velaikku irukanga", answered(re.compile(r"\d+ staff")))
add(HR, "staff names sollu", answered("Arun"))
add(HR, "Arun enna role", answered("Manager"))
add(HR, "Arun phone number", answered())
add(HR, "cook yaaru", answered())
add(HR, "manager yaaru", answered("Arun"))
add(HR, "inniku yaaru varala", answered())
add(HR, "inniku attendance", answered())
add(HR, "netru yaaru leave", answered())
add(HR, "intha maasam romba leave eduthathu yaaru", answered())
add(HR, "late ah vandhathu yaaru", answered())
add(HR, "Raashid leaveu eduthana", answered())
add(HR, "open jobs enna", answered())
add(HR, "applicants list kaattu", answered())
add(HR, "evlo applicants irukkanga", answered())
add(HR, "interview eppo", answered())
add(HR, "yaaru join pannanga intha maasam", answered())
add(HR, "resign pannavanga yaaru", answered())
add(HR, "layoff list", answered())
add(HR, "Who are my staff?", answered(lang=EN))
add(HR, "ஊழியர்கள் எத்தனை பேர்", answered(lang=TA))
add(HR, "job post podanum", asks())
add(HR, ["job post podanum", "Cook"], asks())
add(HR, ["job post podanum", "Cook", "15000 monthly", "2", "full time"], asks("Cook", confirm=True))
add(HR, ["job post podanum", "Cook", "15000 monthly", "2", "full time", "no"], answered())
add(HR, ["new canditate"], asks())
add(HR, ["new canditate", "Mani"], asks())
add(HR, "interview", asks())
add(HR, ["Arun inniku leave"], asks("1. Arun"))                       # two staff named Arun: asks which
add(HR, ["Arun inniku leave", "1", "fever"], asks("Arun", confirm=True))
add(HR, ["Raashid inniku leave", "skip"], asks(confirm=True))
add(HR, ["layoff"], asks())
add(HR, ["Raashid ah layoff pannu"], asks())
add(HR, "waiter job close pannu", asks(confirm=True))
add(HR, "staff ku whatsapp anuppu", answered())
add(HR, "Arun ku interview whatsapp link", answered())
add(HR, "sambalam evlo pending", handed(AC))
add(HR, "Arun salary evlo", handed(AC))
add(HR, "inniku sales evlo", handed(SA))
add(HR, "menu list kaattu", handed(S))
add(HR, "is my business verified", handed(AD))
add(HR, "tell me a joke", refused())
add(HR, "who won the match", refused())
add(HR, "nee yaaru", answered("HR"))
add(HR, "bye", answered())
add(HR, "staff evlo peru", answered(re.compile(r"\d+")))

# ---- Sales Manager (50)
add(SA, "hi", answered("Sales"))
add(SA, "inniku sales evlo", answered("Inniku"))
add(SA, "inniku galla evlo aachu", answered("Inniku"))
add(SA, "inniku kalla evlo", answered("Inniku"))
add(SA, "inniku vasool evlo", answered("Inniku"))
add(SA, "intha maasam varumanam evlo", answered())
add(SA, "netru sales evlo", answered())
add(SA, "yesterday revenue", answered(lang=EN))
add(SA, "this week sales", answered())
add(SA, "last week sales", answered())
add(SA, "this month sales", answered())
add(SA, "last month sales", answered())
add(SA, "intha varusam sales", answered())
add(SA, "total sales evlo", answered())
add(SA, "ethana bills inniku", answered())
add(SA, "how many orders this month", answered())
add(SA, "adhigam vithathu ethu", answered())
add(SA, "top selling dishes", answered())
add(SA, "best seller enna", answered())
add(SA, "kammi ah vithathu ethu", answered())
add(SA, "slow moving items", answered())
add(SA, "biryani evlo vithathu", answered())
add(SA, "chicken biriyani intha maasam ethana vithuchu", answered())
add(SA, "unpaid bills", handed(AC))                                   # payments are Accounting's
add(SA, "cash la evlo vandhuchu", handed(AC))
add(SA, "online payment evlo", handed(AC))
add(SA, "UPI sales evlo", handed(AC))
add(SA, "average bill value", answered())
add(SA, "reviews enna", answered())
add(SA, "rating evlo", answered("3.5"))
add(SA, "bad reviews kaattu", answered())
add(SA, "top customers yaaru", answered())
add(SA, "peak hours enna", answered("bills"))                          # bill times are kept: real answer
add(SA, "evening la evlo sales", answered())
add(SA, "inniku vs netru sales", answered())
add(SA, "இன்று விற்பனை எவ்வளவு", answered(lang=TA))
add(SA, "What were today's sales?", answered(lang=EN))
add(SA, "enna vikka", answered())
add(SA, "intha maasam evlo vithathu", answered())
add(SA, "sales increase aagudha", answered())
add(SA, "staff list kaattu", handed(HR))
add(SA, "salary evlo pending", handed(AC))
add(SA, "menu la ethana dishes", handed(S))
add(SA, "biryani price enna", handed(S))
add(SA, "is my business verified", handed(AD))
add(SA, "write a story", refused())
add(SA, "weather enna", refused())
add(SA, "nee yaaru", answered("Sales"))
add(SA, "thanks", answered())
add(SA, "sales report", answered())

# ---- Accounting Manager (50)
add(AC, "hi", answered("Accounting"))
add(AC, "sambalam evlo pending", answered("baaki"))
add(AC, "salary pending evlo", answered())
add(AC, "Arun salary evlo", answered("40,000"))
add(AC, "Tawfeeq ku evlo kaasu tharanum", answered())
add(AC, "intha maasam salary motham evlo", answered())
add(AC, "salary paid list", answered())
add(AC, "kooli evlo kuduthom", answered())
add(AC, "inniku income evlo", handed(SA))                               # income / revenue are Sales'
add(AC, "intha maasam income", handed(SA))
add(AC, "total revenue this month", handed(SA))
add(AC, "unpaid bills evlo", answered())
add(AC, "paid vs unpaid bills", answered())
add(AC, "pending payments", answered())
add(AC, "expenses evlo", answered())
add(AC, "total expenses this month", answered())
add(AC, "profit evlo", answered())
add(AC, "profit margin enna", answered())
add(AC, "intha maasam laabam evlo", answered())
add(AC, "GST evlo kattanum", honest_unknown())
add(AC, "tax breakdown", honest_unknown())
add(AC, "subscription payment history", answered())
add(AC, "subscription evlo kattinom", answered())
add(AC, "vendor payments", answered())
add(AC, "Ziddu ku evlo pay pannom", answered())
add(AC, "employee payment history", answered())
add(AC, "Rif ku evlo baaki", answered())
add(AC, "daily salary staff yaaru", answered())
add(AC, "monthly salary staff", answered())
add(AC, "attendance based salary", answered())
add(AC, "netru income", handed(SA))
add(AC, "last month income", handed(SA))
add(AC, "cash in hand evlo", answered())
add(AC, "accounts summary", answered())
add(AC, "சம்பளம் எவ்வளவு பாக்கி", answered(lang=TA))
add(AC, "How much salary is pending?", answered(lang=EN))
add(AC, "salary eppo kudukanum", answered())
add(AC, "intha varusam income", handed(SA))
add(AC, "average daily income", handed(SA))
add(AC, "bank balance enna", honest_unknown())
add(AC, "staff list kaattu", handed(HR))
add(AC, "menu list kaattu", handed(S))
add(AC, "top selling dish", handed(SA))
add(AC, "is my business verified", handed(AD))
add(AC, "rating evlo", handed(SA))
add(AC, "write a poem", refused())
add(AC, "movie recommend pannu", refused())
add(AC, "nee yaaru", answered("Accounting"))
add(AC, "ok thanks", answered())
add(AC, "vasool evlo inniku", handed(SA))

# ---- Admin Manager (50)
add(AD, "hi", answered("Admin"))
add(AD, "is my business verified", answered("verified"))
add(AD, "verification status", answered("verified"))
add(AD, "shop name enna", handed(S, "Tawfeeq"))                        # shop details are the Secretary's
add(AD, "shop address", handed(S))
add(AD, "kadai timing", handed(S))
add(AD, "shop open ah", handed(S))
add(AD, "profile details", answered())
add(AD, "phone number enna", answered())
add(AD, "email enna", answered())
add(AD, "subscription plan enna", answered())
add(AD, "plan eppo expire aagum", answered())
add(AD, "payment plans list", answered())
add(AD, "onboarding payment status", answered())
add(AD, "account status", answered())
add(AD, "profile visits evlo", answered())
add(AD, "intha maasam evlo per profile paathanga", answered())
add(AD, "directions evlo per kettanga", answered())
add(AD, "walk-in customers evlo", answered())
add(AD, "followers evlo", answered())
add(AD, "shares evlo", answered())
add(AD, "intha vaaram followers increase aacha", answered())
add(AD, "delivery radius enna", honest_unknown())
add(AD, "delivery settings", honest_unknown())
add(AD, "FSSAI license number", honest_unknown())
add(AD, "license expiry eppo", honest_unknown())
add(AD, "bank account details", honest_unknown())
add(AD, "settlement account status", honest_unknown())
add(AD, "GST number enna", honest_unknown())
add(AD, "shop category enna", handed(S))
add(AD, "Is my shop verified?", answered("verified", lang=EN))
add(AD, "என் கடை சரிபார்க்கப்பட்டதா", answered(lang=TA))
add(AD, "profile la enna update pannanum", answered())
add(AD, "logo irukka", answered())
add(AD, "kadai peru maathanum", answered())
add(AD, "staff list kaattu", handed(HR))
add(AD, "inniku sales evlo", handed(SA))
add(AD, "salary pending", handed(AC))
add(AD, "menu la ethana dishes", handed(S))
add(AD, "biryani poster podu", handed(S))
add(AD, "staff salary list with phone numbers", answered("privacy"))     # never shows phone numbers
add(AD, "tell me a joke", refused())
add(AD, "capital of france", refused())
add(AD, "nee yaaru", answered("Admin"))
add(AD, "thanks", answered())
add(AD, "my vendor id", answered())
add(AD, "profile completeness", answered())
add(AD, "intha maasam visits vs last month", answered())
add(AD, "get direction count", answered())
add(AD, "status enna", answered())

CASES = [c for c in CASES if c is not None]

# ---------------------------------------------------------------- no ziddu_db writes
GUARD_TABLES = ["menu_items", "menu_categories", "offers", "staff", "employees", "attendance", "hiring_posts", "applicants",
                "employment_progress", "employee_layoff", "calls"]


def counts():
    import pymysql
    c = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER, password=C.ADMIN_PASSWORD, database=C.DB_NAME)
    out = {}
    with c.cursor() as cur:
        for t in GUARD_TABLES:
            for v in (2, 4):
                try:
                    cur.execute(f"SELECT COUNT(*), COALESCE(MAX(id), 0) FROM `{t}` WHERE vendor_id=%s", (v,))
                    out[(t, v)] = cur.fetchone()
                except Exception:
                    pass
            if t == "menu_items":
                cur.execute("SELECT COALESCE(SUM(price), 0), COALESCE(SUM(is_available), 0) FROM menu_items WHERE vendor_id=2")
                out[("menu_items_values", 2)] = cur.fetchone()
    c.close()
    return out


def main():
    try:
        requests.get(BASE + "/health", timeout=5)
    except requests.RequestException:
        raise SystemExit("The live server is not running: python web.py --dev")
    per_role = {r: [] for r in ROLES}
    for role in ROLES:
        assert sum(1 for c in CASES if c[0] == role) == 50, (role, sum(1 for c in CASES if c[0] == role))
    before = counts()
    t0 = time.time()
    for i, (role, msgs, check, vendor) in enumerate(CASES, 1):
        reset(vendor)
        r = {}
        for m in msgs:
            r = ask(vendor, role, m)
        try:
            ok, expected = check(r, role)
        except Exception as e:                     # a broken check is a failure too, never a crash
            ok, expected = False, f"check crashed: {e!r}"
        per_role[role].append((ok, msgs, expected, r))
        if VERBOSE or not ok:
            mark = "PASS" if ok else "FAIL"
            print(f"{mark} [{role} v{vendor}] {' -> '.join(msgs)}\n      reply: {(r.get('answer') or '')[:220]!r}"
                  + (f"  [switch_to={r.get('switch_to')}]" if r.get("switch_to") else "")
                  + ("" if ok else f"\n      expected: {expected}"), flush=True)
        # anything still waiting for a Yes is closed with "no" before the next case
        if r.get("confirm") or (r.get("form_data") or {}).get("completed") is False:
            ask(vendor, role, "no")
            ask(vendor, role, "cancel")
    reset(2), reset(4)
    after = counts()
    changed = {k: (before.get(k), after.get(k)) for k in set(before) | set(after) if before.get(k) != after.get(k)}

    print("\n================ FINAL 250 AUDIT ================")
    print(f"{'agent':<12}{'pass':>6}{'fail':>6}")
    total = 0
    for role in ROLES:
        p = sum(ok for ok, *_ in per_role[role])
        total += p
        print(f"{role:<12}{p:>6}{50 - p:>6}")
    print(f"{'TOTAL':<12}{total:>6}{250 - total:>6}   ({time.time() - t0:.0f}s)")
    print("ziddu_db unchanged" if not changed else f"!! ziddu_db CHANGED: {changed}")
    fails = [(role, msgs, exp, r) for role in ROLES for ok, msgs, exp, r in per_role[role] if not ok]
    if fails:
        print("\n---------------- every failure ----------------")
        for role, msgs, exp, r in fails:
            print(f"[{role}] {' -> '.join(msgs)}\n   expected: {exp}\n   actual:   {(r.get('answer') or '')[:400]!r}"
                  + (f" [switch_to={r.get('switch_to')}]" if r.get("switch_to") else ""))
    out = ROOT / "logs" / "final_250_audit.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps([{"role": role, "messages": msgs, "ok": ok, "expected": exp, "reply": r.get("answer"),
                                "switch_to": r.get("switch_to")} for role in ROLES for ok, msgs, exp, r in per_role[role]],
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nfull results: {out}")
    sys.exit(0 if not fails and not changed else 1)


if __name__ == "__main__":
    main()
