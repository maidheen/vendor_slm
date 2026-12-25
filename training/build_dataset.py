"""Build the Tanglish fine-tuning dataset: training/ziddu_tanglish_train.jsonl (Alpaca: instruction / input / output).

    python training\\build_dataset.py            (needs MySQL running: it labels real phrases with the live rules)
    python training\\build_dataset.py --no-db    (templates + normalizer only, no labels from the rules)

What the fine-tuned model learns: the jobs secretary.py gives the local model, in Tamil / Tanglish / English:
  route      which of the 5 managers handles a shop owner's message
  translate  Tanglish / Tamil -> one plain-English request (what _model_translate does)
  normalize  Tamil-script speech with English loanwords -> Tanglish (what the speech pipeline does)
  sql        a question -> one read-only MySQL query on that manager's tables (the few-shot examples + variants)
  reply      a query result -> a warm 2-4 sentence answer that copies every number exactly (the Ollama persona)
  compare    period comparisons ("pona maasam vs indha maasam", "போன மாசம் இந்த மாசம் டிஃபரெண்ட்") with rupee / % figures
  voice      noisy speech-to-text (misheard Tamil-script words, typos, fillers, doubled punctuation) -> the right manager
  multi      several questions in one message -> one "manager: request" line each
  flow       inside a step-by-step change: is the reply an ANSWER, or a NEW request for which manager (no traps)
  kind       small talk / business advice / business question

No real figure from ziddu_db is put in an answer: replies use made-up numbers given in the input, so the model
learns to copy numbers, never to remember them. Real phrases come from the tests and the normalizer; the role
label of each real phrase is what the live rule engine does with it (model and poster / video services off,
every half-started change cancelled - nothing is written; the content checksum is compared before and after).
"""
from __future__ import annotations

import ast
import json
import os
import random
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "training" / "ziddu_tanglish_train.jsonl"
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SLM_NAMES_FILE", os.path.join(tempfile.gettempdir(), "slm_dataset_names.json"))
os.environ.setdefault("SLM_UNRECOGNIZED_LOG", os.path.join(tempfile.gettempdir(), "slm_dataset_unrecognized.jsonl"))

ROLES = ["secretary", "hr", "sales", "accounting", "admin"]
ROLE_DESC = {
    "secretary": "Personal Secretary - shop profile (address, timings), menu (dishes, prices, add / edit / remove), "
                 "offers, posts, offer posters and videos",
    "hr": "HR Manager - staff, attendance, leave, job posts, applicants, interviews, hiring, layoffs",
    "sales": "Sales Manager - sales, bills, orders, top-selling dishes, customers, reviews",
    "accounting": "Accounting Manager - pending / paid bills, collections by UPI / cash, salaries, payments, subscription",
    "admin": "Admin Manager - verification, subscription plan, followers, walk-ins, shares, profile visits",
}
I_ROUTE = ("You are the Ziddu vendor assistant. A restaurant owner wrote this message in Tamil, Tanglish or English. "
           "Which manager handles it? Answer with one word: secretary, hr, sales, accounting or admin.\n"
           + "\n".join(f"- {r}: {d}" for r, d in ROLE_DESC.items()))
I_TRANSLATE = ("Translate the restaurant owner's message (Tamil, or Tanglish = Tamil in English letters) into one "
               "plain-English question or request about their own business. Keep dish names, people's names and "
               "numbers exactly. Output only the English.")
I_NORMALIZE = ("This is speech-to-text output in Tamil script. Write it in Tanglish (Tamil in English letters), "
               "with English loanwords (staff, bill, offer, poster, menu, price ...) spelled in English. Keep pure "
               "Tamil words as they are spoken.")
I_SQL = ("Write ONE read-only MySQL SELECT for the restaurant owner's question, using only the {role} manager's "
         "tables. Paid bills are payment_status IN ('paid', 'success'). Output only the SQL.")
I_REPLY = ("You are a warm, trusted business partner of a small restaurant owner. Answer the question from the "
           "query result only, in {lang}. Key fact first, then at most one helpful next step. 2-4 short sentences "
           "that sound natural read aloud. Copy every number exactly; never write a number that is not in the result.")
LANG_NAME = {"en": "English", "ta": "Tamil", "tanglish": "Tanglish (Tamil in English letters)"}

rng = random.Random(20261224)
rows: list[dict] = []
seen: set[tuple[str, str]] = set()


def add(instruction: str, inp: str, out: str) -> None:
    inp, out = (inp or "").strip(), (out or "").strip()
    # the flow rows differ only after the first 40 characters (the question being answered): keep them apart
    key = (instruction if instruction.startswith("The assistant is in the middle") else instruction[:40], inp.lower())
    if not inp or not out or key in seen:
        return
    seen.add(key)
    rows.append({"instruction": instruction, "input": inp, "output": out})


# =================================================================== 1. real phrases from the tests
def _strings_in(node) -> list[str]:
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def test_phrases() -> list[tuple[str, str]]:
    """(phrase, role the test asked it in)."""
    found: list[tuple[str, str]] = []
    edge = ast.parse((ROOT / "tests" / "test_edge_cases.py").read_text(encoding="utf-8"))
    menu_flows = next((n.value for n in ast.walk(edge) if isinstance(n, ast.Assign)
                       and any(getattr(t, "id", "") == "MENU_FLOWS" for t in n.targets)), None)
    if menu_flows is not None:
        found += [(e.elts[0].value, "secretary") for e in menu_flows.elts
                  if isinstance(e, ast.Tuple) and isinstance(e.elts[0], ast.Constant) and isinstance(e.elts[0].value, str)]
    for y in ast.walk(edge):
        if isinstance(y, ast.Yield) and isinstance(y.value, ast.Tuple) and len(y.value.elts) == 3:
            role = y.value.elts[1]
            if isinstance(role, ast.Constant) and role.value in ROLES and isinstance(y.value.elts[2], ast.List):
                for step in y.value.elts[2].elts:
                    if isinstance(step, ast.Tuple) and isinstance(step.elts[0], ast.Constant) and isinstance(step.elts[0].value, str):
                        found.append((step.elts[0].value, role.value))
    audit = ast.parse((ROOT / "tests" / "final_250_audit.py").read_text(encoding="utf-8"))
    names = {"S": "secretary", "HR": "hr", "SA": "sales", "AC": "accounting", "AD": "admin"}
    for c in ast.walk(audit):
        if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "add" and len(c.args) >= 2 \
                and getattr(c.args[0], "id", "") in names:
            msgs = c.args[1]
            texts = [msgs.value] if isinstance(msgs, ast.Constant) else _strings_in(msgs)
            found += [(t, names[c.args[0].id]) for t in texts if isinstance(t, str)]
    hr = ast.parse((ROOT / "tests" / "test_hr_editor.py").read_text(encoding="utf-8"))
    for c in ast.walk(hr):
        if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "chat":
            found += [(a.value, "hr") for a in c.args[1:] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    keep = []
    for t, r in found:
        t = t.strip()
        # flow answers ("no", "80", "Tiffin") and test plumbing are not messages that pick a manager
        if len(t.split()) < 2 or re.fullmatch(r"[\d\s.,:/-]+", t) or len(t) > 160 or "||" in t:
            continue
        keep.append((t, r))
    return keep


def _checksum(cur) -> tuple:
    tables = ("menu_items", "offers", "staff", "attendance", "hiring_posts", "applicants", "employees", "bills",
              "employment_progress", "employee_layoff", "vendors", "posts")
    cur.execute("CHECKSUM TABLE " + ", ".join(tables))
    return tuple(cur.fetchall())


def label_with_rules(phrases: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Ask each phrase in its tab with the live rules; a hand-over names the right manager. Refusals are dropped."""
    import pymysql
    import config as C
    import language as L
    import media_bridge
    import secretary as S

    def off(*a, **k):
        raise RuntimeError("off while building the dataset")
    S.model_online = lambda: False
    S.chat = off
    for name in ("create_offer_poster", "create_offer_video", "refresh_poster"):
        setattr(media_bridge.MediaBridge, name, off)
    root = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER, password=C.ADMIN_PASSWORD,
                           database=C.DB_NAME, autocommit=True)
    with root.cursor() as cur:
        before = _checksum(cur)
    agents = {r: S.Secretary(2, r) for r in ROLES}
    out = []
    skip = re.compile(r"clarify|off_topic|only_|read_only|greeting|name|unknown|cannot|thanks|bye|help", re.I)
    for text, role in phrases:
        s = agents[role]
        s._next = None
        try:
            s.ask(text)
        except Exception:
            continue
        finally:
            try:
                s._cancel_all()
            except Exception:
                pass
        fixed = L.last_fixed()
        target = s.switch_to or role
        if s.switch_to is None and fixed and skip.search(fixed[0]):
            continue
        out.append((text, target))
    with root.cursor() as cur:
        after = _checksum(cur)
    if before != after:
        raise SystemExit("ziddu_db changed while labelling - stopping (nothing written)")
    print(f"  labelled {len(out)} real phrases with the live rules; ziddu_db unchanged")
    return out


# =================================================================== 2. paraphrases (templates)
DISHES = ["Chicken Biryani", "Mutton Biryani", "Parotta", "Masala Dosa", "Idli", "Chicken 65", "Veg Fried Rice",
          "Filter Coffee", "Paneer Butter Masala", "Fish Fry", "Egg Biryani", "Ghee Roast", "Pongal", "Vada"]
PEOPLE = ["Arun", "Kumar", "Priya", "Selvi", "Ravi", "Meena", "Karthik", "Lakshmi", "Murugan", "Divya"]
JOBS = ["cook", "waiter", "cashier", "cleaner", "delivery boy", "biryani master", "manager", "helper"]
TIMES = [("inniku", "today"), ("innaiku", "today"), ("nethu", "yesterday"), ("indha maasam", "this month"),
         ("pona maasam", "last month"), ("indha vaaram", "this week"), ("pona vaaram", "last week"),
         ("motham", "in total"), ("ivlo naal", "so far")]
END = ["", "", "", " boss", " da", " sollu", " konjam sollu", " paathu sollu", " pa", " sollunga"]

# (role, english template, [tanglish templates]); {t}/{T} = Tanglish / English time, {d} dish, {p} person, {j} job, {n} number
TEMPLATES = [
    # ---- sales
    ("sales", "What are my sales {T}?", ["{t} sales evlo", "{t} kalla evlo", "{t} galla evlo", "{t} evlo vithurukku",
                                         "{t} varumanam evlo", "{t} business eppadi pochu", "{t} evlo kaasu vandhuchu",
                                         "{t} evlo bill pottom", "{t} total sales enna", "{t} sales report kaattu"]),
    ("sales", "How many bills / orders {T}?", ["{t} ethana bill", "{t} evlo orders vandhuchu", "{t} ethana order",
                                               "{t} bills count enna", "{t} evlo per vaangunanga"]),
    ("sales", "Which dishes sold the most {T}?", ["{t} edhu adhigama vithuchu", "{t} top selling dish enna",
                                                  "{t} nalla poradhu edhu", "{t} customers adhigam vaangunadhu edhu",
                                                  "{t} best seller edhu", "{t} famous dish edhu"]),
    ("sales", "Which dishes sold the least {T}?", ["{t} kammiya vithadhu edhu", "{t} yaarum vaangaadha dish edhu",
                                                   "{t} poga matengudhu edhu"]),
    ("sales", "How many {d} were sold {T}?", ["{t} {d} evlo vithuchu", "{d} {t} ethana plate pochu",
                                             "{t} {d} evlo sale aachu", "{d} {t} evlo poyirukku"]),
    ("sales", "Show my latest reviews.", ["latest reviews kaattu", "customers enna solraanga", "review ellam kaattu",
                                          "puthu review edhavadhu vandhucha", "customer feedback enna"]),
    ("sales", "What is my average rating?", ["rating evlo", "en kadai rating enna", "evlo star vaanguirukkom",
                                             "average rating sollu"]),
    ("sales", "How many online orders {T}?", ["{t} online la evlo order", "{t} swiggy zomato order evlo",
                                              "{t} online sales evlo"]),
    ("sales", "What are my peak sales hours?", ["endha neram adhigam sales", "rush time eppo", "busy hour edhu",
                                                "endha time customers adhigam varaanga"]),
    ("sales", "Compare this month's sales with last month.", ["indha maasam vs pona maasam sales",
                                                              "pona maasatha vida indha maasam eppadi",
                                                              "sales koodirucha kammiyaacha"]),
    ("sales", "How many repeat customers do I have?", ["thirumba thirumba varra customers evlo", "repeat customers evlo",
                                                       "regular customers ethana peru"]),
    # ---- hr
    ("hr", "How many staff do I have?", ["aalu ethana peru irukkanga", "staff evlo peru", "kadai la ethana per velai paakuraanga",
                                         "namma kitta evlo staff", "velaikku ethana peru irukkanga", "motham staff evlo"]),
    ("hr", "Who came to work {T}?", ["{t} ethana peru vanthurukanga", "{t} yaaru yaaru vandhanga", "{t} attendance enna",
                                     "{t} yaaru velaikku vandhaanga", "{t} present yaaru"]),
    ("hr", "Who did not come {T}?", ["{t} yaaru varala", "{t} yaaru leave", "{t} absent yaaru", "{t} yaaru leave eduthaanga"]),
    ("hr", "Mark {p} on leave {T}.", ["{p} ku {t} leave podu", "{p} {t} leave nu mark pannu", "{p} {t} varala leave podu"]),
    ("hr", "Show my staff list.", ["staff list kaattu", "yaaru yaaru velai paakuraanga", "staff peru ellam sollu",
                                   "en staff list enna"]),
    ("hr", "Post a job for a {j}.", ["oru {j} venum job post podu", "{j} ku aal venum", "{j} vela ku post podu",
                                     "puthusa oru {j} edukkanum"]),
    ("hr", "Who applied for the {j} job?", ["{j} job ku yaaru apply pannirukkanga", "{j} ku evlo applications vandhuchu",
                                            "{j} post ku candidates yaaru"]),
    ("hr", "How many days did {p} come {T}?", ["{p} {t} ethana naal vandhaan", "{p} {t} evlo naal vandhaanga",
                                               "{p} attendance {t} enna"]),
    ("hr", "Who comes late most often?", ["yaaru late ah varaanga", "late comers yaaru", "thinamum late yaaru"]),
    ("hr", "Schedule an interview for {p}.", ["{p} ku interview vai", "{p} ku interview fix pannu",
                                              "{p} ah interview ku kooppidu"]),
    # ---- accounting
    ("accounting", "How much salary is still due?", ["sambalam evlo baaki", "salary evlo kudukkanum", "baaki sambalam evlo",
                                                     "staff ku evlo kaasu tharanum", "salary pending evlo"]),
    ("accounting", "How much salary should I pay {p}?", ["{p} ku sambalam evlo", "{p} ku evlo kudukkanum",
                                                         "{p} salary evlo baaki"]),
    ("accounting", "How much money is pending from bills?", ["pending kaasu evlo", "vara vendiya kaasu evlo",
                                                             "pending bills evlo", "innum varaadha amount evlo",
                                                             "kadan evlo nikkudhu"]),
    ("accounting", "How much came by UPI {T}?", ["{t} UPI la evlo vandhuchu", "{t} GPay la evlo", "{t} online payment evlo"]),
    ("accounting", "How much came in cash {T}?", ["{t} cash la evlo", "{t} kaasa evlo vandhuchu", "{t} cash collection evlo"]),
    ("accounting", "Show the accounts summary.", ["kanakku summary kaattu", "accounts eppadi irukku", "full kanakku sollu",
                                                  "varavu selavu summary"]),
    ("accounting", "How much did I pay for the subscription?", ["subscription ku evlo kattinom", "Ziddu ku evlo kattirukkom",
                                                                "plan ku evlo pay pannom"]),
    ("accounting", "What salary payments were made {T}?", ["{t} salary yaarukku kuduthom", "{t} sambalam kuduthadhu evlo",
                                                           "{t} staff payment history"]),
    # ---- admin
    ("admin", "Is my business verified?", ["en kadai verified ah", "verification aagiducha", "namma shop verify aacha",
                                           "verified tick vandhucha"]),
    ("admin", "How many followers do I have?", ["evlo followers irukkanga", "follow pannravanga evlo", "followers count enna"]),
    ("admin", "How many walk-ins {T}?", ["{t} evlo walk-in", "{t} kadaikku ethana per nera vandhanga", "{t} walk in count"]),
    ("admin", "How many profile visits {T}?", ["{t} profile ah evlo per paathanga", "{t} profile visits evlo",
                                               "{t} evlo per en page paathanga"]),
    ("admin", "When does my plan end?", ["en plan eppo mudiyum", "subscription eppo expire aagum", "plan la evlo naal baaki",
                                         "plan validity enna"]),
    ("admin", "How complete is my profile?", ["profile complete ah", "profile la enna missing", "profile status enna"]),
    ("admin", "How many shares {T}?", ["{t} evlo share aachu", "{t} share count enna", "{t} ethana per share pannanga"]),
    # ---- secretary
    ("secretary", "Is my shop open tomorrow?", ["naalaikku kadai irukaa", "naalaiku kadai open ah", "naalai thirakkuma",
                                                "naalaikku leave ah"]),
    ("secretary", "Is my shop open today?", ["inniku kadai irukaa", "inniku open ah", "inniku kadai thirakkuma"]),
    ("secretary", "What are my shop timings?", ["kadai timing enna", "evlo manikku thirakkum", "kadai eppo moodum",
                                                "working hours enna"]),
    ("secretary", "What is my shop address?", ["kadai address enna", "en kadai enga irukku", "location anuppu", "map link kudu"]),
    ("secretary", "What is the price of {d}?", ["{d} price evlo", "{d} vilai enna", "{d} evlo rupees", "{d} rate enna"]),
    ("secretary", "Change the price of {d} to Rs.{n}.", ["{d} price maathu {n}", "{d} price {n} ah maathu",
                                                         "{d} vilai {n} rupees ah podu", "{d} rate {n} nu update pannu"]),
    ("secretary", "Add {d} to the menu at Rs.{n}.", ["{d} {n} rupees ku add pannu", "menu la {d} serthu vidu {n}",
                                                     "puthu dish {d} {n} ku podu"]),
    ("secretary", "Mark {d} as out of stock.", ["{d} stock illa", "{d} theernjuduchu", "{d} out of stock nu podu",
                                                "{d} inniku illa nu mark pannu"]),
    ("secretary", "Remove {d} from the menu.", ["{d} ah menu la irundhu eduthudu", "{d} remove pannu", "{d} ini venaam"]),
    ("secretary", "Create an offer poster for {d}.", ["oru offer poster podu", "{d} ku offer poster podu",
                                                      "{d} ku oru poster ready pannu", "{d} offer poster venum",
                                                      "{d} ku discount poster create pannu"]),
    ("secretary", "Create an offer poster for {d} with {n}% off.", ["{d} ku {n}% offer poster podu",
                                                                    "{d} {n} percent kammi pannu poster podu",
                                                                    "{d} ku {n}% discount poster venum"]),
    ("secretary", "Create an offer video for {d}.", ["{d} ku video podu", "{d} ku oru reel ready pannu",
                                                     "{d} offer video create pannu"]),
    ("secretary", "Show my active offers.", ["ippo enna offer odudhu", "active offers enna", "offer edhavadhu irukka"]),
    ("secretary", "Show my menu.", ["menu kaattu", "en menu la enna irukku", "dishes list kaattu", "ella dishes um sollu"]),
]


def fill(t: str, slot: dict) -> str:
    return t.format(**slot)


def paraphrases() -> list[tuple[str, str, str]]:
    """(role, tanglish, english) - every template form at least once, with time / dish / person variants."""
    out = []
    for role, en, forms in TEMPLATES:
        need = 30 if "{t}" in " ".join(forms) else 18
        for k in range(need):
            form = forms[k % len(forms)]
            t, T = TIMES[rng.randrange(len(TIMES))]
            slot = {"t": t, "T": T, "d": rng.choice(DISHES), "p": rng.choice(PEOPLE), "j": rng.choice(JOBS),
                    "n": rng.choice([10, 15, 20, 25, 30, 50, 80, 99, 120, 150, 180, 220, 250])}
            if "%" in form:
                slot["n"] = rng.choice([10, 15, 20, 25, 30, 40, 50])
            tg = fill(form, slot) + rng.choice(END)
            tg = re.sub(r"\s+", " ", tg).strip()
            if rng.random() < 0.15:
                tg = tg[0].upper() + tg[1:]
            eng = fill(en, slot).replace(" in total", "").replace(" so far", " so far")
            out.append((role, tg, eng))
    return out


# =================================================================== 3. Tamil script (normalizer)
def tamil_script_rows() -> None:
    import tanglish_normalizer as N
    frames = ["{w} காட்டு", "{w} எவ்வளவு", "இன்னைக்கு {w} எவ்வளவு", "{w} போடு", "எனக்கு {w} வேணும்", "{w} லிஸ்ட் காட்டு",
              "{w} கிரியேட் பண்ணு", "{w} இருக்கா"]
    words = list(N.TA_LOANWORDS) + list(getattr(N, "TA_MISHEARD", {}))
    for i, w in enumerate(words):
        for f in (frames[i % len(frames)], frames[(i * 3 + 1) % len(frames)]):
            src = f.format(w=w)
            tg = N.from_tamil_script(src)
            if tg and tg != src and not re.search(r"[\u0B80-\u0BFF]", tg):
                add(I_NORMALIZE, src, tg)
    for src in ["எனக்கு ஆஃபர் போஸ்டர் கிரியேட் பண்ணு", "ஸ்டாஃப் லிஸ்ட் காட்டு", "இன்னைக்கு சேல்ஸ் எவ்வளவு",
                "சிக்கன் பிரியாணி ப்ரைஸ் மாத்து", "பெண்டிங் பில்ஸ் காட்டு", "மெனு காட்டு", "வீடியோ போடு",
                "அட்டெண்டன்ஸ் போடு", "சாலரி எவ்வளவு", "ஃபாலோவர்ஸ் எவ்வளவு"]:
        tg = N.from_tamil_script(src)
        if tg and not re.search(r"[\u0B80-\u0BFF]", tg):
            add(I_NORMALIZE, src, tg)


# =================================================================== 4. SQL (the tested few-shot examples)
def sql_rows() -> None:
    import secretary as S
    for role, pairs in S.ROLE_SQL_EXAMPLES.items():
        for q, sql in pairs:
            add(I_SQL.format(role=role), q, sql)
    paid = "payment_status IN ('paid', 'success')"
    when = {"inniku": "DATE(created_at) = CURDATE()", "nethu": "DATE(created_at) = CURDATE() - INTERVAL 1 DAY",
            "indha maasam": "created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')",
            "indha vaaram": "YEARWEEK(created_at, 1) = YEARWEEK(CURDATE(), 1)"}
    for t, cond in when.items():
        for q in (f"{t} sales evlo", f"{t} kalla evlo", f"{t} evlo bill pottom"):
            add(I_SQL.format(role="sales"), q, f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales "
                                               f"FROM bills WHERE {paid} AND {cond}")
        add(I_SQL.format(role="accounting"), f"{t} UPI la evlo vandhuchu",
            f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills WHERE {paid} "
            f"AND payment_method = 'UPI' AND {cond}")
        add(I_SQL.format(role="admin"), f"{t} walk-ins evlo", f"SELECT COUNT(*) AS walkins FROM walkin WHERE {cond}")


# =================================================================== 5. warm replies (made-up numbers only)
def _m(v: float) -> str:
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def reply_rows(n: int = 180) -> None:
    for k in range(n):
        lang = ["tanglish", "en", "ta"][k % 3]
        kind = k % 6
        b, s = rng.randint(3, 140), rng.choice([1840, 4520, 7360, 12450, 18999.5, 25300, 70196, 9617.5, 3310])
        if kind == 0:   # sales today
            q = {"tanglish": "inniku sales evlo", "en": "What are my sales today?", "ta": "இன்று விற்பனை எவ்வளவு?"}[lang]
            res = f"bills | total_sales\n{b} | {s}"
            a = {"tanglish": f"Inniku idhuvaraikkum {b} bills moolam Rs.{_m(s)} sales aagirukku boss! Nalla poyittu irukku. "
                             "Innum boost panna oru offer poster podalama?",
                 "en": f"You've made Rs.{_m(s)} from {b} bills today - nice going! Shall we put up an offer poster to keep it up?",
                 "ta": f"இன்று இதுவரை {b} பில்கள் மூலம் ரூ.{_m(s)} விற்பனை ஆகியிருக்கு! இன்னும் அதிகரிக்க ஒரு ஆஃபர் போஸ்டர் போடலாமா?"}[lang]
        elif kind == 1:  # staff
            n_, c = rng.randint(3, 15), 0
            c = rng.randint(1, n_)
            q = {"tanglish": "inniku ethana peru vandhanga", "en": "How many staff came today?", "ta": "இன்று எத்தனை பேர் வந்தார்கள்?"}[lang]
            res = f"staff | came_today\n{n_} | {c}"
            a = {"tanglish": f"Unga {n_} staff la inniku {c} peru vandhirukkanga. Yaarukavadhu leave mark pannava?",
                 "en": f"{c} of your {n_} staff came in today. Shall I mark leave for anyone?",
                 "ta": f"உங்கள் {n_} ஊழியர்களில் இன்று {c} பேர் வந்துள்ளனர். யாருக்காவது விடுப்பு பதிவு செய்யட்டுமா?"}[lang]
        elif kind == 2:  # pending
            q = {"tanglish": "pending kaasu evlo", "en": "How much is pending?", "ta": "நிலுவை தொகை எவ்வளவு?"}[lang]
            res = f"pending_bills | pending_amount\n{b} | {s}"
            a = {"tanglish": f"Ippo {b} bills pending-la irukku - motham Rs.{_m(s)} vara vendiyadhu irukku. Pending list kaattava?",
                 "en": f"{b} bills are still pending, worth Rs.{_m(s)} in total. Shall I show you the list?",
                 "ta": f"இப்போது {b} பில்கள் நிலுவையில் உள்ளன - மொத்தம் ரூ.{_m(s)} வர வேண்டியுள்ளது. பட்டியலைக் காட்டட்டுமா?"}[lang]
        elif kind == 3:  # top dish
            d, qn = rng.choice(DISHES), rng.randint(5, 200)
            q = {"tanglish": "edhu adhigama vithuchu", "en": "Which dish sells the most?", "ta": "எது அதிகம் விற்றது?"}[lang]
            res = f"product_name | sold\n{d} | {qn}"
            a = {"tanglish": f"{d} dhaan unga star dish boss - {qn} vithurukku! Adhukku oru offer poster pottaa innum pogum.",
                 "en": f"{d} is your star dish with {qn} sold! An offer poster for it could bring even more orders.",
                 "ta": f"{d} தான் உங்கள் சிறந்த உணவு - {qn} விற்பனை! அதற்கு ஒரு ஆஃபர் போஸ்டர் போட்டால் இன்னும் விற்கும்."}[lang]
        elif kind == 4:  # followers
            f_ = rng.randint(0, 900)
            q = {"tanglish": "evlo followers", "en": "How many followers do I have?", "ta": "எத்தனை பின்தொடர்பவர்கள்?"}[lang]
            res = f"followers\n{f_}"
            a = {"tanglish": f"Unga kadai-ku {f_} followers irukkanga! Puthu post pottaa avangalukku ellam theriyum.",
                 "en": f"You have {f_} followers! A fresh post will reach all of them.",
                 "ta": f"உங்கள் கடைக்கு {f_} பின்தொடர்பவர்கள் உள்ளனர்! புதிய பதிவு போட்டால் அனைவருக்கும் தெரியும்."}[lang]
        else:           # nothing found
            q = {"tanglish": "nethu sales evlo", "en": "What were my sales yesterday?", "ta": "நேற்று விற்பனை எவ்வளவு?"}[lang]
            res = "bills | total_sales\n0 | 0"
            a = {"tanglish": "Nethu bills edhuvum register aagala boss (0 bills, Rs.0). Inniku oru offer pottu customers-ah kooppidalama?",
                 "en": "There were no bills yesterday (0 bills, Rs.0). Shall we run an offer today to bring customers in?",
                 "ta": "நேற்று பில்கள் எதுவும் இல்லை (0 பில்கள், ரூ.0). இன்று ஒரு ஆஃபர் போட்டு வாடிக்கையாளர்களை அழைக்கலாமா?"}[lang]
        add(I_REPLY.format(lang=LANG_NAME[lang]), f"Question: {q}\nQuery result:\n{res}", a)



# =================================================================== 6. period comparisons
PERIODS = [  # (tanglish, tamil, english)
    ("inniku", "இன்னைக்கு", "today"), ("nethu", "நேத்து", "yesterday"), ("indha maasam", "இந்த மாசம்", "this month"),
    ("pona maasam", "போன மாசம்", "last month"), ("indha vaaram", "இந்த வாரம்", "this week"),
    ("pona vaaram", "போன வாரம்", "last week")]
PAIRS = [(0, 1), (2, 3), (4, 5), (1, 0), (3, 2), (5, 4)]
CMP_TG = ["{a} vs {b} sales", "{a} vs {b} evlo difference", "{b} vida {a} sales eppadi", "{a} {b} compare pannu",
          "{b} ah vida {a} koodirucha kammiyaacha", "{a} matrum {b} sales difference enna", "{b} {a} evlo different varudhu",
          "{a} vs {b} evlo vithuchu", "{a} {b} kalla compare pannu", "{b} vs {a} bills evlo"]
CMP_TA = ["{b} {a} எவ்வளவு டிஃபரெண்ட் வருது", "{a} {b} சேல்ஸ் வித்தியாசம் எவ்வளவு", "{b} விட {a} விற்பனை எப்படி",
          "{a} மற்றும் {b} விற்பனை ஒப்பிடு", "{b} {a} சேல்ஸ் கம்பேர் பண்ணு"]
CMP_EN = ["{A} vs {B} sales", "Compare {A} with {B}", "How did {A} do compared with {B}?",
          "What is the difference between {A} and {B} sales?", "Are sales up or down {A} compared to {B}?"]


def comparison_rows() -> None:
    for i, j in PAIRS:
        a, b = PERIODS[i], PERIODS[j]
        slot = {"a": a[0], "b": b[0], "A": a[2], "B": b[2]}
        eng = f"Compare my sales {a[2]} with {b[2]}: the rupee difference, the percentage change and the bill counts."
        for f in CMP_TG:
            q = f.format(**slot) + rng.choice(END)
            add(I_ROUTE, q, "sales")
            add(I_TRANSLATE, q, eng)
        for f in CMP_TA:
            q = f.format(a=a[1], b=b[1])
            add(I_ROUTE, q, "sales")
            add(I_TRANSLATE, q, eng)
        for f in CMP_EN:
            add(I_ROUTE, f.format(**slot), "sales")
    # warm comparison replies with the figures given in the input (difference and percentage worked out here)
    for k in range(240):
        i, j = PAIRS[k % len(PAIRS)]
        a, b = PERIODS[i], PERIODS[j]
        lang = ["tanglish", "en", "ta"][k % 3]
        nb, ob = rng.randint(0, 60), rng.randint(1, 60)
        ns, os_ = round(nb * rng.uniform(150, 900)), round(ob * rng.uniform(150, 900))
        if i % 2:                       # PERIODS: even index = the newer period of its pair (today, this month, this week)
            nb, ob, ns, os_ = ob, nb, os_, ns
        new, old = (a, b) if i % 2 == 0 else (b, a)
        n_new, n_old, s_new, s_old = (nb, ob, ns, os_) if i % 2 == 0 else (ob, nb, os_, ns)
        if not s_old:
            s_old, n_old = 500, 1
            if i % 2 == 0:
                os_, ob = 500, 1
            else:
                ns, nb = 500, 1
        diff, pct = s_new - s_old, abs(s_new - s_old) / s_old * 100
        up = diff >= 0
        q = {"tanglish": f"{a[0]} vs {b[0]} sales", "en": f"{a[2]} vs {b[2]} sales", "ta": f"{b[1]} {a[1]} எவ்வளவு டிஃபரெண்ட்"}[lang]
        res = f"period | bills | total_sales\n{a[2]} | {nb} | {ns}\n{b[2]} | {ob} | {os_}"
        ans = {"tanglish": f"{a[0].capitalize()}: {nb} bills, Rs.{_m(ns)}. {b[0].capitalize()}: {ob} bills, Rs.{_m(os_)}. "
                           f"{old[0]} vida {new[0]} Rs.{_m(abs(diff))} {'adhigam' if up else 'kammi'} ({pct:.1f}% {'up' if up else 'down'}).",
               "en": f"{a[2].capitalize()}: {nb} bills, Rs.{_m(ns)}; {b[2]}: {ob} bills, Rs.{_m(os_)}. "
                     f"{new[2].capitalize()} is {'up' if up else 'down'} Rs.{_m(abs(diff))} ({pct:.1f}%) on {old[2]}.",
               "ta": f"{a[1]}: {nb} பில்கள், ரூ.{_m(ns)}; {b[1]}: {ob} பில்கள், ரூ.{_m(os_)}. "
                     f"{old[1]}-ஐ விட {new[1]} ரூ.{_m(abs(diff))} {'அதிகம்' if up else 'குறைவு'} ({pct:.1f}%)."}[lang]
        add(I_REPLY.format(lang=LANG_NAME[lang]) + " The difference and percentage are given; copy them.",
            f"Question: {q}\nQuery result:\n{res}\ndifference ({new[2]} - {old[2]}): {diff:+} ({pct:.1f}%)", ans)


# =================================================================== 7. noisy voice transcription
# what speech-to-text really writes: misheard Tamil-script words, dropped spaces, fillers, doubled punctuation
MISHEARD_TA = [("சேலை இருக்கு எவ்வளவு", "sales"), ("சாலா எவ்வளவு", "sales"), ("இன்னைக்கு சேலை எவ்வளவு", "sales"),
               ("ஆஃப்டர் போடு", "secretary"), ("ஆப்டர் போஸ்டர் போடு", "secretary"), ("வெண்டர் ஐடி என்ன", "admin"),
               ("பண்டாரம் ஐடி என்ன", "admin"), ("ஸ்டாப் லிஸ்ட் காட்டு", "hr"), ("சாலரி எவ்வளவு", "accounting"),
               ("பெண்டிங் பில்ஸ் எவ்வளவு", "accounting"), ("எத்தனை பேரு இருக்காங்க", "hr"), ("நியாரு", "secretary"),
               ("இன்றுக்கு யார் வரலை", "hr"), ("போன மாசம் இந்த மாசம் டிஃபரெண்ட்", "sales"),
               ("கேஷ் எவ்வளவு வந்துச்சு", "accounting"), ("மெனு காட்டு", "secretary"), ("ஃபாலோவர்ஸ் எவ்வளவு", "admin")]
FILLERS = ["", "", "umm ", "aaa ", "hmm ", "ok ", "sari ", "boss ", "hello ", "anna "]
NOISE = [lambda q: q, lambda q: q + "...", lambda q: q + " ??", lambda q: q.replace(" ", "", 1),
         lambda q: q.upper(), lambda q: q + " .", lambda q: q.lower() + "?", lambda q: "\"" + q + "\""]
TYPO = {"evlo": ["evalo", "yevlo", "evvalo", "evlov"], "sales": ["sales", "sels", "saels", "sale"],
        "staff": ["staf", "stuff", "staaf"], "inniku": ["iniku", "innaiku", "inikku", "innikki"],
        "pending": ["pendig", "pending", "pendng"], "offer": ["ofer", "offar", "aafer", "after"],
        "salary": ["salari", "salery", "sallary"], "followers": ["folowers", "fallowers", "followrs"]}


def voice_rows() -> None:
    import tanglish_normalizer as N
    for src, role in MISHEARD_TA:
        add(I_ROUTE, src, role)
        clean = N.phonetic(src)
        tg = N.from_tamil_script(clean)
        if tg and not re.search(r"[\u0B80-\u0BFF]", tg):
            add(I_NORMALIZE, src, tg)
    base = [(tg, role) for role, _, forms in TEMPLATES for tg in forms if "{" not in tg]
    for k in range(900):
        tg, role = base[k % len(base)]
        words = tg.split()
        words = [rng.choice(TYPO[w]) if w in TYPO and rng.random() < 0.6 else w for w in words]
        q = rng.choice(FILLERS) + " ".join(words)
        q = rng.choice(NOISE)(q).strip()
        add(I_ROUTE, q, role)


# =================================================================== 8. several questions in one message
I_MULTI = ("The restaurant owner asked several things in one message. Split it into separate requests, one per line, "
           "each as 'manager: request in plain English'. Managers: secretary, hr, sales, accounting, admin.")
SINGLE = [("sales", "inniku sales evlo", "What are my sales today?"), ("hr", "staff ethana peru", "How many staff do I have?"),
          ("accounting", "pending bills evlo", "How much money is pending from bills?"),
          ("admin", "followers evlo", "How many followers do I have?"), ("secretary", "kadai timing enna", "What are my shop timings?"),
          ("hr", "inniku yaaru varala", "Who did not come today?"), ("sales", "top selling dish edhu", "Which dish sells the most?"),
          ("accounting", "salary evlo baaki", "How much salary is still due?"), ("admin", "plan eppo mudiyum", "When does my plan end?"),
          ("secretary", "active offers enna", "Show my active offers."), ("sales", "nethu evlo bill", "How many bills yesterday?"),
          ("secretary", "menu kaattu", "Show my menu."), ("hr", "cook job ku yaaru apply pannanga", "Who applied for the cook job?")]
JOIN = [" and ", " apram ", " matrum ", ", ", " also ", " kooda ", " - "]


def multi_rows() -> None:
    for k in range(420):
        a, b = rng.sample(SINGLE, 2)
        parts = [a, b] + ([rng.choice([x for x in SINGLE if x not in (a, b)])] if k % 4 == 0 else [])
        q = parts[0][1]
        for x in parts[1:]:
            q += rng.choice(JOIN) + x[1]
        add(I_MULTI, q + rng.choice(END), "\n".join(f"{r}: {e}" for r, _, e in parts))


# =================================================================== 9. answer, or a new request? (no flow traps)
I_FLOW = ("The assistant is in the middle of a step-by-step change and asked: \"{ask}\". Is the owner's reply an "
          "answer to that question, or a new request? Output ANSWER, or NEW: <manager> (secretary, hr, sales, "
          "accounting, admin).")
FLOW_ASKS = [("Masala Dosa oda vilai evlo (rupees la)?", ["120", "Rs.80", "90 rupees", "150 vechikalaam"]),
             ("'Paneer Tikka' unga menu la illa. Add pannava? (Yes / No)", ["yes", "aama", "no", "venam", "cancel", "Paneer Biryani"]),
             ("Endha dish ku offer podanum?", ["Chicken Biryani", "Masala Dosa", "parotta ku", "Veg Biryani"]),
             ("Enna offer poda poringa? (Example: 20% Off, Rs.50 Off, Buy 1 Get 1)", ["20% off", "Rs.50 off", "buy 1 get 1", "15 percent"]),
             ("Masala Dosa ah entha category la add pannanum?", ["Tiffin", "Main Course", "2", "Starters"]),
             ("Whom should I lay off? Please say the name.", ["Arun", "Raashid", "Rif"]),
             ("Cook ku salary evlo?", ["15000 maasam", "600 naal ku", "12000"])]
NEW_REQ = [(q, r) for r, q, _ in SINGLE] + [("offer create pannu", "secretary"), ("staff list", "hr"),
                                           ("today sales evlo", "sales"), ("இன்று சேல்ஸ் எவ்வளவு?", "sales"),
                                           ("indha maasam vs pona maasam", "sales"), ("vendor id enna", "admin")]


def flow_rows() -> None:
    for ask, answers in FLOW_ASKS:
        for a in answers:
            add(I_FLOW.format(ask=ask), a, "ANSWER")
        for q, r in rng.sample(NEW_REQ, min(len(NEW_REQ), 14)):
            add(I_FLOW.format(ask=ask), q, f"NEW: {r}")


# =================================================================== 10. pure Tamil questions (routing + translation)
TAMIL_Q = [
    ("sales", "இன்று விற்பனை எவ்வளவு?", "What are my sales today?"), ("sales", "நேற்று எத்தனை பில்கள்?", "How many bills yesterday?"),
    ("sales", "அதிகம் விற்ற உணவு எது?", "Which dish sells the most?"), ("sales", "இந்த மாசம் எவ்வளவு வித்துச்சு", "What are my sales this month?"),
    ("sales", "கடைசி ரிவ்யூக்கள் காட்டு", "Show my latest reviews."), ("sales", "சராசரி ரேட்டிங் என்ன", "What is my average rating?"),
    ("hr", "எத்தனை ஊழியர்கள் உள்ளனர்?", "How many staff do I have?"), ("hr", "இன்று யார் வரவில்லை?", "Who did not come today?"),
    ("hr", "சமையல்காரர் வேலைக்கு யார் விண்ணப்பித்தார்கள்?", "Who applied for the cook job?"),
    ("hr", "ஊழியர் பட்டியல் காட்டு", "Show my staff list."),
    ("accounting", "நிலுவை தொகை எவ்வளவு?", "How much money is pending from bills?"),
    ("accounting", "இந்த மாசம் சம்பளம் எவ்வளவு கொடுத்தோம்", "What salary payments were made this month?"),
    ("accounting", "யுபிஐ மூலம் எவ்வளவு வந்தது?", "How much came by UPI?"),
    ("admin", "என் கடை சரிபார்க்கப்பட்டதா?", "Is my business verified?"), ("admin", "எத்தனை பின்தொடர்பவர்கள்?", "How many followers do I have?"),
    ("admin", "என் திட்டம் எப்போது முடியும்?", "When does my plan end?"),
    ("secretary", "கடை முகவரி என்ன?", "What is my shop address?"), ("secretary", "என் கடை எப்போ திறக்கும்", "What are my shop timings?"),
    ("secretary", "பிரியாணி விலை என்ன?", "What is the price of biryani?"), ("secretary", "மெனு காட்டு", "Show my menu."),
    ("secretary", "இப்போ என்ன ஆஃபர்", "Show my active offers."),
]
TA_END = ["", "", " சொல்லு", " சொல்லுங்க", " பா", " ங்க", " சார்"]


def tamil_rows() -> None:
    for k in range(3):
        for role, q, en in TAMIL_Q:
            v = q.rstrip("?") + TA_END[(k + len(q)) % len(TA_END)] + ("?" if k == 1 else "")
            add(I_ROUTE, v, role)
            add(I_TRANSLATE, v, en)


# =================================================================== 11. small talk and advice (never a refusal)
SMALL = [("eppadi irukka", "how"), ("எப்படி இருக்க", "how"), ("how are you", "how"), ("enna panra", "doing"),
         ("என்ன பண்ற", "doing"), ("what's up", "doing"), ("sapteengala", "ate"), ("சாப்டீங்களா", "ate"),
         ("nalla irukkiya", "how"), ("நல்லா இருக்கியா", "how"), ("சொல்லுப்பா", "tell"), ("hi da", "hello"),
         ("ஹலோ", "hello"), ("vanakkam", "hello"), ("good morning boss", "hello")]
ADVICE = ["sales kammiya irukku enna pannalam", "biryani ku offer pottaa eppadi irukkum", "which dish should I promote",
          "இதைப் போட்டா எப்படி இருக்கும்", "endha dish ku offer podalaam", "business improve panna enna pannalam",
          "what if I put an offer on parotta", "எந்த dish க்கு offer போடலாம்"]
I_KIND = ("Is the owner's message small talk (a greeting or 'how are you'), a request for a business idea, or a "
          "business question? Answer: smalltalk, advice or question.")


def chat_kind_rows() -> None:
    for q, _ in SMALL:
        for e in ("", " da", " boss", "?"):
            add(I_KIND, q + e, "smalltalk")
    for q in ADVICE:
        for e in ("", " boss", "?", " sollu"):
            add(I_KIND, q + e, "advice")
    for r, q, _ in SINGLE:
        add(I_KIND, q, "question")
        add(I_KIND, q + "?", "question")

# =================================================================== main
def main() -> None:
    use_db = "--no-db" not in sys.argv
    if use_db:
        try:
            real = label_with_rules(test_phrases())
        except SystemExit:
            raise
        except Exception as e:
            print(f"  (no labels from the rules: {e})")
            real = []
        for text, role in real:
            add(I_ROUTE, text, role)
    para = paraphrases()
    for role, tg, en in para:
        add(I_ROUTE, tg, role)
        add(I_TRANSLATE, tg, en)
    tamil_script_rows()
    sql_rows()
    reply_rows(420)
    comparison_rows()
    voice_rows()
    multi_rows()
    flow_rows()
    tamil_rows()
    chat_kind_rows()
    rng.shuffle(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    kinds = {}
    for r in rows:
        k = r["instruction"].split(".")[0][:34]
        kinds[k] = kinds.get(k, 0) + 1
    print(f"wrote {len(rows)} examples -> {OUT}  ({len(para)} paraphrases)")
    for k, v in sorted(kinds.items(), key=lambda kv: -kv[1]):
        print(f"  {v:5d}  {k}")


if __name__ == "__main__":
    main()
