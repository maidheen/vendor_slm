"""HR changes by chat: shortlist / reject / interview / hire applicants, add a Ziddu user as own staff by phone,
lay off Ziddu-hired staff, open / close job posts.

Safety, the same way as the menu editor:
- Only for the HR tab. The HR conversation runs when the server's database is config.HR_EDIT_DB (default ziddu_db).
- Nothing is written until the vendor says Yes to a summary of the exact change.
- The Yes is SAVED only on the test copy (config.TEST_DB, ziddu_test), or on the live database when
  SLM_HR_LIVE_WRITES=1. Default (0): on live data the whole HR flow is talked through, but nothing is written.
- Writes use their own DB account (vendor_slm_hr) that can touch only the HR tables, and every statement is limited
  to the logged-in vendor's rows (vendor_id = ...). A person (employees / users row) who is also linked to ANOTHER
  vendor is never renamed or re-numbered from here: those rows are shared between shops.
- Every change is appended to logs/hr_changes.log.
Rows are written the way the Ziddu app writes them (worked out from the app's own rows):
- hire: applicant -> hired (is_selected = 1, joining_date), a Ziddu staff row, an employment_progress row
- own staff: a staff row (own_staff) for an existing Ziddu user found by phone number
- layoff: an employee_layoff row for the staff's employment_progress (3 days notice, like the app's rows)
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
import urllib.parse
from dataclasses import dataclass, field

import pymysql

import config as C
import step_interpreter
import hr_jobpost
import tanglish_normalizer
import language as L

EN, TA, TG = L.EN, L.TA, L.TANGLISH
LOG_FILE = os.getenv("SLM_HR_LOG") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "hr_changes.log")


def enabled() -> bool:
    """The HR conversation (job post, hire, leave ...) runs on this database."""
    return C.DB_NAME == C.HR_EDIT_DB


# S4: an employees row linked to another vendor is shared - the UPDATE itself refuses it too (0 rows -> rolled back)
_NOT_SHARED = (" AND NOT EXISTS (SELECT 1 FROM staff s WHERE s.employee_id = employees.id AND s.vendor_id <> %s)"
               " AND NOT EXISTS (SELECT 1 FROM applicants a WHERE a.employee_id = employees.id AND a.vendor_id <> %s)")


def writes_allowed() -> bool:
    """The final Yes may be saved: the test copy, or live data only with SLM_HR_LIVE_WRITES=1."""
    return C.HR_EDIT_DB == C.TEST_DB or C.HR_LIVE_WRITES


def _t(lang: str, en: str, ta: str, tg: str) -> str:
    return {EN: en, TA: ta, TG: tg}[lang]


def _money(v) -> str:
    f = float(v)
    return f"{f:,.0f}" if f == int(f) else f"{f:,.2f}"


# ---------------------------------------------------------------- reading the vendor's words
ASKING = re.compile(r"\b(yaar\w*|yaru|who|evlo|ethana|ethun\w*|how\s+many|list|eppo|when|enna|what|which|aanavanga|aanaanga|"
                    r"aachaa?|aacha|aagiducha|pannitt?eengala|pannirukk?\w*|pannaanga|pannanga|status)\b|\?", re.I)
INTERVIEW = re.compile(r"\b(inter\s*view\w*|interv[ie]?w\w*|intervew\w*|intrview\w*|intreview\w*|interveiw\w*|intervu\w*)\b|நேர்காணல்", re.I)
# reading the interview list, not scheduling one: "my interviews", "எனது நேர்காணல்", "நேர்காணல் பட்டியல்", "interviews kaattu"
INTERVIEW_READ = re.compile(
    r"^\s*(?:(?:my|en|ennoda|enoda|enakku|our|namma|enga|upcoming|scheduled|all|ella|ellaa|எனது|என்|என்னுடைய|எங்க|"
    r"நம்ம|எல்லா)\s+)*(?:interviews?|நேர்காணல்\S*)(?:\s+(?:list|kaattu|kaatunga|show|details?|sollu|ellam|ellaam|"
    r"பட்டியல்|காட்டு|விவரம்|எல்லாம்))*\s*[?.!]*\s*$", re.I)
SHORTLIST = re.compile(r"\bshort\s*list\w*\b", re.I)
REJECT = re.compile(r"\breject\w*\b|\bvendaam\b|நிராகரி", re.I)
HIRE = re.compile(r"\b(hire|hiring|select|eduk\w*|edu|appoint\w*)\b|வேலைக்கு எடு", re.I)
ADD = re.compile(r"\b(add|seru|serungal?|serkk?\w*|serthu\w*|sethudu|sethunga|sethuvidu|sethuru|join\s+pann\w*)\b|சேர்", re.I)
LAYOFF = re.compile(r"\b(lay\s*of+\w*|laof+\w*|leyoff\w*|fire|thookk?\w*|velaiya\s+vittu\w*|anupp\w*)\b|நீக்கு", re.I)
JOB = re.compile(r"\b(job\w*|vacanc\w*|post\w*|velai)\b|வேலை", re.I)
JOB_NEW = re.compile(r"\b(new|pudhu|puthu|puthiya|pudhiya|create\w*|podu|poda\w*|podu\w*|potu\w*|podunga|add|venum|vendum|ready|polaa?m\w*)\b|"
                     r"புதிய|வேணும்|வேண்டும்|போடு\S*|போஸ்ட்\s*பண்ணு", re.I)
JOB_STOP = {"enakku", "enaku", "oru", "a", "an", "the", "new", "pudhu", "puthu", "puthiya", "pudhiya", "create", "podanum", "podu",
            "please", "pls", "job", "jobs", "post", "posts", "vacancy", "velai", "ku", "kku", "ah", "la", "add", "pannu", "pannanum",
            "venum", "vendum", "i", "want", "to", "need", "open", "for", "our", "my", "shop", "hotel", "naan", "nan", "namma", "oru",
            "ippo", "bro", "sir", "konjam", "podunga", "poda", "potu", "kaga", "kaaga"}
LEAVE = re.compile(r"\b(leave|leav|leeve|leve|lieve|vidumurai|vidupp?u)\b|லீவ்|லீவு|விடுப்பு|விடுமுறை", re.I)
TODAY = re.compile(r"\b(today|inniku|innaiku|indru|inaiku|innikku|ippo)\b|இன்று|இன்னைக்கு", re.I)
REASON = re.compile(r"(?:reason|kaaranam|karanam|because|coz|bcz|due\s+to)\s*[:\-]?\s*(.+)$", re.I)
REASON_WORDS = re.compile(r"\b(fever|sick\w*|udambu\s+\w+|kaichal|function|marriage|kalyanam|emergency|personal|hospital|"
                          r"family|ooru\w*|native|festival|thiruvizha)\b", re.I)
SHOW = re.compile(r"\b(kaat\w*|kaatu|show|list|display|paar\w*|sollu|solunga|sollunga)\b|காட்டு", re.I)
DO = re.compile(r"\b(pann\w*|podu|poda\w*|potu\w*|podunga|vai|vaiyi|set|create)\b", re.I)
GENERIC_PEOPLE = re.compile(r"^(per|peru|pear|member\w*|aal\w*|people|person\w*|staff\w*|employee\w*|workers?|aalunga|paer)$", re.I)
CLOSE = re.compile(r"\b(close\w*|stop\w*|mudi\w*|niruth\w*|off|band)\b|மூடு", re.I)
OPEN = re.compile(r"\b(open\w*|re\s*open\w*|thira\w*|restart\w*|start\w*)\b|திற", re.I)
CANDIDATE = re.compile(r"\b([ck]and[a-z]{2,7}|applicant\w*)\b|விண்ணப்ப", re.I)
DIRECT = re.compile(r"\binterview\s*(illaa?ma\w*|illama\w*|illamal|venaa?m|vendaa?m|skip\w*|no)\b|\bwithout\s+(an\s+)?interview\b|"
                    r"\bdirect\w*\b|நேர்காணல் இல்லாமல்", re.I)
RESCHEDULE = re.compile(r"\b(re\s*schedul\w*|postpone\w*|prepone\w*|vera\s+(time|naal|neram)|time\s+maath\w*|maathi\s+vai\w*)\b", re.I)
RESULT = re.compile(r"\b(results?|rizalt\w*|mudivu)\b|முடிவு", re.I)
CORRECT = re.compile(r"\b(sry|sorry|soory|sori|wait|thappu|thapp\w*|mistake|correction|actually|illa\s+illa|wrong)\b", re.I)
ALL_PEOPLE = re.compile(r"\b(both|rendu\s*per\w*|ellar\w*|ellaa?r\w*|everyone|everybody|all|anaivar\w*|members?\w*)\b|எல்லோருக்கும்|இருவருக்கும்", re.I)
EDIT = re.compile(r"\b(maath\w*|mathu\w*|maathi\w*|change\w*|correct\w*|rename\w*|update\w*|edit\w*|sari\s*pannu)\b|மாற்று", re.I)
F_NAME = re.compile(r"\b(peru|peyar|name)\b|பெயர்", re.I)
F_ROLE = re.compile(r"\b(role|job|velai|position)\b|வேலை", re.I)
F_PHONE = re.compile(r"\b(number|phone|mobile|no|nambar)\b|எண்", re.I)
HOWTO = re.compile(r"\b(eppadi|epdi|eppdi|epadi|how)\b|எப்படி", re.I)
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{9})(?!\d)")
SALARY_TYPES = [("monthly", r"\b(month\w*|maas\w*|masam\w*|per\s+month|pm)\b|மாத"), ("daily", r"\b(day|daily|naal\s*k+u|nal\s*k+u|naalukku|naaluku|per\s+day|dhinam\w*|dhinasari)\b|நாளுக்கு|தினம்"),
                ("weekly", r"\b(week\w*|vaar\w*|varam\w*)\b|வார")]
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _today() -> dt.date:
    return dt.date.today()


WEEKDAYS = [  # Monday = 0
    ("monday", r"mon|thingal\w*|thinkal\w*|திங்கள்"), ("tuesday", r"tue|tues|sevvai\w*|chevvai\w*|செவ்வாய்"),
    ("wednesday", r"wed|budhan\w*|puthan\w*|bhudhan\w*|புதன்"), ("thursday", r"thu|thur|thurs|vi?yazhan\w*|vi?yalan\w*|வியாழன்"),
    ("friday", r"fri|velli\w*|வெள்ளி"), ("saturday", r"sat|sani\w*|shani\w*|சனி"), ("sunday", r"sun|nyayiru\w*|gnayiru\w*|nayiru\w*|ஞாயிறு")]


def _weekday(t: str) -> int | None:
    for i, (full, short) in enumerate(WEEKDAYS):
        if re.search(rf"\b({full}|{short})\b", t) or re.search(rf"({short.split('|')[-1]})", t) and not short.split('|')[-1].isascii():
            return i
    for w in re.findall(r"[a-z]{5,}", t):                # "firday", "wedensday", "thrusday"
        for i, (full, _) in enumerate(WEEKDAYS):
            if difflib.SequenceMatcher(None, w, full).ratio() >= 0.8:
                return i
    return None


def parse_date(text: str) -> dt.date | None:
    t = text.lower()
    today = _today()
    if re.search(r"\b(naa?lann?[ai]?k+u+|nalanniku|day after tomorrow|day after tmrw)\b|நாளை மறுநாள்", t):
        return today + dt.timedelta(days=2)
    if re.search(r"\b(n+a+l+a*i*k+[iu]+|naalaikku|tmrw|tmr|tomo|tom)\b|நாளை", t) or any(
            difflib.SequenceMatcher(None, w, "tomorrow").ratio() >= 0.75 for w in re.findall(r"[a-z]{5,}", t)):
        return today + dt.timedelta(days=1)
    wd = _weekday(t)
    if wd is not None:                            # "coming friday", "velli kizhamai", "next monday"
        ahead = (wd - today.weekday()) % 7
        if ahead == 0 and not re.search(r"\b(this|indha|inniku|today)\b", t):
            ahead = 7
        if re.search(r"\bnext\s+week\b|\badutha\s+vaaram\b", t) and ahead < 7:
            ahead += 7
        return today + dt.timedelta(days=ahead)
    if re.search(r"\b(inn?[ae]?i?k+u+|innaiku|today|udane)\b|இன்று", t):
        return today
    year_given = False
    m_iso = re.search(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b", t)
    m_num = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", t)
    m_mon = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+)?([a-z]{3})[a-z]*\b|\b([a-z]{3})[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
    m_ord = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b", t)
    if m_iso:
        y, mo, d = map(int, m_iso.groups())
        year_given = True
    elif m_num:
        d, mo = int(m_num.group(1)), int(m_num.group(2))
        y = int(m_num.group(3)) if m_num.group(3) else today.year
        y, year_given = (y + 2000 if y < 100 else y), bool(m_num.group(3))
    elif m_mon and (m_mon.group(2) in MONTHS or m_mon.group(3) in MONTHS):
        d, mo = (int(m_mon.group(1)), MONTHS[m_mon.group(2)]) if m_mon.group(2) in MONTHS else (int(m_mon.group(4)), MONTHS[m_mon.group(3)])
        y = today.year
    elif m_ord:                                   # "1st": that day of this month, or of next month if it is over
        d, mo, y = int(m_ord.group(1)), today.month, today.year
        try:
            day = dt.date(y, mo, d)
            if day < today:
                day = dt.date(y + (mo == 12), 1 if mo == 12 else mo + 1, d)
            return day
        except ValueError:
            return None
    else:
        return None
    try:
        day = dt.date(y, mo, d)
    except ValueError:
        return None
    if not year_given and day < today:
        try:
            day = dt.date(y + 1, mo, d)              # "5 jan" said in December = next year
        except ValueError:
            return None
    return day


def parse_time(text: str) -> tuple[int, int] | None:
    t = text.lower()
    part = re.search(r"\b(kaalai|kalai|morning|madhiyam|mathiyam|madhyanam|afternoon|noon|saa?yang?aa?lam|evening|maalai|night|raathiri)\b"
                     r"|காலை|மதியம்|மாலை|இரவு", t)
    bare = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\b", PHONE.sub(" ", t)) if part else None
    if part and bare and not re.search(r"\d\s*(am|pm|mani)", t) and 1 <= int(bare.group(1)) <= 12:
        h, mi, w = int(bare.group(1)), int(bare.group(2) or 0), part.group(0)
        if re.search(r"madhiyam|mathiyam|madhyanam|afternoon|noon|மதியம்", w) and h < 12 and h <= 5:
            h += 12
        elif re.search(r"saa?yang|evening|maalai|night|raathiri|மாலை|இரவு", w) and h < 12:
            h += 12
        return (h, mi) if 0 <= mi < 60 else None
    if part and re.search(r"^(madhiyam|mathiyam|noon|மதியம்)$", part.group(0)) and not re.search(r"\d", PHONE.sub(" ", t)):
        return (12, 0)
    m = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|mani\w*|o'?clock)\b|\b(\d{1,2}):(\d{2})\b", t)
    if not m:
        return None
    if m.group(4):
        h, mi, unit = int(m.group(4)), int(m.group(5)), ""
    else:
        h, mi, unit = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if unit.startswith("p") and h < 12:
        h += 12
    elif unit.startswith("a") and h == 12:
        h = 0
    elif not unit.startswith(("a", "p")) and 1 <= h <= 7:            # "3 manikku": working hours, so the afternoon
        h += 12
    if re.search(r"\b(saayangalam|evening|night|raathiri|maalai)\b|மாலை|இரவு", t) and h < 12:
        h += 12
    return (h, mi) if 0 <= h < 24 and 0 <= mi < 60 else None


def bare_hour(text: str) -> tuple[int, int] | None:
    """An answer to "what time?" with only a number: "11" -> 11 AM, "3" -> 3 PM (shop hours)."""
    t = PHONE.sub(" ", text.lower())
    t = re.sub(r"\b\d{1,2}(st|nd|rd|th)\b|\b\d{1,2}\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*", " ", t)
    m = re.findall(r"(?<![\d:/.-])(\d{1,2})(?:[:.](\d{2}))?(?![\d:/.-])", t)
    if len(m) != 1:
        return None
    h, mi = int(m[0][0]), int(m[0][1] or 0)
    if not 1 <= h <= 12 or mi > 59:
        return None
    return (h + 12 if 1 <= h <= 7 else h % 12 if h == 12 and False else h, mi)


_SPOKEN_SALARY_WORDS = [
    (r"\b(?:only|mattum)\b|ஒன்லி|மட்டும்", " "),
    # spoken thousands ("pathinanjaayiram", "பதினஞ்சாயிரம்", "irubathu aayiram"): longest stems first
    (r"\bpath(?:u\s+)?aay?iram\w*|\bpathayiram\w*", "10000"), (r"\bett(?:u\s+)?aay?iram\w*", "8000"),
    (r"\banj(?:u\s+)?aay?iram\w*|\baiyaayiram\w*", "5000"),
    (r"(?:muppath?anj\w*|muppathainth\w*|முப்பத்தஞ்ச|முப்பத்தைந்த)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "35000"),
    (r"(?:irup?b?v?ath?anj\w*|irupathainth\w*|இருபத்தஞ்ச|இருபத்தைந்த)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "25000"),
    (r"(?:pathinett\w*|padhinett\w*|பதினெட்ட)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "18000"),
    (r"(?:path?inanj\w*|padh?inanj\w*|pathinainth\w*|padhinainth\w*|பதினஞ்ச)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "15000"),
    (r"(?:panniran?d\w*|pannend\w*|பன்னெண்ட|பன்னிரெண்ட)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "12000"),
    (r"(?:aimbath\w*|aimpath\w*|ஐம்பத)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "50000"),
    (r"(?:naarpath\w*|naapath\w*|nalpath\w*|நாப்பத|நாற்பத)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "40000"),
    (r"(?:muppath\w*|முப்பத)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "30000"),
    (r"(?:irub?p?v?ath\w*|irupath\w*|iruvath\w*|இருவத)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "20000"),
    (r"(?:pathaay\w*|patha\s+aay\w*|pathu\s+aay\w*|பத்தா|பத்து\s*ஆ)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "10000"),
    (r"(?:ettaay\w*|ettu\s+aay\w*|எட்டாயிரம்)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "8000"),
    (r"(?:anjaay\w*|anju\s+aay\w*|அஞ்சாயிரம்|அஞ்சு\s*ஆயிரம்)\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)?(?=\s*(?:aay?iram|ayiram|aairam|ஆயிரம்|ாயிரம்)|\S*(?:aay?iram|ayiram|aairam|யிரம்))\S*(?:\s*(?:aay?iram|ayiram|aairam|ஆயிரம்))?", "5000"),

    (r"இருபதாயிரம்|இருபது\s*ஆயிரம்", "20000"),
    (r"பதினைந்தாயிரம்|பதினைந்து\s*ஆயிரம்", "15000"),
    (r"பத்தாயிரம்|பத்து\s*ஆயிரம்", "10000"),
    (r"பன்னிரண்டாயிரம்|பன்னிரண்டு\s*ஆயிரம்", "12000"),
    (r"முப்பதாயிரம்|முப்பது\s*ஆயிரம்", "30000"),
    (r"நாற்பதாயிரம்|நாற்பது\s*ஆயிரம்", "40000"),
    (r"ஐம்பதாயிரம்|ஐம்பது\s*ஆயிரம்", "50000"),
    (r"ஐயாயிரம்|ஐந்து\s*ஆயிரம்", "5000"),
    (r"(?:twenty|டுவெண்ட்டி|டுவெண்டி|ட்வெண்டி|ட்வென்டி|டுவென்டி)[,\s]+(?:five|ஃபைவ்|பைவ்|5000|5)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)?", "25000"),
    (r"(?:thirty|தேர்ட்டி|தர்ட்டி|தேர்டி)[,\s]+(?:five|ஃபைவ்|பைவ்|5000|5)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)?", "35000"),
    (r"(?:forty|ஃபோர்ட்டி|போர்ட்டி)[,\s]+(?:five|ஃபைவ்|பைவ்|5000|5)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)?", "45000"),
    (r"(?:இருபத்தி|இருபத்து|இருபதி)[,\s]+(?:5000|ஐந்தாயிரம்|அஞ்சாயிரம்|ஐயாயிரம்)", "25000"),
    (r"(?:முப்பத்தி|முப்பது)[,\s]+(?:5000|ஐந்தாயிரம்|அஞ்சாயிரம்|ஐயாயிரம்)", "35000"),
    (r"(?:நாற்பத்தி|நாற்பது)[,\s]+(?:5000|ஐந்தாயிரம்|அஞ்சாயிரம்|ஐயாயிரம்)", "45000"),
    (r"இருபத்தஞ்\S*(?:\s*(?:ஆயிரம்\S*|இரண்டா))?", "25000"),
    (r"(?:twenty|டுவெண்ட்டி|டுவெண்டி|ட்வெண்டி|ட்வென்டி|டுவென்டி)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)", "20000"),
    (r"(?:fifteen|ஃபிஃப்டீன்|ஃபிப்டீன்|பிப்டீன்)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)", "15000"),
    (r"(?:twelve|ட்வெல்வ்)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)", "12000"),
    (r"(?:ten|டென்)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)", "10000"),
    (r"(?:thirty|தேர்ட்டி|தர்ட்டி|தேர்டி)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)", "30000"),
    (r"(?:forty|ஃபோர்ட்டி|போர்ட்டி)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)", "40000"),
    (r"(?:fifty|ஃபிஃப்டி|ஃபிப்டி|பிப்டி|பிஃப்டி)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)", "50000"),
    (r"(?:five|ஃபைவ்)\s*(?:thousand|தவுசண்ட்|தவுசன்ட்|தௌசண்ட்)", "5000"),
    (r"(\d{1,3})\s*(?:தவுசண்ட்|தவுசன்ட்|தௌசண்ட்|ஆயிரம்)", r"\1k"),
]

_ROLE_VOICE_MAP = [
    (re.compile(r"ட்வீட்ட\S*|வெட்ட\S*|வெயிட்ட\S*|வெய்ட்ட\S*|சர்வர்\S*|சப்ளையர்\S*|\b(?:waiter\w*|waitress\w*|weter|vetter|veyitt?ar\w*|veitt?ar\w*|waitt?ar\w*|supplier\w*|server\w*)\b", re.I), "Waiter"),
    (re.compile(r"குக்\S*|சமையல்\S*|\b(?:cook\w*|chef|master)\b", re.I), "Cook"),
    (re.compile(r"கேஷியர்\S*|காஷியர்\S*|\bcashier\w*\b", re.I), "Cashier"),
    (re.compile(r"மேனேஜர்\S*|மெனேஜர்\S*|\bmanager\w*\b", re.I), "Manager"),
    (re.compile(r"கிளீனர்\S*|\bcleaner\w*\b", re.I), "Cleaner"),
    (re.compile(r"ஹெல்பர்\S*|\bhelper\w*\b", re.I), "Helper"),
    (re.compile(r"டெலிவரி\S*|\bdelivery\b", re.I), "Delivery"),
]


# how many people: digits, Tanglish / English / Tamil number words, STT spellings ("irandu", "rende", "renduper")
_COUNT_WORDS = [
    (1, r"one|onnu|onnu\s*per|oruthar\w*|oruvar\w*|oruthan|just\s+one|single|ஒருத்தர்\S*|ஒருவர்\S*|ஒன்னு|ஒண்ணு|ஒன்று"),
    (2, r"two|rendu|rende|randu|irandu|iranndu|irendu|renduper|couple|a\s+couple|ரெண்டு\S*|ரண்டு\S*|ரண்டி|இரண்டு\S*|இருவர்\S*|ரெண்டுபேர்\S*"),
    (3, r"three|moonu|moonuper|munu|moondru|மூணு\S*|மூன்று\S*|மூவர்\S*"),
    (4, r"four|naalu|nalu|naangu|நாலு\S*|நான்கு\S*"),
    (5, r"five|anju|ainthu|aindhu|அஞ்சு\S*|ஐந்து\S*"),
    (6, r"six|aaru|ஆறு"), (7, r"seven|ezhu|yezhu|ஏழு"), (8, r"eight|ettu|எட்டு"), (9, r"nine|onbadhu|onbathu|ஒன்பது"),
    (10, r"ten|pathu|paththu|பத்து"),
]
_PEOPLE_WORD = r"(?:per|peru|pear|perr|peruku|aal\w*|aalu|people|persons?|members?|staff|vacanc\w*|openings?|nabar\w*|ஆள்\S*|ஆளு|பேர்\S*|பேரு|நபர்\S*)"


def people_count(text: str, strict: bool = False) -> int | None:
    """The number of people in an answer ("rendu peru venum", "ரெண்டு ஆளு", "2 per podhum", "a couple").
    strict (the first sentence): only with a people word or a plural role ("2 waiters"), so "oru cook venum" is no count.
    A range ("2-3 per", "rendu moonu") is not a number: None, and the question is asked again."""
    t = (text or "").strip()
    if re.search(r"\b\d{1,2}\s*(?:-|to|or|illa|/)\s*\d{1,2}\s*" + _PEOPLE_WORD, t, re.I) or re.search(
            r"\b(?:rendu|two)\s+(?:moonu|three)\b|ரெண்டு\s*மூணு", t, re.I):
        return None
    t2 = re.sub(r"\b(?:rs\.?|₹)\s*\d[\d,]*|\b\d[\d,]{2,}\b", " ", t, flags=re.I)        # salaries are never a count
    if strict:
        m = re.search(r"\b(\d{1,2})\s*" + _PEOPLE_WORD + r"(?!\w)", t2, re.I) or \
            re.search(r"\b(\d{1,2})\s+(?!(?:years?|yrs|months?|days?|hours?|hrs|weeks?|times?|shifts?)\b)"
                      r"(?:[a-z]+\s+)?(?!(?:years?|yrs|months?|days?|hours?|hrs|weeks?)\b)[a-z]+(?:s|ers)\b", t2, re.I)
        if m and 1 <= int(m.group(1)) <= 50:
            return int(m.group(1))
        # "3 cook venum" / "ரெண்டு வெயிட்டர் வேணும்": a number, one role word, then "venum" - the count of that role
        _units = r"(?:years?|yrs|months?|days?|hours?|hrs|weeks?|varusham|maasam|naal|மணி|வருஷம்|மாசம்|நாள்)"
        _need = r"\s+(?:venum|venam|vennum|veanum|needed|required|wanted|வேணும்|வேண்டும்)(?![\w\u0B80-\u0BFF])"
        m = re.search(rf"\b(\d{{1,2}})\s+(?!{_units})([^\W\d_][^\s\d]*){_need}", t2, re.I)
        if m and 1 <= int(m.group(1)) <= 50:
            return int(m.group(1))
        for n, w in _COUNT_WORDS:
            if n > 1 and re.search(rf"(?<![\w\u0B80-\u0BFF])(?:{w})\s+(?!{_units})[^\W\d_][^\s\d]*{_need}", t2, re.I):
                return n
        for n, w in _COUNT_WORDS:
            if n == 1:
                continue                             # "oru" / "one waiter" in a request is an article, not a count
            if re.search(rf"(?<![\w\u0B80-\u0BFF])(?:{w})\s*{_PEOPLE_WORD}?(?:\s|$|[.,!?])", t2, re.I) and \
                    re.search(rf"(?:{w})\s*{_PEOPLE_WORD}", t2, re.I):
                return n
        return None
    m = re.search(r"\b(\d{1,3})\b", t2)
    if m:
        n = int(m.group(1))
        return n if 1 <= n <= 500 else None
    for n, w in _COUNT_WORDS:
        if re.search(rf"(?<![\w\u0B80-\u0BFF])(?:{w})(?![a-z])", t2, re.I):
            return n
    return None


# a two-word role is one role: "delivery boy", "kitchen helper", "tea master", "biryani master" (never cut to one word)
_COMPOUND_ROLE = re.compile(
    r"\b(biryani|biriyani|tea|parotta|porotta|barotta|tandoor|tandoori|juice|shawarma|grill|chinese|dosa|south\s+indian|"
    r"north\s+indian|head|kitchen|store|floor|shift|delivery|cleaning|house\s*keeping|room|counter|billing|service|security|"
    r"office|bar|sweet|snacks?|bakery|pizza|burger|fry|fried\s+rice|noodles)\s+"
    r"(master|boys?|helper|staff|cook|chef|manager|man|captain|supervisor|incharge|in-charge|executive|assistant|attender)\b", re.I)


def _normalize_job_role(text: str) -> str | None:
    m = _COMPOUND_ROLE.search(text or "")
    if m:
        head, kind = re.sub(r"\s+", " ", m.group(1)), m.group(2)
        kind = "boy" if kind.lower() == "boys" else kind
        return f"{head.title()} {kind.title()}"
    for rx, role in _ROLE_VOICE_MAP:
        if rx.search(text or ""):
            return role
    return None


def _spoken_salary_numbers(text: str) -> str:
    t = text or ""
    for pat, rep in _SPOKEN_SALARY_WORDS:
        t = re.sub(pat, rep, t, flags=re.I)
    return t


def parse_salary(text: str) -> tuple[float | None, str | None]:
    t = PHONE.sub(" ", _spoken_salary_numbers(text))
    t = re.sub(r"\b20\d\d-\d{1,2}-\d{1,2}\b|\b\d{1,2}(st|nd|rd|th)\b|\b\d{1,2}[/.-]\d{1,2}([/.-]\d{2,4})?\b|\b\d{1,2}(:\d{2})?\s*(am|pm|mani\w*)\b", " ", t, flags=re.I)
    kind = next((k for k, rx in SALARY_TYPES if re.search(rx, t, re.I)), None)
    m = re.search(r"(?:rs\.?|₹|salary|sambalam|சம்பளம்)\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?\b|\b(\d[\d,]{2,}(?:\.\d+)?)\s*(k)?\b|\b(\d{1,3})\s*k\b", t, re.I)
    if not m:
        return None, kind
    num = m.group(1) or m.group(3) or m.group(5)
    v = float(num.replace(",", ""))
    if m.group(2) or m.group(4) or m.group(5):
        v *= 1000
    return (v if v > 0 else None), kind


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9஀-௿ ]", " ", (s or "").lower())


_TA_CHAR_LATIN = {
    "அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo", "எ": "e", "ஏ": "e", "ஐ": "ai", "ஒ": "o", "ஓ": "o", "ஔ": "au",
    "க": "k", "ங": "ng", "ச": "s", "ஜ": "j", "ஞ": "nj", "ட": "t", "ண": "n", "த": "th", "ந": "n", "ன": "n",
    "ப": "p", "ம": "m", "ய": "y", "ர": "r", "ற": "r", "ல": "l", "ள": "l", "ழ": "zh", "வ": "v", "ஷ": "sh", "ஸ": "s", "ஹ": "h",
    "ா": "a", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo", "ெ": "e", "ே": "e", "ை": "ai", "ொ": "o", "ோ": "o", "ௌ": "au", "்": "",
}


def _ta_word_to_latin(w: str) -> str:
    out = []
    for i, ch in enumerate(w):
        if ch in _TA_CHAR_LATIN:
            val = _TA_CHAR_LATIN[ch]
            if val and ch not in "அஆஇஈஉஊஎஏஐஒஓஔாிீுூெேைொோௌ்":
                nxt = w[i + 1] if i + 1 < len(w) else ""
                if nxt not in "ாிீுூெேைொோௌ்":
                    val += "a"
            out.append(val)
    return "".join(out)


def _name_in(text: str, names: list[str]) -> list[str]:
    """Names (from the vendor's own people) mentioned in the text: whole words, small typos allowed.
    A Tamil case ending is cut first: "Arunukku" / "Arunoda" -> "Arun"."""
    import tanglish_normalizer
    own = {w for n in names if n for w in _norm(n).split() if len(w) >= 3}
    text = tanglish_normalizer.split_suffixes(text, own)
    words = _norm(text).split()
    if re.search(r"[\u0B80-\u0BFF]", text):
        words = words + [_ta_word_to_latin(w) for w in words if re.search(r"[\u0B80-\u0BFF]", w)]
    found, exact_words, fuzzy = [], set(), {}

    def exact(w, p):
        return w == p or w.rstrip("a") == p or (w.startswith(p) and len(w) - len(p) <= 3)

    for n in {n for n in names if n}:
        parts = _norm(n).split()
        if not parts:
            continue
        used, is_exact = set(), True
        for p in parts:
            hit = next((w for w in words if exact(w, p)), None)
            if hit is None:
                hit = next((w for w in words if len(p) > 3 and abs(len(w) - len(p)) <= 2 and difflib.SequenceMatcher(None, w, p).ratio() >= 0.8), None)
                is_exact = False
            if hit is None:
                break
            used.add(hit)
        else:
            found.append(n)
            if is_exact:
                exact_words |= used
            else:
                fuzzy[n] = used
    # a typo match on a word that already matched someone exactly is not a second person ("Umar" is not "Kumar")
    found = [n for n in found if n not in fuzzy or not fuzzy[n] <= exact_words]
    # "Raja Kumar" beats "Raja"
    return [n for n in found if not any(n != o and _norm(n) in _norm(o) for o in found)]


_NOT_NAME = re.compile(r"^(naa|naan|nee|avan|aval|avanga|unga|enga|inniku\w*|innik\w*|naalai\w*|nall?ik\w*|naalanniku\w*|manikk?u\w*|"
                       r"interview|staff|job|salary|maasam|vaaram|naal|day|time|evening|morning|saayan\w*|kaalai|"
                       r"cook|chef|waiter|cashier|manager|cleaner|helper|master|biryani|parotta|tea|oru|rendu|yaar\w*|"
                       r"pannu\w*|set|add|hire|reject|shortlist|layoff|vai|podu|irukk\w*|irruk\w*|the|a|an|to|for|ku+|ah|va|per|"
                       r"kku+|ukku+|uku|oda|odu|la|le|um|aa|"
                       # conversation and promotion words, never a person's name ("ippo namma", "podalaama", "offer")
                       r"ippo|ipo|ippa|ippove|namma|nama|naama|nammaku|nammakku|engaluku|ungalukku|neenga|"
                       r"poda\w*|panna\w*|seyya\w*|kodu\w*|kudu\w*|edukka\w*|koopd\w*|koopid\w*|"
                       r"offers?|discount\w*|promo\w*|poster|video|puthu\w*|pudhu\w*|new|create|vera|innoru|"
                       r"sari|seri|ok|okay|hmm+|yes|no|illa|aama|venum|vendam|venam)$", re.I)
_SUFFIX = r"(?:kk?u+|ukk?u+|ah|aa|va|ai|oda|ta|kitta)"
# "help", "what can i ask", "vera ennalam onkitta kekalam nee ennalam pannuvaa": what this tab can do
HELP_Q = re.compile(r"\b(help|what can (i|you) (ask|do)|what all can i ask|what do you do|kek\w*lam\w*|kekk?a\s+mudiyum\w*|"
                    r"enn?a\s*(ellam|lam|nalam|nnalam)\s+(kek\w*|pann\w*|theriyum)|ennalam\s+(kek\w*|pann\w*)|"
                    r"enna\s+enna\s+kek\w*|nee\s+enna\s+pannuv\w*|unnala\s+enna\s+panna\s+mudiyum|ennenna\s+pann\w*|"
                    r"enna\s+(ellam\s+)?panna\s+mudiyum)\b|என்ன\s*(?:வெல்லாம்|எல்லாம்|லாம்)?\s*கேட்க\S*|என்னெல்லாம்\s*கேட்க\S*|உதவி|பண்ண\s*முடியும்", re.I)
# "okey panniralam", "sari pannu": go on with the next step (after a candidate was added)
LETS_DO = re.compile(r"(?:(?:okey|okay|ok|k|sari|seri|super)\s*,?\s*)?(?:panniralam|panniralaam|pannalam|pannalaam|pannlam|pannu|"
                     r"pannunga|seiyalam|go ahead|let'?s do it|do it)?\s*[.!]*", re.I)
# words of a "add a candidate" command that are never the candidate's name ("candidate apply pannlam" has no name)
CANDIDATE_FILLER = re.compile(r"(pudhu|puthu|puthiya|pudhiya|new|number|phone|mobile|aala|aal|job|jobs|velai|please|plz|candidate\w*|"
                              r"[ck]and[a-z]{2,7}|applicant\w*|appl[iy]\w*|add\w*|pann\w*|panl\w*|seiy?\w*|sei|venum|vendum|"
                              r"enakku|oruthar|oruthara|oruvar|okey|okay|ok|sari|ippo|ipo|konjam|seru\w*|serth\w*|serkk\w*)", re.I)


def guess_name(text: str) -> str | None:
    """The name a vendor used, even when it is not one of their people: "mani kuu interview", "Mani ah hire pannu"."""
    words = re.findall(r"[^\W\d_]+|\d+", text)
    for i, w in enumerate(words):
        if i and words[i - 1].isdigit():                     # "11 mani": a time, not a name
            continue
        if not re.fullmatch(r"[a-z]{3,}", w, re.I) or _NOT_NAME.match(w):
            continue
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if re.fullmatch(_SUFFIX, nxt, re.I):
            return w.title()
    return None


_LIST_SEP = re.compile(r"\s*(?:,|&|\+|/|\band\b|\bum\b|\bmatt?rum\b|மற்றும்)\s*", re.I)
_CMD_WORD = re.compile(r"^([ck]and[a-z]{2,7}|applicant\w*|add|seru|serungal?|serthu\w*|serkk?\w*|sethudu|sethunga|sethuvidu|sethuru|join\w*|edu|edunga|eduthu\w*|edukk\w*|pannu\w*|interview\w*|set|new|pudhu|puthu|puthiya|peru|name|names|"
                       r"is|are|avanga|members?|the|for|to|ippo|ipo|ippa|please|plz|konjam|sir|bro|da|ji|ku+|ukku|kk?u|ah|aa|va|ai)$", re.I)


def has_list(text: str) -> bool:
    """Several names given together: "Maidheen, Mani and Suhil", "Lucky um Rif um"."""
    return bool(re.search(r",|&|\+|\band\b|\bum\b|\bmatt?rum\b|மற்றும்", text, re.I))


def split_names(text: str, extra_stop: set | None = None) -> list[str]:
    """The names in a list, without command words: "maidheen, mani and suhil ku interview" -> Maidheen, Mani, Suhil."""
    out = []
    for part in _LIST_SEP.split(text):
        words = [w for w in re.findall(r"[^\W\d_]+", part)
                 if not _CMD_WORD.match(w) and not _NOT_NAME.match(w) and _norm(w) not in (extra_stop or set())]
        name = " ".join(w.title() for w in words)[:100]
        if name and name not in out:
            out.append(name)
    return out


# "oru cook venum da" / "enakku 2 waiter thevai" / "எனக்கு ஒரு குக் வேணும்": a person needed for a job role
_NEED = re.compile(r"\b(?:venum|vennum|veenum|vendum|thevai|theva|need|want|required)\b|வேணும்|வேண்டும்|தேவை", re.I)
_NOT_NEED = re.compile(r"\b(?:pes\w*|kitta|talk|speak|call|koop\w*|vara\s*soll\w*|details?|number|phone|salary|leave|"
                       r"attendance|evlo|ethana|list|kaattu|show)\b|பேச|கூப்பிடு|லிஸ்ட்|எவ்வளவு|எத்தனை", re.I)


# the shape of a hiring request: "<role> ku / velaikku [N] aal / per / job post <need>" - "delivery boy ku aal edukkanum",
# "veyittar velaikku job post kudu", "waiter ku rendu per venum". The role is the 1-2 words before "ku / velaikku".
_HIRE_SLOT = re.compile(
    r"(?:^|\b(?:enakku|enaku|namakku|ippo|boss|oru|our|new|pudhu|puthu)\s+)?([^\W\d_]{3,}(?:\s+[^\W\d_]{3,})?)\s+"
    r"(?:velaikku|velaiku|velaikk?u|velai\s*k?ku|post\s*k?ku|role\s*k?ku|k?ku|ukku)\s+"
    r"(?:\w+\s+)?(?:aal\w*|aalu|per|peru|people|staff|job\s*post\w*|post\w*|vacanc\w*)\s*"
    r"(?:\w+\s+)?(?:venum|vennum|veenum|vendum|thevai|theva|need\w*|edu\w*|edukk\w*|podu\w*|poda\w*|kudu\w*|kodu\w*|"
    r"hire\w*|pannu\w*|venu)\b", re.I)


# words of the request itself, never part of a role the vendor names in free text ("naan job podum sonnai" is no role)
_NOT_ROLE_WORD = re.compile(r"(?:naan|nan|naa|nee|neenga|unakku|enakku|enaku|namakku|ippo|boss|sir|bro|da|daa|"
                            r"seri|sari|sarri|ok|okay|okey|hmm|hm|aama|yes|enna|ennaa|new|vaa|va|jaa?k+\w*|jaa?[pb]\w*|pos[dt]\w*|"
                            r"pod\w*|pot\w*|sonn\w*|soll\w*|solr\w*|kud\w*|kod\w*|pann\w*|ven\w*|vend\w*|edu\w*|ikk\w*|"
                            r"job\w*|post\w*|velai\w*|vela|aal\w*|per|peru|puriy\w*|kett\w*|keta\w*|nu|unnu|ah|aa)", re.I)


def hire_need(text: str, any_role: bool = False) -> str | None:
    """The job role when the sentence asks for a new person for it (short, no talk / reading words), else None.
    any_role (inside HR): "oru steward venum" - a role not in the known list still counts when said with oru / a number."""
    t = tanglish_normalizer.from_tamil_script(text or "") if L.TAMIL_SCRIPT_RE.search(text or "") else (text or "")
    slot = _HIRE_SLOT.search(t)
    if slot and any_role and len(t.split()) <= 14 and not re.search(r"\b(?:evlo|evvalavu|ethana|ethanai|enna|yaar\w*|apply\w*|applied|"
                                                                      r"list|kaattu|show|irukk\w*|vandh\w*)\b|எவ்வளவு|எத்தனை", t, re.I) and not re.search(r"\b(?:venam|vendaam|vendam|venaam)\b|வேண்டாம்|வேணாம்", text or "", re.I):
        said = slot.group(1)
        role = _normalize_job_role(said) or _normalize_job_role(t)
        if not role and not re.search(r"\b(?:biriyani|biryani|chicken|mutton|offer|poster|video|dish|menu)\b", said, re.I):
            role = " ".join(w.title() for w in said.split() if w.lower() not in JOB_STOP) or None
        if role:
            return role                              # "waiter ku rendu per venum 15000 salary": salary is a job detail here
    if len(t.split()) > 8 or not _NEED.search(t) or _NOT_NEED.search(t) or _NOT_NEED.search(text or ""):
        return None
    if re.search(r"\b(?:venam|vendaam|vendam|venaam)\b|வேண்டாம்|வேணாம்", text or "", re.I):
        return None                                  # "manager venam" = do not want
    known = _normalize_job_role(t)
    if known or not any_role:
        return known
    m = re.match(r"^\W*(?:(?:enakku|enaku|namakku|boss|ippo)\s+)*(?:oru|1|2|3|4|5|rendu|moonu|naalu|anju|\d{1,2})\s+"
                 r"([^\W\d_]{3,}(?:\s+[^\W\d_]{3,})?)\s+(?:aal\w*\s+|per\s+)?(?:venum|vennum|veenum|vendum|thevai|need)\b", t, re.I)
    if not m:
        return None
    if re.search(r"\b(?:biriyani|biryani|chicken|mutton|parotta|dosa|idli|tea|coffee|juice|meals|poster|video|offer|dish)\b",
                 m.group(1), re.I):
        return None                                  # food / marketing words are never a job role on their own
    words = [w for w in m.group(1).split() if w.lower() not in JOB_STOP]
    return " ".join(w.title() for w in words) or None


@dataclass
class Pending:
    action: str
    data: dict = field(default_factory=dict)
    waiting: str = "confirm"
    options: list = field(default_factory=list)


class HrEditor:
    def __init__(self, vendor_id: int):
        self.vendor_id = int(vendor_id)
        self.pending: Pending | None = None
        self.screen: str | None = None              # the app screen after a change ("job_post_list")
        self.last_job_post_id: int | None = None    # hiring_posts.id of the post just saved
        self.last_messages: list[dict] = []         # ready WhatsApp messages to candidates, after a change
        self._nudged: set[int] = set()             # interviews already reminded about in this conversation

    @property
    def last_message(self) -> dict | None:
        return self.last_messages[0] if self.last_messages else None

    # ------------------------------------------------------------ database
    def _conn(self):
        return pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.HR_DB_USER, password=C.HR_DB_PASSWORD,
                               database=C.HR_EDIT_DB, autocommit=False, charset="utf8mb4", read_timeout=C.QUERY_TIMEOUT_S)

    def _rows(self, sql: str, args=()) -> list[dict]:
        conn = self._conn()
        try:
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute(sql, args)
                return list(cur.fetchall())
        finally:
            conn.close()

    def _applicants(self) -> list[dict]:
        return self._rows("SELECT a.id, a.employee_id, a.hiring_post_id, a.selection_status, a.interview_at, e.name, h.job_role, "
                          "h.salary, h.salary_type, h.is_jobavailable FROM applicants a JOIN employees e ON e.id = a.employee_id "
                          "JOIN hiring_posts h ON h.id = a.hiring_post_id WHERE a.vendor_id = %s ORDER BY a.id DESC", (self.vendor_id,))

    def _staff(self) -> list[dict]:
        return self._rows("SELECT s.id, s.staff_type, s.role, s.employee_id, e.name, p.id AS progress_id, "
                          "(SELECT COUNT(*) FROM employee_layoff l WHERE l.reference_id = p.id) AS laid_off "
                          "FROM staff s JOIN employees e ON e.id = s.employee_id "
                          "LEFT JOIN employment_progress p ON p.staff_id = s.id AND p.vendor_id = s.vendor_id "
                          "WHERE s.vendor_id = %s ORDER BY s.id", (self.vendor_id,))

    def _jobs(self) -> list[dict]:
        return self._rows("SELECT id, job_role, salary, salary_type, vacancies, is_jobavailable, created_at FROM hiring_posts "
                          "WHERE vendor_id = %s ORDER BY created_at DESC", (self.vendor_id,))

    # ------------------------------------------------------------ start
    @property
    def awaiting_confirm(self) -> bool:
        return bool(self.pending and self.pending.waiting == "confirm")

    def cancel(self):
        self.pending = None

    FORM_TYPES = {"job_create": "job_post", "candidate": "candidate", "candidate_many": "candidates", "hire": "hire",
                  "leave": "staff_leave", "interview": "interview", "interview_many": "interviews", "add": "staff_add",
                  "layoff": "layoff", "shortlist": "shortlist", "reject": "reject", "job_open": "job_open", "job_close": "job_close",
                  "edit_name": "candidate_edit", "edit_phone": "candidate_edit", "edit_role": "candidate_edit"}

    def form_data(self) -> dict | None:
        """The fields of the change being filled in, for the app to show as a live form."""
        p = self.pending
        if not p:
            return None
        d = p.data

        def iso(x):
            return x.isoformat() if isinstance(x, (dt.date, dt.datetime)) else x
        when = dt.datetime.combine(d["date"], dt.time(*d["time"])).isoformat() if d.get("date") and d.get("time") else iso(d.get("date"))
        a, j, st = d.get("app") or {}, d.get("job") or {}, d.get("staff") or {}
        if p.action == "job_create":
            f = {"job_role": d.get("jrole"), "salary": d.get("amount"), "salary_type": d.get("kind"), "vacancies": d.get("vacancies"),
                 "shift": d.get("shift"), "start_time": d.get("start_time"), "end_time": d.get("end_time"),
                 "experience": d.get("experience"), "gender": d.get("gender"), "age_range": d.get("age_range"),
                 "benefits": d.get("benefits"), "job_city": d.get("city")}
        elif p.action == "leave":
            f = {"staff_id": st.get("id"), "staff_name": st.get("name"), "attendance_date": iso(d.get("date")),
                 "leave_reason": d.get("reason"), "is_leave": 1}
        elif p.action == "hire":
            f = {"applicant_id": a.get("id"), "name": a.get("name"), "job_role": a.get("job_role"), "salary": d.get("amount"),
                 "salary_type": d.get("kind"), "joining_date": iso(d.get("join"))}
        elif p.action == "candidate":
            f = {"name": d.get("name"), "phone": d.get("phone"), "job_role": j.get("job_role"), "hiring_post_id": j.get("id"),
                 "interview_at": when if d.get("interview") else None}
        elif p.action in ("candidate_many", "interview_many"):
            f = {"people": [{"name": q.get("name"), "phone": q.get("phone"), "job_role": (q.get("job") or q.get("app") or {}).get("job_role"),
                             "interview_at": iso(q.get("when"))} for q in d.get("queue", [])]}
        elif p.action == "interview":
            f = {"applicant_id": a.get("id"), "name": a.get("name"), "job_role": a.get("job_role"), "interview_at": when}
        elif p.action in ("shortlist", "reject"):
            f = {"applicant_id": a.get("id"), "name": a.get("name"), "job_role": a.get("job_role"),
                 "current_status": a.get("selection_status"),
                 "options": [{"applicant_id": o.get("id"), "job_role": o.get("job_role"), "status": o.get("selection_status")}
                             for o in ((p.options or []) if p.waiting == "pick" else [])] or None}
        elif p.action == "add":
            f = {"name": (d.get("emp") or {}).get("name"), "phone": d.get("phone"), "role": d.get("role"),
                 "salary": d.get("amount"), "salary_type": d.get("kind")}
        elif p.action == "layoff":
            f = {"staff_id": st.get("id"), "staff_name": st.get("name"), "reason": d.get("reason")}
        else:
            f = {"name": a.get("name") or d.get("old"), "job_role": j.get("job_role") or a.get("job_role"),
                 "new_name": d.get("new"), "new_phone": d.get("phone") if p.action == "edit_phone" else None}
        return {"form_type": self.FORM_TYPES.get(p.action, p.action), "fields": f, "step": p.waiting, "completed": p.waiting == "confirm"}

    def start(self, text: str, lang: str) -> str | None:
        """A new HR change asked in the text, or None (then the normal answers take over)."""
        recent, self._recent_candidate = getattr(self, "_recent_candidate", None), None
        if recent and LETS_DO.fullmatch(text.strip()):         # "okey panniralam" right after adding a candidate
            self._recent_candidate = recent
            return _t(lang, f"Super! Shall I shortlist '{recent}', or schedule the interview directly?",
                      f"சரி! '{recent}'-ஐ shortlist செய்யவா, இல்லை நேரடியாக interview குறிக்கவா?",
                      f"Super! '{recent}'-ah Shortlist pannava, illa neradiya Interview schedule pannava?")
        if recent and (SHORTLIST.search(text) or INTERVIEW.search(text) or REJECT.search(text) or HIRE.search(text)) \
                and not _name_in(text, [a["name"] for a in self._applicants()]) and not guess_name(text) and len(text.split()) <= 4:
            text = f"{recent} ah {text}"                       # "shortlist pannu" / "interview": the candidate just added
        if RESULT.search(text) and not any(rx.search(text) for rx in (SHORTLIST, REJECT, HIRE, LAYOFF, CANDIDATE)) \
                and not _name_in(text, [a["name"] for a in self._applicants()]):
            return self.results_text(lang)
        if ASKING.search(text) and not re.search(r"\b(pannu|pannidu|pannunga|podu|vai|fix|set)\b", text, re.I) \
                and not (JOB.search(text) and re.search(r"\b(?:podalaa?m\w*|podala\w*|polaa?m\w*|poduvo\w*|podanum|pannalaa?m\w*)\b|போடலாம\S*", text, re.I)
                         and not re.search(r"\b(?:yaar\w*|evlo|ethana|enna|list|eppo)\b", text, re.I)) \
                or INTERVIEW_READ.match(text) and not re.fullmatch(r"\s*interview\s*[?.!]*\s*", text, re.I):
            return None
        if EDIT.search(text) and (F_NAME.search(text) or F_ROLE.search(text) or F_PHONE.search(text)) and not HOWTO.search(text):
            edited = self._start_edit(text, lang)  # "Maidhee peru Maidheen nu maathu"
            if edited:
                return edited
            return _t(lang, "Whose details should I change? Say the candidate's name, for example \"change Mani's name to Manikandan\".",
                      "யாருடைய விவரம் மாற்ற வேண்டும்? விண்ணப்பதாரர் பெயரைச் சொல்லுங்கள்.",
                      "Yaaroda details maathanum? Candidate peru sollunga, udharanam: \"Mani peru Manikandan nu maathu\".")
        if HOWTO.search(text):                     # "candidate eppadi add pannuradhu": how to say it here
            if any(rx.search(text) for rx in (CANDIDATE, INTERVIEW, LAYOFF, SHORTLIST, REJECT, ADD)) or re.search(r"\bhire\b", text, re.I):
                return _t(lang, "Just tell me what to do, and I ask for the rest:\n"
                                "• candidate - I ask the name, role and mobile number, then add them\n"
                                "• interview - I ask the name and the time\n"
                                "• shortlist / reject / hire + name\n"
                                "• layoff - I ask the name and the reason\n"
                                "• new job post - I ask the role, salary, people and full / part time\n"
                                "• <job> job close / open\nI always ask Yes / No before changing anything.",
                          "என்ன செய்ய வேண்டும் என்று சொல்லுங்கள், மீதியை நான் கேட்பேன்:\n"
                          "• candidate - பெயர், வேலை, mobile number கேட்டு சேர்ப்பேன்\n"
                          "• interview - பெயர், நேரம் கேட்பேன்\n"
                          "• shortlist / reject / hire + பெயர்\n"
                          "• layoff - பெயர், காரணம் கேட்பேன்\n"
                          "• <job> job close / open\nமாற்றும் முன் எப்போதும் ஆம் / இல்லை கேட்பேன்.",
                          "Enna pannanum nu mattum sollunga, meedhi naan kekkuren:\n"
                          "• candidate - peru, role, mobile number kettu add pannuven\n"
                          "• interview - peru, time kettu set pannuven\n"
                          "• shortlist / reject / hire + peru\n"
                          "• layoff - peru, kaaranam kettu pannuven\n"
                          "• pudhu job post podanum - role, salary, evlo per, full / part time kekkuven\n"
                          "• <job> job close / open pannu\nEdhu maaththurathukkum munnaadi Yes / No kekkuven.")
            return None
        hire_count = self._hire_count(text, lang)
        if hire_count:
            return hire_count
        if re.search(r"\b(cancel|remove|delete|clear)\b|கேன்சல்|ரத்து", text, re.I) \
                and (LEAVE.search(text) or re.search(r"\b(today|inniku|attendance|present)\b|இன்னைக்கு|வந்திருக்கா", text, re.I)):
            cancelled = self._start_leave_cancel(text, lang)
            if cancelled:
                return cancelled
        if LEAVE.search(text) and not any(rx.search(text) for rx in (INTERVIEW, HIRE, LAYOFF, SHORTLIST, REJECT, CANDIDATE, JOB)):
            return self._start_leave(text, lang)
        phone = PHONE.search(text)
        if CANDIDATE.search(text) and not any(rx.search(text) for rx in (INTERVIEW, SHORTLIST, REJECT, HIRE, LAYOFF)) \
                and not (re.search(r"\bapplicants?\b", text, re.I) and not re.search(r"\b(add|new|pudhu|puthu|create|apply|podu|pannu|pannunga|pannanum)\b", text, re.I)):
            return self._start_candidate(text, phone.group(1) if phone else None, lang)
        if phone and (ADD.search(text) or HIRE.search(text)):
            return self._start_add(phone.group(1), text, lang)
        if ADD.search(text) and not JOB.search(text) and not INTERVIEW.search(text):
            named = [w for w in re.findall(r"[^\W\d_]{3,}", text)
                     if not _NOT_NAME.match(w) and not CANDIDATE_FILLER.fullmatch(w)
                     and not re.fullmatch(r"(naa|naan|nan|employ\w*|emplo\w*|staff\w*|workers?|aal\w*|people|person\w*|members?|someone|"
                                          r"oruthar\w*|oruvar|want|need|venum|vendum)", w, re.I)]
            if not named:
                # "naa new employess add pannum": a candidate, or a job post to find people? (one clear question)
                self.pending = Pending(action="add_choice", waiting="choose")
                return self._add_choice_text(lang)
            # a name: staff by phone number, or (if it is a dish) the Personal Secretary tab
            return _t(lang, "To add someone as staff I need their phone number (they must have a Ziddu account), for example "
                            "\"9876543210 add as cook salary 12000 monthly\". For a new candidate say \"candidate add pannu\". "
                            "To add a dish, use the Personal Secretary tab.",
                      "ஒருவரை ஊழியராக சேர்க்க அவர்களின் phone number வேண்டும் (Ziddu கணக்கு இருக்க வேண்டும்), உதாரணம்: "
                      "\"9876543210 ah cook ah add pannu salary 12000 maasam\". Dish சேர்க்க Personal Secretary tab.",
                      "Staff ah add panna avangaloda phone number venum (avangaluku Ziddu account irukkanum), udharanam: "
                      "\"9876543210 ah cook ah add pannu salary 12000 maasam\". Pudhu candidate na: \"candidate add pannu\". "
                      "Dish add panna Personal Secretary tab ku poonga.")
        reading = bool(SHOW.search(text)) and not DO.search(text)
        if hire_need(text, any_role=True) and not reading:   # "oru cook venum da": a new job post for that role
            return self._start_job_create(text, lang)
        if JOB.search(text) and (JOB_NEW.search(text) or re.search(r"\bjob\s*post\s+for\s+(?:a\s+|an\s+)?[a-z]", text, re.I)) \
                and not CLOSE.search(text) and not PHONE.search(text) and not reading \
                and not any(rx.search(text) for rx in (INTERVIEW, HIRE, LAYOFF, SHORTLIST, REJECT, CANDIDATE)):
            return self._start_job_create(text, lang)
        if JOB.search(text) and (CLOSE.search(text) or OPEN.search(text)) and not INTERVIEW.search(text) and not reading \
                and not (HIRE.search(text) or LAYOFF.search(text) or SHORTLIST.search(text) or REJECT.search(text)):
            return self._start_job(text, "close" if CLOSE.search(text) else "open", lang)
        if LAYOFF.search(text):
            return self._start_layoff(text, lang)
        if DIRECT.search(text) and HIRE.search(text):
            return self._start_applicant("hire", text, lang)        # "Mani ah interview illaama hire pannu"
        for action, rx in (("interview", INTERVIEW), ("interview", RESCHEDULE), ("shortlist", SHORTLIST), ("reject", REJECT), ("hire", HIRE)):
            if rx.search(text):
                return self._start_applicant(action, text, lang)
        return None

    def _pick_applicant(self, text: str, action: str) -> tuple[list[dict], str | None]:
        apps = self._applicants()
        names = _name_in(text, [a["name"] for a in apps])
        if not names:
            return [], None
        rows = [a for a in apps if a["name"] in names]
        roles = [a for a in rows if _norm(a["job_role"]) in _norm(text)]
        rows = roles or rows
        if action == "hire":
            rows = [a for a in rows if a["selection_status"] != "hired"] or rows
            rows = [a for a in rows if a["selection_status"] in ("shortlisted", "interview")] or rows
        elif action == "interview":
            rows = [a for a in rows if a["selection_status"] not in ("hired", "rejected")] or rows
            rows = [a for a in rows if a["selection_status"] in ("shortlisted", "interview")] or rows   # the one just shortlisted
        elif action == "shortlist":
            rows = [a for a in rows if a["selection_status"] == "applied"] or rows
        elif action == "reject":
            rows = [a for a in rows if a["selection_status"] not in ("hired", "rejected")] or rows
        return rows, names[0]

    def _start_applicant(self, action: str, text: str, lang: str) -> str | None:
        if action == "interview":
            apps = self._applicants()
            all_names = [a["name"] for a in apps]
            named = _name_in(text, all_names)
            unknown = [n for n in split_names(text) if not _name_in(n, all_names)] if has_list(text) else []
            note = self._not_candidates(unknown, lang) if unknown else ""
            if not named and unknown:
                return note + "\n" + _t(lang, "Say \"candidate\" to add them first, then set the interview.",
                                        "முதலில் \"candidate\" என்று சொல்லி சேருங்கள், பிறகு நேர்காணல்.",
                                        "Mudhalla \"candidate\" nu sollunga, add panniduven. Apram interview set pannalaam.")
            if len(named) >= 2:
                said = _norm(text)                 # the order the vendor said them in
                order = sorted(dict.fromkeys(named), key=lambda n: (said.find(_norm(n).split()[0]) % 10**6) if _norm(n) else 0)
                return (note + "\n" if note else "") + self._start_many(order, text, lang)
            if note and named:
                return note + "\n" + (self._start_applicant_one(action, text, lang) or "")
        return self._start_applicant_one(action, text, lang)

    def _not_candidates(self, names: list[str], lang: str) -> str:
        n = ", ".join(names)
        return _t(lang, f"Not in your candidates: {n}.", f"உங்கள் விண்ணப்பதாரர்களில் இல்லை: {n}.", f"Unga candidates la illa: {n}.")

    def _start_applicant_one(self, action: str, text: str, lang: str) -> str | None:
        rows, name = self._pick_applicant(text, action)
        if not name and action == "interview":
            guess = guess_name(text)
            if guess:
                n = guess
                return _t(lang, f"{n} is not in your candidates. Say \"candidate\" to add them first, then set the interview.",
                      f"{n} உங்கள் விண்ணப்பதாரர்களில் இல்லை. முதலில் \"candidate\" என்று சொல்லி சேருங்கள், பிறகு நேர்காணல்.",
                      f"{n} unga candidates la illa. Mudhalla \"candidate\" nu sollunga, add panniduven. Apram interview set pannalaam.")
            if not self._applicants():
                return _t(lang, "You have no candidates yet. Say \"candidate\" to add one (you need an open job post).",
                          "உங்களிடம் இன்னும் விண்ணப்பதாரர்கள் இல்லை. சேர்க்க \"candidate\" என்று சொல்லுங்கள்.",
                          "Unga kitta innum candidates yaarum illa. Add panna \"candidate\" nu sollunga (open job post venum).")
            self.pending = Pending(action="interview", data={"text": text}, waiting="who")
            return _t(lang, "Interview with whom? Please say the candidate's name.", "யாருக்கு நேர்காணல்? விண்ணப்பதாரர் பெயரைச் சொல்லுங்கள்.",
                      "Interview yaaruku? Candidate peru sollunga.")
        if not name and action in ("shortlist", "reject") and re.search(
                r"pann?in?a?vang\w*|aana?vang\w*|aayirukk\w*|aagirukk\w*|panniruk\w*|ponavang\w*|\b(?:list|kaattu|show|"
                r"yaar\w*|yaru|evlo|ethana|who)\b|காட்டு|லிஸ்ட்|யார்", text or "", re.I):
            return None                              # "shortlist pannavangala kaattu": the shortlist, not a new shortlist
        if not name:
            guess = guess_name(text)
            if guess:
                known = list(dict.fromkeys(a["name"] for a in self._applicants()))
                names = ", ".join(known[:10])
                return _t(lang, f"{guess} is not one of your applicants." + (f" Your applicants: {names}." if names else " Nobody has applied yet."),
                          f"{guess} உங்கள் விண்ணப்பதாரர்களில் இல்லை." + (f" உங்கள் விண்ணப்பதாரர்கள்: {names}." if names else ""),
                          f"{guess} unga applicants la illa." + (f" Unga applicants: {names}." if names else " Innum yaarum apply pannala."))
            if action == "hire" and _normalize_job_role(text):
                return self._start_job_create(text, lang)   # "waiter ah hire pannanum": no applicant named - a new job post
            if action == "hire":
                return _t(lang, "Whom should I hire? Say the applicant's name, for example \"hire Lucky\". For new people, say \"post a new job\".",
                          "யாரை வேலைக்கு எடுக்க வேண்டும்? விண்ணப்பதாரர் பெயரைச் சொல்லுங்கள். புதிய ஆட்களுக்கு \"job post\" என்று சொல்லுங்கள்.",
                          "Yaara hire pannanum? Applicant peru sollunga, udharanam: \"Lucky ah hire pannu\". Pudhu aalunga venumna \"job post podanum\" nu sollunga.")
            return _t(lang, "Which applicant? Please say the name, for example \"shortlist Lucky\".",
                      "எந்த விண்ணப்பதாரர்? பெயரைச் சொல்லுங்கள், உதாரணம்: \"Lucky shortlist\".",
                      "Endha applicant? Peru sollunga, udharanam: \"Lucky ah shortlist pannu\".")
        self.pending = Pending(action=action, data={"text": text})
        if len(rows) > 1:
            self.pending.waiting, self.pending.options = "pick", rows
            return _t(lang, f"{name} applied for more than one job. Which one?", f"{name} பல வேலைகளுக்கு விண்ணப்பித்துள்ளார். எது?",
                      f"{name} oru job ku mela apply pannirukkaanga. Endha job?") + "\n" + self._options_text(rows)
        self.pending.data["app"] = rows[0]
        return self._advance(lang)

    # ------------------------------------------------------------ interviews for several candidates at once
    def _start_many(self, names: list[str], text: str, lang: str) -> str:
        apps, queue, skipped = self._applicants(), [], []
        for n in names:
            rows = [a for a in apps if a["name"] == n and a["selection_status"] not in ("hired", "rejected")]
            rows = [a for a in rows if _norm(a["job_role"]) in _norm(text)] or rows
            if rows:
                queue.append({"name": n, "rows": rows})
            else:
                skipped.append(n)
        if not queue:
            return _t(lang, "They are all hired or rejected already.", "அவர்கள் அனைவரும் ஏற்கனவே எடுக்கப்பட்டோ நிராகரிக்கப்பட்டோ உள்ளனர்.",
                      "Ellarum already hire illa reject aagittaanga.")
        self.pending = Pending(action="interview_many", data={"text": text, "queue": queue, "i": 0, "skipped": skipped,
                                                              "date": parse_date(text), "time": parse_time(text)})
        if not (self.pending.data["date"] and self.pending.data["time"]) and not ALL_PEOPLE.search(text):
            self.pending.data["date"] = self.pending.data["time"] = None     # a lone day / time is asked per person
        head = ""
        if skipped:
            head = _t(lang, f"Skipping {', '.join(skipped)} (already hired or rejected).\n",
                      f"{', '.join(skipped)} தவிர்க்கப்பட்டனர் (ஏற்கனவே முடிவு).\n",
                      f"{', '.join(skipped)} ah vittudren (already hire / reject aagittaanga).\n")
        return head + self._advance_many(lang)

    def _advance_many(self, lang: str) -> str:
        p, d = self.pending, self.pending.data
        d["tries"] = 0                              # a step forward: the "could not follow" count starts again
        d["misses"] = 0
        while d["i"] < len(d["queue"]):
            q = d["queue"][d["i"]]
            if "app" not in q:
                if len(q["rows"]) == 1:
                    q["app"] = q["rows"][0]
                else:
                    p.waiting, p.options = "pick_many", q["rows"]
                    return _t(lang, f"{q['name']}: interview for which role?", f"{q['name']}: எந்த வேலைக்கு நேர்காணல்?",
                              f"{q['name']} ku endha role ku interview?") + "\n" + self._options_text(q["rows"])
            if "when" not in q:
                day, tm = q.get("day") or d.get("date"), q.get("tm") or d.get("time")
                if day and tm and day >= _today():
                    q["when"] = dt.datetime.combine(day, dt.time(*tm))
                else:
                    p.waiting = "when_many"
                    same = _t(lang, " (or \"same\" for the previous time)", " (முந்தைய நேரம் என்றால் \"same\")",
                              " (mundhaiya time na \"same\" nu sollunga)") if d["i"] else ""
                    if day and not tm and day >= _today():
                        q["day"] = day
                        return _t(lang, f"{q['name']} ({q['app']['job_role']}): what time on {day:%a, %d %b}?",
                                  f"{q['name']} ({q['app']['job_role']}): {day:%d %b} அன்று எத்தனை மணிக்கு?",
                                  f"{q['name']} ({q['app']['job_role']}) ku {day:%a, %d %b} la evlo manikku?") + same
                    return _t(lang, f"When is the interview with {q['name']} ({q['app']['job_role']})?",
                              f"{q['name']} ({q['app']['job_role']}) நேர்காணல் எப்போது?",
                              f"{q['name']} ({q['app']['job_role']}) ku interview eppo?") + same
            d["i"] += 1
        p.waiting = "confirm"
        lines = "\n".join(f"{k}. {q['name']} ({q['app']['job_role']}) - {q['when']:%d %b %Y, %I:%M %p}" for k, q in enumerate(d["queue"], 1))
        return _t(lang, f"Please confirm these interviews:\n{lines}\nShall I proceed? (Yes / No)",
                  f"இந்த நேர்காணல்களை உறுதி செய்யுங்கள்:\n{lines}\nதொடரலாமா? (ஆம் / இல்லை)",
                  f"Indha interviews ah confirm pannunga:\n{lines}\nPannava? (Yes / No)")

    def _reply_many(self, text: str, lang: str) -> str:
        p, d = self.pending, self.pending.data
        q = d["queue"][d["i"]]
        if p.waiting == "pick_many":
            m = re.search(r"\b(\d{1,2})\b", text)
            pick = q["rows"][int(m.group(1)) - 1] if m and 1 <= int(m.group(1)) <= len(q["rows"]) else None
            if not pick:
                hits = [r for r in q["rows"] if _norm(r["job_role"]) in _norm(text)]
                pick = hits[0] if len(hits) == 1 else None
            if not pick:
                return _t(lang, "Please reply with the number from the list.", "பட்டியலில் உள்ள எண்ணைச் சொல்லுங்கள்.",
                          "List la irukura number ah sollunga.") + "\n" + self._options_text(q["rows"])
            q["app"] = pick
            return self._advance_many(lang)
        if ALL_PEOPLE.search(text):                # "both memberskum coming friday": for everyone still waiting
            if parse_date(text):
                d["date"] = parse_date(text)
            if parse_time(text):
                d["time"] = parse_time(text)
        before = [x["when"] for x in d["queue"][:d["i"]] if "when" in x]
        if before and re.fullmatch(r"\s*(same|adhe|athe|adhey|same\s+time|adhe\s+time|அதே)\s*", text, re.I):
            q["when"] = before[-1]
            return self._advance_many(lang)
        day, tm = parse_date(text) or q.get("day"), parse_time(text) or bare_hour(text) or q.get("tm")
        if tm and tm[0] < 6:
            q.pop("tm", None)
            bad = f"{tm[0] or 12}:00 AM"
            return _t(lang, f"{bad} is night time. Please give a working time, for example \"12 pm\" for noon.",
                      f"{bad} இரவு நேரம். சரியான நேரம் சொல்லுங்கள்.", f"{bad} raathiri neram. Sariyaana time sollunga (madhiyam na \"12 pm\").")
        q["day"], q["tm"] = day, tm
        if day and not tm:
            return _t(lang, f"What time on {day:%a, %d %b}?", f"{day:%d %b} அன்று எத்தனை மணிக்கு?", f"{day:%a, %d %b} la evlo manikku?")
        if tm and not day:
            return _t(lang, "On which day?", "எந்த நாள்?", "Endha naal? (udharanam: \"naalaiku\", \"friday\")")
        if not day or not tm:
            return _t(lang, "Please give the day and the time, for example \"tomorrow 11 am\".", "நாள், நேரம் சொல்லுங்கள் (உதாரணம்: \"நாளை 11 am\").",
                      "Naal um neramum sollunga, udharanam: \"naalaiku 11 am\", \"friday 3 pm\".")
        if day < _today():
            q.pop("day")
            return _t(lang, "That date is already over. Please give a later day.", "அந்த நாள் முடிந்துவிட்டது.", "Andha naal mudinjuduchu. Adutha oru naal sollunga.")
        q["when"] = dt.datetime.combine(day, dt.time(*tm))
        return self._advance_many(lang)

    # ------------------------------------------------------------ several new candidates at once
    def _start_cmany(self, names: list[str], jobs: list[dict], lang: str) -> str:
        self.pending = Pending(action="candidate_many", data={"text": "", "queue": [{"name": n} for n in names], "i": 0,
                                                              "jobs": jobs, "skipped": []})
        return self._advance_cmany(lang)

    def _advance_cmany(self, lang: str) -> str:
        p, d = self.pending, self.pending.data
        d["tries"] = 0
        while d["i"] < len(d["queue"]):
            q = d["queue"][d["i"]]
            if "job" not in q:
                if len(d["jobs"]) == 1:
                    q["job"] = d["jobs"][0]
                else:
                    p.waiting, p.options = "cpick", d["jobs"]
                    same = _t(lang, " (\"same\" = same as the previous one)", " (முந்தையவர் போல என்றால் \"same\")",
                              " (mundhaiya aal maadhiri na \"same\")") if d["i"] else ""
                    return _t(lang, f"For which job (role) is {q['name']}?", f"{q['name']} எந்த வேலைக்கு?", f"{q['name']} endha job (role) ku?") \
                        + same + "\n" + self._options_text(d["jobs"])
            if "phone" not in q:
                p.waiting = "cphone"
                return _t(lang, f"What is {q['name']}'s mobile number?", f"{q['name']} mobile number என்ன?", f"{q['name']} oda mobile number enna?")
            if "emp" not in q:
                emp = self._rows("SELECT id, name FROM employees WHERE phone_number = %s LIMIT 1", (q["phone"],))
                q["emp"] = emp[0] if emp else None
                if q["emp"] and self._rows("SELECT id FROM applicants WHERE hiring_post_id = %s AND employee_id = %s",
                                           (q["job"]["id"], q["emp"]["id"])):
                    d["skipped"].append(f"{q['emp']['name']} ({q['job']['job_role']})")
                    d["queue"].pop(d["i"])
                    continue
            d["i"] += 1
        skipped = _t(lang, "Already applied, left out: ", "ஏற்கனவே விண்ணப்பித்தவர்கள்: ", "Already apply pannavanga, vittudren: ") \
            + ", ".join(d["skipped"]) + "\n" if d["skipped"] else ""
        if not d["queue"]:
            self.pending = None
            return skipped + _t(lang, "Nothing to add.", "சேர்க்க எதுவும் இல்லை.", "Add panna yaarum illa.")
        p.waiting = "confirm"
        lines = []
        for k, q in enumerate(d["queue"], 1):
            known = _t(lang, f" - already on Ziddu as {q['emp']['name']}", f" - Ziddu-வில் {q['emp']['name']}",
                       f" - Ziddu la already {q['emp']['name']} ah irukkaanga") if q["emp"] else ""
            lines.append(f"{k}. {q['name']} ({q['phone']}) - {q['job']['job_role']}{known}")
        new = any(not q["emp"] for q in d["queue"])
        acc = _t(lang, "\nNew Ziddu employee accounts will be created (test copy).", "\nபுதிய Ziddu கணக்குகள் உருவாகும் (test copy).",
                 "\nPudhu Ziddu employee accounts create aagum (test copy).") if new else ""
        body = "\n".join(lines)
        return skipped + _t(lang, f"Please confirm these new candidates:\n{body}{acc}\nShall I proceed? (Yes / No)",
                            f"இந்த விண்ணப்பதாரர்களை உறுதி செய்யுங்கள்:\n{body}{acc}\nதொடரலாமா? (ஆம் / இல்லை)",
                            f"Indha candidates ah confirm pannunga:\n{body}{acc}\nPannava? (Yes / No)")

    def _reply_cmany(self, text: str, lang: str) -> str:
        p, d = self.pending, self.pending.data
        q = d["queue"][d["i"]]
        if p.waiting == "cpick":
            pick = None
            if d["i"] and re.fullmatch(r"\s*(same|adhe|athe|adhey|அதே)\s*", text, re.I):
                pick = d["queue"][d["i"] - 1].get("job")
            m = re.search(r"\b(\d{1,2})\b", text)
            if not pick and m and 1 <= int(m.group(1)) <= len(d["jobs"]):
                pick = d["jobs"][int(m.group(1)) - 1]
            if not pick:
                hits = [j for j in d["jobs"] if _norm(j["job_role"]) and (_norm(j["job_role"]) in _norm(text)
                        or any(difflib.SequenceMatcher(None, w, _norm(j["job_role"])).ratio() >= 0.8 for w in _norm(text).split()))]
                pick = hits[0] if len(hits) == 1 else None
            if not pick:
                return _t(lang, "Please reply with the number from the list.", "பட்டியலில் உள்ள எண்ணைச் சொல்லுங்கள்.",
                          "List la irukura number ah sollunga.") + "\n" + self._options_text(d["jobs"])
            q["job"] = pick
            return self._advance_cmany(lang)
        m = PHONE.search(text)
        if not m:
            return _t(lang, "Please give a 10-digit mobile number.", "10 இலக்க mobile number சொல்லுங்கள்.", "10 digit mobile number sollunga.")
        used = next((x["name"] for x in d["queue"][:d["i"]] if x.get("phone") == m.group(1)), None)
        if used:
            return _t(lang, f"You gave that number for {used}. Please give {q['name']}'s own number.",
                      f"அந்த எண் {used} க்கு கொடுத்தீர்கள். {q['name']} எண்ணைச் சொல்லுங்கள்.",
                      f"Indha number ah {used} ku kuduthuteenga. {q['name']} oda number sollunga.")
        q["phone"] = m.group(1)
        return self._advance_cmany(lang)

    def due_results(self) -> list[dict]:
        """Interviews whose time is over but no result (select / reject) was given yet."""
        now = dt.datetime.now()
        return [a for a in self._applicants() if a["selection_status"] == "interview" and a["interview_at"] and a["interview_at"] <= now]

    def _result_lines(self, rows: list[dict]) -> str:
        return "\n".join(f"{i}. {a['name']} - {a['job_role']} - {a['interview_at']:%d %b %Y, %I:%M %p}" for i, a in enumerate(rows, 1))

    @staticmethod
    def help_text(lang: str) -> str:
        return _t(lang, "Here I can make HR changes; just tell me what to do: candidate, interview, shortlist / reject / hire + name, "
                        "layoff, <job> job close / open, or change a candidate's name / number / role. I always ask Yes / No first.",
                  "இங்கே HR மாற்றங்கள் செய்யலாம்: candidate, interview, shortlist / reject / hire + பெயர், layoff, job close / open, "
                  "பெயர் / எண் / வேலை மாற்றம். எப்போதும் முதலில் ஆம் / இல்லை கேட்பேன்.",
                  "Inga HR changes pannalaam, enna pannanum nu sollunga: candidate, interview, shortlist / reject / hire + peru, layoff, "
                  "<job> job close / open, illa candidate peru / number / role maathu. Edhuvum pannurathukku munnaadi Yes / No kekkuven.")

    def results_text(self, lang: str) -> str:
        rows = self.due_results()
        self._nudged.update(a["id"] for a in rows)
        if not rows:
            return _t(lang, "No interview is waiting for a result.", "முடிவு சொல்ல வேண்டிய நேர்காணல் இல்லை.", "Result solla vendiya interview edhuvum illa.")
        n = rows[0]["name"]
        return _t(lang, f"Interviews done, result not given yet ({len(rows)}):\n", f"முடிந்த நேர்காணல்கள், முடிவு இன்னும் இல்லை ({len(rows)}):\n",
                  f"Interview mudinjiduchu, result innum sollala ({len(rows)}):\n") + self._result_lines(rows) + "\n" + \
            _t(lang, f"Say \"select {n}\", \"reject {n}\" or \"reschedule {n}\".",
               f"\"{n} ah select pannu\" / \"reject pannu\" / \"reschedule pannu\" என்று சொல்லுங்கள்.",
               f"\"{n} ah select pannu\" / \"{n} ah reject pannu\" / \"{n} reschedule pannu\" nu sollunga.")

    def result_nudge(self, lang: str) -> str | None:
        """One short reminder per finished interview, added under an HR answer."""
        try:
            rows = [a for a in self.due_results() if a["id"] not in self._nudged]
        except Exception:
            return None
        if not rows:
            return None
        self._nudged.update(a["id"] for a in rows)
        names = ", ".join(f"{a['name']} ({a['job_role']})" for a in rows[:5])
        return _t(lang, f"📋 Interview result pending: {names}. Say \"result\" to see them.",
                  f"📋 நேர்காணல் முடிவு நிலுவையில்: {names}. பார்க்க \"result\" என்று சொல்லுங்கள்.",
                  f"📋 Interview result pending: {names}. Paakka \"result\" nu sollunga.")

    def _new_for_interview(self, name: str, text: str, lang: str) -> str:
        """Interview for someone who has not applied yet: ask the job and the mobile number, then the time; one Yes does it all."""
        jobs = [j for j in self._jobs() if j["is_jobavailable"]]
        if not jobs:
            self.pending = None
            return _t(lang, f"{name} has not applied, and you have no open job post. Open a job first.",
                      f"{name} விண்ணப்பிக்கவில்லை, திறந்த வேலைப் பதிவும் இல்லை.",
                      f"{name} innum apply pannala, open job post-um illa. Mudhalla oru job open pannunga.")
        named = [j for j in jobs if _norm(j["job_role"]).strip() and _norm(j["job_role"]).strip() in _norm(text)]
        phone = PHONE.search(text)
        self.pending = Pending(action="candidate", data={"text": text, "name": name, "interview": True,
                                                         "phone": phone.group(1) if phone else None})
        if len(named) == 1:
            self.pending.data["job"] = named[0]
        else:
            self.pending.data["jobs"] = named or jobs
        if not self.pending.data.get("job"):
            self.pending.waiting, self.pending.options = "pick", self.pending.data["jobs"]
            return _t(lang, f"{name} is a new candidate. For which job (role)?", f"{name} புதிய விண்ணப்பதாரர். எந்த வேலைக்கு?",
                      f"{name} pudhu candidate. Endha job (role) ku?") + "\n" + self._options_text(self.pending.options)
        return self._advance(lang)

    def _ask_when(self, who: str, lang: str) -> str | None:
        """Interview day and time: ask until both are known and not in the past."""
        p, d = self.pending, self.pending.data
        if not d.get("date") or not d.get("time"):
            d["date"], d["time"] = d.get("date") or parse_date(d["text"]), d.get("time") or parse_time(d["text"])
        if d.get("time") and d["time"][0] < 6:
            p.waiting = "when"
            bad = f"{d.pop('time')[0] or 12}:00 AM"
            return _t(lang, f"{bad} is night time. Please give a working time, for example \"12 pm\" for noon.",
                      f"{bad} இரவு நேரம். சரியான நேரம் சொல்லுங்கள் (மதியம் என்றால் \"12 pm\").",
                      f"{bad} raathiri neram. Sariyaana time sollunga (madhiyam na \"12 pm\").")
        if d["date"] and not d["time"]:
            p.waiting = "when"
            return _t(lang, f"What time on {d['date']:%a, %d %b}? (for example \"11 am\")", f"{d['date']:%d %b} அன்று எத்தனை மணிக்கு? (உதாரணம்: \"11 am\")",
                      f"{d['date']:%a, %d %b} la evlo manikku? (udharanam: \"11 am\")")
        if d["time"] and not d["date"]:
            p.waiting = "when"
            tm = dt.time(*d["time"]).strftime("%I:%M %p")
            return _t(lang, f"{tm} on which day? (for example \"tomorrow\", \"friday\", \"25 dec\")",
                      f"{tm} எந்த நாள்? (உதாரணம்: \"நாளை\", \"வெள்ளி\")", f"{tm} endha naal? (udharanam: \"naalaiku\", \"friday\", \"25 dec\")")
        if not d["date"] or not d["time"]:
            p.waiting = "when"
            return _t(lang, f"When is the interview with {who}? Say the day and time, for example \"tomorrow 11 am\" or \"friday 3 pm\".",
                      f"{who} உடன் நேர்காணல் எப்போது? நாள், நேரம் சொல்லுங்கள் (உதாரணம்: \"நாளை 11 am\").",
                      f"{who} ku interview eppo? Naal um neramum sollunga, udharanam: \"naalaiku 11 am\", \"friday 3 pm\".")
        if d["date"] < _today():
            p.waiting = "when"
            d.pop("date")
            return _t(lang, "That date is already over. Please give a later day.", "அந்த நாள் முடிந்துவிட்டது. பிந்தைய நாளைச் சொல்லுங்கள்.",
                      "Andha naal mudinjuduchu. Adutha oru naal sollunga.")
        return None

    def _start_add(self, phone: str, text: str, lang: str) -> str:
        emp = self._rows("SELECT id, name FROM employees WHERE phone_number IN (%s, %s) LIMIT 1", (phone, "+91" + phone))
        if not emp:
            return _t(lang, f"No Ziddu user has the number {phone}. Ask them to sign up in the Ziddu app first, then add them.",
                      f"{phone} எண்ணில் Ziddu பயனர் இல்லை. முதலில் அவர்கள் Ziddu app-ல் பதிவு செய்ய வேண்டும்.",
                      f"{phone} number la Ziddu la yaarum illa. Avanga mudhalla Ziddu app la sign up pannanum, apram add pannalaam. "
                      f"(Test copy la: \"<peru> {phone} <job> job ku candidate ah add pannu\" nu sonna pudhu candidate ah create pannuven.)")
        e = emp[0]
        if self._rows("SELECT id FROM staff WHERE vendor_id = %s AND employee_id = %s AND staff_type = 'own_staff'", (self.vendor_id, e["id"])):
            return _t(lang, f"{e['name']} is already your own staff.", f"{e['name']} ஏற்கனவே உங்கள் ஊழியர்.",
                      f"{e['name']} already unga own staff ah irukkaanga.")
        role = re.search(r"\b(cook|chef|waiter|cashier|manager|cleaner|helper|supervisor|(?:biryani|parotta|tea)\s+master|master)\b", text, re.I)
        amount, kind = parse_salary(text)
        self.pending = Pending(action="add", data={"emp": e, "phone": phone, "role": role.group(1).title() if role else None,
                                                   "amount": amount, "kind": kind})
        return self._advance(lang)

    @staticmethod
    def _add_choice_text(lang: str) -> str:
        return _t(lang, "Shall I add a new candidate, or put up a new job post? (1. Add candidate / 2. Post a job)",
                  "புதிய விண்ணப்பதாரரைச் சேர்க்கவா, இல்லை புதிய வேலைப் பதிவு போடவா? (1. Candidate சேர் / 2. Job post போடு)",
                  "Pudhu candidate add pannava, illa pudhu job post podava? (1. Candidate add pannu / 2. Job post podu)")

    def _reply_add_choice(self, text: str, lang: str) -> str:
        t = text.strip().lower()
        if re.fullmatch(r"\s*(1|one|onnu|first|mudhal\w*)\.?\s*", t) or (CANDIDATE.search(t) and not JOB.search(t)):
            self.pending = None
            return self._start_candidate("candidate", None, lang)
        if re.fullmatch(r"\s*(2|two|rendu|second|irandaam\w*)\.?\s*", t) or JOB.search(t):
            self.pending = None
            return self._start_job_create("job post", lang)
        return self._add_choice_text(lang)

    def _start_candidate(self, text: str, phone: str | None, lang: str) -> str:
        """A new candidate (applicant) for one of the vendor's open job posts; a new Ziddu employee account when the phone is new."""
        jobs = [j for j in self._jobs() if j["is_jobavailable"]]
        if not jobs:
            return self._no_open_jobs(lang)
        named = [j for j in jobs if _norm(j["job_role"]).strip() and _norm(j["job_role"]).strip() in _norm(text)]
        roles = {w for j in self._jobs() for w in _norm(j["job_role"]).split()}
        if has_list(text):
            many = split_names(PHONE.sub(" ", text), roles)
            if len(many) >= 2:
                return self._start_cmany(many, named[:1] if len(named) == 1 else jobs, lang)
        name = next((w.title() for w in re.findall(r"[^\W\d_]{3,}", text)
                     if not _NOT_NAME.match(w) and not CANDIDATE.match(w) and _norm(w) not in roles
                     and not CANDIDATE_FILLER.fullmatch(w)), None)
        self.pending = Pending(action="candidate", data={"text": text, "phone": phone, "name": name})
        if len(named) == 1:
            self.pending.data["job"] = named[0]
        elif len(jobs) == 1:
            self.pending.data["job"] = jobs[0]
        else:
            self.pending.data["jobs"] = named or jobs
        return self._advance(lang)

    def _no_open_jobs(self, lang: str) -> str:
        closed = list(dict.fromkeys(j["job_role"] for j in self._jobs() if j["job_role"]))
        if closed:
            c = ", ".join(closed[:6])
            return _t(lang, f"All your job posts are closed ({c}). Say \"{closed[0]} job open\", then add the candidate.",
                      f"உங்கள் வேலைப் பதிவுகள் அனைத்தும் மூடப்பட்டுள்ளன ({c}). \"{closed[0]} job open pannu\" என்று சொல்லுங்கள்.",
                      f"Unga job posts ellam close la irukku ({c}). \"{closed[0]} job open pannu\" nu sollunga, apram candidate add pannalaam.")
        return _t(lang, "You have no job post yet. A candidate is added to a job, so first say \"post a new job\", then add the candidate.",
                  "உங்களிடம் இன்னும் வேலைப் பதிவு இல்லை. முதலில் \"job post\" என்று சொல்லுங்கள், பிறகு சேர்க்கலாம்.",
                  "Unga kitta innum job post edhuvum illa. Candidate ah oru job ku dhaan add panna mudiyum, adhanaala mudhalla "
                  "\"job post podanum\" nu sollunga, apram candidate add pannalaam.")

    def _start_layoff(self, text: str, lang: str) -> str | None:
        staff = self._staff()
        names = _name_in(text, [s["name"] for s in staff])
        if not names:
            guess = guess_name(text)
            if guess:
                known = ", ".join(dict.fromkeys(s["name"] for s in staff if s["staff_type"] == "ziddu")) or "-"
                return _t(lang, f"{guess} is not in your staff. Staff hired through Ziddu: {known}.",
                          f"{guess} உங்கள் ஊழியர்களில் இல்லை. Ziddu மூலம் எடுத்தவர்கள்: {known}.",
                          f"{guess} unga staff la illa. Ziddu moolama hire aanavanga: {known}.")
            self.pending = Pending(action="layoff", data={"text": text}, waiting="who_staff")
            return _t(lang, "Whom should I lay off? Please say the name.", "யாரை நீக்க வேண்டும்? பெயரைச் சொல்லுங்கள்.",
                      "Yaara layoff pannanum? Peru sollunga.")
        rows = [s for s in staff if s["name"] in names]
        roles = [s for s in rows if _norm(s["role"]) in _norm(text)]
        rows = roles or rows
        self.pending = Pending(action="layoff", data={"text": text})
        if len(rows) > 1:
            self.pending.waiting, self.pending.options = "pick", rows
            return _t(lang, f"{names[0]} works in more than one role. Which one?", f"{names[0]} பல பணிகளில் உள்ளார். எது?",
                      f"{names[0]} oru role ku mela irukkaanga. Endha role?") + "\n" + self._options_text(rows)
        self.pending.data["staff"] = rows[0]
        return self._advance(lang)

    def _start_job(self, text: str, what: str, lang: str) -> str | None:
        jobs = self._jobs()
        want = 0 if what == "close" else 1
        named = [j for j in jobs if _norm(j["job_role"]).strip() and _norm(j["job_role"]).strip() in _norm(text)]
        if not named:                              # "job close pannu": which one?
            rows = [j for j in jobs if j["is_jobavailable"] != want]
            if not rows:
                return _t(lang, f"All your job posts are already {'closed' if want == 0 else 'open'}.",
                          f"எல்லா வேலைப் பதிவுகளும் ஏற்கனவே {'மூடப்பட்டுள்ளன' if want == 0 else 'திறந்துள்ளன'}.",
                          f"Ella job posts um already {'close' if want == 0 else 'open'} la dhaan irukku.") if jobs else self._no_open_jobs(lang)
            self.pending = Pending(action="job_" + what, data={})
            if len(rows) == 1:
                self.pending.data["job"] = rows[0]
                return self._advance(lang)
            self.pending.waiting, self.pending.options = "pick", rows
            return _t(lang, f"Which job post should I {what}?", f"எந்த வேலைப் பதிவை {'மூட' if want == 0 else 'திறக்க'} வேண்டும்?",
                      f"Endha job post ah {what} pannanum?") + "\n" + self._options_text(rows)
        rows = [j for j in named if j["is_jobavailable"] != want]
        if not rows:
            return _t(lang, f"Your {named[0]['job_role']} job is already {'closed' if want == 0 else 'open'}.",
                      f"உங்கள் {named[0]['job_role']} வேலை ஏற்கனவே {'மூடப்பட்டுள்ளது' if want == 0 else 'திறந்துள்ளது'}.",
                      f"Unga {named[0]['job_role']} job already {'close' if want == 0 else 'open'} la dhaan irukku.")
        self.pending = Pending(action="job_" + what, data={})
        if len(rows) > 1:
            self.pending.waiting, self.pending.options = "pick", rows
            return _t(lang, "You have more than one such job. Which one?", "அப்படி பல வேலைகள் உள்ளன. எது?",
                      "Apdi oru job ku mela irukku. Endha job?") + "\n" + self._options_text(rows)
        self.pending.data["job"] = rows[0]
        return self._advance(lang)

    # ------------------------------------------------------------ follow-up replies
    def _options_text(self, rows: list[dict]) -> str:
        out = []
        for i, r in enumerate(rows, 1):
            if "selection_status" in r:
                out.append(f"{i}. {r['name']} - {r['job_role']} ({r['selection_status']})")
            elif "staff_type" in r:
                out.append(f"{i}. {r['name']} - {r['role']} ({'Ziddu staff' if r['staff_type'] == 'ziddu' else 'Own staff'})")
            else:
                out.append(f"{i}. {r['job_role']} - {r['salary'] or '-'} - {r['created_at']:%d %b %Y}")
        return "\n".join(out)

    def _who_in(self, text: str, people: list[str]) -> tuple[int, str] | None:
        """Which of the people being added is meant: "sry maidheen is 2" -> (0, "maidheen") for "Maidhee"."""
        for w in re.findall(r"[^\W\d_]{3,}", text):
            if _CMD_WORD.match(w) or _NOT_NAME.match(w) or CORRECT.match(w) or F_NAME.match(w) or F_ROLE.match(w) or F_PHONE.match(w):
                continue
            for i, n in enumerate(people):
                first = _norm(n).split()[0] if _norm(n).split() else ""
                if first and (w.lower() == first or w.lower().startswith(first) or first.startswith(w.lower())
                              or difflib.SequenceMatcher(None, w.lower(), first).ratio() >= 0.75):
                    return i, w
        return None

    def _people(self) -> list[dict]:
        p = self.pending
        return p.data["queue"] if p.action == "candidate_many" else [p.data]

    def is_correction(self, text: str) -> bool:
        """A fix of what was just given while adding candidates: "sry maidheen is 2", "mani ku manager"."""
        p = self.pending
        if not p or p.action not in ("candidate", "candidate_many"):
            return False
        if CORRECT.search(text):
            return True
        names = [q.get("name") or "" for q in self._people()]
        return bool(re.search(r"\b(is|=|ku|kku|ukku|ah|role|job|number)\b", text, re.I) and self._who_in(text, names))

    def _apply_correction(self, text: str, lang: str) -> str | None:
        p, d = self.pending, self.pending.data
        people = self._people()
        found = self._who_in(text, [q.get("name") or "" for q in people])
        if found:
            idx, word = found
        else:
            idx, word = (min(d["i"], len(people) - 1) if p.action == "candidate_many" else 0), None
        q = people[idx]
        jobs = d.get("jobs") or ([d["job"]] if d.get("job") else [j for j in self._jobs() if j["is_jobavailable"]])
        changed = []
        if word and q.get("name") and word.lower() != q["name"].split()[0].lower():
            q["name"] = " ".join([word.title()] + q["name"].split()[1:])
            changed.append(q["name"])
        rest = PHONE.sub(" ", text)
        num = re.findall(r"(?<!\d)(\d{1,2})(?!\d)", rest)
        job = jobs[int(num[0]) - 1] if num and 1 <= int(num[0]) <= len(jobs) else None
        if not job:
            said = _norm(rest)
            hits = [j for j in jobs if _norm(j["job_role"]) and (_norm(j["job_role"]) in said or any(
                difflib.SequenceMatcher(None, w, x).ratio() >= 0.75 for w in said.split() for x in _norm(j["job_role"]).split()))]
            job = hits[0] if len({j["job_role"].lower() for j in hits}) == 1 else None
        if job:
            q["job"] = job
            changed.append(job["job_role"])
        m = PHONE.search(text)
        if m:
            q["phone"] = m.group(1)
            q.pop("emp", None)
            changed.append(m.group(1))
        if not changed:
            return None
        if p.action == "candidate_many":
            d["i"] = next((k for k, x in enumerate(d["queue"]) if "job" not in x or "phone" not in x), len(d["queue"]))
            nxt = self._advance_cmany(lang)
        else:
            nxt = self._advance(lang)
        who = q.get("name") or ""
        return _t(lang, f"Okay, corrected: {who} - {', '.join(c for c in changed if c != who) or who}.",
                  f"சரி, திருத்தினேன்: {who} - {', '.join(c for c in changed if c != who) or who}.",
                  f"Sari, maathitten: {who} - {', '.join(c for c in changed if c != who) or who}.") + "\n" + nxt

    # ------------------------------------------------------------ fixing a candidate after adding: name / number / role
    def _own_only(self, emp_id: int) -> bool:
        """A Ziddu user's name / number may be changed here only if they are with this shop alone."""
        other = self._rows("SELECT (SELECT COUNT(*) FROM applicants WHERE employee_id = %s AND vendor_id <> %s) + "
                           "(SELECT COUNT(*) FROM staff WHERE employee_id = %s AND vendor_id <> %s) AS n",
                           (emp_id, self.vendor_id, emp_id, self.vendor_id))
        return not other or not other[0]["n"]

    def _start_edit(self, text: str, lang: str) -> str | None:
        apps = self._applicants()
        names = _name_in(text, [a["name"] for a in apps])
        if not names:                              # "Yamuna number maathu" for "Yamuna Devi": the first name, if only one has it
            said = set(_norm(text).split())
            firsts = {a["name"] for a in apps if _norm(a["name"]).split() and _norm(a["name"]).split()[0] in said}
            names = list(firsts) if len(firsts) == 1 else []
        if not names:
            return None
        said = _norm(text)
        old = min(names, key=lambda n: said.find(_norm(n).split()[0]) % 10**6)
        rows = [a for a in apps if a["name"] == old]
        emp_id = rows[0]["employee_id"]
        if F_NAME.search(text):
            after = re.search(r"(?:\bperu\b|\bpeyar\b|\bname\b|பெயர்)\s*(?:to\s+|is\s+|ah\s+|ai\s+|as\s+)?(.+?)\s*(?:\bnu\b|\bna\b|\bnnu\b|"
                              r"\bmaath\w*|\bchange\w*|\bpannu\w*|$)", text, re.I)
            words = [w.title() for w in re.findall(r"[^\W\d_]+", after.group(1) if after else "")
                     if not _CMD_WORD.match(w) and not EDIT.match(w) and not F_NAME.match(w) and not CORRECT.match(w)]
            if words and _norm(" ".join(words)) != _norm(old):     # "Yamuna peru Yamuna Devi nu maathu" -> "Yamuna Devi"
                self.pending = Pending(action="edit_name", data={"emp_id": emp_id, "old": old, "new": " ".join(words)[:100]})
                return self._advance(lang)
            old_parts = set(_norm(old).split())
            new = [w.title() for w in re.findall(r"[^\W\d_]+", text) if w.lower() not in old_parts and not _CMD_WORD.match(w)
                   and not _NOT_NAME.match(w) and not EDIT.match(w) and not F_NAME.match(w) and not CORRECT.match(w)
                   and not re.fullmatch(r"(nu|na|to|as|into|la|il|aaga|aa|mathiri)", w, re.I)]
            self.pending = Pending(action="edit_name", data={"emp_id": emp_id, "old": old, "new": " ".join(new)[:100] or None})
        elif F_PHONE.search(text):
            m = PHONE.search(text)
            self.pending = Pending(action="edit_phone", data={"emp_id": emp_id, "old": old, "phone": m.group(1) if m else None})
        else:
            open_rows = [a for a in rows if a["selection_status"] != "hired"]
            if not open_rows:
                return _t(lang, f"{old} is already hired; the role cannot be changed here.", f"{old} ஏற்கனவே வேலைக்கு எடுக்கப்பட்டார்.",
                          f"{old} already hire aagittaanga, inga role maaththa mudiyaadhu.")
            jobs = [j for j in self._jobs() if j["is_jobavailable"]]
            self.pending = Pending(action="edit_role", data={"emp_id": emp_id, "old": old, "jobs": jobs})
            if len(open_rows) > 1:
                self.pending.waiting, self.pending.options = "pick", open_rows
                return _t(lang, f"{old} applied for more than one job. Which one should change?", f"{old} எந்த விண்ணப்பம்?",
                          f"{old} oru job ku mela apply pannirukkaanga. Edha maathanum?") + "\n" + self._options_text(open_rows)
            self.pending.data["app"] = open_rows[0]
            said_rest = _norm(text.replace(open_rows[0]["job_role"], " "))
            hits = [j for j in jobs if j["id"] != open_rows[0]["hiring_post_id"] and _norm(j["job_role"]).strip()
                    and _norm(j["job_role"]).strip() in said_rest]
            if len(hits) == 1:
                self.pending.data["job"] = hits[0]
        return self._advance(lang)

    # ------------------------------------------------------------ a new job post
    def _city(self) -> str | None:
        """The shop's city for job_city: the part of the address just before the PIN code."""
        row = (self._rows("SELECT address FROM vendors WHERE id = %s", (self.vendor_id,)) or [{}])[0]
        addr = row.get("address") or ""
        try:
            addr = (json.loads(addr) or {}).get("text") or "" if addr.strip().startswith("{") else addr
        except (ValueError, AttributeError):
            pass
        parts = [x.strip() for x in str(addr).split(",") if x.strip()]
        parts = [x for x in parts if not re.fullmatch(r"\d{6}|india|tamil\s*nadu", x, re.I)]
        city = parts[-1] if parts else ""
        return city[:100] if re.fullmatch(r"[^\W\d_][\w .'-]{1,99}", city) else None

    # ------------------------------------------------------------ staff leave
    def _start_leave(self, text: str, lang: str, keep: dict | None = None) -> str:
        staff = [x for x in self._staff() if not x.get("laid_off")]
        names = _name_in(text, [x["name"] for x in staff])
        d = dict(keep or {})
        d["text"] = text
        if not d.get("date"):
            d["date"] = parse_date(text) or (_today() if TODAY.search(text) else None)
        if "reason" not in d:
            m = REASON.search(text)
            r = m.group(1) if m else (REASON_WORDS.search(text).group(0) if REASON_WORDS.search(text) else None)
            if r:
                d["reason"], d["reason_asked"] = r.strip()[:100], True
        self.pending = Pending(action="leave", data=d)
        if not names:
            self.pending.waiting = "who_leave"
            known = ", ".join(dict.fromkeys(x["name"] for x in staff)) or "-"
            if not staff:
                self.pending = None
                return _t(lang, "You have no staff yet, so there is nobody to mark on leave.", "உங்களிடம் இன்னும் ஊழியர்கள் இல்லை.",
                          "Unga kitta innum staff yaarum illa, adhanaala leave podra maadhiri yaarum illa.")
            return _t(lang, f"Who is on leave? Your staff: {known}.", f"யார் விடுப்பில்? உங்கள் ஊழியர்கள்: {known}.",
                      f"Yaaru leave? Unga staff: {known}.")
        rows = [x for x in staff if x["name"] in names[:1]]
        if len(rows) > 1:
            self.pending.waiting, self.pending.options = "pick", rows
            return _t(lang, "Which one?", "எவர்?", "Edhu?") + "\n" + self._options_text(rows)
        d["staff"] = rows[0]
        return self._advance(lang)

    def _start_leave_cancel(self, text: str, lang: str) -> str | None:
        staff = [x for x in self._staff() if not x.get("laid_off")]
        names = _name_in(text, [x["name"] for x in staff])
        if not names:
            return None
        s = next((x for x in staff if x["name"] == names[0]), None)
        if not s:
            return None
        d = parse_date(text) or _today()
        row = (self._rows("SELECT id, is_leave, check_in FROM attendance WHERE staff_id = %s AND vendor_id = %s AND attendance_date = %s",
                          (s["id"], self.vendor_id, d)) or [None])[0]
        if row and row["is_leave"]:
            self.pending = Pending(action="leave_cancel", data={"staff": s, "date": d, "att_id": row["id"]}, waiting="confirm")
            return self._confirm_text(lang)
        if row and row["check_in"]:
            return _t(lang, f"{s['name']} has already checked in on {d:%d %b %Y} and is not on leave.",
                      f"{s['name']} {d:%d %b %Y} அன்று ஏற்கனவே வருகை பதிவு செய்துள்ளார்; விடுப்பில் இல்லை.",
                      f"{s['name']} {d:%d %b %Y} ku already check-in pannirukkaanga; leave la illa.")
        return _t(lang, f"{s['name']} is not marked on leave on {d:%d %b %Y}, so there is no leave to cancel.",
                  f"{s['name']} {d:%d %b %Y} அன்று விடுப்பில் இல்லை; கேன்சல் செய்ய எதுவும் இல்லை.",
                  f"{s['name']} {d:%d %b %Y} ku leave la illa; cancel panna onnum illa.")

    def _advance_leave(self, lang: str) -> str | None:
        p, d = self.pending, self.pending.data
        s = d["staff"]
        if not d.get("date"):
            p.waiting = "ldate"
            return _t(lang, f"Which day is {s['name']} on leave? (today, tomorrow, a date)", f"{s['name']} எந்த நாள் விடுப்பு?",
                      f"{s['name']} endha naal leave? (inniku, naalaiku, illa date)")
        if not d.get("reason_asked"):
            p.waiting = "reason"
            return _t(lang, "Any reason? (or say \"skip\")", "காரணம் ஏதாவது? (இல்லையெனில் \"skip\")", "Kaaranam edhaavadhu? (illana \"skip\")")
        row = (self._rows("SELECT is_leave, check_in FROM attendance WHERE staff_id = %s AND vendor_id = %s AND attendance_date = %s",
                          (s["id"], self.vendor_id, d["date"])) or [None])[0]
        if row and row["is_leave"]:
            self.pending = None
            return _t(lang, f"{s['name']} is already on leave on {d['date']:%d %b %Y}.", f"{s['name']} {d['date']:%d %b %Y} அன்று ஏற்கனவே விடுப்பில்.",
                      f"{s['name']} {d['date']:%d %b %Y} ku already leave la irukkaanga.")
        d["checked_in"] = bool(row and row["check_in"])
        return None

    def _hire_count(self, text: str, lang: str) -> str | None:
        """'2 waiter hire pannu' / 'accounting 1 person and sales 1 person add pannu': new people are found through a job post."""
        if not (HIRE.search(text) or ADD.search(text)) or PHONE.search(text) or ASKING.search(text) or HOWTO.search(text):
            return None
        pairs = re.findall(r"(?:\b([^\W\d_]+)\s+)?\b(\d{1,2})\s+([^\W\d_]+)", text)
        pairs = [(b, int(n), a) for b, n, a in pairs if 1 <= int(n) <= 50]
        if not pairs or _name_in(text, [a["name"] for a in self._applicants()]):
            return None
        total = sum(n for _, n, _ in pairs)
        if len(pairs) == 1:
            before, n, after = pairs[0]
            role = None
            if not GENERIC_PEOPLE.match(after) and not _CMD_WORD.match(after) and not HIRE.fullmatch(after) and after.lower() not in JOB_STOP:
                role = after.title()
            elif before and not _CMD_WORD.match(before) and before.lower() not in JOB_STOP and not re.match(r"(lov|puth\w*|pudh\w*|sari|ok\w*)$", before, re.I):
                role = before.title()
            self.pending = Pending(action="job_create", data={"text": text, "jrole": role, "vacancies": n, "city": self._city()})
            who = f" {role}" if role else ""
            intro = _t(lang, f"To find {n} new{who or ' people'}, let's post a job.", f"{n}{who} புதிய ஆட்களுக்கு ஒரு வேலைப் பதிவு போடலாம்.",
                       f"{n} per{who} pudhusaa venumna oru job post podalaam.")
            return intro + "\n" + self._advance(lang)
        roles = ", ".join(f"{(a if not GENERIC_PEOPLE.match(a) else b or '?').title()} {n}" for b, n, a in pairs)
        return _t(lang, f"You need {total} people ({roles}). New people come through a job post - one post per role. "
                        f"Say \"job post\" and I will ask the role, salary and number of people.",
                  f"உங்களுக்கு {total} பேர் வேண்டும் ({roles}). ஒவ்வொரு வேலைக்கும் ஒரு job post போடலாம் - \"job post\" என்று சொல்லுங்கள்.",
                  f"Ungalukku {total} per venum ({roles}). Pudhu aalunga job post moolama dhaan varuvaanga - ovvoru role kum oru post. "
                  f"\"job post podanum\" nu sollunga, role, salary, evlo per nu kettu post pannuven.")

    @staticmethod
    def _parse_shift_hours(text: str, shift: str | None = None) -> tuple[str, str] | None:
        m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:to|-|–|la\s*irundhu)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
                      text or "", re.I)
        if m:
            h1, m1, ap1 = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
            h2, m2, ap2 = int(m.group(4)), int(m.group(5) or 0), (m.group(6) or "").lower()
            if not ap1 and not ap2 and shift in ("Evening", "Part time") and 1 <= h1 < h2 <= 11:
                ap1 = ap2 = "pm"                         # "5 to 9" for an evening / part-time shift = 5 PM to 9 PM
            if ap1 == "pm" and h1 < 12:
                h1 += 12
            elif ap1 == "am" and h1 == 12:
                h1 = 0
            if ap2 == "pm" and h2 < 12:
                h2 += 12
            elif ap2 == "am" and h2 == 12:
                h2 = 0
            elif not ap2 and (h2 <= h1 or (h1 >= 6 and h2 <= 11)):
                h2 += 12
            if 0 <= h1 <= 23 and 0 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59:
                return f"{h1:02d}:{m1:02d}:00", f"{h2:02d}:{m2:02d}:00"
        if re.search(r"\bfull\s*day\b|\bfull\s*time\b|\bmuzhu\s*neram\b|முழு\s*நேரம்", text or "", re.I):
            return "09:00:00", "21:00:00"
        return None

    def _start_job_create(self, text: str, lang: str) -> str:
        role = _normalize_job_role(text) or hire_need(text, any_role=True)
        if not role:
            words = re.findall(r"[^\W\d_]+", text)
            lead = []                               # "cook job post podanum": the words before "job" are the role
            for w in words:
                if JOB.fullmatch(w):
                    break
                lead.append(w)
            role = " ".join(w.title() for w in lead if w.lower() not in JOB_STOP and not JOB_NEW.fullmatch(w)
                            and not _NOT_ROLE_WORD.fullmatch(w))[:150] or None
            if role and len(role.split()) > 3:
                role = None
        amount, kind = parse_salary(text)
        vacancies = people_count(text, strict=True)              # "need 2 waiters", "waiter post rendu per": never asked again
        jtype = ("part_time" if re.search(r"part|pagudhi|paguthi|பகுதி", text, re.I)
                 else "full_time" if re.search(r"full|muzhu|muzhu\s*neram|முழு", text, re.I) else None)
        hours = self._parse_shift_hours(text) if re.search(r"\d\s*(?:am|pm)\b|\d:\d\d|\bmani\b|மணி", text, re.I) else None   # "1 to 3 years" is no time
        city = self._city() or "Chennai"
        data = {"text": text, "jrole": role, "amount": amount, "kind": kind if amount else None, "vacancies": vacancies,
                "jtype": jtype, "start_time": hours[0] if hours else None, "end_time": hours[1] if hours else None,
                "city": city, "shift": None, "experience": None, "gender": None, "age_range": None, "benefits": None}
        if not amount:
            data["kind"] = hr_jobpost.salary_kind(text)            # "monthly salary ku cook venum": the kind only
        hr_jobpost.from_one_shot(text, data)
        if not data["shift"] and jtype:
            data["shift"] = "Part time" if jtype == "part_time" else "Full day"
        if role and amount and kind:                              # one-shot complete command: the rest are defaults
            hr_jobpost.fill_defaults(data)
        self.pending = Pending(action="job_create", data=data)
        return self._advance(lang)

    def _advance_job_create(self, lang: str) -> str | None:
        """The 10 fields in order (hr_jobpost.STEPS); None when all are there."""
        p, d = self.pending, self.pending.data
        have = {"jrole": d.get("jrole"), "vacancies": d.get("vacancies"), "jkind": d.get("kind"), "jsalary": d.get("amount"),
                "jshift": d.get("shift"), "jtiming": d.get("start_time"), "jexp": d.get("experience"),
                "jgender": d.get("gender"), "jage": d.get("age_range"), "jbenefits": d.get("benefits") is not None or None}
        ack, d["ack"] = d.pop("ack", ""), ""
        for step in hr_jobpost.STEPS:
            if not have[step]:
                p.waiting = step
                return ack + hr_jobpost.ask(step, d, lang)
        return None

    _UPSET = re.compile(r"puriy\w*|puriyal\w*|purinj\w*|kekka\s+varal\w*|theriyal\w*|samajh|understand|புரிய\S*|புரிஞ்சு\S*|"
                        r"கேட்க\s*வரல|தெரியல", re.I)

    def _reply_job_create(self, text: str, lang: str) -> str:
        """One answer in the job post: the field it really belongs to, whatever step is being asked.
        "Female venum" at the salary-type question is the gender: stored, and the salary type is asked again."""
        p = self.pending
        w = p.waiting
        if w not in hr_jobpost.STEPS:
            return self._reply_job_step(text, lang)
        own = self._STEP_FIELD.get(w)
        if self._UPSET.search(text) and not hr_jobpost.accepts(w, text) and not self._named_field(text) \
                and not (w == "jrole" and _normalize_job_role(text)) and not self.answers_step(text):
            # "puriyala", "இதுகூட புரிஞ்சுக்கமுல்ல": no value in it - the question again, simply (never read as a value)
            if w in ("jrole", "jbenefits"):
                return self._clarify(lang)
            before = dict(p.data)
            out = self._reply_job_step(text, lang)
            return out if self.pending is not p or p.data != before and p.waiting != w else self._clarify(lang, first=out)
        named = self._named_field(text)
        if named and named != own and not (w == "jrole" and named == "jrole") and named != "jrole":
            got = self._job_field_read(text, bare_count=False)   # "experience 3 years" at the gender question
            if got and got[0] != own:
                return self._store_other(*got, lang)
        if w == "jrole" and not _normalize_job_role(tanglish_normalizer.from_tamil_script(text)
                                                    if L.TAMIL_SCRIPT_RE.search(text) else text):
            got = self._job_field_read(text, bare_count=False)
            if got and got[0] != "jrole":
                return self._store_other(*got, lang)            # "rendu per venum" before the role: kept
            if self._UPSET.search(text) or not [x for x in re.findall(r"[^\W\d_]+", text.split(" | ")[-1])
                                                 if x.lower() not in JOB_STOP and not _NOT_ROLE_WORD.fullmatch(x)]:
                return self._clarify(lang)                       # "enna job nu kekka varala": the role question, simply
        before = {k: p.data.get(k) for k in ("jrole", "vacancies", "kind", "amount", "shift", "start_time",
                                             "experience", "gender", "age_range", "benefits")}
        out = self._reply_job_step(text, lang)
        if self.pending is p and p.waiting == w and before == {k: p.data.get(k) for k in before}:
            got = self._job_field_read(text, bare_count=False)
            if got and got[0] != own:
                return self._store_other(*got, lang)            # the answer belonged to another field
            if re.search(r"\b(?:mathu|maathu|maathunga|change|edit|wrong|thappu)\b|மாத்து|தப்பு", text, re.I):
                return _t(lang, "What should I change boss — role, salary, or shift? (e.g. salary 25000)",
                          "எதை மாத்தணும் பாஸ் — ரோல், சேலரி, இல்ல ஷிஃப்ட்? (உதா: salary 25000)",
                          "Edha maathanum boss — role, salary, illa shift? (e.g. salary 25000)")
            return self._clarify(lang, first=out)
        return out

    def _clarify(self, lang: str, first: str | None = None) -> str:
        """The pending question once more, simply, with an example - never a loop of the same sentence."""
        p = self.pending
        w = p.waiting
        p.data["misses"] = p.data.get("misses", 0) + 1
        ex = {"jrole": ("cook, waiter, cashier", "குக், வெயிட்டர், கேஷியர்", "cook, waiter, cashier"),
              "vacancies": ("a number - 2 people", "எண்ணா - 2 (ரெண்டு பேர்)", "number ah - 2 (rendu per)"), "jkind": ("monthly, daily or weekly", "மன்த்லி, டெய்லி, இல்ல வீக்லி", "monthly, daily illa weekly"),
              "jsalary": ("15000", "15000", "15000"), "jshift": ("morning / evening / full day", "மார்னிங் / ஈவினிங் / ஃபுல் டே", "morning / evening / full day"),
              "jtiming": ("ok, or 10 to 8", "சரி, இல்ல 10 to 8", "sari, illa 10 to 8"),
              "jexp": ("fresher, or 2 years", "ஃப்ரெஷர், இல்ல 2 வருஷம்", "fresher, illa 2 years"),
              "jgender": ("male / female / anyone", "மேல் / ஃபீமேல் / யார் வேணாலும்", "male / female / yaar venaalum"),
              "jage": ("ok, or 20 to 40", "சரி, இல்ல 20 to 40", "sari, illa 20 to 40"),
              "jbenefits": ("food / stay / none", "ஃபுட் / ஸ்டே / ஒண்ணும் இல்ல", "food / stay / onnum illa")}[w]
        sorry = _t(lang, "Sorry boss, I didn't catch that. ", "சாரி பாஸ், சரியா கேக்கல. ", "Sorry boss, sariya kekkala. ")
        if p.data["misses"] == 1:
            if first:
                return first                         # the step's own "please say ..." the first time
            try:
                return hr_jobpost.again(w, lang)
            except KeyError:
                return sorry + hr_jobpost.ask(w, p.data, lang)
        return sorry + _t(lang, f"Just say, for example: {ex[0]}.", f"சுருக்கமா சொல்லுங்க, உதாரணம்: {ex[1]}.",
                          f"Simple ah sollunga, udharanam: {ex[2]}.")

    def _reply_job_step(self, text: str, lang: str) -> str:
        p, d = self.pending, self.pending.data
        w = p.waiting
        if w == "jkind":
            k = hr_jobpost.salary_kind(text)
            amount, _ = parse_salary(text)
            if not k:
                return hr_jobpost.again(w, lang)
            d["kind"] = k
            if amount:                                       # "15000 monthly" answers both
                d["amount"] = amount
                d["ack"] = hr_jobpost.salary_ack(d, lang)
            return self._advance(lang)
        if w == "jsalary":
            amount, k = parse_salary(text)
            if amount is None:
                m = re.search(r"\b(\d{3,7})\b", (text or "").replace(",", ""))
                amount = float(m.group(1)) if m else None
            if not amount:
                return hr_jobpost.again(w, lang)
            d["amount"], d["kind"] = amount, k or d.get("kind") or "monthly"
            d["ack"] = hr_jobpost.salary_ack(d, lang)
            return self._advance(lang)
        if w == "jshift":
            sh = hr_jobpost.shift(text) or ("Full day" if hr_jobpost.same(text) else None)
            if not sh:
                return hr_jobpost.again(w, lang)
            d["shift"] = sh
            hours = self._parse_shift_hours(text) if re.search(r"\d\s*(?:am|pm)\b|\d:\d\d|\bmani\b|மணி", text, re.I) else None
            if hours:
                d["start_time"], d["end_time"] = hours
            return self._advance(lang)
        if w == "jtiming":
            hours = self._parse_shift_hours(text, d.get("shift")) if re.search(r"\d", text) else None
            if hours:
                d["start_time"], d["end_time"] = hours
            elif hr_jobpost.same(text):
                d["start_time"], d["end_time"] = hr_jobpost.SHIFT_HOURS[d.get("shift") or "Full day"]
            else:
                return hr_jobpost.again(w, lang)
            return self._advance(lang)
        if w == "jexp":
            e = hr_jobpost.experience(text)
            if not e:
                return hr_jobpost.again(w, lang)
            d["experience"] = e
            return self._advance(lang)
        if w == "jgender":
            g = hr_jobpost.gender(text)
            if not g:
                return hr_jobpost.again(w, lang)
            d["gender"] = g
            return self._advance(lang)
        if w == "jage":
            a = hr_jobpost.age_range(text) or ("18-35" if hr_jobpost.same(text) or hr_jobpost.NO_PREF.search(text) else None)
            if not a:
                return hr_jobpost.again(w, lang)
            d["age_range"] = a
            return self._advance(lang)
        if w == "jbenefits":
            b = hr_jobpost.benefits(text)
            if b is None and 0 < len(re.findall(r"[\w\u0B80-\u0BFF]+", text)) <= 6 and not ASKING.search(text):
                b = [re.sub(r"\s+", " ", text).strip(" .?!")[:60]]         # "Other": the vendor's own benefit, as said
            if b is None:
                return hr_jobpost.again(w, lang)
            d["benefits"] = b
            return self._advance(lang)
        if p.waiting == "jrole":
            said = tanglish_normalizer.from_tamil_script(text) if L.TAMIL_SCRIPT_RE.search(text or "") else text
            r = _normalize_job_role(said) or " ".join(
                w.title() for w in re.findall(r"[^\W\d_]+", said)
                if w.lower() not in JOB_STOP and not _NOT_ROLE_WORD.fullmatch(w))[:150]
            if not r:
                return _t(lang, "Please say the role, for example Cook.", "வேலையின் பெயரைச் சொல்லுங்கள்.", "Role peru sollunga, udharanam Cook.")
            d["jrole"] = r
        elif p.waiting == "jsalary":
            amount, kind = parse_salary(text)
            if amount is None:
                m = re.search(r"\b(\d{2,7})\b", text)
                amount = float(m.group(1)) if m else None
            if not amount:
                return _t(lang, "Please give the salary as a number, for example 15000 monthly.", "சம்பளத்தை எண்ணாகச் சொல்லுங்கள், உதாரணம் 15000 மாதம்.",
                          "Salary ah number ah sollunga, udharanam 15000 maasam.")
            d["amount"], d["kind"] = amount, kind or d.get("kind")
        elif p.waiting == "vacancies" and parse_salary(text)[1] and (parse_salary(text)[0] or 0) >= 100:
            d["amount"], d["kind"] = parse_salary(text)           # "20000 maasam" at "how many": the salary, said early
            d["ack"] = hr_jobpost.salary_ack(d, lang)
        elif p.waiting == "vacancies":
            n = people_count(text)
            if n is None and re.fullmatch(r"\W*(?:oru|ஒரு)\s*(?:" + _PEOPLE_WORD + r")?\W*(?:podhum|pothum|venum|போதும்|வேணும்)?\W*", text or "", re.I):
                n = 1                                # "oru aal podhum" / "ஒரு ஆள்": one person
            if not n or not 1 <= n <= 500:
                return _t(lang, "Please give the number of people, for example 2.", "எத்தனை பேர் என்று எண்ணாகச் சொல்லுங்கள்.",
                          "Evlo per nu number ah sollunga, udharanam 2.")
            d["vacancies"] = n
        elif p.waiting == "jtype":
            if re.search(r"part|pagudhi|paguthi|பகுதி", text, re.I):
                d["jtype"] = "part_time"
            elif re.search(r"full|muzhu|muzhu\s*neram|முழு", text, re.I):
                d["jtype"] = "full_time"
                if not d.get("start_time"):
                    d["start_time"], d["end_time"] = "09:00:00", "21:00:00"
            else:
                return _t(lang, "Please say full time or part time.", "முழு நேரம் அல்லது பகுதி நேரம் என்று சொல்லுங்கள்.",
                          "Full time illa part time nu sollunga.")
        elif p.waiting == "jcity":
            c = " ".join(w.title() for w in re.findall(r"[^\W\d_]+", text))[:100]
            if not c:
                return _t(lang, "Please say the city.", "ஊரின் பெயரைச் சொல்லுங்கள்.", "Ooru peru sollunga.")
            d["city"] = c
        return self._advance(lang)

    def is_new_command(self, text: str) -> bool:
        """While waiting for a time / salary / number: a different HR command starts over."""
        if not self.pending or self.pending.waiting == "confirm":
            return False
        if PHONE.search(text) and (ADD.search(text) or HIRE.search(text)) and self.pending.waiting != "phone":
            return True
        if CANDIDATE.search(text) and ADD.search(text):
            return True
        if LEAVE.search(text) and (len(text.split()) >= 2 and self.pending.action != "leave" or len(text.split()) >= 3):
            return True
        if (HIRE.search(text) or ADD.search(text)) and re.search(r"\b\d{1,2}\s+[^\W\d_]", text) and not PHONE.search(text):
            return True
        if re.fullmatch(r"\s*(\S+)\s*", text) and (INTERVIEW.fullmatch(text.strip()) or LAYOFF.fullmatch(text.strip())
                                                  or CANDIDATE.fullmatch(text.strip()) or RESULT.fullmatch(text.strip())):
            return True
        return any(rx.search(text) for rx in (INTERVIEW, SHORTLIST, REJECT, HIRE, LAYOFF)) and len(text.split()) >= 2 \
            or bool(JOB.search(text) and (CLOSE.search(text) or OPEN.search(text) or JOB_NEW.search(text))
                    and self.pending.action != "job_create")

    # "Manager வேண்டாம், Cook-ஆ மாற்று" / "manager vendaam cook ah maathu": the new job post's role is swapped
    _ROLE_SWAP = re.compile(
        r"(?:vendaam|vendam|venaam|venam|venda|வேண்டாம்|வேணாம்)\W+(?:(?:adhu|athu|அது|இல்ல|illa)\W+)?"
        r"(.+?)\s*-?\s*(?:ah|aa|a|ஆ|ஆக|ஆவே)?\s*"
        r"(?:maath\w*|maatt?ru\w*|maaththu\w*|podu\w*|vei\b|venum|வேணும்|வேண்டும்|மாற்று\S*|மாத்து\S*|போடு\S*|வை\S*)\W*$", re.I)

    # "Salary 25000 venam, 20000 podu" / "Openings 5 illa, 3 podu" / "salary ah 20000 ah maathu" / "3 per podhum"
    _NO_WORD = r"(?:venam|vendaam|vendam|venaam|venda|illa|ille|illai|no|not|வேண்டாம்|வேணாம்|இல்ல|இல்லை)"
    _SET_WORD = r"(?:podu\w*|vei\b|vaiyu\w*|maath\w*|maatt?ru\w*|venum|podhum|pothum|set|make|change|போடு\S*|வை\S*|மாத்து\S*|மாற்று\S*|வேணும்|போதும்)"
    _SALARY_W = r"(?:salary|salari|selary|sambalam|sampalam|சம்பளம்|சேலரி|pay)"
    _OPEN_W = r"(?<![a-z])(?:openings?|vacanc\w*|posts?|per|peru|aal|aalu|people|persons?|ஆள்|பேர்|ஓப்பனிங்\S*)(?![a-z])"

    def _job_number_fix(self, text: str, lang: str) -> str | None:
        p = self.pending
        if not p or p.action != "job_create" or p.data.get("jrole") is None:
            return None
        t = text or ""
        if p.waiting in hr_jobpost.STEPS and hr_jobpost.accepts(p.waiting, t):
            return None                              # "1 irundhaa podhum" at the experience is the experience
        nums = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", t)]
        if not nums or not re.search(self._NO_WORD + "|" + self._SET_WORD, t, re.I):
            return None
        new = nums[-1]                               # "X venam, Y podu": the last number is the one wanted
        if len(nums) == 1 and not re.search(self._SET_WORD + r"\W*$", t, re.I):
            return None                              # one number and no "podu / maathu": an answer, not a fix
        d = p.data
        if re.search(self._SALARY_W, t, re.I) or (new >= 1000 and not re.search(self._OPEN_W, t, re.I)):
            if not 500 <= new <= 1000000 or p.waiting == "jsalary" or d.get("amount") is None:
                return None                          # the salary being asked now is an answer, not a correction
            d["amount"] = new
            nxt = self._advance(lang)
            return _t(lang, f"Okay boss, salary changed to Rs.{_money(new)}.", f"சரி பாஸ், சம்பளத்தை ரூ.{_money(new)}-ஆ மாத்திட்டேன்.",
                      f"Sari boss, salary ah Rs.{_money(new)} nu maathitten.") + "\n" + nxt
        if re.search(self._OPEN_W, t, re.I) and 1 <= new <= 50 and p.waiting != "vacancies" and d.get("vacancies") is not None:
            d["vacancies"] = new
            nxt = self._advance(lang)
            return _t(lang, f"Okay boss, openings changed to {new}.", f"சரி பாஸ், ஆட்கள் எண்ணிக்கையை {new}-ஆ மாத்திட்டேன்.",
                      f"Sari boss, openings ah {new} nu maathitten.") + "\n" + nxt
        return None

    # a job-post field named in a correction: "salary 18000", "count 3 aakku", "role cook ah maathu", "illa weekly"
    _FIELD_W = {"amount": _SALARY_W, "vacancies": r"(?:count|openings?|vacanc\w*|ethana\s+per|எண்ணிக்கை)",
                "jrole": r"(?:role|rol|post|velai|ரோல்|வேலை)", "shift": r"(?:shift|ஷிஃப்ட்)",
                "experience": r"(?:experience|exp|anubava\w*|எக்ஸ்பீரியன்ஸ்|அனுபவ\S*)",
                "gender": r"(?:gender|ஜெண்டர்)", "age_range": r"(?:age|vayas\w*|vayadh\w*|ஏஜ்|வயசு|வயது)",
                "benefits": r"(?:benefits?|பெனிஃபிட்\S*)"}
    _FIX_VERB = r"(?:maath\w*|maatt?ru\w*|aakk?u\w*|aakki\w*|pannu\w*|vei\b|vaiyu\w*|podu\w*|change|make|set|மாத்து\S*|மாற்று\S*|ஆக்கு\S*|வை\S*|போடு\S*)"
    _STEP_FIELD = {"jrole": "jrole", "vacancies": "vacancies", "jkind": "kind", "jsalary": "amount", "jshift": "shift",
                   "jexp": "experience", "jgender": "gender", "jage": "age_range", "jbenefits": "benefits"}

    def _named_field(self, text: str) -> str | None:
        return next((f for f, rx in self._FIELD_W.items() if re.search(rf"(?<![\w\u0B80-\u0BFF]){rx}(?![a-z])", text or "", re.I)), None)

    def _job_field_read(self, rest: str, bare_count: bool = True, free_role: bool = False) -> tuple[str, object] | None:
        """Which job-post field a phrase gives, and its value - read by the same parsers every step uses.
        A field said by name wins ("experience 3 years", "age 18 to 35", "gender female podu"); otherwise the value
        itself tells ("female venum" = gender, "evening" = shift, "food and stay" = benefits)."""
        named = self._named_field(rest)
        amount, kind = parse_salary(rest)
        if amount is None:
            m = re.search(r"\b(\d{3,7})\b", rest.replace(",", ""))
            amount = float(m.group(1)) if m and int(m.group(1)) >= 500 else None
        count = people_count(rest)
        said = tanglish_normalizer.from_tamil_script(rest) if L.TAMIL_SCRIPT_RE.search(rest) else rest
        role = _normalize_job_role(said)
        if named == "experience":
            v = hr_jobpost.experience(re.sub(self._FIELD_W["experience"], " ", rest, flags=re.I)) or hr_jobpost.experience(rest)
            return ("experience", v) if v else None
        if named == "age_range" or (named is None and re.search(r"\b(1[4-9]|[2-6]\d)\s*(?:to|-|muthal|முதல்)\s*([2-7]\d)\s*(?:age|vayas\w*|years?\s+age)", rest, re.I)):
            v = hr_jobpost.age_range(re.sub(self._FIELD_W["age_range"], " ", rest, flags=re.I).strip())
            return ("age_range", v) if v else None
        if named == "gender":
            v = hr_jobpost.gender(rest)
            return ("gender", v) if v else None
        b = [name for name, rx in hr_jobpost.BENEFITS if re.search(rx, rest, re.I)]
        if named == "benefits" or (named is None and b):
            return ("benefits", b) if b else None
        if named == "amount" or (named is None and amount and amount >= 500):
            return ("amount", amount) if amount and amount >= 500 else None
        if named == "vacancies" or (named is None and count and re.search(_PEOPLE_WORD, rest, re.I)):
            return ("vacancies", count) if count and 1 <= count <= 50 else None
        if (named == "jrole" and (role or free_role)) or (named is None and role):
            r = role or " ".join(w.title() for w in re.findall(r"[^\W\d_]+", said)
                                 if w.lower() not in JOB_STOP and not _NOT_ROLE_WORD.fullmatch(w)
                                 and not re.fullmatch(self._FIX_VERB + "|" + self._FIELD_W["jrole"] + r"|ah|aa|a|ku", w, re.I))[:150]
            return ("jrole", r) if r else None
        for f, fn in (("kind", hr_jobpost.salary_kind), ("shift", hr_jobpost.shift), ("gender", hr_jobpost.gender),
                      ("experience", hr_jobpost.experience)):
            v = fn(rest)
            if v and (named is None or named == f) and not (f == "experience" and (v in ("Any", "Fresher / Any") or not re.search(
                    r"years?|yrs?|varush\w*|experience|exp\b|fresher|anubava\w*|இயர்|வருஷ|அனுபவ|ஃப்ரெஷர்", rest, re.I))):
                return f, v
        if bare_count and count and 1 <= count <= 50 and len(rest.split()) <= 3:
            return "vacancies", count                 # "illa moonu": a bare count word after a "no"
        return None

    def _store_other(self, field: str, value, lang: str) -> str:
        """Store a field said out of order and ask the pending question again (nothing else is touched)."""
        d = self.pending.data
        d[field] = value
        if field == "shift":
            d["start_time"] = d["end_time"] = None    # the timing belongs to the shift: asked again
        word = {"amount": f"salary Rs.{_money(value)}" if field == "amount" else "", "vacancies": f"{value} per",
                "jrole": f"role {value}", "kind": f"salary {value}", "shift": f"shift {value}",
                "experience": f"experience {value}", "gender": f"gender {value}", "age_range": f"age {value}",
                "benefits": ", ".join(value) if isinstance(value, list) else str(value)}[field]
        return _t(lang, f"Okay boss, noted {word}.", f"சரி பாஸ், {word} நோட் பண்ணிட்டேன்.",
                  f"Sari boss, {word} note pannitten.") + "\n" + self._advance(lang)

    def restates(self, text: str) -> str | None:
        """The job-post field the vendor repeats with the value already stored ("நான் கேட்டதே வெயிட்டர்", "waiter nu
        sonnen" while the count is asked) - or None. Upset or not, it is a reminder, never a new topic."""
        p = self.pending
        if not p or p.action != "job_create" or p.waiting not in hr_jobpost.STEPS:
            return None
        t = re.sub(r"[?!.,]", " ", text or "")
        said = tanglish_normalizer.from_tamil_script(t) if L.TAMIL_SCRIPT_RE.search(t) else t
        role, stored = _normalize_job_role(said), p.data.get("jrole")
        if role and stored and role.lower() == str(stored).lower() and self._STEP_FIELD.get(p.waiting) != "jrole":
            return "jrole"
        return None

    def holds(self, text: str) -> bool:
        """The sentence belongs to the open job post: an answer, a field said out of order, the role repeated, or a
        complaint about it ("enna job nu kekka varala", "puriyala") - never a reason to drop the post."""
        p = self.pending
        if not p or p.action != "job_create" or p.waiting not in hr_jobpost.STEPS:
            return False
        h = hr_jobpost.heard(text or "")
        if re.search(r"\b(?:attendance|leave|layoff|interview|applicant\w*|resume|shortlist|reject|sales|bill\w*|offer|poster|video)\b|"
                     r"அட்டென்டன்ஸ்|லீவ்|ஆஃபர்|போஸ்டர்", h, re.I):
            return False                             # another topic, said by name
        return bool(self.restates(text) or self.answers_step(text) or self._job_field_read(h, bare_count=False)
                    or self._UPSET.search(h) or JOB.search(h) or len(re.findall(r"[\w\u0B80-\u0BFF]+", text or "")) <= 2)

    def answers_step(self, text: str) -> bool:
        """The sentence gives a value for the job-post step being asked (or names a job-post field to change) -
        so a question mark or a "?" word from speech-to-text ("Or twenty thousand dollar?") is not a new topic."""
        p = self.pending
        if not p or p.action != "job_create" or p.waiting not in hr_jobpost.STEPS:
            return False
        w, t = p.waiting, hr_jobpost.heard(text or "")
        if hr_jobpost.accepts(w, t) or (self._named_field(t) and self._job_field_read(t, bare_count=False)):
            return True
        if w == "jsalary":
            return bool(parse_salary(t)[0])
        if w == "vacancies":
            return bool(people_count(t))
        if w == "jrole":
            return bool(_normalize_job_role(tanglish_normalizer.from_tamil_script(t) if L.TAMIL_SCRIPT_RE.search(t) else t))
        return False

    def _job_field_fix(self, text: str, lang: str) -> str | None:
        """A correction inside a job post, for any field, at any step - never a cancel:
        "illa salary 18000", "illa weekly", "illa moonu per", "ரெண்டு இல்ல மூணு பேர்", "count 3 aakku", "role cook ah maathu".
        A field named with a change word, or a "no" followed by a new value. The current step's own answer
        ("இல்ல 10 to 8 வை" at the timing) is left to that step."""
        p = self.pending
        if not p or p.action != "job_create" or p.waiting not in hr_jobpost.STEPS or p.data.get("jrole") is None:
            return None
        t = (text or "").strip()
        no = rf"(?<![\w\u0B80-\u0BFF]){self._NO_WORD}(?![\w\u0B80-\u0BFF])|இல்ல\S*|வேண்டாம்|வேணாம்"
        parts = re.split(no, t, flags=re.I)
        said_no = len(parts) > 1
        rest = parts[-1].strip(" ,.!?-") if said_no else t
        named = any(re.search(rf"(?<![\w\u0B80-\u0BFF]){rx}", t, re.I) for rx in self._FIELD_W.values())
        if not rest or not (said_no or (named and re.search(self._FIX_VERB, t, re.I))):
            return None
        if said_no and p.waiting == "jbenefits":
            return None                              # "no food" / "illa" at the benefits is an answer
        if hr_jobpost.accepts(p.waiting, rest) and p.waiting not in ("jtiming", "jage") and not named:
            return self._reply_job_create(rest, lang)  # "illa weekly" at the salary-type question: just the answer
        got = self._job_field_read(rest, free_role=bool(re.search(self._FIX_VERB, t, re.I)))
        if not got:
            return None
        field, value = got
        if self._STEP_FIELD.get(p.waiting) == field:
            return self._reply_job_create(rest, lang)
        d = p.data
        d[field] = value
        if field == "shift":
            d["start_time"] = d["end_time"] = None    # the timing belongs to the shift: asked again
        if field == "amount":
            d["kind"] = parse_salary(rest)[1] or d.get("kind")
        label = {"amount": f"salary Rs.{_money(value)}" if field == "amount" else "", "vacancies": f"openings {value}",
                 "jrole": f"role {value}", "kind": f"salary {value}", "shift": f"shift {value}",
                 "experience": f"experience {value}", "gender": f"gender {value}", "age_range": f"age {value}",
                 "benefits": ", ".join(value) if isinstance(value, list) else str(value)}[field]
        return _t(lang, f"Okay boss, changed the {label}.", f"சரி பாஸ், {label} -ஆ மாத்திட்டேன்.",
                  f"Sari boss, {label} nu maathitten.") + "\n" + self._advance(lang)

    def _job_role_swap(self, text: str, lang: str) -> str | None:
        p = self.pending
        if not p or p.action != "job_create" or p.data.get("jrole") is None:
            return None
        m = self._ROLE_SWAP.search(text or "")
        if not m:
            return None
        said = tanglish_normalizer.from_tamil_script(m.group(1)) if L.TAMIL_SCRIPT_RE.search(m.group(1)) else m.group(1)
        role = _normalize_job_role(said) or " ".join(
            w.title() for w in re.findall(r"[^\W\d_]+", said) if w.lower() not in JOB_STOP)[:150]
        if not role:
            return None
        p.data["jrole"] = role                       # only the role changes; every other answer stays
        nxt = self._advance(lang)
        return _t(lang, f"Okay boss, changed the role to {role}.", f"சரி பாஸ், ரோலை {role}-ஆ மாத்திட்டேன்.",
                  f"Sari boss, role ah {role} nu maathitten.") + "\n" + nxt

    def reply(self, text: str, lang: str) -> str:
        p = self.pending
        if p is None:
            return ""
        if HELP_Q.search(text) and len(text.split()) <= 12:
            # "vera ennalam kekalam, nee ennalam pannuva" while a number was awaited: drop the step, show what HR can do
            self.pending = None
            import qa_handlers as H                         # lazy: only for this answer
            return H.help_text(lang, "hr") + "\n\n" + self.help_text(lang)
        if p.waiting == "choose":
            return self._reply_add_choice(text, lang)
        if self.is_correction(text):
            fixed = self._apply_correction(text, lang)
            if fixed:
                return fixed
        fixed = self._job_number_fix(text, lang) or self._job_role_swap(text, lang) or self._job_field_fix(text, lang)
        if fixed:
            return fixed
        if self.restates(text) and not people_count(text) and not parse_salary(text)[0]:
            role = p.data["jrole"]
            return _t(lang, f"Yes boss, {role} is noted.", f"ஆமா பாஸ், {role} தான் நோட் பண்ணிருக்கேன்.",
                      f"Aamaa boss, {role} dhaan note pannirukken.") + "\n" + self._advance(lang)
        if self.is_new_command(text):
            self.pending = None
            return self.start(text, lang) or _t(lang, "Okay, I stopped the earlier change.", "சரி, முந்தைய மாற்றத்தை நிறுத்தினேன்.",
                                                  "Sari, munnadi sonna change ah niruthitten.")
        p.data["tries"] = p.data.get("tries", 0) + 1
        if p.data["tries"] > 4 and p.action != "job_create":   # a job post keeps its answers: it asks simply instead                    # four answers that did not fit: drop it rather than loop
            self.pending = None
            return _t(lang, "I could not follow that, so nothing was changed. Please say the whole command again.",
                      "புரியவில்லை, அதனால் எதுவும் மாற்றப்படவில்லை. முழு கட்டளையை மீண்டும் சொல்லுங்கள்.",
                      "Puriyala, adhanaala edhuvum maaththala. Full ah marubadi sollunga.")
        if p.waiting in ("pick_many", "when_many", "cpick", "cphone") and (
                L.NO_RE.match(text) or re.fullmatch(r"\s*(skip|vittu\w*|vidu|venaa?m\s*\w*|vendaa?m\s*\w*|illa|leave)\s*", text, re.I)):
            d = p.data                              # one person of several: drop only that person
            gone = d["queue"].pop(d["i"])["name"]
            if not d["queue"]:
                self.pending = None
                return _t(lang, "Okay, nothing was changed.", "சரி பாஸ், எதுவும் மாத்தல.", "Sari, edhuvum maaththala.")
            nxt = self._advance_many(lang) if p.action == "interview_many" else self._advance_cmany(lang)
            return _t(lang, f"Okay, leaving out {gone}.", f"சரி, {gone} தவிர்க்கப்பட்டார்.", f"Sari, {gone} ah vittudren.") + "\n" + nxt
        if L.NO_RE.match(text) and p.waiting != "reason" \
                and not (p.waiting in ("jbenefits", "jexp", "jtiming") and hr_jobpost.accepts(p.waiting, hr_jobpost.heard(text))):   # "illa" = no benefits
            self.pending = None
            return _t(lang, "Okay, nothing was changed.", "சரி பாஸ், எதுவும் மாத்தல.", "Sari, edhuvum maaththala.")
        if p.waiting in ("jrole", "jsalary", "vacancies", "jtype", "jcity") or p.waiting in hr_jobpost.STEPS:
            if p.action == "job_create" and p.waiting in hr_jobpost.STEPS:
                text = hr_jobpost.heard(text)        # "தவுசண்ட் ருபீஸ்" -> also "1000 rupees": the parsers read both
            return self._reply_job_create(text, lang)
        if p.waiting in ("pick_many", "when_many"):
            return self._reply_many(text, lang)
        if p.waiting in ("cpick", "cphone"):
            return self._reply_cmany(text, lang)
        if p.waiting == "confirm":
            if L.YES_RE.match(text):
                return self._execute(lang)
            said = step_interpreter.confirm("Make this staff change? (Yes / No)", text)
            if said is True:
                return self._execute(lang)
            if said is False:
                self.pending = None
                return _t(lang, "Okay, nothing was changed.", "சரி பாஸ், எதுவும் மாத்தல.", "Sari, edhuvum maaththala.")
            return _t(lang, "Please answer Yes or No.", "ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", "Yes illa No nu sollunga.")
        if p.waiting == "pick":
            from media_bridge import pick_option
            m = re.search(r"\b(\d{1,2})\b", text)
            idx = (int(m.group(1)) - 1) if m else pick_option(text, len(p.options))
            pick = None
            if idx is not None and 0 <= idx < len(p.options):
                pick = p.options[idx]
            else:
                said = _norm(text)
                hits = [r for r in p.options if _norm(r.get("job_role") or r.get("role") or "") and _norm(r.get("job_role") or r.get("role") or "") in said]
                if not hits:                       # "cok", "manger", "waitr"
                    hits = [r for r in p.options if any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.75
                                                        for w in said.split() for x in _norm(r.get("job_role") or r.get("role") or "").split())]
                pick = hits[0] if len({(r.get("job_role") or r.get("role") or "").lower() for r in hits}) == 1 else None
            if not pick:
                if parse_date(text) or parse_time(text):          # "naalaiku 11 am" before the job was picked: kept for later
                    p.data["date"], p.data["time"] = parse_date(text) or p.data.get("date"), parse_time(text) or p.data.get("time")
                elif p.action == "leave" and "reason" not in p.data and not re.search(r"\d", text) and len(text.split()) <= 8:
                    p.data["reason"], p.data["reason_asked"] = text.strip()[:100], True   # "udambu sari illa": the reason
                    return _t(lang, f"Noted the reason ({text.strip()}). Now, which person? Reply with the number.",
                              f"காரணம் குறிச்சுக்கிட்டேன் ({text.strip()}). இப்போ யாருக்கு? எண்ணைச் சொல்லுங்க.",
                              f"Reason note pannitten ({text.strip()}). Ippo yaarukku? Number sollunga.") + "\n" + self._options_text(p.options)
                return _t(lang, "Please reply with the number from the list.", "பட்டியலில் உள்ள எண்ணைச் சொல்லுங்கள்.",
                          "List la irukura number ah sollunga.") + "\n" + self._options_text(p.options)
            key = "app" if "selection_status" in pick else "staff" if "staff_type" in pick else "job"
            p.data[key] = pick
            return self._advance(lang)
        if p.waiting == "when":
            d, tm = parse_date(text) or p.data.get("date"), parse_time(text) or bare_hour(text) or p.data.get("time")
            p.data.update(date=d, time=tm)
            return self._advance(lang)
        if p.waiting == "salary":
            amount, kind = parse_salary(text)
            if amount is None and re.search(r"\b(same|adhe|athe|ok|sari|job\s*post)\b", text, re.I):
                amount, kind = self._job_salary(p.data["app"])
            p.data["amount"] = amount or p.data.get("amount")
            p.data["kind"] = kind or p.data.get("kind")
            if p.action == "hire" and not p.data.get("join"):
                p.data["join"] = parse_date(text)          # "10000 maasam naalaiku": the joining day in the same answer
            return self._advance(lang)
        if p.waiting == "kind":
            p.data["kind"] = next((k for k, rx in SALARY_TYPES if re.search(rx, text, re.I)), None)
            return self._advance(lang)
        if p.waiting == "join":
            p.data["join"] = parse_date(text)
            return self._advance(lang)
        if p.waiting == "role":
            p.data["role"] = re.sub(r"\s+", " ", re.sub(r"[^\w\s஀-௿]", " ", text)).strip().title()[:150] or None
            return self._advance(lang)
        if p.waiting == "ename":
            if L.YES_RE.match(text):
                return _t(lang, "Please say the new name.", "புதிய பெயரைச் சொல்லுங்கள்.", "Pudhu peru enna nu sollunga.")
            n = " ".join(w.title() for w in re.findall(r"[^\W\d_]+", text) if not F_NAME.match(w) and not _CMD_WORD.match(w))[:100]
            if not n:
                return _t(lang, "Please say the new name.", "புதிய பெயரைச் சொல்லுங்கள்.", "Pudhu peru sollunga.")
            p.data["new"] = n
            return self._advance(lang)
        if p.waiting == "phone":
            m = PHONE.search(text)
            if not m:
                return _t(lang, "Please give a 10-digit mobile number.", "10 இலக்க mobile number சொல்லுங்கள்.",
                          "10 digit mobile number sollunga.")
            p.data["phone"] = m.group(1)
            return self._advance(lang)
        if p.waiting == "who_leave":               # "leave" -> "Arun"
            keep = {k: v for k, v in p.data.items() if k in ("date", "reason", "reason_asked")}
            if not _name_in(text, [x["name"] for x in self._staff()]):
                return _t(lang, "Please say a name from your staff list.", "ஊழியர் பட்டியலில் உள்ள பெயரைச் சொல்லுங்கள்.",
                          "Staff list la irukkura peru sollunga.")
            return self._start_leave(text, lang, keep)
        if p.waiting == "ldate":
            d = parse_date(text) or (_today() if TODAY.search(text) else None)
            if not d:
                return _t(lang, "Please say the day, for example today, tomorrow or 25 Dec.", "நாளைச் சொல்லுங்கள், உதாரணம் இன்று, நாளை.",
                          "Naal sollunga, udharanam inniku, naalaiku, illa 25 Dec.")
            p.data["date"] = d
            return self._advance(lang)
        if p.waiting == "who_staff":               # "layoff" -> "Raashid"
            staff = self._staff()
            names = _name_in(text, [x["name"] for x in staff])
            self.pending = None
            if not names:
                n = " ".join(w.title() for w in re.sub(r"[^\w\s஀-௿]|\d|_", " ", text).split()
                             if not _NOT_NAME.match(w))[:100]
                if not n:                               # "ippo namma": no name in it - ask again, never "Ippo Namma"
                    self.pending = p          # still waiting for the name
                    return _t(lang, "Please say the name of the staff member.", "ஊழியரின் பெயரைச் சொல்லுங்கள்.",
                              "Staff peru sollunga.")
                known = ", ".join(dict.fromkeys(x["name"] for x in staff if x["staff_type"] == "ziddu")) or "-"
                return _t(lang, f"{n} is not in your staff. Staff hired through Ziddu: {known}.",
                          f"{n} உங்கள் ஊழியர்களில் இல்லை. Ziddu மூலம் எடுத்தவர்கள்: {known}.",
                          f"{n} unga staff la illa. Ziddu moolama hire aanavanga: {known}.")
            return self._start_layoff(f"{text} layoff", lang)
        if p.waiting == "who":                     # "interview" -> "Mani" / "maidheen, mani and suhil"
            apps = self._applicants()
            names = _name_in(text, [a["name"] for a in apps])
            if names or has_list(text):
                self.pending = None
                return self._start_applicant("interview", f"{text} interview {p.data['text']}", lang)
            n = re.sub(r"\s+", " ", re.sub(r"[^\w\s஀-௿]|\d|_", " ", text)).strip()
            n = re.sub(r"\b(peru|per|name|is|avanga|avar|ku+|ukku)\b", " ", n, flags=re.I).strip()
            if not n:
                return _t(lang, "Please say the candidate's name.", "பெயரைச் சொல்லுங்கள்.", "Candidate peru sollunga.")
            self.pending = None
            n = " ".join(w.title() for w in n.split())[:100]
            return _t(lang, f"{n} is not in your candidates. Say \"candidate\" to add them first, then set the interview.",
                      f"{n} உங்கள் விண்ணப்பதாரர்களில் இல்லை. முதலில் \"candidate\" என்று சொல்லி சேருங்கள், பிறகு நேர்காணல்.",
                      f"{n} unga candidates la illa. Mudhalla \"candidate\" nu sollunga, add panniduven. Apram interview set pannalaam.")
        if p.waiting == "name" and p.action == "candidate" and has_list(text):
            names = split_names(text)
            if len(names) >= 2:
                jobs = [p.data["job"]] if p.data.get("job") else p.data.get("jobs") or [j for j in self._jobs() if j["is_jobavailable"]]
                return self._start_cmany(names, jobs, lang)
        if p.waiting == "name":
            n = re.sub(r"\s+", " ", re.sub(r"[^\w\s஀-௿]|\d|_", " ", text)).strip()
            n = re.sub(r"\b(peru|per|name|is|avanga|avar)\b", " ", n, flags=re.I).strip()
            p.data["name"] = " ".join(w.title() for w in n.split())[:100] or None
            return self._advance(lang)
        if p.waiting == "reason":
            p.data["reason"] = None if re.fullmatch(r"\s*(no|illa|skip|vendaam|-|none)\s*", text, re.I) else text.strip()[:1000]
            p.data["reason_asked"] = True
            return self._advance(lang)
        return ""

    @staticmethod
    def _job_salary(app: dict) -> tuple[float | None, str | None]:
        s = str(app.get("salary") or "")
        m = re.fullmatch(r"\s*(\d[\d,]*(?:\.\d+)?)\s*", s)
        kind = (app.get("salary_type") or "").lower() or None
        return (float(m.group(1).replace(",", "")) if m else None), (kind if kind in ("daily", "weekly", "monthly") else None)

    # ------------------------------------------------------------ ask what is missing, then confirm
    def _advance(self, lang: str) -> str:
        p, d = self.pending, self.pending.data
        d["tries"] = 0                              # a step forward: the "could not follow" count starts again
        if p.action == "leave":
            ask = self._advance_leave(lang)
            if ask or not self.pending:
                return ask
            p.waiting = "confirm"
            return self._summary(lang)
        if p.action == "job_create":
            ask = self._advance_job_create(lang)
            if ask:
                return ask
            p.waiting = "confirm"
            return self._summary(lang)
        if p.action == "interview":
            ask = self._ask_when(d["app"]["name"], lang)
            if ask:
                return ask
        if p.action == "hire":
            app = d["app"]
            if app["selection_status"] == "hired":
                self.pending = None
                return _t(lang, f"{app['name']} is already hired for {app['job_role']}.", f"{app['name']} ஏற்கனவே {app['job_role']} பணிக்கு எடுக்கப்பட்டார்.",
                          f"{app['name']} already {app['job_role']} ku hire aagittaanga.")
            if "direct" not in d:
                d["direct"] = bool(DIRECT.search(d["text"]))
            if not d["direct"]:                    # first the interview, then the job
                at = app.get("interview_at")
                if app["selection_status"] != "interview" or not at:
                    self.pending = None
                    return _t(lang, f"{app['name']} has not had an interview yet. Set the interview first (\"interview\"). "
                                    f"To hire without one, say \"hire {app['name']} without interview\".",
                              f"{app['name']} க்கு இன்னும் நேர்காணல் நடக்கவில்லை. முதலில் நேர்காணல் வையுங்கள். "
                              f"நேர்காணல் இல்லாமல் எடுக்க \"{app['name']} ah interview illaama hire pannu\" என்று சொல்லுங்கள்.",
                              f"{app['name']} ku innum interview nadakkala. Mudhalla interview vaiyunga (\"interview\" nu sollunga). "
                              f"Interview illaama edukkanumna \"{app['name']} ah interview illaama hire pannu\" nu sollunga.")
                if at > dt.datetime.now():
                    self.pending = None
                    w = at.strftime("%d %b %Y, %I:%M %p")
                    return _t(lang, f"{app['name']}'s interview is on {w}. You can select them after the interview.",
                              f"{app['name']} நேர்காணல் {w}. நேர்காணல் முடிந்ததும் தேர்வு செய்யலாம்.",
                              f"{app['name']} ku interview {w} la irukku. Interview mudinjadhum select pannalaam.")
            if "amount" not in d:
                d["amount"], d["kind"] = parse_salary(d["text"])
                d["join"] = parse_date(d["text"])
            if not d.get("amount"):
                p.waiting = "salary"
                js = self._job_salary(app)[0]
                hint = _t(lang, f" (job post: Rs.{_money(js)} - say \"same\" to use it)", f" (வேலைப் பதிவு: ரூ.{_money(js)} - அதையே என்றால் \"same\")",
                          f" (job post la Rs.{_money(js)} - adhe na \"same\" nu sollunga)") if js else ""
                return _t(lang, f"What salary for {app['name']}?", f"{app['name']} க்கு சம்பளம் எவ்வளவு?", f"{app['name']} ku salary evlo?") + hint
            if not d.get("kind"):
                p.waiting = "kind"
                return _t(lang, "Is that per month, per week or per day?", "அது மாதத்துக்கா, வாரத்துக்கா, நாளுக்கா?", "Adhu maasam ku ah, vaaram ku ah, naal ku ah?")
            if not d.get("join"):
                p.waiting = "join"
                return _t(lang, f"When will {app['name']} join? (for example \"tomorrow\" or \"1 Jan\")", f"{app['name']} எப்போது சேருவார்?",
                          f"{app['name']} eppo join pannuvaanga? (udharanam: \"naalaiku\", \"1 Jan\")")
        if p.action == "add":
            if not d.get("role"):
                p.waiting = "role"
                return _t(lang, f"Found {d['emp']['name']} on Ziddu. What is their role (cook, waiter ...)?",
                          f"Ziddu-வில் {d['emp']['name']} உள்ளார். அவர் பணி என்ன?", f"Ziddu la {d['emp']['name']} irukkaanga. Avanga role enna (cook, waiter ...)?")
            if not d.get("amount"):
                p.waiting = "salary"
                return _t(lang, f"What salary for {d['emp']['name']}?", f"{d['emp']['name']} க்கு சம்பளம் எவ்வளவு?", f"{d['emp']['name']} ku salary evlo?")
            if not d.get("kind"):
                p.waiting = "kind"
                return _t(lang, "Is that per month, per week or per day?", "அது மாதத்துக்கா, வாரத்துக்கா, நாளுக்கா?", "Adhu maasam ku ah, vaaram ku ah, naal ku ah?")
        if p.action in ("edit_name", "edit_phone") and not self._own_only(d["emp_id"]):
            self.pending = None
            return _t(lang, f"{d['old']} is also with other shops on Ziddu, so their profile can only be changed by them in the app.",
                      f"{d['old']} மற்ற கடைகளிலும் உள்ளார்; அவர்களே app-ல் மாற்ற வேண்டும்.",
                      f"{d['old']} matha kadaigalilum Ziddu la irukkaanga. Adhanaala avanga profile ah avangale app la maathanum.")
        if p.action == "edit_name" and not d.get("new"):
            p.waiting = "ename"
            return _t(lang, f"What is the correct name for {d['old']}?", f"{d['old']} சரியான பெயர் என்ன?", f"{d['old']} oda sariyaana peru enna?")
        if p.action == "edit_phone":
            if not d.get("phone"):
                p.waiting = "phone"
                return _t(lang, f"What is {d['old']}'s correct mobile number?", f"{d['old']} சரியான mobile number என்ன?",
                          f"{d['old']} oda sariyaana mobile number enna?")
            if self._rows("SELECT id FROM users WHERE phone_number = %s AND user_type = 'employee'", (d["phone"],)):
                self.pending = None
                return _t(lang, f"{d['phone']} already belongs to another Ziddu user.", f"{d['phone']} வேறொரு Ziddu பயனருடையது.",
                          f"{d['phone']} vera oru Ziddu user oda number. Maaththa mudiyaadhu.")
        if p.action == "edit_role":
            if not d.get("job"):
                opts = [j for j in d["jobs"] if j["id"] != d["app"]["hiring_post_id"]]
                if not opts:
                    self.pending = None
                    return self._no_open_jobs(lang)
                p.waiting, p.options = "pick", opts
                return _t(lang, f"{d['old']} ({d['app']['job_role']}): change to which job?", f"{d['old']} ({d['app']['job_role']}): எந்த வேலைக்கு மாற்ற?",
                          f"{d['old']} ({d['app']['job_role']}) ah endha job ku maathanum?") + "\n" + self._options_text(opts)
            if self._rows("SELECT id FROM applicants WHERE hiring_post_id = %s AND employee_id = %s", (d["job"]["id"], d["emp_id"])):
                self.pending = None
                return _t(lang, f"{d['old']} has already applied for {d['job']['job_role']}.", f"{d['old']} ஏற்கனவே {d['job']['job_role']} விண்ணப்பம்.",
                          f"{d['old']} already {d['job']['job_role']} job ku apply pannirukkaanga.")
        if p.action == "candidate":
            if not d.get("name") and not d.get("phone"):
                p.waiting = "name"
                return _t(lang, "What is the candidate's name?", "விண்ணப்பதாரரின் பெயர் என்ன?", "Candidate-oda peyar enna?")
            if not d.get("job"):
                p.waiting, p.options = "pick", d["jobs"]
                who = d.get("name") or _t(lang, "the candidate", "விண்ணப்பதாரர்", "candidate")
                return _t(lang, f"For which job (role) is {who}?", f"{who} எந்த வேலைக்கு?", f"{who} endha job (role) ku?") \
                    + "\n" + self._options_text(p.options)
            if not d.get("phone"):
                p.waiting = "phone"
                return _t(lang, "What is the candidate's mobile number?", "விண்ணப்பதாரரின் mobile number என்ன?", "Candidate oda mobile number enna?")
            if "emp" not in d:
                emp = self._rows("SELECT id, name FROM employees WHERE phone_number = %s LIMIT 1", (d["phone"],))
                d["emp"] = emp[0] if emp else None
                if d["emp"]:
                    d["name"] = d["emp"]["name"]
            if d["emp"] and d.get("interview"):
                app = [a for a in self._applicants() if a["employee_id"] == d["emp"]["id"] and a["hiring_post_id"] == d["job"]["id"]]
                if app:                            # already applied for this job: just set the interview
                    p.action, d["app"] = "interview", app[0]
                    return self._advance(lang)
            if d["emp"] and self._rows("SELECT id FROM applicants WHERE hiring_post_id = %s AND employee_id = %s",
                                       (d["job"]["id"], d["emp"]["id"])):
                self.pending = None
                return _t(lang, f"{d['emp']['name']} ({d['phone']}) has already applied for {d['job']['job_role']}.",
                          f"{d['emp']['name']} ({d['phone']}) ஏற்கனவே {d['job']['job_role']} வேலைக்கு விண்ணப்பித்துள்ளார்.",
                          f"{d['emp']['name']} ({d['phone']}) already {d['job']['job_role']} job ku apply pannirukkaanga.")
            if not d.get("name"):
                p.waiting = "name"
                return _t(lang, "What is the candidate's name?", "விண்ணப்பதாரரின் பெயர் என்ன?", "Candidate-oda peyar enna?")
            if d.get("interview"):
                ask = self._ask_when(d["name"], lang)
                if ask:
                    return ask
        if p.action == "layoff":
            s = d["staff"]
            if s["staff_type"] != "ziddu" or not s["progress_id"]:
                self.pending = None
                return _t(lang, f"{s['name']} is your own staff. Own staff are removed in the Ziddu app; I can lay off only staff hired through Ziddu.",
                          f"{s['name']} உங்கள் சொந்த ஊழியர். அவர்களை Ziddu app-ல் நீக்குங்கள்; Ziddu மூலம் எடுத்தவர்களை மட்டுமே நான் நீக்க முடியும்.",
                          f"{s['name']} unga own staff. Own staff ah Ziddu app la dhaan remove pannanum. Ziddu moolama hire aanavangala mattum dhaan naan layoff panna mudiyum.")
            if s["laid_off"]:
                self.pending = None
                return _t(lang, f"{s['name']} ({s['role']}) is already laid off.", f"{s['name']} ({s['role']}) ஏற்கனவே நீக்கப்பட்டார்.",
                          f"{s['name']} ({s['role']}) already layoff aagittaanga.")
            if not d.get("reason_asked"):
                m = re.search(r"\b(?:reason|kaaranam|because|yen\s*na)\b[:\s-]*(.+)", d["text"], re.I)
                if m:
                    d["reason"], d["reason_asked"] = m.group(1).strip()[:1000], True
                else:
                    p.waiting = "reason"
                    return _t(lang, f"Why is {s['name']} being laid off? (or say \"skip\")", f"{s['name']} ஏன் நீக்கப்படுகிறார்? (இல்லையெனில் \"skip\")",
                              f"{s['name']} ah yen layoff pannureenga? (venaam na \"skip\" nu sollunga)")
        p.waiting = "confirm"
        return self._summary(lang) + "\n" + _t(lang, "Shall I proceed? (Yes / No)", "தொடரலாமா? (ஆம் / இல்லை)", "Pannava? (Yes / No)")

    def _summary(self, lang: str) -> str:
        p, d = self.pending, self.pending.data
        kinds = {"monthly": ("per month", "மாதத்துக்கு", "maasam ku"), "weekly": ("per week", "வாரத்துக்கு", "vaaram ku"),
                 "daily": ("per day", "நாளுக்கு", "naal ku")}
        li = {EN: 0, TA: 1, TG: 2}[lang]
        if p.action in ("shortlist", "reject"):
            a = d["app"]
            word = {"shortlist": ("shortlist", "தேர்வுப் பட்டியலில் சேர்", "shortlist"), "reject": ("reject", "நிராகரி", "reject")}[p.action][li]
            return _t(lang, f"Please confirm: {word} {a['name']} for {a['job_role']}.", f"உறுதி செய்யுங்கள்: {a['name']} ({a['job_role']}) - {word}.",
                      f"Confirm pannunga: {a['name']} ({a['job_role']}) ah {word} pannanum.")
        if p.action == "interview":
            a, when = d["app"], dt.datetime.combine(d["date"], dt.time(*d["time"]))
            w = when.strftime("%d %b %Y, %I:%M %p")
            return _t(lang, f"Please confirm: interview with {a['name']} ({a['job_role']}) on {w}.",
                      f"உறுதி செய்யுங்கள்: {a['name']} ({a['job_role']}) நேர்காணல் {w}.", f"Confirm pannunga: {a['name']} ({a['job_role']}) ku interview {w}.")
        if p.action == "hire":
            a = d["app"]
            pay = f"Rs.{_money(d['amount'])} {kinds[d['kind']][li]}"
            warn = _t(lang, "\n⚠️ Without an interview.", "\n⚠️ நேர்காணல் இல்லாமல்.", "\n⚠️ Interview illaama.") \
                if d.get("direct") and a["selection_status"] != "interview" else ""
            return _t(lang, f"Please confirm: hire {a['name']} as {a['job_role']} - {pay} - joining {d['join']:%d %b %Y}. They will be added to your staff.",
                      f"உறுதி செய்யுங்கள்: {a['name']} - {a['job_role']} - {pay} - சேரும் நாள் {d['join']:%d %b %Y}. ஊழியர் பட்டியலில் சேர்க்கப்படுவார்.",
                      f"Confirm pannunga: {a['name']} ah {a['job_role']} ah hire pannanum - {pay} - join {d['join']:%d %b %Y}. Staff list la add aaguvaanga.") + warn
        if p.action == "add":
            pay = f"Rs.{_money(d['amount'])} {kinds[d['kind']][li]}"
            return _t(lang, f"Please confirm: add {d['emp']['name']} ({d['phone']}) as own staff - {d['role']} - {pay}.",
                      f"உறுதி செய்யுங்கள்: {d['emp']['name']} ({d['phone']}) - சொந்த ஊழியர் - {d['role']} - {pay}.",
                      f"Confirm pannunga: {d['emp']['name']} ({d['phone']}) ah own staff ah add pannanum - {d['role']} - {pay}.")
        if p.action == "edit_name":
            return _t(lang, f"Please confirm: change the name {d['old']} to {d['new']}.", f"உறுதி செய்யுங்கள்: {d['old']} பெயரை {d['new']} என மாற்று.",
                      f"Confirm pannunga: {d['old']} peru ah {d['new']} nu maathanum.")
        if p.action == "edit_phone":
            return _t(lang, f"Please confirm: change {d['old']}'s mobile number to {d['phone']}.",
                      f"உறுதி செய்யுங்கள்: {d['old']} எண்ணை {d['phone']} என மாற்று.", f"Confirm pannunga: {d['old']} number ah {d['phone']} nu maathanum.")
        if p.action == "edit_role":
            return _t(lang, f"Please confirm: move {d['old']} from {d['app']['job_role']} to {d['job']['job_role']}.",
                      f"உறுதி செய்யுங்கள்: {d['old']} - {d['app']['job_role']} இலிருந்து {d['job']['job_role']}.",
                      f"Confirm pannunga: {d['old']} ah {d['app']['job_role']} la irundhu {d['job']['job_role']} job ku maathanum.")
        if p.action == "candidate" and d.get("interview"):
            j, who = d["job"], f"{d['name']} ({d['phone']})"
            w = dt.datetime.combine(d["date"], dt.time(*d["time"])).strftime("%d %b %Y, %I:%M %p")
            new = not d["emp"]
            return _t(lang, f"Please confirm: add {who} as a candidate for {j['job_role']} and set the interview on {w}."
                            + (" A new Ziddu employee account will be created (test copy)." if new else ""),
                      f"உறுதி செய்யுங்கள்: {who} - {j['job_role']} விண்ணப்பதாரர், நேர்காணல் {w}." + (" புதிய Ziddu கணக்கு உருவாகும் (test copy)." if new else ""),
                      f"Confirm pannunga: {who} ah {j['job_role']} job ku candidate ah add panni, interview {w} set pannanum."
                      + (" Pudhu Ziddu employee account create aagum (test copy)." if new else ""))
        if p.action == "candidate":
            j, who = d["job"], f"{d['name']} ({d['phone']})"
            if d["emp"]:
                return _t(lang, f"Please confirm: add {who}, already on Ziddu, as a candidate for {j['job_role']}.",
                          f"உறுதி செய்யுங்கள்: Ziddu-வில் உள்ள {who} - {j['job_role']} விண்ணப்பதாரராகச் சேர்.",
                          f"Confirm pannunga: Ziddu la already irukkura {who} ah {j['job_role']} job ku candidate ah add pannanum.")
            return _t(lang, f"Please confirm: new candidate {who} for {j['job_role']}. A new Ziddu employee account will be created (test copy).",
                      f"உறுதி செய்யுங்கள்: புதிய விண்ணப்பதாரர் {who} - {j['job_role']}. புதிய Ziddu கணக்கு உருவாகும் (test copy).",
                      f"Confirm pannunga: pudhu candidate {who} - {j['job_role']} job ku. Pudhu Ziddu employee account create aagum (test copy).")
        if p.action == "layoff":
            s = d["staff"]
            why = d.get("reason") or "-"
            return _t(lang, f"Please confirm: lay off {s['name']} ({s['role']}). Reason: {why}. Like in the app, it takes effect after 3 days.",
                      f"உறுதி செய்யுங்கள்: {s['name']} ({s['role']}) நீக்கம். காரணம்: {why}. App போலவே 3 நாளில் நடைமுறைக்கு வரும்.",
                      f"Confirm pannunga: {s['name']} ({s['role']}) ah layoff pannanum. Kaaranam: {why}. App la maadhiriye 3 naal la mudiyum.")
        if p.action == "leave":
            s, why = d["staff"], d.get("reason") or "-"
            warn = _t(lang, "\n⚠️ They already checked in that day.", "\n⚠️ அன்று ஏற்கனவே check-in செய்துள்ளார்.",
                      "\n⚠️ Andha naal already check-in pannirukkaanga.") if d.get("checked_in") else ""
            return _t(lang, f"Please confirm: mark {s['name']} ({s['role']}) on leave on {d['date']:%d %b %Y}. Reason: {why}.",
                      f"உறுதி செய்யுங்கள்: {s['name']} ({s['role']}) - {d['date']:%d %b %Y} விடுப்பு. காரணம்: {why}.",
                      f"Confirm pannunga: {s['name']} ({s['role']}) ku {d['date']:%d %b %Y} leave podanum. Kaaranam: {why}.") + warn
        if p.action == "leave_cancel":
            s = d["staff"]
            return _t(lang, f"Please confirm: cancel leave for {s['name']} ({s['role']}) on {d['date']:%d %b %Y}.",
                      f"உறுதி செய்யுங்கள்: {s['name']} ({s['role']}) - {d['date']:%d %b %Y} விடுப்பை ரத்து செய்யவா?",
                      f"Confirm pannunga: {s['name']} ({s['role']}) ku {d['date']:%d %b %Y} leave ah cancel pannava?")
        if p.action == "job_create":
            return hr_jobpost.summary(d, lang)
        j = d["job"]
        return _t(lang, f"Please confirm: {'close' if p.action == 'job_close' else 'open'} your {j['job_role']} job post.",
                  f"உறுதி செய்யுங்கள்: {j['job_role']} வேலைப் பதிவை {'மூடு' if p.action == 'job_close' else 'திற'}.",
                  f"Confirm pannunga: {j['job_role']} job post ah {'close' if p.action == 'job_close' else 'open'} pannanum.")

    # ------------------------------------------------------------ write
    def _shared_reply(self, name: str, lang: str) -> str:
        return _t(lang, f"{name} is also with other shops on Ziddu, so their profile can only be changed by them in the app.",
                  f"{name} மற்ற கடைகளிலும் உள்ளார்; அவர்களே app-ல் மாற்ற வேண்டும்.",
                  f"{name} matha kadaigalilum Ziddu la irukkaanga. Adhanaala avanga profile ah avangale app la maathanum.")

    def _read_only_reply(self, p, lang: str) -> str:
        try:
            os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps({"time": dt.datetime.now().isoformat(timespec="seconds"), "db": C.HR_EDIT_DB,
                                    "vendor": self.vendor_id, "action": p.action, "saved": False,
                                    "why": "SLM_HR_LIVE_WRITES=0"}, ensure_ascii=False) + "\n")
        except Exception:
            pass
        return _t(lang, "HR changes are read-only right now, boss - nothing was saved.",
                  "HR மாற்றங்கள் இப்போ read-only-ல இருக்கு பாஸ் — எதுவும் சேவ் ஆகல.",
                  "HR maatrangal ippo read-only la irukku boss — edhuvum save aagala.")

    def _execute(self, lang: str) -> str:
        p, v = self.pending, self.vendor_id
        self.pending = None
        d = p.data
        if not writes_allowed():                 # B1: live data is never written unless SLM_HR_LIVE_WRITES=1
            return self._read_only_reply(p, lang)
        if p.action in ("edit_name", "edit_phone") and not self._own_only(d["emp_id"]):   # S4: checked again at the Yes
            return self._shared_reply(d.get("old") or "", lang)
        conn = self._conn()
        try:
            with conn.cursor() as cur:
                def one(sql, args):
                    n = cur.execute(sql, args)
                    if n != 1:
                        raise RuntimeError(f"expected 1 row, changed {n}")
                if p.action in ("shortlist", "reject"):
                    one("UPDATE applicants SET selection_status = %s WHERE id = %s AND vendor_id = %s",
                        ("shortlisted" if p.action == "shortlist" else "rejected", d["app"]["id"], v))
                elif p.action == "interview":
                    one("UPDATE applicants SET selection_status = 'interview', interview_at = %s WHERE id = %s AND vendor_id = %s",
                        (dt.datetime.combine(d["date"], dt.time(*d["time"])), d["app"]["id"], v))
                elif p.action == "edit_name":
                    one("UPDATE employees SET name = %s WHERE id = %s" + _NOT_SHARED, (d["new"], d["emp_id"], v, v))
                elif p.action == "edit_phone":
                    uid = (self._rows("SELECT user_id FROM employees WHERE id = %s", (d["emp_id"],)) or [{}])[0].get("user_id")
                    one("UPDATE employees SET phone_number = %s WHERE id = %s" + _NOT_SHARED, (d["phone"], d["emp_id"], v, v))
                    one("UPDATE users SET phone_number = %s WHERE id = %s AND user_type = 'employee'", (d["phone"], uid))
                elif p.action == "edit_role":
                    one("UPDATE applicants SET hiring_post_id = %s WHERE id = %s AND vendor_id = %s AND selection_status <> 'hired'",
                        (d["job"]["id"], d["app"]["id"], v))
                elif p.action == "candidate_many":
                    for q in d["queue"]:
                        emp_id = q["emp"]["id"] if q["emp"] else None
                        if emp_id is None:
                            one("INSERT INTO users (phone_number, user_type, status) VALUES (%s, 'employee', 'active')", (q["phone"],))
                            one("INSERT INTO employees (user_id, name, phone_number) VALUES (%s, %s, %s)", (cur.lastrowid, q["name"], q["phone"]))
                            emp_id = cur.lastrowid
                        one("INSERT INTO applicants (hiring_post_id, employee_id, vendor_id) VALUES (%s, %s, %s)", (q["job"]["id"], emp_id, v))
                elif p.action == "interview_many":
                    for q in d["queue"]:
                        one("UPDATE applicants SET selection_status = 'interview', interview_at = %s WHERE id = %s AND vendor_id = %s",
                            (q["when"], q["app"]["id"], v))
                elif p.action == "hire":
                    a = d["app"]
                    one("UPDATE applicants SET selection_status = 'hired', is_selected = 1, joining_date = %s WHERE id = %s AND vendor_id = %s "
                        "AND selection_status <> 'hired'", (d["join"], a["id"], v))
                    one("INSERT INTO staff (vendor_id, staff_type, employee_id, applicant_id, salary_type, salary_amount, role) "
                        "VALUES (%s, 'ziddu', %s, %s, %s, %s, %s)", (v, a["employee_id"], a["id"], d["kind"], d["amount"], a["job_role"]))
                    staff_id = cur.lastrowid
                    if cur.execute("UPDATE employment_progress SET staff_id = %s WHERE applicant_id = %s AND vendor_id = %s", (staff_id, a["id"], v)) == 0:
                        one("INSERT INTO employment_progress (applicant_id, vendor_id, employee_id, hiring_post_id, staff_id) VALUES (%s, %s, %s, %s, %s)",
                            (a["id"], v, a["employee_id"], a["hiring_post_id"], staff_id))
                elif p.action == "add":
                    one("INSERT INTO staff (vendor_id, staff_type, employee_id, salary_type, salary_amount, role, phone_number) "
                        "VALUES (%s, 'own_staff', %s, %s, %s, %s, %s)", (v, d["emp"]["id"], d["kind"], d["amount"], d["role"], d["phone"]))
                elif p.action == "candidate":
                    emp_id = d["emp"]["id"] if d["emp"] else None
                    if emp_id is None:
                        one("INSERT INTO users (phone_number, user_type, status) VALUES (%s, 'employee', 'active')", (d["phone"],))
                        one("INSERT INTO employees (user_id, name, phone_number) VALUES (%s, %s, %s)", (cur.lastrowid, d["name"], d["phone"]))
                        emp_id = cur.lastrowid
                    if d.get("interview"):
                        one("INSERT INTO applicants (hiring_post_id, employee_id, vendor_id, selection_status, interview_at) "
                            "VALUES (%s, %s, %s, 'interview', %s)", (d["job"]["id"], emp_id, v, dt.datetime.combine(d["date"], dt.time(*d["time"]))))
                    else:
                        one("INSERT INTO applicants (hiring_post_id, employee_id, vendor_id) VALUES (%s, %s, %s)", (d["job"]["id"], emp_id, v))
                    d["app"] = {"id": cur.lastrowid, "employee_id": emp_id, "name": d["name"], "job_role": d["job"]["job_role"]}
                elif p.action == "layoff":
                    s = d["staff"]
                    one("INSERT INTO employee_layoff (reference_id, employee_id, vendor_id, reason, expired_at) "
                        "SELECT p.id, p.employee_id, p.vendor_id, %s, UTC_TIMESTAMP() + INTERVAL 3 DAY FROM employment_progress p "
                        "WHERE p.id = %s AND p.vendor_id = %s", (d.get("reason"), s["progress_id"], v))
                elif p.action == "leave":
                    s = d["staff"]
                    cur.execute("SELECT shop_timings FROM attendance WHERE staff_id = %s AND vendor_id = %s ORDER BY attendance_date DESC LIMIT 1",
                                (s["id"], v))
                    r = cur.fetchone()
                    timings = (r[0] if isinstance(r, tuple) else r["shop_timings"]) if r else '{"from": "09:00", "to": "21:00"}'
                    n = cur.execute("INSERT INTO attendance (staff_id, vendor_id, staff_type, attendance_date, shop_timings, is_leave, leave_reason) "
                                    "VALUES (%s, %s, %s, %s, %s, 1, %s) ON DUPLICATE KEY UPDATE is_leave = 1, leave_reason = VALUES(leave_reason)",
                                    (s["id"], v, s["staff_type"], d["date"], timings, d.get("reason")))
                    if n not in (1, 2):
                        raise RuntimeError(f"expected 1 row, changed {n}")
                elif p.action == "leave_cancel":
                    one("UPDATE attendance SET is_leave = 0, leave_reason = NULL WHERE id = %s AND vendor_id = %s", (d["att_id"], v))
                elif p.action == "job_create":
                    x = hr_jobpost.row(d)
                    one("INSERT INTO hiring_posts (vendor_id, job_role, salary, salary_type, vacancies, job_type, job_city, "
                        "start_time, end_time, shift, shift_timing, experience, gender, age_range, benefits, accomodation, "
                        "is_jobavailable, job_description) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s)",
                        (v, d["jrole"], _money(d["amount"]).replace(",", ""), d["kind"], d["vacancies"], x["job_type"], d["city"],
                         d.get("start_time") or "09:00:00", d.get("end_time") or "21:00:00", x["shift"], x["shift_timing"],
                         x["experience"], x["gender"], x["age_range"], x["benefits"], x["accomodation"], x["job_description"]))
                    d["new_id"] = cur.lastrowid
                else:
                    one("UPDATE hiring_posts SET is_jobavailable = %s WHERE id = %s AND vendor_id = %s",
                        (1 if p.action == "job_open" else 0, d["job"]["id"], v))
            conn.commit()
        except Exception as e:                      # nothing half-written: the whole change is rolled back
            conn.rollback()
            self._log(p, f"FAILED: {e!r}")
            return _t(lang, "Sorry, the change could not be saved. Nothing was changed.", "மன்னிக்கவும், மாற்றத்தைச் சேமிக்க முடியவில்லை. எதுவும் மாறவில்லை.",
                      "Mannikkavum, change save aagala. Edhuvum maaralai.")
        finally:
            conn.close()
        self._log(p, "done")
        self.last_messages = []
        if p.action == "leave":
            return _t(lang, f"Done. {d['staff']['name']} is marked on leave on {d['date']:%d %b %Y}.",
                      f"முடிந்தது. {d['staff']['name']} {d['date']:%d %b %Y} விடுப்பு என குறிக்கப்பட்டது.",
                      f"Mudinjuduchu. {d['staff']['name']} ku {d['date']:%d %b %Y} leave pottaachu.")
        if p.action == "leave_cancel":
            return _t(lang, f"Done. Leave cancelled for {d['staff']['name']} on {d['date']:%d %b %Y}.",
                      f"முடிந்தது. {d['staff']['name']} ({d['date']:%d %b %Y}) விடுப்பு ரத்து செய்யப்பட்டது.",
                      f"Mudinjuduchu. {d['staff']['name']} ku {d['date']:%d %b %Y} leave cancel panniyachu.")
        if p.action == "job_create":
            self.screen = "job_post_list"                  # the app opens the Job Post List as proof
            self.last_job_post_id = d.get("new_id")        # ... and can highlight the new post
            return hr_jobpost.posted(d, lang)
        try:
            if p.action == "interview_many":
                for q in d["queue"]:
                    m = self._whatsapp(Pending(action="interview", data={"app": q["app"], "date": q["when"].date(),
                                                                         "time": (q["when"].hour, q["when"].minute)}), lang)
                    if m:
                        self.last_messages.append(m)
            else:
                m = self._whatsapp(p, lang)
                self.last_messages = [m] if m else []
        except Exception:                          # the change is saved; only the messages are skipped
            self.last_messages = []
        if p.action.startswith("edit_"):
            what = {"edit_name": d.get("new"), "edit_phone": d.get("phone"), "edit_role": (d.get("job") or {}).get("job_role")}[p.action]
            return _t(lang, f"Done. {d['old']}: changed to {what}.", f"முடிந்தது. {d['old']}: {what} என மாற்றப்பட்டது.",
                      f"Mudinjuduchu. {d['old']}: {what} nu maathiyaachu.")
        if p.action == "candidate_many":
            names = ", ".join(q["emp"]["name"] if q["emp"] else q["name"] for q in d["queue"])
            return _t(lang, f"Done. {len(d['queue'])} candidates added: {names}. Now you can set their interviews.",
                      f"முடிந்தது. {len(d['queue'])} விண்ணப்பதாரர்கள் சேர்க்கப்பட்டனர்: {names}.",
                      f"Mudinjuduchu. {len(d['queue'])} candidates add aagittaanga: {names}. Ippo interview set pannalaam.")
        if p.action == "interview_many":
            names = ", ".join(q["name"] for q in d["queue"])
            msg = _t(lang, f"Done. Interviews set for {len(d['queue'])}: {names}.", f"முடிந்தது. {len(d['queue'])} பேருக்கு நேர்காணல்: {names}.",
                     f"Mudinjuduchu. {len(d['queue'])} per ku interview set aagiduchu: {names}.")
            if self.last_messages:
                msg += "\n" + _t(lang, "Send each of them the details on WhatsApp with the buttons below.",
                                  "கீழே உள்ள buttons மூலம் ஒவ்வொருவருக்கும் WhatsApp-ல் அனுப்பலாம்.",
                                  "Keezha irukkura buttons la ovvoruthar kkum WhatsApp la anuppalaam.")
            return msg
        if p.action == "candidate" and d.get("interview"):
            p = Pending(action="candidate_interview", data=d)
        who = d.get("name") if p.action.startswith("candidate") else (d.get("app") or d.get("staff") or {}).get("name") or (d.get("emp") or {}).get("name") or (d.get("job") or {}).get("job_role")
        done = {"shortlist": ("shortlisted", "தேர்வுப் பட்டியலில் சேர்க்கப்பட்டார்", "shortlist aagittaanga"),
                "reject": ("rejected", "நிராகரிக்கப்பட்டார்", "reject aagittaanga"),
                "interview": ("interview is set", "நேர்காணல் குறிக்கப்பட்டது", "interview set aagiduchu"),
                "hire": ("hired and added to your staff", "பணிக்கு எடுக்கப்பட்டு ஊழியர் பட்டியலில் சேர்க்கப்பட்டார்", "hire aagi staff list la add aagittaanga"),
                "add": ("added to your staff", "ஊழியர் பட்டியலில் சேர்க்கப்பட்டார்", "staff list la add aagittaanga"),
                "layoff": ("laid off (takes effect in 3 days)", "நீக்கப்பட்டார் (3 நாளில்)", "layoff aagittaanga (3 naal la mudiyum)"),
                "candidate_interview": ("added as a candidate and the interview is set", "விண்ணப்பதாரராகச் சேர்க்கப்பட்டு நேர்காணல் குறிக்கப்பட்டது",
                                        "candidate ah add aagi, interview set aagiduchu"),
                "candidate": ("added as a candidate (applied)", "விண்ணப்பதாரராகச் சேர்க்கப்பட்டார்",
                              "candidate ah add aagittaanga (applied). Ippo shortlist / interview / hire pannalaam"),
                "job_close": ("job post closed", "வேலைப் பதிவு மூடப்பட்டது", "job post close aagiduchu"),
                "job_open": ("job post opened", "வேலைப் பதிவு திறக்கப்பட்டது", "job post open aagiduchu")}[p.action][{EN: 0, TA: 1, TG: 2}[lang]]
        msg = _t(lang, f"Done. {who}: {done}.", f"முடிந்தது. {who}: {done}.", f"Mudinjuduchu. {who}: {done}.")
        self._recent_candidate = who if p.action == "candidate" else None      # "okey panniralam" next: shortlist / interview
        if self.last_message:
            msg += "\n" + _t(lang, f"You can send {self.last_message['to']} the details on WhatsApp with the button below.",
                              f"கீழே உள்ள button மூலம் {self.last_message['to']} க்கு WhatsApp-ல் விவரம் அனுப்பலாம்.",
                              f"Keezha irukkura button la {self.last_message['to']} ku WhatsApp la details anuppalaam.")
        return msg

    def _whatsapp(self, p: Pending, lang: str) -> dict | None:
        """The message for the candidate (interview / hired / rejected) and a wa.me link: the vendor taps it and presses Send."""
        if p.action == "candidate_interview" or (p.action == "candidate" and p.data.get("interview")):
            p = Pending(action="interview", data=p.data)
        if p.action not in ("interview", "hire", "reject"):
            return None
        a, d = p.data["app"], p.data
        phone = (self._rows("SELECT phone_number FROM employees WHERE id = %s", (a["employee_id"],)) or [{}])[0].get("phone_number")
        digits = re.sub(r"\D", "", phone or "")[-10:]
        if not re.fullmatch(r"[6-9]\d{9}", digits):
            return None
        shop = (self._rows("SELECT business_name, address, geo_latitude, geo_longitude FROM vendors WHERE id = %s", (self.vendor_id,)) or [{}])[0]
        name, role, biz = a["name"], a["job_role"], shop.get("business_name") or ""
        where = []
        addr = shop.get("address")
        if addr and str(addr).lstrip().startswith("{"):      # the app stores {"text": ..., "latitude": ..., "longitude": ...}
            try:
                addr = (json.loads(addr) or {}).get("text")
            except (ValueError, AttributeError):
                addr = None
        if addr:
            where.append("📍 " + " ".join(str(addr).split()))
        lat, lng = shop.get("geo_latitude"), shop.get("geo_longitude")
        if lat and lng and float(lat) and float(lng):
            where.append(f"🗺️ https://maps.google.com/?q={float(lat):.6f},{float(lng):.6f}")
        place = "\n".join(where)
        if p.action == "interview":
            when = dt.datetime.combine(d["date"], dt.time(*d["time"])).strftime("%d %b %Y, %I:%M %p")
            text = _t(lang, f"Hello {name},\nYour interview for {role} at {biz}:\n📅 {when}\n{place}\nIf you cannot come, please reply to this number.",
                      f"வணக்கம் {name},\n{biz}-ல் {role} வேலைக்கான நேர்காணல்:\n📅 {when}\n{place}\nவர முடியவில்லை என்றால் இந்த எண்ணுக்கு பதில் அனுப்புங்கள்.",
                      f"Vanakkam {name},\n{biz} la {role} velaikku ungaluku interview:\n📅 {when}\n{place}\nVara mudiyalana indha number ku reply pannunga.")
        elif p.action == "hire":
            kinds = {"monthly": ("per month", "மாதத்துக்கு", "maasam ku"), "weekly": ("per week", "வாரத்துக்கு", "vaaram ku"),
                     "daily": ("per day", "நாளுக்கு", "naal ku")}[d["kind"]]
            pay, join = f"Rs.{_money(d['amount'])}", f"{d['join']:%d %b %Y}"
            text = _t(lang, f"Hello {name},\nYou are selected as {role} at {biz}! 🎉\n🗓️ Joining: {join}\n💰 Salary: {pay} {kinds[0]}\n{place}",
                      f"வணக்கம் {name},\n{biz}-ல் {role} வேலைக்கு நீங்கள் தேர்வாகியுள்ளீர்கள்! 🎉\n🗓️ சேரும் நாள்: {join}\n💰 சம்பளம்: {pay} {kinds[1]}\n{place}",
                      f"Vanakkam {name},\n{biz} la {role} velaikku neenga select aagiteenga! 🎉\n🗓️ Join: {join}\n💰 Salary: {pay} {kinds[2]}\n{place}")
        else:
            text = _t(lang, f"Hello {name},\nThank you for applying for {role} at {biz}. This time we are not going ahead. All the best!",
                      f"வணக்கம் {name},\n{biz}-ல் {role} வேலைக்கு விண்ணப்பித்ததற்கு நன்றி. இந்த முறை தேர்வாகவில்லை. வாழ்த்துகள்!",
                      f"Vanakkam {name},\n{biz} la {role} velaikku apply pannadhukku nandri. Indha thadava select aagala. All the best!")
        text = re.sub(r"\n{2,}", "\n", text).strip()
        label = _t(lang, f"Send on WhatsApp to {name}", f"{name} க்கு WhatsApp-ல் அனுப்பு", f"{name} ku WhatsApp la anuppu")
        return {"to": name, "phone": digits, "text": text, "label": label,
                "url": f"https://wa.me/91{digits}?text={urllib.parse.quote(text)}"}

    def _log(self, p: Pending, result: str) -> None:
        try:
            os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
            entry = {"time": dt.datetime.now().isoformat(timespec="seconds"), "db": C.HR_EDIT_DB, "vendor": self.vendor_id,
                     "action": p.action, "result": result,
                     "data": {k: (v if isinstance(v, (str, int, float, type(None))) else str(v)) for k, v in p.data.items() if k not in ("text", "rows")}}
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass
