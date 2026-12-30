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
            ("Festival Bonus", r"bonus|festival|போனஸ்|ஃபெஸ்டிவல்|பண்டிகை"), ("ESI", r"\besi\b|இஎஸ்ஐ|ஈஎஸ்ஐ"),
            ("PF", r"\bpf\b|பிஎஃப்|பி\s*எஃப்")]
_NONE = re.compile(r"\b(no|none|illa|ille|edhuvum\s+illa|ethuvum\s+illa|onnum\s+illa|nothing|venam|vendaam)\b|"
                   r"எதுவும்\S*\s*இல்ல|எதுவுமே|ஒண்ணும்\s*இல்ல|இல்ல|வேண்டாம்|(?:தர|குடுக்க|கொடுக்க)\s*மாட்ட\S*|\bthara\s+maatt\w*", re.I)
_SAME = re.compile(r"\b(yes|ok+|okay|okey|okie|continue|continu\w*|proceed|go\s+ahead|next|sari|seri|aama|aamam|same|adhe|athe|athay|athae|athaye|adhaye|adhey|"
                   r"idhe|ithe|podhum|pothum|confirm|vechukalaam|vaikkalaam|fix\s+pannu\w*|set\s+pannu\w*|vai|vachudu|vechudu|"
                   r"vach+uk\w*|vech+uk\w*|vass?uk\w*|vachchuk\w*)\b|வச்சு\S*|வெச்சு\S*|வைச்சு\S*|"
                   r"சரி|ஆமா|இதே|அதே|வைக்கலாம்|போதும்|ஓகே|செட்\s*பண்ணு\S*|ஃபிக்ஸ்\s*பண்ணு\S*", re.I)


# "no preference" said any way: "parava ila", "prechana illa", "yaara irunthalum ok", "ethuva irunthalum paravala"
NO_PREF = re.compile(r"\b(?:parava\w*|paravaa\w*|prechan\w*|prachan\w*|prachn\w*|problem)\s+(?:onnum\s+)?(?:ila|illa|illai|illa\w*|ille)\b|"
                     r"\b(?:yaara|yaaru|evara|ethuva|edhuva|ethuvaa|edhuvaa|yethuva)\s+(?:\w+\s+)?(?:irunth\w*|irundh\w*)\b|"
                     r"\b(?:paravala\w*|paravaala\w*|doesn'?t\s+matter|no\s+preference)\b|பிரச்சன\S*\s*இல்ல|பரவா\S*|எதுவா\s*இருந்தா\S*|யாரா\s*இருந்தா\S*",
                     re.I)


# English said inside Tamil speech, as speech-to-text writes it ("த்ரீ இயர்ஸ்" -> "three iyars", "தவுசண்ட்" -> "thavusand",
# "ஒன் இயர்" -> "on year"): the sound-alike -> the English word. Numbers become digits so every parser reads them.
_SOUND = [(r"thavu?sa?nd|thousan[dt]?|tausand|thausand|thavsand|aayiram|ayiram", "thousand"),
          (r"handra[dt]|hundre[dt]|nooru", "hundred"),
          (r"iyars?|yeers?|yiars?|yearsu|varusham|varudam|varsham", "years"),
          (r"ekspeeriyans\w*|ekspiriyan\w*|experiyan\w*|experi[cs]e\w*|expiriance\w*|eksperi\w*", "experience"),
          (r"feemel\w*|fimel\w*|female\w*|pombal\w*", "female"), (r"meil|mel|maale|aambal\w*", "male"),
          (r"jaa?[pb]\w*|jaa?k+", "job"), (r"post+[du]?u?|posd\w*|posttu", "post"),
          (r"eevining|eveni?ng|iivining", "evening"), (r"maarning|morni?ng|maaning", "morning"),
          (r"vass?uk+o\w*|vach+uk+o\w*|vech+uk+o\w*|vaccu\w*|vachchu\w*", "vai"), (r"fud|fuud", "food"), (r"sde|stei|sday", "stay")]
_NUM = [(r"on|won|van|one|wan", 1), (r"doo|too|tu|two|du", 2), (r"three|thri|tree|dhree|thiri|dhri", 3), (r"foor|four|faur", 4),
        (r"faiv|five|baiv", 5), (r"siks|six", 6), (r"seven|sevan|sevvan", 7), (r"eit|eight|yeit", 8), (r"nain|nine", 9),
        (r"den|ten|then", 10), (r"dvelv|twelve|tvelv", 12), (r"fifdeen|fifteen|fiftin", 15), (r"dvendi|twenty|tvendi|twendy", 20),
        (r"dharti|thirty|thardi|therti", 30), (r"fordi|forty|fourty", 40), (r"fifdi|fifty", 50)]


def heard(text: str) -> str:
    """A job-post answer read as it was SAID: the original plus a reading with Tamil-script words romanised and the
    spoken English numbers / words fixed. "தவுசண்ட் ருபீஸ் தர" -> "... 1000 rupees thara"; "உன் இருந்தால் போதும்"
    (at the experience) -> "... 1 irunthaal pothum". The original stays first, so nothing it said is lost."""
    import tanglish_normalizer as T
    t = text or ""
    out = " ".join(T._romanize(w) if L.TAMIL_SCRIPT_RE.search(w) else w for w in re.split(r"\s+", t.strip()))
    out = re.sub(r"[.,!?]+", " ", out)
    for rx, word in _SOUND:
        out = re.sub(rf"\b(?:{rx})\b", word, out, flags=re.I)
    num = "|".join(rx for rx, _ in _NUM)
    def _n(w):
        return next(n for rx, n in _NUM if re.fullmatch(rx, w, re.I))
    out = re.sub(rf"\b({num})\s+thousand\b", lambda m: str(_n(m.group(1)) * 1000), out, flags=re.I)
    out = re.sub(rf"\b({num})\s+hundred\b", lambda m: str(_n(m.group(1)) * 100), out, flags=re.I)
    out = re.sub(r"(?<!\d\s)\bthousand\b", "1000", out, flags=re.I)
    out = re.sub(r"\b(\d+)\s+thousand\b", lambda m: str(int(m.group(1)) * 1000), out, flags=re.I)
    out = re.sub(rf"\b({num})\b(?=\s+(?:years?|experience|per|peru|aal\w*|irun\w*|irund\w*|pod\w*|poth\w*|venum|staff|people))",
                 lambda m: str(_n(m.group(1))), out, flags=re.I)
    out = re.sub(r"\bun\b(?=\s+(?:years?|irun\w*|irund\w*))", "1", out, flags=re.I)     # "உன் இருந்தா போதும்" = "one"
    out = re.sub(r"\s+", " ", out).strip()
    plain = re.sub(r"\s+", " ", re.sub(r"[.,!?]+", " ", t)).strip()
    return t if out.lower() == plain.lower() else f"{t} | {out}"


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
    if re.search(r"evening|night|saaya?ng\w*|sayang\w*|maalai|raathri|ஈவினிங்|மாலை|நைட்|இரவு", t, re.I):
        return "Evening"
    return None


def experience(text: str) -> str | None:
    t = text or ""
    if re.search(r"fresher|freshers|anubavam\s+illa|(?:experience|exp|athalm|athellam|athelam|adhellam|adhelam|athu\s*ellam|"
                 r"adhu\s*ellam)\s+(?:onnum\s+)?(?:venam|venaam|vendaam|vendam|thevai\s*illa|illa|ilana\s+ok|venda)|"
                 r"ஃப்ரெஷர்|அனுபவம்\s*(?:இல்ல|வேணாம்|வேண்டாம்)|(?:அதெல்லாம்|எக்ஸ்பீரியன்ஸ்)\s*(?:வேணாம்|வேண்டாம்|தேவையில்ல)", t, re.I):
        return "Fresher"
    if re.search(r"\b(?:prechan\w*|prachan\w*|prachn\w*|problem)\s+(?:onnum\s+)?(?:ila|illa|illai|illa\w*)\b|"
                 r"\b(?:ethuva|edhuva|ethuvaa|edhuvaa|evlo|yethuva)\s+(?:\w+\s+)?(?:irunth\w*|irundh\w*)\s*(?:um\s+)?(?:ok|okay|paravala\w*)|"
                 r"\bany\s+(?:experience|exp)\b|பிரச்சன\S*\s*இல்ல|எதுவா\s*இருந்தாலும்", t, re.I):
        return "Fresher / Any"
    m = re.search(r"(\d{1,2})\s*(?:to|-|–|முதல்)\s*(\d{1,2})\s*(?:years?|yrs?|varusham|varudam|இயர்ஸ்|வருஷம்|வருடம்)?", t, re.I)
    if m and int(m.group(1)) < int(m.group(2)) <= 30:
        return f"{m.group(1)}-{m.group(2)} years"
    m = re.search(r"(\d{1,2})\s*\+?\s*(?:years?|yrs?|varusham|varudam|இயர்ஸ்|வருஷம்|வருடம்)", t, re.I) or \
        re.search(r"\b(\d{1,2})\s+(?:years?\s+)?(?:irun\w*|irund\w*)\s+(?:pod\w*|poth\w*|ok|venum)", t, re.I)
    if m and 0 < int(m.group(1)) <= 30:
        return f"{m.group(1)}+ years"
    if re.search(r"\b(any|yaar\s*venaalum|ethuvum|edhuvum|paravala\w*)\b|யார்\s*வேணாலும்|பரவால்ல", t, re.I):
        return "Any"
    return None


def gender(text: str) -> str | None:
    t = text or ""
    if NO_PREF.search(t):
        return "any"
    if re.search(r"\b(any|anyone|anybody|both|yaar\s*venaalum|yaarum|rendum|ellarum|yaara\s*irundh\w*|paravaala\w*|paravala\w*)\b|"
                 r"யார்\s*வேணாலும்|யாரா\s*இருந்தா\S*|ரெண்டும்|எல்லாரும்|பரவால்ல|பரவாயில்ல", t, re.I):
        return "any"
    if re.search(r"\b(?:females?|women|woman|ladies|lady|pombala\w*|pombalai\w*|ponnunga|penn\w*)\b|பெண்|ஃபீமேல்|லேடீஸ்|பொம்பள\S*", t, re.I):
        return "female"
    if re.search(r"\b(?:males?|men|man|gents?|aambala\w*|aambalai\w*)\b|ஆண்|மேல்|ஜென்ட்ஸ்|ஆம்பள\S*", t, re.I):
        return "male"
    return None


def age_range(text: str) -> str | None:
    m = re.search(r"\b(1[4-9]|[2-6]\d)\s*(?:to|-|–|muthal|முதல்)\s*([2-7]\d)\b", text or "", re.I)
    if m and int(m.group(1)) < int(m.group(2)):
        return f"{m.group(1)}-{m.group(2)}"
    m2 = re.fullmatch(r"\s*(?:upto|up\s*to|under|below|max|maximum|age)?\s*(19|[2-7]\d)\s*(?:age|vayadhu|vayasu|years?|yrs?)?\s*",
                      (text or "").strip(" .!?"), re.I)
    if m2:
        return f"18-{m2.group(1)}"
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
    return step in ("jshift", "jtiming", "jage") and (same(text) or bool(NO_PREF.search(text or "")))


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
                  "கண்டிப்பா பாஸ், சேர்ந்து பண்ணலாம்! எந்த வேலைக்கு ஆள் வேணும்—குக்கா, வெயிட்டரா, மேனேஜரா?",
                  "Kandippa boss, serndhu pannalaam! Endha velaikku aal venum - cook ah, waiter ah, manager ah?")
    if step == "vacancies":
        return _t(lang, f"{role} - how many people do you need?", f"{role} - எத்தனை பேர் வேணும்?",
                  f"{role} - ethana per venum?")
    if step == "jkind":
        return _t(lang, "Is the salary monthly, daily or weekly?", "சேலரி மன்த்லியா, டெய்லியா, வீக்லியா பாஸ்?",
                  "Salary monthly ah, daily ah, weekly ah boss?")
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
        return _t(lang, "Male, female, or can anyone apply, boss?", "மேல், ஃபீமேல், இல்ல யார் வேணாலும் அப்ளை பண்ணலாமா பாஸ்?",
                  "Male, female, illa yaar venaalum apply pannalaamaa boss?")
    if step == "jage":
        return _t(lang, "Shall we keep the age range 18 to 35, or something else?",
                  "ஏஜ் ரேஞ்ச் 18 to 35 வைக்கலாமா இல்ல வேற ஏதாவது சொல்லட்டுமா?",
                  "Age range 18 to 35 vaikkalaamaa illa vera edhaavadhu sollattumaa?")
    if step == "jbenefits":
        return _t(lang, "Will you give food, stay or a festival bonus, boss? (Or tell me any other benefit.)",
                  "ஃபுட், ஸ்டே, ஃபெஸ்டிவல் போனஸ் ஏதாவது தர்றீங்களா பாஸ்? (இல்ல வேற ஏதாவது பெனிஃபிட்ஸ் இருந்தா சொல்லுங்க)",
                  "Food, stay, festival bonus edhaavadhu tharreengalaa boss? (Illa vera edhaavadhu benefits irundhaa sollunga)")
    raise KeyError(step)


def salary_ack(d: dict, lang: str) -> str:
    return _t(lang, f"{money(d['amount'])} {_kind_word(d['kind'], lang)} - a good salary! ",
              f"{money(d['amount'])} {_kind_word(d['kind'], lang)} — நல்ல சேலரி பாஸ்! ",
              f"{money(d['amount'])} {_kind_word(d['kind'], lang)} - nalla salary boss! ")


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
            "jbenefits": ("food, stay, festival bonus - or none", "ஃபுட், ஸ்டே, ஃபெஸ்டிவல் போனஸ் - இல்ல எதுவும் இல்ல",
                          "food, stay, festival bonus - illa edhuvum illa")}[step]
    return _t(lang, f"Sorry boss, please say {hint[0]}.", f"சாரி பாஸ், {hint[1]} சொல்லுங்க.",
              f"Sorry boss, {hint[2]} sollunga.")


# ---------------------------------------------------------------- summary and the row
def _gender_word(g: str, lang: str) -> str:
    return {"male": ("Male", "மேல்", "Male"), "female": ("Female", "ஃபீமேல்", "Female"),
            "any": ("Anyone", "யார் வேணாலும்", "Yaar venaalum")}[g][{L.EN: 0, L.TA: 1}.get(lang, 2)]


ROLE_TA = {"cook": "குக்", "waiter": "வெயிட்டர்", "manager": "மேனேஜர்", "cashier": "கேஷியர்", "helper": "ஹெல்பர்",
           "cleaner": "கிளீனர்", "biryani master": "பிரியாணி மாஸ்டர்", "parotta master": "பரோட்டா மாஸ்டர்",
           "delivery boy": "டெலிவரி பாய்", "supplier": "சப்ளையர்", "chef": "செஃப்"}
_COUNT_TA = {1: "ஒருத்தர்", 2: "ரெண்டு பேர்", 3: "மூணு பேர்", 4: "நாலு பேர்", 5: "அஞ்சு பேர்"}
_COUNT_TG = {1: "oruthar", 2: "rendu per", 3: "moonu per", 4: "naalu per", 5: "anju per"}
_SHIFT_W = {"Full day": ("full day", "ஃபுல் டே", "full day"), "Morning": ("morning", "மார்னிங்", "morning"),
            "Evening": ("evening", "ஈவினிங்", "evening"), "Part time": ("part time", "பார்ட் டைம்", "part time")}


def _i(lang: str) -> int:
    return {L.EN: 0, L.TA: 1}.get(lang, 2)


def _exp_words(e: str, lang: str) -> str:
    if e == "Fresher":
        return _t(lang, "freshers welcome", "ஃப்ரெஷர்ஸ் ஓகே", "freshers ok")
    if e == "Fresher / Any":
        return _t(lang, "freshers or any experience ok", "ஃப்ரெஷர்ஸ் இல்ல யாரா இருந்தாலும் ஓகே", "freshers illa any experience ok")
    if e == "Any":
        return _t(lang, "any experience", "எக்ஸ்பீரியன்ஸ் கட்டாயம் இல்ல", "experience kattaayam illa")
    m = re.match(r"(\d+)-(\d+) years", e)
    if m:
        return _t(lang, f"{m[1]} to {m[2]} years experience", f"{m[1]} to {m[2]} இயர்ஸ் எக்ஸ்பீரியன்ஸ்", f"{m[1]} to {m[2]} years experience")
    m = re.match(r"(\d+)\+ years", e)
    if m:
        return _t(lang, f"at least {m[1]} years experience", f"குறைஞ்சது {m[1]} இயர்ஸ் எக்ஸ்பீரியன்ஸ்", f"kuranjadhu {m[1]} years experience")
    return e


def _benefit_words(b: list, lang: str) -> str:
    if not b:
        return _t(lang, "no extra benefits", "எக்ஸ்ட்ரா பெனிஃபிட்ஸ் எதுவும் இல்ல", "extra benefits edhuvum illa")
    ta = {"Food": "ஃபுட்", "Stay": "ஸ்டே", "Festival Bonus": "ஃபெஸ்டிவல் போனஸ்"}
    names = ", ".join(ta.get(x, x) if lang == L.TA else x for x in b)
    return _t(lang, f"benefits: {names}", f"பெனிஃபிட்ஸ்: {names}", f"benefits: {names}")


def summary(d: dict, lang: str) -> str:
    """The read-back before saving: one warm spoken sentence with every field (TTS reads it in one go)."""
    i = _i(lang)
    role = d["jrole"]
    role_ta = ROLE_TA.get(role.lower(), role)
    n = int(d["vacancies"])
    amt = f"{d['amount']:,.0f}"
    pay = {"monthly": (f"Rs.{amt} a month", f"மாசம் {amt} ரூபாய் சம்பளம்", f"maasam Rs.{amt} salary"),
           "weekly": (f"Rs.{amt} a week", f"வாரம் {amt} ரூபாய் சம்பளம்", f"vaaram Rs.{amt} salary"),
           "daily": (f"Rs.{amt} a day", f"ஒரு நாளைக்கு {amt} ரூபாய் சம்பளம்", f"oru naalaikku Rs.{amt} salary")}[d["kind"]][i]
    hrs = f"{_hm(d['start_time'])} to {_hm(d['end_time'])}"
    shift = f"{_SHIFT_W[d['shift']][i]} {hrs} " + _t(lang, "shift", "ஷிஃப்ட்", "shift")
    gender = {"any": ("anyone can apply", "யார் வேணாலும் அப்ளை பண்ணலாம்", "yaar venaalum apply pannalaam"),
              "male": ("men only", "ஆம்பளைங்க மட்டும்", "aambalainga mattum"),
              "female": ("women only", "லேடீஸ் மட்டும்", "ladies mattum")}[d["gender"]][i]
    age = d["age_range"].replace("-", " to ")
    parts = [_t(lang, f"{n} {role}" + ("s" if n > 1 else ""), f"{role_ta} ரோலுக்கு {_COUNT_TA.get(n, f'{n} பேர்')}",
                f"{role} role ku {_COUNT_TG.get(n, f'{n} per')}"),
             pay, shift, _exp_words(d["experience"], lang), gender,
             _t(lang, f"age {age}", f"ஏஜ் {age}", f"age {age}"), _benefit_words(d.get("benefits") or [], lang)]
    return _t(lang, "Super, boss! " + ", ".join(parts) + " - shall I post it as it is?",
              "சூப்பர் பாஸ்! " + ", ".join(parts) + " — இதை அப்படியே போஸ்ட் பண்ணிடவா?",
              "Super boss! " + ", ".join(parts) + " - idha appadiye post pannidavaa?")


def description(d: dict) -> str:
    """The job_description saved with the post: 3 short points from the role, shift, timing and experience."""
    hrs = f"{_hm(d.get('start_time') or '09:00:00')} to {_hm(d.get('end_time') or '21:00:00')}"
    exp = d.get("experience") or "Any"
    exp_line = "Freshers are welcome - we will train you." if exp in ("Fresher", "Any", "Fresher / Any") else f"Experience needed: {exp}."
    return "\n".join([f"• Work as {d.get('jrole') or 'staff'} at our restaurant ({d.get('vacancies') or 1} opening{'s' if int(d.get('vacancies') or 1) > 1 else ''}).",
                      f"• {d.get('shift') or 'Full day'} shift, {hrs}.",
                      f"• {exp_line}"])


def posted(d: dict, lang: str) -> str:
    return _t(lang, f"The job post is live! Your {d['jrole']} post ({d['vacancies']} people) is up - candidates can apply now.",
              f"வேலை அறிவிப்பு போட்டாச்சு! உங்க {d['jrole']} போஸ்ட் ({d['vacancies']} பேர்) லைவ்ல இருக்கு பாஸ் - "
              f"இனி கேண்டிடேட்ஸ் அப்ளை பண்ணலாம்.",
              f"Job post pottaachu! Unga {d['jrole']} post ({d['vacancies']} per) live la irukku boss - ippo candidates "
              f"apply pannalaam.")


def row(d: dict) -> dict:
    """The hiring_posts columns for this post."""
    b = d.get("benefits") or []
    return {"job_type": "part_time" if d["shift"] == "Part time" else "full_time", "shift": d["shift"],
            "job_description": description(d),
            "shift_timing": "night" if d["shift"] == "Evening" else "day", "experience": d["experience"][:50],
            "gender": d["gender"], "age_range": d["age_range"][:50], "benefits": json.dumps(b),
            "accomodation": 1 if "Stay" in b else 0}
