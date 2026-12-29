"""Short HR Manager replies the live tests caught (read only, always filtered by vendor_id):

  "ippo enna panna sollu"               -> what to do next: a job post, or the applicants' resumes (never the staff list)
  "yaarlam adhigama leave pottrukanga"  -> staff ranked by leave days in ziddu_db (or: no leave recorded)
  "naa leave pottrukanaa sollunga"      -> the owner asks about themselves: owners have no leave record
  "interview eppo irukku sollunga"      -> the scheduled interviews, else who is shortlisted (trial call tip)
  "en staff listya kamikara"            -> a frustrated "why are you showing this": a short sorry, ask again
"""
import re

import language as L

NEXT_RE = re.compile(r"^\W*(?:(?:ippo|ipo|ippa|appo|ini|naan|naa|boss)\s+)*enna\s+(?:panna|pannanum|pannalaam|pannalam)\s+"
                     r"(?:sollu\w*|solreenga|sollreengala)\W*$|^\W*(?:இப்போ\s+)?என்ன\s+பண்ண(?:ணும்)?\s+சொல்லு\S*\W*$", re.I)
LEAVE_RANK_RE = re.compile(
    r"\b(?:yaar\w*|who|evanga|yevanga)\b.*\b(?:adhig\w*|athig\w*|most|jaasthi|jasthi|neraya|niraiya)\b.*\b(?:leave|leaves|leevu|lv)\b|"
    r"\b(?:adhig\w*|athig\w*|most|jaasthi|neraya)\b.*\b(?:leave|leaves|leevu)\b.*\b(?:yaar\w*|who)\b|"
    r"யார்\S*\s.*(?:அதிகம்|அதிகமா|நிறைய)\s.*லீவ்", re.I)
SELF_LEAVE_RE = re.compile(
    r"^\W*(?:naa|naan|nan|naanu|na)\s+(?:inniku\s+)?leave\w*(?:[\s-]*(?:ah|aa|a|la))?(?:\s+(?:pottirukk?\w*|pottrukk?\w*|potten\w*|"
    r"potruk\w*|irukk?\w*|sollu\w*|da|boss|ah|aa|a)){0,3}\W*$|^\W*(?:am\s+i|i\s+am|was\s+i)\s+on\s+leave\b|"
    r"^\W*நான்\s+லீவ்\S*(?:\s+\S+){0,2}\W*$", re.I)
INTERVIEW_WHEN_RE = re.compile(r"^\W*(?:(?:next|adutha|aduththa|inniku|naalaiku|indha|the|any|ellaa|ella)\s+)*interviews?\b.*\b(?:eppo|epo|eppa|when|enna\s+aach\w*|status|irukk?a|irukku|iruka)\b|"
                               r"\bwhen\s+is\s+(?:the\s+)?interview|இன்டர்வியூ\S*\s.*(?:எப்போ|எப்ப|இருக்கா|இருக்கு)", re.I)
FRUSTRATED_RE = re.compile(
    r"\b(?:en|yen|enn|edhukku|ethuku|ethukku|why)\b.*\b(?:kami\w*(?:kara|kira|kura|ra)|kaat\w*(?:ra|ira|ura)|kaami\w*(?:kara|kira|ra)|"
    r"solra|sollura|showing|show\s+pannura)\b|ஏன்\s.*(?:காமிக்கிற|காட்டுற|சொல்ற)", re.I)


def _t(lang, en, ta, tg):
    return {L.EN: en, L.TA: ta}.get(lang, tg)


def _rows(cur, sql, args=()):
    cur.execute(sql, args)
    return [tuple(r.values()) if isinstance(r, dict) else tuple(r) for r in cur.fetchall()]


def reply(cur, vendor_id: int, text: str, lang: str) -> str | None:
    t = text or ""
    if NEXT_RE.search(t):
        return _t(lang, "Shall we put up a job post for a new role, boss, or look at the applicants' resumes?",
                  "புது வேலைக்கு ஜாப் போஸ்ட் போடலாமா பாஸ், இல்ல அப்ளை பண்ணவங்க ரெஸ்யூம் பாக்கலாமா?",
                  "Pudhu velaikku job post podalaamaa boss, illa apply pannavanga resume paakkalaamaa?")
    if FRUSTRATED_RE.search(t):
        return _t(lang, "Sorry boss, I got a bit mixed up - tell me what you want to see now and I'll do it right away!",
                  "சாரி பாஸ், கொஞ்சம் குழம்பிடுச்சு — இப்போ என்ன பாக்கணும்னு சொல்லுங்க, உடனே பண்ணிடுறேன்!",
                  "Sorry boss, konjam kuzhambiduchu — ippo enna paakkanum nu sollunga, udane pannidren!")
    if SELF_LEAVE_RE.search(t):
        marked = _rows(cur, "SELECT COUNT(*) FROM attendance WHERE vendor_id = %s AND attendance_date = CURDATE()", (vendor_id,))[0][0]
        today = _t(lang, "Today's staff attendance is not marked yet." if not marked else f"Today's attendance is marked for {marked} staff.",
                   "இன்னைக்கு ஸ்டாஃப் அட்டென்டன்ஸ் இன்னும் மார்க் ஆகல." if not marked else f"இன்னைக்கு {marked} ஸ்டாஃப்க்கு அட்டென்டன்ஸ் மார்க் ஆயிருக்கு.",
                   "Inniku staff attendance innum mark aagala." if not marked else f"Inniku {marked} staff ku attendance mark aayirukku.")
        return _t(lang, f"You're the shop owner, boss - there's no leave record for you! {today}",
                  f"நீங்க கடை ஓனர் பாஸ் — உங்களுக்கு லீவ் கணக்கு இல்ல! {today}",
                  f"Neenga kadai owner boss — ungalukku leave kanakku illa! {today}")
    if LEAVE_RANK_RE.search(t):
        rows = _rows(cur, "SELECT COALESCE(e.name, s.role), COUNT(*) FROM attendance a JOIN staff s ON s.id = a.staff_id "
                          "LEFT JOIN employees e ON e.id = s.employee_id WHERE a.vendor_id = %s AND a.is_leave = 1 "
                          "GROUP BY a.staff_id ORDER BY COUNT(*) DESC LIMIT 5", (vendor_id,))
        if not rows:
            return _t(lang, "No one has taken leave yet, boss - there's no leave record in Ziddu.",
                      "இதுவரைக்கும் யாரும் லீவ் போடல பாஸ் — Ziddu-ல லீவ் ரெக்கார்ட் எதுவும் இல்ல.",
                      "Idhuvaraikkum yaarum leave podala boss — Ziddu la leave record edhuvum illa.")
        lines = [f"{n}. {name} - {days} " + _t(lang, "days" if days != 1 else "day", "நாள்", "naal") for n, (name, days) in enumerate(rows, 1)]
        head = _t(lang, "Most leave, boss:", "அதிகமா லீவ் போட்டவங்க பாஸ்:", "Adhigama leave pottavanga boss:")
        return head + "\n" + "\n".join(lines)
    if INTERVIEW_WHEN_RE.search(t):
        rows = _rows(cur, "SELECT COALESCE(e.name, '-'), COALESCE(h.job_role, '-'), a.interview_at FROM applicants a "
                          "LEFT JOIN employees e ON e.id = a.employee_id "
                          "LEFT JOIN hiring_posts h ON h.id = a.hiring_post_id AND h.vendor_id = a.vendor_id "
                          "WHERE a.vendor_id = %s AND a.interview_at IS NOT NULL AND a.interview_at >= NOW() "
                          "ORDER BY a.interview_at LIMIT 5", (vendor_id,))
        if rows:
            lines = [f"{n}. {name} ({role}) - {at.strftime('%d %b, %I:%M %p')}" for n, (name, role, at) in enumerate(rows, 1)]
            return _t(lang, "Upcoming interviews, boss:", "வர்ற இன்டர்வியூஸ் பாஸ்:", "Varra interviews boss:") + "\n" + "\n".join(lines)
        short = [r[0] for r in _rows(cur, "SELECT COALESCE(e.name, '-') FROM applicants a LEFT JOIN employees e ON e.id = a.employee_id "
                                          "WHERE a.vendor_id = %s AND a.selection_status = 'shortlisted' "
                                          "ORDER BY a.created_at DESC LIMIT 5", (vendor_id,))]
        if not short:
            return _t(lang, "No interview is scheduled, boss, and nobody is shortlisted yet.",
                      "இன்டர்வியூ எதுவும் ஷெட்யூல் ஆகல பாஸ், இன்னும் யாரையும் ஷார்ட்லிஸ்ட் பண்ணல.",
                      "Interview edhuvum schedule aagala boss, innum yaaraiyum shortlist pannala.")
        names = ", ".join(short)
        return _t(lang, f"No interview is scheduled yet, boss. {len(short)} shortlisted: {names} - say \"call {short[0]}\" for a trial call.",
                  f"இன்டர்வியூ எதுவும் இன்னும் ஷெட்யூல் ஆகல பாஸ். {len(short)} பேர் ஷார்ட்லிஸ்ட்ல இருக்காங்க: {names} — \"{short[0]}-க்கு கால் பண்ணு\" னு சொன்னா ட்ரையல் கால் பண்ணலாம்.",
                  f"Interview edhuvum innum schedule aagala boss. {len(short)} per shortlist la irukkaanga: {names} — \"{short[0]} ku call pannu\" nu sonna trial call pannalaam.")
    return None
