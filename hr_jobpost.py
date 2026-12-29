"""The 10-field job post (HR Manager): parsing, the warm spoken questions, the summary and the hiring_posts values.

Fields, asked in this order when they were not said already:
  1 job_title  2 vacancies  3 salary_type  4 salary_amount  5 shift  6 timing (suggested from the shift)
  7 experience  8 gender  9 age_range  10 benefits
One sentence with the role and the salary ("waiter ku 2 per 12000 monthly full time job post podu") is a one-shot
command: every field it names is used, the rest take the defaults below, and the summary comes at once.
hr_editor.py keeps the flow (pending / confirm / execute); this module only knows the fields.
"""
from __future__ import annotations

import json
import re

import language as L

STEPS = ["jrole", "vacancies", "jkind", "jsalary", "jshift", "jtiming", "jexp", "jgender", "jage", "jbenefits"]
SHIFT_HOURS = {"Morning": ("07:00:00", "15:00:00"), "Evening": ("15:00:00", "23:00:00"),
               "Full day": ("09:00:00", "21:00:00"), "Part time": ("18:00:00", "22:00:00")}
DEFAULTS = {"shift": "Full day", "experience": "Any", "gender": "any", "age_range": "18-35", "benefits": []}
BENEFITS = [("Food", r"food|saapadu|saappadu|meals?|ஃபுட்|சாப்பாடு|உணவு"),
            ("Stay", r"stay|room|thangum|thanga|accomm?odation|ஸ்டே|தங்கும்|ரூம்"),
            ("Bonus", r"bonus|போனஸ்"), ("ESI", r"\besi\b|இஎஸ்ஐ|ஈஎஸ்ஐ"), ("PF", r"\bpf\b|பிஎஃப்|பி\s*எஃப்")]
_NONE = re.compile(r"\b(no|none|illa|ille|edhuvum\s+illa|ethuvum\s+illa|onnum\s+illa|nothing|venam|vendaam)\b|"
                   r"எதுவும்\S*\s*இல்ல|எதுவுமே|ஒண்ணும்\s*இல்ல|இல்ல|வேண்டாம்|(?:தர|குடுக்க|கொடுக்க)\s*மாட்ட\S*|\bthara\s+maatt\w*", re.I)
_SAME = re.compile(r"\b(yes|ok|okay|sari|seri|aama|aamam|same|adhe|athe|podhum|pothum|confirm|vechukalaam|vaikkalaam)\b|"
                   r"சரி|ஆமா|இதே|அதே|வைக்கலாம்|போதும்|ஓகே", re.I)


def _t(lang, en, ta, tg):
    return {L.EN: en, L.TA: ta}.get(lang, tg)


# ---------------------------------------------------------------- parsing (each returns None when not said)
def salary_kind(text: str) -> str | None:
    t = text or ""
    if re.search(r"month|maas|maadha|mathly|manth|மாத|மாச|மன்த்", t, re.I):
        return "monthly"
    if re.search(r"week|vaara|வார|வீக்", t, re.I):
        return "weekly"
    if re.search(r"daily|day\b|per\s*day|naal|naalu?\s*ku|dina|நாள்|டெய்லி|தினம்", t, re.I) and not re.search(r"full\s*day", t, re.I):
        return "daily"
    return None


def shift(text: str) -> str | None:
    t = text or ""
    if re.search(r"part\s*-?\s*time|paguthi|pagudhi|பார்ட்\s*டைம்|பகுதி", t, re.I):
        return "Part time"
    if re.search(r"full\s*-?\s*(day|time)|muzhu|ஃபுல்\s*டே|ஃபுல்\s*டைம்|முழு", t, re.I):
        return "Full day"
    if re.search(r"morning|kaalai|kaalaila|மார்னிங்|காலை", t, re.I):
        return "Morning"
    if re.search(r"evening|night|saayangaalam|maalai|raathri|ஈவினிங்|மாலை|நைட்|இரவு", t, re.I):
        return "Evening"
    return None


def experience(text: str) -> str | None:
    t = text or ""
    if re.search(r"fresher|freshers|anubavam\s+illa|experience\s+(venam|vendaam|illa)|ஃப்ரெஷர்|அனுபவம்\s*இல்ல", t, re.I):
        return "Fresher"
    m = re.search(r"(\d{1,2})\s*(?:to|-|–|முதல்)\s*(\d{1,2})\s*(?:years?|yrs?|varusham|varudam|இயர்ஸ்|வருஷம்|வருடம்)?", t, re.I)
    if m and int(m.group(1)) < int(m.group(2)) <= 30:
        return f"{m.group(1)}-{m.group(2)} years"
    m = re.search(r"(\d{1,2})\s*\+?\s*(?:years?|yrs?|varusham|varudam|இயர்ஸ்|வருஷம்|வருடம்)", t, re.I)
    if m and 0 < int(m.group(1)) <= 30:
        return f"{m.group(1)}+ years"
    if re.search(r"\b(any|yaar\s*venaalum|ethuvum|edhuvum|paravala\w*)\b|யார்\s*வேணாலும்|பரவால்ல", t, re.I):
        return "Any"
    return None


def gender(text: str) -> str | None:
    t = text or ""
    if re.search(r"\b(any|both|yaar\s*venaalum|yaarum|rendum|ellarum|yaara\s*irundh\w*|paravaala\w*|paravala\w*)\b|"
                 r"யார்\s*வேணாலும்|யாரா\s*இருந்தா\S*|ரெண்டும்|எல்லாரும்|பரவால்ல|பரவாயில்ல", t, re.I):
        return "any"
    if re.search(r"\b(female|women|woman|ladies|lady|pombala|penn|பெண்)\w*|ஃபீமேல்|லேடீஸ்", t, re.I):
        return "female"
    if re.search(r"\b(male|men|man|gents|aambala|aambalai|ஆண்)\w*|மேல்|ஜென்ட்ஸ்|ஆம்பள\S*", t, re.I):
        return "male"
    return None


def age_range(text: str) -> str | None:
    m = re.search(r"\b(1[4-9]|[2-6]\d)\s*(?:to|-|–|muthal|முதல்)\s*([2-7]\d)\b", text or "", re.I)
    if m and int(m.group(1)) < int(m.group(2)):
        return f"{m.group(1)}-{m.group(2)}"
    return None


def benefits(text: str) -> list[str] | None:
    got = [name for name, rx in BENEFITS if re.search(rx, text or "", re.I)]
    if got:
        return got
    return [] if _NONE.search(text or "") else None


def accepts(step: str, text: str) -> bool:
    """The reply answers this job-post step ("yaar venaalum" at gender, "food stay" at benefits)."""
    fn = {"jkind": salary_kind, "jshift": shift, "jexp": experience, "jgender": gender, "jage": age_range,
          "jbenefits": benefits}.get(step)
    if fn and fn(text) is not None:
        return True
    if step == "jtiming" and re.search(r"\d{1,2}(?::\d\d)?\s*(?:am|pm)?\s*(?:to|-|–|முதல்|la\s*irundhu)\s*\d", text or "", re.I):
        return True                              # "இல்ல 10 to 8 வை": a custom time, not a "no"
    return step in ("jtiming", "jage") and same(text)


def same(text: str) -> bool:
    return bool(_SAME.search(text or ""))


def from_one_shot(text: str, d: dict) -> None:
    """Every field named in one sentence (the role / salary / vacancies are read by hr_editor)."""
    sh = shift(text)
    if sh:
        d["shift"] = sh
    for key, fn in (("experience", experience), ("gender", gender), ("age_range", age_range)):
        v = fn(re.sub(r"\b\d{3,7}\b", " ", text) if key != "age_range" else text)
        if v:
            d[key] = v
    b = [name for name, rx in BENEFITS if re.search(rx, text or "", re.I)]
    if b:
        d["benefits"] = b


def fill_defaults(d: dict) -> None:
    """One-shot: the fields not said take the usual values."""
    d["vacancies"] = d.get("vacancies") or 1
    for k, v in DEFAULTS.items():
        if d.get(k) is None:
            d[k] = list(v) if isinstance(v, list) else v
    if not d.get("start_time"):
        d["start_time"], d["end_time"] = SHIFT_HOURS[d["shift"]]


# ---------------------------------------------------------------- the spoken questions (warm, short)
def _hm(t: str) -> str:
    h, m = int(t[:2]), int(t[3:5])
    return f"{(h % 12) or 12}{':%02d' % m if m else ''} {'AM' if h < 12 else 'PM'}"


def money(n: float) -> str:
    return f"₹{n:,.0f}"


def _kind_word(kind: str, lang: str) -> str:
    return {"monthly": ("monthly", "மன்த்லி", "monthly"), "weekly": ("weekly", "வீக்லி", "weekly"),
            "daily": ("daily", "டெய்லி", "daily")}[kind][{L.EN: 0, L.TA: 1}.get(lang, 2)]


def ask(step: str, d: dict, lang: str) -> str:
    role = d.get("jrole") or ""
    if step == "jrole":
        return _t(lang, "Sure, let's do it together! Which job do you need people for - cook, waiter, manager?",
                  "கண்டிப்பா சார், சேர்ந்து பண்ணலாம்! எந்த வேலைக்கு ஆள் வேணும்—குக்கா, வெயிட்டரா, மேனேஜரா?",
                  "Kandippa sir, serndhu pannalaam! Endha velaikku aal venum - cook ah, waiter ah, manager ah?")
    if step == "vacancies":
        return _t(lang, f"{role} - how many people do you need?", f"{role} - எத்தனை பேர் வேணும்?",
                  f"{role} - ethana per venum?")
    if step == "jkind":
        return _t(lang, "Is the salary monthly, daily or weekly?", "சேலரி மன்த்லியா, டெய்லியா, வீக்லியா சார்?",
                  "Salary monthly ah, daily ah, weekly ah sir?")
    if step == "jsalary":
        return _t(lang, "How much salary can we offer?", "சேலரி அமௌன்ட் எவ்வளவு தரலாம்?", "Salary amount evlo tharalaam?")
    if step == "jshift":
        return _t(lang, "Which shift - morning, evening, full day, or part time?",
                  "எந்த ஷிஃப்ட்—மார்னிங், ஈவினிங், ஃபுல் டே, இல்ல பார்ட் டைமா?",
                  "Endha shift - morning, evening, full day, illa part time ah?")
    if step == "jtiming":
        sh = d.get("shift") or "Full day"
        st, et = SHIFT_HOURS[sh]
        when = f"{_hm(st)} to {_hm(et)}"
        if sh == "Full day":                     # "வழக்கமா" (usually) only for the full day
            return _t(lang, f"Usually a full day is morning {when} - keep the same timing?",
                      f"வழக்கமா மார்னிங் {when} வைக்கலாம், இதே டைமா?",
                      f"Vazhakkama morning {when} vaikkalaam, idhe time ah?")
        ta = {"Morning": f"மார்னிங் {when}", "Evening": f"ஈவினிங் {when}", "Part time": f"பார்ட் டைம்க்கு ஈவினிங் {when}"}[sh]
        tg = {"Morning": f"Morning {when}", "Evening": f"Evening {when}", "Part time": f"Part time ku evening {when}"}[sh]
        en = {"Morning": f"morning {when}", "Evening": f"evening {when}", "Part time": f"evening {when} for part time"}[sh]
        return _t(lang, f"Shall we keep {en}, or will you tell me another time?",
                  f"{ta} வைக்கலாமா, இல்ல வேற டைம் சொல்லட்டுமா?",
                  f"{tg} vaikkalaamaa, illa vera time sollattumaa?")
    if step == "jexp":
        return _t(lang, "How much experience - fresher, 1 to 3 years, or 3 to 5 years?",
                  "எக்ஸ்பீரியன்ஸ் எவ்வளவு இருக்கணும்—ஃப்ரெஷரா, 1 to 3 இயர்ஸா, 3 to 5 இயர்ஸா?",
                  "Experience evlo irukkanum - fresher ah, 1 to 3 years ah, 3 to 5 years ah?")
    if step == "jgender":
        return _t(lang, "Male, female, or can anyone apply?", "மேல், ஃபீமேல், இல்ல யார் வேணாலும் அப்ளை பண்ணலாமா?",
                  "Male, female, illa yaar venaalum apply pannalaamaa?")
    if step == "jage":
        return _t(lang, "Shall we keep the age range 18 to 35, or something else?",
                  "ஏஜ் ரேஞ்ச் 18 to 35 வைக்கலாமா இல்ல வேற ஏதாவது சொல்லட்டுமா?",
                  "Age range 18 to 35 vaikkalaamaa illa vera edhaavadhu sollattumaa?")
    if step == "jbenefits":
        return _t(lang, "Will you give any of food, stay, bonus, ESI, PF?", "ஃபுட், ஸ்டே, போனஸ், ESI, PF ஏதாவது தரப்போறீங்களா?",
                  "Food, stay, bonus, ESI, PF edhaavadhu tharappooreengalaa?")
    raise KeyError(step)


def salary_ack(d: dict, lang: str) -> str:
    return _t(lang, f"{money(d['amount'])} {_kind_word(d['kind'], lang)} - a good salary! ",
              f"{money(d['amount'])} {_kind_word(d['kind'], lang)} — நல்ல சேலரி சார்! ",
              f"{money(d['amount'])} {_kind_word(d['kind'], lang)} - nalla salary sir! ")


def again(step: str, lang: str) -> str:
    hint = {"jkind": ("monthly, daily or weekly", "மன்த்லி, டெய்லி, இல்ல வீக்லி", "monthly, daily illa weekly"),
            "jsalary": ("an amount like 15000", "15000 மாதிரி ஒரு அமௌன்ட்", "15000 maadhiri oru amount"),
            "jshift": ("morning, evening, full day or part time", "மார்னிங், ஈவினிங், ஃபுல் டே, இல்ல பார்ட் டைம்",
                       "morning, evening, full day illa part time"),
            "jtiming": ("yes, or a time like 8 AM to 4 PM", "சரி, இல்ல 8 AM to 4 PM மாதிரி", "sari, illa 8 AM to 4 PM maadhiri"),
            "jexp": ("fresher, 1 to 3 years, 3 to 5 years or any", "ஃப்ரெஷர், 1 to 3 இயர்ஸ், 3 to 5 இயர்ஸ், இல்ல யார் வேணாலும்",
                     "fresher, 1 to 3 years, 3 to 5 years illa any"),
            "jgender": ("male, female or anyone", "மேல், ஃபீமேல், இல்ல யார் வேணாலும்", "male, female illa yaar venaalum"),
            "jage": ("yes, or a range like 20 to 40", "சரி, இல்ல 20 to 40 மாதிரி", "sari, illa 20 to 40 maadhiri"),
            "jbenefits": ("food, stay, bonus, ESI, PF - or none", "ஃபுட், ஸ்டே, போனஸ், ESI, PF - இல்ல எதுவும் இல்ல",
                          "food, stay, bonus, ESI, PF - illa edhuvum illa")}[step]
    return _t(lang, f"Sorry, please say {hint[0]}.", f"மன்னிச்சுக்கோங்க சார், {hint[1]} சொல்லுங்க.",
              f"Sorry sir, {hint[2]} sollunga.")


# ---------------------------------------------------------------- summary and the row
def _gender_word(g: str, lang: str) -> str:
    return {"male": ("Male", "மேல்", "Male"), "female": ("Female", "ஃபீமேல்", "Female"),
            "any": ("Anyone", "யார் வேணாலும்", "Yaar venaalum")}[g][{L.EN: 0, L.TA: 1}.get(lang, 2)]


def summary(d: dict, lang: str) -> str:
    hrs = f"{_hm(d['start_time'])} - {_hm(d['end_time'])}"
    ben = ", ".join(d.get("benefits") or []) or _t(lang, "none", "இல்ல", "illa")
    lines = [f"{d['jrole']} - {d['vacancies']} " + _t(lang, "people", "பேர்", "per"),
             f"{money(d['amount'])} {_kind_word(d['kind'], lang)}",
             f"{d['shift']} ({hrs})",
             _t(lang, "Experience", "எக்ஸ்பீரியன்ஸ்", "Experience") + f": {d['experience']}",
             _t(lang, "Gender", "ஜெண்டர்", "Gender") + f": {_gender_word(d['gender'], lang)}",
             _t(lang, "Age", "ஏஜ்", "Age") + f": {d['age_range']}",
             _t(lang, "Benefits", "பெனிஃபிட்ஸ்", "Benefits") + f": {ben}",
             _t(lang, "City", "ஊர்", "Ooru") + f": {d['city']}"]
    head = _t(lang, "Here is the job post:", "வேலை அறிவிப்பு இப்படி இருக்கு சார்:", "Job post idho sir:")
    tail = _t(lang, "Shall I post it as it is? (Yes / No)", "இதை அப்படியே போஸ்ட் பண்ணிடலாமா சார்? (ஆமா / வேண்டாம்)",
              "Idha appadiye post pannidalaamaa sir? (Yes / No)")
    return head + "\n" + "\n".join(f"• {x}" for x in lines) + "\n" + tail


def posted(d: dict, lang: str) -> str:
    return _t(lang, f"The job post is live! Your {d['jrole']} post ({d['vacancies']} people) is up - candidates can apply now.",
              f"வேலை அறிவிப்பு போட்டாச்சு! உங்க {d['jrole']} போஸ்ட் ({d['vacancies']} பேர்) லைவ்ல இருக்கு சார் - "
              f"இனி கேண்டிடேட்ஸ் அப்ளை பண்ணலாம்.",
              f"Job post pottaachu! Unga {d['jrole']} post ({d['vacancies']} per) live la irukku sir - ippo candidates "
              f"apply pannalaam.")


def row(d: dict) -> dict:
    """The hiring_posts columns for this post."""
    b = d.get("benefits") or []
    return {"job_type": "part_time" if d["shift"] == "Part time" else "full_time", "shift": d["shift"],
            "shift_timing": "night" if d["shift"] == "Evening" else "day", "experience": d["experience"][:50],
            "gender": d["gender"], "age_range": d["age_range"][:50], "benefits": json.dumps(b),
            "accomodation": 1 if "Stay" in b else 0}
