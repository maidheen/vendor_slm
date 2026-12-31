"""Rule-based answers for the common vendor questions.

The small model sometimes picks the wrong query (a count when a list was asked, a wrong
table, an invented filter). For the questions vendors ask most, the query is chosen here by
rules and is always the same, tested query. The model is only used for unusual questions.

match(original, english) -> SQL string or None. Every query runs inside the vendor's scope
(temporary tables holding only that vendor's rows), so no vendor filter is needed here.
"""
from __future__ import annotations

import datetime as dt
import re


def _rx(p: str) -> re.Pattern:
    return re.compile(p, re.I)


COUNT = _rx(r"\b(how many|how much|evlo|evalo|evlavu|evvalavu|evvalo|ethana|ethanai|yethana|enthana|enthanai|"
            r"ethna|ethun\w*|ethina|ethnai|ettana\w*|evlo\s*peru|count|number of|"
            r"total number)\b|எத்தனை|எவ்வளவு")
LIST = _rx(r"\b(list|show|display|kaattu|kaatu|kattu|names?|peru|peyar|all|ellam|ellame|ellamey|enna|what|which|"
           r"tell|sollu|solu|sollunga|details?|give|panni\s*tha|kudu|kodu|see|send|anuppu|thanda|thaa)\b|"
           r"பட்டியல்|காட்டு|சொல்லு|என்ன")
EXPLICIT_LIST = _rx(r"\b(list|names?|peru|peyar|show|display|kaattu|kaatu|details|send|anuppu|enna\s+enna|"
                    r"ethu\s+ethu|edhu\s+edhu|which\s+all|which\s+ones|ethu\s+which\s+all)\b|பட்டியல்|காட்டு|"
                    r"எவை எவை|என்ன என்ன")

# ---- topics ----
MENU = _rx(r"\b(dish|dishes|items?|menu|foods?|products?|saapadu|sapadu)\b|உணவு|மெனு")
STAFF = _rx(r"\b(staff|staffs|employees?|workers?|aalunga|velaikaranga)\b|ஊழியர்")
SALES = _rx(r"\b(sales?|revenue|income|earn\w*|bills?|business done|vyabaram|vyaparam|collection|orders?|varumaa?na\w*|varavu)\b|"
            r"விற்பனை|பில்|வருமான")
REVIEWS = _rx(r"\b(reviews?|ratings?|feedback|stars?|comments?)\b|ரிவ்யூ|மதிப்பீடு|ஃபீட்பேக்|ரேட்டிங்|கருத்து")
JOBS = _rx(r"\b(jobs?|hiring|vacanc\w*|job posts?|openings?)\b")
APPLICANTS = _rx(r"\b(applicants?|candidates?|applied|apply|applications?)\b")
ATTENDANCE = _rx(r"\b(attendance|present|absent|leave|came|vandhanga|vanthanga|check.?in|(?:vandh|vanth|vant)\w*(?:anga|aanga|kanga)a*)\b|வருகை")
PLAN = _rx(r"\b(plans?|subscriptions?|expire\w*|expiry|renew\w*|package)\b")
OFFERS = _rx(r"\b(offers?|discounts?|deals?)\b|ஆஃபர்")
FOLLOW = _rx(r"\b(followers?|follows?|profile visits?|visits?|visitors?)\b")
CATEGORY = _rx(r"\b(categor(y|ies)|category\s*wise|each category)\b|வகை")

COSTLY = _rx(r"\b(costliest|costly|costlier|(?:adhiga|adhigam\w*|jaasthi|uyarndha)\s+vilai|vilai\s+(?:adhigam\w*|jaasthi\w*|uyarndha)|expensive|highest price|high price|most costly|top price|athigam vilai|"
             r"vilai athigam)\b|அதிக விலை|விலை உயர்ந்த")
CHEAP = _rx(r"\b(cheapest|lowest price|low price|least price|kammi vilai|vilai kammi|cheap)\b|குறைந்த விலை|மலிவான")
OUT_OF_STOCK = _rx(r"\b(out of stock|unavailable|not available|stock illa|illatha|stock not|not in stock)\b|"
                   r"ஸ்டாக் இல்ல|இருப்பு இல்ல|கிடைக்காத")   # இல்ல = இல்லை / இல்லாத
BESTSELLER = _rx(r"\b(best\s*sellers?|bestselling|popular|famous)\b")
LATEST = _rx(r"\b(latest|recent|last|new|puthu)\b")
AVG = _rx(r"\b(average|avg|rating)\b|சராசரி")

TOP_N = _rx(r"\b(?:top|first|last|latest)\s+(\d{1,2})\b")


def time_text(original: str, english: str) -> str:
    """Text to read time words from: what the vendor typed (the model's translation can invent 'today').
    Tamil is converted word by word (no model), so its English is safe to use."""
    import language as L
    return original + (" " + L.tamil_to_english(original) if L.TAMIL_SCRIPT_RE.search(original) else "")


_MONTHS = [("January", r"january|jan|ஜனவரி"), ("February", r"february|feb|பிப்ரவரி"),
           ("March", r"march(?=\s+(?:month|maasam|masam|\d))|(?<=\d )march|மார்ச்"), ("April", r"april|apr|ஏப்ரல்"),
           ("May", r"may(?=\s+(?:month|maasam|masam|\d))|(?<=\d )may|மே(?=\s+மாத)"), ("June", r"june|jun|ஜூன்"),
           ("July", r"july|jul|ஜூலை"), ("August", r"august|aug|ஆகஸ்ட்"), ("September", r"september|sept|sep|செப்டம்பர்"),
           ("October", r"october|oct|அக்டோபர்"), ("November", r"november|nov|நவம்பர்"), ("December", r"december|dec|டிசம்பர்")]
_TAMIL_MONTHS = ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"]
# "நவம்பரில்", "ஜனவரியில்": the month with a Tamil ending
_MONTHS = [(m, rx + ("|மேயில்" if m == "May" else "|" + ta.rstrip("்") + "[\u0B80-\u0BFF]*"))
           for (m, rx), ta in zip(_MONTHS, _TAMIL_MONTHS)]
_ANY_MONTH = "|".join(f"(?:{rx})" for _, rx in _MONTHS)
MONTH_RX = (rf"(?<!\w)(?:(?<!top )(?<!last )(?<!first )(?<!latest )(\d{{1,2}})(?:st|nd|rd|th)?\s+)?({_ANY_MONTH})(?!\w)"
            r"(?:\s+(\d{1,2})(?:st|nd|rd|th|aam)?(?![\w]))?(?:,?\s+(20\d\d)(?!\d))?")


def named_date(text: str):
    """'november', '2 december', 'dec 4', 'nov 2025' -> (first day, day after the last, label) or None.
    Without a year it is the most recent one that has begun."""
    m = re.search(MONTH_RX, text, re.I)
    if not m:
        return None
    word = m.group(2).lower()
    tamil = [i for i, w in enumerate(_TAMIL_MONTHS, 1) if word.startswith(w.rstrip("்"))]
    mon = tamil[0] if tamil else next(
        i for i, (name, _) in enumerate(_MONTHS, 1) if name.lower().startswith(word[:3]))
    day, today = int(m.group(1) or m.group(3) or 0), dt.date.today()
    year = int(m.group(4)) if m.group(4) else today.year
    try:
        first = dt.date(year, mon, day or 1)
        if not m.group(4) and first > today:
            first = first.replace(year=year - 1)
    except ValueError:                    # "november 31"
        return None
    after = first + dt.timedelta(days=1) if day else (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return first, after, (f"{day} " if day else "") + f"{_MONTHS[mon - 1][0]} {first.year}"


_SPAN = _rx(r"\b(?:last|past|kadaisi|kadantha|pona)\s+(\d{1,3})\s*(days?|naal\w*|weeks?|vaaram\w*|months?|maasam\w*|maasa\w*)\b|"
            r"\b(?:one|oru|a)\s+(week|vaaram\w*|vaarath\w*|month|maasam\w*|maasath\w*)\b|கடந்த\s+(\d{1,3})\s*நா|ஒரு\s+(வார|மாத)")


_WEEKEND = _rx(r"\bweek\s*ends?\b|வார இறுதி")


def _span_days(text: str) -> int | None:
    """'last 30 days' -> 30, 'oru vaarathula' -> 7, 'last 3 months' -> 90."""
    m = _SPAN.search(text)
    if not m:
        return None
    n = int(m.group(1) or m.group(4) or 1)
    unit = (m.group(2) or m.group(3) or m.group(5) or "day").lower()
    return max(1, n * (7 if unit.startswith(("week", "vaar", "வார")) else 30 if unit.startswith(("month", "maas", "மாத")) else 1))


def _weekday(text: str) -> tuple[int, bool] | None:
    """'sunday' -> (6, False); 'last sunday' / 'pona sunday' -> (6, True) = that one date."""
    days = [(i, rx) for i, (_, rx) in enumerate(_DAY_WORDS[:7]) if re.search(rf"(?<!\w)(?:{rx})s?(?!\w)", text, re.I)]
    if len(days) != 1:
        return None
    i, rx = days[0]
    return i, bool(re.search(rf"\b(?:last|pona|poona|kadantha)\s+(?:{rx})(?!\w)", text, re.I))


def _extra_label(text: str, lang: str, base: str | None) -> str | None:
    """Label for named months, 'last 30 days' and weekdays; base = the label of today / this month / ..."""
    if base is None:
        named, span = named_date(text), _span_days(text)
        base = named[2] if named else None if not span else {
            "en": f"In the last {span} days", "ta": f"கடந்த {span} நாட்களில்", "tanglish": f"Kadaisi {span} naal la"}[lang]
    wd = _weekday(text)
    if _WEEKEND.search(text):
        nm = {"en": "Weekends (Sat, Sun)", "ta": "சனி, ஞாயிறு", "tanglish": "Weekend (Sani, Gnayiru)"}[lang]
        return f"{base}, {nm}" if base else nm
    if wd:
        i, one_day = wd
        if one_day:
            d = dt.date.today()
            d -= dt.timedelta(days=(d.weekday() - i) % 7 or 7)
            return f"{DAY_NAMES['en'][DAYS[i]]} ({d})"
        nm = {"en": DAYS[i].capitalize() + "s", "ta": DAY_NAMES["ta"][DAYS[i]] + " கிழமைகளில்", "tanglish": f"{DAYS[i].capitalize()} la"}[lang]
        return f"{base}, {nm}" if base else nm
    return base


def _time_filter(text: str, col: str) -> tuple[str, str] | None:
    """The period in the question, also combined with a weekday ('november sunday sales')."""
    base = _base_time_filter(text, col)
    span = None if base else _span_days(text)
    if span:
        base = (f"{col} >= CURDATE() - INTERVAL {span - 1} DAY", f"last {span} days")
    if _WEEKEND.search(text) and not (base and base[0].startswith("DATE(")):
        return (f"{base[0]} AND " if base else "") + f"WEEKDAY({col}) >= 5", "weekend"
    wd = _weekday(text)
    if not wd or (base and base[0].startswith("DATE(")):
        return base
    i, one_day = wd
    if one_day:
        d = dt.date.today()
        return f"DATE({col}) = '{d - dt.timedelta(days=(d.weekday() - i) % 7 or 7)}'", DAYS[i]
    return (f"{base[0]} AND " if base else "") + f"WEEKDAY({col}) = {i}", DAYS[i]


def _base_time_filter(text: str, col: str) -> tuple[str, str] | None:
    """-> (SQL condition, label) for a time phrase in the question, else None (= all time)."""
    t = text.lower()
    rules = [
        (r"\b(today|inniku|innaiku|indru)\b|இன்று", f"DATE({col}) = CURDATE()"),
        (r"\b(yesterday|nethu|netru)\b|நேற்று", f"DATE({col}) = CURDATE() - INTERVAL 1 DAY"),
        (r"\b(last|past|kadaisi|kadantha)\s*7\s*(days?|naal\w*|naatkal)\b|கடந்த 7 நா|\b(last|pona|poona|pona)\s*(week|vaaram|varam)\b",
         f"{col} >= CURDATE() - INTERVAL 6 DAY"),
        (r"\b(this|indha|intha|ee|inda)\s*(week|vaaram|varam)\b|இந்த வாரம்",
         f"YEARWEEK({col}, 1) = YEARWEEK(CURDATE(), 1)"),
        (r"\b(last|previous|pona|poona|ponna|munthaya|mundhaya)\s*(month|maasam|masam|mathum)\b|கடந்த மாத|போன மாத",
         f"{col} >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') AND {col} < DATE_FORMAT(CURDATE(), '%Y-%m-01')"),
        (r"\b(this|indha|intha|ee|inda)\s*(month|maasam|masam)\b|\bmonthly\b|இந்த மாத",
         f"{col} >= DATE_FORMAT(CURDATE(), '%Y-%m-01')"),
        (r"\b(last|previous|pona|poona|ponna|kadantha|munthaya)\s*(year|varusam|varudam|varsham)\b|கடந்த வருட|கடந்த ஆண்டு|போன வருட",
         f"YEAR({col}) = YEAR(CURDATE()) - 1"),
        (r"\b(this|indha|intha|ee)\s*(year|varusam|varudam)\b|இந்த வருட|இந்த ஆண்டு", f"YEAR({col}) = YEAR(CURDATE())"),
    ]
    for rx, cond in rules:
        if re.search(rx, t):
            return cond, rx
    named = named_date(text)
    if named:
        first, after, label = named
        if (after - first).days == 1:
            return f"DATE({col}) = '{first}'", label
        return f"{col} >= '{first}' AND {col} < '{after}'", label
    return None


PERIOD_LABELS = [
    (r"\b(today|inniku|innaiku|indru)\b|இன்று", {"en": "Today", "ta": "இன்று", "tanglish": "Inniku"}),
    (r"\b(yesterday|nethu|netru)\b|நேற்று", {"en": "Yesterday", "ta": "நேற்று", "tanglish": "Nethu"}),
    (r"\b(last|past|kadaisi|kadantha)\s*7\s*(days?|naal\w*|naatkal)\b|கடந்த 7 நா|\b(last|pona|poona)\s*(week|vaaram|varam)\b",
     {"en": "In the last 7 days", "ta": "கடந்த 7 நாட்களில்", "tanglish": "Kadaisi 7 naal la"}),
    (r"\b(this|indha|intha|ee|inda)\s*(week|vaaram|varam)\b|இந்த வாரம்",
     {"en": "This week", "ta": "இந்த வாரம்", "tanglish": "Indha vaaram"}),
    (r"\b(last|previous|pona|poona|ponna|munthaya|mundhaya)\s*(month|maasam|masam|mathum)\b|கடந்த மாத|போன மாத",
     {"en": "Last month", "ta": "கடந்த மாதம்", "tanglish": "Pona maasam"}),
    (r"\b(this|indha|intha|ee|inda)\s*(month|maasam|masam)\b|\bmonthly\b|இந்த மாத",
     {"en": "This month", "ta": "இந்த மாதம்", "tanglish": "Indha maasam"}),
    (r"\b(last|previous|pona|poona|ponna|kadantha|munthaya)\s*(year|varusam|varudam|varsham)\b|கடந்த வருட|கடந்த ஆண்டு|போன வருட",
     {"en": "Last year", "ta": "கடந்த வருடம்", "tanglish": "Pona varusam"}),
    (r"\b(this|indha|intha|ee)\s*(year|varusam|varudam)\b|இந்த வருட|இந்த ஆண்டு",
     {"en": "This year", "ta": "இந்த வருடம்", "tanglish": "Indha varusam"}),
]


def sales_sentence(text: str, bills: str, total: str, lang: str) -> str:
    """Fixed wording for a sales total, so the number always has its meaning attached."""
    label = {"en": "In total", "ta": "மொத்தம்", "tanglish": "Motham"}
    for rx, names in PERIOD_LABELS:
        if re.search(rx, text, re.I):
            found = names
            break
    else:
        found = {}
    label = {lg: _extra_label(text, lg, found.get(lg)) or label[lg] for lg in label}
    b = int(float(bills or 0))
    t = float(total or 0)
    amount = f"{t:,.0f}" if t == int(t) else f"{t:,.2f}"
    if b == 0:
        return {"en": f"{label['en']}: no sales yet (0 bills, Rs.0).",
                "ta": f"{label['ta']}: இதுவரை விற்பனை இல்லை (0 பில்கள், ரூ.0).",
                "tanglish": f"{label['tanglish']}: innum sales edhuvum illa (0 bills, Rs.0)."}[lang]
    bills_en = "1 bill" if b == 1 else f"{b} bills"
    return {"en": f"{label['en']}: {bills_en}, total sales Rs.{amount}.",
            "ta": f"{label['ta']}: {b} பில்கள், மொத்த விற்பனை ரூ.{amount}.",
            "tanglish": f"{label['tanglish']}: {b} bills, motham sales Rs.{amount}."}[lang]


# ---------------- shop profile (answered by code, not the model) ----------------
PROFILE_KEYS = [
    ("address", _rx(r"\b(address|location|located|where is|enga irukku|engae|map|direction|vilasam)\b|முகவரி|இடம்")),
    ("timings", _rx(r"\b(timings?|time|hours|open|close|closing|opening|working days?|holiday|leave day|"
                    r"neram|thirakkum|moodum)\b|நேரம்")),
    ("name", _rx(r"\b(shop name|business name|store name|kadai peru|kadai peyar|my name)\b")),
    ("category", _rx(r"\b(category|business type|type of business)\b")),
    ("status", _rx(r"\b(verified|verification|verify|verifi\w*|status|approved|blue\s*tick)\b")),   # "blue tick" = the verified badge
    # "shop details" / "kadai vivaram": the whole shop card (last, so "kadai address details" stays the address)
    ("details", _rx(r"\b(shop|kadai|store|business|restaurant|hotel)\s+(details?|info|information|vivaram\w*)\b|"
                    r"\b(details?|info|information)\s+(of|about)\s+(my|our|the)\s+(shop|store|business|restaurant)\b|"
                    r"கடை\s*விவர")),
]
PROFILE_SUBJECT = _rx(r"\b(shop|kadai|store|business|restaurant|hotel|namma|my|en|ennoda|enga|our)\b|கடை")


_DAY_WORDS = [("monday", r"monday|thingal|திங்கள்\S*|திங்கட்\S*"), ("tuesday", r"tuesday|sevvai|செவ்வாய்\S*"),
              ("wednesday", r"wednesday|budhan|buthan|புதன்\S*"), ("thursday", r"thursday|vyazhan|viyalan|வியாழ\S*"),
              ("friday", r"friday|velli|வெள்ளி\S*"), ("saturday", r"saturday|sani|சனி\S*"),
              ("sunday", r"sunday|gnayiru|nyayiru|ஞாயிறு\S*|ஞாயிற்று\S*"),
              ("today", r"today|inniku|innaiku|இன்று|இன்னைக்கு"),
              ("tomorrow", r"tomorrow|naalaiku|nalaiku|naalaikku|நாளை\S*")]
_SHOP_OPEN = _rx(r"\b(kadai|shop|store|restaurant|hotel)\b.*\b(irukk?a|irukk?um\w*|open|close[d]?|leave|holiday|timings?|thira\w*|moodu\w*)\b|"
                 r"\b(open|closed?|thira\w*|moodu\w*)\b.*\b(kadai|shop|store|restaurant|hotel|we|ah)\b|கடை.*(திற|மூடு|இருக்கு|விடுமுறை|நேரம்)")


def day_asked(t: str) -> str | None:
    """'sunday kadai irukka?' -> 'day_sunday' (one day, not the whole week)."""
    if not _SHOP_OPEN.search(t) or any(rx.search(t) for rx in (JOBS, SALES, STAFF, OFFERS, APPLICANTS)):
        return None
    days = [d for d, rx in _DAY_WORDS if re.search(rf"(?<!\w)(?:{rx})(?!\w)", t, re.I)]
    return f"day_{days[0]}" if len(days) == 1 else None


def profile_key(original: str, english: str) -> str | None:
    if DIRECTIONS.search(original) and re.search(r"\b(paath\w*|kett\w*|asked|list|last|kadaisi\w*)\b", original, re.I):
        return None                                          # who asked for directions, not the shop's address
    t = f"{original} || {english}"
    if PEAK_HOUR.search(t):                      # "peak hours enna" = busiest sales time, not the shop timings
        return None
    if day_asked(t):
        return day_asked(t)
    for key, rx in PROFILE_KEYS:
        if rx.search(t):
            if key in ("category", "status") and not PROFILE_SUBJECT.search(t) and not re.search(r"\bverif\w*|\bblue\s*tick\b", t, re.I):
                continue
            if key == "category" and MENU.search(t):     # "category wise dishes" is a menu question
                continue
            if key == "address" and COUNT.search(t):     # "evlo per direction paathanga" = a count, not the address
                continue
            if key == "timings" and (JOBS.search(t) or SALES.search(t) or STAFF.search(t) or ATTENDANCE.search(t)
                                     or OFFERS.search(t) or APPLICANTS.search(t)):   # "open jobs", "check-in time"
                continue
            if key == "timings" and re.search(r"\b(athu|atha|athai|adhu|adha|adhai|ithu|itha|ithai|it|that)\b", original, re.I) \
                    and not re.search(r"\b(kadai|shop|store|timings?|time|neram|hours|open|opening)\b|கடை|நேரம்", original, re.I):
                continue                                 # "atha close pannu" closes the thing just listed, not the shop
            return key
    return None


DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAY_NAMES = {"en": {d: d.capitalize() for d in DAYS},
             "ta": dict(zip(DAYS, ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"])),
             "tanglish": dict(zip(DAYS, ["Thingal", "Sevvai", "Budhan", "Vyazhan", "Velli", "Sani", "Gnayiru"]))}


def _t12(hhmm: str) -> str:
    try:
        h, m = map(int, hhmm.split(":"))
        return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"
    except ValueError:
        return hhmm


def profile_answer(key: str, v: dict, lang: str) -> str:
    """v: vendors row (business_name, business_category, status, address, working_days, geo_latitude, geo_longitude)."""
    import datetime
    import json
    name = v.get("business_name") or "-"
    day = None
    if key.startswith("day_"):
        key, day = "timings", key[4:]
        if day in ("today", "tomorrow"):
            day = DAYS[(datetime.date.today() + datetime.timedelta(days=day == "tomorrow")).weekday()]
    if key == "address":
        addr, lat, lng = v.get("address"), v.get("geo_latitude"), v.get("geo_longitude")
        try:
            a = json.loads(addr) if addr and addr.strip().startswith("{") else {"text": addr}
        except ValueError:
            a = {"text": addr}
        text = (a.get("text") or "").strip()
        lat, lng = lat or a.get("latitude"), lng or a.get("longitude")
        if not text and not lat:
            return {"en": "No address has been saved for your shop yet.",
                    "ta": "உங்கள் கடைக்கு இன்னும் முகவரி சேர்க்கப்படவில்லை.",
                    "tanglish": "Unga kadaikku innum address save pannala."}[lang]
        link = f"\nhttps://www.google.com/maps?q={lat},{lng}" if lat and lng else ""
        return {"en": f"Your shop address:\n{name}\n{text}{link}",
                "ta": f"உங்கள் கடை முகவரி:\n{name}\n{text}{link}",
                "tanglish": f"Unga kadai address:\n{name}\n{text}{link}"}[lang]
    if key == "timings":
        try:
            wd = json.loads(v.get("working_days") or "{}")
        except ValueError:
            wd = {}
        if not wd:
            return {"en": "Your working hours have not been saved yet.",
                    "ta": "உங்கள் வேலை நேரம் இன்னும் சேர்க்கப்படவில்லை.",
                    "tanglish": "Unga working time innum save pannala."}[lang]
        if day:
            x = wd.get(day) or {}
            a, b = _t12(x.get("from", "")), _t12(x.get("to", ""))
            nm = DAY_NAMES[lang][day]
            if x.get("enabled"):
                return {"en": f"Your shop is open on {nm}: {a} - {b}.", "ta": f"{nm} கடை திறந்திருக்கும்: {a} - {b}.",
                        "tanglish": f"{nm} kadai open: {a} - {b}."}[lang]
            return {"en": f"Your shop is closed on {nm}.", "ta": f"{nm} கடை விடுமுறை.",
                    "tanglish": f"{nm} kadai leave."}[lang]
        closed = {"en": "Closed", "ta": "விடுமுறை", "tanglish": "Leave"}[lang]
        lines = []
        for d in DAYS:
            x = wd.get(d) or {}
            when = f"{_t12(x.get('from', ''))} - {_t12(x.get('to', ''))}" if x.get("enabled") else closed
            lines.append(f"{DAY_NAMES[lang][d]}: {when}")
        head = {"en": "Your working hours:", "ta": "உங்கள் வேலை நேரம்:", "tanglish": "Unga kadai timing:"}[lang]
        return head + "\n" + "\n".join(lines)
    if key == "details":                       # the shop card: name, type/cuisine, address, supported languages
        shop_name = (v.get("business_name") or "").strip() or {"en": "Not available", "ta": "தகவல் இல்லை", "tanglish": "Available illa"}[lang]
        cuisine = (v.get("business_type") or v.get("business_category") or "").strip() or {"en": "Not available", "ta": "தகவல் இல்லை", "tanglish": "Available illa"}[lang]
        addr = profile_answer("address", v, lang).split("\n")
        place = addr[2] if len(addr) > 2 and addr[2].strip() else {"en": "Not available", "ta": "தகவல் இல்லை", "tanglish": "Available illa"}[lang]
        langs = {"en": "Tamil and English", "ta": "தமிழ் மற்றும் ஆங்கிலம்", "tanglish": "Tamil and English"}[lang]
        ok = (v.get("status") or "").lower() == "verified"
        today = profile_answer("day_today", v, lang)
        st = {"en": "Verified ✅" if ok else "Not verified yet", "ta": "சரிபார்க்கப்பட்டது ✅" if ok else "இன்னும் சரிபார்க்கப்படவில்லை",
              "tanglish": "Verified ✅" if ok else "Innum verify aagala"}[lang]
        rows = {"en": [("Shop Name", shop_name), ("Restaurant Type / Cuisine", cuisine), ("Location / Address", place),
                       ("Supported Languages", langs), ("Status", st), ("Today", today)],
                "ta": [("கடை பெயர்", shop_name), ("உணவக வகை", cuisine), ("இடம் / முகவரி", place),
                       ("ஆதரிக்கப்படும் மொழிகள்", langs), ("நிலை", st), ("இன்று", today)],
                "tanglish": [("Shop Name", shop_name), ("Restaurant Type / Cuisine", cuisine), ("Address", place),
                             ("Supported Languages", langs), ("Status", st), ("Inniku", today)]}[lang]
        head = {"en": f"Here are your shop details - {name}:", "ta": f"உங்கள் கடை விவரங்கள் - {name}:",
                "tanglish": f"Unga kadai details - {name}:"}[lang]
        return head + "\n" + "\n".join(f"- {k}: {x}" for k, x in rows)
    if key == "name":
        return {"en": f"Your business name is {name}.", "ta": f"உங்கள் வணிகப் பெயர்: {name}.",
                "tanglish": f"Unga business peyar: {name}."}[lang]
    if key == "category":
        cat = v.get("business_category") or "-"
        return {"en": f"Your business category is {cat}.", "ta": f"உங்கள் வணிக வகை: {cat}.",
                "tanglish": f"Unga business category: {cat}."}[lang]
    if key == "status":
        ok = (v.get("status") or "").lower() == "verified"
        return {"en": f"Your business is {'verified' if ok else 'not verified yet'}.",
                "ta": f"உங்கள் வணிகம் {'சரிபார்க்கப்பட்டது' if ok else 'இன்னும் சரிபார்க்கப்படவில்லை'}.",
                "tanglish": f"Unga business {'verified aagiduchu' if ok else 'innum verify aagala'}."}[lang]
    return ""


# Fixed sentences for single-number answers (column name -> wording), so no model wording is needed.
COUNT_SENTENCES = {
    "menu_items": {"en": "You have {n} dishes in your menu.", "ta": "உங்கள் மெனுவில் {n} உணவுகள் உள்ளன.",
                   "tanglish": "Unga menu la {n} dishes irukku."},
    "dishes_without_description": {"en": "{n} dishes have no description.", "ta": "{n} உணவுகளுக்கு விளக்கம் இல்லை.",
                                   "tanglish": "{n} dishes ku description illa."},
    "good_reviews": {"en": "{n} good reviews (4 or 5 stars).", "ta": "{n} நல்ல ரிவ்யூக்கள் (4 அல்லது 5 நட்சத்திரம்).",
                     "tanglish": "{n} nalla reviews irukku (4 illa 5 star)."},
    "out_of_stock_dishes": {"en": "{n} dishes are out of stock.", "ta": "{n} உணவுகள் ஸ்டாக்கில் இல்லை.",
                            "tanglish": "{n} dishes stock la illa."},
    "staff": {"en": "You have {n} staff.", "ta": "உங்களிடம் {n} ஊழியர்கள் உள்ளனர்.",
              "tanglish": "Unga kitta {n} staff irukkanga."},
    "reviews": {"en": "You have {n} reviews.", "ta": "உங்களுக்கு {n} ரிவ்யூக்கள் உள்ளன.",
                "tanglish": "Ungalukku {n} reviews irukku."},
    "avg_rating": {"en": "Your average rating is {n} out of 5.", "ta": "உங்கள் சராசரி மதிப்பீடு 5-க்கு {n}.",
                   "tanglish": "Unga average rating 5 ku {n}."},
    "job_posts": {"en": "You have posted {n} jobs.", "ta": "நீங்கள் {n} வேலைகளைப் பதிவிட்டுள்ளீர்கள்.",
                  "tanglish": "Neenga {n} jobs post panni irukeenga."},
    "open_jobs": {"en": "{n} of them are open.", "ta": "அவற்றில் {n} திறந்த நிலையில் உள்ளன.",
                  "tanglish": "Athula {n} open ah irukku."},
    "applicants": {"en": "You have {n} applicants.", "ta": "உங்களுக்கு {n} விண்ணப்பதாரர்கள் உள்ளனர்.",
                   "tanglish": "Ungalukku {n} applicants irukkanga."},
    "hired": {"en": "{n} of them were hired.", "ta": "அவர்களில் {n} பேர் பணியமர்த்தப்பட்டனர்.",
              "tanglish": "Athula {n} per hire aanaanga."},
    "offers": {"en": "You have {n} offers.", "ta": "உங்களுக்கு {n} ஆஃபர்கள் உள்ளன.",
               "tanglish": "Ungalukku {n} offers irukku."},
    "followers": {"en": "You have {n} followers.", "ta": "உங்களுக்கு {n} பின்தொடர்பவர்கள் உள்ளனர்.",
                  "tanglish": "Ungalukku {n} followers irukkanga."},
    "profile_visits": {"en": "Your profile was visited {n} times.", "ta": "உங்கள் சுயவிவரம் {n} முறை பார்க்கப்பட்டது.",
                       "tanglish": "Unga profile ah {n} thadava paathurukkanga."},
    # ---- extended ----
    "bills_counted": {"en": "Based on {n} paid bills,", "ta": "{n} பில்களின் அடிப்படையில்,",
                      "tanglish": "{n} paid bills vechu,"},
    "avg_bill": {"en": "your average bill is Rs.{n}.", "ta": "உங்கள் சராசரி பில் ரூ.{n}.",
                 "tanglish": "unga average bill Rs.{n}."},
    "pending_bills": {"en": "You have {n} pending (unpaid) bills,", "ta": "உங்களுக்கு {n} நிலுவை பில்கள் உள்ளன,",
                      "tanglish": "Ungalukku {n} pending bills irukku,"},
    "pending_amount": {"en": "worth Rs.{n} in total.", "ta": "மொத்தம் ரூ.{n}.", "tanglish": "motham Rs.{n}."},
    "missed_calls": {"en": "{n} candidate calls were missed, declined or cancelled.",
                     "ta": "{n} அழைப்புகள் தவறிய / நிராகரிக்கப்பட்ட / ரத்து செய்யப்பட்டவை.",
                     "tanglish": "{n} calls missed / decline / cancel aagirukku."},
    "bad_reviews": {"en": "You have {n} bad reviews (1-2 stars).", "ta": "உங்களுக்கு {n} மோசமான ரிவ்யூக்கள் (1-2 நட்சத்திரம்) உள்ளன.",
                    "tanglish": "Ungalukku {n} bad reviews (1-2 star) irukku."},
    "shortlisted_applicants": {"en": "{n} applicants are shortlisted.", "ta": "{n} விண்ணப்பதாரர்கள் தேர்வுப் பட்டியலில் உள்ளனர்.",
                               "tanglish": "{n} applicants shortlist aagirukkanga."},
    "hired_applicants": {"en": "{n} applicants were hired.", "ta": "{n} விண்ணப்பதாரர்கள் பணியமர்த்தப்பட்டனர்.",
                         "tanglish": "{n} applicants hire aagirukkanga."},
    "rejected_applicants": {"en": "{n} applicants were rejected.", "ta": "{n} விண்ணப்பதாரர்கள் நிராகரிக்கப்பட்டனர்.",
                            "tanglish": "{n} applicants reject aagirukkanga."},
    "applied_applicants": {"en": "{n} applications are new (not yet reviewed).", "ta": "{n} புதிய விண்ணப்பங்கள் உள்ளன.",
                           "tanglish": "{n} puthu applications irukku."},
    "posts": {"en": "You have {n} posts", "ta": "உங்களுக்கு {n} போஸ்ட்கள் உள்ளன", "tanglish": "Ungalukku {n} posts irukku"},
    "videos": {"en": "({n} videos,", "ta": "({n} வீடியோ,", "tanglish": "({n} videos,"},
    "posters": {"en": "{n} posters).", "ta": "{n} போஸ்டர்).", "tanglish": "{n} posters)."},
    "views": {"en": "Total views: {n},", "ta": "மொத்த பார்வைகள்: {n},", "tanglish": "Motham views: {n},"},
    "likes": {"en": "likes: {n}.", "ta": "லைக்குகள்: {n}.", "tanglish": "likes: {n}."},
    "walkins": {"en": "{n} customers walked in (recorded walk-ins).", "ta": "{n} வாடிக்கையாளர்கள் நேரில் வந்தனர்.",
                "tanglish": "{n} customers nerla vandhanga."},
    "directions": {"en": "{n} people asked for directions to your shop.", "ta": "{n} பேர் உங்கள் கடைக்கு வழி கேட்டனர்.",
                   "tanglish": "{n} per unga kadaikku direction paathanga."},
    "shares": {"en": "Your shop / posts were shared {n} times.", "ta": "உங்கள் கடை / போஸ்ட்கள் {n} முறை பகிரப்பட்டன.",
               "tanglish": "Unga kadai / posts {n} thadava share aagirukku."},
}
MONEY_COLUMNS = {"avg_bill", "pending_amount"}


def period_label(text: str, lang: str, default: dict) -> str:
    for rx, names in PERIOD_LABELS:
        if re.search(rx, text, re.I):
            return _extra_label(text, lang, names[lang])
    return _extra_label(text, lang, None) or default[lang]


EMPTY_BY_COLUMN = [   # first column of an empty list -> what was not found
    (("product_name", "category_name"), {"en": "No dishes found.", "ta": "உணவுகள் எதுவும் இல்லை.",
                                         "tanglish": "Dishes edhuvum illa."}),
    (("name",), {"en": "No staff found.", "ta": "ஊழியர்கள் யாரும் இல்லை.", "tanglish": "Staff yaarum illa."}),
    (("rating",), {"en": "You have no reviews yet.", "ta": "உங்களுக்கு இன்னும் ரிவ்யூக்கள் இல்லை.",
                   "tanglish": "Ungalukku innum reviews edhuvum illa."}),
    (("job_role",), {"en": "You have not posted any jobs yet.", "ta": "நீங்கள் இன்னும் வேலை எதுவும் பதிவிடவில்லை.",
                     "tanglish": "Neenga innum jobs edhuvum post pannala."}),
    (("offer_type",), {"en": "No offers found.", "ta": "ஆஃபர்கள் எதுவும் இல்லை.", "tanglish": "Offers edhuvum illa."}),
    (("bill_no", "day"), {"en": "No bills found for that period.", "ta": "அந்தக் காலத்தில் பில்கள் இல்லை.",
                          "tanglish": "Antha time la bills edhuvum illa."}),
    (("plan_name",), {"en": "No subscription plan found.", "ta": "சந்தா திட்டம் எதுவும் இல்லை.",
                      "tanglish": "Subscription plan edhuvum illa."}),
]


EMPTY_BY_ANY_COLUMN = [
    ("open_vacancies", {"en": "You have no open jobs now.", "ta": "இப்போது திறந்த வேலைகள் எதுவும் இல்லை.",
                        "tanglish": "Ippo open jobs edhuvum illa."}),
    ("posted_on", {"en": "You have no closed jobs.", "ta": "மூடிய வேலைகள் எதுவும் இல்லை.", "tanglish": "Closed jobs edhuvum illa."}),
    #   # checked first: a column anywhere in the result says what the list was about
    ("plan_type", {"en": "No subscription payments have been recorded yet.",
                   "ta": "சந்தா கட்டணங்கள் எதுவும் பதிவாகவில்லை.", "tanglish": "Subscription payments edhuvum record aagala."}),
    ("bill_no", {"en": "No bills found for that period.", "ta": "அந்தக் காலத்தில் பில்கள் இல்லை.",
                 "tanglish": "Antha time la bills edhuvum illa."}),
    ("purpose", {"en": "No staff payments have been recorded yet.", "ta": "ஊழியர் கட்டணங்கள் எதுவும் பதிவாகவில்லை.",
                 "tanglish": "Staff payments edhuvum record aagala."}),
    ("type", {"en": "No resignations or layoffs.", "ta": "ராஜினாமா அல்லது பணிநீக்கம் எதுவும் இல்லை.",
              "tanglish": "Resign / layoff yaarum illa."}),
    ("interview_at", {"en": "No interviews are scheduled.", "ta": "நேர்காணல்கள் எதுவும் திட்டமிடப்படவில்லை.",
                      "tanglish": "Interview edhuvum schedule aagala."}),
    ("joining_date", {"en": "No joining dates are set.", "ta": "சேரும் தேதிகள் எதுவும் இல்லை.",
                      "tanglish": "Joining date edhuvum set aagala."}),
    ("leave_reason", {"en": "Nobody is on leave for that period.", "ta": "அந்த நேரத்துல யாரும் லீவ்ல இல்ல பாஸ்.",
                      "tanglish": "Andha samayathula yaarum leave la illa boss."}),
    ("unpaid_days", {"en": "All attendance days have been paid.", "ta": "வந்த எல்லா நாளுக்கும் சம்பளம் குடுத்தாச்சு பாஸ்.",
                     "tanglish": "Vandha ella naalukkum salary kuduthaachu boss."}),
    ("present_days", {"en": "No attendance records for that period.", "ta": "அந்த நேரத்துக்கு அட்டென்டன்ஸ் எதுவும் போடல பாஸ்.",
                      "tanglish": "Andha samayathukku attendance edhuvum podala boss."}),
    ("selection_status", {"en": "No applicants with that status.", "ta": "அந்த நிலையில் விண்ணப்பதாரர்கள் இல்லை.",
                          "tanglish": "Antha status la applicants yaarum illa."}),
    ("post_no", {"en": "You have no posts yet.", "ta": "உங்களுக்கு இன்னும் போஸ்ட்கள் இல்லை.",
                 "tanglish": "Ungalukku innum posts edhuvum illa."}),
    ("status", {"en": "No candidate calls yet.", "ta": "இன்னும் அழைப்புகள் இல்லை.", "tanglish": "Innum calls edhuvum illa."}),
    ("staff_type", {"en": "You have no staff.", "ta": "உங்களிடம் ஊழியர்கள் இல்லை.", "tanglish": "Unga kitta staff yaarum illa."}),
    ("payment_method", {"en": "No paid bills for that period.", "ta": "அந்தக் காலத்தில் பணம் செலுத்திய பில்கள் இல்லை.",
                        "tanglish": "Antha time la paid bills edhuvum illa."}),
    ("order_source", {"en": "No paid bills for that period.", "ta": "அந்தக் காலத்தில் பணம் செலுத்திய பில்கள் இல்லை.",
                      "tanglish": "Antha time la paid bills edhuvum illa."}),
]


def empty_sentence(cols: list[str], lang: str) -> str:
    for col, text in EMPTY_BY_ANY_COLUMN:
        if col in cols:
            return text[lang]
    first = cols[0] if cols else ""
    if first == "name" and len(cols) > 1 and cols[1] == "job_role":
        return {"en": "No applicants yet.", "ta": "இன்னும் விண்ணப்பதாரர்கள் இல்லை.",
                "tanglish": "Innum applicants yaarum illa."}[lang]
    if first == "name" and "attendance_date" in cols:
        return {"en": "No attendance records for that day.", "ta": "அந்த நாளுக்கு வருகைப் பதிவு இல்லை.",
                "tanglish": "Antha naal ku attendance edhuvum illa."}[lang]
    for names, text in EMPTY_BY_COLUMN:
        if first in names:
            return text[lang]
    return {"en": "No matching records were found.", "ta": "பொருந்தும் பதிவுகள் எதுவும் இல்லை.",
            "tanglish": "Match aagura records edhuvum illa."}[lang]


def count_sentence(cols: list[str], row: tuple, lang: str) -> str | None:
    """Fixed wording when every column of a one-row result has a sentence; else None."""
    if not cols or any(c not in COUNT_SENTENCES for c in cols):
        return None
    out = []
    for c, v in zip(cols, row):
        if v in (None, "NULL"):
            if c == "avg_rating":
                return {"en": "You have no reviews yet.", "ta": "உங்களுக்கு இன்னும் ரிவ்யூக்கள் இல்லை.",
                        "tanglish": "Ungalukku innum reviews edhuvum illa."}[lang]
            v = "0"
        n = f"{float(v):g}" if re.fullmatch(r"-?\d+(\.\d+)?", str(v)) else v
        if c in MONEY_COLUMNS and re.fullmatch(r"-?\d+(\.\d+)?", str(v)):
            f = float(v)
            n = f"{f:,.0f}" if f == int(f) else f"{f:,.2f}"
        s = COUNT_SENTENCES[c][lang].format(n=n)
        if lang == "en" and n == "1":   # "1 dishes" -> "1 dish"
            s = re.sub(r"\b1 (dishes|reviews|jobs|applicants|offers|followers|staff)\b",
                       lambda m: "1 " + {"dishes": "dish", "staff": "staff"}.get(m.group(1), m.group(1)[:-1]), s)
            s = s.replace("1 times", "1 time").replace("1 dish are", "1 dish is").replace("1 of them were", "1 of them was")
        out.append(s)
    return " ".join(out)


def _limit(text: str, default: int, any_number: bool = False) -> int:
    m = TOP_N.search(text) or (re.search(r"\b(\d{1,2})\b", text) if any_number else None)
    return max(1, min(50, int(m.group(1)))) if m else default


def _wants_list(text: str) -> bool:
    """A count unless they clearly ask to see the items ('60 dish list panni tha' = list)."""
    if re.search(r"\b(evlo|evalo|ethana|enthana|ethna|how many)\s*(peru|per|members?|people)\b|எத்தனை பேர்", text, re.I):
        return False                      # "staff evlo peru" = how many people, not their names
    if EXPLICIT_LIST.search(text):
        return True
    return bool(LIST.search(text)) and not COUNT.search(text)


# ======================================================================= extended vendor / HR questions
HELP = _rx(r"\b(help|what\s+(?:questions?\s+)?can\s+(?:i|you)\s+ask|what (all )?can you (do|tell|answer)|what do you do|what all can i ask|"
           r"(?:now\s+)?i\s+(?:have\s+)?got\s+(?:any\s+)?questions?|"
           r"enna ellam kek\w*|enna lam kek\w*|ennalam kek\w*|enna enna kek\w*|enna kekkalam|enna panna mudiyum|enna ellam panna mudiyum|"
           r"nee enna pannuv\w*|unnala enna panna mudiyum|"
           r"enna help pannuva|enna (ellam |lam )?theriyum|enna therinjukkalam|options|features|"
           r"(?:unkitta|un\s*kitta|onkitta)\s+(?:naa\s+|naan\s+)?.*(?:vishayam|kelvi|question|enna).*(?:kettukalam|kekalam|kekka|ketka|mudiyum)|"
           r"(enna|edhu|ethu|what|which)\s+(\w+\s+)?(q\w*st\w*n\w*|kelvi\w*)|kek\w*\s+mudiyum\w*|kekk?a\s+mudiyum|kek[ea]*l[ae]*m\w*)\b|"
           r"என்ன\s*(?:வெல்லாம்|எல்லாம்|என்ன|லாம்)?\s*(?:கேட்க|கேக்க)\S*|என்னெல்லாம்\s*(?:கேட்க|கேக்க)\S*|உதவி|கேள்விகள்\S*\s*.*(?:கேட்க|கேக்க)\S*|"
           r"உன்கிட்ட\s*(?:நான்\s*)?(?:என்னென்ன|என்ன\s*என்ன|விஷயம்).*(?:கேட்க|கேக்க)?|உன்கிட்ட\s*என்னென்ன\b|நீ\s*என்ன\s*(?:வெல்லாம்|எல்லாம்)?\s*(?:பண்ணுவ|செய்வ|பண்ண\s*முடியும்)|பண்ண\s*முடியும்")
# clearly off-topic: refused at once, never sent to the model (the model is not consistent about these)
OFF_TOPIC = _rx(r"\b(poem|poetry|kavithai|kavidhai|joke|jokes|story|kadhai|kathai|song|paattu|paatu|movie|movies|"
                r"padam|cricket|ipl|match score|football|weather|mazhai|news|politics|election|horoscope|"
                r"recipe for|translate|homework|code|python|javascript|girlfriend|boyfriend|love letter)\b|"
                # general knowledge: never shop data, whatever model is installed
                r"\b(who\s+won|the\s+match|match\s+(result|score)|world\s+cup|capital\s+of|prime\s+minister|"
                r"chief\s+minister|president\s+of|share\s+market|stock\s+market|bitcoin|gold\s+rate)\b|"
                r"கவிதை|பாட்டு|கதை|சினிமா|கிரிக்கெட்")
NOT_STORED = [
    (_rx(r"\bnon[\s-]?veg\b"), "veg / non-veg"),
    (_rx(r"\b(kadai|shop|business|hotel|en|my)\s+(oda\s+)?((phone|mobile|contact)\s*(number|no)?|number)\b"), "shop phone number"),
    (_rx(r"\b(profit|loss|labam|nashtam|margin)\b|லாபம்|நஷ்டம்"), "profit / loss"),
    (_rx(r"\b(expenses?|selavu|spending|rent|electricity|current bill|gas)\b|செலவு"), "expense"),
    (_rx(r"\b(inventory|stock (count|quantity|level)|raw material|how much stock|evlo stock)\b|சரக்கு"), "stock quantity"),
    (_rx(r"\b(customer|customers)\b.*\b(phone|number|mobile|contact|email)\b"), "customer contact"),
    (_rx(r"\b(phone|mobile|contact)\s*(numbers?|no|num)\b"), "phone number"),
    # licences, tax and bank details are not kept in the app: a fixed honest answer, never a model guess
    (_rx(r"\b(fssai|trade\s*licen[cs]e|food\s*licen[cs]e|licen[cs]e)\b|உரிமம்|லைசென்ஸ்"), "licence"),
    (_rx(r"\b(gst|gstin|tax\s*(number|no|registration))\b|ஜிஎஸ்டி|ஜி\.எஸ்\.டி"), "GST / tax"),
    (_rx(r"\b(bank\s*(account|details?|a/c)|ifsc|account\s*(number|no))\b|வங்கி\s*கணக்கு"), "bank account"),
]
COMPARE = _rx(r"\b(compare|comparison|vs|versus|ompare|matrum pona|difference|diff|different|differ|vidhyasam|"
              r"vithiyasam|vithyasam|vidhiyasam|verupadu)\b|ஒப்பிடு|ஒப்பீடு|வித்தியாசம்|வேறுபாடு")
# where a second period starts when there is no "vs" between them: "pona maasam indha maasam evlo difference"
_PERIOD_START = re.compile(r"(?=\b(?:this|last|previous|indha|intha|pona|pōna|today|inniku|innaiku|yesterday|nethu|"
                           r"neththu)\b)", re.I)
TOP_SELL = _rx(r"\b(top|best|most|adhigam|adhigama|athigam|nalla)\s*(selling|sold|ordered|vith\w*|vik\w*|order\w*)\b|"
               r"\bbest\s*-?\s*sellers?\b|\bbestsellers?\b|"           # "best seller enna": what sells most (bills)
               r"\b(popular|famous)\s*(dish|dishes|items?|food)\b|\btop\s+(\d+\s+)?(dish|dishes|items?|foods?)\b|"
               r"\b(dish|dishes|items?)\b.*\b(romba|nalla)\s+(nalla\s+)?(pogu\w*|poyi\w*|odu\w*)\b|அதிகம் விற்ற|சிறந்த விற்பனை|"
               # what customers like most = what sells most: "which items do customers like the most",
               # "customer favorite items", "most liked dishes", "customers ku romba pidicha dish"
               r"\b(customers?|people|makkal|janam)\b.{0,30}\b(like|likes|love|loves|prefer|prefers|enjoy|want|pidi\w*|"
               r"virumb\w*)\b.{0,20}\b(most|more|the\s+most|adhigam|romba)\b|"
               r"\b(most|mostly)\s+(liked|loved|preferred|wanted|demanded)\b|"
               r"\b(favou?rites?|fav|pidicha|pidikkum)\s*(dish|dishes|items?|foods?)\b|"
               r"\b(customers?'?s?|people'?s?)\s+(favou?rites?|fav|choice|pick)\b|"
               r"\b(romba|adhigam)\s+pidi\w*\s*(dish|dishes|items?|food|saapadu)\b|"
               r"வாடிக்கையாளர்.{0,20}(விரும்ப|பிடித்த)|அதிகம் விரும்ப|பிடித்த\s*உணவு")
LEAST_SELL = _rx(r"\b(least|kammi|kammiya|kuraivaa?)\s*(selling|sold|ordered|vith\w*|vik\w*)\b|\bslow moving\b|"
                 r"\b(not|n't|isnt|doesnt)\s+(selling|sold|sell)\b|\bnobody\s+(buys|orders)\b|\byaarum\s+vaang\w*|"
                 r"\bvaangaadh\w*|\bvikkaadh\w*|\byaarum\s+orders?\s+pann?ala\b|கம்மியா\s*விக்\S*|"
                 r"குறைவாக விற்ற")
AVG_BILL = _rx(r"\b(average|avg|sarasari)\s*(bill|order|sale|ticket)s?\b|\bbill average\b|சராசரி பில்")
BIG_BILL = _rx(r"\b(costly|costliest|biggest|highest|largest|max(imum)?|periya|top)\s*(bill|order)s?\b|பெரிய பில்")
PAY_METHOD = _rx(r"\b(cash|upi|gpay|g pay|phonepe|online payment|card|payment method|payment mode|payment type)\b|"
                 r"ரொக்கம்|யுபிஐ|கட்டண முறை")
ORDER_SOURCE = _rx(r"\b(qr|counter|order source|order type|scan)\b")
PENDING = _rx(r"\b(pending|unpaid|not paid|balance|baaki|baki|bakki|nilu\w*|kaasu varala|varala kaasu)\b|நிலுவை|பாக்கி|பெண்டிங்")
BILL_NO = _rx(r"\bbills?\s*(?:number|no\.?|num|id|#)\s*(\d+)\b|\bbill\s+#?(\d+)\s*(?:details?|enna|kaattu)")
RECENT_BILL = _rx(r"\b(?:last|latest|kadaisi\w*)\s+(?:(\d{1,2})\s+)?(bills?|orders?)\b")
FUTURE = _rx(r"\b(tomorrow|naalaiku|nalaiku|naalaikku|next (?:week|month|year)|adutha\s+(?:vaaram|maasam|varusam|naal))\b|நாளை|அடுத்த")
GOOD_REV = _rx(r"\b(good|positive|best|nalla|super)\b|நல்ல")
TOP_REVENUE = _rx(r"\b(adhigam\w*|athigam\w*|most|highest|top)\b.*\b(kaasu|panam|revenue|income|amount|money|laabam)\b.*\b(dish|dishes|items?)\b|"
                  r"\b(dish|dishes|items?)\b.*\b(adhigam\w*|athigam\w*|most|highest)\b.*\b(kaasu|panam|revenue|income|amount|money)\b")
CANCELLED = _rx(r"\b(cancel\w*|refund\w*|failed)\b|ரத்து")
PEAK_HOUR = _rx(r"\b(endha|entha|enda|which|what)\s*(time|neram|hour)\b|\bpeak\s*(time|hours?)\b|\bbusy\s*(time|hours?|neram)\b|"
                r"\brush\s*(time|hours?)\b|எந்த நேர")
DAY_AVG = _rx(r"(?=.*\b(average|avg|sarasari)\b|.*சராசரி)(?=.*\b(per day|daily|a day|each day|oru naal\w*|naal ku|naalaiku oru|day ku|dhinamum)\b|"
              r".*(ஒரு நாள|தினசரி|தினமும்))")
SOLD = _rx(r"\b(vith\w*|vikk\w*|vikku\w*|sold|sell|selling|sales?|orders?|ordered|poch\w*|poyi\w*)\b|விற்ற|விற்பனை|வித்த")
TOP_CUSTOMER = _rx(r"\b(top|best|regular|frequent|adhigam\w*)\s+(vandha\s+)?customers?\b|\b(yaaru|yaar|who)\b.*\b(vaang\w*|bought|buys?|ordered)\b|"
                   r"\bcustomers?\s+(names?|list|peru|peyar)\b")
BEST_DAY = _rx(r"\b(adhigam\w*|athigam\w*|romba)\s+(sales?|vyabaram|vyaparam|orders?|bills?)\b.*\b(naal|day|date)\b|"
               r"\b(best|busiest|highest|top)\s*(sales\s*)?days?\b|\b(endha|entha|which)\s*(naal|day|date)\b|"
               r"எந்த நாள்")
PRICE_OF = _rx(r"\b(price|prices|vilai|rate|cost|evlo|how much)\b|விலை|எவ்வளவு")
STAFF_UNPAID = _rx(r"\b(unpaid|not paid|pending|kudukkala|kudukkadha|kudukkatha|kodukala|balance)\b|கொடுக்காத|நிலுவை")
SALARYISH = _rx(r"\b(salary|salaries|sambalam|pay|wages?|attendance|days)\b|சம்பள|வருகை")
PERSONISH = _rx(r"\b(salary|sambalam|attendance|details?|history|profile|record|role|days|naal|leave|vandh\w*|vanth\w*|came|present|"
                r"absent|work\w*|velai|about|pathi)\b|சம்பள|வருகை|விவர|விடுப்பு|நாள்|டீடெயில்ஸ்|டீடைல்ஸ்|அட்டென்டன்ஸ்|ஹிஸ்டரி|பற்றி|பத்தி")
# "cash vs upi evlo vandhuchu", "adhigam sales aana naal": money in / sales days, not one staff member's details
NOT_STAFF_MONEY = _rx(r"\b(cash|upi|gpay|phonepe|card|online|sales?|bills?|revenue|vyabaram|orders?)\b|விற்பனை|பில்")
TOTAL_SALARY = _rx(r"\b(total|motham|selavu|expense|cost|overall|ellarukum)\b.*\b(salary|salaries|sambalam)\b|"
                   r"\b(salary|salaries|sambalam)\b.*\b(total|motham|selavu|expense|cost|overall)\b|மொத்த சம்பள")
STAFF_TYPE = _rx(r"\b(own staff|ziddu staff|staff type|own vs ziddu|ziddu vs own|types? of staff)\b")
STAFF_PAYMENTS = _rx(r"\b(payment history|salary paid|paid salary|staff payments?|salary payments?|kuduthathu|"
                     r"koduthathu|kudutha|kodutha|advance)\b|கொடுத்த சம்பள|சம்பளம் கொடுத்த")
RESIGN = _rx(r"\b(resign\w*|layoffs?|laid off|fired|quit|left the job|vittu pon\w*|velai vittu)\b|ராஜினாமா|பணிநீக்க")
ABSENT = _rx(r"\b(absent|varala|varalai|varalaya|not come|didn'?t come|did not come|missing)\b|வரவில்லை|வரல")
# "came / present / coming" today: வந்து இருக்கிறான், வந்திருக்கிறார்கள், vanthurukanga, coming our shop
PRESENT_WORD = _rx(r"\b(came|come|coming|comes|present|reported|turned\s+up|vandh\w*|vanth\w*|vant\w*|vandhurukk?\w*)\b|"
                   r"வந்து|வந்திருக்க\S*|வந்தா\S*|வந்தார்\S*|வந்தன\S*|வருகை\s*தந்த")
# people only: "vandhanga / vanthurukanga" (they came), never "vandhuchu" (money came in: "cash vs upi evlo vandhuchu")
ATTENDANCE_DAY = _rx(r"\b(attendance|present|came|coming|(?:vandh|vanth|vant)\w*(?:anga|aanga|kanga|ngaa?|kaanga))\b|"
                     r"வருகை|வந்து\s*இருக்கிற\S*|வந்திருக்க\S*|வந்தா(?:ங்க|ர்)\S*|வந்தார்\S*|வந்தன\S*")
# a period / ranking, not one day: "attendance this month", "who came most days", "ethana naal vandhanga"
ATTENDANCE_PERIOD = _rx(r"\b(month|maasam|week|vaaram|year|days|naal|naatkal|most|least|always|never|late|regular|"
                        r"times|thadava|percentage|%)\b|மாத|வார|நாட்கள்|அதிக|குறைவ|தாமத")
LEAVE = _rx(r"\b(leave|leaves|lev|on leave)\b|விடுப்பு|லீவ்")
ATT_REPORT = _rx(r"\b(attendance)\s*(report|summary|details|list)?\b|வருகை")
PER_JOB = _rx(r"\b(per job|each job|job ?wise|endha job|entha job|which job|every job)\b|வேலை வாரியாக")
APP_STATUS = [("shortlisted", _rx(r"\bshort ?list\w*\b|தேர்வான")), ("hired", _rx(r"\b(hired|hire|selected|select)\b|தேர்ந்தெடுக்கப்பட்ட")),
              ("rejected", _rx(r"\breject\w*\b|நிராகரி")), ("applied", _rx(r"\b(applied|new applications?)\b"))]
INTERVIEW = _rx(r"\binterviews?\b|நேர்காணல்")
JOINING = _rx(r"\b(joining|join|joined|joins)\b|சேர்ந்த|சேரும்")
CALLS = _rx(r"\b(calls?|called|phone calls?)\b|அழைப்பு")
MISSED = _rx(r"\b(missed|miss|declined|cancelled)\b|தவறிய")
BAD_REV = _rx(r"\b(bad|low|negative|poor|worst|1 star|2 star|one star|two star|mosam\w*|kevalam\w*|complaints?)\b|"
              r"மோசமான|குறைந்த மதிப்பீடு")
RATING_BREAK = _rx(r"\b(breakdown|star ?wise|rating ?wise|each rating|per rating|stars?)\b|நட்சத்திர")
POSTS = _rx(r"\b(posts?|reels?|videos?|posters?)\b|போஸ்ட்")
POST_TOP = _rx(r"\b(top|best|most|views?|likes?|popular|adhigam|performance|performing)\b|பார்வை|லைக்")
STAFF_ROLE = _rx(r"\b(manager|cashier|cook|chef|waiter|cleaner|supervisor|helper|(?:biryani |parotta |tea )?master)s?\b")
RECENT = _rx(r"\b(recent\w*|latest|newest|newly|new|last|kadaisi\w*|puthusa|pudhusa|puthu|pudhu)\b|சமீப|கடைசி|புதிய")
AVG_PRICE = _rx(r"\b(average|avg|sarasari)\b.*\b(price|vilai|rate|cost)\b|\b(price|vilai|rate|cost)\b.*\b(average|avg|sarasari)\b|"
                r"சராசரி.*விலை|விலை.*சராசரி")
NO_DESCRIPTION = _rx(r"\bdescription\b.*\b(illa\w*|missing|empty|podala|podatha)\b|\b(without|no|missing)\s+(a\s+)?description\b")
NO_PHOTO = _rx(r"\b(photos?|images?|pictures?|pics?)\b.*\b(illa\w*|missing|podala\w*|podaa?tha\w*|podaa?dha\w*)\b|"
                r"\b(without|no|missing)\s+(an?\s+|any\s+)?(photos?|images?|pictures?|pics?)\b|\b(have|has) no (photos?|images?|pictures?)\b|"
                r"(போட்டோ|படம்|புகைப்படம்)\s*இல்லா")
NO_STOCK = _rx(r"\bstock\s*(la\s*|le\s*)?(illadh?a\w*|illaatha\w*|illaadha\w*|illatha\w*|theerndh\w*|theernth\w*|mudinj\w*)\b|ஸ்டாக்\s*இல்லா")
SAVES = _rx(r"\b(saves?|saved)\b")
TIPS = _rx(r"\b(ideas?|tips?|advice|suggest\w*|yosanai)\b|யோசனை")
REPEAT_CUSTOMER = _rx(r"\b(repeat\w*|returning)\b.*\bcustomers?\b|\bcustomers?\b.*\b(repeat\w*|thirumba\w*|thirumbi\w*|marubadi\w*|again)\b|"
                       r"(மீண்டும்|திரும்ப).*வாடிக்கையாளர்|வாடிக்கையாளர்.*(மீண்டும்|திரும்ப)")
_CAT_WORD = r"(?:categor\w*|catgor\w*|catego\w*|katagir\w*|items?|dishes|menu|varieties)"
SHORT_LIST = re.compile(r"\s*(?:(?:show|list|display|kaattu|kaatu|give)\s+(?:me\s+)?(?:(?:all|my|the|of)\s+)*(?P<a>[^\W\d_]+(?:\s+[^\W\d_]+)?)"
                        rf"(?:\s+{_CAT_WORD})?|(?:show\s+)?(?P<b>[^\W\d_]+(?:\s+[^\W\d_]+)?)\s+(?:{_CAT_WORD}\s+)?list"
                        r"(?:\s+(?:kaattu|kaatu|sollu|tha|kudu|pannu))?)[\s?.!]*", re.I)
HAVE_DISH = _rx(r"\b(irukk?a|irukk?aa|irukk?u\s*thaane?|is there|do (we|i) have|have we got|available ah|kidaikkuma)\b|இருக்கா|கிடைக்குமா")
WALKIN = _rx(r"\b(walk.?ins?|walked in|dine.?in|nerla vandh\w*|nera vandh\w*|nera vanth\w*|direct ah vandh\w*|kadai\w*\s+vandhu\s+saapt\w*|vandhu\s+saapt\w*)\b|நேரில்|நேரா\s*வந்து|வாக்[\s-]?இன்")
DIRECTIONS = _rx(r"\b(directions?|route|map)\b")
SHARES = _rx(r"\b(shares?|shared)\b|பகிர")


# "1000 ku mela", "above 500", "200 rupees ku keela", "under 100", "more than 300"
_GT = r"(?<=ku )(?:adhigam|athigam)a?|mela|melae|meela|above|more\s+than|over|greater\s+than|mel|>|அதிகம்|மேல்"
_LT = r"kulla|kullae|ulla|ulle|within|(?<=ku )kammi(?:ya)?|க்குள்|உள்ளே|keela|keezha|kila|below|under|less\s+than|<|குறைவு|கீழ்"
AMOUNT_FILTER = re.compile(rf"(\d+)\s*(?:rs\.?|rupees?|ruba|ரூ\.?|ரூபாய்)?\s*(?:ku|kku|kum|க்கு)?\s*({_GT}|{_LT})|"
                           rf"\b({_GT}|{_LT})\s*(?:rs\.?|rupees?|ரூ\.?)?\s*(\d+)", re.I)
STAR_FILTER = re.compile(r"\b([1-5])\s*(?:-\s*)?(?:star|stars|ஸ்டார்)|([1-5])\s*நட்சத்திர", re.I)


def amount_filter(text: str):
    """-> ('>' or '<', number) or None."""
    m = AMOUNT_FILTER.search(text)
    if not m:
        return None
    if m.group(1):
        n, word = m.group(1), m.group(2)
    else:
        word, n = m.group(3), m.group(4)
    if re.fullmatch(r"kulla|kullae|ulla|ulle|within|க்குள்|உள்ளே", word.strip(), re.I):
        return "<=", int(n)                          # "100 kulla" includes 100
    op = ">" if re.fullmatch(r"(?:adhigam|athigam)a?|" + _GT, word.strip(), re.I) else "<"
    return op, int(n)


# online = every order that was not taken at the counter (bills.order_source is "qr" or "counter")
ONLINE = _rx(r"\b(online|app\s+vazhiya\w*|app\s+moolama\w*)\b|ஆன்லைன்")
ONLINE_COND = "order_source <> 'counter'"


_MOST = _rx(r"\b(adhigam\w*|athigam\w*|most|highest|maximum|romba|top)\b|அதிக")
_LEAST = _rx(r"\b(kammi\w*|least|lowest|minimum|kuraiv\w*)\b|குறைந்த|குறைவாக")
_CAME = _rx(r"\b(vandh\w*|vanth\w*|present|attendance|came|come)\b|வந்த|வருகை")
# "vanthurakangaa", "vandhurukkanga": people came (not "kaasu vandhuchu")
CAME_PEOPLE = _rx(r"\b(?:vandh|vanth|vant)\w*(?:anga|aanga|kanga)a*\b|\bvanth?aa?ngaa?\b")
_WHO = _rx(r"\b(yaaru|yaar|who|whom|names?|list|endha staff|entha staff|which staff)\b|யார்")
_WORKING = _rx(r"\b(velai|work)\s*(seiy\w*|seyy\w*|pann?ur\w*|panr\w*|paak\w*|pakk\w*|paar\w*)\b|\bworking (for|with|under) (me|us)\b|\bwho (all )?works?\b|வேலை (செய்|பார்)")
_APPLY = _rx(r"\b(apply|applied|applicants?|applications?|candidates?)\b|விண்ணப்ப")


_VISITS = _rx(r"\b(profile|page)\b.*\b(visit\w*|view\w*|paath\w*|paathu\w*|paark\w*|seen|saw)\b|\bprofile\s+(visits?|views?)\b|\bvisitors?\b|"
              r"\bvisits?\b|சுயவிவர பார்வை")
# (HR tab) the job posts live now: "post live aggrichu pakkurthu", "live posts", "open jobs", "active job posts"
LIVE_JOBS = _rx(r"\b(live|active|open|running|current|ippo)\s+(job\s*|velai\s*)?(posts?|jobs?|vacanc\w*|openings?)\b|"
                r"\b(posts?|jobs?|job\s*posts?)\s+(live|active)\b|\bopenings?\b|\bjob\s*posts?\s+(kaattu|enna|list|show|irukk\w*)\b|"
                r"\bshow\s+(my\s+)?job\s*posts\b|\bvacancies\s+(enna|list|kaattu|irukk?\w*)\b")
BANK_BALANCE = _rx(r"\bbank\s*(balance|account|a/?c|la\s+(evlo|ethana|panam|kaasu)|details?|statement)\b|"
                   r"\b(settlement|payout)\s+account\b|வங்கி")
ACCOUNTS_SUMMARY = _rx(r"\b(accounts?|kanakku|kanaku|finance|financial)\s*(summary|report|overview|nilavaram|vivaram)\b|"
                       r"\bkanakku\s+(sollu|kaattu)\b|கணக்கு சுருக்கம்")
PROFIT = _rx(r"\b(profit|profits|laabam|labam|laabham|laba|net\s+income|nashtam|loss|margin)\b|லாபம்|நஷ்டம்")
ACCOUNT_STATUS = _rx(r"^\W*(?:(?:my|en|ennoda|enga|unga)\s+)?(?:account|acc|a/c)\s+(?:status|nilai)(?:\s+(?:enna|what|sollu))?\W*$|"
                     r"^\W*(?:my\s+)?status\s+(?:enna|ena|what|sollu)?\W*$|^\W*(?:is\s+)?my\s+account\s+active\W*$|கணக்கு நிலை")
PROFILE_STATUS = _rx(r"\bprofile\s+(details?|info|information|completeness|complete\w*|status|check)\b|"
                     r"\bprofile\s+(la|il)\s+(enna|ethu|edhu)\s+(update|missing|illa|maathanum)\w*|\bprofile\s+update\b|"
                     r"\blogo\s+(irukk?a|iruka|irukka|set\s+aa?ga?\w*|upload\w*|illa\w*|missing)\b|\b(do\s+i\s+have|is\s+there)\s+a\s+logo\b|"
                     r"^\W*(?:my\s+|en\s+|ennoda\s+)?e-?mail(?:\s+id)?\s+(?:enna|ena|what|irukk?a|sollu)?\W*$|சுயவிவர விவர|"
                     r"^\W*(?:show\s+|check\s+)?(?:my|en|ennoda|enga|namma)\s+(?:shop\s+|kadai\s+)?profile\W*(?:enna|kaattu|check|paaru)?\W*$")
# "my vendor id" / "kadai id" (never "kadai number" = the shop's phone number)
VENDOR_ID = _rx(r"\b(vendor|merchant)\s*(id|i\.d|number|no\.?|code)\b|\b(kadai|shop|store)\s*(id|i\.d)\b|(?:விற்பனையாளர்|வெண்டர்|கடை)\s*(?:எண்|ஐடி|ஐ\.டி)")   # Tamil voice: "வெண்டர் ஐடி"
_MY_PLAN = _rx(r"\b(my|en|ennoda|namma|enga|current|ippo|active)\b|என் ")
_PLAN_TIER = _rx(r"\b(starter|standard|premium|booster|add[ -]?on)\b")


def admin_special(original: str, t: str, tt: str, count_q: bool):
    """Walk-ins, followers, shares, directions, profile visits, plans. None = not one of these."""
    # ---- shares split into shop / posts / offers ("kadai vs post share evlo", "share split sollu") ----
    shop = re.search(r"\b(kadai\w*|shops?|stores?|business|restaurant|hotel|profile|page)\b|கடை", t, re.I)
    if SHARES.search(t) and (re.search(r"\b(split|break ?(up|down)|type ?wise|vagai\w*)\b", t, re.I) or (
            shop and (POSTS.search(t) or OFFERS.search(t)) and re.search(r"\b(vs|versus|and|vida)\b|,", original, re.I))):
        tf = _time_filter(tt, "created_at")
        return ("py", "share_split", {"cond": tf[0] if tf else None})
    # "video limit evlo", "job post limit": what the plan still allows
    if re.search(r"\blimits?\b", t, re.I) and (POSTS.search(t) or JOBS.search(t)):
        return ("py", "plan_left", {})
    # ---- shares of offers ("offer share evlo", "endha offer adhigam share", "offer 92 share evlo", "post vs offer share") ----
    if SHARES.search(t) and OFFERS.search(t):
        num = re.search(r"\boffers?\s*(?:number|no\.?|id|#)?\s*(\d+)\b(?!\s*(?:%|days?|naal|weeks?|months?))", original, re.I)
        tf = _time_filter(tt, "created_at")
        each = not num and (_MOST.search(t) or re.search(r"\b(endha|entha|enda|which|each|list|kaattu|show|wise)\b|எந்த|பட்டியல்|காட்டு", t, re.I))
        return ("py", "offer_shares", {"cond": tf[0] if tf else None, "offer": int(num.group(1)) if num else None, "per_offer": bool(each),
                                       "with_posts": bool(POSTS.search(t) or "போஸ்ட" in t)})
    if OFFERS.search(t) or re.search(r"\b(menu|dish|dishes|staff|salary|bills?)\b", t, re.I) or (
            _GAVE.search(t) and PLAN.search(t)) or re.search(r"\bhistory\b", t, re.I):
        return None
    if re.search(r"\bregist\w*\b|\bziddu (la|app la)\b.*\b(serndh\w*|join\w*)\b|பதிவு செய்த", t, re.I) and not APPLICANTS.search(t):
        return ("py", "registered", {})
    # ---- plans ----
    if PLAN.search(t) or (_PLAN_TIER.search(original) and re.search(r"\bpack\b", t, re.I)):
        if not _PLAN_TIER.search(original) and (JOBS.search(t) or POSTS.search(t)) or re.search(r"\b(limit|left|remaining|baaki|balance|use panna\w*|used)\b|மீதி|பாக்கி", t, re.I):
            return ("py", "plan_left", {})
        price = re.search(r"\b(price|vilai|rate|cost|amount|how much|evlo|cheap\w*|costl\w*|expensive)\b|விலை|எவ்வளவு", t, re.I)
        renew = re.search(r"\b(renew\w*|upgrade|vaang\w*|buy)\b", t, re.I)
        days = 365 if re.search(r"\b(yearly|annual|year|varusa\w*)\b", t, re.I) else 30 if re.search(r"\b(monthly|month|maasa\w*)\b", t, re.I) else 0
        n = re.search(r"\b(\d{1,3})\s*(?:days?|naal)\b", t, re.I)
        days = int(n.group(1)) if n else days
        tier = _PLAN_TIER.search(original)
        rank = "least" if re.search(r"\b(cheap\w*|kammi\w*|lowest)\b|குறைந்த", t, re.I) else \
            "most" if re.search(r"\b(costl\w*|expensive|highest|best|periya|adhigam\w*)\b", t, re.I) else ""
        listing = re.search(r"\bplans\b", t, re.I) and not _MY_PLAN.search(re.sub(r"\bippo\b", " ", original))
        expiry = re.search(r"\b(expir\w*|mudiy\w*|eppo|when)\b", t, re.I)
        if not expiry and (renew or tier or rank or days or listing or (price and not _MY_PLAN.search(original))):
            return ("py", "plan_list", {"days": days, "tier": re.sub(r"[ -]", "_", tier.group(1).lower()).replace("addon", "add_on") if tier else "",
                                        "rank": rank})
        return None
    # ---- shares of posts only ("post share evlo", "endha post adhigam share", "post 89 share evlo") ----
    if SHARES.search(t) and (POSTS.search(t) or re.search(r"போஸ்ட|வீடியோ|ரீல்", t)) and not re.search(r"\b(views?|likes?|comments?|saves?)\b|பார்வை|லைக்", t, re.I):
        num = re.search(r"\bposts?\s*(?:number|no\.?|id|#)?\s*(\d+)\b(?!\s*(?:days?|naal|weeks?|months?))", original, re.I)
        tf = _time_filter(tt, "created_at")
        per_post = not num and (_MOST.search(t) or re.search(r"\b(endha|entha|enda|which|each|list|kaattu|show|wise)\b|எந்த|பட்டியல்|காட்டு", t, re.I))
        video = re.search(r"\b(videos?|reels?)\b|வீடியோ|ரீல்", t, re.I)
        poster = re.search(r"\bposters?\b|போஸ்டர்", t, re.I)
        kind = "both" if video and poster else "video" if video else "poster" if poster else ""
        return ("py", "post_shares", {"cond": tf[0] if tf else None, "post": int(num.group(1)) if num else None, "per_post": bool(per_post),
                                      "kind": kind})
    # ---- customer activity ----
    kind = "walkin" if WALKIN.search(t) else "vendor_profile_visits" if _VISITS.search(t) else \
        "follows" if re.search(r"\bfollow\w*\b|பின்தொடர்", t, re.I) else "shares" if SHARES.search(t) and not POSTS.search(t) else \
        "get_direction" if DIRECTIONS.search(t) and (count_q or re.search(r"paath\w*|kett\w*|asked|last|list", t, re.I)) else None
    if not kind:
        return None
    if kind == "shares" and shop:                            # "kadai share evlo": the shop itself, not its posts / offers
        kind = "shop_shares"
    if WALKIN.search(t) and re.search(r"\bfollow\w*\b|பின்தொடர்", t, re.I):      # "follower vs walk-in"
        tf = _time_filter(tt, "created_at")
        return ("py", "activity", {"kind": "follows", "mode": "both", "cond": tf[0] if tf else None, "periods": []})
    periods = {}
    for p in re.split(r"\bvs\b\.?|\bversus\b|\band\b|\bvida\b|,|&", tt, flags=re.I):
        c = _time_filter(p, "created_at")
        if c:
            periods.setdefault(c[0], p)
    tf = _time_filter(tt, "created_at")
    mode = "compare" if len(periods) == 2 else \
        "best" if re.search(r"\b(naal|day|date)\b|நாள்", t, re.I) and _MOST.search(t) else \
        "peak" if PEAK_HOUR.search(t) else \
        "months" if re.search(r"\b(month ?wise|maasa vaari\w*|increas\w*|growth|valar\w*|kooduthu|koodiruk\w*)\b", t, re.I) else \
        "names" if re.search(r"\b(yaaru|yaar|who|names?|peyar)\b|யார்", t, re.I) and not count_q else \
        "last" if re.search(r"\b(last|latest|kadaisi\w*|recent\w*)\b", t, re.I) and not tf and not count_q else \
        "list" if re.search(r"\b(list|details?|dates?|kaattu|show)\b|பட்டியல்|காட்டு", t, re.I) and not count_q else "count"
    if mode == "count" and kind == "follows" and not tf:
        return None                                          # followers + profile visits together
    return ("py", "activity", {"kind": kind, "mode": mode, "cond": tf[0] if tf else None, "periods": list(periods.items())})


_SALARY = _rx(r"\b(salary|salaries|sambalam|wages?)\b|சம்பள")
_DUE = _rx(r"\b(unpaid|not paid|pending|baaki|baki|bakki|balance|due|dues|owe|owed|kudukkala|kudukala|kudukkadha|kudukkatha|kodukala|nilu\w*)\b|"
           r"கொடுக்காத|கொடுக்கல|நிலுவை|பாக்கி")
_TO_PAY = _rx(r"\b(podanum|poda\s+venum|podanuma|pottu\s+vidanum|tharanum|tharanuma|taranum|kudukk?anum|kodukk?anum|kudukk?a\s+venum|have to (pay|give)|should i pay|need to pay)\b|கொடுக்க வேண்டும்|தரணும்")
_GAVE = _rx(r"\b(kuduth\w*|koduth\w*|kudutt\w*|paid|given|settled?|pottach\w*|katin\w*|kattin\w*|kattit\w*|spent)\b|கொடுத்த")
_BIGGEST = _rx(r"\b(periya|biggest|highest|largest|maximum|max|adhigam\w*|athigam\w*|top)\b|பெரிய|அதிக")
_OLDEST = _rx(r"\b(oldest|old|pazhaya|palaya|romba naal\w*)\b|பழைய")


def accounting_special(original: str, t: str, tt: str, count_q: bool, skip=()):
    """Salary dues, salary by role / type, one payment method, filtered pending bills. None = not one of these."""
    if any(rx.search(t) for rx in (JOBS, APPLICANTS, OFFERS, POSTS, REVIEWS)):
        return None
    af = amount_filter(original)
    salary = bool(_SALARY.search(t))
    days = bool(re.search(r"\b(days?|naal|attendance)\b|நாட்|நாள்|வருகை", t, re.I))
    if re.search(r"\bziddu\b", t, re.I) and (_GAVE.search(t) or re.search(r"\bpay\w*\b|\bkatt\w*", t, re.I)) \
            and re.search(r"\b(kaasu|panam|amount|money|payments?|evlo|how much|total)\b", t, re.I) \
            and not (STAFF.search(t) or salary):
        return ("py", "paid_to_ziddu", {})
    # "staff ku evlo kuduthom": what was paid to staff through Ziddu (any purpose)
    if STAFF.search(t) and _GAVE.search(t) and re.search(r"\b(evlo|evalo|how much|total|motham|kaasu|panam|amount|money)\b|எவ்வளவு|பணம்", t, re.I) \
            and not (salary or days or PENDING.search(t) or _DUE.search(t) or LEAVE.search(t) or ATTENDANCE.search(t) or PLAN.search(t)
                     or re.search(r"\bhistory\b", t, re.I)):
        pcond = _time_filter(tt, "COALESCE(p.paid_at + INTERVAL 330 MINUTE, p.created_at)")
        return ("py", "staff_paid_total", {"cond": pcond[0] if pcond else None})
    # ---- pending bills with a condition ----
    if PENDING.search(t) and not (salary or STAFF.search(t) or ATTENDANCE.search(t)) and (af or _BIGGEST.search(t) or _OLDEST.search(t)):
        tf = _time_filter(tt, "created_at")
        where = "payment_status = 'pending'" + (f" AND total_price {af[0]} {af[1]}" if af else "") + (f" AND {tf[0]}" if tf else "")
        if af and count_q:
            return f"SELECT COUNT(*) AS pending_bills, COALESCE(SUM(total_price), 0) AS pending_amount FROM bills WHERE {where}"
        order = "created_at ASC" if _OLDEST.search(t) else "total_price DESC"
        return (f"SELECT id AS bill_no, total_price, order_source, created_at FROM bills WHERE {where} "
                f"ORDER BY {order} LIMIT {50 if af else _limit(t, 5)}")
    if re.search(r"\b(priority|priorit\w*|first\s+katt\w*|mudhal\s+katt\w*|edhu\s+first|which\s+first|pay\s+first|expense\s+alert|bill\s+alert|urgent\s+bill\w*|overdue)\b|முதலில்\s*கட்ட|முன்னுரிமை", t, re.I) \
            and (PENDING.search(t) or re.search(r"\b(bills?|expense|expenses|selavu|payments?|kattanum)\b|பில்|செலவு", t, re.I)):
        return ("py", "bill_priority", {})
    # ---- one payment method ----
    methods = [m for m, rx in (("cash", r"\bcash\b|ரொக்க"), ("upi", r"\b(upi|gpay|g pay|google pay|phonepe|paytm)\b|யுபிஐ"), ("card", r"\bcards?\b"))
               if re.search(rx, t, re.I)]
    if len(methods) == 1 and not (COMPARE.search(t) or PENDING.search(t) or salary or STAFF.search(t)
                                  or re.search(r"\bother|matha|each|wise\b", t, re.I)):
        tf = _time_filter(tt, "created_at")
        if EXPLICIT_LIST.search(original) and re.search(r"\bbills?\b|பில்", t, re.I) and not count_q:      # "upi bills list"
            return ("SELECT id AS bill_no, total_price, payment_method, created_at FROM bills WHERE payment_status IN ('paid', 'success') "
                    f"AND LOWER(payment_method) LIKE '%{methods[0]}%'" + (f" AND {tf[0]}" if tf else "") + " ORDER BY created_at DESC LIMIT 200")
        return ("py", "method_total", {"method": methods[0], "cond": tf[0] if tf else None})
    # ---- salary ----
    acond = _time_filter(tt, "a.attendance_date")
    if (_DUE.search(t) or _TO_PAY.search(t)) and not SALES.search(t) and "salary_due" not in skip \
            and (salary or _TO_PAY.search(t) or STAFF.search(t) or re.search(r"\b(kaasu|panam|amount|baaki|baki|bakki|balance)\b|பாக்கி", t, re.I)):
        return ("py", "salary_due", {"cond": acond[0] if acond else None, "days": days, "strong": bool(_DUE.search(t) or _TO_PAY.search(t)) and salary})
    if salary and _GAVE.search(t) and "salary_paid" not in skip and (acond or re.search(r"\w+(acha|aacha|aachu|achu)\b", original, re.I)):
        pcond = _time_filter(tt, "COALESCE(p.paid_at + INTERVAL 330 MINUTE, p.created_at)")
        return ("py", "salary_paid", {"cond": pcond[0] if pcond else None})
    if salary and "salary_filter" not in skip and not days and not _GAVE.search(t):
        kind = next((k for k, rx in (("daily", r"\bdaily\b|தினசரி"), ("weekly", r"\bweekly\b"), ("monthly", r"\bmonthly\b"))
                     if re.search(rx, t, re.I)), "") if re.search(r"\b(yaaru|yaar|who|staff|vaang\w*|names?|list)\b|யார்", t, re.I) else ""
        role = STAFF_ROLE.search(tt)
        rank = "most" if _MOST.search(t) else "least" if _LEAST.search(t) else ""
        own = "ziddu" if re.search(r"\bziddu\s+staff", t, re.I) else "own_staff" if re.search(r"\bown\s+staff", t, re.I) else ""
        if kind or role or rank or own:
            return ("py", "salary_filter", {"kind": kind, "role": re.sub(r"\s+", " ", role.group(1).lower()) if role else "",
                                            "rank": rank, "own": own})
    return None


def sales_special(original: str, t: str, tt: str, count_q: bool, skip=()):
    """Sales questions that need their own calculation. None = not one of these."""
    if any(rx.search(t) for rx in (STAFF, JOBS, APPLICANTS, OFFERS, POSTS, PENDING)) or re.search(r"\bsalary|sambalam\b|சம்பள", t, re.I):
        return None
    tf = _time_filter(tt, "created_at")
    cond = tf[0] if tf else None
    if REPEAT_CUSTOMER.search(t):
        return ("py", "repeat_customers", {"cond": cond, "names": bool(_WHO.search(original)) and not count_q})
    bill = BILL_NO.search(original)
    if bill:
        return ("py", "bill_detail", {"bill": int(bill.group(1) or bill.group(2))})
    if FUTURE.search(t) and SALES.search(t) and not DAY_AVG.search(t):
        return ("py", "not_available", {"what": "future sales"})
    if CANCELLED.search(t) and SALES.search(t):
        return ("py", "cancelled_orders", {"cond": cond})
    if re.search(r"\b(ideas?|tips?|suggestions?|advice|improve)\b|yosanai|யோசனை", t, re.I) and SALES.search(t):
        return ("py", "not_available", {"what": "sales advice"})
    if TOP_REVENUE.search(t):
        return ("py", "top_revenue", {"cond": cond})
    if REVIEWS.search(t) and GOOD_REV.search(t):
        rc = "is_hidden = 0 AND rating >= 4" + (f" AND {cond}" if cond else "")
        if count_q:
            return f"SELECT COUNT(*) AS good_reviews FROM vendor_reviews WHERE {rc}"
        return f"SELECT rating, comment, created_at FROM vendor_reviews WHERE {rc} ORDER BY created_at DESC LIMIT 50"
    if re.search(r"\bguests?\b", t, re.I) or (re.search(r"\bcustomers?\b", t, re.I) and re.search(r"\b(vandh\w*|vanth\w*|came|visited)\b", t, re.I)
                                             and count_q and not WALKIN.search(t)) \
            or re.search(r"\b(?:ethana|evlo|how\s+many)\s+(?:peru|per|people|customers?)\s+order\w*", t, re.I):
        return ("py", "guest_count", {"cond": cond})
    recent = RECENT_BILL.search(t)
    if recent and not amount_filter(original) and not ONLINE.search(t):
        n = int(recent.group(1) or (10 if recent.group(2).lower().endswith("s") else 1))
        return ("SELECT id AS bill_no, total_price, payment_method, created_at FROM bills WHERE payment_status IN ('paid', 'success') "
                f"ORDER BY created_at DESC LIMIT {max(1, min(n, 50))}")
    selling = bool(SALES.search(t) or SOLD.search(t))
    # "october vs november sales", "inniku vs nethu"
    if selling or COMPARE.search(t):
        parts = re.split(r"\bvs\b\.?|\bversus\b|\band\b|\bcompare\b|\bvida\b|,|&|மற்றும்", tt, flags=re.I)
        periods = {}
        for p in parts:
            c = _time_filter(p, "created_at")
            if c:
                periods.setdefault(c[0], p)
        if len(periods) < 2 and COMPARE.search(t):
            periods = {}
            for p in _PERIOD_START.split(tt):
                c = _time_filter(p, "created_at") if p.strip() else None
                if c:
                    periods.setdefault(c[0], p)
        if len(periods) == 2 and not REVIEWS.search(t):
            return ("py", "compare_periods", {"periods": list(periods.items())})
    if PEAK_HOUR.search(t) and (selling or re.search(r"\b(customers?|busy|peak|rush|adhigam|crowd|koottam)\b", t, re.I)):
        return ("py", "peak_hours", {"cond": cond})
    if DAY_AVG.search(t) and (selling or re.search(r"income|earn|collection", t, re.I)):
        return ("py", "day_average", {"cond": cond})
    if TOP_CUSTOMER.search(t):
        return ("py", "not_available", {"what": "customer name"})
    if ORDER_SOURCE.search(t) and (SALES.search(t) or SOLD.search(t)) and not COMPARE.search(t) \
            and bool(re.search(r"\bcounter\b", t, re.I)) != bool(re.search(r"\b(qr|scan)\b", t, re.I)) \
            and not (EXPLICIT_LIST.search(t) and not count_q):
        return ("py", "source_orders", {"cond": cond, "counter": bool(re.search(r"\bcounter\b", t, re.I))})
    if SOLD.search(t) and "dish_sold" not in skip and not REVIEWS.search(t) and not any(rx.search(t) for rx in (
            TOP_SELL, LEAST_SELL, RECENT_BILL, AVG_BILL, BIG_BILL, BEST_DAY, COMPARE, ONLINE, PAY_METHOD, ORDER_SOURCE)):
        if cond is None and not re.search(r"\b(evlo|evalo|evvalavu|how\s+much|how\s+many|ethana|count|total|motham)\b",
                                          t, re.I):
            # "enna vikka", "vikka", "enna vithathu": no dish named, not a count -> what sells most
            return None if "top_dishes" in skip else ("py", "top_dishes", {"least": False})
        return ("py", "dish_sold", {"cond": cond})          # None if no dish is named
    return None


def hr_special(t: str, tt: str, count_q: bool, skip=()):
    """Staff / attendance / hiring questions answered by fixed handlers. None = not one of these."""
    if any(rx.search(t) for rx in (SALES, MENU, OFFERS, POSTS, REVIEWS, SALARY_WORDS)) or re.search(
            r"\b(customers?|payments?|vilai|price)\b|சம்பள", t, re.I):
        return None
    atf = _time_filter(tt, "a.attendance_date")
    cond = atf[0] if atf else None
    who = bool(_WHO.search(t) or STAFF.search(t))
    if re.search(r"\blate\b|\bthaamadham\w*|தாமத", t, re.I) and (who or _CAME.search(t)):
        return ("py", "late_staff", {"cond": cond})
    if (_MOST.search(t) or _LEAST.search(t)) and who and (LEAVE.search(t) or _CAME.search(t)) and not APPLICANTS.search(t):
        return ("py", "attendance_rank", {"cond": cond, "leave": bool(LEAVE.search(t)), "least": not _MOST.search(t),
                                          "kind": "ziddu" if re.search(r"\bziddu\b", t, re.I) else
                                          "own_staff" if re.search(r"\bown\b", t, re.I) else ""})
    if ABSENT.search(t) and cond and not cond.startswith("DATE("):
        return ("py", "never_came", {"cond": cond})
    if _APPLY.search(t) and "job_applicants" not in skip and not any(rx.search(t) for _, rx in APP_STATUS[:3]):
        acond = _time_filter(tt, "a.created_at")
        return ("py", "job_applicants", {"cond": acond[0] if acond else None})              # None if no job role is named
    shift = next((s for s in ("night", "day") if re.search(rf"\b{s}\s+shift\b", t, re.I)), "")
    kind = next((k for k, rx in (("part_time", r"part[ -]?time"), ("full_time", r"full[ -]?time")) if re.search(rx, t, re.I)), "")
    role = STAFF_ROLE.search(tt)
    if JOBS.search(t) and (role or shift or kind) and not PER_JOB.search(t):
        return ("py", "job_posts", {"role": re.sub(r"\s+", " ", role.group(1).lower()) if role else "", "shift": shift, "kind": kind})
    if JOINING.search(t) and "joined" not in skip and not APPLICANTS.search(t):
        return ("py", "joined", {"latest": bool(LATEST.search(t))})      # None if no staff name
    if any(rx.search(t) for rx in (JOBS, APPLICANTS, ATTENDANCE, ABSENT, LEAVE, RESIGN, INTERVIEW, JOINING, CALLS)) or cond:
        return None
    own, ziddu = re.search(r"\bown[ _]?staffs?\b|\bsontha staff\b|சொந்த ஊழிய", t, re.I), re.search(r"\bziddu[ _]?staffs?\b", t, re.I)
    if bool(own) != bool(ziddu) and not re.search(r"\b(vs|types?|own vs|or)\b", t, re.I):
        return ("py", "staff_by", {"kind": "own_staff" if own else "ziddu"})
    job = STAFF_ROLE.search(tt)
    if job and (who or count_q or re.search(r"\birukk?[aiu]\w*", t, re.I)):
        return ("py", "staff_by", {"role": re.sub(r"\s+", " ", job.group(1).lower())})
    if re.search(r"\bwho (are|r|all are) (all )?(my|our|the) (staffs?|employees?|workers?)\s*(\?|\||$)", t, re.I) or (
            STAFF.search(t) and re.search(r"\byaaru?\s+(yaaru?|ellam)\b|யார்\s+யார்", t, re.I)
            and not (_SALARY.search(t) or ATTENDANCE.search(t) or ABSENT.search(t) or _DUE.search(t) or _TO_PAY.search(t) or _time_filter(tt, "x"))):
        return ("py", "staff_list", {})
    if _WORKING.search(t) and (count_q or who):
        return "SELECT COUNT(*) AS staff FROM staff" if count_q else ("py", "staff_list", {})
    return None


def special(original: str, english: str, skip=()):
    """Extended question types. Returns SQL, a ("py", name, kwargs) tuple, or None."""
    t = f"{original} || {english}"
    tt = time_text(original, english)
    # "applicants evlo peru" = how many people (a count), although "peru" can also mean "names"
    people_count = bool(re.search(r"\b(evlo|evalo|ethana|enthana|ethna|ethun\w*|ethina|ettana\w*|how many)\s*(peru|per|members?|people)\b|"
                                  r"எத்தனை பேர்", t, re.I))
    count_q = bool(COUNT.search(t)) and (not EXPLICIT_LIST.search(t) or people_count)
    tf = _time_filter(tt, "created_at")

    # ---------------- filters: amounts / prices / stars (must never be answered without the filter) ----------------
    af = amount_filter(original + " " + english)
    if (ONLINE.search(t) and (SALES.search(t) or COUNT.search(t)) and "online_orders" not in skip
            and not re.search(r"\bonline payments?\b|\bcounter\b", t, re.I)
            and not any(rx.search(t) for rx in (REVIEWS, TOP_SELL, LEAST_SELL, PENDING, COMPARE, AVG_BILL, BIG_BILL,
                                                BEST_DAY))):
        extra = f" AND total_price {af[0]} {af[1]}" if af else ""
        if EXPLICIT_LIST.search(t) and not people_count:
            return ("SELECT id AS bill_no, total_price, order_source, created_at FROM bills WHERE "
                    f"payment_status IN ('paid', 'success') AND {ONLINE_COND}{extra}"
                    + (f" AND {tf[0]}" if tf else "") + " ORDER BY created_at DESC LIMIT 200")
        return ("py", "online_orders", {"extra": extra})
    if af and not SALES.search(t) and not REVIEWS.search(t) and not OFFERS.search(t) and not count_q and "dish_exists" not in skip:
        return ("py", "dish_exists", {"strict": bool(HAVE_DISH.search(original)), "price": af})   # "200 kulla biryani irukka"
    if af:
        op, n = af
        if (MENU.search(t) or re.search(r"\b(price|vilai|rate)\b|விலை", t, re.I)) and not SALES.search(t):
            if count_q:
                return f"SELECT COUNT(*) AS menu_items FROM menu_items WHERE price {op} {n}"
            return (f"SELECT product_name, price FROM menu_items WHERE price {op} {n} "
                    f"ORDER BY price {'DESC' if op == '>' else 'ASC'} LIMIT 200")
        if SALES.search(t) and not PENDING.search(t):
            paid_f = "payment_status IN ('paid', 'success')" + (f" AND {tf[0]}" if tf else "")
            if EXPLICIT_LIST.search(t) and not people_count:
                return (f"SELECT id AS bill_no, total_price, created_at FROM bills WHERE {paid_f} AND total_price {op} {n} "
                        f"ORDER BY total_price DESC LIMIT 50")
            return (f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills "
                    f"WHERE {paid_f} AND total_price {op} {n}")
    sf = STAR_FILTER.search(original + " " + english)
    if sf and (REVIEWS.search(t) or re.search(r"rating|மதிப்பீடு", t, re.I) or re.search(r"star", t, re.I)):
        stars = int(sf.group(1) or sf.group(2))
        if EXPLICIT_LIST.search(t) and not count_q:
            return (f"SELECT rating, comment, created_at FROM vendor_reviews WHERE is_hidden = 0 AND rating = {stars} "
                    f"ORDER BY created_at DESC LIMIT 50")
        return f"SELECT COUNT(*) AS reviews FROM vendor_reviews WHERE is_hidden = 0 AND rating = {stars}"

    if HELP.search(t) and len(original.split()) <= 18:
        return None if "help" in skip else ("py", "help", {})
    if re.search(r"\b(daily\s+summary|today'?s?\s+summary|inniku\s+enna\s+nadandh\w*|updates?\s+enna|inniku\s+update\w*|today\s+updates?|"
                 r"kadai\s+nilamai|shop\s+overview|overview\s+sollu|inniku\s+overview|"
                 r"reminders?\s+enna|pending\s+enna\s+irukku|reminders?|follow.?ups?)\b|"
                 r"இன்று\s*என்ன\s*நடந்தது|தினசரி\s*சுருக்கம்", t, re.I) and "daily_summary" not in skip \
            and not re.search(r"\bpending\s+bills?\b", t, re.I):
        return ("py", "daily_summary", {})
    if (re.search(r"\b(inniku\s+enna\s+pannalam\w*|naalaikk?u\s+enna\s+(?:plan|pannalam\w*)|today'?s?\s+action\s+plan|"
                  r"priority\s+(?:action\s+)?plan|top\s*3\s+(?:priorit\w*|action\w*)|business\s+growth\s+idea\w*|"
                  r"(?:business|viyabaram|kadai|shop)\s+.*(?:dull|slow|kammi|mantham)|enna\s+seiyalam\w*|"
                  r"enna\s+plan\s+pannalam\w*|enna\s+pannalam\s+suggestion\s+sollu|(?:^|\s)(?:suggestion|idea)\s+sollu)\b|"
                  r"இன்று\s*என்ன\s*பண்ணலாம்|நாளைக்கு\s*என்ன\s*பிளான்|என்ன\s*செய்யலாம்|வியாபாரம்.*மந்தம்|என்ன\s*பண்ணலாம்\s*(?:suggestion|சஜஷன்|சஜெஷன்|ஐடியா)?\s*சொல்லு", t, re.I)
            and not re.search(r"\b(offers?|posters?|videos?)\b|ஆஃபர்|போஸ்டர்|வீடியோ", t, re.I)
            and "priority_plan" not in skip):
        return ("py", "priority_plan", {})
    if re.search(r"\b(edhaa?vadhu\s+problem\s+irukk?a|any\s+problems?|alerts?\s+enna|alerts?\s+(?:ellam|check)|risk\s+check|risk\s+radar|"
                 r"prachana\w*|prachanai|anomal\w*|warnings?\s+enna|check\s+risks?)\b|ஏதாவது\s*பிரச்சனை\s*இருக்கா|பிரச்சனை\s*இருக்கா|ரிஸ்க்", t, re.I) \
            and not re.search(r"\b(expense|bill|bills)\s+alert\b", t, re.I) \
            and "risk_radar" not in skip:
        return ("py", "risk_radar", {})
    if (re.search(r"\b(campaign\s+analytics|campaign\s+performance|post\s+views|views?\s+and\s+likes?)\b", t, re.I)
            or (POSTS.search(t) and re.search(r"\b(views?|likes?|impressions?|performance|analytics|evlo|ethana|how\s+many|count)\b|வியூஸ்|பார்வை|எவ்வளவு|எத்தனை", t, re.I)
                and not SHARES.search(t) and not RECENT.search(t) and not POST_TOP.search(t) and not SAVES.search(t)
                and not re.search(r"\b(job|velai|vela|hiring|vacanc\w*|limits?)\b", t, re.I))) \
            and "campaign_analytics" not in skip:
        return ("py", "campaign_analytics", {})
    if re.search(r"\b(expenses?|selavu|selavugal)\b|எக்ஸ்பென்ஸ்|செலவு", t, re.I) \
            and not PROFIT.search(t) and not TOTAL_SALARY.search(t) \
            and not re.search(r"\b(alert|priority)\b", t, re.I) and "expenses_summary" not in skip:
        return ("py", "expenses_summary", {})
    if re.search(r"\b(?:appo|apo)\s+eppadi\s+paakkanum\b|அப்போ\s*எப்படி\s*பார்க்கணும்", t, re.I) \
            and "how_to_check" not in skip:
        return ("py", "how_to_check", {})
    if REVIEWS.search(t) and re.search(r"\b(reply|replies|respond|response|badhil|bathil|pathil|suggest\w*|draft|enna\s+podalam|enna\s+sollalam|podalaam|sollalaam)\b|பதில்|பரிந்துரை", t, re.I) \
            and "feedback_reply" not in skip:
        return ("py", "feedback_reply", {"cond": tf[0] if tf else None})
    if re.search(r"\b(net\s*salary|salary\s*calculation|sambalam?\s*calculation|deduction|minus)\b|"
                 r"(?:evlo|how\s+much)\s+(?:salary|sambalam)\s+(?:kudukkanum|kodukkanum|tharanum|pay)|"
                 r"\b(?:salary|sambalam)\s+(?:kudukkanum|kodukkanum|tharanum)\b|"
                 r"லீவ்\s*கழிச்சு|சம்பளம்\s*கொடுக்கணும்", t, re.I) \
            and "salary_breakdown" not in skip:
        atf = _time_filter(tt, "a.attendance_date")
        return ("py", "salary_breakdown", {"cond": atf[0] if atf else None})
    # ---- answers that only say what Ziddu does / does not keep (asked as such, never another figure instead) ----
    if BANK_BALANCE.search(t) and "bank_balance" not in skip:
        return ("py", "bank_balance", {})
    if ACCOUNTS_SUMMARY.search(t) and "accounts_summary" not in skip:
        return ("py", "accounts_summary", {})
    if PROFIT.search(t) and "profit_info" not in skip and not re.search(r"\b(dish|dishes|items?)\b", t, re.I):
        return ("py", "profit_info", {"cond": tf[0] if tf else None})
    if ACCOUNT_STATUS.search(original) and "account_status" not in skip:
        return ("py", "account_status", {})
    if PROFILE_STATUS.search(original) and "profile_status" not in skip:
        return ("py", "profile_status", {})
    if VENDOR_ID.search(original) and "vendor_id" not in skip:
        return ("py", "vendor_id", {})
    # ---- the vendor's own menu / posts: dishes without photo or stock, saves, ideas ----
    others = any(rx.search(t) for rx in (SALES, STAFF, REVIEWS, JOBS, APPLICANTS, OFFERS, PLAN))
    if not others and not POSTS.search(t):
        ask_list = MENU.search(t) or COUNT.search(t) or re.search(r"\b(ethu|edhu|enna|which|what|list|kaattu|show)\b|எது|எவை|என்ன", t, re.I)
        for kind, rx in (("photo", NO_PHOTO), ("stock", NO_STOCK)):
            if rx.search(t) and ask_list:
                return ("py", "missing_dishes", {"kind": kind, "count": count_q})
        if TIPS.search(t) and re.search(r"\b(business|kadai\w*|shop|restaurant|hotel|menu|improve\w*|develop\w*|grow\w*)\b|கடை|வியாபார", t, re.I):
            return ("py", "tips", {})
    if SAVES.search(t) and not others and not MENU.search(t) and not SHARES.search(t) and (count_q or POSTS.search(t)) and not re.search(
            r"\b(views?|likes?|kaasu|panam|money|pannu\w*)\b", t, re.I) and not _MOST.search(t):
        num = re.search(r"\bposts?\s*(?:number|no\.?|id|#)?\s*(\d+)\b", original, re.I)
        return ("py", "post_saves", {"post": int(num.group(1)) if num else None})
    adm = admin_special(original, t, tt, count_q)
    if adm is not None:
        return adm
    acc = accounting_special(original, t, tt, count_q, skip)
    if acc is not None:
        return acc
    sale = sales_special(original, t, tt, count_q, skip)
    if sale is not None:
        return sale
    hr = hr_special(t, tt, count_q, skip)
    if hr is not None:
        return hr
    if TOTAL_SALARY.search(t):
        return None if "salary" in skip else ("py", "salary", {})
    for rx, what in NOT_STORED:
        if rx.search(t):
            return None if "not_available" in skip else ("py", "not_available", {"what": what})

    # ---------------- HR first (names, salary, attendance) ----------------
    if STAFF_UNPAID.search(t) and SALARYISH.search(t) and not re.search(r"\bbills?\b", t, re.I):
        return ("SELECT COALESCE(e.name, s.role) AS name, s.role, COUNT(*) AS unpaid_days FROM attendance a "
                "JOIN staff s ON s.id = a.staff_id LEFT JOIN employees e ON e.id = s.employee_id "
                "WHERE a.is_vendor_paid = 0 AND a.is_leave = 0 GROUP BY a.staff_id ORDER BY unpaid_days DESC LIMIT 50")
    if STAFF_PAYMENTS.search(t) and not re.search(r"\bbills?\b|customer|subscription|plan\b|சந்தா", t, re.I):
        return ("SELECT COALESCE(e.name, s.role) AS name, p.purpose, p.amount_paise / 100 AS amount, p.status, "
                "p.period, COALESCE(p.paid_at + INTERVAL 330 MINUTE, p.created_at) AS date FROM vendor_payments p "
                "LEFT JOIN staff s ON s.id = p.staff_id LEFT JOIN employees e ON e.id = s.employee_id "
                "ORDER BY date DESC LIMIT 50")
    if RESIGN.search(t):
        return ("SELECT COALESCE(e.name, '-') AS name, 'resigned' AS type, r.reason, r.created_at AS date "
                "FROM employee_resignation r LEFT JOIN employees e ON e.id = r.employee_id "
                "UNION ALL SELECT COALESCE(e.name, '-'), 'laid off', l.reason, l.created_at "
                "FROM employee_layoff l LEFT JOIN employees e ON e.id = l.employee_id ORDER BY date DESC LIMIT 50")
    if STAFF_TYPE.search(t):
        return ("SELECT staff_type, COUNT(*) AS staff FROM staff GROUP BY staff_type ORDER BY staff_type")
    if PERSONISH.search(t) and not REVIEWS.search(t) and "staff_person" not in skip \
            and not (NOT_STAFF_MONEY.search(t) and not re.search(r"\b(salary|salaries|sambalam|wages?|attendance)\b|சம்பள|வருகை", t, re.I)):
        return ("py", "staff_person", {})          # handler returns None if no staff name -> asked again with skip
    # "salaryy evlo tharom" (no staff name, no 'staff' word): everyone's salary
    if re.search(r"\b(salary|salaries|sambalam|wages?)\b|சம்பள", t, re.I) and "staff_salaries" not in skip \
            and not (APPLICANTS.search(t) or JOBS.search(t) or RESIGN.search(t) or PLAN.search(t)):
        return ("py", "staff_salaries", {})

    atf = _time_filter(tt, "a.attendance_date")
    # one day's attendance: "who came today", "இன்று யார் வந்து இருக்கிறான்", "how many staff today coming our shop",
    # "today attendance", "inniku yaaru vanthurukanga" -> who came / on leave / not marked, from the attendance table
    one_day = not atf or atf[0].startswith("DATE(")
    # the words as typed / spoken (the English copy turns "vandhuchu" = money came in, into "came"), never money
    if one_day and ATTENDANCE_DAY.search(original) and not ABSENT.search(t) and "attendance_day" not in skip \
            and not re.search(r"\b(cash|upi|card|gpay|phonepe|paytm|money|amount|payments?|bills?|sales|kaasu|panam|rs|"
                              r"rupees?|orders?|online)\b|பணம்|ரூபாய்|கட்டண|விற்பனை", t, re.I) \
            and not ATTENDANCE_PERIOD.search(t) and not (LEAVE.search(t) and not PRESENT_WORD.search(t)):
        day = (atf[0].replace("DATE(a.attendance_date)", "x.attendance_date") if atf
               else "x.attendance_date = CURDATE()")
        return ("py", "attendance_day", {"cond": day, "mode": "present" if PRESENT_WORD.search(t) else "summary"})
    if ABSENT.search(t):
        day = atf[0].replace("a.attendance_date", "x.attendance_date") if atf and atf[0].startswith("DATE(") \
            else "x.attendance_date = CURDATE()"
        day = day.replace("DATE(x.attendance_date)", "x.attendance_date")
        if "no_attendance" not in skip:            # nobody marked that day: do not call everyone absent
            return ("py", "no_attendance", {"cond": day})
        return ("SELECT COALESCE(e.name, s.role) AS name, s.role FROM staff s LEFT JOIN employees e ON e.id = s.employee_id "
                f"WHERE s.id NOT IN (SELECT x.staff_id FROM attendance x WHERE {day} AND x.is_leave = 0) LIMIT 50")
    if LEAVE.search(t) and (STAFF.search(t) or re.search(r"yaar|who|யார்", t, re.I) or ATTENDANCE.search(t)):
        cond = atf[0] if atf else "a.attendance_date = CURDATE()"
        return ("SELECT COALESCE(e.name, s.role) AS name, s.role, a.attendance_date, a.leave_reason FROM attendance a "
                "JOIN staff s ON s.id = a.staff_id LEFT JOIN employees e ON e.id = s.employee_id "
                f"WHERE a.is_leave = 1 AND {cond} ORDER BY a.attendance_date DESC LIMIT 50")
    if ATT_REPORT.search(t) and not re.search(r"\b(today|inniku|innaiku|yesterday|nethu)\b|இன்று|நேற்று", t, re.I):
        cond = atf[0] if atf else "a.attendance_date >= DATE_FORMAT(CURDATE(), '%Y-%m-01')"
        return ("SELECT COALESCE(e.name, s.role) AS name, s.role, SUM(a.is_leave = 0) AS present_days, "
                "SUM(a.is_leave = 1) AS leave_days FROM attendance a JOIN staff s ON s.id = a.staff_id "
                f"LEFT JOIN employees e ON e.id = s.employee_id WHERE {cond} GROUP BY a.staff_id "
                "ORDER BY present_days DESC LIMIT 50")

    # ---------------- hiring ----------------
    if (APPLICANTS.search(t) or JOBS.search(t)) and PER_JOB.search(t):
        return ("SELECT h.job_role, COUNT(a.id) AS applicants, COALESCE(SUM(a.selection_status = 'hired'), 0) AS hired "
                "FROM hiring_posts h LEFT JOIN applicants a ON a.hiring_post_id = h.id GROUP BY h.id, h.job_role "
                "ORDER BY applicants DESC LIMIT 50")
    for status, rx in APP_STATUS:
        if rx.search(t) and (APPLICANTS.search(t) or JOBS.search(t) or re.search(r"yaar|who|candidate|evlo|ethana|how many|யார்", t, re.I)):
            if count_q:
                return (f"SELECT COUNT(*) AS {status}_applicants FROM applicants WHERE selection_status = '{status}'"
                        + (f" AND {tf[0]}" if tf else ""))
            return ("SELECT e.name, h.job_role, a.selection_status, a.created_at FROM applicants a "
                    "JOIN hiring_posts h ON h.id = a.hiring_post_id LEFT JOIN employees e ON e.id = a.employee_id "
                    f"WHERE a.selection_status = '{status}'" + (f" AND {_time_filter(tt, 'a.created_at')[0]}" if tf else "") + " ORDER BY a.created_at DESC LIMIT 50")
    if INTERVIEW.search(t):
        upcoming = " AND a.interview_at >= NOW()" if re.search(r"upcoming|next|coming|varapora|varum|வரும்", t, re.I) else ""
        return ("SELECT e.name, h.job_role, a.interview_at FROM applicants a JOIN hiring_posts h ON h.id = a.hiring_post_id "
                f"LEFT JOIN employees e ON e.id = a.employee_id WHERE a.interview_at IS NOT NULL{upcoming} "
                "ORDER BY a.interview_at LIMIT 50")
    if JOINING.search(t) and (APPLICANTS.search(t) or STAFF.search(t) or JOBS.search(t) or re.search(r"yaar|who|date|eppo|when|யார்|எப்போது", t, re.I)):
        return ("SELECT e.name, h.job_role, a.joining_date FROM applicants a JOIN hiring_posts h ON h.id = a.hiring_post_id "
                "LEFT JOIN employees e ON e.id = a.employee_id WHERE a.joining_date IS NOT NULL ORDER BY a.joining_date LIMIT 50")
    if CALLS.search(t) and not re.search(r"\b(menu|dish|bill)\b", t, re.I):
        if MISSED.search(t):
            return "SELECT COUNT(*) AS missed_calls FROM calls WHERE status IN ('missed', 'declined', 'cancelled')"
        return "SELECT status, COUNT(*) AS calls FROM calls GROUP BY status ORDER BY calls DESC"

    # ---------------- sales ----------------
    paid = "payment_status IN ('paid', 'success')" + (f" AND {tf[0]}" if tf else "")
    if COMPARE.search(t) and re.search(r"month|maasam|masam|மாத", t, re.I) and not ORDER_SOURCE.search(t) \
            and not PAY_METHOD.search(t):
        back = 1 if re.search(r"\b(?:month\s+before|before\s+(?:that|last)|previous\s+month|2\s+months?\s+ago|"
                              r"two\s+months?\s+ago|mundh?ina|munthina|munnadi\s+maas\w*|adhukku\s+munn?\w*)\b|"
                              r"முந்தின|முந்தைய|அதுக்கு\s*முன்", t, re.I) else 0
        return None if "compare" in skip else ("py", "compare", {"back": back})
    if LEAST_SELL.search(t):
        return None if "top_dishes" in skip else ("py", "top_dishes", {"least": True})
    if TOP_SELL.search(t):
        return None if "top_dishes" in skip else ("py", "top_dishes", {"least": False})
    if AVG_BILL.search(t):
        return f"SELECT COUNT(*) AS bills_counted, ROUND(AVG(total_price), 2) AS avg_bill FROM bills WHERE {paid}"
    if BIG_BILL.search(t):
        return (f"SELECT id AS bill_no, total_price, payment_method, created_at FROM bills WHERE {paid} "
                f"ORDER BY total_price DESC LIMIT {_limit(t, 1)}")
    # "enna enna pending" (no other topic) also means pending bills
    pending_alone = PENDING.search(t) and not (STAFF.search(t) or SALARY_WORDS.search(t) or ATTENDANCE.search(t)
                                               or JOBS.search(t) or APPLICANTS.search(t))
    if PENDING.search(t) and (SALES.search(t) or pending_alone or re.search(r"payment|amount|kaasu|money|பணம்", t, re.I)):
        where = "payment_status = 'pending'" + (f" AND {tf[0]}" if tf else "")
        if EXPLICIT_LIST.search(t):
            return (f"SELECT id AS bill_no, total_price, order_source, created_at FROM bills WHERE {where} "
                    "ORDER BY created_at DESC LIMIT 200")
        return f"SELECT COUNT(*) AS pending_bills, COALESCE(SUM(total_price), 0) AS pending_amount FROM bills WHERE {where}"
    if PAY_METHOD.search(t) and not STAFF.search(t):
        return ("SELECT COALESCE(payment_method, 'Not recorded') AS payment_method, COUNT(*) AS bills, "
                f"SUM(total_price) AS total_sales FROM bills WHERE {paid} GROUP BY payment_method ORDER BY total_sales DESC")
    if ORDER_SOURCE.search(t) and (SALES.search(t) or re.search(r"order|qr|counter", t, re.I)):
        return ("SELECT order_source, COUNT(*) AS bills, SUM(total_price) AS total_sales FROM bills "
                f"WHERE {paid} GROUP BY order_source ORDER BY bills DESC")
    if BEST_DAY.search(t) and (SALES.search(t) or re.search(r"best|busiest|day|naal", t, re.I)):
        return ("SELECT DATE(created_at) AS day, COUNT(*) AS bills, SUM(total_price) AS total_sales FROM bills "
                f"WHERE {paid} GROUP BY DATE(created_at) ORDER BY total_sales DESC LIMIT {_limit(t, 5)}")

    # ---------------- menu ----------------
    if AVG_PRICE.search(t) and not (SALES.search(t) or REVIEWS.search(t) or re.search(r"rating|salary|sambalam", t, re.I)) \
            and "avg_price" not in skip:
        return ("py", "avg_price", {})
    if NO_DESCRIPTION.search(t):
        if count_q:
            return "SELECT COUNT(*) AS dishes_without_description FROM menu_items WHERE description IS NULL OR description = ''"
        return "SELECT product_name, price FROM menu_items WHERE description IS NULL OR description = '' ORDER BY id LIMIT 200"
    if MENU.search(t) and RECENT.search(t) and not count_q and not any(
            rx.search(t) for rx in (SALES, OFFERS, POSTS, REVIEWS, STAFF)):
        return f"SELECT product_name, price, created_at FROM menu_items ORDER BY created_at DESC, id DESC LIMIT {_limit(t, 5, True)}"
    # "50 rs dishes": exactly that price
    exact = re.search(r"\b(\d+)\s*(?:rs\.?|rupees?|ruba|ரூபாய்)(?!\w)", original, re.I)
    if exact and not af and MENU.search(t) and not (SALES.search(t) or OFFERS.search(t)):
        if count_q:
            return f"SELECT COUNT(*) AS menu_items FROM menu_items WHERE price = {int(exact.group(1))}"
        return f"SELECT product_name, price FROM menu_items WHERE price = {int(exact.group(1))} ORDER BY id LIMIT 200"
    if re.search(r"\bdescription\b", t, re.I) and "dish_description" not in skip:
        return ("py", "dish_description", {})
    # "tiffin items evlo", "evlo veg dishes irukku": a count for that category / word, not for the whole menu
    if MENU.search(t) and count_q and not af and not any(rx.search(t) for rx in (
            SALES, OFFERS, POSTS, REVIEWS, STAFF, JOBS, APPLICANTS, PLAN, CATEGORY, OUT_OF_STOCK, BESTSELLER, COSTLY, CHEAP,
            TOP_SELL, LEAST_SELL)) and not re.search(r"\b(price|vilai|rate|cost)\b|விலை", original, re.I):
        if "category_dishes" not in skip:
            return ("py", "category_dishes", {})
        if "dish_exists" not in skip:
            return ("py", "dish_exists", {"strict": False, "all": True})
    if HAVE_DISH.search(original) and not COUNT.search(t) and not OUT_OF_STOCK.search(t) and not EXPLICIT_LIST.search(original) and not any(
            rx.search(t) for rx in (SALES, OFFERS, POSTS, REVIEWS, STAFF, JOBS, APPLICANTS, PLAN, ATTENDANCE, FOLLOW, PENDING,
                                    BESTSELLER, COSTLY, CHEAP)) and "dish_exists" not in skip:
        return ("py", "dish_exists", {"strict": bool(re.search(r"\b(menu|dish)\b|மெனு", original, re.I)) or len(original.split()) <= 4})
    # "list drinks", "show coffee", "drinks list", "list drinks catgories": a category first, then dishes of that name
    short = SHORT_LIST.fullmatch(original)
    if short and not any(rx.search(t) for rx in (SALES, OFFERS, POSTS, REVIEWS, STAFF, JOBS, APPLICANTS, PLAN, ATTENDANCE, LEAVE,
                                                 FOLLOW, WALKIN, SHARES, DIRECTIONS, PENDING, COSTLY, CHEAP, OUT_OF_STOCK, BESTSELLER,
                                                 TOP_SELL, LEAST_SELL)) \
            and not re.fullmatch(r"(all|my|the|menu|dish|dishes|items?|food|categor\w*|catgor\w*|catego\w*)", (short.group("a") or short.group("b") or "").lower()):
        if "category_dishes" not in skip:
            return ("py", "category_dishes", {})
        if "dish_exists" not in skip:
            return ("py", "dish_exists", {"strict": True, "all": True})
    # "veg dishes enna irukku", "menu la mutton items kaattu": only the dishes with that word (no match -> full list)
    # "biryani list", "show dosa list": the same without the word "dishes"
    if (MENU.search(t) or re.fullmatch(r"\s*(show\s+)?(me\s+)?([^\W\d]+\s+){1,2}list(\s+(kaattu|sollu|tha|kudu))?[\s?.!]*", original, re.I)) \
            and LIST.search(original) and not count_q and "dish_exists" not in skip and not any(
            rx.search(t) for rx in (SALES, OFFERS, POSTS, REVIEWS, STAFF, JOBS, APPLICANTS, PLAN, CATEGORY, OUT_OF_STOCK,
                                    BESTSELLER, COSTLY, CHEAP, TOP_SELL, LEAST_SELL)):
        return ("py", "dish_exists", {"strict": False, "all": True})
    if CATEGORY.search(t) or re.search(r"\b\w+ (la|le) enna\b|\bin (the )?\w+ category\b", t, re.I):
        if not re.search(r"wise|each|per|வாரியாக|ஒவ்வொரு", t, re.I) and "category_dishes" not in skip:
            return ("py", "category_dishes", {})    # None if no category name -> asked again with skip
    other_topic = any(rx.search(t) for rx in (STAFF, OFFERS, POSTS, REVIEWS, JOBS, APPLICANTS, FOLLOW, WALKIN,
                                              SHARES, PLAN, CATEGORY, OUT_OF_STOCK, BESTSELLER, ATTENDANCE))
    price_word = bool(re.search(r"\b(price|prices|vilai|rate|cost)\b|விலை", original, re.I))
    # "evlo" alone (how much / how many) only means a price when nothing else in the question is a topic
    if PRICE_OF.search(t) and not (COSTLY.search(t) or CHEAP.search(t)) and not SALES.search(t) \
            and not other_topic and "dish_price" not in skip \
            and (price_word or not re.search(r"\b(dishes|items|menu)\b", t, re.I)):
        return ("py", "dish_price", {"strict": price_word})   # None if no dish name -> asked again with skip

    # ---------------- customers / marketing ----------------
    if (REVIEWS.search(t) or re.search(r"rating|மதிப்பீடு", t, re.I)) and BAD_REV.search(t):
        if count_q:
            return "SELECT COUNT(*) AS bad_reviews FROM vendor_reviews WHERE is_hidden = 0 AND rating <= 2"
        return ("SELECT rating, comment, created_at FROM vendor_reviews WHERE is_hidden = 0 AND rating <= 2 "
                "ORDER BY created_at DESC LIMIT 50")
    if (REVIEWS.search(t) or re.search(r"rating|மதிப்பீடு", t, re.I)) and RATING_BREAK.search(t):
        return "SELECT rating, COUNT(*) AS reviews FROM vendor_reviews WHERE is_hidden = 0 GROUP BY rating ORDER BY rating DESC"
    if OFFERS.search(t):
        active = bool(re.search(r"\b(active|current|running|ippo|now|valid|live|expire\w*|mudiy\w*|ending)\b|தற்போதைய|நடப்பு", t, re.I))
        ended = bool(re.search(r"\b(ended|expired|over|old|past|previous|finished|mudinj\w*|mudinch\w*|pazhaya|palaya)\b|முடிந்த|பழைய", t, re.I))
        return None if "offers" in skip else ("py", "offers", {"which": "ended" if ended else "all" if count_q and not active else "active", "count": count_q})
    if POSTS.search(t) and not re.search(r"\bjob", t, re.I):
        if RECENT.search(t) and not count_q and not tf and not POST_TOP.search(t):
            n = _limit(t, 5 if re.search(r"\b(posts|reels|videos|posters)\b", original, re.I) else 1, True)
            kind = next((k for k, rx in (("video", r"\b(videos?|reels?)\b"), ("poster", r"\bposters?\b"))
                         if re.search(rx, t, re.I)), None)
            return ("SELECT id AS post_no, post_type, created_at FROM posts "
                    + (f"WHERE post_type = '{kind}' " if kind else "") + f"ORDER BY created_at DESC, id DESC LIMIT {n}")
        if POST_TOP.search(t) and not count_q:
            return ("SELECT p.id AS post_no, p.post_type, m.views, m.likes, m.shares, m.saves FROM posts p "
                    "JOIN feed_post_metrics m ON m.post_id = p.id ORDER BY m.views DESC, m.likes DESC LIMIT 5")
        return ("SELECT COUNT(*) AS posts, COALESCE(SUM(p.post_type = 'video'), 0) AS videos, "
                "COALESCE(SUM(p.post_type = 'poster'), 0) AS posters, COALESCE(SUM(m.views), 0) AS views, "
                "COALESCE(SUM(m.likes), 0) AS likes FROM posts p LEFT JOIN feed_post_metrics m ON m.post_id = p.id")
    if WALKIN.search(t):
        return "SELECT COUNT(*) AS walkins FROM walkin" + (f" WHERE {tf[0]}" if tf else "")
    if DIRECTIONS.search(t) and COUNT.search(t):
        return "SELECT COUNT(*) AS directions FROM get_direction" + (f" WHERE {tf[0]}" if tf else "")
    if SHARES.search(t) and not POSTS.search(t):
        return "SELECT COUNT(*) AS shares FROM shares" + (f" WHERE {tf[0]}" if tf else "")
    return None


# ======================================================================= role ownership (no-mingling)
ALL_ROLES = {"secretary", "hr", "admin", "marketing", "accounting"}
HANDLER_OWNER = {
    "help": ALL_ROLES, "not_available": ALL_ROLES,
    "daily_summary": {"secretary"},
    "priority_plan": {"secretary"},
    "risk_radar": {"secretary"},
    "expenses_summary": {"accounting"},
    "how_to_check": ALL_ROLES,
    "campaign_analytics": {"marketing"},
    "feedback_reply": {"admin"},
    "reviews_summary": {"admin"},
    "shop_ratings": {"admin"},
    "bill_priority": {"accounting"},
    "salary_breakdown": {"hr", "accounting"},
    "salary": {"accounting"}, "staff_salaries": {"accounting"}, "staff_list": {"hr"},
    "compare": {"marketing"}, "top_dishes": {"marketing"}, "online_orders": {"accounting"},
    "dish_price": {"admin"}, "dish_exists": {"admin"}, "dish_description": {"admin"}, "avg_price": {"admin"},
    "activity": {"admin"}, "no_attendance": {"hr"}, "attendance_day": {"hr"},
    "post_shares": {"marketing"}, "offer_shares": {"marketing"}, "share_split": {"admin"},
    "plan_list": {"admin"}, "plan_left": {"admin"},
    "missing_dishes": {"admin"}, "tips": {"marketing"}, "post_saves": {"marketing"}, "repeat_customers": {"marketing"},
    "staff_paid_total": {"accounting"},
    "bank_balance": {"accounting"}, "accounts_summary": {"accounting"}, "profit_info": {"accounting"},
    "account_status": {"admin"}, "profile_status": {"admin"}, "vendor_id": {"admin"},
    "registered": {"admin"}, "my_plan": {"admin"}, "paid_to_ziddu": {"accounting"}, "method_total": {"accounting"},
    "salary_due": {"accounting"}, "salary_paid": {"accounting"}, "salary_filter": {"accounting"},
    "bill_detail": {"accounting", "marketing"}, "cancelled_orders": {"accounting", "marketing"},
    "guest_count": {"accounting"}, "top_revenue": {"marketing"}, "compare_periods": {"marketing"}, "peak_hours": {"marketing"},
    "day_average": {"marketing"}, "source_orders": {"accounting"}, "dish_sold": {"marketing"},
    "late_staff": {"hr"}, "attendance_rank": {"hr"}, "never_came": {"hr"},
    "job_applicants": {"hr"}, "joined": {"hr"}, "staff_by": {"hr"}, "job_posts": {"hr"},
    "category_dishes": {"admin"}, "offers": {"marketing"},
    # staff_person: decided by the question (salary -> accounting, otherwise hr), see owner()
}
PROFILE_OWNER = {"address": "admin", "timings": "admin", "name": "admin", "category": "admin",
                 "status": "admin", "details": "admin"}
SALARY_WORDS = _rx(r"\b(salary|salaries|sambalam|wages?|pay|paid|payment|tharom|kudukkurom)\b|சம்பள")
ACCOUNTING_TABLES = {"vendor_payments", "staff_salary_payments", "vendor_employee_payment_history",
                     "vendor_subscription_payment_history", "walkin"}
HR_TABLES = {"staff", "employees", "attendance", "hiring_posts", "applicants", "employment_progress", "calls",
             "employee_layoff", "employee_resignation"}
ADMIN_MENU_TABLES = {"menu_items", "menu_categories", "menu_sub_categories", "vendor_reviews"}
MARKETING_TABLES = {"offers", "posts", "feed_post_metrics"}
ADMIN_TABLES = {"vendor_onboarding_payment_status", "payment_plans", "vendor_profile_visits", "get_direction",
                "follows", "shares"}


def sql_tables(sql: str) -> set[str]:
    return {t.lower() for t in re.findall(r"\b(?:from|join)\s+`?(\w+)`?", sql, re.I)}


def sql_owner(sql: str) -> str | None:
    """Which manager a rule-based query belongs to."""
    tables, s = sql_tables(sql), sql.lower()
    if tables & ACCOUNTING_TABLES:
        return "accounting"
    if "attendance" in tables and "is_vendor_paid" in s:
        return "accounting"                      # unpaid attendance days = money owed
    if "bills" in tables:
        return "accounting" if ("'pending'" in s or "group by payment_method" in s
                                 or "lower(payment_method)" in s or "order_type" in s) else "marketing"
    if tables & HR_TABLES:
        return "hr"
    if tables & MARKETING_TABLES:
        return "marketing"
    if tables & ADMIN_MENU_TABLES:
        return "admin"
    if tables & ADMIN_TABLES:
        return "admin"
    if "vendors" in tables:
        return "admin"
    return None


def owner(spec, text: str) -> set[str]:
    """Roles allowed to answer this matched question (SQL string or ("py", name, kw))."""
    if isinstance(spec, tuple):
        name = spec[1]
        if name == "staff_person":
            return {"accounting"} if SALARY_WORDS.search(text) else {"hr"}
        if name == "activity":
            return {"accounting"} if spec[2].get("kind") == "walkin" else {"admin"}
        return HANDLER_OWNER.get(name, ALL_ROLES)
    o = sql_owner(spec)
    if o == "marketing" and isinstance(spec, str) and "bills" in sql_tables(spec):
        return {"marketing", "accounting"}
    return {o} if o else ALL_ROLES


ROLE_HINTS = [   # for questions no rule matched: guess the owning tab from its words
    ("accounting", _rx(r"\b(salary|salaries|sambalam|wages?|payments? history|paid staff|unpaid|pending bills?|bill\s*priority|expense\s*alert|cash|upi|"
                       r"payment method|subscription payments?|plan payments?|walk.?ins?|orders?)\b|சம்பள|நிலுவை|நேரில்|வாக்[\s-]?இன்")),
    ("admin", _rx(r"\b(verified|verification|verify|subscription|plan|expiry|expire|renew|followers?|follows?|"
                  r"shares?|directions?|profile visits?|visitors?|menu|dish|dishes|items?|food|price|vilai|category|"
                  r"address|timings?|shop name|kadai|reviews?|ratings?|feedback|customers? feedback)\b|"
                  r"\b(?:shop|kadai|store|business|hotel)\b.{0,30}\b(?:name|peru|peyar)\b.{0,30}\b(?:change|maath\w*|math\w*|update|edit|rename)\b|"
                  r"சந்தா|பின்தொடர்|மெனு|உணவு|விலை|முகவரி|ரிவ்யூ|மதிப்பீடு")),
    ("hr", _rx(r"\b(staff|employees?|workers?|attendance|present|absent|leave|hiring|hire|jobs?|applicants?|"
               r"candidates?|interviews?|resign\w*|layoffs?|calls?)\b|ஊழியர்|வருகை|விடுப்பு|நேர்காணல்")),
    ("marketing", _rx(r"\b(sales?|revenue|income|bills?|selling|sold|vithadhu|vithathu|vyabaram|offers?|discount|"
                      r"posters?|videos?|reels?|posts?|campaigns?|views?|likes?)\b|விற்பனை|ஆஃபர்|போஸ்டர்|வீடியோ")),
]


def guess_role_has(role: str, text: str) -> bool:
    """Does the text also contain words of this role? (then it is not clearly another tab's question)"""
    import language as L
    t = text + (" " + L.tamil_to_english(text) if L.TAMIL_SCRIPT_RE.search(text) else "")
    return any(r == role and rx.search(t) for r, rx in ROLE_HINTS)


def guess_role(text: str) -> str | None:
    import language as L
    t = text + (" " + L.tamil_to_english(text) if L.TAMIL_SCRIPT_RE.search(text) else "")
    for role, rx in ROLE_HINTS:
        if rx.search(t):
            return role
    return None


# ======================================================================= follow-up helpers
TIME_PATTERNS = [rx for rx, _ in PERIOD_LABELS] + [MONTH_RX, _SPAN.pattern, _WEEKEND.pattern, *[rf"(?<!\w)(?:last |pona )?(?:{rx})(?!\w)" for _, rx in _DAY_WORDS[:7]],
    r"\b(today|inniku|innaiku|indru|yesterday|nethu|netru)\b", r"இன்று|நேற்று|இன்னைக்கு"]
TOPIC_RXS = None


def has_time(text: str) -> bool:
    return any(re.search(rx, text, re.I) for rx in TIME_PATTERNS)


def strip_time(text: str) -> str:
    for rx in TIME_PATTERNS:
        text = re.sub(rx, " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def has_topic(text: str) -> bool:
    """Does the message name what it is about (sales, staff, menu, ...)? 'pona maasam?' does not."""
    global TOPIC_RXS
    if TOPIC_RXS is None:
        TOPIC_RXS = [MENU, STAFF, SALES, REVIEWS, JOBS, APPLICANTS, ATTENDANCE, PLAN, OFFERS, FOLLOW, POSTS, WALKIN,
                     SHARES, CATEGORY, CALLS, INTERVIEW, LEAVE, ABSENT, RESIGN, COSTLY, CHEAP, OUT_OF_STOCK,
                     TOP_SELL, AVG_BILL, BIG_BILL, PAY_METHOD, PENDING, DIRECTIONS,
                     _rx(r"\b(salary|sambalam|address|timing|price|vilai|rating)\b|சம்பள|முகவரி|விலை")]
    import language as L
    t = text + (" " + L.tamil_to_english(text) if L.TAMIL_SCRIPT_RE.search(text) else "")
    return any(rx.search(t) for rx in TOPIC_RXS)


def match(original: str, english: str, skip=()):
    sp = special(original, english, skip)
    if sp is not None:
        return sp
    t = f"{original} || {english}"
    tt = time_text(original, english)
    lst = _wants_list(t)

    # ---------------- menu ----------------
    if MENU.search(t) or CATEGORY.search(t) or COSTLY.search(t) or CHEAP.search(t) or OUT_OF_STOCK.search(t):
        if CATEGORY.search(t) and (COUNT.search(t) or re.search(r"wise|each|per", t, re.I)):
            return ("SELECT c.category_name, COUNT(m.id) AS dishes FROM menu_categories c "
                    "LEFT JOIN menu_items m ON m.menu_category_id = c.id GROUP BY c.id, c.category_name "
                    "ORDER BY c.sort_order, c.id")
        if CATEGORY.search(t) and lst:
            return "SELECT category_name FROM menu_categories ORDER BY sort_order, id LIMIT 50"
        if COSTLY.search(t):
            return f"SELECT product_name, price FROM menu_items ORDER BY price DESC LIMIT {_limit(t, 5, True)}"
        if CHEAP.search(t):
            return f"SELECT product_name, price FROM menu_items ORDER BY price ASC LIMIT {_limit(t, 5, True)}"
        if OUT_OF_STOCK.search(t):
            if COUNT.search(t) and not EXPLICIT_LIST.search(t):
                return "SELECT COUNT(*) AS out_of_stock_dishes FROM menu_items WHERE is_available = 0"
            return "SELECT product_name, price FROM menu_items WHERE is_available = 0 LIMIT 50"
        if BESTSELLER.search(t):
            return "SELECT product_name, price FROM menu_items WHERE is_bestseller = 1 LIMIT 50"
        if MENU.search(t) and not (SALES.search(t) or REVIEWS.search(t)):
            if lst:
                return ("SELECT m.product_name, m.price, c.category_name FROM menu_items m "
                        "LEFT JOIN menu_categories c ON c.id = m.menu_category_id "
                        "ORDER BY c.sort_order, c.id, m.sort_order, m.id LIMIT 200")
            if COUNT.search(t):
                return "SELECT COUNT(*) AS menu_items FROM menu_items"

    # ---------------- sales / bills ----------------
    if SALES.search(t):
        tf = _time_filter(tt, "created_at")
        where = "payment_status IN ('paid', 'success')" + (f" AND {tf[0]}" if tf else "")
        single_day = bool(tf and re.match(r"^DATE\(", tf[0]))     # today / yesterday = one day only
        if re.search(r"\b(daily|day wise|daywise|each day|per day|dhinamum|dhinasari|naal vaariya\w*)\b|தினசரி", t, re.I) and not single_day:
            cond = f" AND {tf[0]}" if tf else " AND created_at >= CURDATE() - INTERVAL 6 DAY"
            return ("SELECT DATE(created_at) AS day, COUNT(*) AS bills, SUM(total_price) AS total_sales FROM bills "
                    f"WHERE payment_status IN ('paid', 'success'){cond} GROUP BY DATE(created_at) ORDER BY day LIMIT 50")
        if EXPLICIT_LIST.search(t) and re.search(r"\bbills?\b|பில்", t, re.I):
            return ("SELECT id AS bill_no, total_price, payment_method, created_at FROM bills "
                    f"WHERE {where} ORDER BY created_at DESC LIMIT {_limit(t, 200)}")
        return f"SELECT COUNT(*) AS bills, COALESCE(SUM(total_price), 0) AS total_sales FROM bills WHERE {where}"

    # ---------------- reviews ----------------
    if REVIEWS.search(t):
        if re.search(r"\b(rating|ratings|avg|average|star|stars)\b|ரேட்டிங்|மதிப்பீடு|சராசரி", t, re.I) \
                and not EXPLICIT_LIST.search(t) and not re.search(r"\b([1-5])\s*stars?\b", t, re.I) \
                and "shop_ratings" not in skip:
            return ("py", "shop_ratings", {})
        if not lst and not re.search(r"\b(bad|worst|poor|negative|low|mosam|kammi)\b|மோச", t, re.I) \
                and not AVG.search(t) and not LATEST.search(t) \
                and not re.search(r"\b([1-5])\s*stars?\b", t, re.I) and "reviews_summary" not in skip:
            rtf = _time_filter(tt, "created_at")
            return ("py", "reviews_summary", {"cond": rtf[0] if rtf else None})
        if lst and not (AVG.search(t) and not EXPLICIT_LIST.search(t)) or LATEST.search(t):
            return ("SELECT rating, comment, created_at FROM vendor_reviews WHERE is_hidden = 0 "
                    f"ORDER BY created_at DESC LIMIT {_limit(t, 1 if RECENT.search(t) and not re.search(r'reviews|ratings', original, re.I) else 200)}")
        return "SELECT ROUND(AVG(rating), 2) AS avg_rating, COUNT(*) AS reviews FROM vendor_reviews WHERE is_hidden = 0"

    # ---------------- attendance ----------------
    if ATTENDANCE.search(t) and (STAFF.search(t) or CAME_PEOPLE.search(t) or re.search(r"attendance|present|absent|came|vandhanga|vanthanga",
                                                                                  t, re.I)):
        tf = _time_filter(tt, "a.attendance_date") or ("a.attendance_date = CURDATE()", "")
        return ("SELECT COALESCE(e.name, s.role) AS name, a.attendance_date, a.check_in, a.check_out, a.is_leave "
                "FROM attendance a JOIN staff s ON s.id = a.staff_id LEFT JOIN employees e ON e.id = s.employee_id "
                f"WHERE {tf[0]} ORDER BY a.attendance_date DESC LIMIT 50")

    # ---------------- staff ----------------
    if STAFF.search(t) and not APPLICANTS.search(t):
        if re.search(r"\bsalar(y|ies)\b|sambalam|\btharom\b|\bkudukkurom\b|\bkodukkurom\b|\bwages?\b|சம்பள", t, re.I) \
                and "staff_salaries" not in skip:
            return ("py", "staff_salaries", {})   # readable lines + totals per pay type
        if lst and "staff_list" not in skip:
            return ("py", "staff_list", {})       # HR: names, roles, type (salary belongs to Accounting)
        if lst:
            return ("SELECT COALESCE(e.name, s.role) AS name, s.role, s.staff_type "
                    "FROM staff s LEFT JOIN employees e ON e.id = s.employee_id ORDER BY s.id LIMIT 50")
        return "SELECT COUNT(*) AS staff FROM staff"

    # ---------------- hiring ----------------
    if APPLICANTS.search(t):
        atime = _time_filter(tt, "created_at")
        people_count = re.search(r"\b(evlo|evalo|ethana|enthana|ethna|how many)\s*(peru|per|people)\b|எத்தனை பேர்",
                                 t, re.I)
        if COUNT.search(t) and (not EXPLICIT_LIST.search(t) or people_count):   # "applicants evlo peru" = a count
            return "SELECT COUNT(*) AS applicants, COALESCE(SUM(selection_status = 'hired'), 0) AS hired FROM applicants" + (
                f" WHERE {atime[0]}" if atime else "")
        return ("SELECT e.name, h.job_role, a.selection_status, a.created_at FROM applicants a "
                "JOIN hiring_posts h ON h.id = a.hiring_post_id LEFT JOIN employees e ON e.id = a.employee_id "
                + (f"WHERE {_time_filter(tt, 'a.created_at')[0]} " if atime else "") + "ORDER BY a.created_at DESC LIMIT "
                + str(_limit(t, 1 if LATEST.search(t) and not re.search(r"\b(applicants|candidates|applications)\b", original, re.I) else 50)))
    if JOBS.search(t):
        if COUNT.search(t) and not EXPLICIT_LIST.search(t):
            return "SELECT COUNT(*) AS job_posts, SUM(is_jobavailable = 1) AS open_jobs FROM hiring_posts"
        if re.search(r"\b(closed?|moodi\w*|mudinj\w*|filled|expired|not open|not available)\b|மூடிய|முடிந்த", t, re.I):
            return ("SELECT job_role, salary, COALESCE(salary_type, 'unknown') AS salary_type, job_type, created_at AS posted_on FROM hiring_posts WHERE is_jobavailable = 0 "
                    "ORDER BY created_at DESC LIMIT 200")
        if re.search(r"\b(open|openings?|available|active|current|vacanc\w*|thirandh\w*)\b|திறந்த|காலி", t, re.I):
            return ("SELECT job_role, salary, COALESCE(salary_type, 'unknown') AS salary_type, vacancies AS open_vacancies, job_type, created_at AS posted_on FROM hiring_posts WHERE is_jobavailable = 1 "
                    "ORDER BY created_at DESC LIMIT 200")
        return ("SELECT job_role, salary, COALESCE(salary_type, 'unknown') AS salary_type, vacancies, job_type, is_jobavailable FROM hiring_posts "
                "ORDER BY is_jobavailable DESC, created_at DESC LIMIT 200")

    # ---------------- plan / offers / followers ----------------
    if PLAN.search(t) and re.search(r"\b(payments?|paid|history|transactions?|bills?|invoices?|kat[ti]\w*|kuduth\w*|spent)\b|கட்டண", t, re.I):
        return ("SELECT plan_name, plan_type, amount_paise / 100 AS amount, status, payment_method, "
                "COALESCE(paid_at + INTERVAL 330 MINUTE, created_at) AS date FROM vendor_subscription_payment_history "
                "ORDER BY date DESC LIMIT 50")      # Accounting: what was paid for subscriptions
    if PLAN.search(t):
        return ("py", "my_plan", {})
    if OFFERS.search(t):
        if re.search(r"\b(active|current|running|ippo)\b", t, re.I):
            return ("SELECT offer_type, offer_value, validity_from, validity_to FROM offers "
                    "WHERE validity_to >= UTC_TIMESTAMP() OR validity_to IS NULL LIMIT 50")
        if COUNT.search(t) and not EXPLICIT_LIST.search(t):
            return "SELECT COUNT(*) AS offers FROM offers"
        return "SELECT offer_type, offer_value, validity_from, validity_to FROM offers ORDER BY id DESC LIMIT 50"
    if FOLLOW.search(t):
        return ("SELECT (SELECT COUNT(*) FROM follows) AS followers, "
                "(SELECT COUNT(*) FROM vendor_profile_visits) AS profile_visits")
    return None
