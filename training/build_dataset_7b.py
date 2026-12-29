"""Build the 7B training set: training/ziddu_tanglish_7b_train.jsonl (25,000+ Alpaca rows, all 5 managers).

    python training\\build_dataset_7b.py            (needs training/ziddu_tanglish_train.jsonl, the 5,404 base rows)

Every row is {"instruction", "input", "output", "task", "agent", "lang"}; the fine-tune script reads the first three,
the rest is for the audit. The base 5,404 rows are kept as they are; on top of them:

  route_voice  messages for each manager as Chrome ta-IN writes them (Tamil script, misheard English, fillers)
  followup     the last turns + a short follow-up ("athu?", "mutton?", "arun ku mattum?") -> one standalone request
  grounded     "why" / open questions answered ONLY from data rows: the recorded reason when there is one,
               "record aagala" (never a made-up cause) when reason / notes is empty
  step         the exact step_interpreter.py prompts (poster / video / both, the offer, Yes / No) -> strict JSON
  reply_lock   figures -> a short answer in the SAME language as the question (Tamil script / Tanglish / English)
  handoff      a question asked in the wrong manager's tab -> language.py's own handoff sentence
  voice_fix    mic text -> clean Tanglish ("duventti parsand" -> "20 percent", "ரெமோ பண்ணிடு" -> "remove pannidu")

All names and numbers are made up; nothing is read from ziddu_db. The audit at the end fails the build on: bad JSON,
an empty field, a duplicate (instruction, input), one input with two different answers, a test-suite phrase in the
new rows, a reply in the wrong script, a number in a reply that is not in its input, or fewer than 25,000 rows.
"""
from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE_FILE = ROOT / "training" / "ziddu_tanglish_train.jsonl"
OUT = ROOT / "training" / "ziddu_tanglish_7b_train.jsonl"
TARGET = 25_000

import agent_brain  # noqa: E402
import language as L  # noqa: E402
import step_interpreter as SI  # noqa: E402

ROLES = ["secretary", "hr", "sales", "accounting", "admin"]
rng = random.Random(20261228)
rows: list[dict] = []
seen: dict[tuple[str, str], str] = {}
conflicts: list[tuple[str, str, str]] = []


TEST_PHRASES: set[str] = set()
dropped_leaks = [0]


def add(task: str, agent: str, lang: str, instruction: str, inp: str, out: str) -> None:
    inp, out = re.sub(r"[ \t]+", " ", (inp or "").strip()), (out or "").strip()
    if not inp or not out:
        return
    bare = inp.rsplit("->", 1)[0].strip().strip('"').lower() if task == "step" else inp.lower()
    if bare in TEST_PHRASES:                 # a test-suite phrase: kept out, so the tests stay a fair check
        dropped_leaks[0] += 1
        return
    key = (instruction, inp.lower())
    if key in seen:
        if seen[key] != out:
            conflicts.append((instruction[:40], inp, out))
        return
    seen[key] = out
    rows.append({"instruction": instruction, "input": inp, "output": out, "task": task, "agent": agent, "lang": lang})


def pick(xs):
    return xs[rng.randrange(len(xs))]


# ---------------------------------------------------------------- shared vocabulary (all made up)
DISHES = ["Chicken Biryani", "Mutton Biryani", "Parotta", "Masala Dosa", "Idli", "Chicken 65", "Veg Fried Rice",
          "Ghee Roast", "Paneer Butter Masala", "Fish Fry", "Kothu Parotta", "Pongal", "Vada", "Egg Rice",
          "Chicken Noodles", "Mushroom Biryani", "Lemon Rice", "Curd Rice", "Filter Coffee", "Gobi Manchurian"]
DISH_TA = {"Chicken Biryani": "சிக்கன் பிரியாணி", "Mutton Biryani": "மட்டன் பிரியாணி", "Parotta": "பரோட்டா",
           "Masala Dosa": "மசாலா தோசை", "Idli": "இட்லி", "Chicken 65": "சிக்கன் 65", "Pongal": "பொங்கல்",
           "Vada": "வடை", "Fish Fry": "ஃபிஷ் ஃப்ரை", "Curd Rice": "தயிர் சாதம்"}
PEOPLE = ["Arun", "Kumar", "Priya", "Selvi", "Ravi", "Meena", "Karthik", "Lakshmi", "Murugan", "Divya", "Bala",
          "Saravanan", "Revathi", "Gopi", "Anitha", "Vijay", "Kavya", "Senthil", "Nandhini", "Raja"]
PEOPLE_TA = {"Arun": "அருண்", "Kumar": "குமார்", "Priya": "பிரியா", "Selvi": "செல்வி", "Ravi": "ரவி",
             "Meena": "மீனா", "Karthik": "கார்த்திக்", "Lakshmi": "லட்சுமி", "Murugan": "முருகன்", "Divya": "திவ்யா"}
DATES = ["3 Dec 2026", "7 Dec 2026", "12 Dec 2026", "15 Dec 2026", "19 Dec 2026", "21 Dec 2026", "24 Dec 2026",
         "26 Dec 2026", "28 Nov 2026", "30 Nov 2026"]
LEAVE_REASONS = ["Emergency", "Fever", "Family function", "Hospital visit", "Native trip", "Marriage in family",
                 "Child not well", "Personal work", "Bank work", "Festival at home"]
LAYOFF_REASONS = ["Late every day", "Left without notice", "Customer complaint", "Shop timing change"]
PAY_NOTES = ["Gas cylinder", "Vegetable supplier", "Advance to Arun", "Rent for December", "Chicken supplier",
             "Electricity bill", "Water can", "Packing covers"]
FILL_TG = ["", "", "", "umm ", "aaa ", "boss ", "sari ", "ok ", "hello ", "anna ", "seri boss "]
END_TG = ["", "", "", " boss", " da", " sollu", " konjam sollu", " pa", " sollunga", " please"]
FILL_TA = ["", "", "", "ம்ம் ", "சரி ", "ஓகே ", "ஹலோ "]
END_TA = ["", "", "", " சொல்லு", " சொல்லுங்க", " பா", " ங்க"]


def rs(n: int) -> str:
    return f"Rs.{n:,}"


# ================================================================ 1. route_voice
I_ROUTE = ("You are the Ziddu vendor assistant. A restaurant owner wrote this message in Tamil, Tanglish or English. "
           "Which manager handles it? Answer with one word: secretary, hr, sales, accounting or admin.\n"
           "- secretary: Personal Secretary - shop profile (address, timings), menu (dishes, prices, add / edit / "
           "remove), offers, posts, offer posters and videos\n"
           "- hr: HR Manager - staff, attendance, leave, job posts, applicants, interviews, hiring, layoffs\n"
           "- sales: Sales Manager - sales, bills, orders, top-selling dishes, customers, reviews\n"
           "- accounting: Accounting Manager - pending / paid bills, collections by UPI / cash, salaries, payments, "
           "subscription\n"
           "- admin: Admin Manager - verification, subscription plan, followers, walk-ins, shares, profile visits")

ROUTE_TG = {
    "secretary": ["{dish} price evlo", "{dish} ah menu la irundhu remove pannu", "{dish} ku 20% offer poster podu",
                  "kadai eppo open pannuvom", "shop address enna", "{dish} out of stock nu podu",
                  "pudhu dish add pannanum", "{dish} vilai {n} aakku", "ippo enna offers odudhu",
                  "{dish} ku video create pannu", "menu la ethana dish irukku", "naalaikku kadai leave nu podu",
                  "offer create panna solren", "{dish} ku buy 1 get 1 podu", "cheapest dish ethu",
                  "{dish} ah menu la serthu vidu", "inniku special enna", "last ah podda post ethu"],
    "hr": ["inniku yaaru varala", "{name} attendance podu", "{name} leave eduthaana", "staff ethana peru",
           "cook ku job post podu", "applicants yaar yaar", "{name} ku interview fix pannu", "{name} va layoff pannu",
           "indha maasam evlo leave", "{name} present ah", "yaar yaar ellaam irukkaanga", "waiter vela ku aal venum",
           "{name} late ah vandhaana", "naalaikku {name} leave", "job post close pannu"],
    "sales": ["inniku sales evlo", "nethu evlo vithathu", "top selling dish ethu", "indha maasam sales eppadi",
              "{dish} evlo vithuchu", "bills ethana", "reviews eppadi irukku", "pona maasam vs indha maasam sales",
              "sales kammiya irukku enna pannalam", "rating evlo", "customers ethana peru vandhaanga",
              "konjam vikkura dish ethu", "indha vaaram sales sollu"],
    "accounting": ["pending bills evlo", "{name} salary evlo", "inniku cash evlo vandhuchu", "upi la evlo vandhuchu",
                   "salary kudukkanum ethana peru", "pending yaar kitta", "indha maasam cash upi evlo",
                   "{name} ku salary kuduthaacha", "supplier payment evlo", "subscription payment pannaacha",
                   "motham paid bills evlo", "{name} advance evlo"],
    "admin": ["plan eppo expire aagum", "verification status enna", "followers ethana", "walk in ethana peru",
              "profile visits evlo", "subscription evlo naal irukku", "shares ethana", "plan renew pannanum",
              "directions evlo peru paathaanga", "verify aagiducha", "followers increase panna enna pannalam"],
}
ROUTE_TA = {
    "secretary": ["{dish_ta} விலை எவ்வளவு", "{dish_ta} மெனுவில் இருந்து எடு", "{dish_ta} ரெமோ பண்ணிடு",
                  "கடை எப்போ திறக்கும்", "கடை முகவரி என்ன", "{dish_ta} க்கு ஆஃபர் போஸ்டர் போடு",
                  "புது டிஷ் சேர்க்கணும்", "இப்போ என்ன ஆஃபர்", "{dish_ta} க்கு வீடியோ போடு"],
    "hr": ["இன்னைக்கு யாரு வரல", "{name_ta} லீவா", "ஸ்டாஃப் எத்தனை பேர்", "குக் வேலைக்கு ஆள் வேணும்",
           "{name_ta} அட்டெண்டன்ஸ் போடு", "அப்ளிகேஷன் எத்தனை வந்திருக்கு", "{name_ta} ஏன் லீவு போட்டான்"],
    "sales": ["இன்னைக்கு சேல்ஸ் எவ்வளவு", "நேத்து எவ்வளவு வித்துச்சு", "அதிகம் விக்கிற டிஷ் எது",
              "இந்த மாசம் விற்பனை எப்படி", "ரிவ்யூ எப்படி இருக்கு", "ஏன் சேல்ஸ் கம்மியா இருக்கு"],
    "accounting": ["பெண்டிங் பில் எவ்வளவு", "{name_ta} சம்பளம் எவ்வளவு", "இன்னைக்கு கேஷ் எவ்வளவு",
                   "யுபிஐ ல எவ்வளவு வந்துச்சு", "சம்பளம் கொடுக்கணும் எத்தனை பேருக்கு"],
    "admin": ["பிளான் எப்போ முடியும்", "வெரிஃபிகேஷன் என்ன ஆச்சு", "ஃபாலோவர்ஸ் எத்தனை", "வாக் இன் எத்தனை பேர்",
              "ப்ரொஃபைல் விசிட் எவ்வளவு", "சப்ஸ்கிரிப்ஷன் எத்தனை நாள் இருக்கு"],
}
ROUTE_EN = {
    "secretary": ["What is the price of {dish}?", "Remove {dish} from the menu", "Make a poster for {dish} with 20% off",
                  "What time does the shop open?", "Add a new dish", "Which offers are running now?"],
    "hr": ["Who is absent today?", "Mark {name} present", "How many staff do I have?", "Post a job for a cook",
           "Did {name} take leave?", "Show the applicants"],
    "sales": ["What are my sales today?", "Which dish sells the most?", "How were sales last month?",
              "How many bills today?", "Why are sales low?", "How are my reviews?"],
    "accounting": ["How much is pending?", "What is {name}'s salary?", "How much cash came in today?",
                   "How much came by UPI this month?", "Who still needs salary?"],
    "admin": ["When does my plan expire?", "What is my verification status?", "How many followers do I have?",
              "How many walk-ins this week?", "How many profile visits?"],
}
# what Chrome ta-IN writes for English words in Tanglish speech
MISHEAR = {"sales": ["sels", "seals", "saels", "சேல்ஸ்"], "salary": ["salari", "selary", "சேலரி"],
           "pending": ["pending", "pendig", "bending", "பெண்டிங்"], "offer": ["ofer", "ஆஃபர்", "offar"],
           "poster": ["posdar", "posdhar", "போஸ்டர்"], "video": ["veediyo", "vidiyo", "வீடியோ"],
           "remove": ["remo", "ரெமோ", "rimove"], "attendance": ["attendence", "atendans", "அட்டெண்டன்ஸ்"],
           "leave": ["leev", "லீவு", "leevu"], "followers": ["folovers", "ஃபாலோவர்ஸ்"], "plan": ["blan", "பிளான்"],
           "verification": ["verifikation", "வெரிஃபிகேஷன்"], "staff": ["stap", "ஸ்டாஃப்", "staf"],
           "bills": ["bils", "பில்ஸ்"], "price": ["prise", "பிரைஸ்"], "upi": ["you pi", "யுபிஐ"],
           "cash": ["kash", "கேஷ்"], "menu": ["menu", "மெனு"], "evlo": ["evalo", "yevlo", "evvalo"],
           "inniku": ["innaiku", "iniku", "இன்னைக்கு"]}


def _mishear(text: str) -> str:
    out = []
    for w in text.split():
        alts = MISHEAR.get(w.lower())
        out.append(pick(alts) if alts and rng.random() < 0.45 else w)
    return " ".join(out)


def _slots(t: str) -> str:
    d, n = pick(DISHES), pick(PEOPLE)
    return t.format(dish=d, name=n, n=rng.choice([80, 99, 120, 150, 180, 220, 250, 320]),
                    dish_ta=DISH_TA.get(d, "சிக்கன் பிரியாணி"), name_ta=PEOPLE_TA.get(n, "அருண்"))


def route_rows(per_role: int = 900) -> None:
    for role in ROLES:
        made, tries = 0, 0
        while made < per_role and tries < per_role * 30:
            tries += 1
            r = rng.random()
            if r < 0.6:
                q = pick(FILL_TG) + _mishear(_slots(pick(ROUTE_TG[role]))) + pick(END_TG)
                lang = "tanglish"
            elif r < 0.85:
                q = pick(FILL_TA) + _slots(pick(ROUTE_TA[role])) + pick(END_TA)
                lang = "ta"
            else:
                q = _slots(pick(ROUTE_EN[role]))
                lang = "en"
            if rng.random() < 0.15:
                q += rng.choice(["...", " ??", ".", " ?"])
            before = len(rows)
            add("route_voice", role, lang, I_ROUTE, q, role)
            made += len(rows) > before


# ================================================================ 2. followup (multi-turn pronouns)
I_FOLLOW = ("You are the {agent} of a restaurant owner. Here are the last turns of the chat and the owner's new "
            "message. Rewrite the new message as ONE standalone request in the same language as the new message, "
            "filling in what 'athu' / 'avan' / 'atha' / a single word refers to from the chat. Output only the "
            "request. If it does not refer to the chat, output it unchanged.")

FOLLOWUPS = {
    "secretary": [
        (["{dish} price evlo", "{dish} price {rs} boss."], "athu out of stock ah", "{dish} out of stock ah", "tanglish"),
        (["{dish} price evlo", "{dish} price {rs} boss."], "{dish2}?", "{dish2} price evlo", "tanglish"),
        (["ippo enna offers", "{dish} ku 20% offer odudhu boss."], "atha close pannu", "{dish} offer close pannu", "tanglish"),
        (["ippo enna offers", "{dish} ku 20% offer odudhu boss."], "eppo mudiyum", "{dish} offer eppo mudiyum", "tanglish"),
        (["{dish} ku poster podu", "{dish} poster ready boss."], "athukku video um podu", "{dish} ku video podu", "tanglish"),
        (["cheapest dish ethu", "{dish} dhaan cheapest boss, {rs}."], "athoda price 10 rs koottu", "{dish} price 10 rs koottu", "tanglish"),
        (["sari enna offer podalam?", "{dish} ku 15% offer podalaam boss."], "sari athukke podu", "{dish} ku 15% offer poster podu", "tanglish"),
        (["{dish_ta} விலை என்ன", "{dish_ta} விலை {rs}."], "அதை நீக்கு", "{dish_ta} மெனுவில் இருந்து நீக்கு", "ta"),
        (["What is the price of {dish}?", "{dish} is {rs}."], "and {dish2}?", "What is the price of {dish2}?", "en"),
        (["Which offers are running?", "A 20% offer on {dish}."], "close it", "Close the {dish} offer", "en"),
    ],
    "hr": [
        (["inniku yaaru varala", "{name} varala boss."], "avan ku leave podu", "{name} ku leave podu", "tanglish"),
        (["inniku yaaru varala", "{name} varala boss."], "yen?", "{name} yen varala", "tanglish"),
        (["{name} salary evlo", "{name} salary {rs}."], "{name2} ku mattum?", "{name2} salary evlo", "tanglish"),
        (["cook ku job post podu", "Cook job post pottachu boss."], "atha close pannu", "cook job post close pannu", "tanglish"),
        (["applicants yaar yaar", "1. {name} 2. {name2}"], "first aala interview ku koopdu", "{name} ku interview fix pannu", "tanglish"),
        (["staff list", "{name}, {name2} irukkaanga."], "{name2} present ah", "{name2} present ah", "tanglish"),
        (["இன்னைக்கு யாரு வரல", "{name_ta} வரல."], "ஏன்?", "{name_ta} ஏன் வரல", "ta"),
        (["Who is absent today?", "{name} is absent."], "why?", "Why is {name} absent?", "en"),
    ],
    "sales": [
        (["inniku sales evlo", "Inniku sales {rs} boss."], "nethu?", "nethu sales evlo", "tanglish"),
        (["top selling dish ethu", "{dish} dhaan top boss."], "athukku offer podalaama", "{dish} ku offer podalaama", "tanglish"),
        (["indha maasam sales", "Indha maasam {rs} boss."], "pona maasam?", "pona maasam sales evlo", "tanglish"),
        (["{dish} evlo vithuchu", "{dish} {n} plate vithuchu."], "{dish2}?", "{dish2} evlo vithuchu", "tanglish"),
        (["இன்னைக்கு சேல்ஸ் எவ்வளவு", "இன்னைக்கு {rs}."], "நேத்து?", "நேத்து சேல்ஸ் எவ்வளவு", "ta"),
        (["What were sales today?", "Today's sales are {rs}."], "and yesterday?", "What were sales yesterday?", "en"),
    ],
    "accounting": [
        (["{name} salary evlo", "{name} salary {rs} boss."], "{name2} ku mattum?", "{name2} salary evlo", "tanglish"),
        (["pending bills evlo", "{n} bills pending, {rs} boss."], "yaar kitta", "pending bills list", "tanglish"),
        (["inniku cash evlo", "Cash {rs} boss."], "upi?", "inniku upi evlo", "tanglish"),
        (["{name_ta} சம்பளம் எவ்வளவு", "{name_ta} சம்பளம் {rs}."], "{name2_ta} க்கு?", "{name2_ta} சம்பளம் எவ்வளவு", "ta"),
        (["How much cash today?", "Cash today is {rs}."], "and UPI?", "How much came by UPI today?", "en"),
    ],
    "admin": [
        (["plan eppo expire", "Plan {date} la expire aagum boss."], "evlo aagum renew panna", "plan renew panna evlo aagum", "tanglish"),
        (["followers ethana", "{n} followers boss."], "athai increase panna enna pannalam", "followers increase panna enna pannalam", "tanglish"),
        (["verification status", "Pending la irukku boss."], "enna pending", "verification la enna pending", "tanglish"),
        (["பிளான் எப்போ முடியும்", "{date} அன்று முடியும்."], "ரெனியூ பண்ண எவ்வளவு", "பிளான் ரெனியூ பண்ண எவ்வளவு", "ta"),
        (["When does my plan expire?", "On {date}."], "how much to renew?", "How much does it cost to renew my plan?", "en"),
    ],
}
NOT_FOLLOWUP = {"secretary": ["inniku sales evlo", "shop address enna"], "hr": ["staff ethana peru"],
                "sales": ["top selling dish ethu"], "accounting": ["pending bills evlo"], "admin": ["followers ethana"]}


def followup_rows(per_role: int = 900) -> None:
    for role in ROLES:
        ins = I_FOLLOW.format(agent=L.ROLE_NAMES[role][L.EN])
        made, tries = 0, 0
        while made < per_role and tries < per_role * 40:
            tries += 1
            (q1, a1), new, want, lang = (lambda f: (f[0], f[1], f[2], f[3]))(pick(FOLLOWUPS[role]))
            d, d2 = rng.sample(DISHES, 2)
            n, n2 = rng.sample(PEOPLE, 2)
            money = rng.randrange(40, 450, 10) if role == "secretary" else rng.randrange(80, 48000, 10)
            v = dict(dish=d, dish2=d2, name=n, name2=n2, rs=rs(money), n=rng.randrange(2, 60),
                     date=pick(DATES), dish_ta=DISH_TA.get(d, "இட்லி"), name_ta=PEOPLE_TA.get(n, "அருண்"),
                     name2_ta=PEOPLE_TA.get(n2, "ரவி"))
            if lang == "ta" and (d not in DISH_TA and "{dish_ta}" in q1 + want or
                                 (n not in PEOPLE_TA and "{name_ta}" in q1 + a1 + want) or
                                 (n2 not in PEOPLE_TA and "{name2_ta}" in new + want)):
                continue
            chat = f"Owner: {q1.format(**v)}\nAssistant: {a1.format(**v)}\nOwner (new): {new.format(**v)}"
            before = len(rows)
            add("followup", role, lang, ins, chat, want.format(**v))
            made += len(rows) > before
        for q in NOT_FOLLOWUP[role]:        # a fresh request stays as it is
            for _ in range(20):
                d = pick(DISHES)
                chat = f"Owner: {d} price evlo\nAssistant: {d} price {rs(rng.randrange(60, 400, 10))} boss.\nOwner (new): {q}"
                add("followup", role, "tanglish", ins, chat, q)


# ================================================================ 3. grounded why / open questions
I_GROUND = ("You are the {agent} of a restaurant owner. Answer the owner's question ONLY from the data rows below, in "
            "{lang}. If the question asks why and no row has a reason / notes value for it, say plainly that no "
            "reason was recorded - never guess a cause. Copy every name, date and number exactly. 1-3 short sentences.")
LANG_NAMES = {"en": "English", "ta": "Tamil (Tamil script)", "tanglish": "Tanglish (Tamil in English letters)"}
NO_REASON = {"en": agent_brain._NO_REASON[L.EN], "ta": agent_brain._NO_REASON[L.TA],
             "tanglish": agent_brain._NO_REASON[L.TANGLISH]}


def _ground(role, lang, question, data, answer):
    add("grounded", role, lang, I_GROUND.format(agent=L.ROLE_NAMES[role][L.EN], lang=LANG_NAMES[lang]),
        f"Question: {question}\nData: {json.dumps(data, ensure_ascii=False)}", answer)


def grounded_rows(per_role: int = 700) -> None:
    for _ in range(per_role):
        # HR: leave with / without a reason
        n, d = pick(PEOPLE), pick(DATES)
        reason = pick(LEAVE_REASONS) if rng.random() < 0.55 else ""
        rec = {"recent_leaves": [{"name": n, "leave_date": d, "leave_reason": reason}]}
        q = rng.choice(["yen {n} leave pottaan", "{n} yen varala", "{n} leave ku enna kaaranam", "{n} yean leave"]).format(n=n)
        if reason:
            _ground("hr", "tanglish", q, rec, f"{n} {d} la leave - record aana kaaranam: {reason} boss.")
            _ground("hr", "en", f"Why did {n} take leave?", rec, f"{n} was on leave on {d}. The recorded reason is: {reason}.")
        else:
            _ground("hr", "tanglish", q, rec, f"{NO_REASON['tanglish']} {n} {d} la leave la irundhaar.")
            _ground("hr", "en", f"Why did {n} take leave?", rec, f"{NO_REASON['en']} {n} was on leave on {d}.")
        if n in PEOPLE_TA:
            nt = PEOPLE_TA[n]
            qt = rng.choice([f"{nt} ஏன் லீவு போட்டான்", f"{nt} ஏன் வரல", f"{nt} லீவுக்கு என்ன காரணம்"])
            if reason:
                _ground("hr", "ta", qt, rec, f"{n} {d} அன்று லீவில் இருந்தார். பதிவான காரணம்: {reason}.")
            else:
                _ground("hr", "ta", qt, rec, f"{NO_REASON['ta']} {n} {d} அன்று லீவில் இருந்தார்.")
        # HR: layoff reason
        n2 = pick(PEOPLE)
        lr = pick(LAYOFF_REASONS) if rng.random() < 0.5 else ""
        rec2 = {"layoffs": [{"name": n2, "date": pick(DATES), "reason": lr}]}
        if lr:
            _ground("hr", "tanglish", f"{n2} va yen anuppunom", rec2, f"{n2} layoff - record aana kaaranam: {lr} boss.")
        else:
            _ground("hr", "tanglish", f"{n2} va yen anuppunom", rec2, f"{NO_REASON['tanglish']} {n2} layoff aanadhu mattum record la irukku.")
        # Sales: a drop never has a stored reason - figures only
        a, b = rng.randrange(8000, 60000, 10), rng.randrange(8000, 60000, 10)
        lo, hi = sorted((a, b))
        if lo == hi:
            continue
        rec3 = {"sales_this_week": lo, "sales_last_week": hi, "top_dish": pick(DISHES)}
        _ground("sales", "tanglish", rng.choice(["yen sales kammi aachu", "sales yen down", "yen indha vaaram kammi"]), rec3,
                f"{NO_REASON['tanglish']} Indha vaaram {rs(lo)}, pona vaaram {rs(hi)} - {rs(hi - lo)} kammi.")
        _ground("sales", "en", "Why are sales down this week?", rec3,
                f"{NO_REASON['en']} This week is {rs(lo)} against {rs(hi)} last week, {rs(hi - lo)} lower.")
        _ground("sales", "ta", "ஏன் சேல்ஸ் கம்மியா இருக்கு", rec3,
                f"{NO_REASON['ta']} இந்த வாரம் {rs(lo)}, போன வாரம் {rs(hi)} - {rs(hi - lo)} குறைவு.")
        # Accounting: payment notes
        amt, note = rng.randrange(300, 25000, 50), (pick(PAY_NOTES) if rng.random() < 0.6 else "")
        rec4 = {"vendor_payments": [{"amount": amt, "paid_on": pick(DATES), "notes": note}]}
        q4 = rng.choice([f"{rs(amt)} yen kuduthom", f"andha {amt} rupees payment edhukku", f"{rs(amt)} payment enna"])
        if note:
            _ground("accounting", "tanglish", q4, rec4, f"{rs(amt)} payment - notes la irukkuradhu: {note} boss.")
        else:
            _ground("accounting", "tanglish", q4, rec4, f"{NO_REASON['tanglish']} {rs(amt)} payment record la irukku, notes edhuvum illa.")
        # Admin: follower drop / plan - no stored cause
        f1, f2 = rng.randrange(40, 900), rng.randrange(40, 900)
        if f1 != f2:
            lo, hi = sorted((f1, f2))
            rec5 = {"followers_now": lo, "followers_last_month": hi}
            _ground("admin", "tanglish", rng.choice(["yen followers kuranjuchu", "followers yen down"]), rec5,
                    f"{NO_REASON['tanglish']} Ippo {lo} followers, pona maasam {hi}.")
            _ground("admin", "en", "Why did my followers go down?", rec5,
                    f"{NO_REASON['en']} You have {lo} followers now against {hi} last month.")
        # Secretary: dish removed / out of stock
        dish = pick(DISHES)
        why = rng.choice(["Supplier did not come", "Season over", ""])
        rec6 = {"out_of_stock": [{"dish": dish, "note": why}]}
        if why:
            _ground("secretary", "tanglish", f"{dish} yen out of stock", rec6, f"{dish} out of stock - note: {why} boss.")
        else:
            _ground("secretary", "tanglish", f"{dish} yen out of stock", rec6, f"{NO_REASON['tanglish']} {dish} ippo out of stock la irukku.")
        _ground("secretary", "en", f"Why is {dish} out of stock?", rec6,
                f"{dish} is out of stock. The note says: {why}." if why else f"{NO_REASON['en']} {dish} is out of stock now.")


# ================================================================ 4. step (the exact step_interpreter.py prompts)
Q_KIND = "{dish} ku Poster create pannava illa Offer Video create pannava?\n1. Poster\n2. Offer Video\n1 & 2. Both"
Q_OFFER = "Enna offer poda poringa? (Example: 20% Off, Rs.50 Off, Buy 1 Get 1)"
Q_CONFIRM = ["Add this offer? (Yes / No)", "Make this menu change? (Yes / No)", "Make this staff change? (Yes / No)"]
KIND_SAY = {
    "poster": ["poster podu", "posdar", "போஸ்டர்", "farsd poster create", "first one", "1", "photo maadhiri podu",
               "summa padam pothum", "nikkura padam", "poster mattum", "posdar mattum pothum", "போஸ்டர் மட்டும் போதும்",
               "one", "muthal option", "poster thaan venum", "padam podu"],
    "video": ["video", "veediyo", "வீடியோ", "2nd", "second one", "2", "oodura madhiri", "asaiyura padam",
              "reels madhiri", "video thaan best", "வீடியோ மட்டும்", "video mattum podu", "vidiyo venum",
              "oodura vilambaram"],
    "both": ["rendume", "rendum", "ரெண்டும்", "போத்தும்", "bo path", "போ பாத்", "posdarum", "posterum videovum",
             "ரெண்டும் வேணும்", "both venum", "1 & 2", "rendaiyum pannunga", "ella vidhamum pannidu",
             "rendume podanum posdarum of", "rendum ready pannu", "poster video rendum"],
    "none": ["theriyala", "enna kekkura", "apparam sollren", "hmm", "yosikkanum", "nee sollu", "enna solreenga",
             "theriyala boss", "therla", "puriyala"],
}
OFFER_SAY = [
    ("duventti parsand of", "20% Off"), ("டுவெண்ட்டி பர்சன்ட்", "20% Off"), ("irubathu sathaveedham", "20% Off"),
    ("20 percent kurai", "20% Off"), ("twenty percent", "20% Off"), ("muppathu percent kammi", "30% Off"),
    ("தேர்ட்டி பர்சன்ட்", "30% Off"), ("pathu percent", "10% Off"), ("டென் பர்சன்ட்", "10% Off"),
    ("fifteen percent off", "15% Off"), ("ஃபிஃப்டீன் பர்சன்ட்", "15% Off"), ("twenty five percent", "25% Off"),
    ("ambathu rubai kammi", "Rs.50 Off"), ("அம்பது ரூபாய் ஆஃப்", "Rs.50 Off"), ("50 rupees off", "Rs.50 Off"),
    ("pathu roobai kurai", "Rs.10 Off"), ("100 rs off", "Rs.100 Off"), ("பை ஒன் கெட் ஒன்", "Buy 1 Get 1"),
    ("buy one get one", "Buy 1 Get 1"), ("onnu vaangina onnu free", "Buy 1 Get 1"),
    ("ஒண்ணு வாங்கினா ஒண்ணு ஃப்ரீ", "Buy 1 Get 1"), ("oru plate vaangina innoru plate free", "Buy 1 Get 1"),
    ("rendu vaangina onnu free", "Buy 2 Get 1"), ("buy 2 get 1", "Buy 2 Get 1"), ("theriyala", "none"),
    ("nalla offer podu", "none"), ("nee sollu", "none"), ("edhavadhu podu", "none"), ("periya offer venum", "none"),
    ("customers ku pidikkura madhiri", "none"),
]
CONFIRM_SAY = {
    "yes": ["aamam", "aama", "seri", "seri boss pannidunga", "ok podu", "pannidu", "podu podu", "confirm",
            "aamaanga podunga", "ஆமா", "சரி பண்ணு", "yes boss", "okay da seri", "seri athe maadhiri pannu", "done pannu",
            "sure", "go ahead"],
    "no": ["vendaam", "vendaam vidu", "venaam", "illa", "illa nirutthu", "vena boss", "athellam vendaam", "no",
           "cancel pannu", "வேண்டாம்", "இல்ல வேணாம்", "stop", "nirutthu", "vidunga"],
    "unclear": ["hmm paakalam", "appuram paakalam", "innum yosikkanum", "konjam wait", "therla", "enna sonna",
                "later sollren", "அப்புறம் பாக்கலாம்"],
}


def step_rows(rounds: int = 6) -> None:
    def put(want, q, said, ans, agent):
        ins = SI._prompt(want, q, said).rsplit("\n", 1)[0]       # the production prompt, minus the answer line
        key = SI._HEAD[want][1]
        add("step", agent, "tanglish", ins, f'"{said}" ->', json.dumps({key: ans}, ensure_ascii=False))
    for _ in range(rounds):
        for kind, says in KIND_SAY.items():
            for s in says:
                for dish in rng.sample(DISHES, 4):
                    put("kind", Q_KIND.format(dish=dish), pick(FILL_TG) + s + pick(["", ".", " boss", " da"]), kind, "secretary")
        for s, ans in OFFER_SAY:
            for _ in range(10):
                put("offer", Q_OFFER, pick(FILL_TG) + s + pick(["", ".", " boss", " podu"]), ans, "secretary")
        for ans, says in CONFIRM_SAY.items():
            for s in says:
                for q, agent in zip(Q_CONFIRM, ("secretary", "secretary", "hr")):
                    put("confirm", q, pick(FILL_TG) + s + pick(["", ".", " boss"]), ans, agent)


# ================================================================ 5. reply_lock (same language as the question)
I_LOCK = ("You are the {agent} of a restaurant owner. Answer from the facts only, in the SAME language and script as "
          "the owner's question: Tamil script -> Tamil script, Tanglish -> Tanglish, English -> English. Key fact first, "
          "1-2 short sentences. Copy every number and name exactly.")


def _lock(role, lang, q, facts, out):
    add("reply_lock", role, lang, I_LOCK.format(agent=L.ROLE_NAMES[role][L.EN]), f"Question: {q}\nFacts: {facts}", out)


def reply_lock_rows(n: int = 650) -> None:
    for _ in range(n):
        s, b = rng.randrange(1200, 90000, 10), rng.randrange(3, 140)
        _lock("sales", "tanglish", pick(["inniku sales evlo", "inniku evlo vithathu", "sels evalo inniku"]),
              f"today_sales={s}; bills={b}", f"Inniku sales {rs(s)} boss, {b} bills.")
        _lock("sales", "ta", pick(["இன்னைக்கு சேல்ஸ் எவ்வளவு", "இன்னைக்கு எவ்வளவு வித்துச்சு"]),
              f"today_sales={s}; bills={b}", f"இன்னைக்கு விற்பனை {rs(s)}, {b} பில்கள்.")
        _lock("sales", "en", "What are my sales today?", f"today_sales={s}; bills={b}", f"Today's sales are {rs(s)} from {b} bills.")
        p, pc = rng.randrange(200, 30000, 10), rng.randrange(1, 25)
        _lock("accounting", "tanglish", pick(["pending evlo", "pending bills evlo", "bending bils evalo"]),
              f"pending_total={p}; pending_bills={pc}", f"{pc} bills pending, motham {rs(p)} boss.")
        _lock("accounting", "ta", "பெண்டிங் பில் எவ்வளவு", f"pending_total={p}; pending_bills={pc}",
              f"{pc} பில்கள் பெண்டிங், மொத்தம் {rs(p)}.")
        _lock("accounting", "en", "How much is pending?", f"pending_total={p}; pending_bills={pc}",
              f"{pc} bills are pending, {rs(p)} in total.")
        st, ab = rng.randrange(3, 30), rng.randrange(0, 4)
        absent = rng.sample(PEOPLE, ab)
        names = ", ".join(absent) if absent else "none"
        _lock("hr", "tanglish", pick(["inniku yaaru varala", "yaar varala inniku"]), f"staff={st}; absent_today={names}",
              f"Inniku {', '.join(absent)} varala boss." if absent else f"Inniku ellaarum vandhaachu boss, {st} staff.")
        _lock("hr", "en", "Who is absent today?", f"staff={st}; absent_today={names}",
              f"{', '.join(absent)} {'is' if ab == 1 else 'are'} absent today." if absent else f"Everyone is in today, all {st} staff.")
        if not absent or all(a in PEOPLE_TA for a in absent):
            _lock("hr", "ta", "இன்னைக்கு யாரு வரல", f"staff={st}; absent_today={names}",
                  f"இன்னைக்கு {', '.join(absent)} வரல." if absent else f"இன்னைக்கு எல்லாரும் வந்தாச்சு, {st} பேர்.")
        f, w = rng.randrange(10, 3000), rng.randrange(0, 200)
        d = pick(DATES)
        _lock("admin", "tanglish", pick(["followers ethana", "folovers evlo"]), f"followers={f}; walk_ins_week={w}",
              f"Ippo {f} followers irukkaanga boss.")
        _lock("admin", "ta", "பிளான் எப்போ முடியும்", f"plan_expires={d}", f"உங்க பிளான் {d} அன்று முடியும்.")
        _lock("admin", "en", "When does my plan expire?", f"plan_expires={d}", f"Your plan expires on {d}.")
        wk, pv, sh = rng.randrange(0, 300), rng.randrange(5, 4000), rng.randrange(0, 150)
        _lock("admin", "tanglish", pick(["walk in ethana", "indha vaaram walk in evlo", "kadaikku evlo peru vandhaanga app la paathu"]),
              f"walk_ins_week={wk}", f"Indha vaaram {wk} walk-ins boss.")
        _lock("admin", "en", "How many walk-ins this week?", f"walk_ins_week={wk}", f"{wk} walk-ins this week.")
        _lock("admin", "ta", "இந்த வாரம் வாக் இன் எத்தனை", f"walk_ins_week={wk}", f"இந்த வாரம் {wk} வாக்-இன்.")
        _lock("admin", "tanglish", pick(["profile visits evlo", "profile ah evlo peru paathaanga"]), f"profile_visits={pv}",
              f"{pv} peru unga profile paathaanga boss.")
        _lock("admin", "en", "How many profile visits?", f"profile_visits={pv}", f"Your profile has {pv} visits.")
        _lock("admin", "tanglish", pick(["shares ethana", "evlo peru share pannaanga"]), f"shares={sh}", f"{sh} shares boss.")
        _lock("admin", "ta", "ஃபாலோவர்ஸ் எத்தனை", f"followers={f}", f"இப்போ {f} ஃபாலோவர்ஸ் இருக்காங்க.")
        _lock("admin", "en", "How many followers do I have?", f"followers={f}", f"You have {f} followers.")
        vs = pick(["pending", "verified", "rejected - photo unclear"])
        _lock("admin", "tanglish", pick(["verification status enna", "verify aagiducha"]), f"verification={vs}",
              {"pending": "Verification innum pending la irukku boss.", "verified": "Unga shop verify aagiduchu boss.",
               "rejected - photo unclear": "Verification reject aagiduchu - kaaranam: photo unclear boss."}[vs])
        c, u = rng.randrange(500, 40000, 10), rng.randrange(500, 40000, 10)
        _lock("accounting", "tanglish", pick(["inniku cash upi evlo", "kash evalo you pi evalo"]), f"cash_today={c}; upi_today={u}",
              f"Inniku cash {rs(c)}, UPI {rs(u)} boss.")
        _lock("accounting", "en", "How much came by cash and UPI today?", f"cash_today={c}; upi_today={u}",
              f"Today {rs(c)} came in cash and {rs(u)} by UPI.")
        _lock("accounting", "ta", "இன்னைக்கு கேஷ் யுபிஐ எவ்வளவு", f"cash_today={c}; upi_today={u}",
              f"இன்னைக்கு கேஷ் {rs(c)}, யுபிஐ {rs(u)}.")
        dish, pr = pick(DISHES), rng.randrange(40, 450, 10)
        _lock("secretary", "tanglish", f"{dish} price evlo", f"dish={dish}; price={pr}", f"{dish} price {rs(pr)} boss.")
        _lock("secretary", "en", f"How much is {dish}?", f"dish={dish}; price={pr}", f"{dish} is {rs(pr)}.")
        if dish in DISH_TA:
            _lock("secretary", "ta", f"{DISH_TA[dish]} விலை எவ்வளவு", f"dish={dish}; price={pr}", f"{DISH_TA[dish]} விலை {rs(pr)}.")


# ================================================================ 6. handoff (question in the wrong tab)
I_HAND = ("You are the {agent} of a restaurant owner and you handle only: {topics}. If the owner's message belongs to "
          "another manager, answer with the handoff sentence naming that manager, in the owner's language. Otherwise "
          "answer: MINE")
LANG_KEY = {"en": L.EN, "ta": L.TA, "tanglish": L.TANGLISH}


def handoff_rows(rounds: int = 9) -> None:
    for _ in range(rounds):
        for here in ROLES:
            ins = I_HAND.format(agent=L.ROLE_NAMES[here][L.EN], topics=L.ROLE_TOPICS[here][L.EN])
            for there in ROLES:
                for lang, bank in (("tanglish", ROUTE_TG), ("ta", ROUTE_TA), ("en", ROUTE_EN)):
                    q = _slots(pick(bank[there]))
                    if lang == "tanglish":
                        q = pick(FILL_TG) + _mishear(q)
                    out = "MINE" if there == here else L.MSG["handoff"][LANG_KEY[lang]].format(
                        there=L.ROLE_NAMES[there][LANG_KEY[lang]])
                    add("handoff", here, lang, ins, q, out)


# ================================================================ 7. voice_fix (mic text -> clean Tanglish)
I_VOICE = ("This is Chrome ta-IN speech-to-text from a restaurant owner: Tamil script and misheard English words. "
           "Write what they meant in clean Tanglish (Tamil in English letters, English shop words in English). Keep "
           "names, dishes and numbers. Output only the text.")
VOICE = [
    ("{dish_ta} ரெமோ பண்ணிடு", "{dish} remove pannidu"), ("{dish_ta} ரிமூவ் பண்ணு", "{dish} remove pannu"),
    ("ஆஃபர் கிரியேட் பண்ண சொல்றேன்", "offer create panna solren"), ("offer create panna solren", "offer create panna solren"),
    ("செய்து ஆயிருக்கு", "senju aayirukku"), ("{dish_ta} க்கு டுவெண்ட்டி பர்சன்ட் ஆஃபர்", "{dish} ku 20 percent offer"),
    ("duventti parsand of", "20 percent off"), ("பை ஒன் கெட் ஒன் போடு", "buy 1 get 1 podu"),
    ("போ பாத் போடு", "both podu"), ("போத்தும் வேணும்", "both venum"), ("posdarum veediyo vum", "posterum videovum"),
    ("இன்னைக்கு சேல்ஸ் எவ்வளவு", "inniku sales evlo"), ("சேலை இருக்கு எவ்வளவு", "sales irukku evlo"),
    ("பெண்டிங் பில் எவ்வளவு", "pending bill evlo"), ("{name_ta} அட்டெண்டன்ஸ் போடு", "{name} attendance podu"),
    ("{name_ta} லீவா", "{name} leave ah"), ("பிளான் எக்ஸ்பையர் எப்போ", "plan expire eppo"),
    ("ஃபாலோவர்ஸ் எத்தனை", "followers ethana"), ("யுபிஐ ல எவ்வளவு", "upi la evlo"),
    ("அம்பது ரூபாய் ஆஃப் போடு", "50 rupees off podu"), ("ஃபிஃப்டீன் பர்சன்ட் டிஸ்கவுண்ட்", "15 percent discount"),
    ("{dish_ta} பிரைஸ் சேஞ்ச் பண்ணு", "{dish} price change pannu"), ("ஸ்டாஃப் லிஸ்ட் காட்டு", "staff list kaattu"),
    ("{dish_ta} அவுட் ஆஃப் ஸ்டாக்", "{dish} out of stock"), ("வெரிஃபிகேஷன் ஸ்டேட்டஸ்", "verification status"),
]
AGENT_OF_VOICE = ["secretary", "secretary", "secretary", "secretary", "secretary", "secretary", "secretary",
                  "secretary", "secretary", "secretary", "secretary", "sales", "sales", "accounting", "hr", "hr", "admin",
                  "admin", "accounting", "secretary", "secretary", "secretary", "hr", "secretary", "admin"]


def voice_rows(rounds: int = 60) -> None:
    for _ in range(rounds):
        for (src, want), agent in zip(VOICE, AGENT_OF_VOICE):
            d = pick([x for x in DISHES if x in DISH_TA])
            n = pick([x for x in PEOPLE if x in PEOPLE_TA])
            v = dict(dish=d, dish_ta=DISH_TA[d], name=n, name_ta=PEOPLE_TA[n])
            add("voice_fix", agent, "tanglish", I_VOICE, pick(FILL_TA) + src.format(**v) + pick(END_TA), want.format(**v))


# ================================================================ audit
TA_CHARS = re.compile(r"[\u0B80-\u0BFF]")


def test_phrases() -> set[str]:
    """Every string literal in tests/ (lower-cased): the new rows must not copy one (the tests stay a fair check)."""
    import ast
    found = set()
    for p in (ROOT / "tests").glob("test_*.py"):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and 6 <= len(node.value) <= 120:
                found.add(node.value.strip().lower())
    return found


def _bare_input(r: dict) -> str:
    inp = r["input"]
    if r.get("task") == "step":
        return inp.rsplit("->", 1)[0].strip().strip('"').lower()
    return inp.lower()


def audit(all_rows: list[dict], new_rows: list[dict]) -> list[str]:
    problems = []
    if conflicts:
        problems.append(f"{len(conflicts)} inputs with two different answers, e.g. {conflicts[0]}")
    keys = Counter((r["instruction"], r["input"].lower()) for r in all_rows)
    dups = [k for k, c in keys.items() if c > 1]
    if dups:
        problems.append(f"{len(dups)} duplicate (instruction, input) pairs")
    for r in all_rows:
        if not all(isinstance(r.get(k), str) and r[k].strip() for k in ("instruction", "input", "output")):
            problems.append(f"empty field: {r}")
            break
    tests = test_phrases()
    leaks = [r["input"] for r in all_rows if _bare_input(r) in tests]
    if leaks:
        problems.append(f"{len(leaks)} new rows copy a test phrase, e.g. {leaks[:3]}")
    for r in new_rows:                                 # language locking of every worded reply
        if r["task"] not in ("grounded", "reply_lock", "handoff") or r["output"] == "MINE":
            continue
        ta = bool(TA_CHARS.search(r["output"]))
        if (r["lang"] == "ta") != ta:
            problems.append(f"wrong script for {r['lang']}: {r['output'][:80]}")
            break
        nums_in = set(re.findall(r"\d[\d,]*", r["input"].replace(",", "")))
        nums_out = set(re.findall(r"\d[\d,]*", r["output"].replace(",", "")))
        made_up = {n for n in nums_out - nums_in if r["task"] != "grounded" or n not in r["input"]}
        if r["task"] == "grounded":            # a computed difference (hi - lo) is allowed, nothing else
            made_up = {n for n in made_up if not _is_difference(int(n), r["input"])}
        if made_up:
            problems.append(f"number not in the input {made_up}: {r['output'][:80]}")
            break
    if len(all_rows) < TARGET:
        problems.append(f"only {len(all_rows)} rows (< {TARGET})")
    return problems


def _is_difference(n: int, inp: str) -> bool:
    vals = [int(v) for v in re.findall(r"\d+", inp.replace(",", ""))]
    return any(abs(a - b) == n for a in vals for b in vals)


# ================================================================ main
def main() -> None:
    TEST_PHRASES.update(test_phrases())
    base = []
    for i, line in enumerate(BASE_FILE.open(encoding="utf-8")):
        r = json.loads(line)
        if r["input"].strip().lower() in TEST_PHRASES:     # the old builder took phrases from the tests: not here
            dropped_leaks[0] += 1
            continue
        base.append(r)
        seen[(r["instruction"], r["input"].strip().lower())] = r["output"].strip()
    route_rows()
    followup_rows()
    grounded_rows()
    step_rows()
    reply_lock_rows()
    handoff_rows()
    voice_rows()
    import hr_app_rows_7b                       # HR persona, 10-field job post, screening, trial calls
    hr_app_rows_7b.hr_rows(add)
    import casual_rows_7b                       # casual help reply, spoken Tamil, TTS-clean text, page reader
    casual_rows_7b.casual_rows(add)
    new = list(rows)
    for r in base:                                   # the base rows: tagged for the audit, otherwise unchanged
        out = r["output"].strip()
        r.setdefault("task", "base")
        r.setdefault("agent", out if out in ROLES else "all")
        r.setdefault("lang", "ta" if TA_CHARS.search(r["input"]) else "mixed")
    all_rows = base + new
    rng.shuffle(all_rows)
    problems = audit(all_rows, new)
    by_task = Counter(r["task"] for r in all_rows)
    by_agent = Counter(r["agent"] for r in new)
    by_lang = Counter(r["lang"] for r in new)
    print(f"test-suite phrases kept out (old + new rows): {dropped_leaks[0]}")
    print(f"rows: {len(all_rows)}  (base {len(base)} + new {len(new)})")
    print("  by task :", dict(by_task.most_common()))
    print("  new rows by agent:", dict(by_agent.most_common()))
    print("  new rows by language:", dict(by_lang.most_common()))
    lo, hi = min(by_agent[r] for r in ROLES), max(by_agent[r] for r in ROLES)
    print(f"  agent balance: smallest {lo}, largest {hi} ({lo / hi:.0%})")
    if lo / hi < 0.6:
        problems.append(f"agents not balanced: {dict(by_agent)}")
    if problems:
        print("AUDIT FAILED:")
        for p in problems:
            print("  -", p)
        sys.exit(1)
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        for r in all_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for line in OUT.open(encoding="utf-8"):          # re-read: every line is valid JSON
        json.loads(line)
    print(f"AUDIT OK: valid JSONL, no duplicates, no conflicting answers, no test-suite phrases in any row, "
          f"replies in the question's language, no made-up numbers.\nwrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
