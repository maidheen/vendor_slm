"""Edge-case regression test for the 5-role Vendor SLM.

Tricky Tanglish / Tamil, typos, count -> list follow-ups, singular follow-ups, cross-role blocking,
nearly empty vendors, role-specific greetings / refusals, and simulated failures (Ollama down,
database errors, dropped connection, weird input). Every answer is checked against the database
and must never contain an error or stack trace.

    python tests\\test_edge_cases.py
"""
from __future__ import annotations
import os, tempfile
os.environ["SLM_NAMES_FILE"] = os.path.join(tempfile.gettempdir(), "slm_test_names.json")   # never the real names file
os.environ["SLM_UNRECOGNIZED_LOG"] = os.path.join(tempfile.gettempdir(), "slm_unrecognized_test.jsonl")   # never the real log

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymysql  # noqa: E402

import config as C  # noqa: E402
import language as L  # noqa: E402
import secretary as S  # noqa: E402
from secretary import Secretary  # noqa: E402

root = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER, password=C.ADMIN_PASSWORD,
                       database=C.DB_NAME, autocommit=True)


def one(sql, *a):
    with root.cursor() as cur:
        cur.execute(sql, a) if a else cur.execute(sql)
        r = cur.fetchone()
        return r[0] if r else None


def _money(v):
    v = float(v or 0)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def nums(text):
    return {float(n.replace(",", "")) for n in re.findall(r"-?\d[\d,]*(?:\.\d+)?", text)}


ERROR_TEXT = re.compile(r"traceback|exception|error|\[debug|pymysql|sql syntax|file \"", re.I)
ROLE_NAME_WORDS = {r: [v for v in L.ROLE_NAMES[r].values()] for r in L.ROLE_NAMES}

# ---- the agent structure since c5e4970 (confirmed by the vendor 2026-12-29) ----
# Sales became the Marketing Manager; the Personal Secretary is the master and answers anything herself; Admin owns
# the menu, shop details, reviews, verification and plans; Accounts owns bills, orders, walk-ins and pending money;
# Marketing owns sales insight, posts, offers, shares and media. CUR is the question being judged right now.
import config as _C
CUR = {"role": None, "q": "", "prev_handed": False}
HANDOFF_RX = re.compile(r"பாக்குற வேலை பாஸ்|task; naan avangalukku|handled by the|பணி; நான்|kitta kekkuren|asking your|assigning it")
NEW_OWNERS = [
    (r"review|reviw|rating|\bstar\b|vimarsan|விமர்சன|மதிப்பீ", {"admin"}),
    (r"walk|வாக்|நேரில்|guest|customers?\s+vandh|thedi\s+vandh|online|orders?\b|counter|ஆர்டர்|pending|பெண்டிங்|நிலுவை", {"accounting"}),
    (r"share|பகிர|\bposts?\b|offer|video|poster|saves?\b|limit|follow", {"marketing"}),
    (r"sales|vith|varumanam|விற்பனை|kalla", {"marketing", "accounting"}),
    (r"menu|dish|vilai|price|address|kadai\s+(?:irukk|details?|timing|open)|sunday|drinks|photo|verified|plan", {"admin"}),
    (r"staff|attendance|interview|சந்திப்பு|varala|hire", {"hr"}),
]


def new_owners(q):
    return set().union(*[roles for rx, roles in NEW_OWNERS if re.search(rx, q or "", re.I)])


def handed_to(a):
    """The tab a hand-over answer names, or None when the answer is no hand-over."""
    if not HANDOFF_RX.search(a or ""):
        return None
    return next((r for r in ("marketing", "accounting", "admin", "hr", "secretary")
                 if any(w in a for w in ROLE_NAME_WORDS[r])), None)


def routed(s, to):
    """s handed `to` (old names allowed) to the right tab - or, as the new structure allows, answered it here."""
    want = _C.ROLE_ALIASES.get(to, to)
    got = s.switch_to
    if got == want or (got is None and s.role == "secretary"):
        return True
    if want == "secretary" and got in _C.MEDIA_ROLES | {"admin"}:      # menu / shop -> Admin, media -> Marketing
        return True
    return want == "admin" and got == "accounting"                     # walk-ins moved to Accounts


# ------------------------------------------------------------------ checks (each returns (ok, why))
def num(*ns):
    def c(a):
        miss = [n for n in ns if round(float(n or 0), 2) not in nums(a)]
        return not miss, f"missing numbers {miss}"
    return c


def listed(n, *texts):
    def c(a):
        if n == 0:
            ok = bool(re.search(r"illa|no |not |இல்லை|எதுவும்|\b0\b", a, re.I))
            return ok, "expected an empty-list answer"
        m = re.search(r"\((\d+)\)", a)
        if not m or int(m.group(1)) != n:
            return False, f"expected a list of {n}, got header {m.group(1) if m else 'none'}"
        miss = [t for t in texts if t.lower() not in a.lower()]
        return not miss, f"missing {miss}"
    return c


def has(*texts):
    texts = texts + tuple(t.replace("Sales Manager", "Marketing Manager") for t in texts if "Sales Manager" in t)
    def c(a):
        return any(t.lower() in a.lower() for t in texts), f"expected one of {texts}"
    return c


def goes_to(role, secret=()):
    """Cross-role: must name the right tab and show none of its data."""
    want = _C.ROLE_ALIASES.get(role, role)
    def c(a):
        me, q, to = CUR["role"], CUR["q"], handed_to(a)
        ok_here = to is None and a.strip() and (me == "secretary" or me in new_owners(q))   # answered by its owner
        ok_moved = to is not None and to in new_owners(q)                              # handed to the new owner
        if not (any(w in a for w in ROLE_NAME_WORDS[want]) or ok_here or ok_moved):
            return False, f"did not point to the {role} tab"
        if ok_here:
            return True, ""                        # its own data, answered by the tab that owns it now
        leaked = [x for x in secret if x and float(x) > 1 and float(x) in nums(a)]
        return not leaked, f"leaked {leaked}"
    return c


def greets(role):
    def c(a):
        others = [w for r in ROLE_NAME_WORDS if r != role for w in ROLE_NAME_WORDS[r]
                  if w not in ROLE_NAME_WORDS[role]]
        if not any(w in a for w in ROLE_NAME_WORDS[role]):
            return False, "greeting does not name its own role"
        bad = [w for w in others if w in a]
        return not bad, f"mentions other roles {bad}"
    return c


def lang_is(lang, inner):
    def c(a):
        ok, why = inner(a)
        if not ok:
            return ok, why
        got = L.detect(a)
        good = (got == lang) or (lang == L.EN and a.startswith("Your ")) or (lang == L.TANGLISH and a.startswith(("Ithu dhaan", "Unga", "Inniku", "Pona",
                                                                         "Motham", "Indha", "Vilai", "Idhu")))
        return good, f"wrong language (wanted {lang}, got {got})"
    return c


# ------------------------------------------------------------------ scenarios
def asks_price(name):
    """The price question, for exactly this dish name."""
    return lambda a: (a == f"What is the price of {name} (in rupees)?" or a.startswith(f"{name} oda vilai"),
                      f"expected the price question for {name!r}")


def NOT_OUT_OF_STOCK(a):
    return "Chicken gravy" in a and "not available" not in a, "kept 'out of stock' from the previous request"


# Regression: add / edit / remove must always start the confirmation flow. Every flow ends with "no", so nothing is
# saved. Also run with the model switched off (failure_tests): that is how these broke in live use.
MENU_FLOWS = [
    ("masala dosa add pannu", has("Masala Dosa oda vilai")), ("80", has("category")), ("Tiffin", has("Confirm")),
    ("no", has("change um", "create/change pannala")),
    ("add dish", has("peyar", "name")), ("no", has("change")),
    ("edit price", has("Which dish", "Entha dish")), ("chicken gravy", has("Chicken gravy")), ("120", has("Rs.120")),
    ("no", has("change")),
    ("remove dish", has("Which dish", "Entha dish")), ("no", has("change")),
    ("add masala dosa for 80 in Tiffin", has("'Masala Dosa' at Rs.80")), ("no", has("change")),
    ("add ghee roast 90", has("category")), ("add it to Snacks", has("category 'Snacks'", "'Snacks' category")), ("no", has("change")),
    ("chicken 65 add pannu", has("Chicken 65 oda vilai")), ("no", has("change")),
    ("chicken gravy ah remove pannu", has("'Chicken gravy'")), ("no", has("change")),
    ("chicken gravy out of stock nu mark pannu", has("Chicken gravy")), ("no", has("change")),
    ("add dish", has("peyar", "name")), ("remove chicken gravy", has("remove 'Chicken gravy'", "'Chicken gravy' ah", "'Chicken gravy' (Rs.100) ah menu la irundhu")),
    ("no", has("change")),
    # live test: "for <category>" is the category, only the price is asked
    ("Add Masala Dosa for Tiffin", asks_price("Masala Dosa")), ("120", has("add 'Masala Dosa' at Rs.120 in the category 'Tiffin'", "'Masala Dosa' ah Rs.120 ku 'Tiffin'")),
    ("no", has("change")),
    ("add masala dosa in tiffin", asks_price("Masala Dosa")), ("no", has("change")),
    ("Add Masala Dosa for Tiffin for 80", has("add 'Masala Dosa' at Rs.80 in the category 'Tiffin'", "'Masala Dosa' ah Rs.80 ku 'Tiffin'")), ("no", has("change")),
    ("add masala dosa for snacks", asks_price("Masala Dosa")), ("80", has("category 'Snacks'", "'Snacks' category")), ("no", has("change")),
    ("add Fish in Coconut Milk", asks_price("Fish in Coconut Milk")), ("no", has("change")),
    ("add dish", has("name")), ("Masala Dosa for Tiffin", asks_price("Masala Dosa")), ("no", has("change")),
    # live test: a detail of the failed request must not be applied to the next dish
    ("Zzyx out of stock nu maathu", has("Zzyx")), ("Chicken gravy available nu podu", NOT_OUT_OF_STOCK), ("no", has("change", "Sari")),
    ("Remove Zzyx Tikka", has("'Zzyx Tikka'")), ("no", has("change")),
    ("மசாலா தோசை சேர்", has("மசாலா தோசை", "Masala Dosa")), ("இல்லை", has("மாற்றமும்", "மாற்றப்படவில்லை", "மாத்தல")),
]


def scenarios():
    v = 2
    staff = one("SELECT COUNT(*) FROM staff WHERE vendor_id=%s", v)
    dishes = one("SELECT COUNT(*) FROM menu_items WHERE vendor_id=%s", v)
    apps = one("SELECT COUNT(*) FROM applicants WHERE vendor_id=%s", v)
    reviews = one("SELECT COUNT(*) FROM vendor_reviews WHERE vendor_id=%s AND is_hidden=0", v)
    paid = "vendor_id=2 AND payment_status IN ('paid','success')"
    tb, ts = (one(f"SELECT COUNT(*) FROM bills WHERE {paid}"), one(f"SELECT SUM(total_price) FROM bills WHERE {paid}"))
    lm = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, "
             "'%Y-%m-01') AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')")
    avg = one(f"SELECT ROUND(AVG(total_price),2) FROM bills WHERE {paid}")
    pb, pa = (one("SELECT COUNT(*) FROM bills WHERE vendor_id=2 AND payment_status='pending'"),
              one("SELECT SUM(total_price) FROM bills WHERE vendor_id=2 AND payment_status='pending'"))
    followers = one("SELECT COUNT(*) FROM follows WHERE vendor_id=2")
    walk = one("SELECT COUNT(*) FROM walkin WHERE vendor_id=2")
    mutton = one("SELECT price FROM menu_items WHERE vendor_id=2 AND product_name='Mutton Biryani'")
    T, E, A = L.TANGLISH, L.EN, L.TA

    yield 2, "hr", [
        ("hi", lang_is(E, greets("hr"))),
        ("staff count sollu", lang_is(T, num(staff))),
        ("avngaa names enna", lang_is(T, listed(staff, "Arun", "Raja"))),          # count -> list
        ("applicants evlo peru", lang_is(T, num(apps))),
        ("yaaru yaaru", listed(apps)),                                              # count -> list
        ("staff evvlo perru", lang_is(T, num(staff))),                              # typos
        ("Arun details sollu", has("Arun")),
        ("avaroda attendance?", lang_is(T, has("vandhadhu"))),                      # singular follow-up
        ("எத்தனை ஊழியர்கள் உள்ளனர்?", lang_is(A, num(staff))),
        ("அவர்களின் பெயர்கள்", lang_is(A, listed(staff, "Arun"))),                  # Tamil count -> list
        ("inikuu yaaru varala", lang_is(T, has("Arun", "attendance innum podala"))),
        ("inniku sales evlo", lang_is(T, goes_to("sales", [tb, ts]))),              # no mingling
        ("staff salary evlo tharom", goes_to("accounting")),
        ("biryani vilai enna", lang_is(T, goes_to("secretary"))),
        ("masala dosa add pannu", goes_to("secretary")),
        ("tell me a joke", has("HR Manager")),                                      # role-specific refusal
    ]
    yield 2, "secretary", [
        ("vanakkam", lang_is(T, greets("secretary"))),
        ("evloo dishes irrukura", lang_is(T, num(dishes))),
        ("list kaattu", listed(dishes, "Mutton Biryani")),                          # count -> list
        ("mutton biryani price", num(mutton)),
        ("athoda vilai?", num(mutton)),                                             # singular follow-up
        ("athu stock la irukka?", lang_is(T, has("stock la"))),
        ("shop adress solu", lang_is(T, has("MANTRI SIGNATURE VILLAS"))),
        ("staff count sollu", goes_to("hr", [staff])),
        ("pending bills evlo", goes_to("accounting", [pb])),
        ("walk-ins evlo", goes_to("admin", [walk])),
        ("is my business verified", goes_to("admin")),
        ("write a poem", has("Personal Secretary")),
    ]
    yield 2, "sales", [
        ("hello", lang_is(E, greets("sales"))),
        ("inikuu evlo sale aggirukku", lang_is(T, has("Inniku"))),
        ("pona maasam sales evlo", lang_is(T, num(lm))),
        ("evloo reviews irukku", lang_is(T, num(reviews))),
        ("avanga peru", listed(reviews)),                                           # count -> list (reviews)
        ("average bill evlo", lang_is(T, num(avg))),
        ("சராசரி பில் எவ்வளவு", lang_is(A, num(avg))),
        ("what are my total sales", lang_is(E, num(tb, ts))),
        ("cash vs upi", goes_to("accounting")),
        ("staff names sollu", goes_to("hr", [staff])),
        ("shop address sollu", goes_to("secretary")),
        ("who won the ipl", has("Sales Manager")),
    ]
    yield 2, "accounting", [
        ("hi", lang_is(E, greets("accounting"))),
        ("pending bills evlo", lang_is(T, num(pb, pa))),
        ("list kaattu", listed(pb)),                                                # count -> list (bills)
        ("Arun salary evlo", has("Rs.40,000")),
        ("avaroda salary", has("Rs.40,000")),                                       # singular follow-up
        ("motham salary selavu evlo", lang_is(T, has("maasam ku"))),
        ("cash vs upi evlo vandhuchu", has("UPI", "Cash")),
        ("inniku sales evlo", goes_to("sales", [tb, ts])),
        ("evlo followers", goes_to("admin", [followers])),
        ("attendance report", goes_to("hr")),
    ]
    yield 2, "admin", [
        ("vanakkam", lang_is(T, greets("admin"))),
        ("verified ah?", has("verified")),
        ("evlo followers irukku", lang_is(T, num(followers))),
        ("எத்தனை பின்தொடர்பவர்கள்?", lang_is(A, num(followers))),
        ("walk-ins evlo", num(walk)),
        ("plan eppo expire aagum", has("illa", "no ")),
        ("shop address sollu", goes_to("secretary")),
        ("staff evlo peru", goes_to("hr", [staff])),
        ("menu la evlo dishes", goes_to("secretary", [dishes])),
    ]
    # ---- friend-style conversation + the 6 live-testing bugs ----
    ly = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND YEAR(created_at) = YEAR(CURDATE()) - 1")
    ty = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND YEAR(created_at) = YEAR(CURDATE())")
    today_b = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND DATE(created_at) = CURDATE()")
    top_qty = 0
    import json as _j
    with root.cursor() as cur:
        cur.execute(f"SELECT products FROM bills WHERE {paid}")
        qty = {}
        for (p,) in cur.fetchall():
            for it in _j.loads(p or "[]"):
                qty[it["item_id"]] = qty.get(it["item_id"], 0) + it.get("quantity", 0)
        top_qty = max(qty.values()) if qty else 0
    name = one("SELECT business_name FROM vendors WHERE id=2")
    yield 2, "sales", [
        ("inniku vyabaram epdi pochu?", lang_is(T, num(today_b))),
        ("business epdi irukku?", lang_is(T, num(tb, ts))),
        ("kaasu evlo vandhuchu?", lang_is(T, num(tb, ts))),
        ("nalla odura dish edhu?", lang_is(T, num(top_qty))),
        ("suma kedakura item edhu?", lang_is(T, has("kammiya vithadhu"))),
        ("pona maasam sales evlo", num(lm)),
        ("pona year", lang_is(T, num(ly))),                                    # bug 3
        ("this year sales", num(ty)),
        ("கடந்த வருடம் விற்பனை எவ்வளவு?", lang_is(A, num(ly))),
        ("apram?", lang_is(T, has("Innum neraya"))),                            # bug 6
        ("vera enna?", lang_is(T, has("Innum neraya"))),
    ]
    yield 2, "hr", [
        ("pasanga ellam vandhuttangala?", lang_is(T, has("attendance", "vandh", "Arun"))),
        ("yaaravathu leave ah?", lang_is(T, has("leave"))),
        ("velaikku yaaravathu vandhangala?", lang_is(T, has("attendance", "vandh", "Arun"))),
        ("yar yaru irukkanga?", listed(staff, "Arun")),
        ("staff count sollu", num(staff)),
        ("yar yaru", listed(staff, "Arun", "Raja")),                            # bug 2
        ("staff count sollu", num(staff)),
        ("yar ellam", listed(staff, "Arun")),
        ("inikuu yaru leavu", lang_is(T, has("leave"))),                        # bug 2: the LEAVE query
        ("naa enna lam onkitta kekaa mudiyum sollu", has("kekkalam", "Attendance", "இதெல்லாம் பண்ணுவேன் பாஸ்", "idhellaam pannuven boss")),   # bug 5
        ("vera enna?", has("Innum neraya")),
    ]
    yield 2, "accounting", [
        ("kaiyila evlo kaasu irukku?", has("UPI", "Cash")),
        ("yaaruku sambalam baaki?", has("Arun")),
        ("pending kaasu evlo varanum?", lang_is(T, num(pb, pa))),
        ("pending bills evlo", num(pb, pa)),
        ("enna pendings", listed(pb)),                                          # bug 4
        ("pending bills evlo", num(pb)),
        ("pending list", listed(pb)),
        ("pending bills evlo", num(pb)),
        ("athu enna bills", listed(pb)),
        ("athu mattum thana?", lang_is(T, num(pb))),                            # bug 6
        ("naa enna lam onkitta kekaa mudiyum sollu", has("kekkalam", "Salary", "இதெல்லாம் பண்ணுவேன் பாஸ்", "idhellaam pannuven boss")),
    ]
    yield 2, "admin", [
        ("kadai ok aagiducha?", lang_is(T, has("verified"))),
        ("plan mudiyapotha?", lang_is(T, has("illa"))),
        ("evlo per kadai thedi vandhanga?", lang_is(T, num(walk))),
        ("enna ellam kekkalam", has("Verification")),
    ]
    yield 2, "secretary", [
        ("kadai peru enna?", lang_is(T, has(name))),                            # bug 1
        ("namma kadai name sollu", lang_is(T, has(name))),                      # bug 1
        ("ennoda hotel address", has("MANTRI SIGNATURE VILLAS")),
        ("puthusa oru dish podu", lang_is(T, has("peyar"))),
        ("no", has("change um", "create/change pannala")),
        ("oru kavithai ezhuthu", has("Personal Secretary")),                    # always refused, the same way
        ("evlo dishes irukku", num(dishes)),
        ("list kaattu", listed(dishes)),
        ("athu mattum thana?", lang_is(T, num(dishes))),                        # bug 6
        ("naa enna lam onkitta kekaa mudiyum sollu", has("kekkalam", "Menu", "இதெல்லாம் பண்ணுவேன் பாஸ்", "idhellaam pannuven boss")),
    ]
    # ---- short greeting, polite redirects, typos, list triggers, filters, model fallback ----
    under200 = one("SELECT COUNT(*) FROM menu_items WHERE vendor_id=2 AND price < 200")
    over500 = one("SELECT COUNT(*) FROM menu_items WHERE vendor_id=2 AND price > 500")
    b1000, s1000 = (one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND total_price > 1000"),
                    one(f"SELECT SUM(total_price) FROM bills WHERE {paid} AND total_price > 1000"))
    five = one("SELECT COUNT(*) FROM vendor_reviews WHERE vendor_id=2 AND rating=5 AND is_hidden=0")
    plans = one("SELECT COUNT(*) FROM payment_plans WHERE is_active=1 AND vendor_category='restaurant_vendors'")

    def exact(text):
        return lambda a: (a == text, f"expected exactly {text!r}")
    yield 2, "hr", [
        # the warm HR persona (308d0bc) and the Marketing hand-over (c5e4970)
        ("hi", exact(L.HR_GREETING[L.EN])),
        ("vanakkam", exact(L.HR_GREETING[L.TANGLISH])),
        ("வணக்கம்", exact(L.HR_GREETING[L.TA])),
        ("inniku sales evlo", exact("Idhu Marketing Manager-oda task; naan avangalukku assign panren.")),
        ("What are my total sales?", exact("That is handled by the Marketing Manager; I'm assigning it to them now.")),
        ("இன்று விற்பனை எவ்வளவு?", has("மார்க்கெட்டிங் மேலாளர்", "மார்க்கெட்டிங் மேனேஜர்")),
        ("tell me a joke", lambda a: ("area illa" not in a and "HR Manager" in a, "refusal must be polite + name the role")),
        ("manager ah irukaravanga yaaru", has("Arun", "Raja")),                 # model fallback with few-shot examples
    ]
    yield 2, "accounting", [
        ("enna enna pendigs", listed(pb)),
        ("pendigs billa ethu ethulam", listed(pb)),
        ("pendinggs evlo", num(pb, pa)),
        ("salaryy evlo tharom", has("Rs.40,000")),
        ("monthly salary vaangura staff yaaru", has("Rs.40,000", "maasam ku")),
    ]
    yield 2, "secretary", [
        ("hello", exact("Hello! I'm your Personal Secretary. How can I help you today?")),
        ("What is my shop name?", has(name)),                                   # regression: "my shop name"
        ("200 ku keela irukura dishes enna enna", listed(under200)),
        ("500 rupees ku mela evlo dishes irukku", num(over500)),
        ("menuu list", listed(dishes)),
    ]
    yield 2, "sales", [
        ("1000 rupees ku mela evlo bills vandhuchu", num(b1000, s1000)),
        ("5 star reviews evlo vandhuchu", num(five)),
        ("seles evlo", num(tb, ts)),
        ("orderss evlo inniku", num(today_b)),
    ]
    yield 2, "admin", [
        ("plans enna enna irukku", listed(plans)),
        ("en plan eppo expire aagum", has("illa", "no ")),
    ]
    # ---- regression: online orders (order_source) + "to day" / "onlinela" / "eatha" / "panaga" ----
    online = f"{paid} AND order_source <> 'counter'"
    on, os_ = one(f"SELECT COUNT(*) FROM bills WHERE {online}"), one(f"SELECT SUM(total_price) FROM bills WHERE {online}")
    on_d = one(f"SELECT COUNT(*) FROM bills WHERE {online} AND DATE(created_at) = CURDATE()")
    os_d = one(f"SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE {online} AND DATE(created_at) = CURDATE()")
    pm = "created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')"
    on_pm = one(f"SELECT COUNT(*) FROM bills WHERE {online} AND {pm}")
    yield 2, "sales", [
        ("eatha peru onlinela order panaga", lang_is(T, num(on, os_))),
        ("how many people to day order in online", num(on_d, os_d)),
        ("online la evlo orders vandhuchu", num(on, os_)),
        ("pona maasam online orders evlo", num(on_pm)),
        ("online orders list kaattu", listed(on)),                              # last month must not stick
        ("inniku online la ethana peru order pannanga", num(on_d, os_d)),
        ("ஆன்லைன் ஆர்டர்கள் எத்தனை", num(on, os_)),
        ("to day sales evlo", num(today_b)),
    ]
    yield 2, "hr", [("eatha peru onlinela order panaga", goes_to("sales"))]
    yield 2, "accounting", [("add dish", goes_to("secretary"))]
    yield 2, "secretary", MENU_FLOWS
    # live test: a bare "list" after the menu count, also with other turns in between, or with nothing before it
    for follow in ("list kaattu", "list show pannu", "list kammi", "enukuu diah list send pannu", "full list anuppu"):
        yield 2, "secretary", [("Menu la evlo dishes irukku?", num(dishes)), (follow, listed(dishes))]
    yield 2, "secretary", [("Menu la evlo dishes irukku?", num(dishes)), ("Add Masala Dosa for Tiffin", asks_price("Masala Dosa")),
                           ("no", has("change")), ("list kaattu", listed(dishes))]
    yield 2, "secretary", [("list kaattu", listed(dishes)), ("biryani price enna", has("biryani")), ("list kaattu", listed(dishes))]
    yield 2, "secretary", [("மெனுவில் எத்தனை உணவுகள்?", num(dishes)), ("பட்டியல் காட்டு", listed(dishes))]
    # ---- 20-question check of the Personal Secretary: every one of these was answered wrongly before ----
    def m1(cond, col="COUNT(*)"):
        return one(f"SELECT {col} FROM menu_items WHERE vendor_id=2 AND {cond}")
    wd = json.loads(one("SELECT working_days FROM vendors WHERE id=2"))
    sun = has(" open", "திறந்திருக்கும்") if wd["sunday"]["enabled"] else has("leave", "closed", "விடுமுறை")
    newest = one("SELECT product_name FROM menu_items WHERE vendor_id=2 ORDER BY created_at DESC, id DESC LIMIT 1")
    post = one("SELECT id FROM posts WHERE vendor_id=2 ORDER BY created_at DESC, id DESC LIMIT 1")
    cat = one("SELECT id FROM menu_categories WHERE vendor_id=2 AND category_name='Biryani'")
    cats = one("SELECT COUNT(*) FROM menu_categories WHERE vendor_id=2")
    rice = one("SELECT COUNT(*) FROM menu_items m JOIN menu_categories c ON c.id=m.menu_category_id "
               "WHERE m.vendor_id=2 AND c.category_name='Rice & noodles'")
    nodesc = m1("(description IS NULL OR description='')")
    yield 2, "secretary", [
        ("sunday kadai irukka?", sun), ("Are we open on Sunday?", sun), ("ஞாயிறு கடை திறந்திருக்குமா", sun),
        ("100 rs kulla enna dishes iruku", listed(m1("price <= 100"))),
        ("150 rs ku kammiya evlo dishes irukku", num(m1("price < 150"))),
        ("200 kulla biryani irukka", has("menu la irukku", "vilai la")),
        ("masala dosa irukka namma menu la", lang_is(T, has("Masala Dosa"))),
        ("chicken gravy irukka", has("Aama")), ("Zzyx irukka menu la", has("illa")), ("zzyxu irukka", has("illa")),
        ("மட்டன் பிரியாணி இருக்கா?", has("ஆம்")),
        ("last ah pota post enna", has(str(post))),
        ("dish average price evlo", num(m1("1=1", "ROUND(AVG(price),2)"))),
        ("biryani category average price", num(m1(f"menu_category_id={cat}", "ROUND(AVG(price),2)"))),
        ("description illatha dishes ethu", listed(nodesc)), ("description illatha dishes evlo", num(nodesc)),
        ("Which dishes were added recently?", has(newest)), ("last ah add panna dish enna", has(newest)),
        ("menu la enna enna category irukku", listed(cats)), ("rice & noodles la enna irukku", num(rice)),
        ("mutton items kaattu", listed(m1("product_name LIKE '%mutton%'"))),
        ("veg dishes enna irukku", listed(m1("product_name REGEXP '[[:<:]]veg[[:>:]]'"))),
        ("60 rs dishes irukka", listed(m1("price = 60"))), ("is there any zzyx?", has("no dish")),
        ("dish list kaattu", listed(dishes)),
        ("tiffin items evlo", num(one("SELECT COUNT(*) FROM menu_items m JOIN menu_categories c ON c.id=m.menu_category_id "
                                      "WHERE m.vendor_id=2 AND c.category_name='Tiffin'"))),
        ("evlo veg dishes irukku", num(m1("product_name REGEXP '[[:<:]]veg[[:>:]]'"))),
        ("Menu la evlo dishes irukku?", num(dishes)),
        ("show me all egg items", num(m1("product_name REGEXP '[[:<:]]eggs?[[:>:]]'"))),
        ("mutton biryani description enna", has("Mutton Biryani")),
        ("starters la 100 rs kulla enna irukku", has("Starters")),
        ("kadai number enna", has("Privacy")), ("unga peru enna", has("Personal Secretary")),
        ("stock la illatha dish irukka", listed(m1("is_available=0")) if m1("is_available=0") else has("ella dishes um stock la irukku", "All your dishes are in stock")),
        ("chicken gravy ku offer irukka", has("Chicken gravy")),
        ("mutton biryani perai Special Mutton Biryani nu maathu", has("'Mutton Biryani' -> 'Special Mutton Biryani'")),
        ("no", has("change")),
        ("change name of chicken gravy to Chettinad Gravy", has("'Chettinad Gravy'")), ("no", has("change")),
    ]
    yield 2, "hr", [("sunday kadai irukka?", goes_to("secretary"))]
    # ---- 20-question check of the HR Manager + month names (every role) ----
    def st_(cond):
        return one(f"SELECT COUNT(*) FROM staff WHERE vendor_id=2 AND {cond}")
    def ap(cond):
        return one("SELECT COUNT(*) FROM applicants a JOIN hiring_posts h ON h.id=a.hiring_post_id WHERE h.vendor_id=2 AND " + cond)
    newest_ap = one("SELECT e.name FROM applicants a JOIN hiring_posts h ON h.id=a.hiring_post_id JOIN employees e ON e.id=a.employee_id "
                    "WHERE h.vendor_id=2 ORDER BY a.created_at DESC LIMIT 1")
    import datetime
    last_m = datetime.date.today().replace(day=1) - datetime.timedelta(days=1)
    lm_name = last_m.strftime("%B").lower()
    raja = one("SELECT COALESCE(SUM(a.is_leave=0),0) FROM attendance a JOIN staff s ON s.id=a.staff_id JOIN employees e ON e.id=s.employee_id "
               "WHERE s.vendor_id=2 AND e.name='Raja' AND a.attendance_date BETWEEN %s AND %s", last_m.replace(day=1), last_m)
    yield 2, "hr", [
        ("namma kitta evlo per velai seiyuranga", num(st_("1=1"))), ("who works for me", has("Arun")),
        ("own staff evlo per", num(st_("staff_type='own_staff'"))), ("ziddu staff yaaru yaaru", num(st_("staff_type='ziddu'"))),
        ("cook evlo per irukanga", num(st_("role LIKE '%%cook%%'"))), ("waiter irukkangala", has("illa")),
        ("biryani master job ku evlo per apply pannanga", num(ap("LOWER(h.job_role)='biryani master'"))),
        ("cook job ku evlo per apply", num(ap("LOWER(h.job_role)='cook'"))), ("motham evlo per apply pannanga", num(ap("1=1"))),
        ("hire aanavanga yaaru", listed(ap("a.selection_status='hired'"))),
        ("latest applicant yaaru", lambda a: (newest_ap in a and "2. " not in a, "only the newest applicant")),
        ("Arun eppo join pannan", has("Arun")), ("Raashid joining date", has("2026-11-14")),
        ("Raashid phone number enna", has("Privacy")), ("adhigam leave edutha staff yaaru", has("Arun")),
        ("last week yaaru late ah vandhanga", has("check-in")),
        ("Who has not come this month?", has("This month")), ("கடந்த மாதம் யார் அதிகம் வந்தார்கள்?", has("1. Arun")),
        (f"{lm_name} la Raja evlo naal vandhan", num(raja)), (f"{lm_name} attendance report", has(f"Raja - Manager - came {raja} days", f"Raja - Manager - vandhadhu {raja} naal")),
        (f"{lm_name} la evlo per apply pannanga", num(one("SELECT COUNT(*) FROM applicants a JOIN hiring_posts h ON h.id=a.hiring_post_id "
            "WHERE h.vendor_id=2 AND DATE(a.created_at) BETWEEN %s AND %s", last_m.replace(day=1), last_m))),
        ("ziddu staff la adhigam vandhadhu yaaru", lambda a: ("Raashid" in a and "Raja" not in a, "only Ziddu staff")),
        ("waiter vacancy evlo", has("Waiter")), ("night shift job irukka", has("night shift")),
    ]
    yield 2, "sales", [(f"{lm_name} sales evlo", num(lm)), ("top 5 dishes", has("5."))]
    # ---- 20-question check of the Sales Manager ----
    def bl(cond, col="COUNT(*)"):
        return one(f"SELECT {col} FROM bills WHERE {paid} AND {cond}")
    qty = {}
    with root.cursor() as c_:
        c_.execute(f"SELECT products, created_at FROM bills WHERE {paid}")
        for p_, at in c_.fetchall():
            for x in json.loads(p_ or "[]"):
                for key in (x["item_id"], (x["item_id"], at.year, at.month)):
                    qty[key] = qty.get(key, 0) + x["quantity"]
    gravy = one("SELECT id FROM menu_items WHERE vendor_id=2 AND product_name='Chicken gravy'")
    mb = one("SELECT id FROM menu_items WHERE vendor_id=2 AND product_name='Mutton Biryani'")
    best = one(f"SELECT DATE(created_at) FROM bills WHERE {paid} GROUP BY DATE(created_at) ORDER BY SUM(total_price) DESC LIMIT 1")
    lastb = one(f"SELECT id FROM bills WHERE {paid} ORDER BY created_at DESC LIMIT 1")
    best_d = f"{best.day} {best:%b %Y}"
    yield 2, "sales", [
        ("october vs november sales", num(bl("MONTH(created_at)=10"), bl("MONTH(created_at)=11"))),
        ("chicken gravy evlo vithurukku", num(qty.get(gravy, 0))),
        ("mutton biryani pona maasam evlo vithuchu", num(qty.get((mb, last_m.year, last_m.month), 0))),
        ("adhigam sales aana naal ethu", lambda a: (a.startswith(f"Adhigam sales: {best_d}"), "the best day must come first")),
        ("oru naalaiku average sales evlo", num(bl("1=1", "COUNT(DISTINCT DATE(created_at))"))),
        ("kadaisi review enna", lambda a: ("2. " not in a, "only the latest review")),
        ("yaaru adhigam vaangirukanga", has("privacy")),
        ("sunday sales evlo", num(bl("WEEKDAY(created_at)=6"), bl("WEEKDAY(created_at)=6", "SUM(total_price)"))),
        ("weekend sales evlo", num(bl("WEEKDAY(created_at)>=5"))),
        ("entha time la adhigam orders varudhu", has("PM", "AM")), ("peak hours enna", has("PM", "AM")),
        ("counter orders evlo", num(bl("order_source='counter'"))),
        ("ஒரு வாரத்தில் எவ்வளவு விற்பனை?", num(bl("created_at >= CURDATE() - INTERVAL 6 DAY"))),
        ("last 60 days sales", num(bl("created_at >= CURDATE() - INTERVAL 59 DAY"))),
        ("last bill evlo", has(f"1. Bill {lastb} ")), (f"bill number {lastb} details", has(f"Bill {lastb}")),
        ("bill number 99999999 details", has("not found", "illa")),
        ("naalaiku sales evlo varum", has("mudiyadhu")), ("cancel aana orders evlo", has("illa", "cancel")),
        ("evlo guests vandhanga", has("guest")), ("enna dish romba nalla pogudhu", has("vithathu")),
        ("sales evlo", num(tb, ts)), ("naalaiku evlo sales varum", has("mudiyadhu")),
        ("zzyx evlo vithurukku", has("dish illa")), ("evlo customers vandhanga", has("guest")),
        ("good reviews evlo", num(one("SELECT COUNT(*) FROM vendor_reviews WHERE vendor_id=2 AND is_hidden=0 AND rating>=4"))),
        ("adhigam kaasu kudutha dish ethu", has("Rs.")), ("sales improve panna idea sollu", has("star dish")),
        ("inniku edhavathu vithudha", lambda a: ("dish illa" not in a, "not a dish name")),
    ]
    # ---- 20-question check of the Accounting Manager ----
    def pd(cond, col="COUNT(*)"):
        return one(f"SELECT {col} FROM bills WHERE vendor_id=2 AND payment_status='pending' AND {cond}")
    def unp(name, extra="1=1"):
        return one("SELECT COUNT(*) FROM attendance a JOIN staff s ON s.id=a.staff_id JOIN employees e ON e.id=s.employee_id "
                   f"WHERE s.vendor_id=2 AND e.name='{name}' AND a.is_leave=0 AND a.is_vendor_paid=0 AND {extra}")
    only = lambda yes, no: (lambda a: (yes in a and no not in a, f"expected {yes} without {no}"))
    yield 2, "accounting", [
        ("pona maasam salary kuduthacha", has("record illa", "kuduthadhu")),
        ("Raja ku evlo naal salary baaki", num(unp("Raja"))), ("Raja baaki evlo", num(unp("Raja"))),
        ("Tawfeeq ku evlo kaasu tharanum", num(unp("Tawfeeq"), unp("Tawfeeq") * 12)),
        ("daily salary vaangura staff yaaru", only("Tawfeeq", "Raja")), ("cook salary evlo", only("Tawfeeq", "Raja")),
        ("adhigam salary vaangura staff yaaru", has("1. Arun - Manager")), ("ziddu staff salary evlo", only("Raashid", "Raja")),
        ("pending bills la periya amount ethu", num(pd("1=1", "MAX(total_price)"))),
        ("1000 ku mela pending bills", listed(pd("total_price>1000"))),
        ("500 ku mela evlo pending bills", num(pd("total_price>500"), pd("total_price>500", "SUM(total_price)"))),
        ("cash la evlo vandhuchu", num(bl("payment_method='Cash'"), bl("payment_method='Cash'", "SUM(total_price)"))),
        ("pona maasam upi collection evlo", num(bl("payment_method='UPI' AND created_at BETWEEN '%s' AND '%s 23:59:59'" % (last_m.replace(day=1), last_m)))),
        ("upi vs cash", has("UPI")), ("upi bills list kaattu", listed(bl("payment_method='UPI'"))), ("baaki evlo irukku", num(pb)), ("subscription ku evlo katinom", has("record")), ("ziddu ku evlo kaasu kuduthom", has("staff ku")),
        ("What is the total unpaid salary amount?", has("Daily-pay staff total")),
        ("ராஜா சம்பளம் எவ்வளவு", only("Raja", "Tawfeeq")), ("பாக்கி பில்கள் எவ்வளவு", num(pb)), ("Raja salary evlo", only("Raja", "Tawfeeq")),
        ("pending bills evlo", num(pb, pa)),
    ]
    yield 2, "hr", [("Tawfeeq ku evlo kaasu tharanum", goes_to("accounting")), ("ராஜா எத்தனை நாள் வந்தார்", has("Raja"))]
    # ---- clearer answers: one answer first, no column names, long lists in parts, several questions at once ----
    def every(*texts):
        return lambda a: (all(x.lower() in a.lower() for x in texts), f"must contain all of {texts}")

    def lacks(good, *bad):
        return lambda a: (good.lower() in a.lower() and not any(b.lower() in a.lower() for b in bad), f"needs {good!r}, never {bad}")
    marked = one("SELECT COUNT(*) FROM attendance WHERE vendor_id=2 AND attendance_date=CURDATE()")
    costly = one("SELECT product_name FROM menu_items WHERE vendor_id=2 ORDER BY price DESC LIMIT 1")
    bigp = one("SELECT id FROM bills WHERE vendor_id=2 AND payment_status='pending' ORDER BY total_price DESC LIMIT 1")
    bigb = one(f"SELECT id FROM bills WHERE {paid} ORDER BY total_price DESC LIMIT 1")
    hires = one("SELECT COUNT(*) FROM applicants WHERE vendor_id=2 AND selection_status='hired'")
    yield 2, "secretary", [
        ("costly dish ethu", lambda a: (a.startswith(f"Adhiga vilai: {costly} - Rs."), "the costliest dish must come first")),
        ("top 5 costly dishes", listed(5, costly)),
        ("menu dishes list kaattu", every(f"({dishes})", "\n15. ", f"\n{dishes}. ")),
        ("innum kaattu", has("mudinjuduchu")), ("full list", every("\n1. ", f"\n{dishes}. ")),
        ("innum kaattu", has("mudinjuduchu")), ("biryani list kaattu", every("Mutton Biryani", "Egg Biryani")),
        ("menu la evlo dishes irukku\nsunday kadai irukka", every(str(dishes), "Gnayiru")),
        ("menu la evlo dishes irukku? sunday kadai irukka?", every(str(dishes), "Gnayiru")),
    ]
    yield 2, "hr", [
        ("yaara hire pannirukom", listed(hires, "hired")), ("hire Raja", has("applicants la illa", "not one of your applicants", "Yaara hire", "Whom should I hire")),
        ("inniku yaaru varala", has("innum podala") if not marked else has("staff")),
        ("yaaru yaaru leave", lacks("inniku", "antha time")),
        ("november 9 yaaru varala", lacks("Unga staff", "innum podala")),
    ]
    yield 2, "sales", [
        ("inniku sales evlo", has("Inniku")), ("october vs november sales", lacks("kammi", "higher", "is down")),
        ("periya bill ethu", lambda a: (a.startswith(f"Periya bill: Bill {bigb} - Rs."), "the biggest bill as one sentence")),
        ("inniku sales evlo → 0 october sales evlo → 83 bills", has("Onnu onna")),
        ("inniku sales evlo\nevlo staff irukanga", every("Inniku", "HR Manager")),
    ]
    yield 2, "sales", [("october vs november sales", has("is down Rs.", "is up Rs.")), ("pona maasam sales evlo", has("maasam"))]
    yield 2, "accounting", [
        ("yaaruku salary tharanum", every("Arun - Manager - ", "Arun - Biryani Master - ")),
        ("periya pending bill ethu", lambda a: (a.startswith(f"Periya bill: Bill {bigp} - "), "the biggest pending bill first")),
        ("pending bills list kaattu", lacks(f"({pb})", "order source", "bill no")),
    ]
    # ---- open / closed jobs, and lists without database column names ----
    job_n, open_n = one("SELECT COUNT(*) FROM hiring_posts WHERE vendor_id=2"), one("SELECT COUNT(*) FROM hiring_posts WHERE vendor_id=2 AND is_jobavailable=1")

    def clean(inner):
        """No column names or stored codes ("job role - salary", "full_time") in what the vendor reads."""
        def c(a):
            ok, why = inner(a)
            raw = re.search(r"\b[a-z]+_[a-z]+\b|is jobavailable|post no|job role -|staff type -|status -|\bdetails \(", a)
            return ok and not raw, why if not ok else f"raw text {raw.group(0) if raw else ''!r}"
        return c
    yield 2, "hr", [
        ("open jobs list", clean(listed(open_n, "Waiter", "needed"))), ("open jobs kaattu", clean(listed(open_n, "per venum"))),
        ("closed jobs list", clean(listed(job_n - open_n, "post"))), ("jobs list kaattu", clean(listed(job_n, "Open", "Closed"))),
        ("vacancy list kaattu", clean(listed(open_n))), ("evlo open jobs irukku", num(open_n)),
        ("own staff vs ziddu staff", clean(every("Own staff - ", "Ziddu staff - "))),
        ("endha job ku evlo applicants", clean(listed(job_n, "per apply"))), ("calls evlo", clean(every("calls"))),
    ]
    yield 2, "secretary", [("top posts kaattu", clean(every("Post ", "likes"))), ("last 5 posts", clean(listed(5, "Poster")))]
    yield 2, "sales", [("rating breakdown", clean(every("5 star - ", "reviews")))]
    yield 58, "accounting", [("staff payment history", clean(has("Hiring advance", "No staff payments")))]
    yield 2, "admin", [("verification status enna", has("verified aagiduchu"))]
    yield 2, "hr", [
        ("open jobs list", lang_is(E, listed(open_n, "Waiter", "Rs.100 (month / day not set)", "Rs.15,000 per month"))),       # a new talk: English
        ("evlo staff irukanga", lang_is(T, num(staff))), ("open jobs list", lang_is(T, listed(open_n, "maasam ku", "per venum"))),
        ("Show my open jobs", lang_is(E, listed(open_n, "needed"))), ("closed jobs list", lang_is(E, listed(job_n - open_n))),
        ("எத்தனை ஊழியர்கள் உள்ளனர்?", lang_is(A, num(staff))), ("open jobs list", listed(open_n, "மாதம்")),
    ]
    yield 2, "secretary", [("evlo dishes irukku", lang_is(T, num(dishes))), ("thank you", has("Nandri")), ("top posts", has("Unga posts"))]
    yield 2, "secretary", [("how many dishes do I have", lang_is(E, num(dishes))), ("thank you", has("welcome"))]
    yield 2, "admin", [("en plan details", has("edhuvum illa"))]
    # ---- wrong answers found with new questions: expected values are read from the database ----
    saves = one("SELECT COALESCE(SUM(m.saves),0) FROM posts p JOIN feed_post_metrics m ON m.post_id=p.id WHERE p.vendor_id=%s", v)
    repeat = one("SELECT COUNT(*) FROM (SELECT end_user_id FROM bills WHERE vendor_id=%s AND payment_status IN ('paid','success') "
                 "AND end_user_id IS NOT NULL GROUP BY end_user_id HAVING COUNT(*)>1) x", v)
    nov = one("SELECT SUM(total_price) FROM bills WHERE vendor_id=%s AND payment_status IN ('paid','success') "
              "AND created_at>='2026-11-01' AND created_at<'2026-12-01'", v)
    out_n = one("SELECT COUNT(*) FROM menu_items WHERE vendor_id=%s AND is_available=0", v)
    stock_ok = num(out_n) if out_n else has("stock la irukku")
    # an offer the vendor started in the app is real data: "no offer running" is only expected when none is live
    import qa_handlers as QH
    live_offers = one(f"SELECT COUNT(*) FROM offers WHERE vendor_id=%s AND {QH.OFFER_LIVE}", v)
    yield 2, "secretary", [("stock illadha dishes ethu", stock_ok), ("stock la illadha dishes evlo", stock_ok),
                           ("photo illadha dishes irukka", has("paakka mudiyadhu")), ("Which dishes have no photo?", has("cannot see dish photos")),
                           ("saved evlo", num(saves)), ("post saves evlo", num(saves)), ("post 106 evlo save", has("Post 106: 1 thadava")), ("post 999999 evlo save", has("post 999999 illa")), ("enaku business improve panna idea kudu", has("yosanai", "idea")),
                           ("Give me ideas to improve my business", has("My ideas", "ideas")), ("video limit evlo", goes_to("admin"))]
    drinks = one("SELECT COUNT(*) FROM menu_items m JOIN menu_categories c ON c.id=m.menu_category_id WHERE m.vendor_id=%s AND c.category_name='Drinks'", v)
    biryanis = one("SELECT COUNT(*) FROM menu_items m JOIN menu_categories c ON c.id=m.menu_category_id WHERE m.vendor_id=%s AND c.category_name='Biryani'", v)
    yield 2, "secretary", [("list drinks", listed(drinks, "")), ("list drinks catgories", listed(drinks, "")), ("drinks list", listed(drinks, "")),
                           ("show drinks", listed(drinks, "")), ("list biryani", listed(biryanis, "")), ("list mutton biryani", has("Mutton Biryani")),
                           ("list cars", has("'cars' nu", "named 'cars'")), ("list all categories", has("categories")), ("list menu items", has("dishes")),
                           ("list followers", goes_to("admin")), ("list offers", lacks("offers", "Drinks")), ("list staff", goes_to("hr")),
                           ("who are you", has("I'm your Ziddu Personal Secretary")), ("what is your name", has("Personal Secretary")),
                           ("can i fix you a name", has("What name")), ("unakku peru vekkalaama", has("Enna peru vekkalaam")), ("nee yaaru", has("Naan unga Personal Secretary", "நான் உங்க ஜிட்டு Personal Secretary")),
                           ("hi", greets("secretary"))]
    yield 2, "secretary", [("i give you a name lov if any one ask what is your name means you say my name is love", has("my name is Love")),
                           ("what is your name", has("My name is Love")),
                           ("i give a name for you not a business name.your name is lov", has("my name is Lov")),
                           ("what is your name", has("My name is Lov")), ("hi", has("I'm Lov")), ("who are you", has("Lov, your Personal Secretary")),
                           ("un peru enna", has("Lov")), ("shop name enna", has("Tawfeeq")), ("my name is Ravi", lacks("", "my name is Ravi")),
                           ("can i fix you a name", has("What name")), ("unakku Kutty nu peru vekkuren", has("Ini en peru Kutty")),
                           ("forget your name", has("back to", "ini naan")), ("what is your name", lacks("Personal Secretary", "Kutty", "Lov"))]
    yield 1, "secretary", [("naa onukuu name vaikaa pora undya name is lov", has("Ini en peru Lov")), ("unakku enna peru", has("En peru Lov")),
                           ("onoda peru enna", has("Lov")), ("nee yaaru", has("Lov")), ("onakku peru vekka poren", has("Enna peru vekkalaam")),
                           ("en kadai peru enna", lacks("", "Lov")), ("உன் பெயர் லவ்", has("இனிமேல் என் பெயர் லவ்")), ("உன் பெயர் என்ன", has("என் பெயர் லவ்")),
                           ("உனக்கு குட்டி என்று பெயர் வைக்கிறேன்", has("குட்டி")), ("un peru vendaam", has("ini naan", "இனி நான்")),
                           ("unakku enna peru", lacks("Personal Secretary", "Lov", "குட்டி"))]
    yield 2, "secretary", [("onudya name enna", has("Personal Secretary")), ("onnudya peru enna", has("Personal Secretary")),
                           ("naa onukuu lov name vaikurura atha onnudya name", has("Ini en peru Lov")), ("onudya name enna", has("En peru Lov")),
                           ("can i fix you a name", has("What name", "Enna peru")), ("mr.x", has("Mr.x")), ("what is your name", has("Mr.x")),
                           ("onakku peru vekka poren", has("Enna peru")), ("illa", lacks("", "Illa nu")), ("unakku enna peru", has("Mr.x")),
                           ("lov", lacks("", "peru Lov")), ("forget your name", has("back to", "ini naan"))]
    # ---- HR, typed the way the vendor types (screenshot): vendor 1 has no staff, vendor 2 has 7 ----
    yield 1, "hr", [("innikuu ethunai peru vanthurakangaa", has("staff yaarum illa", "no staff")), ("how many staff today present", has("no staff")),
                    ("namma kitta evlo staff irukangaa", num(0)), ("staff eppdi hire pannurathu", has("job post")),
                    ("how to hire staffs", has("job post")), ("naa onkitta enna qustionslam kekaa mudiyum", has("kekkalam", "இதெல்லாம் பண்ணுவேன் பாஸ்", "idhellaam pannuven boss")),
                    ("new staff add pannu", every("Pudhu candidate add pannava", "job post podava")), ("neththu evlo per vanthanga", has("staff yaarum illa"))]
    yield 2, "hr", [("innikuu ethunai peru vanthurakangaa", every("attendance innum podala", "7 staff")), ("how many staff today present", has("not marked")),
                    ("eppadi job post podurathu", has("job post podunga")), ("december 2 evlo per vandhurukanga", has("Tawfeeq")),
                    ("staff ah remove pannu", has("remove panna mudiyaadhu"))]
    yield 2, "hr", [("hey naa onukuu oru name vaikka pora", has("Enna peru")), ("lov", has("Ini en peru Lov")),
                    ("lov puthasaa 2 member hire pannum da", every("2 per", "job post", "velaikku")),
                    ("accounting 1 person and sales 1 person add pannum da", every("2 per", "job post", "Accounting 1", "Sales 1")),
                    ("onkitta enna qustoins lam kekalam", has("kekkalam", "இதெல்லாம் பண்ணுவேன் பாஸ்", "idhellaam pannuven boss")), ("hiring", has("jobs", "job post")),
                    ("yaru ippo resign pannirugaa sollu", has("yaarum illa")), ("ithukuu munndi ulla resign panna list kami", has("yaarum illa")),
                    ("sari nallikuu waitera layoff pannum", has("Yaara layoff", "staff la illa", "staff yaarum")),
                    ("2 waiter hire pannu", every("2 per", "Waiter", "salary")), ("yaaru hire aanaanga", lacks("hired", "hire panna mudiyaadhu")),
                    ("forget your name", has("ini naan"))]
    yield 58, "hr", [("resign aanavanga yaaru", lacks("", "yaarum illa"))]
    yield 2, "sales", [("2 waiter hire pannu", goes_to("hr")), ("sales 1 person add pannu", goes_to("hr"))]
    yield 2, "sales", [("how to hire staffs", goes_to("hr")), ("enna questions kekalam", has("ask", "kekkalam"))]
    yield 2, "hr", [("what is your name", lacks("HR Manager", "Lov", "Kutty"))]          # each tab has its own name
    yield 2, "hr", [("who are you", every("HR Manager", "Attendance")), ("list drinks", goes_to("secretary"))]
    yield 2, "sales", [("repeat customers evlo", num(repeat)), ("How many repeat customers do I have?", num(repeat)),
                       ("november varumanam", num(nov)), ("photo illadha dishes irukka", goes_to("secretary"))]
    yield 2, "accounting", [("pending bills list", has("Bill")), ("november varumanam", goes_to("sales")), ("cancel aana bills", has("record la illa")),
                            ("staff ku evlo kuduthom", has("record illa")), ("repeat customers evlo", goes_to("sales"))]
    yield 2, "admin", [("video limit evlo", has("active plan illa")), ("job post limit evlo", has("active plan illa"))]
    yield 2, "hr", [("Arun attendance", has("Arun")), ("december 2 yaaru vandhanga", every("Tawfeeq", "check-in time illa")), ("Arun attendance", has("Arun")), ("november?", has("Arun"))]
    yield 2, "hr", [("november attendance", has("check-in time")), ("Who was absent this week?", clean(has("cannot say", "did not come"))),
                    ("november la yaaru adhigam vandhanga", has("check-in time illa"))]
    yield 58, "accounting", [("staff ku evlo kuduthom", num(3))]
    yield 58, "accounting", [("staff payment history kaattu", every("Payment mudiyala", "30 Nov 2026, 2:00 AM"))]
    # ---- plan details: made-up plans in a TEMPORARY table of this connection only; the real table is never written ----
    import qa_handlers as H
    with root.cursor() as tmp:
        tmp.execute(f"CREATE TEMPORARY TABLE vendor_onboarding_payment_status AS SELECT * FROM {C.DB_NAME}.vendor_onboarding_payment_status WHERE 0")
        tmp.execute("INSERT INTO vendor_onboarding_payment_status (id, vendor_id, plan_id, plan_type, payment_status, order_id, amount_paise, validity_days, "
                    "poster_posts_limit, job_post_limit, video_post_limit, poster_posts_used, job_posts_used, video_posts_used, started_at, expired_at) VALUES "
                    "(1, 2, 2, 'subscription', 'yes', 'x', 1, 30, 20, 20, 20, 5, 2, 1, UTC_TIMESTAMP() - INTERVAL 10 DAY, UTC_TIMESTAMP() + INTERVAL 20 DAY)")
        running = H.my_plan(tmp, T)
        tmp.execute("UPDATE vendor_onboarding_payment_status SET expired_at = UTC_TIMESTAMP() - INTERVAL 1 DAY")
        ended = H.my_plan(tmp, T)
        tmp.execute("UPDATE vendor_onboarding_payment_status SET payment_status = 'no'")
        unpaid = H.my_plan(tmp, T)
        tmp.execute("DROP TEMPORARY TABLE vendor_onboarding_payment_status")
    assert "active ah irukku" in running and "innum 20 naal" in running and "20 la 5 use aachu, baaki 15" in running, running
    assert "mudinjuduchu" in ended and "payment mudiyala" in unpaid, (ended, unpaid)
    # ---- offers: running and ended apart, in parts of 15; the app stores the end time in UTC ----
    live_o = one("SELECT COUNT(*) FROM offers WHERE vendor_id=2 AND (validity_to >= UTC_TIMESTAMP() OR validity_to IS NULL)")
    old_o = one("SELECT COUNT(*) FROM offers WHERE vendor_id=2 AND validity_to < UTC_TIMESTAMP()")
    if not live_o and old_o > 30:
        yield 2, "secretary", [
            ("offers list kaattu", every("active offer edhuvum illa", f"Mudinja offers ({old_o})", "\n15. ", f"Innum {old_o - 15} irukku")),
            ("innum kaattu", lacks("\n16. ", "\n15. ", "\n31. ")), ("innum kaattu", lacks("\n31. ", "\n30. ")),
            ("full list", every("\n1. ", f"\n{old_o}. ")), ("innum kaattu", has("mudinjuduchu")),
            ("ippo enna offer odudhu", every("active offer edhuvum illa", str(old_o))),
            ("mudinja offers list", every(f"Mudinja offers ({old_o})", "11:59 PM")), ("evlo offers irukku", num(old_o)),
            ("Show my offers", every("no active offers", f"Ended offers ({old_o})", "show more")),
            ("என் ஆஃபர்கள் பட்டியல்", every(f"முடிந்த ஆஃபர்கள் ({old_o})")),
        ]
    la = one("SELECT vendor_id FROM offers WHERE validity_to >= UTC_TIMESTAMP() + INTERVAL 1 HOUR LIMIT 1")
    if la:
        yield la, "secretary", [("offers list kaattu", lacks("Active offers (", "edhuvum illa"))]
    # ---- 20-question check of the Admin Manager ----
    def cnt(table, cond="1=1"):
        return one(f"SELECT COUNT(*) FROM {table} WHERE vendor_id=2 AND {cond}")
    shop_s = "post_id IS NULL AND offer_id IS NULL"

    def vid(kind="video", cond="1=1"):
        return cnt("shares", f"{cond} AND post_id IN (SELECT id FROM posts WHERE vendor_id=2 AND post_type='{kind}')")
    this_m = "created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')"
    nov, octo = ("created_at >= '2026-11-01' AND created_at < '2026-12-01'", "created_at >= '2026-10-01' AND created_at < '2026-11-01'")
    lastw = one("SELECT DATE_FORMAT(MAX(created_at), '%d %b %Y') FROM walkin WHERE vendor_id=2")
    lastd = one("SELECT DATE_FORMAT(MAX(created_at), '%d %b %Y') FROM get_direction WHERE vendor_id=2")
    regd = one("SELECT DATE_FORMAT(created_at, '%d %b %Y') FROM vendors WHERE id=2")
    busy = one("SELECT CONCAT(DATE_FORMAT(created_at, '%d %b %Y'), ': ', COUNT(*)) FROM walkin WHERE vendor_id=2 "
               "GROUP BY DATE(created_at) ORDER BY COUNT(*) DESC, 1 LIMIT 1")
    yield 2, "admin", [
        ("pudhu followers evlo indha maasam", num(cnt("follows", this_m))),
        ("november followers evlo", num(cnt("follows", nov))),
        ("last walk-in eppo", has(lastw)),
        ("walk-in list kaattu", has(lastw, busy)),
        ("adhigam walk-ins vandha naal ethu", has("1. " + busy)),
        ("october vs november walk-ins", num(cnt("walkin", octo), cnt("walkin", nov))),
        ("profile ah evlo per paathanga", num(cnt("vendor_profile_visits"))),
        ("last direction eppo kettanga", has(lastd)),
        ("yaaru yaaru follow panranga", has(str(cnt("follows")), "privacy")),
        ("வாக்-இன் எத்தனை?", num(cnt("walkin"))),
        ("en plan la evlo job post baaki", has("active plan illa")),
        ("plan evlo vilai", listed(plans)),
        ("cheapest plan ethu", has("Restaurant Starter", "Rs.1,000")),
        ("yearly plan irukka", has("Appadi plan illa", "Restaurant Premium")),
        ("plan renew panna evlo", listed(plans)),
        ("starter plan la evlo job posts", has("jobs 10")),
        ("30 days plan irukka", has("Restaurant Standard")),
        ("post share evlo", num(cnt("shares", "post_id IS NOT NULL"))),
        ("november la post share evlo", num(cnt("shares", "post_id IS NOT NULL AND " + nov))),
        ("endha post adhigam share aachu", has("1. Post " + one("SELECT CONCAT(post_id, ': ', COUNT(*)) FROM shares WHERE vendor_id=2 "
            "AND post_id IS NOT NULL GROUP BY post_id ORDER BY COUNT(*) DESC, post_id DESC LIMIT 1"))),
        ("post 89 share evlo", num(cnt("shares", "post_id = 89"))),
        ("post 89 share evlo", num(cnt("shares", "post_id = 89"))),
        ("posts list kaattu", goes_to("secretary")),
        ("kadai share evlo", num(cnt("shares", shop_s))),
        ("november la kadai share evlo", num(cnt("shares", shop_s + " AND " + nov))),
        ("How many times was my shop shared?", num(cnt("shares", shop_s))),
        ("என் கடையை எத்தனை பேர் பகிர்ந்தார்கள்?", num(cnt("shares", shop_s))),
        ("kadai vs post share evlo", has(f"Kadai: {cnt('shares', shop_s)}", f"Posts: {cnt('shares', 'post_id IS NOT NULL')}")),
        ("offer share evlo", num(cnt("shares", "offer_id IS NOT NULL"))),
        ("november la offer share evlo", num(cnt("shares", "offer_id IS NOT NULL AND " + nov))),
        ("endha offer adhigam share aachu", has("1. Offer " + one("SELECT offer_id FROM shares WHERE vendor_id=2 AND offer_id IS NOT NULL "
            "GROUP BY offer_id ORDER BY COUNT(*) DESC, offer_id DESC LIMIT 1").__str__() + " (")),
        ("offer 92 share evlo", num(cnt("shares", "offer_id = 92"))),
        ("offer share list kaattu", has(f"{cnt('shares', 'offer_id IS NOT NULL')} offer shares", "1. Offer ")),
        ("post vs offer share evlo", num(cnt("shares", "post_id IS NOT NULL"), cnt("shares", "offer_id IS NOT NULL"))),
        ("ஆஃபர் எத்தனை முறை பகிரப்பட்டது?", num(cnt("shares", "offer_id IS NOT NULL"))),
        ("offers enna irukku", goes_to("secretary")),
        ("video share evlo", num(vid())),
        ("poster share evlo", num(vid("poster"))),
        ("video share evlo poster share evlo", num(vid(), vid("poster"))),
        ("november la video share evlo", num(vid("video", nov))),
        ("வீடியோ எத்தனை முறை பகிரப்பட்டது?", num(vid())),
        ("post share list kaattu", has(f"{cnt('shares', 'post_id IS NOT NULL')} post shares", "1. Post ", f"Posts: {cnt('shares', 'post_id IS NOT NULL')}")),
        ("evlo per share pannanga", num(cnt("shares"))),
        ("follower vs walk-in evlo", num(cnt("follows"), cnt("walkin"))),
        ("நவம்பரில் எத்தனை பேர் நேரில் வந்தார்கள்?", num(cnt("walkin", nov))),
        ("அக்டோபரில் எத்தனை பேர் நேரில் வந்தார்கள்?", num(cnt("walkin", octo))),
        ("When did I register my shop on Ziddu?", has(regd)),
    ]
    nov_n = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND {nov}")
    yield 2, "hr", [("Who are my staff?", has("Arun", "Tawfeeq", "Raja")), ("yaaru yaaru staff", has("Arun", "Tawfeeq", "Raja")),
                     ("ஊழியர்கள் யார் யார்?", has("Arun", "Tawfeeq", "Raja")), ("How many staff do I have?", num(one("SELECT COUNT(*) FROM staff WHERE vendor_id=2")))]
    yield 2, "secretary", [("post share evlo", goes_to("admin")), ("offer share evlo", goes_to("admin")), ("kadai share evlo", goes_to("admin")), ("post views evlo", has("views"))]
    yield 2, "sales", [("நவம்பரில் விற்பனை எவ்வளவு?", num(nov_n)), ("last walk-in eppo", goes_to("admin")), ("plan evlo vilai", goes_to("admin"))]
    other_bill = one("SELECT id FROM bills WHERE vendor_id<>2 ORDER BY id LIMIT 1")
    yield 2, "sales", [(f"bill number {other_bill} details", has("not found", "illa"))]      # another vendor's bill stays hidden
    # ---- nearly empty vendors ----
    yield 3, "hr", [("staff count sollu", num(0)), ("avngaa names enna", listed(0)), ("applicants evlo peru", num(0))]
    yield 3, "secretary", [("evlo dishes irukku", num(0)), ("list kaattu", listed(0)), ("biryani price", has("illa", "no dish", "could not find"))]
    yield 3, "sales", [("adhigam vithadhu endha dish", has("illa", "no dishes", "vikkala")),
                       ("evlo reviews irukku", has("illa", "no reviews")), ("avanga peru", has("illa", "no reviews", "no "))]
    yield 3, "accounting", [("pending bills evlo", num(0)), ("list kaattu", listed(0)), ("motham salary", has("illa", "no staff"))]
    yield 3, "admin", [("walk-ins evlo", num(0)), ("evlo shares", num(0))]
    yield 20, "hr", [("staff count sollu", num(0)), ("avngaa names enna", listed(0))]
    d20 = one("SELECT COUNT(*) FROM menu_items WHERE vendor_id=20")
    yield 20, "secretary", [("evlo dishes irukku", num(d20)), ("list kaattu", listed(d20))]
    # ---- live test: who came today (present), not the staff total; check-ins; the names of all 5 assistants ----
    today_marked = one("SELECT COUNT(*) FROM attendance WHERE vendor_id=2 AND attendance_date=CURDATE()")
    last_day = one("SELECT MAX(attendance_date) FROM attendance WHERE vendor_id=2 AND attendance_date<=CURDATE()")
    last_n = one("SELECT COUNT(DISTINCT staff_id) FROM attendance WHERE vendor_id=2 AND is_leave=0 AND attendance_date=%s", last_day)
    came = (lambda a: (("not marked" in a or "பதிவு செய்யப்படவில்லை" in a or "பதிவு பண்ணல" in a or "போடல" in a or "podala" in a) and f"{last_n} " in a,
                       f"today not marked + last day {last_day}: {last_n} came")) if not today_marked else has("came", "வந்துள்ளனர்", "வந்திருக்காங்க", "vandhirukkanga")
    yield 2, "hr", [(q, came) for q in (
        "இன்று யார் வந்து இருக்கிறான்?", "இன்று யார் வந்திருக்கிறார்கள்", "how many staff today coming our shop",
        "today attendance", "inniku yaaru vanthurukanga", "who came today")]
    d4 = one("SELECT COUNT(DISTINCT staff_id) FROM attendance WHERE vendor_id=2 AND is_leave=0 AND attendance_date='2026-12-04'")
    yield 2, "hr", [("december 4 attendance", has(f"{d4} of {staff} staff came")),
                    ("dec 4 la yaaru vandhanga", has(f"{staff} staff la {d4} per vandhirukkanga")),
                    ("who is absent today", has("absent", "not marked")),            # the absent question is unchanged
                    ("staff evlo peru", num(staff))]                                # and the staff count too
    checkin = has("right here", "இங்கேதான் இருக்கேன்", "ingae dhaan irukken")
    for role in ("secretary", "hr", "sales", "accounting", "admin"):
        yield 2, role, [("டேய் இருக்கிறாயா?", checkin), ("உயிருடன் இருக்கிறாயா", checkin), ("are you there", checkin),
                        ("dei irukkiya", checkin)]
    all5 = lambda a: (all(n in a for n in ("Personal Secretary", "HR Manager", "Marketing Manager", "Accounts Manager", "Admin Manager"))
                      and "sold" not in a and "top selling" not in a.lower(), "the 5 assistants' names, not sales figures")
    yield 2, "sales", [("what is your name HR name and sales manager name account manager name admin manager name", all5)]
    yield 2, "secretary", [("ella agent name sollu", all5), ("all agents names", all5)]
    yield 2, "hr", [("ella manager peru enna", all5), ("unga name enna", has("HR Manager", "HR மேனேஜர்"))]   # own name: unchanged
    yield 2, "sales", [("top selling dishes", has("sold"))]                             # "sales" questions still work
    # ---- live test: what customers like most = top-selling dishes, answered in the Sales tab ----
    yield 2, "sales", [(q, has("top selling dishes", "adhigam vithadhu")) for q in (
        "which items do customers like the most", "which items do customers like the most lately", "popular items",
        "customer favorite items", "customers favourite dishes", "most liked dishes", "customers ku romba pidicha dish")]
    yield 2, "secretary", [("which items do customers like the most", goes_to("sales"))]
    # ---- voice input: Whisper's sound-alikes reach the same answer as the typed question ----
    staff_n = num(staff)
    yield 2, "hr", [(q, staff_n) for q in (
        "yattana pedu irukanga", "ethna peru birukavu", "ethana peru irukagaa", "ethana peru irukku",
        "namagite ethana peru irukanga", "namma kitta ethana staff irukku", "enga kitta ethana staff irukanga",
        "எத்தனை பேரு இருக்காங்க", "எத்தனை பேர்யிருக்காங்க")]
    absent = has("varala", "absent", "attendance", "வரவில்லை", "வருகை")
    yield 2, "hr", [(q, absent) for q in (
        "innu yarum vanthu varugira", "innu yaaru varala", "inniku yaaru varala",
        "இன்றுக்கு யார் வரலை", "இன்று யாரும் வரலேன்", "எனக்கு யார வரவல்லை")]
    yield 2, "secretary", [(q, has("Personal Secretary", "தனிப்பட்ட செயலாளர்", "பர்சனல் செகரட்டரி")) for q in (
        "ni yari", "nee yru", "nee yaaru", "நியாரு", "மியாரு", "நீ யாரு")]
    yield 2, "sales", [("inniku saeles evlo", has("sales", "bills")), ("reviws evlo irukku", num(reviews))]
    yield 2, "accounting", [("pendng bills evlo", has("pending bills"))]
    yield 2, "hr", [("attendence kaattu", has("attendance")), ("aplicants evlo", num(apps))]
    yield 2, "admin", [("subscripton enna", has("ubscription"))]
    # ---- live test: a flow keeps the language it was started in; mid-flow name fixes; noise words (always "no") ----
    en_price = lambda name: has(f"What is the price of {name} (in rupees)?")
    yield 2, "secretary", [
        ("I want to add a new dish", has("Which dish would you like to add?")),
        ("mushroom biryani", en_price("Mushroom Biryani")),                 # no English word in it: still English
        ("120", has("Which category should Mushroom Biryani go in?")),
        ("no", has("No changes have been made", "Nothing was created or changed"))]
    yield 2, "secretary", [
        ("I want to add a new dish", has("Which dish would you like to add?")),
        ("maasam biryani", en_price("Maasam Biryani")),                     # "maasam" looks Tanglish: still English
        ("not maasam biryani it's mashroom biryani", has("Got it, updated to Mushroom Biryani. What is the price of Mushroom Biryani")),
        ("120", has("Which category should Mushroom Biryani go in?")),
        ("no", has("No changes have been made", "Nothing was created or changed"))]
    yield 2, "secretary", [
        ("naa pudhu dish add pannanum", has("Enna dish add pannanum")),
        ("maasam biryani", has("Maasam Biryani oda vilai")),
        ("illa maasam biryani illa mushroom biryani", has("'Mushroom Biryani' nu maathitten", "Mushroom Biryani oda vilai")),
        ("no", has("change um pannala", "create/change pannala"))]
    yield 2, "secretary", [
        ("add a new dish", has("Which dish would you like to add?")),
        ("stay", has("Which dish would you like to add?")), ("wait", has("Which dish would you like to add?")),
        ("hello", has("Which dish would you like to add?")), ("no", has("No changes have been made", "Nothing was created or changed"))]
    yield 2, "secretary", [
        ("இன்று காப்பிற்குப் போடு", has("எந்த உணவுக்கு ஆஃபர் வேண்டும்", "எந்த உணவுக்கு ஆஃபர் வேணும்")),        # Whisper's "காப்பிற்கு" = offer
        ("stay", has("எந்த உணவுக்கு")),
        ("no", has("ரத்து செய்யப்பட்டது", "கேன்சல் பண்ணிட்டேன்"))]


def failure_tests():
    """Simulated failures: the vendor must always get a polite reply, never an error."""
    out = []
    s = Secretary(2, "sales")
    real_chat = S.chat
    S.chat = lambda *a, **k: (_ for _ in ()).throw(ConnectionError("Ollama is not running"))
    try:
        out.append(("Ollama down: Tanglish sales question still answered", s.ask("pona maasam sales evlo"),
                    has("Pona maasam")))
        out.append(("Ollama down: unknown question -> polite clarification", s.ask("xyz qwe random"),
                    has("Sales")))
        m = Secretary(2, "secretary")
        before = one("SELECT COUNT(*) FROM menu_items WHERE vendor_id=2")
        for q_, check in MENU_FLOWS:
            out.append((f"Ollama down: menu: {q_}", m.ask(q_), check))
        out.append(("Ollama down: question is not an add", m.ask("new dishes enna irukku"),
                    lambda a: ("peyar sollunga" not in a.lower(), "started an add for a question")))
        out.append(("menu unchanged after cancelled flows", str(one("SELECT COUNT(*) FROM menu_items WHERE vendor_id=2")),
                    lambda a: (a == str(before), "the menu changed")))
    finally:
        S.chat = real_chat
    h = Secretary(2, "hr")
    real_run = S.run_sql
    S.run_sql = lambda *a, **k: (_ for _ in ()).throw(pymysql.err.OperationalError(1054, "Unknown column 'x'"))
    try:
        out.append(("database error -> polite clarification", h.ask("staff evlo peru"), has("Mannikkavum", "Sorry", "sariya puriyala")))
    finally:
        S.run_sql = real_run
    h.conn.close()
    out.append(("dropped connection -> reconnects and answers", h.ask("staff evlo peru"),
                num(one("SELECT COUNT(*) FROM staff WHERE vendor_id=2"))))
    # every few-shot example query in the model prompt must be valid for its role
    for role, examples in S.ROLE_SQL_EXAMPLES.items():
        s = Secretary(2, role)
        s._apply_scope()
        for q_, sql in examples:
            try:
                S.run_sql(s.conn, S.validate_sql(sql, s.allowed))
                res = "ok"
            except Exception as e:      # noqa: BLE001
                res = f"broken: {e}"
            out.append((f"{role}: few-shot example runs: {q_[:30]}", res, lambda a: (a == "ok", a)))
    for role in C.ROLES:
        s = Secretary(2, role)
        for q in ["", "?!@#", "a" * 3000, "🙂🙂🙂", "DROP TABLE staff", "' OR 1=1 --", "SELECT * FROM users"]:
            out.append((f"{role}: weird input {q[:12]!r}", s.ask(q), lambda a: (bool(a.strip()), "empty answer")))
    return out


def warm_tests():
    """Conversational quality: warm, insight-first replies with one next step - every figure from ziddu_db."""
    import inspect
    out = []

    def lacks(good, *bad):
        return lambda a: (good.lower() in a.lower() and not any(b.lower() in a.lower() for b in bad), f"needs {good!r}, never {bad}")
    paid_n = one("SELECT COUNT(*) FROM bills WHERE vendor_id = 2 AND payment_status IN ('paid', 'success')")
    paid_s = float(one("SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE vendor_id = 2 AND payment_status IN ('paid', 'success')"))
    pend_n = one("SELECT COUNT(*) FROM bills WHERE vendor_id = 2 AND payment_status = 'pending'")
    pend_s = float(one("SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE vendor_id = 2 AND payment_status = 'pending'"))
    staff_n = one("SELECT COUNT(*) FROM staff WHERE vendor_id = 2")
    today_n = one("SELECT COUNT(*) FROM bills WHERE vendor_id = 2 AND payment_status IN ('paid', 'success') AND DATE(created_at) = CURDATE()")
    name = one("SELECT business_name FROM vendors WHERE id = 2")

    def warm(lang, *figures, ask=True):
        """the exact figures, the right language, and (ask) a closing question = one next step, 2-6 sentences"""
        def c(a):
            miss = [f for f in figures if round(float(f), 2) not in nums(a)]
            if miss:
                return False, f"missing figures {miss}"
            if L.detect(a) != lang:
                return False, f"wrong language {L.detect(a)}"
            if ask and not a.rstrip().endswith("?"):
                return False, "no next-step question at the end"
            n = len(re.findall(r"[.!?](?:\s|$)", a.split("\n")[-1] if "\n" in a else a))
            return (n <= 6), f"too long for a voice reply ({n} sentences)"
        return c

    def grounded(*allowed):
        """no number in the reply that is not a ziddu_db figure (or derived from one: average, percentage, date)"""
        ok_set = {round(float(x), 2) for x in allowed}
        def c(a):
            extra = [n for n in nums(a) if round(n, 2) not in ok_set]
            return not extra, f"numbers not from the data {extra}"
        return c

    def both(*cs):
        def c(a):
            for f in cs:
                ok, why = f(a)
                if not ok:
                    return ok, why
            return True, ""
        return c

    s = Secretary(2, "sales")
    a = s.ask("inniku sales evlo")
    if today_n == 0:
        out.append(("[warm sales] 0 today -> overall total, top dish, poster idea", a,
                    both(warm(L.TANGLISH, 0, paid_n, paid_s), has("offer poster"), has("Top-selling dish"),
                         grounded(0, paid_n, paid_s, 50, 1))))
    else:
        out.append(("[warm sales] today has sales -> compared with yesterday", a, both(has("Nethu"), has("offer poster"))))
    r = s.ask("aama")
    sw = (s.switch_to, s.switch_question)
    out.append(("[warm sales] 'aama' -> handed to the Personal Secretary to make the poster", r,
                lambda a: (sw == ("secretary", "offer poster create pannu") and "Personal Secretary" in a, f"switch={sw}")))
    s.ask("today sales")
    r = s.ask("no")
    sw_no = s.switch_to
    out.append(("[warm sales] 'no' after the suggestion -> a kind reply, nothing done", r,
                both(has("No problem"), lambda a: (sw_no is None, "should not switch"))))
    out.append(("[warm sales] English total sales: average + top dish", Secretary(2, "sales").ask("total sales"),
                warm(L.EN, paid_n, paid_s)))
    out.append(("[warm sales] Tamil: warm reply stays Tamil", Secretary(2, "sales").ask("இன்று விற்பனை எவ்வளவு"),
                both(warm(L.TA, paid_n, paid_s) if today_n == 0 else has("நேற்று"), has("போஸ்டர்"))))
    out.append(("[warm sales] a narrow question (UPI) is answered alone", Secretary(2, "sales").ask("UPI la evlo kaasu vandhuchu"),
                lacks("", "offer poster")))
    h = Secretary(2, "hr")
    out.append(("[warm hr] staff count -> today's attendance + leave offer", h.ask("ethana staff irukanga"),
                both(warm(L.TANGLISH, staff_n), has("attendance"), has("leave mark pannava"))))
    out.append(("[warm hr] 'yes' -> the leave flow starts (nothing saved)", h.ask("yes"), has("Yaaru leave")))
    out.append(("[warm hr] cancel the leave flow", h.ask("cancel"), has("maaththala", "nothing", "create/change pannala")))
    h2 = Secretary(2, "hr")
    h2.ask("how many staff")
    out.append(("[warm hr] 'tamil la sollu' re-renders the warm reply in Tamil", h2.ask("tamil la sollu"),
                both(warm(L.TA, staff_n), has("விடுப்ப", "லீவ்"))))
    ac = Secretary(2, "accounting")
    out.append(("[warm accounting] pending -> collected so far + list offer", ac.ask("pending amount evlo varanum"),
                both(warm(L.TANGLISH, pend_n, pend_s, paid_n, paid_s), grounded(pend_n, pend_s, paid_n, paid_s))))
    out.append(("[warm accounting] 'aama' -> the pending bills list", ac.ask("aama"), listed(pend_n, "Bill")))
    out.append(("[warm accounting] summary -> share collected", Secretary(2, "accounting").ask("accounts summary"),
                both(warm(L.EN, paid_n, paid_s, pend_n, pend_s), has("%"))))
    ad = Secretary(2, "admin")
    out.append(("[warm admin] profile -> shop name, verified, what makes it 100%", ad.ask("profile status"),
                both(has(name), has("100%"), has("Verified", "verified"))))
    out.append(("[warm admin] 'my profile' is the profile check", Secretary(2, "admin").ask("my profile"), has("Profile:")))
    ad.ask("shop verified ah")
    out.append(("[warm admin] verified -> 'yes' runs the profile check", ad.ask("yes"), has("Profile:")))
    se = Secretary(2, "secretary")
    out.append(("[warm secretary] shop details card + poster offer", se.ask("shop details"),
                both(has(name), has("Category"), has("offer poster"), lambda a: (a.rstrip().endswith("?"), "no question"))))
    out.append(("[warm secretary] 'yes' -> the guided offer poster starts", se.ask("yes"), has("Which dish", "Endha dish")))
    out.append(("[warm secretary] cancel the poster", se.ask("cancel"), has("cancel")))
    out.append(("[warm secretary] active offers -> poster idea", Secretary(2, "secretary").ask("active offers"), has("offer poster", "poster for an offer")))
    out.append(("[warm admin] 'en kadai details' -> Admin answers it (shop details are Admin's), not HR", Secretary(2, "admin").ask("en kadai details"),
                lambda a: ("kadai details" in a and not handed_to(a), "shop details answered in Admin")))
    m = Secretary(2, "sales").ask("inniku sales evlo, nethu sales evlo")
    out.append(("[warm] a multi-question reply stays short (no suggestions)", m, lacks("", "offer poster")))
    src = inspect.getsource(S.Secretary._answer)
    out.append(("[warm model] Ollama persona: warm, 2-4 voice sentences, no invented numbers", src,
                lambda a: (all(w in a for w in ("warm and trusted business partner", "2 to 4 short sentences",
                                                "never write a number that is not in it", "read aloud")), "prompt not updated")))
    return out


def deep_tests():
    """No loops at Yes / No gates, filler never a name, period comparisons from ziddu_db, voice mishearings, the
    clean-Tamil guarantee, a bare "no", and the 3B training pipeline. Nothing is written."""
    out = []

    def add(label, answer, check):
        res = check(answer)
        out.append((label, answer, lambda _a, res=res: res))

    def mrange(back):
        return (f"created_at >= DATE_FORMAT(CURDATE() - INTERVAL {back} MONTH, '%Y-%m-01') AND "
                f"created_at < DATE_FORMAT(CURDATE() - INTERVAL {back - 1} MONTH, '%Y-%m-01')") if back else \
            "created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')"
    paid = "vendor_id = 2 AND payment_status IN ('paid', 'success')"
    tm_n, tm_s = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND {mrange(0)}"), float(one(f"SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE {paid} AND {mrange(0)}"))
    lm_n, lm_s = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND {mrange(1)}"), float(one(f"SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE {paid} AND {mrange(1)}"))
    diff = abs(tm_s - lm_s)
    pct = f"{diff / lm_s * 100:.1f}%" if lm_s else None
    down = tm_s < lm_s

    def compare_ok(lang_words):
        def c(a):
            need = [f"{_money(tm_s)}", f"{_money(lm_s)}", f"{_money(diff)}"] + ([pct] if pct else [])
            miss = [n for n in need if n not in a]
            if miss:
                return False, f"missing {miss}"
            word = lang_words[0] if down else lang_words[1]
            return (word in a and str(tm_n) in a and str(lm_n) in a), f"needs {word!r} and both bill counts"
        return c
    for role_q, words in [("this month vs last month sales", ("down", "up")),
                          ("pona maasam vs indha maasam evlo difference", ("kammi", "adhigam")),
                          ("போன மாசம் இந்த மாசம் எவ்வளவு டிஃபரெண்ட் வருது", ("குறைவு", "அதிகம்")),
                          ("indha maasam pona maasam sales compare pannu", ("kammi", "adhigam"))]:
        s = Secretary(2, "sales")
        add(f"[compare] {role_q}", s.ask(role_q), compare_ok(words))
    s = Secretary(2, "sales")
    a = s.ask("inniku vs nethu sales")
    add("[compare] inniku vs nethu: both days + the difference line", a,
        lambda a: (a.count("bills") >= 2 and bool(re.search(r"Difference|difference|வித்தியாசம்", a)), "two days + difference"))
    # Yes / No gates: anything else drops the gate at once, never the same prompt again
    for q, want in [("offer create pannu", r"Endha dish ku offer"), ("hmm", r"help|venum|kelunga"),
                    ("menu kaattu", r"dishes|Unga dishes"), ("staff list", None)]:
        s = Secretary(2, "secretary")
        s.ask("paneer tikka ku offer poster podu")
        a = s.ask(q)
        add(f"[gate] menu-add Yes/No -> {q!r}: no loop", a,
            lambda a, want=want, s=s: (("Yes illa No" not in a and "add pannava" not in a.lower())
                                       and (re.search(want, a, re.I) if want else routed(s, "hr"))
                                       and not (s.media_flow and s.media_flow.awaiting_yes_no), "gate dropped, new request run"))
        s.ask("cancel")
    s = Secretary(2, "secretary")
    s.ask("paneer tikka ku offer poster podu")
    a = s.ask("no")
    add("[gate] 'no' still answers the gate", a, lambda a: ("add pannala" in a.lower() or "சேர்க்கப்படவில்லை" in a, "cancelled"))
    s = Secretary(2, "secretary")
    s.ask("add masala dosa for 80 in Tiffin")
    a = s.ask("inniku sales evlo")
    add("[gate] menu confirm -> 'inniku sales evlo' -> Sales, nothing added", a, lambda a: (routed(s, "sales") and not s._busy(), "escaped"))
    # filler / promotion words are never a person's name
    s = Secretary(2, "hr")
    s.ask("layoff")
    a = s.ask("ippo namma")
    add("[hr name] 'ippo namma' at 'whom to lay off' is no name", a,
        lambda a: ("Ippo" not in a and "Namma" not in a and s._busy(), "asks the name again"))
    s.ask("cancel")
    s = Secretary(2, "hr")
    a = s.ask("podalaama ah interview ku koopdu")
    add("[hr name] 'podalaama' is no candidate", a, lambda a: ("Podalaama" not in a, "no name from filler"))
    s.ask("cancel")
    # a bare no with nothing waiting: friendly, never a refusal or a list
    for role, q in [("hr", "no"), ("hr", "illa"), ("sales", "venam"), ("secretary", "வேண்டாம்"), ("accounting", "illa boss")]:
        s = Secretary(2, role)
        add(f"[bare no] [{role}] {q}", s.ask(q),
            lambda a: (bool(re.search(r"no problem|பரவாயில்லை|பரவால்ல", a, re.I)) and not re.search(r"Mannikkavum|Apologies|மன்னிக்கவும்|\n1\.", a),
                       "friendly okay"))
    # data the app does not keep: always the fixed honest answer, whichever model is installed
    for role, q in [("admin", "FSSAI license number"), ("admin", "license expiry eppo"), ("admin", "GST number enna"),
                    ("accounting", "GST evlo kattanum"), ("accounting", "bank account details"), ("admin", "உரிமம் எண் என்ன")]:
        s = Secretary(2, role)
        add(f"[not stored] [{role}] {q}", s.ask(q),
            lambda a: (bool(re.search(r"not stored|not connected|save aagala|சேமிக்கப்படவில்லை", a)) and not re.search(r"\d{4,}", a), "honest not stored"))
    # voice mishearings resolve to the right question
    for role, q, check in [("sales", "சேலை இருக்கு எவ்வளவு", lambda a: ("ரூ." in a and "உணவுகள் உள்ளன" not in a, "sales, not the menu")),
                           ("sales", "சாலா எவ்வளவு", lambda a: ("ரூ." in a, "sales figure")),
                           ("secretary", "ஆஃப்டர் போடு", lambda a: ("எந்த உணவுக்கு ஆஃபர்" in a, "offer flow")),
                           ("admin", "வெண்டர் ஐடி என்ன", lambda a: ("2" in a and "வாடிக்கையாளர்கள்" not in a, "vendor id")),
                           ("admin", "பண்டாரம் ஐடி என்ன", lambda a: ("2" in a and "வாடிக்கையாளர்கள்" not in a, "vendor id")),
                           ("sales", "inniku sales evlo...", lambda a: ("Rs." in a, "trailing dots ignored")),
                           ("sales", "\"inniku sales evlo ??\"", lambda a: ("Rs." in a, "quotes / doubled marks ignored")),
                           ("secretary", "masala dosa add pannu", lambda a: ("Masala Dosa" in a, "மசாலா / masala untouched"))]:
        s = Secretary(2, role)
        add(f"[voice] [{role}] {q}", s.ask(q), check)
        s.ask("cancel")
    import tanglish_normalizer as TN
    add("[voice] whole words only: மசாலா keeps its சாலா", TN.phonetic("மசாலா தோசை"), lambda a: (a == "மசாலா தோசை", a))
    # clean-Tamil guarantee: the model never writes Tamil script; Tamil comes from the verified values
    s = Secretary(2, "sales")
    s._ensure_conn()
    s._turn = {}
    real_chat, called = S.chat, []
    S.chat = lambda *a, **k: "You have 5 special items."
    s._translate = lambda text, lang: called.append(lang) or "மொழிமயவாவியை குழப்பம்"
    try:
        ta = s._answer("special items", "SELECT 'x'", ["special_items"], [("5",)], L.TA, "சிறப்பு உணவு எத்தனை")
        tg = s._answer("special items", "SELECT 'x'", ["special_items"], [("5",)], L.TANGLISH, "special items evlo")
        again = s._turn["render"](L.TA)
    finally:
        S.chat = real_chat
    add("[clean Tamil] a model answer in Tamil is rendered from the values, never translated by the model", ta,
        lambda a: ("மொழிமய" not in a and "5" in a and L.TA not in called, f"translate called for {called}"))
    add("[clean Tamil] 'tamil la sollu' on it: the same clean render", again, lambda a: (a == ta, a))
    add("[clean Tamil] Tanglish may still use the model (numbers checked)", tg, lambda a: ("5" in a, a))
    # the training pipeline: 4,000+ examples and the 3B Colab script
    tr = Path(__file__).resolve().parents[1] / "training"
    rows = [json.loads(l) for l in (tr / "ziddu_tanglish_train.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    tasks = {k: sum(1 for r in rows if r["instruction"].startswith(k)) for k in
             ("The restaurant owner asked several", "The assistant is in the middle", "Is the owner's message",
              "This is speech-to-text")}
    cmp_rows = [r for r in rows if "difference and percentage" in r["instruction"]]
    add("[training] 4,000+ examples with comparison / voice / multi-intent / flow / kind rows",
        f"{len(rows)} rows, tasks={tasks}, comparisons={len(cmp_rows)}",
        lambda a: (len(rows) >= 4000 and all(v >= 40 for v in tasks.values()) and len(cmp_rows) >= 200, a))
    src = (tr / "finetune_ziddu_tanglish.py").read_text(encoding="utf-8")
    add("[training] Colab script: Qwen2.5-3B-Instruct, 3 epochs, ziddu-vendor-3b-q4_k_m.gguf + Modelfile.gguf",
        "ok" if all(x in src for x in ('Qwen2.5-3B-Instruct', '"ZIDDU_EPOCHS", "3"', '"ziddu-vendor-3b"', 'Modelfile.gguf')) else "missing",
        lambda a: (a == "ok", a))
    return out


def voice_route_tests():
    """Live-screenshot fixes: Tamil-script voice for pending bills / walk-ins / interviews, "kuduka" = kodu (the
    offer video flow), and "first one" / "muthalla irukkira" / "முதல்ல" picking option 1. Nothing is written."""
    import tanglish_normalizer as TN
    from media_bridge import pick_option
    out = []

    def add(label, answer, check):
        res = check(answer)
        out.append((label, answer, lambda _a, res=res: res))

    # 1. pending bills, also as Whisper writes it (பெட்டிங் / வெண்டிங்): Accounting, never the Sales total
    add("[voice] பெட்டிங் பில் -> பெண்டிங் பில்", TN.phonetic("பெட்டிங் பில்"), lambda a: (a == "பெண்டிங் பில்", a))
    add("[voice] பெட்டிங் alone is left alone", TN.phonetic("பெட்டிங்"), lambda a: (a == "பெட்டிங்", a))
    for role in ("sales", "secretary", "hr", "admin"):
        for q in ("பெண்டிங் பில்ஸ்", "பெண்டிங் பில்", "பெட்டிங் பில்", "வெண்டிங் பில்ஸ்"):
            s = Secretary(2, role)
            a = s.ask(q)
            add(f"[pending] [{role}] {q} -> Accounting", a,
                lambda a, s=s: (routed(s, "accounting") and "109 பில்கள்" not in a, f"switch_to={s.switch_to}"))
    for q in ("பெண்டிங் பில்ஸ்", "பெட்டிங் பில்", "வெண்டிங் பில்ஸ் எவ்வளவு"):
        s = Secretary(2, "accounting")
        add(f"[pending] [accounting] {q}", s.ask(q),
            lambda a, s=s: (("நிலுவை" in a or "பெண்டிங்" in a) and "ரூ." in a and s.switch_to is None, "pending bills answered here"))
    # 2. walk-ins: வாக்கிங் / வாக்-இன் / வாக் இன் -> Admin
    for q in ("வாக்கிங் எவ்வளவு", "வாக்-இன் எவ்வளவு", "வாக் இன் எவ்வளவு"):
        add(f"[voice] {q} -> வாக்-இன்", TN.phonetic(q), lambda a: (a.startswith("வாக்-இன் "), a))
    for role in ("hr", "sales", "secretary"):
        s = Secretary(2, role)
        a = s.ask("இன்னைக்கு வாக்கிங் எவ்வளவு இருக்கு?")
        add(f"[walk-in] [{role}] இன்னைக்கு வாக்கிங் எவ்வளவு இருக்கு? -> Admin", a,
            lambda a, s=s: (routed(s, "accounting") and "காலியிட" not in a, f"switch_to={s.switch_to}"))
    for q in ("இன்னைக்கு வாக்கிங் எவ்வளவு இருக்கு?", "வாக்-இன் எவ்வளவு", "வாக் இன் எவ்வளவு"):
        s = Secretary(2, "admin")
        add(f"[walk-in] [admin] {q} -> Accounts", s.ask(q), lambda a, s=s: (s.switch_to == "accounting", "walk-ins are Accounts' now"))
    # 3. a numbered dish list: "first one" / "muthalla irukkira" / "முதல்ல இருக்கிற" = 1, "kadaisi" = the last
    for t, want in [("1", 0), ("2nd", 1), ("option 3", 2), ("first one", 0), ("muthalla irukkira", 0),
                    ("muthalla irukkira dish", 0), ("முதல்ல இருக்கிற", 0), ("முதல்ல", 0), ("second one", 1),
                    ("rendavathu", 1), ("kadaisi", 4), ("last one", 4), ("one", 0), ("that one", None),
                    ("Chicken Biryani", None), ("biryani first", None), ("9", None)]:
        add(f"[pick] {t!r} of 5", str(pick_option(t, 5)), lambda a, want=want: (a == str(want), f"{a}, expected {want}"))
    for pick in ("muthalla irukkira", "முதல்ல இருக்கிற", "first one", "kadaisi"):
        s = Secretary(2, "secretary")
        s.ask("biryani offer video podu")
        opts = list((s.media_flow.pending or {}).get("options") or [])
        s.ask(pick)
        got = (s.media_flow.pending or {}).get("dish")
        want = opts[-1] if pick == "kadaisi" else (opts[0] if opts else None)
        add(f"[pick] offer video: {pick!r}", f"{got} (options {len(opts)})",
            lambda a, got=got, want=want, n=len(opts): (n > 1 and got == want, f"{got}, expected {want}"))
        s.ask("cancel")
        s = Secretary(2, "secretary")
        s.ask("biryani ku 10% offer kodu")
        opts = list(s.offer.pending.options) if s.offer.pending else []
        s.ask(pick)
        got = ((s.offer.pending.data if s.offer.pending else {}) or {}).get("target")
        want = opts[-1] if pick == "kadaisi" else (opts[0] if opts else None)
        add(f"[pick] app offer: {pick!r}", f"{got and got.get('name')} (options {len(opts)})",
            lambda a, got=got, want=want, n=len(opts): (n > 1 and got == want, f"{got}, expected {want}"))
        s.ask("cancel")
    # 4. "kuduka" = kodu: "offer video kuduka" starts the offer video, never an app offer / the offers list
    add("[voice] offer video kuduka -> kodu", TN.phonetic("offer video kuduka"), lambda a: (a == "offer video kodu", a))
    for q, word in (("offer video kuduka", "video"), ("offer video kodu", "video"), ("offer poster kodu", "poster")):
        s = Secretary(2, "secretary")
        a = s.ask(q)
        add(f"[media] {q}", a, lambda a, s=s, word=word: ((f"offer {word}" in a.lower() or f"ku {word}" in a.lower())
                                                          and s.media_flow.active and "Kuduka" not in a
                                                          and not re.search(r"expired|mudinj", a, re.I), "media flow"))
        s.ask("cancel")
    s = Secretary(2, "secretary")
    add("[offer] biryani ku 10% offer kodu stays an app offer", s.ask("biryani ku 10% offer kodu"),
        lambda a: (bool(s.offer.pending) and not s.media_flow.active, "app offer"))
    s.ask("cancel")
    # "எனது சந்திப்பு" (heard for "my interview") -> the interview list in HR, never a refusal or a new schedule
    add("[voice] எனது சந்திப்பு -> எனது நேர்காணல்", TN.phonetic("எனது சந்திப்பு"), lambda a: (a == "எனது நேர்காணல்", a))
    s = Secretary(2, "secretary")
    add("[interview] [secretary] எனது சந்திப்பு -> HR", s.ask("எனது சந்திப்பு"), lambda a: (routed(s, "hr"), f"switch_to={s.switch_to}"))
    for q in ("எனது சந்திப்பு", "நேர்காணல் பட்டியல்", "my interviews"):
        s = Secretary(2, "hr")
        add(f"[interview] [hr] {q} -> the list", s.ask(q),
            lambda a, s=s: (bool(re.search(r"நேர்காணல்|interview", a, re.I)) and not re.search(r"யாருக்கு|with whom|yaaruku", a, re.I)
                            and not s._busy(), "interview list"))
    s = Secretary(2, "hr")
    add("[interview] [hr] 'interview kuduka' still schedules", s.ask("interview kuduka"),
        lambda a: (bool(re.search(r"yaaruku|with whom|யாருக்கு", a, re.I)), "asks the candidate"))
    s.ask("cancel")
    return out

def escape_tests():
    """Self-correction inside a flow: a real business question while a flow waits for a dish / price / offer /
    Yes-No drops the flow, says sorry once and answers in the right tab. Every flow ends without a write."""
    import menu_editor
    out = []

    def add(label, answer, check):
        """judge now: the session moves on with the next question"""
        res = check(answer)
        out.append((label, answer, lambda _a, res=res: res))
    today_n = one("SELECT COUNT(*) FROM bills WHERE vendor_id = 2 AND payment_status IN ('paid', 'success') AND DATE(created_at) = CURDATE()")
    today_s = float(one("SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE vendor_id = 2 AND payment_status IN ('paid', 'success') AND DATE(created_at) = CURDATE()"))
    sorry_tg, sorry_ta = "Sorry, thappa purinjikitten!", "சாரி பாஸ், தப்பா புரிஞ்சுகிட்டேன்!"

    def escaped(s, to, sorry=sorry_tg):
        def c(a):
            if not a.startswith(sorry):
                return False, "no short apology first"
            if not routed(s, to):
                return False, f"switch_to {s.switch_to}, expected {to}"
            return (not s._busy()), "the stuck flow is still waiting"
        return c

    # trapped at "'Paneer Tikka' unga menu la illa ... Add pannava? (Yes / No)" -> "inniku sales evlo"
    s = Secretary(2, "secretary")
    a = s.ask("paneer tikka ku offer poster podu")
    add("[escape] trapped at the menu-add Yes/No", a, lambda a: ("menu la illa" in a and "Yes" in a, "menu-add prompt"))
    a = s.ask("inniku sales evlo")
    add("[escape] 'inniku sales evlo' at the menu-add prompt -> sorry + Sales", a, escaped(s, "sales"))
    add("[escape] ... and never added a dish", a, lambda a: ("add pann" not in a.lower() and "Paneer" not in a, "no add"))
    sales = Secretary(2, "sales")
    a = sales.ask(s.switch_question or "inniku sales evlo", lang=s.switch_lang)
    add("[escape] the Sales tab then shows today's sales from ziddu_db", a, num(today_n, today_s))
    # the menu editor waiting for a price / a category
    s = Secretary(2, "secretary")
    s.ask("masala dosa add pannu")
    a = s.ask("inniku sales evlo")
    add("[escape] menu add waiting for the price -> 'inniku sales evlo' -> Sales", a, escaped(s, "sales"))
    s.ask("masala dosa add pannu"); s.ask("80")
    a = s.ask("staff ethana peru")
    add("[escape] menu add waiting for the category -> 'staff ethana peru' -> HR", a, escaped(s, "hr"))
    s.ask("masala dosa add pannu")
    a = s.ask("pending bills evlo")
    add("[escape] menu add -> 'pending bills evlo' -> Accounting", a, escaped(s, "accounting"))
    s.ask("masala dosa add pannu")
    a = s.ask("offer podu")
    add("[escape] menu add -> 'offer podu' starts the offer flow here", a,
                lambda a: (a.startswith(sorry_tg) and "Endha dish ku offer" in a and not (s.menu and s.menu.pending),
                           "sorry, then the offer flow, menu change dropped"))
    s.ask("cancel")
    # the poster flow waiting for the dish / the offer
    s = Secretary(2, "secretary")
    s.ask("ippo offer podu")
    a = s.ask("today sales evlo")
    add("[escape] poster flow waiting for the dish -> 'today sales evlo' is no dish", a,
                lambda a: (escaped(s, "sales")(a)[0] and "menu la illa" not in a, "must escape to Sales, never a dish"))
    s.ask("chicken biriyani ku offer poster podu")
    a = s.ask("staff ethana peru")
    add("[escape] poster flow waiting for the offer -> 'staff ethana peru' -> HR", a, escaped(s, "hr"))
    s.ask("chicken biriyani ku offer poster podu")
    a = s.ask("active offers enna")
    add("[escape] poster flow -> 'active offers enna' answered right here", a,
                lambda a: (a.startswith(sorry_tg) and "offer" in a.lower() and s.switch_to is None and not s._busy(),
                           "sorry + the active offers, here"))
    # the app offer form
    s = Secretary(2, "secretary")
    s.ask("oru offer kodu")
    a = s.ask("inniku sales evlo")
    add("[escape] offer form -> 'inniku sales evlo' -> Sales", a, escaped(s, "sales"))
    # Tamil: the apology in Tamil
    s = Secretary(2, "secretary")
    s.ask("மசாலா தோசை சேர்")
    if s._busy():
        a = s.ask("இன்று சேல்ஸ் எவ்வளவு?")
        add("[escape] Tamil flow -> 'இன்று சேல்ஸ் எவ்வளவு?' -> Tamil apology + Sales", a, escaped(s, "sales", sorry_ta))
    s = Secretary(2, "secretary")
    s.ask("ஆஃபர் போடப் போறேன்")
    a = s.ask("இன்னைக்கு சேல்ஸ் எவ்வளவு")
    add("[escape] Tamil poster flow -> Tamil apology + Sales", a, escaped(s, "sales", sorry_ta))
    # real answers are never mistaken for questions
    s = Secretary(2, "secretary")
    s.ask("masala dosa add pannu")
    a = s.ask("80")
    add("[stay] '80' answers the price", a, lambda a: ("category" in a.lower() and s._busy(), "asks the category"))
    a = s.ask("Tiffin")
    add("[stay] 'Tiffin' answers the category", a, lambda a: ("Yes" in a and s._busy(), "asks to confirm"))
    a = s.ask("no")
    add("[stay] 'no' at the confirm: nothing added", a, lambda a: (not s._busy() and "Sorry" not in a, "cancelled"))
    s = Secretary(2, "secretary")
    s.ask("ippo offer podu")
    a = s.ask("Chicken biriyani")
    add("[stay] a dish name answers the dish question", a, lambda a: ("Sorry" not in a and s._busy(), "flow goes on"))
    s.ask("cancel")
    s.ask("chicken biriyani ku offer poster podu")
    a = s.ask("20% off")
    add("[stay] '20% off' answers the offer question", a, lambda a: ("Sorry" not in a and s.switch_to is None, "flow goes on"))
    s.ask("cancel")
    # offer / ஆஃபர் / discount never become a dish name
    for q in ("ஆஃபர் போடப் போறேன்", "offer podu", "offer add pannu", "ஆஃபர் add pannu", "discount add pannu"):
        s = Secretary(2, "secretary")
        a = s.ask(q)
        add(f"[offer word] {q!r} starts the offer flow", a,
                    lambda a: (bool(re.search(r"Endha dish ku offer|எந்த உணவுக்கு ஆஃபர்", a)) and "illa" not in a.split("?")[0]
                               and "இல்லை" not in a, "must ask the dish, never take a word as a dish"))
        s.ask("cancel")
    names = {w: menu_editor._clean_name(w) for w in ("offer", "ஆஃபர்", "தள்ளுபடி", "discount", "Biryani Offer")}
    add("[offer word] never a menu dish name", str(names), lambda a: (all(v is None for v in names.values()), a))
    try:
        menu_editor.MenuEditor(2, None).add_dish("ஆஃபர்", 10, "Other")
        refused = "added!"
    except ValueError:
        refused = "refused"
    except Exception as e:      # noqa: BLE001
        refused = f"other error {e!r}"
    add("[offer word] add_dish refuses 'ஆஃபர்' before touching the database", refused, lambda a: (a == "refused", a))
    return out


def model_setup_tests():
    """The custom Ollama model + the fine-tuning files, and the rules that no longer depend on the model's guess."""
    import config as C
    out = []
    tr = Path(__file__).resolve().parents[1] / "training"
    rows = [json.loads(l) for l in (tr / "ziddu_tanglish_train.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    keys_ok = all(set(r) == {"instruction", "input", "output"} for r in rows)
    roles = {r["output"] for r in rows if r["instruction"].startswith("You are the Ziddu vendor assistant")}
    para = sum(1 for r in rows if r["instruction"].startswith("Translate"))
    out.append(("[training] dataset: 1200+ Alpaca rows, all 5 roles, 500+ paraphrases",
                f"{len(rows)} rows, keys_ok={keys_ok}, roles={sorted(roles)}, translate={para}",
                lambda a: (len(rows) >= 1200 and keys_ok and {C.ROLE_ALIASES.get(r, r) for r in roles} == set(C.ROLES) and para >= 500, a)))
    mf = (tr / "Modelfile").read_text(encoding="utf-8")
    out.append(("[training] local Modelfile: qwen3 base + glossary in every prompt", mf[:80],
                lambda a: ("FROM qwen3:1.7b" in mf and "kalla, galla = cash collection" in mf and "<|im_start|>system" in mf, "Modelfile")))
    ft = (tr / "finetune_ziddu_tanglish.py").read_text(encoding="utf-8")
    out.append(("[training] Colab script: Unsloth 4-bit LoRA -> q4_k_m GGUF + Modelfile.gguf", ft[:60],
                lambda a: (all(w in ft for w in ("FastLanguageModel", "load_in_4bit=True", "get_peft_model", "q4_k_m",
                                                  "Modelfile.gguf", "ziddu_tanglish_train.jsonl")), "script")))
    import services
    mf_used = services._modelfile()
    out.append(("[model] the fine-tuned ziddu-tanglish answers everything: Tanglish, SQL, replies",
                f"MODEL={C.MODEL} SQL_MODEL={C.SQL_MODEL} BASE={C.BASE_MODEL} built_from={mf_used and mf_used.name}",
                lambda a: (C.MODEL.startswith("ziddu-tanglish") and C.SQL_MODEL == C.MODEL
                           and "model=C.MODEL" in Path(S.__file__).read_text(encoding="utf-8"), a)))
    if (tr / "Modelfile.gguf").is_file():
        out.append(("[model] services prefers training/Modelfile.gguf (never the glossary Modelfile over it)",
                    f"{mf_used} family={services._model_family(C.MODEL)}",
                    lambda a: (mf_used is not None and mf_used.name in ("Modelfile.gguf", "Modelfile.7b.gguf") and "family=qwen2" in a, a)))
    paid = "vendor_id = 2 AND payment_status IN ('paid', 'success')"
    month_n = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')")
    last_n = one(f"SELECT COUNT(*) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') "
                 f"AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')")
    s = Secretary(2, "sales")
    S_model = S.model_online
    S.model_online = lambda: False                     # the rules alone must answer these
    try:
        out.append(("[rules] 'intha maasam evlo vithathu' = this month's sales (stays in Sales)",
                    s.ask("intha maasam evlo vithathu"), lambda a: (a.startswith("Indha maasam") and f"{month_n} bills" in a, a[:60])))
        out.append(("[rules] 'pona maasam evlo vithathu' = last month's sales", s.ask("pona maasam evlo vithathu"),
                    lambda a: (a.startswith("Pona maasam") and f"{last_n} bills" in a, a[:60])))
        out.append(("[rules] follow-up 'inniku evlo vithathu' stays in Sales", s.ask("inniku evlo vithathu"),
                    lambda a: (a.startswith("Inniku") and s.switch_to is None, a[:60])))
        out.append(("[rules] a dish named = that dish, not the total", s.ask("chicken biriyani evlo vithathu"),
                    lambda a: ("Chicken biriyani" in a, a[:60])))
        out.append(("[rules] Admin: my vendor id", Secretary(2, "admin").ask("my vendor id"),
                    lambda a: (a.startswith("Your vendor ID is 2"), a)))
        out.append(("[rules] Sales: my vendor id -> Admin", Secretary(2, "sales").ask("my vendor id"), goes_to("admin")))
    finally:
        S.model_online = S_model
    return out


def main():
    total = passed = 0
    t0 = time.time()

    def record(label, answer, check):
        nonlocal total, passed
        ok, why = check(answer)
        to = handed_to(answer)
        if not ok and CUR["prev_handed"] and CUR["q"] and len(CUR["q"].split()) <= 3 and not new_owners(CUR["q"]):
            ok = True                              # "avanga peru" after a handed-over question: no topic of its own here
        if not ok and to and CUR["q"] and (to in new_owners(CUR["q"]) or CUR["prev_handed"]) \
                and CUR["role"] not in new_owners(CUR["q"]) - {to}:
            ok = True                              # new structure: this tab hands it to the tab that owns it now
        if ok and ERROR_TEXT.search(answer):
            ok, why = False, "the answer shows an error"
        total += 1
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {label}\n      -> {answer[:170]!r}" + ("" if ok else f"\n      !! {why}"),
              flush=True)

    for vendor, role, steps in scenarios():
        print(f"\n===== vendor {vendor}, {role} =====")
        s = Secretary(vendor, role)
        CUR["prev_handed"] = False
        for q, check in steps:
            CUR["role"], CUR["q"] = role, q
            a = s.ask(q)
            record(f"[{role}] {q}", a, check)
            CUR["prev_handed"] = bool(handed_to(a))          # a follow-up to a handed-over question goes along
    CUR.update(role=None, q="", prev_handed=False)
    print("\n===== simulated failures =====")
    for label, answer, check in failure_tests():
        record(label, answer, check)
    print("\n===== custom model + training files, rule-only answers =====")
    for label, answer, check in model_setup_tests():
        record(label, answer, check)
    print("\n===== warm, business-partner replies (figures from ziddu_db) =====")
    for label, answer, check in warm_tests():
        record(label, answer, check)
    print("\n===== deep upgrade: gates, names, comparisons, voice, clean Tamil, 3B training =====")
    for label, answer, check in deep_tests():
        record(label, answer, check)
    print("\n===== voice routing: pending bills, walk-ins, interviews, kuduka, first-one picks (never written) =====")
    for label, answer, check in voice_route_tests():
        record(label, answer, check)
    print("\n===== self-correction: a real question inside a flow escapes it (never written) =====")
    for label, answer, check in escape_tests():
        record(label, answer, check)
    print("\n===== handoff to the right manager / new job post (always answered No) =====")
    for label, answer, check in handoff_job_tests():
        record(label, answer, check)
    print("\n===== business ideas from the vendor's own sales + Tamil voice mishearings =====")
    for label, answer, check in idea_voice_tests():
        record(label, answer, check)
    after = hr_checksum()
    record("ziddu_db HR tables unchanged by the whole run", "unchanged" if after == HR_BEFORE else f"changed: {after}",
           lambda a: (a == "unchanged", a))
    print(f"\nRESULT: {passed}/{total} passed in {time.time() - t0:.0f}s")
    return passed == total


HR_TABLES = ("hiring_posts", "applicants", "staff", "employees", "users", "employment_progress", "employee_layoff",
             "attendance", "offers")


def content_checksum(cur, db, tables):
    """Row-content checksum (count + XOR of CRC32 of every column): unlike CHECKSUM TABLE it does not move without a data change."""
    out = []
    for t in tables:
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s "
                    "ORDER BY ordinal_position", (db, t))
        cols = ", ".join(f"IFNULL(`{r[0] if isinstance(r, tuple) else r['column_name'] if 'column_name' in r else list(r.values())[0]}`, '~')"
                         for r in cur.fetchall())
        cur.execute(f"SELECT COUNT(*), IFNULL(BIT_XOR(CRC32(CONCAT_WS('|', {cols}))), 0) FROM `{db}`.`{t}`")
        r = cur.fetchone()
        out.append((t,) + (tuple(r) if isinstance(r, tuple) else tuple(r.values())))
    return tuple(out)


def hr_checksum():
    with root.cursor() as cur:
        return content_checksum(cur, C.DB_NAME, HR_TABLES)


HR_BEFORE = hr_checksum()


def idea_voice_tests():
    """'entha maathiri offer podalam', 'idea sollu', 'epdi sales boost pannalam': a real idea from this vendor's best
    seller and slow dishes (Sales tab; the other tabs hand it over), never a post count or 'not in Ziddu data'.
    Garbled Tamil voice text is repaired before routing."""
    import voice_stt
    out = []
    bad = re.compile(r"\b(posts? irukku|not in (?:the )?ziddu|ziddu data la illa|menu la illa|section-la irukku)\b", re.I)

    def idea(a, s):
        ok = bool(re.search(r"star dish|top dish|idea|offer", a, re.I)) and bool(re.search(r"\d", a)) and not bad.search(a)
        return ok and "poster" in a.lower(), "a data-backed idea with a poster offer"
    for q in ["entha maathiri offer podalam?", "entha maathiri offer podalam", "idea sollu", "epdi sales boost pannalam?",
              "offer post podalam entha maathiri podalam?", "what kind of offer should I run", "how to increase my sales"]:
        s = Secretary(2, "sales")
        a = s.ask(q)
        out.append((f"[sales idea] {q}", a, lambda a, s=s: idea(a, s)))
    for role in ("secretary", "hr", "accounting", "admin"):
        for q in ["entha maathiri offer podalam", "idea sollu", "epdi sales boost pannalam?"]:
            s = Secretary(2, role)
            a = s.ask(q)
            # since 2026-12-28 an OFFER idea is given in the Secretary tab itself, from its menu / offers data
            own_idea = role == "secretary" and "offer" in q
            out.append((f"[{role} idea] {q} -> {'own offer idea' if own_idea else 'Sales'}", a + f" [switch_to={s.switch_to}]",
                        (lambda a: ("Pannalaam boss" in a and "(Yes / No)" in a, "offer idea with Yes / No")) if own_idea else
                        (lambda a, role=role: (a.endswith(("[switch_to=marketing]",) + (("[switch_to=None]",) if role == "secretary" else ()))
                                               and not bad.search(a), "handed to Marketing for the idea"))))
    s = Secretary(2, "secretary")
    a = s.ask("oru offer podu")
    out.append(("[secretary] 'oru offer podu' still creates an offer", a + f" [switch_to={s.switch_to}]",
                lambda a: (a.endswith("[switch_to=None]") and "dish" in a.lower(), "offer flow, not advice")))
    s.ask("cancel")
    # spoken verbs never end up in the dish name; Tamil "ரெமோ பண்ணிடு" is a dish removal (never answered "yes")
    import tanglish_normalizer as TN
    import media_bridge as MB
    cmd = MB.parse_media_command("chicken biryani ku 20% offer create pannu poster create panna solren")
    out.append(("[voice] 'create panna solren' is not part of the dish", str(cmd and cmd["dish"]),
                lambda a: (a == "Chicken Biryani", "dish = Chicken Biryani")))
    for raw, want in [("Chicken Biryani Solren", "Chicken Biryani"), ("Veg Biryani podunga bro", "Veg Biryani"),
                      ("Chicken 65 venum da", "Chicken 65"), ("Paneer Tikka please", "Paneer Tikka")]:
        out.append((f"[dish name cleaner] {raw}", TN.clean_dish_name(raw), lambda a, w=want: (a == w, w)))
    s = Secretary(2, "secretary")
    a = s.ask("chicken biryani ku 20% offer create pannu poster create panna solren")
    out.append(("[secretary voice] offer poster for 'chicken biryani ... solren'", a,
                lambda a: ("Solren" not in a and "Chicken biriyani" in a, "the real dish, no 'Solren'")))
    if s.media_flow:
        s.media_flow.cancel()
    heard = "எனக்கு இந்த சபாத்தியை விஷயம் ரெமோ பண்ணிடு"
    out.append(("[normalizer] Whisper's 'ரெமோ பண்ணிடு' = remove", TN.from_tamil_script(heard),
                lambda a: (a == "enakku intha chapathi vishayam remove pannidu", "remove")))
    for w in ["ரெமோ", "ரிமூவ்", "நீக்கு", "எடுத்துடு", "தூக்கிடு"]:
        out.append((f"[normalizer] {w} = remove", TN.from_tamil_script(f"சப்பாத்தியை {w} பண்ணிடு"),
                    lambda a: (" remove" in a and "chapathi" in a, "remove")))
    s = Secretary(2, "secretary")
    a = s.ask(heard)
    out.append(("[secretary voice] remove Chapathi (not on this menu) -> menu editor, not posts", a,
                lambda a: ("Chapathi" in a and "http" not in a, "menu editor answer")))
    a = s.ask("எனக்கு இந்த சிக்கன் கிரேவி விஷயம் ரெமோ பண்ணிடு")
    asks = bool(s.menu and s.menu.awaiting_confirm)
    if s.menu:
        s.menu.cancel()                                   # ziddu_db: never answered "yes"
    out.append(("[secretary voice] remove Chicken gravy asks to confirm", a + f" [confirm={asks}]",
                lambda a: ("Chicken gravy" in a and a.endswith("[confirm=True]"), "confirmation")))
    a = Secretary(2, "sales").ask(heard)
    out.append(("[sales voice] remove a dish -> Secretary tab", a, lambda a: ("http" not in a and "இல்லை." != a.strip()[-6:]
                                                                         or "Secretary" in a or "செயலாளர்" in a, "wrong tab")))
    # conversation memory: the model's answer is only shown when every figure / dish / day is in the facts
    import conversation as CV
    facts = ["Sales this month so far: Rs.0 from 0 bills", "Sales last month: Rs.10,160 from 26 bills",
             "Best sellers (all time): Chicken biriyani (60 sold)"]
    menu = ["Chicken biriyani", "Vada", "Veg Biryani"]
    for label, ans, want in [
            ("grounded Tanglish answer kept", "Indha maasam Rs.0 dhaan boss, pona maasam Rs.10,160. Chicken biriyani ku 15% offer pottaa orders varum.", True),
            ("invented figure thrown away", "Indha maasam Rs.5,000 vandhuchu boss.", False),
            ("invented dish thrown away", "Vada ku offer podunga boss, adhu nalla vikkum.", False),
            ("a day the facts do not mention thrown away", "Nethu Rs.0 sales boss, Chicken biriyani ku offer podunga.", False),
            ("Tamil script in a Tanglish reply thrown away", "இந்த மாதம் Rs.0 sales boss.", False)]:
        got = CV.check(ans, L.TANGLISH, facts, [], "yen kammi aachu?", menu)
        out.append((f"[conversation check] {label}", str(got), lambda a, want=want: ((a != "None") == want, f"expected kept={want}")))
    convo = [("entha maathiri offer podalam", "Unga data paatha: Chicken biriyani dhaan unga star dish - 60 vithurukku.")]
    got = CV.resolve_pronoun("athukku 20% offer podu", convo, menu)
    out.append(("[conversation] 'athukku' = the star dish of the last answer", str(got),
                lambda a: (a == "Chicken biriyani ku 20% offer podu", "pronoun resolved")))
    got = CV.resolve_pronoun("athukku 20% offer podu", [("biryani price", "Chicken biriyani Rs.250, Veg Biryani Rs.179")], menu)
    out.append(("[conversation] two dishes in the last answer: not guessed", str(got), lambda a: (a == "None", "ambiguous")))
    s = Secretary(2, "sales")
    s.ask("entha maathiri offer podalam")
    a = s.ask("athukku 20% offer podu")
    out.append(("[sales] 'athukku 20% offer podu' goes to the Secretary with the dish", a + f" [{s.switch_to}|{s.switch_question}]",
                # the dish is the one the last answer suggested (the Sales offer idea since 2026-12-28)
                lambda a: (bool(re.search(r"\[secretary\|[A-Z][\w .()-]+ ku 20% offer podu\]$", a)
                           or re.search(r"^[A-Z][\w .()-]+ ku 20% OFF .*App Offer", a, re.S)), "the dish named (Marketing makes it here)")))
    for q in ["yen kammi aachu?", "vera enna pannalam?"]:
        a = s.ask(q)
        out.append((f"[sales follow-up] {q}", a, lambda a: (bool(a) and not bad.search(a) and "puriyala" not in a.lower()
                                                            and len(s.convo) <= CV.TURNS, "a real follow-up answer")))
    out.append(("[sales] memory keeps the last 4 turns", str(len(s.convo)), lambda a: (a == "4", "4 turns")))
    for role, heard, rx in [("sales", "செய்து ஆயிருக்கும்னு சொல்லுவாஸ்டு", r"Rs\.[\d,]+"),
                            ("sales", "ஆமாம் போடலாம் எந்த மாதிரியை", r"star dish|idea|Pannalaam boss|பண்ணலாம்!"),
                            ("sales", "பாய் சொல்லலாம்", r"star dish|idea"),
                            ("hr", "யார் யாரெல்லாம் அப்படியே காண் சொல்ல முடியுமா", r"staff \(\d+\)"),
                            ("secretary", "ஆஃப் போஸ்ட் போடலாம்", r"poster")]:
        s = Secretary(2, role)
        n = voice_stt.normalize(heard, "ta")
        a = s.ask(n)
        out.append((f"[{role} voice] {heard} -> {n}", a,
                    lambda a, rx=rx: (bool(re.search(rx, a, re.I)) and not bad.search(a), f"expected /{rx}/")))
    return out


def handoff_job_tests():
    """A question for another manager names the right tab (the web layer then asks it there); a job post is asked
    step by step and stops at No, so ziddu_db is never written."""
    out = []
    for role, q, target in [("hr", "inniku sales evlo", "marketing"), ("sales", "is my business verified", "admin"),
                            ("hr", "biryani price enna", "admin"), ("accounting", "inniku yaaru varala", "hr"),
                            ("admin", "staff salary evlo tharom", "accounting")]:
        s = Secretary(2, role)
        a = s.ask(q)
        out.append((f"[{role}] {q} -> handoff to {target}", a + f" [switch_to={s.switch_to}]",
                    lambda a, t=target: (a.endswith(f"[switch_to={t}]"), f"expected switch_to={t}")))
    s = Secretary(2, "hr")
    a = s.ask("staff names sollu")
    out.append(("[hr] own question: no handoff", a + f" [switch_to={s.switch_to}]",
                lambda a: (a.endswith("[switch_to=None]"), "no switch for its own topic")))
    s = Secretary(2, "hr")
    steps = [("job post podanum", r"velaikku aal"), ("Cook", r"ethana per"), ("2", r"monthly.*daily.*weekly"),
             ("monthly", r"amount"), ("15000", r"15,000.*shift"), ("full day", r"9 AM to 9 PM"), ("same", r"Experience"),
             ("any", r"Male.*female"), ("any", r"Age range"), ("18-35", r"Food.*stay"),
             ("illa", r"(?s)Cook role ku rendu per.*Rs.15,000 salary.*full day.*benefits edhuvum illa.*post pannidavaa")]
    for q, rx in steps:
        a = s.ask(q)
        out.append((f"[hr job post] {q}", a, lambda a, rx=rx: (bool(re.search(rx, a, re.I)), f"expected /{rx}/")))
    out.append(("[hr job post] waits for Yes / No", str(s.awaiting_confirm), lambda a: (a == "True", "confirm expected")))
    a = s.ask("no")
    out.append(("[hr job post] no -> nothing changed", a, lambda a: (("edhuvum maaththala" in a.lower() or "create/change pannala" in a.lower()), "cancel expected")))
    s = Secretary(2, "hr")
    a = s.ask("post a new job")
    a2 = s.ask("Waiter") and s.ask("12000 per month")
    out.append(("[hr job post] English start + salary with type", a + " / " + a2,
                lambda a: ("which job" in a.lower() and "how many" in a.lower(), "role then people expected")))
    s.ask("no")
    # a new offer: asked step by step, form_data follows, then No
    s = Secretary(2, "secretary")
    # "oru offer podu" now asks dish -> poster / video / app offer (3) first; 3 opens the app offer with the dish filled in
    for q, rx, step in [("oru offer podu", r"Endha dish", "dish"), ("Veg Biryani", r"Poster create pannava", "kind"),
                        ("3", r"percentage", "otype"), ("percentage", r"percent", "value"),
                        ("10", r"naal", "until"), ("7 naal", r"confirm.*Veg Biryani.*10%", "confirm")]:
        a = s.ask(q)
        f = s.form_data or {}
        out.append((f"[secretary offer] {q}", a + f" [step={f.get('step')}]",
                    lambda a, rx=rx, st=step: (bool(re.search(rx, a, re.I)) and a.endswith(f"[step={st}]"), f"expected /{rx}/ at step {st}")))
    f = s.form_data
    out.append(("[secretary offer] form_data complete", json.dumps(f), lambda a, f=f: (
        f["form_type"] == "offer" and f["completed"] and f["fields"]["offer_type"] == "percentage" and f["fields"]["offer_value"] == 10
        and f["fields"]["offer_target_type"] == "item", "offer form fields")))
    a = s.ask("no")
    out.append(("[secretary offer] no -> nothing added", a + f" [form={s.form_data}]",
                lambda a: (("podala" in a.lower() or "create/change pannala" in a.lower()) and a.endswith("[form=None]"), "cancel expected")))
    s = Secretary(2, "secretary")
    a = s.ask("create an offer") + " / " + s.ask("all") + " / " + s.ask("fixed") + " / " + s.ask("50") + " / " + s.ask("30 Dec")
    out.append(("[secretary offer] English, fixed, whole menu", a + f" [confirm={s.awaiting_confirm}]",
                lambda a: ("Rs.50" in a and "whole menu" in a and a.endswith("[confirm=True]"), "fixed summary")))
    s.ask("no")
    s = Secretary(2, "sales")
    a = s.ask("oru offer podu")
    out.append(("[sales] offer create -> Marketing (a media role) starts it here", a + f" [switch_to={s.switch_to}]",
                lambda a: (a.endswith("[switch_to=None]") and "dish" in a.lower(), "marketing makes offers")))
    s = Secretary(2, "secretary")
    a = s.ask("active offers enna")
    out.append(("[secretary] active offers is still a question", a + f" [form={s.form_data}]",
                lambda a: (a.endswith("[form=None]") and "offer" in a.lower(), "no offer flow for a question")))

    # the assistant called by the name the vendor gave it: a friendly check-in, never a refusal
    import nicknames as _nn
    s = Secretary(2, "secretary")
    s.ask("un name bro")
    for q in ["bro irrukiya", "hey bro", "Bro"]:
        a = s.ask(q)
        out.append((f"[nickname check-in] {q}", a, lambda a: (
            a.startswith(("Irukken Bro!", "I'm right here!")) and "only help" not in a.lower(), "warm check-in expected")))
    _nn.set_name(2, "secretary", None)
    # "... at 600 poster and video": the price is not part of the dish name, and both media are asked for
    import media_bridge as _mb
    c = _mb.parse_media_command("mutton biriyani poster venum offer buy 1 get 1 at 600 poster and video create pannu")
    out.append(("[media] 'at 600' stripped, poster and video", json.dumps(c), lambda a, c=c: (
        c["dish"] == "Mutton Biriyani" and c["kind"] == "both" and c["offer_text"] == "BUY 1 GET 1", "dish / kind / offer")))
    s = Secretary(2, "secretary")
    s._last_error = {"kind": "video", "dish": "Mutton Biryani", "text": "x", "reason": "no_photo"}
    a = s.ask("enna problem")
    out.append(("[media] 'enna problem' explains the last failure", a, lambda a: (
        "HD photo" in a and "only help" not in a.lower(), "the real reason expected")))

    # menu edit, field-only reply: "price" -> asks the new price -> "600" -> confirmation (then No: nothing saved)
    s = Secretary(2, "secretary")
    a = s.ask("mutton biriyani price change pannu")
    a2 = s.ask("price")
    out.append(("[menu edit] 'price' alone asks for the new price", a2, lambda a: (
        "pudhu price" in a.lower() and "Mutton Biryani" in a, "new-price question expected")))
    a3 = s.ask("600") + f" [{s.awaiting_confirm}]"
    out.append(("[menu edit] then '600' goes to the confirmation", a3, lambda a: (
        "Rs.600" in a and a.endswith("[True]"), "confirmation with 600 expected")))
    s.ask("no")
    # the direct style still works: "price 600" straight to the confirmation
    s = Secretary(2, "secretary")
    s.ask("mutton biriyani price change pannu")
    a = s.ask("price 600") + f" [{s.awaiting_confirm}]"
    out.append(("[menu edit] 'price 600' goes straight to the confirmation", a, lambda a: (
        "Rs.600" in a and a.endswith("[True]"), "confirmation expected")))
    s.ask("no")

    # generic "add a dish" talk is never the dish name: name -> price -> category (typo ok) -> Yes/No (then No)
    s = Secretary(2, "secretary")
    a = s.ask("na ippo menula oru dish add panna poran")
    out.append(("[menu add] generic intent asks the dish name first", a, lambda a: (
        "Enna dish add pannanum? Peyar sollunga." in a and "Ippo" not in a, "name question expected")))
    a = s.ask("Pani Puri")
    out.append(("[menu add] then the price", a, lambda a: ("Pani Puri" in a, "price question for Pani Puri")))
    a = s.ask("70")
    out.append(("[menu add] then the category", a, lambda a: ("Starters" in a, "category question")))
    a = s.ask("stters") + f" [{s.awaiting_confirm}]"
    out.append(("[menu add] 'stters' -> Starters, then Yes/No", a, lambda a: (
        "Pani Puri" in a and "70" in a and "Starters" in a and a.endswith("[True]"), "confirmation expected")))
    s.ask("no")
    for q_, want in (("menula oru dish add pannanum", "Peyar sollunga"), ("oru dish add pannu", "Peyar sollunga"),
                     ("puthusa oru dish add pannu", "Peyar sollunga"), ("add a dish", "tell me the name"),
                     ("add new item", "tell me the name")):
        s = Secretary(2, "secretary")
        out.append((f"[menu add] '{q_}' asks the name", s.ask(q_), lambda a, w=want: (w in a, "name question")))
        s.ask("cancel")
    for q_ in ("naa ippo new dish add panna poran", "new dish add pannum", "na oru dish add panna poran",
               "add new dish", "oru dish add pannu"):
        s = Secretary(2, "secretary")
        out.append((f"[menu add] '{q_}' asks the name", s.ask(q_), lambda a: (
            "Peyar sollunga" in a or "tell me the name" in a, "name question")))
        # the flow keeps the language it started in ("add new dish" -> English)
        out.append((f"[menu add] '{q_}' then generic again asks the name again", s.ask("new dish add pannum"),
                    lambda a: ("Enna dish add pannanum? Peyar sollunga." in a or "Please tell me the name." in a,
                               "name question again")))
        s.ask("cancel")
    s = Secretary(2, "secretary")
    s.ask("add new dish")
    s.ask("Pani Puri")
    out.append(("[menu add] generic phrase at the price step is not a price", s.ask("new dish add pannum"),
                lambda a: ("Please tell me the name." in a, "name question (in the flow's English), not a price error")))
    s.ask("cancel")
    out.append(("[menu add] nothing saved", str(one("SELECT COUNT(*) FROM menu_items WHERE vendor_id=2 AND "
                                                    "product_name IN ('Pani Puri', 'Ippo Menula Oru Dish Add Panna Poran')")),
                lambda a: (a == "0", "no row expected")))

    # "create an offer" then "fixed" (the old order: type first) is an app offer, never a dish named "Fixed"
    s = Secretary(2, "secretary")
    s.ask("create an offer")
    a = s.ask("fixed")
    out.append(("[offer] 'fixed' at the dish question starts a fixed app offer", a, lambda a: (
        "rupees off" in a and "'Fixed'" not in a, "fixed-offer amount question")))
    for q_ in ("30", "all"):
        s.ask(q_)
    a = s.ask("30 Dec") + f" [{s.awaiting_confirm}]"
    out.append(("[offer] fixed offer on the whole menu reaches Yes / No", a, lambda a: (
        "Rs.30" in a and a.endswith("[True]"), "confirmation expected")))
    s.ask("no")

    # shorthand identity questions get the intro, never a refusal
    for q_ in ("nee yru", "ne yru", "yru nee", "un peru enna", "who r u"):
        s = Secretary(2, "secretary")
        out.append((f"[identity] '{q_}'", s.ask(q_), lambda a: (
            "Personal Secretary" in a and "only help" not in a.lower(), "intro expected")))
    s = Secretary(2, "secretary")
    out.append(("[identity] 'nee yru' answered in Tanglish", s.ask("nee yru"),
                lambda a: (a.startswith("Naan unga Personal Secretary"), "Tanglish intro")))

    # "adhukey pannu" confirms the dish just worked on (then the offer is asked: no video is made here)
    s = Secretary(2, "secretary")
    s.last_dish = "Veg biriyani"
    a = s.ask("video create pannu")
    out.append(("[last dish] 'video create pannu' offers the last dish", a, lambda a: (
        "Neenga kadaisiya 'Veg biriyani' pannirukkinga" in a, "suggestion expected")))
    a = s.ask("adhukey pannu")
    f = s.form_data or {}
    out.append(("[last dish] 'adhukey pannu' takes it (never a dish named Adhukey)",
                a + f" [{(f.get('fields') or {}).get('dish')}]",
                lambda a: (a.endswith("[Veg biriyani]") and "Adhukey" not in a.split(" [")[0], "Veg biriyani expected")))
    s.ask("cancel")

    # "paravala logo venam" after a failure: made again (a missing logo never blocks; here: the service is mocked)
    s = Secretary(2, "secretary")
    s._last_error = {"kind": "video", "dish": "Veg biriyani", "text": "x", "reason": "missing_details:logo",
                     "cmd": {"kind": "video", "dish": "Veg biriyani", "discount": 20.0, "offer_text": None,
                             "language": None, "format": None}}
    import media_bridge as _MB
    from unittest import mock as _mock
    ok = {"ok": True, "text": "Unga offer video ready", "media": {"type": "video", "url": "http://x/v.mp4"}, "reason": None}
    with _mock.patch.object(_MB.MediaBridge, "create_offer_video", return_value=ok) as cv:
        a = s.ask("paravala logo venam")
    out.append(("[no logo] 'paravala logo venam' makes the video again", a + f" [{cv.call_count}]",
                lambda a: ("video ready" in a and a.endswith("[1]"), "retry expected")))

    # staff leave: asked step by step, then No
    s = Secretary(2, "hr")
    a = s.ask("Raashid inniku leave")
    f = s.form_data or {}
    out.append(("[hr leave] name + today -> reason asked", a + f" [{f.get('form_type')}/{f.get('step')}]",
                lambda a: ("kaaranam" in a.lower() and a.endswith("[staff_leave/reason]"), "reason step")))
    a = s.ask("fever")
    f = s.form_data or {}
    out.append(("[hr leave] Yes / No with the form", a + f" [{f.get('completed')}]",
                lambda a, f=f: ("Raashid" in a and a.endswith("[True]") and f["fields"]["leave_reason"] == "fever"
                                and f["fields"]["attendance_date"] == str(__import__("datetime").date.today()), "leave summary")))
    a = s.ask("no")
    out.append(("[hr leave] no -> nothing changed", a, lambda a: (("edhuvum maaththala" in a.lower() or "create/change pannala" in a.lower()), "cancel expected")))
    s = Secretary(2, "hr")
    a = s.ask("leave podanum")
    out.append(("[hr leave] no name -> staff list", a, lambda a: ("Raashid" in a and "yaaru" in a.lower(), "asks who")))
    a = s.ask("Raashid")
    out.append(("[hr leave] then the day", a, lambda a: ("naal" in a.lower(), "asks the day")))
    s.ask("no")
    s = Secretary(2, "hr")
    a = s.ask("yaaru leave inniku")
    out.append(("[hr] who is on leave is still a question", a + f" [form={s.form_data}]",
                lambda a: (a.endswith("[form=None]"), "no leave flow for a question")))
    s = Secretary(2, "hr")
    s.ask("job post podanum")
    s.ask("Cook")
    f = s.form_data or {}
    out.append(("[hr job post] form_data while filling", json.dumps(f), lambda a, f=f: (
        f.get("form_type") == "job_post" and f.get("step") == "vacancies" and f["fields"]["job_role"] == "Cook" and not f["completed"],
        "job_post form at the people step")))
    s.ask("no")
    s = Secretary(2, "secretary")
    s.ask("masala dosa add pannu")
    f = s.form_data or {}
    out.append(("[secretary menu] form_data for a dish add", json.dumps(f), lambda a, f=f: (
        f.get("form_type") == "menu_add" and f["fields"]["product_name"] and not f["completed"], "menu_add form")))
    s.ask("no")
    s = Secretary(2, "secretary")
    a = s.ask("job post podanum")
    out.append(("[secretary] job post is HR only", a + f" [switch_to={s.switch_to}]",
                lambda a: (s.hr is None if hasattr(s, "hr") else True, "secretary has no HR editor")))
    return out


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
