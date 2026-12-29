"""HR Manager rows for the 7B set: warm spoken-Tamil persona, the 10-field job post, resume screening, trial calls.

    python training\\hr_app_rows_7b.py        appends the new rows to training/ziddu_tanglish_7b_train.jsonl
                                             (rows already there are skipped, so running it twice adds nothing)
build_dataset_7b.py also calls hr_rows() when the whole set is rebuilt.

Tasks (Alpaca rows, same fields as build_dataset_7b.py):
  hr_jobpost_slots  one sentence -> the job-post fields as JSON (null = not said), spoken / Tamil script / misheard
  hr_jobpost_step   the field being asked + the owner's reply -> {"field": value}
  hr_persona        the field to ask next (+ what was just said) -> the warm question, in the owner's language
  hr_screening      applicant rows -> a short summary; age / experience / phone are said to be NOT recorded
  hr_call           "<name> ku call pannu" -> {"action": "call_candidate", "candidate_name": ...}
All names and numbers are made up; the wording comes from hr_jobpost.py / hr_screens.py (what the app says).
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "training" / "ziddu_tanglish_7b_train.jsonl"

import hr_jobpost as J  # noqa: E402
import language as L  # noqa: E402

rng = random.Random(20261229)
LANGS = {"en": L.EN, "ta": L.TA, "tanglish": L.TANGLISH}
ROLES_TG = [("cook", "Cook", "குக்"), ("waiter", "Waiter", "வெயிட்டர்"), ("biryani master", "Biryani Master", "பிரியாணி மாஸ்டர்"),
            ("cashier", "Cashier", "கேஷியர்"), ("manager", "Manager", "மேனேஜர்"), ("cleaner", "Cleaner", "கிளீனர்"),
            ("delivery boy", "Delivery Boy", "டெலிவரி பாய்"), ("helper", "Helper", "ஹெல்பர்"), ("parotta master", "Parotta Master", "பரோட்டா மாஸ்டர்")]
NAMES = ["Arun", "Venkat", "Suresh", "Kala", "Hari", "Priya", "Selvi", "Karthik", "Divya", "Bala", "Gopi", "Kavya", "Raja"]
NAMES_TA = {"Arun": "அருண்", "Suresh": "சுரேஷ்", "Priya": "பிரியா", "Selvi": "செல்வி", "Karthik": "கார்த்திக்", "Divya": "திவ்யா",
            "Raja": "ராஜா", "Bala": "பாலா"}
KINDS = [("monthly", "monthly", "மன்த்லி"), ("daily", "daily", "டெய்லி"), ("weekly", "weekly", "வீக்லி")]
SHIFTS = [("Morning", "morning shift", "மார்னிங் ஷிஃப்ட்"), ("Evening", "evening shift", "ஈவினிங் ஷிஃப்ட்"),
          ("Full day", "full day", "ஃபுல் டே"), ("Part time", "part time", "பார்ட் டைம்")]
EXPS = [("Fresher", "fresher", "ஃப்ரெஷர்"), ("1-3 years", "1 to 3 years", "1 to 3 இயர்ஸ்"),
        ("3-5 years", "3 to 5 years", "3 to 5 இயர்ஸ்"), ("2+ years", "2 years experience", "2 இயர்ஸ் எக்ஸ்பீரியன்ஸ்")]
GENDERS = [("male", "male", "மேல்"), ("female", "female", "ஃபீமேல்"), ("any", "yaar venaalum", "யார் வேணாலும்")]
AGES = [("18-35", "18 to 35"), ("20-40", "20 to 40"), ("18-30", "18 to 30"), ("25-45", "25 to 45")]
BEN = [(["Food"], "food", "ஃபுட்"), (["Food", "Stay"], "food stay", "ஃபுட் ஸ்டே"), (["Bonus"], "bonus", "போனஸ்"),
       (["ESI", "PF"], "esi pf", "ESI PF"), (["Food", "Stay", "Bonus"], "food stay bonus", "ஃபுட் ஸ்டே போனஸ்"), ([], "edhuvum illa", "எதுவும் இல்ல")]
FILL = ["", "", "umm ", "sari ", "boss ", "sir "]
MISHEAR = {"salary": ["salari", "selary"], "monthly": ["manthly", "mathly"], "experience": ["expiriyans", "experiance"],
           "fresher": ["fresar", "freshar"], "post": ["bost", "posd"], "job": ["jop", "job"]}

I_SLOTS = ("You are the Ziddu HR Manager. Read the restaurant owner's job-post request and return the fields as JSON with "
           "exactly these keys: job_title, vacancies, salary_type (monthly/daily/weekly), salary_amount, shift (Morning / "
           "Evening / Full day / Part time), experience, gender (male/female/any), age_range, benefits (list). Use null "
           "for anything the owner did not say. Never guess a value.")
I_STEP = ("You are the Ziddu HR Manager filling a job post step by step. The field being asked is: {field}. Return only "
          "JSON {{\"{field}\": value}} from the owner's reply, or {{\"{field}\": null}} when the reply does not answer it.")
I_PERSONA = ("You are the Ziddu HR Manager: a warm, friendly voice assistant for a restaurant owner, speaking like a helpful "
             "person in the owner's language ({lang}). Ask for the next job-post field: {field}. One short sentence; if "
             "the owner just gave the salary, appreciate it first.")
I_SCREEN = ("You are the Ziddu HR Manager. Summarise the applicants below for the owner in {lang}: name, applied role, "
            "status and the post's requirement. The data has no age, years of experience or phone number - say they are "
            "not recorded and that the resume screen shows them. Never invent them.")
I_CALL = ("You are the Ziddu HR Manager. If the owner asks to call a candidate, return JSON {\"action\": \"call_candidate\", "
          "\"candidate_name\": name}; for \"the shortlisted one\" use \"candidate_name\": \"SHORTLISTED\". Otherwise return "
          "{\"action\": null}.")
LANG_NAME = {"en": "English", "ta": "Tamil script", "tanglish": "Tanglish"}


def _mis(t: str) -> str:
    return " ".join(rng.choice(MISHEAR[w]) if w in MISHEAR and rng.random() < 0.35 else w for w in t.split())


def hr_rows(add) -> None:
    """add(task, agent, lang, instruction, input, output) - the build_dataset_7b.py signature."""
    # ---- one-shot slot filling: a field may be missing (null)
    for _ in range(1400):
        r = rng.choice(ROLES_TG)
        n, amt = rng.choice([1, 2, 3, 4, 5]), rng.choice([9000, 12000, 15000, 18000, 20000, 25000, 30000, 600, 800])
        k = rng.choice([KINDS[0], KINDS[2]]) if amt > 1000 else KINDS[1]      # ₹600 a day, ₹15,000 a month
        sh, ex, g, ag, bn = rng.choice(SHIFTS), rng.choice(EXPS), rng.choice(GENDERS), rng.choice(AGES), rng.choice(BEN)
        use = {f: rng.random() < 0.6 for f in ("n", "shift", "exp", "gender", "age", "ben")}
        ta = rng.random() < 0.3
        if ta:
            parts = [f"{r[2]} வேலைக்கு"] + ([f"{n} பேர்"] if use["n"] else []) + [f"{amt} {k[2]}"] + \
                    ([sh[2]] if use["shift"] else []) + ([ex[2]] if use["exp"] else []) + ([g[2]] if use["gender"] else []) + \
                    ([f"ஏஜ் {ag[1]}"] if use["age"] else []) + ([bn[2]] if use["ben"] and bn[0] else []) + ["ஆள் வேணும்"]
            lang = "ta"
        else:
            parts = [f"{r[0]} ku"] + ([f"{n} per"] if use["n"] else []) + [f"{amt} {k[1]} salary"] + \
                    ([sh[1]] if use["shift"] else []) + ([ex[1]] if use["exp"] else []) + ([g[1]] if use["gender"] else []) + \
                    ([f"age {ag[1]}"] if use["age"] else []) + ([bn[1]] if use["ben"] and bn[0] else []) + \
                    [rng.choice(["job post podu", "job post pannu", "aal venum", "job post podanum"])]
            lang = "tanglish"
        text = rng.choice(FILL) + (_mis(" ".join(parts)) if lang == "tanglish" else " ".join(parts))
        out = {"job_title": r[1], "vacancies": n if use["n"] else None, "salary_type": k[0], "salary_amount": amt,
               "shift": sh[0] if use["shift"] else None, "experience": ex[0] if use["exp"] else None,
               "gender": g[0] if use["gender"] else None, "age_range": ag[0] if use["age"] else None,
               "benefits": bn[0] if use["ben"] and bn[0] else None}
        add("hr_jobpost_slots", "hr", lang, I_SLOTS, text, json.dumps(out, ensure_ascii=False))
    # ---- one step at a time (incl. replies that do not answer)
    steps = {"salary_type": [(x[1], x[0]) for x in KINDS] + [(x[2], x[0]) for x in KINDS] + [("maasam", "monthly"), ("naal ku", "daily")],
             "shift": [(x[1], x[0]) for x in SHIFTS] + [(x[2], x[0]) for x in SHIFTS] + [("kaalaila", "Morning"), ("muzhu naal", "Full day")],
             "experience": [(x[1], x[0]) for x in EXPS] + [(x[2], x[0]) for x in EXPS] + [("experience venam", "Fresher")],
             "gender": [(x[1], x[0]) for x in GENDERS] + [(x[2], x[0]) for x in GENDERS] + [("ladies", "female"), ("gents", "male"), ("rendum ok", "any")],
             "age_range": [(f"{a[1]}", a[0]) for a in AGES] + [("sari", "18-35"), ("ஆமா", "18-35")],
             "benefits": [(b[1], b[0]) for b in BEN] + [(b[2], b[0]) for b in BEN]}
    unclear = ["theriyala", "apparam sollren", "hmm", "enna sonna", "inniku sales evlo"]
    for _ in range(6):
        for field, pairs in steps.items():
            for said, val in pairs:
                for f in rng.sample(FILL, 3):
                    add("hr_jobpost_step", "hr", "tanglish", I_STEP.format(field=field), f + said + rng.choice(["", " sir", " podunga"]),
                        json.dumps({field: val}, ensure_ascii=False))
            for u in unclear:
                add("hr_jobpost_step", "hr", "tanglish", I_STEP.format(field=field), u, json.dumps({field: None}))
    # ---- the warm questions, exactly as the app asks them
    for _ in range(40):
        r = rng.choice(ROLES_TG)
        for lang, lk in LANGS.items():
            d = {"jrole": r[1], "shift": rng.choice(list(J.SHIFT_HOURS)), "amount": rng.choice([12000, 15000, 25000]),
                 "kind": rng.choice(["monthly", "weekly", "daily"])}
            for step in J.STEPS:
                q = J.ask(step, d, lk)
                ctx = f"Role so far: {d['jrole']}" + (f"; shift: {d['shift']}" if step == "jtiming" else "")
                if step == "jshift":                 # right after the salary: appreciate it first
                    ctx += f"; salary just given: {d['amount']} {d['kind']}"
                    q = J.salary_ack(d, lk) + q
                add("hr_persona", "hr", lang, I_PERSONA.format(lang=LANG_NAME[lang], field=step), ctx, q)
        add("hr_persona", "hr", "ta", I_PERSONA.format(lang=LANG_NAME["ta"], field="greeting"), "Owner: vanakkam",
            L.HR_GREETING[L.TA])
        add("hr_persona", "hr", "tanglish", I_PERSONA.format(lang=LANG_NAME["tanglish"], field="greeting"), "Owner: hi",
            L.HR_GREETING[L.TANGLISH])
    # ---- screening: grounded, honest about what is not recorded
    status_word = {"applied": ("applied", "அப்ளை பண்ணிருக்காங்க", "apply pannirukkaanga"),
                   "shortlisted": ("shortlisted", "ஷார்ட்லிஸ்ட்", "shortlist")}
    note = {"en": "Age, years of experience and phone are not recorded in Ziddu data - the resume screen shows them.",
            "ta": "வயசு, எக்ஸ்பீரியன்ஸ் வருஷம், போன் நம்பர் Ziddu data-ல பதிவு ஆகல - ரெஸ்யூம் ஸ்கிரீன்ல பாருங்க சார்.",
            "tanglish": "Age, experience years, phone Ziddu data la record aagala - resume screen la paarunga sir."}
    for _ in range(500):
        k = rng.randint(1, 4)
        apps = [{"name": rng.choice(NAMES), "applied_role": rng.choice(ROLES_TG)[1], "status": rng.choice(list(status_word)),
                 "requirement": {"experience": rng.choice(EXPS)[0], "age_range": rng.choice(AGES)[0]}} for _ in range(k)]
        lang = rng.choice(list(LANGS))
        i = {"en": 0, "ta": 1, "tanglish": 2}[lang]
        head = {"en": f"{k} applicants, sir:", "ta": f"{k} பேர் அப்ளை பண்ணிருக்காங்க சார்:",
                "tanglish": f"{k} per apply pannirukkaanga sir:"}[lang]
        lines = [f"{n}. {a['name']} - {a['applied_role']} - {status_word[a['status']][i]} "
                 f"({a['requirement']['experience']}, {a['requirement']['age_range']})" for n, a in enumerate(apps, 1)]
        q = {"en": rng.choice(["Who has applied?", "Tell me the resumes"]),
             "ta": rng.choice(["யாரெல்லாம் அப்ளை பண்ணிருக்கா?", "ரெஸ்யூம் சொல்லு"]),
             "tanglish": rng.choice(["yaar ellaam apply pannirukkaanga", "resume sollu", "candidates details sollu"])}[lang]
        add("hr_screening", "hr", lang, I_SCREEN.format(lang=LANG_NAME[lang]),
            f"Question: {q}\nApplicants: {json.dumps(apps, ensure_ascii=False)}", "\n".join([head, *lines, note[lang]]))
    # ---- trial calls
    for _ in range(8):
        for name in NAMES:
            for said in (f"{name} ku call pannu", f"{name} ku phone pannu", f"call {name}", f"{name} ah koopidu"):
                add("hr_call", "hr", "tanglish", I_CALL, rng.choice(FILL) + said,
                    json.dumps({"action": "call_candidate", "candidate_name": name}))
            if name in NAMES_TA:
                add("hr_call", "hr", "ta", I_CALL, f"{NAMES_TA[name]}-க்கு கால் பண்ணு",
                    json.dumps({"action": "call_candidate", "candidate_name": name}))
        for said in ("ஷார்ட்லிஸ்ட் ஆனவருக்கு கால் பண்ணு", "shortlist aanavangalukku call pannu", "call the shortlisted one"):
            add("hr_call", "hr", "tanglish", I_CALL, said, json.dumps({"action": "call_candidate", "candidate_name": "SHORTLISTED"}))
        for said in ("staff ethana peru", "inniku yaaru varala", "call center la velai", "phone number enna"):
            add("hr_call", "hr", "tanglish", I_CALL, said, json.dumps({"action": None}))


def main() -> None:
    have = set()
    for line in OUT.open(encoding="utf-8"):
        r = json.loads(line)
        have.add((r["instruction"], r["input"].strip().lower()))
    new: list[dict] = []
    seen: dict[tuple[str, str], str] = {}

    def add(task, agent, lang, instruction, inp, out):
        key = (instruction, inp.strip().lower())
        if key in have or key in seen:
            return
        seen[key] = out
        new.append({"instruction": instruction, "input": inp.strip(), "output": out, "task": task, "agent": agent, "lang": lang})

    hr_rows(add)
    with OUT.open("a", encoding="utf-8", newline="\n") as f:
        for r in new:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    rows = [json.loads(l) for l in OUT.open(encoding="utf-8")]          # re-read: every line valid JSON
    by = {}
    for r in new:
        by[r["task"]] = by.get(r["task"], 0) + 1
    print(f"appended {len(new)} HR rows -> {OUT} (now {len(rows)} rows)\n  {by}")


if __name__ == "__main__":
    main()
