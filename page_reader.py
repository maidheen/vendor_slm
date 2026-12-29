"""Active page reader: the app says which screen is open (page_context in POST /api/ask) and "idhu enna page?",
"inga enna details irukku?", "idha read pannu", "இங்கே என்ன இருக்கு?", "இதை வாசி" read THAT screen's live data
from ziddu_db in short spoken Tamil / Tanglish / English. Read only, always filtered by vendor_id, no phone numbers.
"""
import re

import language as L

PAGES = ("home", "job_post", "applicants", "shortlist", "staff", "attendance_pay", "reports")

READ_RE = re.compile(
    r"\b(?:idhu|ithu|idu|this)\s+(?:enna|ena|what)\s+(?:page|screen)\b|\bwhat\s+(?:is\s+)?(?:this|on\s+this)\s+(?:page|screen)\b|"
    r"\b(?:inga|ingae|ingey|here)\s+(?:enna|ena|what)\s*(?:details?|irukku|iruku|is\s+there)?|"
    r"\b(?:idha|itha|idhai|ithai|this)\s+(?:read|padi|vaasi|vasi)\w*|\bread\s+(?:this|it|the\s+page|the\s+screen)\b|"
    r"\bpage\s+(?:la|le)?\s*(?:enna|ena)\s+irukk?u|"
    r"இது\s*என்ன\s*(?:பேஜ்|பக்கம்|ஸ்க்ரீன்)|இங்க(?:ே)?\s*என்ன\s*(?:இருக்கு|டீடெயில்ஸ்|விவரம்)|இதை\s*(?:வாசி|படி|ரீட்)\S*", re.I)


def _t(lang, en, ta, tg):
    return {L.EN: en, L.TA: ta}.get(lang, tg)


def _rows(cur, sql: str, args=()) -> list[tuple]:
    cur.execute(sql, args)
    return [tuple(r.values()) if isinstance(r, dict) else tuple(r) for r in cur.fetchall()]


def _money(v) -> str:
    v = float(v or 0)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def wants_read(text: str) -> bool:
    return bool(READ_RE.search(text or ""))


def read(cur, vendor_id: int, page: str, lang: str) -> str | None:
    """The spoken summary of the open screen; None for an unknown page (the normal answer runs then)."""
    fn = {"job_post": _jobs, "applicants": _applicants, "shortlist": _shortlist, "staff": _staff,
          "attendance_pay": _attendance_pay, "home": _home, "reports": _reports}.get(page or "")
    return fn(cur, vendor_id, lang) if fn else None


def _jobs(cur, v, lang):
    rows = _rows(cur, "SELECT job_role, vacancies, is_jobavailable FROM hiring_posts WHERE vendor_id = %s ORDER BY created_at DESC", (v,))
    if not rows:
        return _t(lang, "This is the Job Post page, boss. No job posts yet - say \"job post podanum\" and we'll make one.",
                  "இது ஜாப் போஸ்ட் பேஜ் பாஸ். இன்னும் எந்த வேலை அறிவிப்பும் போடல - \"ஜாப் போஸ்ட் போடணும்\" னு சொல்லுங்க, சேர்ந்து போடலாம்.",
                  "Idhu Job Post page boss. Innum endha job post-um podala - \"job post podanum\" nu sollunga, serndhu podalaam.")
    live = [r for r in rows if r[2]]
    closed = len(rows) - len(live)
    names = ", ".join(f"{r[0]} ({r[1] or 1})" for r in live[:5])
    return _t(lang, f"This is the Job Post page, boss. {len(live)} open, {closed} closed." + (f" Open now: {names}." if names else ""),
              f"இது ஜாப் போஸ்ட் பேஜ் பாஸ். {len(live)} ஓப்பன்ல இருக்கு, {closed} க்ளோஸ் ஆயிடுச்சு." + (f" இப்போ ஓப்பன்: {names}." if names else ""),
              f"Idhu Job Post page boss. {len(live)} open la irukku, {closed} close aayiduchu." + (f" Ippo open: {names}." if names else ""))


def _people(cur, v, status=None):
    sql = ("SELECT COALESCE(e.name, '-'), COALESCE(h.job_role, '-'), a.selection_status FROM applicants a "
           "LEFT JOIN employees e ON e.id = a.employee_id "
           "LEFT JOIN hiring_posts h ON h.id = a.hiring_post_id AND h.vendor_id = a.vendor_id WHERE a.vendor_id = %s")
    args = [v]
    if status:
        sql += " AND a.selection_status = %s"
        args.append(status)
    return _rows(cur, sql + " ORDER BY a.created_at DESC", args)


def _applicants(cur, v, lang):
    rows = _people(cur, v)
    if not rows:
        return _t(lang, "This is the Applicants page, boss. Nobody has applied yet.",
                  "இது அப்ளிகன்ட்ஸ் பேஜ் பாஸ். இன்னும் யாரும் அப்ளை பண்ணல.",
                  "Idhu Applicants page boss. Innum yaarum apply pannala.")
    count = {}
    for r in rows:
        count[r[2]] = count.get(r[2], 0) + 1
    names = ", ".join(f"{r[0]} ({r[1]})" for r in rows[:5])
    return _t(lang, f"This is the Applicants and Resumes page, boss. {len(rows)} applied - {count.get('shortlisted', 0)} shortlisted, "
                    f"{count.get('hired', 0)} hired. Latest: {names}.",
              f"இது அப்ளிகன்ட்ஸ், ரெஸ்யூம் பேஜ் பாஸ். மொத்தம் {len(rows)} பேர் அப்ளை பண்ணிருக்காங்க - {count.get('shortlisted', 0)} ஷார்ட்லிஸ்ட், "
              f"{count.get('hired', 0)} ஹையர் ஆயிருக்காங்க. லேட்டஸ்ட்: {names}.",
              f"Idhu Applicants, Resume page boss. Motham {len(rows)} per apply pannirukkaanga - {count.get('shortlisted', 0)} shortlist, "
              f"{count.get('hired', 0)} hire aayirukkaanga. Latest: {names}.")


def _shortlist(cur, v, lang):
    rows = _people(cur, v, "shortlisted")
    if not rows:
        return _t(lang, "This is the Shortlist page, boss. Nobody is shortlisted yet.",
                  "இது ஷார்ட்லிஸ்ட் பேஜ் பாஸ். இன்னும் யாரையும் ஷார்ட்லிஸ்ட் பண்ணல.",
                  "Idhu Shortlist page boss. Innum yaaraiyum shortlist pannala.")
    names = ", ".join(f"{r[0]} ({r[1]})" for r in rows[:6])
    first = rows[0][0]
    return _t(lang, f"This is the Shortlist page, boss. {len(rows)} shortlisted: {names}. Say \"call {first}\" for a trial call.",
              f"இது ஷார்ட்லிஸ்ட் பேஜ் பாஸ். {len(rows)} பேர் ஷார்ட்லிஸ்ட்ல இருக்காங்க: {names}. ட்ரையல் கால்க்கு \"{first}-க்கு கால் பண்ணு\" னு சொல்லுங்க.",
              f"Idhu Shortlist page boss. {len(rows)} per shortlist la irukkaanga: {names}. Trial call ku \"{first} ku call pannu\" nu sollunga.")


def _staff(cur, v, lang):
    rows = _rows(cur, "SELECT COALESCE(role, '-'), staff_type, COUNT(*) FROM staff WHERE vendor_id = %s GROUP BY role, staff_type ORDER BY COUNT(*) DESC", (v,))
    if not rows:
        return _t(lang, "This is the Staff page, boss. No staff added yet.", "இது ஸ்டாஃப் பேஜ் பாஸ். இன்னும் ஸ்டாஃப் யாரும் சேர்க்கல.",
                  "Idhu Staff page boss. Innum staff yaarum serkala.")
    total = sum(int(r[2]) for r in rows)
    roles = {}
    for r in rows:
        roles[r[0]] = roles.get(r[0], 0) + int(r[2])
    ziddu = sum(int(r[2]) for r in rows if r[1] == "ziddu")
    parts = ", ".join(f"{n} {k}" for k, n in roles.items())
    return _t(lang, f"This is the Staff page, boss. {total} staff: {parts}. {ziddu} from Ziddu, {total - ziddu} your own.",
              f"இது ஸ்டாஃப் பேஜ் பாஸ். மொத்தம் {total} பேர்: {parts}. Ziddu ஸ்டாஃப் {ziddu}, உங்க சொந்த ஸ்டாஃப் {total - ziddu}.",
              f"Idhu Staff page boss. Motham {total} per: {parts}. Ziddu staff {ziddu}, unga sondha staff {total - ziddu}.")


def _attendance_pay(cur, v, lang):
    day = _rows(cur, "SELECT MAX(attendance_date) FROM attendance WHERE vendor_id = %s", (v,))[0][0]
    staff = _rows(cur, "SELECT COUNT(*) FROM staff WHERE vendor_id = %s", (v,))[0][0]
    unpaid = _rows(cur, "SELECT COUNT(*) FROM attendance a JOIN staff s ON s.id = a.staff_id "
                        "WHERE a.vendor_id = %s AND a.staff_type = 'ziddu' AND a.is_vendor_paid = 0 AND a.is_leave = 0", (v,))[0][0]
    if not day:
        return _t(lang, f"This is the Attendance and Ziddu Staff Pay page, boss. No attendance marked yet for your {staff} staff.",
                  f"இது அட்டென்டன்ஸ், Ziddu ஸ்டாஃப் பே பேஜ் பாஸ். உங்க {staff} ஸ்டாஃப்க்கு இன்னும் அட்டென்டன்ஸ் போடல.",
                  f"Idhu Attendance, Ziddu Staff Pay page boss. Unga {staff} staff ku innum attendance podala.")
    came = _rows(cur, "SELECT COUNT(DISTINCT staff_id) FROM attendance WHERE vendor_id = %s AND attendance_date = %s AND is_leave = 0", (v, day))[0][0]
    d = day.strftime("%d %b %Y")
    pay = _t(lang, f"{unpaid} Ziddu staff days are still unpaid." if unpaid else "Ziddu staff pay is all cleared.",
             f"Ziddu ஸ்டாஃப்க்கு இன்னும் {unpaid} நாள் சம்பளம் பாக்கி இருக்கு." if unpaid else "Ziddu ஸ்டாஃப் சம்பளம் எல்லாம் க்ளியர்.",
             f"Ziddu staff ku innum {unpaid} naal salary baaki irukku." if unpaid else "Ziddu staff salary ellaam clear.")
    return _t(lang, f"This is the Attendance and Ziddu Staff Pay page, boss. Last marked {d}: {came} of {staff} came. {pay}",
              f"இது அட்டென்டன்ஸ், Ziddu ஸ்டாஃப் பே பேஜ் பாஸ். கடைசியா {d} அன்னைக்கு போட்டது: {staff} பேர்ல {came} பேர் வந்தாங்க. {pay}",
              f"Idhu Attendance, Ziddu Staff Pay page boss. Kadaisiya {d} annaikku pottadhu: {staff} per la {came} per vandhaanga. {pay}")


def _home(cur, v, lang):
    paid = "vendor_id = %s AND payment_status IN ('paid', 'success')"
    n, total = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {paid} AND DATE(created_at) = CURDATE()", (v,))[0]
    staff = _rows(cur, "SELECT COUNT(*) FROM staff WHERE vendor_id = %s", (v,))[0][0]
    jobs = _rows(cur, "SELECT COUNT(*) FROM hiring_posts WHERE vendor_id = %s AND is_jobavailable = 1", (v,))[0][0]
    today = _t(lang, f"today {n} bills, Rs.{_money(total)}" if n else "no sales yet today",
               f"இன்னைக்கு {n} பில், {_money(total)} ரூபாய்" if n else "இன்னைக்கு இன்னும் சேல்ஸ் ஆகல",
               f"inniku {n} bills, Rs.{_money(total)}" if n else "inniku innum sales aagala")
    return _t(lang, f"This is the Home page, boss: {today}, {staff} staff, {jobs} open job posts.",
              f"இது ஹோம் பேஜ் பாஸ்: {today}, {staff} ஸ்டாஃப், {jobs} ஓப்பன் ஜாப் போஸ்ட்.",
              f"Idhu Home page boss: {today}, {staff} staff, {jobs} open job posts.")


def _reports(cur, v, lang):
    paid = "vendor_id = %s AND payment_status IN ('paid', 'success')"
    n, total = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {paid} "
                          "AND created_at >= DATE_FORMAT(CURDATE(), '%%Y-%%m-01')", (v,))[0]
    pn, ptotal = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {paid} "
                            "AND created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%%Y-%%m-01') "
                            "AND created_at < DATE_FORMAT(CURDATE(), '%%Y-%%m-01')", (v,))[0]
    return _t(lang, f"This is the Reports page, boss. This month {n} bills, Rs.{_money(total)}; last month {pn} bills, Rs.{_money(ptotal)}.",
              f"இது ரிப்போர்ட்ஸ் பேஜ் பாஸ். இந்த மாசம் {n} பில், {_money(total)} ரூபாய்; போன மாசம் {pn} பில், {_money(ptotal)} ரூபாய்.",
              f"Idhu Reports page boss. Indha maasam {n} bills, Rs.{_money(total)}; pona maasam {pn} bills, Rs.{_money(ptotal)}.")
