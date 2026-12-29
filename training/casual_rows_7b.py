"""Casual spoken-voice rows for the 7B set: the one "Naan idhellaam pannuven boss" help reply, bookish -> spoken Tamil,
TTS-clean text (no markdown / strikethrough), the active-page reader, and spoken-Tamil answers at each job-post step.

    python training\\casual_rows_7b.py        appends the new rows to training/ziddu_tanglish_7b_train.jsonl
                                             (rows already there are skipped, so running it twice adds nothing)
build_dataset_7b.py also calls casual_rows() when the whole set is rebuilt.
All names and numbers are made up; the wording comes from language.py / page_reader.py / secretary.clean_tts_text
(what the app says). The exact phrases of the test suites are left out, so the tests stay a fair check.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "training" / "ziddu_tanglish_7b_train.jsonl"

import hr_jobpost as J  # noqa: E402
import language as L  # noqa: E402
import page_reader as P  # noqa: E402

rng = random.Random(20261230)
ROLES = ["secretary", "hr", "admin", "marketing", "accounting"]
LANG_NAME = {L.EN: "English", L.TA: "Tamil script", L.TANGLISH: "Tanglish"}
NAMES = ["Arun", "Venkat", "Kala", "Hari", "Priya", "Selvi", "Karthik", "Divya", "Bala", "Gopi", "Kavya"]
JOBS = ["Cook", "Waiter", "Cashier", "Helper", "Parotta Master", "Delivery Boy", "Cleaner"]
DISHES = ["Veg Biryani", "Ghee Roast", "Paneer Butter Masala", "Chicken 65", "Mini Meals", "Kothu Parotta"]

I_HELP = ("You are the Ziddu {agent}. The owner asks what you can do or what they can ask you. Answer with your one "
          "warm spoken reply that starts \"Naan idhellaam pannuven boss\" (Tamil: \"நான் இதெல்லாம் பண்ணுவேன் பாஸ்\"), in {lang}.")
I_SPOKEN = ("Rewrite this bookish written Tamil reply as natural spoken Tamil, the way a warm colleague says it "
            "(இருக்கு, வேணும், சொல்லுங்க, பாஸ்). Keep every number and name exactly.")
I_TTS = ("Make this reply ready for text-to-speech: remove markdown (**, #, bullets, ---) and say a strikethrough "
         "offer price in words. Keep every number and name exactly.")
I_PAGE = ("The app shows the {page} screen and the owner asks to read it. Summarize the live data below in 1-2 short "
          "spoken sentences in {lang}, starting with which page it is. Never invent data.")
I_STEP = "Job post step \"{step}\" was asked. Read the owner's spoken reply -> the field value as JSON (null = not answered)."

HELP_ASKS = {
    L.TANGLISH: ["nee enna ellam pannuva", "neenga enna pannuveenga", "nee enna seyva", "unkitta enna ellam kekkalam",
                 "naan enna ellam kekkalam", "ennalam kekalam boss", "nee yenna pannuva da", "un kitta ennellam kekalam"],
    L.TA: ["நீ என்னெல்லாம் பண்ணுவ", "நீங்க என்ன பண்ணுவீங்க", "என்ன எல்லாம் கேட்கலாம் பாஸ்", "நான் என்னெல்லாம் கேட்கலாம்"],
    L.EN: ["what do you do", "what can you do for me", "what can I ask here", "tell me what you can do"],
}

BOOKISH = [  # (written form, made-up values) -> spoken_tamil() of it is the target
    "மன்னிக்கவும், இப்போது உங்கள் பதிவுகளை அணுக முடியவில்லை.",
    "உங்களிடம் {n} ஊழியர்கள் உள்ளனர். இன்றைய வருகை இன்னும் பதிவாகவில்லை.",
    "இன்று: {n} நேரில் வந்தவர்கள்.",
    "உங்களுக்கு {n} நிலுவை பில்கள் உள்ளன, மொத்தம் ரூ.{amt}.",
    "இன்று {n} பில்கள், மொத்தம் ரூ.{amt} விற்பனை ஆகியுள்ளது.",
    "தற்போது எந்த பதிவும் இல்லை.",
    "விவரங்கள் கீழே கொடுக்கப்பட்டுள்ளது.",
    "உங்கள் கோரிக்கை நிறைவேற்றப்பட்டது.",
    "மன்னிக்கவும், எனக்கு சரியாகப் புரியவில்லை.",
    "{name} இன்று வரவில்லை. விடுப்பு பதிவு செய்யட்டுமா?",
    "தயவுசெய்து விலையை ரூபாயில் சொல்லுங்கள்.",
    "{dish} உங்கள் மெனுவில் உள்ளது. வேறு ஏதாவது வேண்டுமா?",
]

STEP_SAID = {  # job-post step -> spoken replies (Tamil script and Tanglish), none of them the tests' exact words
    "vacancies": [("ஒரு ஆள் போதும்", 1), ("ரெண்டு பேர் வேணும்", 2), ("மூணு பேர்", 3), ("oru aal podhum", 1), ("rendu per venum", 2)],
    "jkind": [("மாசச் சம்பளம்", "monthly"), ("டெய்லி பேமென்ட்", "daily"), ("வீக்லி குடுப்போம்", "weekly"), ("maasam salary", "monthly")],
    "jshift": [("காலை ஷிஃப்ட்", "Morning"), ("நைட் ஷிஃப்ட்", "Evening"), ("முழு நாள்", "Full day"), ("part time podhum", "Part time")],
    "jtiming": [("அதே டைம் ஓகே", True), ("சரி அப்படியே வைங்க", True), ("athe time ok", True)],
    "jexp": [("ஃப்ரெஷர் ஓகே", "Fresher"), ("2 to 4 வருஷம்", "2-4 years"), ("3 வருஷம் இருந்தா போதும்", "3+ years"), ("fresher ah irundhaalum ok", "Fresher")],
    "jgender": [("ஆம்பளை மட்டும்", "male"), ("லேடீஸ் வேணும்", "female"), ("யார் வேணாலும் பரவாயில்ல", "any"), ("yaara irundhaalum ok", "any")],
    "jage": [("20 to 40 வைங்க", "20-40"), ("18 to 30", "18-30"), ("அதே ஏஜ் ஓகே", True)],
    "jbenefits": [("சாப்பாடு மட்டும் தருவோம்", ["Food"]), ("தங்க ரூம், சாப்பாடு", ["Food", "Stay"]), ("எதுவும் தர மாட்டோம்", []),
                  ("bonus kuduppom", ["Bonus"]), ("onnum illa", [])],
}


class _Cur:
    """Answers page_reader's queries in order with made-up values (no database)."""
    def __init__(self, results):
        self.results, self.i, self._r = results, 0, []

    def execute(self, sql, args=()):
        self._r = self.results[self.i]
        self.i += 1

    def fetchall(self):
        return self._r


def _page_cases():
    names = rng.sample(NAMES, 4)
    jobs = rng.sample(JOBS, 3)
    d = dt.date(2026, rng.randint(1, 12), rng.randint(1, 28))
    n_staff = rng.randint(3, 12)
    return {
        "job_post": [[(jobs[0], rng.randint(1, 3), 1), (jobs[1], 1, 1), (jobs[2], 2, 0)]],
        "applicants": [[(names[0], jobs[0], "applied"), (names[1], jobs[0], "shortlisted"), (names[2], jobs[1], "hired")]],
        "shortlist": [[(names[1], jobs[0], "shortlisted"), (names[3], jobs[1], "shortlisted")]],
        "staff": [[(jobs[0], "own_staff", 2), (jobs[1], "ziddu", 1), (jobs[2], "own_staff", n_staff - 3)]],
        "attendance_pay": [[(d,)], [(n_staff,)], [(rng.randint(0, 9),)], [(rng.randint(1, n_staff),)]],
        "home": [[(rng.randint(0, 30), rng.randint(0, 20000))], [(n_staff,)], [(rng.randint(0, 4),)]],
        "reports": [[(rng.randint(5, 90), rng.randint(3000, 90000))], [(rng.randint(5, 90), rng.randint(3000, 90000))]],
    }


def casual_rows(add) -> None:
    """add(task, agent, lang, instruction, input, output) - the build_dataset_7b.py signature."""
    import secretary as S
    for role in ROLES:
        agent = L.ROLE_NAMES[role][L.EN]
        for lang, asks in HELP_ASKS.items():
            for q in asks:
                for pre in ("", "hey ", "boss ", "sollu "):
                    add("casual_help", role, lang, I_HELP.format(agent=agent, lang=LANG_NAME[lang]), pre + q, L.CAN_DO[role][lang])
    for _ in range(40):
        for b in BOOKISH:
            src = b.format(n=rng.randint(1, 40), amt=f"{rng.randint(100, 20000):,}", name=rng.choice(NAMES), dish=rng.choice(DISHES))
            out = L.spoken_tamil(src)
            if out != src:
                add("casual_spoken", "secretary", L.TA, I_SPOKEN, src, out)
    for _ in range(150):
        dish, old = rng.choice(DISHES), rng.choice([120, 150, 180, 220, 250, 300])
        new = old - rng.choice([20, 30, 50])
        lang = rng.choice([L.EN, L.TA, L.TANGLISH])
        head = {L.EN: "Your dishes", L.TA: "உங்க டிஷ்", L.TANGLISH: "Unga dishes"}[lang]
        bullet = rng.choice(["• ", "* ", "- ", "1. "])
        md = (rng.choice(["**", "### ", ""]) + f"{head} (2):" + "\n"
              + f"{bullet}{dish} - ~~Rs.{old}~~ -> Rs.{new} (Offer Active)\n{bullet}{rng.choice(DISHES)} - Rs.{old + 10}"
              + rng.choice(["", "\n---"]))
        add("tts_clean", "secretary", lang, I_TTS, md, S.clean_tts_text(md, lang))
    for _ in range(60):
        for page, results in _page_cases().items():
            for lang in (L.TA, L.TANGLISH, L.EN):
                cur = _Cur(results)
                out = P.read(cur, 1, page, lang)
                flat = [list(map(str, r)) for res in results for r in res]
                add("page_read", "hr", lang, I_PAGE.format(page=page, lang=LANG_NAME[lang]),
                    f"Page: {page}\nData: {json.dumps(flat, ensure_ascii=False)}", out)
    for step, said in STEP_SAID.items():
        for text, value in said:
            for pre in ("", "சரி ", "ok "):
                add("hr_spoken_step", "hr", L.TA if L.TAMIL_SCRIPT_RE.search(text) else L.TANGLISH,
                    I_STEP.format(step=step), pre + text, json.dumps({step: value}, ensure_ascii=False))


def main() -> None:
    have = set()
    for line in OUT.open(encoding="utf-8"):
        r = json.loads(line)
        have.add((r["instruction"], r["input"].strip().lower()))
    new: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(task, agent, lang, instruction, inp, out):
        key = (instruction, inp.strip().lower())
        if key in have or key in seen or not out:
            return
        seen.add(key)
        new.append({"instruction": instruction, "input": inp.strip(), "output": out, "task": task, "agent": agent, "lang": lang})

    casual_rows(add)
    with OUT.open("a", encoding="utf-8", newline="\n") as f:
        for r in new:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    rows = [json.loads(l) for l in OUT.open(encoding="utf-8")]          # re-read: every line valid JSON
    by: dict[str, int] = {}
    for r in new:
        by[r["task"]] = by.get(r["task"], 0) + 1
    print(f"appended {len(new)} casual rows -> {OUT} (now {len(rows)} rows)\n  {by}")


if __name__ == "__main__":
    main()
