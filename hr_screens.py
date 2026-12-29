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


def _rows(cur, vendor_id: int, status: str | None = None) -> list[dict]:
    sql = ("SELECT a.id, COALESCE(e.name, '') AS name, COALESCE(h.job_role, '') AS role, a.selection_status AS status, "
           "a.created_at, a.interview_at, h.experience, h.age_range, h.gender "
           "FROM applicants a LEFT JOIN employees e ON e.id = a.employee_id "
           "LEFT JOIN hiring_posts h ON h.id = a.hiring_post_id AND h.vendor_id = a.vendor_id "
           "WHERE a.vendor_id = %s")
    args = [vendor_id]
    if status:
        sql += " AND a.selection_status = %s"
        args.append(status)
    cur.execute(sql + " ORDER BY a.created_at DESC LIMIT 20", args)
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


def _meta(r: dict) -> dict:
    return {"applicant_id": r["id"], "name": r["name"], "applied_role": r["role"], "status": r["status"],
            "applied_on": r["created_at"].strftime("%Y-%m-%d") if r.get("created_at") else None,
            "requirement": {"experience": r.get("experience"), "age_range": r.get("age_range"), "gender": r.get("gender")},
            "age": None, "years_experience": None, "phone": None}      # not in Ziddu data: shown on the resume screen


def screening(cur, vendor_id: int, text: str, lang: str) -> tuple[str, dict] | None:
    if not SCREEN_RE.search(text or "") and not (SHORT_RE.search(text or "") and re.search(r"\b(yaar|yaaru|who|list)\b|யார்", text, re.I)):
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
    return None


def call(cur, vendor_id: int, text: str, lang: str) -> tuple[str, dict] | None:
    if not CALL_RE.search(text or ""):
        return None
    rows = _rows(cur, vendor_id)
    r = _find(rows, text or "")
    if not r and SHORT_RE.search(text or ""):
        r = next((x for x in rows if x["status"] == "shortlisted"), None)
    if not r:
        return None
    name = r["name"]
    reply = _t(lang, f"Opening the dialer for a trial call with {name} ({r['role']}). Their phone number is not in Ziddu data - "
                     f"pick it from the resume screen.",
               f"{name} ({r['role']})-க்கு ட்ரையல் கால் பண்ண டயலர் திறக்கிறேன் பாஸ். போன் நம்பர் Ziddu data-ல இல்ல - "
               f"ரெஸ்யூம் ஸ்கிரீன்ல இருந்து எடுத்துக்கோங்க.",
               f"{name} ({r['role']}) ku trial call panna dialer open panren boss. Phone number Ziddu data la illa - "
               f"resume screen la irundhu edunga.")
    return reply, {"action": "call_candidate", "candidate_name": name, "applicant_id": r["id"], "phone": None,
                   "screen": "call_dialer"}
