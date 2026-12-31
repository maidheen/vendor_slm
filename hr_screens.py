"""HR Manager: applicant / resume screening and trial calls, with the mobile app's screen and action fields.

ziddu_db keeps, for each applicant: the name (employees), the job applied for and its requirements (hiring_posts:
experience, age_range, gender), the status and the dates (applicants). It has NO phone number, age, years of
experience or resume text - so those are never made up: the reply says they are not recorded, and the app opens
the candidate's own resume screen (applicant_id) where the vendor sees them.

    screening(cur, vendor_id, text, lang) -> (reply, ui) | None
    call(cur, vendor_id, text, lang)      -> (reply, ui) | None
ui: {"screen": "applicants", "applicants": [...], "applicant_id": first id}
    {"action": "call_candidate", "candidate_name": ..., "applicant_id": ..., "phone": None, "screen": "call_dialer"}
Every query filters by vendor_id (one vendor never sees another's applicants).
"""
from __future__ import annotations

import re

import language as L

SCREEN_RE = re.compile(
    r"\b(resume\w*|cv|candidates?\s+(details?|profile\w*)|applicants?\s+(details?|profile\w*)|screen\w*|"
    r"yaar\s*ellaam\s*apply|yaarellaam\s*apply|yaaru\s*apply|who\s+(all\s+)?applied|apply\s+panni\w*\s+(yaar|yaaru))\b|"
    r"ரெஸ்யூம்|ரெசியூம்|அப்ளை\s*பண்ணி|யாரெல்லாம்\s*அப்ளை|விண்ணப்பித்த", re.I)
CALL_RE = re.compile(r"\b(call|kaal|phone|kooppidu|koopidu|dial)\b.*?\b(pannu|pannunga|panni|podu|seyyi|do|make|panna)\b|"
                     r"\bcall\s+(him|her|them|avanga|avan|aval)\b|\b(call|dial)\s+\w+|கால்\s*பண்ணு|போன்\s*பண்ணு|கூப்பிடு", re.I)
SHORT_RE = re.compile(r"short\s*-?\s*list\w*|ஷார்ட்லிஸ்ட்|தேர்வான", re.I)
STATUS = {"applied": ("applied", "அப்ளை பண்ணிருக்காங்க", "apply pannirukkaanga"),
          "shortlisted": ("shortlisted", "ஷார்ட்லிஸ்ட்", "shortlist"),
          "hired": ("hired", "வேலைக்கு எடுத்தாச்சு", "hire aagiyachu"),
          "rejected": ("rejected", "ரிஜெக்ட்", "reject")}


def _t(lang, en, ta, tg):
    return {L.EN: en, L.TA: ta}.get(lang, tg)


def _i(lang):
    return {L.EN: 0, L.TA: 1}.get(lang, 2)


def _rows(cur, vendor_id: int, status: str | None = None, limit: int = 20) -> list[dict]:
    sql = ("SELECT a.id, a.employee_id, COALESCE(e.name, '') AS name, COALESCE(h.job_role, '') AS role, a.selection_status AS status, "
           "a.created_at, a.interview_at, h.experience, h.age_range, h.gender "
           "FROM applicants a LEFT JOIN employees e ON e.id = a.employee_id "
           "LEFT JOIN hiring_posts h ON h.id = a.hiring_post_id AND h.vendor_id = a.vendor_id "
           "WHERE a.vendor_id = %s")
    args = [vendor_id]
    if status:
        sql += " AND a.selection_status = %s"
        args.append(status)
    cur.execute(sql + f" ORDER BY a.created_at DESC LIMIT {int(limit)}", args)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) if not isinstance(r, dict) else r for r in cur.fetchall()]


def _need(r: dict, lang: str) -> str:
    """The post's own requirements: what the vendor compares the resume with."""
    parts = []
    if r.get("experience"):
        parts.append(_t(lang, f"experience {r['experience']}", f"எக்ஸ்பீரியன்ஸ் {r['experience']}", f"experience {r['experience']}"))
    if r.get("age_range"):
        parts.append(_t(lang, f"age {r['age_range']}", f"ஏஜ் {r['age_range']}", f"age {r['age_range']}"))
    if r.get("gender") and r["gender"] != "any":
        parts.append(r["gender"])
    return ", ".join(parts)


def _meta(r: dict, resume: dict | None = None) -> dict:
    """age / years_experience / phone / skills / resume_url only from the app's resume_data (None = not provided)."""
    rd = resume or {}
    return {"applicant_id": r["id"], "name": r["name"], "applied_role": r["role"], "status": r["status"],
            "applied_on": r["created_at"].strftime("%Y-%m-%d") if r.get("created_at") else None,
            "requirement": {"experience": r.get("experience"), "age_range": r.get("age_range"), "gender": r.get("gender")},
            "age": rd.get("age"), "years_experience": rd.get("experience_years"), "phone": rd.get("phone"),
            "skills": rd.get("skills"), "resume_url": rd.get("resume_url")}


def screening(cur, vendor_id: int, text: str, lang: str) -> tuple[str, dict] | None:
    if not SCREEN_RE.search(text or "") and not (SHORT_RE.search(text or "") and re.search(
            r"\b(yaar\w*|yaru|who|list|kaattu|show|sollu)\b|pann?in?a?vang\w*|aana?vang\w*|aayirukk\w*|aagirukk\w*|யார்|காட்டு|லிஸ்ட்",
            text, re.I) and not re.search(r"\b(?:ethana|ethanai|evlo|evvalavu|how\s+many|count)\b|எத்தனை|எவ்வளவு", text, re.I)):
        return None
    short = bool(SHORT_RE.search(text or ""))
    rows = _rows(cur, vendor_id, "shortlisted" if short else None)
    if not short:
        rows = [r for r in rows if r["status"] in ("applied", "shortlisted")] or rows
    if not rows:
        return _t(lang, "No one has applied yet, boss. A job post brings applicants in.",
                  "இன்னும் யாரும் அப்ளை பண்ணல பாஸ். ஒரு வேலை அறிவிப்பு போட்டா அப்ளிகேஷன் வரும்.",
                  "Innum yaarum apply pannala boss. Oru job post pottaa applications varum."), {"screen": "applicants", "applicants": []}
    i = _i(lang)
    lines = []
    for n, r in enumerate(rows[:8], 1):
        need = _need(r, lang)
        line = f"{n}. {r['name'] or '-'} - {r['role'] or '-'} - {STATUS.get(r['status'], (r['status'],) * 3)[i]}"
        lines.append(line + (f" ({_t(lang, 'needs', 'தேவை', 'thevai')}: {need})" if need else ""))
    head = _t(lang, f"{len(rows)} applicants, boss:", f"{len(rows)} பேர் அப்ளை பண்ணிருக்காங்க பாஸ்:",
              f"{len(rows)} per apply pannirukkaanga boss:") if not short else \
        _t(lang, f"{len(rows)} shortlisted, boss:", f"{len(rows)} பேர் ஷார்ட்லிஸ்ட் ஆயிருக்காங்க பாஸ்:",
           f"{len(rows)} per shortlist aayirukkaanga boss:")
    note = _t(lang, "Age, years of experience and phone are not recorded in Ziddu data - I'm opening each resume so you can check.",
              "வயசு, எக்ஸ்பீரியன்ஸ் வருஷம், போன் நம்பர் Ziddu data-ல பதிவு ஆகல - ரெஸ்யூம் ஸ்கிரீன் திறக்கிறேன், அங்க பாருங்க பாஸ்.",
              "Age, experience years, phone Ziddu data la record aagala - resume screen open panren, anga paarunga boss.")
    first = rows[0]["name"] or ""
    tip = _t(lang, f"Shall we do a trial call? Say \"call {first}\".", f"ட்ரையல் கால் பண்ணலாமா? \"{first}-க்கு கால் பண்ணு\" னு சொல்லுங்க.",
             f"Trial call pannalaamaa? \"{first} ku call pannu\" nu sollunga.") if short and first else ""
    reply = "\n".join([head, *lines, note] + ([tip] if tip else []))
    ui = {"screen": "shortlist" if short else "applicants", "applicants": [_meta(r) for r in rows[:8]],
          "applicant_id": rows[0]["id"]}
    return reply, ui


def _find(rows: list[dict], text: str) -> dict | None:
    """The applicant named in the text: as written, or a Tamil-script / misheard name that sounds the same."""
    import media_bridge
    import tanglish_normalizer
    t = (text or "").lower()
    for r in rows:
        name = (r["name"] or "").lower()
        if name and re.search(rf"(?<![\w\u0B80-\u0BFF]){re.escape(name)}", t):
            return r
    words = [tanglish_normalizer._romanize(w) if re.search(r"[\u0B80-\u0BFF]", w) else w
             for w in re.findall(r"[\w\u0B80-\u0BFF]+", re.sub(r"-?(க்கு|கு|ku|kku|ukku)\b", " ", t))]
    for r in rows:
        name = (r["name"] or "").lower().split(" ")[0]
        if len(name) >= 3 and any(len(w) >= 3 and media_bridge.phonetic_same(w, name) for w in words):
            return r
    ta = [_sound(tanglish_normalizer._romanize(w)) for w in re.findall(r"[\u0B80-\u0BFF]+", t)]
    for r in rows:                                 # "லக்கி" (lakki) is "Lucky": Tamil script has one a/u vowel and no "ck"
        name = _sound((r["name"] or "").lower().split(" ")[0])
        if len(name) >= 3 and name in ta:
            return r
    return None


def _sound(w: str) -> str:
    w = re.sub(r"ck", "k", (w or "").lower())
    w = re.sub(r"ph", "f", w)
    w = re.sub(r"y$", "i", w)
    w = re.sub(r"([^aeiou])\1+", r"\1", w)
    return re.sub(r"[aeiou]+", "a", w)


def call(cur, vendor_id: int, text: str, lang: str, resumes: dict | None = None) -> tuple[str, dict] | None:
    if not CALL_RE.search(text or ""):
        return None
    rows = _rows(cur, vendor_id, limit=200)
    hits = find_all(rows, text or "")
    if len(hits) > 1:                       # one person, several jobs: the same person - prefer the active application
        active = [x for x in hits if x["status"] in ("shortlisted", "interview")] or [x for x in hits if x["status"] != "rejected"]
        hits = active[:1] if active else hits[:1]
    r = hits[0] if hits else None
    if not r and SHORT_RE.search(text or ""):
        r = next((x for x in rows if x["status"] == "shortlisted"), None)
    if not r:
        return None
    name = r["name"]
    phone = ((resumes or {}).get(r["id"]) or {}).get("phone")
    if phone:
        reply = _t(lang, f"Calling {name} ({r['role']}) for a trial call, boss - {phone}.",
                   f"{name} ({r['role']})-க்கு ட்ரையல் கால் பண்றேன் பாஸ் - {phone}.",
                   f"{name} ({r['role']}) ku trial call panren boss - {phone}.")
        return reply, {"action": "call_candidate", "candidate_name": name, "applicant_id": r["id"], "phone": phone,
                       "phone_source": "resume_data", "needs_phone": False, "screen": "call_dialer"}
    reply = _t(lang, f"Opening the dialer for a trial call with {name} ({r['role']}). Their phone number is not in Ziddu data - "
                     f"pick it from the resume screen.",
               f"{name} ({r['role']})-க்கு ட்ரையல் கால் பண்ண டயலர் திறக்கிறேன் பாஸ். போன் நம்பர் Ziddu data-ல இல்ல - "
               f"ரெஸ்யூம் ஸ்கிரீன்ல இருந்து எடுத்துக்கோங்க.",
               f"{name} ({r['role']}) ku trial call panna dialer open panren boss. Phone number Ziddu data la illa - "
               f"resume screen la irundhu edunga.")
    return reply, {"action": "call_candidate", "candidate_name": name, "applicant_id": r["id"], "phone": None,
                   "phone_source": None, "needs_phone": True, "screen": "call_dialer"}


# ---------------------------------------------------------------- one named applicant (resume / screening / details)
OPEN_RE = re.compile(r"\b(resume\w*|cv|profile|biodata|bio\s*data)\b|ரெஸ்யூம்|ரெசியூம்|பயோடேட்டா", re.I)
ASSESS_RE = re.compile(r"\b(suit\w*|fit|fits|match\w*|eligible|qualif\w*|screen\s*pann\w*|check\s*pann\w*|"
                       r"sari\s*var\w*|ok\s*a(?:a|ga)?\s*irupp\w*|set\s*aagu\w*|edukkalaam\w*|edukalama\w*)\b|பொருந்து\S*|சரியா\s*வரு\S*", re.I)
DETAIL_RE = re.compile(r"\b(age|vayasu|vayadhu|experience|exp|anubavam|skills?|phone|number|mobile|contact)\b|"
                       r"வயசு|வயது|எக்ஸ்பீரியன்ஸ்|அனுபவம்|ஸ்கில்|போன்|நம்பர்", re.I)


def find_all(rows: list[dict], text: str) -> list[dict]:
    """Every applicant row of the person named in the text (one person can apply to several jobs)."""
    r = _find(rows, text)
    if not r:
        return []
    same = [x for x in rows if (x.get("employee_id") and x.get("employee_id") == r.get("employee_id"))
            or (not x.get("employee_id") and x["name"] == r["name"])]
    t = (text or "").lower()
    by_role = [x for x in same if x["role"] and x["role"].lower() in t]
    return by_role or same


def _pick_one(named: list[dict], text: str) -> list[dict]:
    """Several rows: a job role or a list number in the text picks one."""
    if len(named) <= 1:
        return named
    m = re.fullmatch(r"\W*(\d{1,2})\W*", text or "")
    if m and 1 <= int(m[1]) <= len(named):
        return [named[int(m[1]) - 1]]
    return named


def clarify(named: list[dict], lang: str) -> tuple[str, dict]:
    i = _i(lang)
    opts = [f"{n}. {r['name']} - {r['role'] or '-'} ({STATUS.get(r['status'], (r['status'],) * 3)[i]})" for n, r in enumerate(named, 1)]
    head = _t(lang, f"{named[0]['name']} applied for more than one job, boss. Which one?",
              f"{named[0]['name']} ஒண்ணுக்கு மேல வேலைக்கு அப்ளை பண்ணிருக்காங்க பாஸ். எந்த ஜாப்?",
              f"{named[0]['name']} onnukku mela job ku apply pannirukkaanga boss. Endha job?")
    return "\n".join([head, *opts]), {"screen": "applicants", "applicants": [_meta(r) for r in named], "applicant_id": None}


def open_resume(r: dict, resume: dict | None, lang: str) -> tuple[str, dict]:
    rd = resume or {}
    have = [k for k in ("age", "experience_years", "skills", "phone", "resume_url") if rd.get(k) not in (None, [], "")]
    known = ""
    if have:
        bits = []
        if rd.get("age") is not None:
            bits.append(_t(lang, f"age {rd['age']}", f"வயசு {rd['age']}", f"age {rd['age']}"))
        if rd.get("experience_years") is not None:
            bits.append(_t(lang, f"{rd['experience_years']:g} yrs experience", f"{rd['experience_years']:g} வருஷ எக்ஸ்பீரியன்ஸ்",
                           f"{rd['experience_years']:g} years experience"))
        if rd.get("skills"):
            bits.append(", ".join(rd["skills"][:5]))
        known = (" - " + ", ".join(bits)) if bits else ""
    reply = _t(lang, f"Opening {r['name']}'s resume ({r['role'] or '-'}){known}.",
               f"{r['name']} ரெஸ்யூம் திறக்கிறேன் பாஸ் ({r['role'] or '-'}){known}.",
               f"{r['name']} resume open panren boss ({r['role'] or '-'}){known}.")
    if not rd:
        reply += " " + _t(lang, "Age, experience and phone aren't in Ziddu data - see them on the resume screen.",
                          "வயசு, எக்ஸ்பீரியன்ஸ், போன் Ziddu data-ல இல்ல - ரெஸ்யூம் ஸ்கிரீன்ல பாருங்க.",
                          "Age, experience, phone Ziddu data la illa - resume screen la paarunga.")
    return reply, {"action": "open_resume", "screen": "applicants", "applicant_id": r["id"], "applicants": [_meta(r, rd)]}


_LABEL = {"experience": ("experience", "எக்ஸ்பீரியன்ஸ்", "experience"), "age": ("age", "வயசு", "age"), "gender": ("gender", "ஜெண்டர்", "gender")}


def assessment(r: dict, resume: dict | None, lang: str) -> tuple[str, dict]:
    import resume_data
    req = {"experience": r.get("experience"), "age_range": r.get("age_range"), "gender": r.get("gender")}
    res = resume_data.assess(req, resume)
    i = _i(lang)
    lines = []
    for field, ok, detail in res["reasons"]:
        mark = "✓" if ok else ("✗" if ok is False else "?")
        lines.append(f"{mark} {_LABEL[field][i]}: {detail}")
    head = {"suitable": _t(lang, f"{r['name']} looks suitable for {r['role']}, boss.", f"{r['name']} {r['role']} வேலைக்கு சரியா வருவாங்க பாஸ்.",
                           f"{r['name']} {r['role']} velaikku sariyaa varuvaanga boss."),
            "not_suitable": _t(lang, f"{r['name']} doesn't match the {r['role']} post, boss.", f"{r['name']} {r['role']} போஸ்ட்க்கு பொருந்தல பாஸ்.",
                               f"{r['name']} {r['role']} post ku match aagala boss."),
            "needs_details": _t(lang, f"I can't fully decide on {r['name']} for {r['role']} yet, boss - some details are missing.",
                                f"{r['name']} பத்தி முழுசா சொல்ல முடியல பாஸ் - சில டீடெயில்ஸ் இல்ல.",
                                f"{r['name']} pathi muzhusaa solla mudiyala boss - sila details illa.")}[res["verdict"]]
    if not resume:
        lines.append(_t(lang, "(The app hasn't sent this resume's details yet.)", "(இந்த ரெஸ்யூம் டீடெயில்ஸ் ஆப் இன்னும் அனுப்பல.)",
                        "(Indha resume details app innum anuppala.)"))
    ui = {"screen": "applicants", "applicant_id": r["id"], "applicants": [_meta(r, resume)],
          "screening": {"verdict": res["verdict"], "reasons": [{"field": f, "ok": ok, "detail": d} for f, ok, d in res["reasons"]]}}
    return "\n".join([head, *lines]), ui


def detail(r: dict, resume: dict | None, text: str, lang: str) -> tuple[str, dict]:
    rd = resume or {}
    t = (text or "").lower()
    asks = [k for k, rx in (("age", r"age|vayas|vayadh|வயசு|வயது"), ("experience_years", r"exp|anubav|எக்ஸ்|அனுபவ"),
                            ("skills", r"skill|ஸ்கில்"), ("phone", r"phone|number|mobile|contact|போன்|நம்பர்")) if re.search(rx, t)]
    names = {"age": ("age", "வயசு", "age"), "experience_years": ("experience", "எக்ஸ்பீரியன்ஸ்", "experience"),
             "skills": ("skills", "ஸ்கில்ஸ்", "skills"), "phone": ("phone", "போன்", "phone")}
    i = _i(lang)
    parts = []
    for k in asks:
        v = rd.get(k)
        if v in (None, [], ""):
            parts.append(_t(lang, f"{names[k][i]} not provided", f"{names[k][i]} கிடைக்கல", f"{names[k][i]} kidaikkala"))
        else:
            val = ", ".join(v) if isinstance(v, list) else (f"{v:g} years" if k == "experience_years" else str(v))
            parts.append(f"{names[k][i]}: {val}")
    reply = f"{r['name']} ({r['role'] or '-'}) - " + "; ".join(parts) + "."
    if any(rd.get(k) in (None, [], "") for k in asks):
        reply += " " + _t(lang, "The app has to send it (resume_data) - I don't guess.", "ஆப் அனுப்பணும் (resume_data) - நான் ஊகிக்க மாட்டேன் பாஸ்.",
                          "App anuppanum (resume_data) - naan guess panna maatten boss.")
    return reply, {"screen": "applicants", "applicant_id": r["id"], "applicants": [_meta(r, rd)]}


def named(cur, vendor_id: int, text: str, lang: str, resumes: dict | None = None, pick: list[dict] | None = None):
    """Resume / screening / details for ONE named applicant. -> (reply, ui, rows_to_pick) | None
    rows_to_pick: several jobs for that name - asked which one; the next answer is passed back as pick."""
    resumes = resumes or {}
    t = text or ""
    if pick is not None:
        one = _pick_one(pick, t) if re.fullmatch(r"\W*\d{1,2}\W*", t) else \
            ([x for x in pick if x["role"] and x["role"].lower() in t.lower()] or [])
        if len(one) != 1:
            return None
        kind = getattr(pick, "kind", "open")
        r = one[0]
        if kind == "assess":
            return (*assessment(r, resumes.get(r["id"]), lang), None)
        return (*open_resume(r, resumes.get(r["id"]), lang), None)
    kind = "assess" if ASSESS_RE.search(t) else "open" if OPEN_RE.search(t) else "detail" if DETAIL_RE.search(t) else None
    if not kind:
        return None
    rows = _rows(cur, vendor_id, limit=200)
    hits = find_all(rows, t)
    if kind == "detail":                      # hired = staff: their details (phone privacy etc.) stay with the staff answers
        hits = [x for x in hits if x["status"] != "hired"]
    if not hits:
        return None
    if len(hits) > 1:
        reply, ui = clarify(hits, lang)
        rows_to_pick = _Pick(hits)
        rows_to_pick.kind = kind
        return reply, ui, rows_to_pick
    r = hits[0]
    rd = resumes.get(r["id"])
    if kind == "assess":
        return (*assessment(r, rd, lang), None)
    if kind == "detail":
        return (*detail(r, rd, t, lang), None)
    return (*open_resume(r, rd, lang), None)


class _Pick(list):
    kind = "open"
