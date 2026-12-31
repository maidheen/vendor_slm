"""HR changes by chat, tested on the test copy only (ziddu_test).

Every test talks to the HR tab like a vendor would, then reads the rows to see that exactly the right change was made.
ziddu_test is made a fresh copy of ziddu_db at the start and again at the end; ziddu_db must not change at all.

    python tests/test_hr_editor.py
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sys
import tempfile

if __name__ == "__main__":
    # only when run as the script: importing this file (unittest discovery) must never switch the database settings
    # of the whole test process to ziddu_test
    os.environ["SLM_DB_NAME"] = os.environ["SLM_HR_EDIT_DB"] = os.environ["SLM_TEST_DB"] = "ziddu_test"
    os.environ["SLM_NAMES_FILE"] = os.path.join(tempfile.gettempdir(), "slm_hr_test_names.json")
    os.environ["SLM_UNRECOGNIZED_LOG"] = os.path.join(tempfile.gettempdir(), "slm_unrecognized_test.jsonl")   # never the real log
    os.environ["SLM_HR_LOG"] = os.path.join(tempfile.gettempdir(), "slm_hr_test_changes.log")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pymysql  # noqa: E402

import reset_test_db  # noqa: E402
from secretary import Secretary  # noqa: E402

TABLES = "staff,applicants,hiring_posts,employee_layoff,employment_progress,employees,attendance,staff_salary_payments,offers"
results: list[tuple[bool, str]] = []


def db(name: str):
    return pymysql.connect(host="localhost", user="root", password="", database=name, charset="utf8mb4",
                           autocommit=True, cursorclass=pymysql.cursors.DictCursor).cursor()


def content_checksum(cur, db, tables):
    """Row-content checksum (count + XOR of CRC32 of every column): unlike CHECKSUM TABLE it does not move without a data change."""
    out = []
    for t in tables:
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s "
                    "ORDER BY ordinal_position", (db, t))
        cols = ", ".join(f"IFNULL(`{r[0] if isinstance(r, tuple) else r['column_name'] if 'column_name' in r else list(r.values())[0]}`, '~')"
                         for r in cur.fetchall())
        cur.execute(f"SELECT COUNT(*), IFNULL(BIT_XOR(CRC32(CONCAT_WS('|', {cols}))), 0) FROM `{db}`.`{t}`")
        r = cur.fetchone()
        out.append((t,) + (tuple(r) if isinstance(r, tuple) else tuple(r.values())))
    return tuple(out)


def checksums() -> tuple:
    return content_checksum(db("ziddu_db"), "ziddu_db", [t.strip(" `") for t in TABLES.split(",")])


def one(sql: str, *args):
    c = db("ziddu_test")
    c.execute(sql, args)
    return c.fetchone()


def check(ok: bool, what: str, detail: str = "") -> None:
    results.append((bool(ok), what))
    print(("PASS " if ok else "FAIL ") + what + ("" if ok else f"\n     {detail}"))


def chat(s: Secretary, *lines: str) -> str:
    answer = ""
    for line in lines:
        answer = s.ask(line)
    return answer


def db_rows(sql: str, *args) -> list:
    c = db("ziddu_test")
    c.execute(sql, args)
    return list(c.fetchall())


def staff_count(vendor: int) -> int:
    return one("SELECT COUNT(*) n FROM staff WHERE vendor_id=%s", vendor)["n"]


def main() -> None:
    before = checksums()
    reset_test_db.main()
    # the copy follows the real data: a person the tests use as a NEW name (e.g. a "Mani" added in a live demo)
    # is renamed in the copy only, so every run starts from the same names; ziddu_db is never touched
    db("ziddu_test").execute("UPDATE employees e JOIN applicants a ON a.employee_id = e.id SET e.name = CONCAT('Zz Demo ', e.id) "
                              "WHERE a.vendor_id IN (1, 2, 58) AND LOWER(e.name) IN ('mani', 'suhil', 'maidheen', 'dharshini', 'yamuna')")
    # test copy only: one open post per role for vendor 2 (the tests say "cook" and expect one match; newer live posts are not removed from ziddu_db)
    db("ziddu_test").execute("DELETE h FROM hiring_posts h JOIN hiring_posts o ON o.vendor_id=h.vendor_id AND LOWER(o.job_role)=LOWER(h.job_role) "
                             "AND o.is_jobavailable=1 AND o.id<h.id WHERE h.vendor_id=2 AND h.is_jobavailable=1 "
                             "AND NOT EXISTS (SELECT 1 FROM applicants a WHERE a.hiring_post_id=h.id)")
    open(os.environ["SLM_HR_LOG"], "w").close()
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    start_staff = staff_count(2)
    phone = one("SELECT phone_number FROM employees WHERE id=34")["phone_number"]
    unknown = next(p for p in ("9999999990", "9999999991", "9999999992")
                   if not one("SELECT id FROM employees WHERE phone_number=%s", p))

    # only the HR tab on the test copy can change things
    check(Secretary(2, "hr").hr is not None, "HR tab has the editor on ziddu_test")
    for role in ("secretary", "sales", "accounting", "admin"):
        check(Secretary(2, role).hr is None, f"{role} tab has no HR editor")

    # 1. shortlist (Lucky applied to two jobs: pick one)
    s = Secretary(2, "hr")
    a = chat(s, "Lucky ah shortlist pannu")
    check("1." in a and "2." in a, "two jobs: asks which one", a)
    a = chat(s, "1")
    check(s.awaiting_confirm, "shortlist asks Yes / No", a)
    chat(s, "yes")
    check(one("SELECT selection_status st FROM applicants WHERE id=40")["st"] == "shortlisted", "Lucky (Manager) shortlisted")
    check(one("SELECT selection_status st FROM applicants WHERE vendor_id=2 AND id<>40 AND employee_id=12")["st"] == "applied",
          "Lucky's other job is not touched")

    # 2. interview: picks the shortlisted job, asks the time
    a = chat(s, "Lucky ku interview vai")
    check("eppo" in a.lower() or "when" in a.lower(), "interview asks when", a)
    chat(s, "naalaiku 11 am", "yes")
    r = one("SELECT selection_status st, interview_at t FROM applicants WHERE id=40")
    check(r["st"] == "interview" and r["t"] == dt.datetime.combine(tomorrow, dt.time(11)), "interview set for tomorrow 11 AM", str(r))
    wa = s.take_whatsapp()
    lucky_phone = one("SELECT phone_number p FROM employees WHERE id=12")["p"]
    check(wa and wa["url"].startswith(f"https://wa.me/91{lucky_phone}?text=") and "11:00 AM" in wa["text"] and "Tawfeeq" in wa["text"]
          and "maps.google.com" in wa["text"] and '{"text"' not in wa["text"] and "MANTRI" in wa["text"],
          "interview: WhatsApp message with time, shop, address and map link", str(wa))
    check(s.take_whatsapp() is None, "the WhatsApp message is handed out only once")
    a = chat(s, "Lucky ku interview eppo")
    check("11:00 AM" in a, "read side shows the new interview", a)

    # first the interview, then the job (flexible rule)
    a = chat(s, "Lucky ah select pannu")
    check("11:00 AM" in a and not s.awaiting_confirm, "before the interview time: select is refused", a)
    db("ziddu_test").execute("UPDATE applicants SET interview_at = NOW() - INTERVAL 1 HOUR WHERE id = 40")
    r1 = Secretary(2, "hr")
    a = r1.ask("staff list kaattu")
    check("result pending" in a.lower() and "Lucky" in a, "finished interview: reminder under the answer", a)
    a = r1.ask("staff evlo per")
    check("result pending" not in a.lower(), "the reminder comes once", a)
    a = r1.ask("result")
    check("Lucky" in a and "select" in a.lower(), "'result' lists interviews waiting for a result", a)
    a = chat(r1, "Lucky ah select pannu")
    check("salary" in a.lower(), "after the interview: select asks the salary", a)
    chat(r1, "same", "1 jan")
    check(r1.awaiting_confirm, "select asks Yes / No")
    chat(r1, "yes")
    r = one("SELECT selection_status st, joining_date j FROM applicants WHERE id=40")
    check(r["st"] == "hired" and r["j"].month == 1 and r["j"].day == 1, "Lucky hired, joins 1 Jan", str(r))
    a = r1.ask("result")
    check("edhuvum illa" in a.lower() or "no interview" in a.lower(), "no result pending any more", a)
    r1.take_whatsapp()

    # 3. hire: salary, kind, join date, then staff row + employment_progress
    n2 = staff_count(2)
    a = chat(s, "Rif ah hire pannu")
    check("interview" in a.lower() and "illaama" in a.lower() and not s.awaiting_confirm, "no interview: hire is refused, with the way round", a)
    a = chat(s, "Rif ah interview illaama hire pannu")
    check("salary" in a.lower(), "'interview illaama hire' asks salary", a)
    a = chat(s, "15000", "maasam", "naalaiku")
    check(s.awaiting_confirm and "⚠️" in a, "confirm warns: without interview", a)
    check(s.awaiting_confirm, "hire asks Yes / No")
    chat(s, "yes")
    r = one("SELECT selection_status st, is_selected sel, joining_date j FROM applicants WHERE id=17")
    check(r["st"] == "hired" and r["sel"] == 1 and r["j"] == tomorrow, "Rif hired with joining date", str(r))
    wa = s.take_whatsapp()
    check(wa and "select" in wa["text"].lower() and "15,000" in wa["text"], "hire: WhatsApp message with salary", str(wa))
    st = one("SELECT * FROM staff WHERE applicant_id=17")
    check(st and st["staff_type"] == "ziddu" and float(st["salary_amount"]) == 15000 and st["salary_type"] == "monthly",
          "staff row for Rif: ziddu, 15000 monthly", str(st))
    check(staff_count(2) == n2 + 1, "staff list grew by exactly 1")
    check(one("SELECT COUNT(*) n FROM employment_progress WHERE staff_id=%s", st["id"])["n"] == 1, "employment_progress linked")

    # 4. add a Ziddu user by phone
    n2 = staff_count(2)
    a = chat(s, f"{phone} number aala cook ah add pannu salary 12000 maasam")
    check(s.awaiting_confirm and "Kumar" in a, "phone found: Kumar, asks Yes / No", a)
    chat(s, "yes")
    r = one("SELECT * FROM staff WHERE vendor_id=2 AND employee_id=34")
    check(r and r["staff_type"] == "own_staff" and r["role"] == "Cook" and float(r["salary_amount"]) == 12000,
          "Kumar added as own staff, Cook, 12000", str(r))
    a = chat(s, f"{phone} ah cook ah add pannu salary 12000 maasam")
    check(staff_count(2) == n2 + 1 and not s.awaiting_confirm, "adding Kumar again is refused", a)
    a = chat(s, f"{unknown} ah waiter ah add pannu salary 9000 maasam")
    check(staff_count(2) == n2 + 1 and not s.awaiting_confirm, "unknown phone: nothing added", a)

    # 5. layoff: reason, Yes, then refused twice
    a = chat(s, "Raashid ah layoff pannu")
    check("yen" in a.lower() or "why" in a.lower(), "layoff asks the reason", a)
    chat(s, "late ah varaaru", "yes")
    r = one("SELECT * FROM employee_layoff WHERE vendor_id=2")
    check(r and r["reason"] == "late ah varaaru" and r["expired_at"] - r["created_at"] > dt.timedelta(days=2),
          "layoff row with reason, ends in 3 days", str(r))
    n_lay = one("SELECT COUNT(*) n FROM employee_layoff")["n"]
    a = chat(s, "Raashid ah layoff pannu")
    check(one("SELECT COUNT(*) n FROM employee_layoff")["n"] == n_lay, "second layoff refused", a)
    a = chat(s, "Arun ah layoff pannu", "1")
    check(one("SELECT COUNT(*) n FROM employee_layoff")["n"] == n_lay and "own staff" in a.lower(), "own staff layoff refused", a)

    # 6. job post close / open
    chat(s, "waiter job close pannu", "yes")
    check(one("SELECT is_jobavailable v FROM hiring_posts WHERE id=18")["v"] == 0, "Waiter job closed")
    chat(s, "waiter job open pannu", "yes")
    check(one("SELECT is_jobavailable v FROM hiring_posts WHERE id=18")["v"] == 1, "Waiter job opened again")

    # No, and moving on, change nothing
    old = one("SELECT selection_status st FROM applicants WHERE vendor_id=2 AND employee_id=(SELECT id FROM employees WHERE name='Anifa' LIMIT 1) LIMIT 1")
    chat(s, "Anifa va reject pannu", "no")
    now = one("SELECT selection_status st FROM applicants WHERE vendor_id=2 AND employee_id=(SELECT id FROM employees WHERE name='Anifa' LIMIT 1) LIMIT 1")
    check(old == now, "No: Anifa unchanged", f"{old} -> {now}")
    a = chat(s, "Anifa va reject pannu", "staff list kaattu")
    check(not s.awaiting_confirm and old == one("SELECT selection_status st FROM applicants WHERE vendor_id=2 AND employee_id=(SELECT id FROM employees WHERE name='Anifa' LIMIT 1) LIMIT 1"),
          "a new question cancels the change", a)
    chat(s, "yes")
    check(old == one("SELECT selection_status st FROM applicants WHERE vendor_id=2 AND employee_id=(SELECT id FROM employees WHERE name='Anifa' LIMIT 1) LIMIT 1"),
          "a late 'yes' does not bring it back")

    # other vendors and other tabs cannot touch vendor 2
    snap = one("SELECT GROUP_CONCAT(id, selection_status ORDER BY id) g FROM applicants WHERE vendor_id=2")["g"]
    o = Secretary(58, "hr")
    chat(o, "Lucky ah shortlist pannu", "1", "yes", "Rif ah hire pannu", "15000", "maasam", "naalaiku", "yes")
    sec = Secretary(2, "secretary")
    a = chat(sec, "Lucky ah reject pannu", "yes")
    check(snap == one("SELECT GROUP_CONCAT(id, selection_status ORDER BY id) g FROM applicants WHERE vendor_id=2")["g"],
          "vendor 58 and the secretary tab cannot change vendor 2", a)

    check(s.take_whatsapp() is None, "no WhatsApp message for add / layoff / job post / No")
    # names that are not applicants, and add without a phone (screenshot from the vendor)
    snap = one("SELECT GROUP_CONCAT(id, selection_status ORDER BY id) g FROM applicants WHERE vendor_id=2")["g"]
    t = Secretary(2, "hr")
    for q in ("naa innikuu mani kuu interview set pannura", "nallikuu mani kuu interview irrukuu"):
        a = Secretary(2, "hr").ask(q)
        check("Mani" in a and "candidate" in a.lower() and "1." not in a, f"interview for a new name: '{q}' says add as candidate first", a)
    a = t.ask("Mani ah hire pannu")
    check("Mani" in a and "Lucky" in a and not t.awaiting_confirm, "hire: Mani is not an applicant", a)
    a = t.ask("mani add pannu")
    check("phone" in a.lower() and "Personal Secretary tab-ku maari" not in a, "add without phone asks for the phone number", a)
    a = t.ask("2 per hire pannu")
    check("job post" in a.lower() and not t.awaiting_confirm, "hire with no name gives the job-post advice", a)
    check(snap == one("SELECT GROUP_CONCAT(id, selection_status ORDER BY id) g FROM applicants WHERE vendor_id=2")["g"],
          "unknown names change nothing")

    # a new candidate: new Ziddu employee account + applicant, then the normal flow works on them
    new1, new2 = [next(p for p in (f"99999888{i}{j}" for j in range(10)) if not one("SELECT id FROM users WHERE phone_number=%s", p))
                  for i in (1, 2)]
    c = Secretary(2, "hr")
    a = chat(c, "new canditate")
    check("peru" in a.lower() or "name" in a.lower(), "'candidate' (even misspelt) asks the name first", a)
    a = chat(c, "Mani")
    check("1." in a and "Mani" in a, "then which job (role)", a)
    a = chat(c, "1")
    check("number" in a.lower(), "then the mobile number", a)
    a = chat(c, new1)
    check(c.awaiting_confirm and "Mani" in a and new1 in a, "confirm shows name and phone", a)
    chat(c, "yes")
    r = one("SELECT u.user_type ut, e.name, a.selection_status st, a.vendor_id v FROM users u JOIN employees e ON e.user_id=u.id "
            "JOIN applicants a ON a.employee_id=e.id WHERE u.phone_number=%s", new1)
    check(r and r["ut"] == "employee" and r["name"] == "Mani" and r["st"] == "applied" and r["v"] == 2,
          "Mani created: users + employees + applicant (applied)", str(r))
    chat(c, "Mani ah shortlist pannu", "yes")
    check(one("SELECT a.selection_status st FROM applicants a JOIN employees e ON e.id=a.employee_id WHERE e.phone_number=%s", new1)["st"]
          == "shortlisted", "new candidate can be shortlisted")
    a = chat(c, f"Kavin {new2} waiter job ku candidate ah add pannu")
    check(c.awaiting_confirm and "Kavin" in a and "Waiter" in a, "one-line candidate add", a)
    chat(c, "yes")
    n_app = one("SELECT COUNT(*) n FROM applicants")["n"]
    a = chat(c, f"Kavin {new2} waiter job ku candidate ah add pannu")
    check(one("SELECT COUNT(*) n FROM applicants")["n"] == n_app and not c.awaiting_confirm, "same candidate twice is refused", a)
    n_users = one("SELECT COUNT(*) n FROM users")["n"]
    a = chat(c, f"{phone} manager job ku candidate ah add pannu")
    check("Kumar" in a and "already" in a.lower(), "existing Ziddu user is reused, not created again", a)
    chat(c, "yes")
    check(one("SELECT COUNT(*) n FROM users")["n"] == n_users, "no new account for an existing user")
    chat(c, "Kavin ah interview illaama hire pannu", "10000 maasam naalaiku", "yes")
    check(one("SELECT a.selection_status st FROM applicants a JOIN employees e ON e.id=a.employee_id WHERE e.phone_number=%s", new2)["st"]
          == "hired", "new candidate hired (salary and join day in one answer)")

    # "interview" only for candidates: name -> time; "layoff": name -> reason (vendor's request)
    iv = Secretary(2, "hr")
    a = chat(iv, "interview")
    check("peru" in a.lower() or "name" in a.lower(), "'interview' alone asks the name", a)
    n_app = one("SELECT COUNT(*) n FROM applicants")["n"]
    a = chat(iv, "Selvam")
    check("Selvam" in a and "candidate" in a.lower() and not iv.awaiting_confirm, "not a candidate: asks to add them first", a)
    check(one("SELECT COUNT(*) n FROM applicants")["n"] == n_app, "interview never creates a candidate")
    a = chat(iv, "interview", "Mani")
    check(("eppo" in a.lower() or "when" in a.lower()) and "number" not in a.lower(), "candidate Mani: straight to the time", a)
    chat(iv, "naalaiku 11 am", "yes")
    check(one("SELECT a.interview_at t FROM applicants a JOIN employees e ON e.id=a.employee_id WHERE e.phone_number=%s", new1)["t"]
          == dt.datetime.combine(tomorrow, dt.time(11)), "Mani's interview set for tomorrow 11 AM")
    iv.take_whatsapp()
    a = chat(iv, "Mani reschedule pannu")
    check("eppo" in a.lower() or "when" in a.lower(), "reschedule asks the new time", a)
    chat(iv, "naalaiku 4 pm", "yes")
    check(one("SELECT a.interview_at t FROM applicants a JOIN employees e ON e.id=a.employee_id WHERE e.phone_number=%s", new1)["t"]
          == dt.datetime.combine(tomorrow, dt.time(16)), "Mani's interview moved to 4 PM")
    wa = iv.take_whatsapp()
    check(wa and new1 in wa["url"] and "4:00 PM" in wa["text"].replace("04:00", "4:00"), "WhatsApp message for the rescheduled interview", str(wa))
    lo = Secretary(2, "hr")
    a = chat(lo, "layoff")
    check("peru" in a.lower() or "name" in a.lower(), "'layoff' alone asks the name", a)
    a = chat(lo, "Arun")
    check("1." in a, "two roles: asks which one", a)
    a = chat(lo, "2")
    check("yen" in a.lower() or "why" in a.lower(), "then the reason", a)
    a = chat(lo, "velaiku olunga varala")
    check(lo.awaiting_confirm and "velaiku olunga varala" in a, "confirm shows the reason", a)
    n_lay = one("SELECT COUNT(*) n FROM employee_layoff")["n"]
    chat(lo, "no")
    check(one("SELECT COUNT(*) n FROM employee_layoff")["n"] == n_lay, "No: nobody laid off")
    a = chat(lo, "layoff", "Ravi")
    check("Ravi" in a and "staff la illa" in a.lower() or "not in your staff" in a.lower(), "unknown staff name is refused", a)
    for q in ("candidate eppadi add pannuradhu", "layoff eppadi pannuradhu"):
        a = Secretary(2, "hr").ask(q)
        check("candidate" in a and "layoff" in a and "Yes / No" in a, f"how-to '{q}' explains the commands", a)

    # several candidates at once: role per person (when needed), time per person ("same" = previous), one confirm
    m = Secretary(2, "hr")
    a = chat(m, "Raashid, Anifa, Selvam ku interview vai")
    check("Anifa" in a or "Raashid" in a, "several names: starts with the first candidate", a)
    steps = 0
    while not m.awaiting_confirm and steps < 6:
        steps += 1
        if "1." in a:
            a = chat(m, "1")
        elif "same" in a.lower() and steps > 1:
            a = chat(m, "same")
        else:
            a = chat(m, "naalaiku 2 pm")
    check(m.awaiting_confirm and "Anifa" in a and "02:00 PM" in a and "Selvam" not in a, "one confirm lists the interviews (non-candidate left out)", a)
    chat(m, "yes")
    n_iv = one("SELECT COUNT(*) n FROM applicants WHERE vendor_id=2 AND selection_status='interview' AND interview_at=%s",
               dt.datetime.combine(tomorrow, dt.time(14)))["n"]
    check(n_iv >= 1, "interviews written for the several candidates", str(n_iv))
    msgs = m.take_whatsapp_all()
    check(len(msgs) == n_iv and all(w["url"].startswith("https://wa.me/91") for w in msgs), "one WhatsApp button per candidate", str(len(msgs)))
    a = chat(m, "Lucky, Anifa ku interview vai")
    for _ in range(6):
        if m.awaiting_confirm:
            break
        a = chat(m, "1" if "1." in a else "naalaiku 6 pm")
    chat(m, "no")
    check(one("SELECT COUNT(*) n FROM applicants WHERE vendor_id=2 AND interview_at=%s", dt.datetime.combine(tomorrow, dt.time(18)))["n"] == 0,
          "No: none of them changed")

    # screenshot: "maidheen, mani and suhil" are three people
    nums = [p for p in (f"99999884{j:02d}" for j in range(100)) if not one("SELECT id FROM users WHERE phone_number=%s", p)][:3]
    g = Secretary(2, "hr")
    a = chat(g, "interview", "maidheen, faiz and suhil")
    check("Maidheen, Faiz, Suhil" in a and "Maidheen Faiz" not in a, "interview: three unknown names listed one by one", a)
    a = chat(g, "add canditates")
    check("peru" in a.lower() or "name" in a.lower(), "'add canditates' asks the names", a)
    a = chat(g, "maidheen,mani and suhil")
    check("Maidheen" in a and "1." in a and "Mani And" not in a, "three names: role asked for the first", a)
    chat(g, "1")
    a = chat(g, nums[0])
    check("Mani" in a and "same" in a.lower(), "then the next person's role", a)
    chat(g, "same")
    a = chat(g, nums[0])
    check("Maidheen" in a and not g.awaiting_confirm, "the same number twice is refused", a)
    chat(g, nums[1], "manger")
    a = chat(g, nums[2])
    check(g.awaiting_confirm and "1. Maidheen" in a and "2. Mani" in a and "3. Suhil" in a and "Manager" in a, "one confirm for three candidates", a)
    chat(g, "yes")
    rows = {r["name"]: r for r in db_rows(
        "SELECT e.name, e.phone_number ph, h.job_role j, a.selection_status st FROM applicants a JOIN employees e ON e.id=a.employee_id "
        "JOIN hiring_posts h ON h.id=a.hiring_post_id WHERE a.vendor_id=2 AND e.phone_number IN (%s,%s,%s)", *nums)}
    check(set(rows) == {"Maidheen", "Mani", "Suhil"} and rows["Mani"]["j"] == rows["Maidheen"]["j"] and rows["Suhil"]["j"] == "Manager"
          and all(r["st"] == "applied" for r in rows.values()), "three separate candidates with their own roles and numbers", str(rows))
    a = chat(g, "interview", "maidheen and mani")
    check(a.find("Maidheen") >= 0 and (a.find("Mani") < 0 or a.find("Maidheen") < a.find("Mani (")), "interview for two: in the order given", a)

    # screenshot: "seru" is not a name; "venam" for one person drops only that person
    nn = [p for p in (f"99999885{j:02d}" for j in range(100)) if not one("SELECT id FROM users WHERE phone_number=%s", p)][:3]
    k = Secretary(2, "hr")
    a = chat(k, "naa ippo kavya and nisha and canditate seru")
    check("Kavya" in a and "Seru" not in a, "'candidate seru': seru is not a name", a)
    chat(k, "cook", nn[0], "2")
    a = chat(k, nn[1])
    check(k.awaiting_confirm and "Kavya" in a and "Nisha" in a and "Seru" not in a, "two candidates, no third 'Seru'", a)
    chat(k, "no")
    a = chat(k, "Teja, Faiz, Hari ku candidate add pannu", "1", nn[0])
    a = chat(k, "venam")
    check("Faiz" in a and "Hari" in a and k.hr.pending is not None, "'venam' for Faiz drops only Faiz", a)
    chat(k, "same")
    a = chat(k, nn[2])
    check(k.awaiting_confirm and "Teja" in a and "Hari" in a and "Faiz" not in a, "confirm without Faiz", a)
    chat(k, "yes")
    check(len(db_rows("SELECT id FROM employees WHERE phone_number IN (%s,%s)", nn[0], nn[2])) == 2
          and not db_rows("SELECT id FROM employees WHERE name='Faiz'"), "Teja and Hari added, Faiz not")

    # final round (screenshots 27 / 28 and the sweep)
    import hr_editor as HE
    today = dt.date.today()
    nxt_fri = today + dt.timedelta(days=(4 - today.weekday()) % 7 or 7)
    for txt, want in (("coming friday and 11am", (nxt_fri, (11, 0))), ("tommorw", (tomorrow, None)), ("nalikuu 3pm", (tomorrow, (15, 0))),
                      ("velli kizhamai saayangalam 5", (nxt_fri, (17, 0))), ("naalaikku kaalai 10", (tomorrow, (10, 0))),
                      ("firday 4 pm", (nxt_fri, (16, 0))), ("Lucky", (None, None))):
        check((HE.parse_date(txt), HE.parse_time(txt)) == want, f"date/time: '{txt}'", str((HE.parse_date(txt), HE.parse_time(txt))))
    check(HE.bare_hour("11") == (11, 0) and HE.bare_hour("3") == (15, 0) and HE.bare_hour(phone) is None, "a bare hour: 11 -> 11 AM, 3 -> 3 PM")
    w = Secretary(2, "hr")
    a = chat(w, "interview", "Lucky")
    for _ in range(2):
        if "1." in a:
            a = chat(w, "1")
    a = chat(w, "nalikuu 12am")
    check("raathiri" in a.lower() or "night" in a.lower(), "12 am is questioned as night time", a)
    a = chat(w, "12 pm")
    check(w.awaiting_confirm and "12:00 PM" in a, "then 12 pm is taken", a)
    chat(w, "no")
    a = chat(w, "interview", "Lucky")
    if "1." in a:
        a = chat(w, "1")
    a = chat(w, "tommorw")
    check("manikku" in a.lower() or "what time" in a.lower(), "only the day given: asks only the time", a)
    a = chat(w, "venam")
    check(w.hr.pending is None, "'venam' while the time is asked cancels", a)
    a = Secretary(1, "hr").ask("canditates add pannu")
    check("job post" in a.lower(), "vendor with no job posts: told to post a job first", a)
    a = Secretary(1, "hr").ask("interview")
    check("candidates yaarum illa" in a.lower() or "no candidates" in a.lower(), "vendor with no candidates: says so at once", a)
    t1 = Secretary(2, "hr")
    a = chat(t1, "canditate", "rahul", "cok")
    check("number" in a.lower(), "'cok' is taken as Cook", a)
    a = chat(t1, "layof")
    check("layoff" in a.lower() or "lay off" in a.lower(), "'layof' starts a layoff even in the middle", a)
    chat(t1, "no")
    a = chat(Secretary(58, "hr"), "layoff", "Mohamed Umar")
    check("Kumar -" not in a, "'Mohamed Umar' does not bring in Kumar", a)
    j = Secretary(2, "hr")
    a = chat(j, "job close pannu")
    check("1." in a and j.hr.pending is not None, "'job close pannu' asks which job", a)
    a = chat(j, "staff evlo")
    check(j.hr.pending is None and "staff" in a.lower(), "a question while a list is shown is answered (change cancelled)", a)
    check(HE._name_in("Lucky and Anfia", ["Lucky", "Anifa", "Arun"]) == ["Lucky", "Anifa"] or
          sorted(HE._name_in("Lucky and Anfia", ["Lucky", "Anifa", "Arun"])) == ["Anifa", "Lucky"], "'Anfia' typo finds Anifa")

    # screenshot 29: corrections, "both", and fixing a candidate afterwards
    pn = [p for p in (f"99999886{j:02d}" for j in range(100)) if not one("SELECT id FROM users WHERE phone_number=%s", p)][:3]
    f = Secretary(2, "hr")
    chat(f, "canditates add pannu", "dharshi and yamuna", "1")
    a = chat(f, "sry dharshini is 2")
    check("Dharshini" in a and "Manager" in a and "number" in a.lower(), "'sry dharshini is 2': name and role corrected, then the number", a)
    chat(f, pn[0], "1")
    a = chat(f, pn[1])
    check(f.awaiting_confirm and "Dharshini" in a and "Manager" in a and "Yamuna" in a, "confirm shows the corrected person", a)
    a = chat(f, "sorry yamuna is waiter")
    check(f.awaiting_confirm and "Waiter" in a, "a correction at the confirm step is applied, confirm shown again", a)
    chat(f, "yes")
    r = {x["name"]: x["j"] for x in db_rows("SELECT e.name, h.job_role j FROM applicants a JOIN employees e ON e.id=a.employee_id "
                                             "JOIN hiring_posts h ON h.id=a.hiring_post_id WHERE e.phone_number IN (%s,%s)", pn[0], pn[1])}
    check(r == {"Dharshini": "Manager", "Yamuna": "Waiter"}, "saved with the corrections", str(r))
    a = chat(f, "interview", "dharshini yamuna", "both memberskum coming friday")
    check("manikku" in a.lower() or "what time" in a.lower(), "'both ... friday': the day is kept, only the time asked", a)
    a = chat(f, "12pm")
    check("Yamuna" in a and ("manikku" in a.lower() or "what time" in a.lower()) and "Fri" in a, "second person: same day, time asked", a)
    a = chat(f, "same")
    check(f.awaiting_confirm and a.count("12:00 PM") == 2, "both on Friday 12 PM", a)
    chat(f, "no")
    a = chat(f, "Yamuna peru Yamuna Devi nu maathu")
    check(f.awaiting_confirm and "Yamuna Devi" in a, "rename asks Yes / No", a)
    chat(f, "yes")
    check(one("SELECT name FROM employees WHERE phone_number=%s", pn[1])["name"] == "Yamuna Devi", "name changed")
    chat(f, "Yamuna number maathu", pn[2], "yes")
    check(one("SELECT COUNT(*) n FROM employees e JOIN users u ON u.id=e.user_id WHERE e.phone_number=%s AND u.phone_number=%s", pn[2], pn[2])["n"] == 1,
          "number changed in both the account and the profile")
    chat(f, "Dharshini role Cook nu maathu", "yes")
    check(one("SELECT h.job_role j FROM applicants a JOIN employees e ON e.id=a.employee_id JOIN hiring_posts h ON h.id=a.hiring_post_id "
              "WHERE e.phone_number=%s", pn[0])["j"] == "Cook", "role changed")
    a = chat(f, "Lucky peru Lakshmi nu maathu")
    check("app" in a.lower() and not f.awaiting_confirm, "a Ziddu user with other shops cannot be renamed here", a)
    a = chat(f, "Yamuna peru maathu", "yes")
    check(not f.awaiting_confirm and "peru" in a.lower(), "'yes' is not taken as the new name", a)
    # S4 (audit 2026-12-29): even if the chat-level check were skipped, the UPDATE itself never renames a person who is
    # also with another vendor (Anifa: vendors 2 and 23 in ziddu_test)
    import hr_editor as _he
    from unittest import mock as _mock
    h4 = Secretary(2, "hr").hr
    h4.pending = _he.Pending(action="edit_name", data={"emp_id": 15, "old": "Anifa", "new": "Anifa Zz"})
    with _mock.patch.object(_he.HrEditor, "_own_only", lambda self_, e: True):
        h4._execute("tanglish")
    check(one("SELECT name FROM employees WHERE id=15")["name"] == "Anifa", "S4: the UPDATE refuses a person shared with another vendor")

    # staff leave (attendance) and a new job post, really saved on the test copy
    g = Secretary(2, "hr")
    a = chat(g, "Tawfeeq inniku leave")
    check("kaaranam" in a.lower() and g.hr.form_data()["form_type"] == "staff_leave", "leave: asks the reason, form is staff_leave", a)
    a = chat(g, "fever")
    fd = g.hr.form_data()
    check(g.awaiting_confirm and "Tawfeeq" in a and fd["completed"] and fd["fields"]["leave_reason"] == "fever", "leave: Yes / No with the reason", a)
    chat(g, "yes")
    r = one("SELECT a.is_leave, a.leave_reason, a.staff_type, s.vendor_id FROM attendance a JOIN staff s ON s.id=a.staff_id "
            "WHERE a.vendor_id=2 AND a.attendance_date=CURDATE() AND a.staff_id=%s", fd["fields"]["staff_id"])
    check(r and r["is_leave"] == 1 and r["leave_reason"] == "fever" and r["vendor_id"] == 2, "leave saved in attendance", str(r))
    a = chat(g, "Tawfeeq inniku leave", "skip")
    check("already" in a.lower() and not g.awaiting_confirm, "leave twice the same day: already on leave", a)
    a = chat(g, "mark Raja leave tomorrow", "function")
    check(g.awaiting_confirm, "English leave for tomorrow", a)
    chat(g, "yes")
    check(one("SELECT is_leave FROM attendance WHERE vendor_id=2 AND attendance_date=CURDATE() + INTERVAL 1 DAY AND leave_reason='function'"),
          "leave tomorrow saved")
    a = chat(g, "job post podanum", "Cashier", "1", "14000 maasam", "full time", "sari", "fresher", "yaar venaalum", "sari", "edhuvum illa")   # the 10 fields in order
    check(g.awaiting_confirm and g.hr.form_data()["fields"]["job_role"] == "Cashier", "job post: Yes / No with the form", a)
    chat(g, "yes")
    check(one("SELECT COUNT(*) n FROM hiring_posts WHERE vendor_id=2 AND job_role='Cashier' AND salary='14000' AND job_type='full_time' "
              "AND vacancies=1 AND is_jobavailable=1")["n"] == 1, "job post saved")

    # the same through the API: corrections before the Yes, a trip to another manager and back, then the save
    import web
    src = "hr-final-verify"
    posts_before = one("SELECT COUNT(*) n FROM hiring_posts WHERE vendor_id=2")["n"]   # not "before": that is the ziddu_db checksum
    for q in ["Oru Steward venum da", "rendu per", "monthly", "Salary 25000", "Salary 25000 venam, 21000 podu",
              "Openings 2 illa, 4 podu"]:
        r = web.answer(src, 2, "hr", q)
    check(r["form_data"]["fields"]["salary"] in (21000, "21000") and r["form_data"]["fields"]["vacancies"] == 4,
          "API job post: salary and openings corrected before the Yes", str(r.get("form_data")))
    r = web.answer(src, 2, "hr", "Marketing Manager-க்கு மாறு")
    check(r.get("switch_to") == "marketing", "API job post: switched to Marketing mid-flow", r.get("answer", ""))
    r = web.answer(src, 2, "marketing", "munnadi irundha manager ku po")
    check(r.get("switch_to") == "hr", "API job post: back to HR", r.get("answer", ""))
    for q in ["full day", "ok", "fresher", "any", "18 to 35", "food and stay"]:
        r = web.answer(src, 2, "hr", q)
    check(r["confirm"] is True and "Steward" in r["answer"] and "21,000" in r["answer"],
          "API job post: the flow survived the switch and reached the Yes / No", r["answer"])
    check(one("SELECT COUNT(*) n FROM hiring_posts WHERE vendor_id=2")["n"] == posts_before, "API job post: nothing saved before the Yes")
    r = web.answer(src, 2, "hr", "yes")
    row = one("SELECT id, job_role, salary, vacancies, salary_type FROM hiring_posts WHERE vendor_id=2 AND job_role='Steward' "
              "ORDER BY id DESC LIMIT 1")
    check(row and str(row["salary"]) == "21000" and row["vacancies"] == 4,
          "API job post: Yes saves the corrected values in ziddu_test", str(row))
    check(row and r.get("job_post_id") == row["id"] and r.get("screen") == "job_post_list",
          "API job post: reply gives the saved job_post_id and the job post list screen", str({k: r.get(k) for k in ("job_post_id", "screen")}))
    check(not r["confirm"] and "form_data" not in r, "API job post: nothing left waiting after the save", r["answer"])
    web.reset_conversations(src, 2)

    # a new offer (Personal Secretary), saved on the test copy
    o = Secretary(2, "secretary")
    a = chat(o, "Veg Biryani ku 15% discount podu")
    check("naal" in a.lower() and o.offer.form_data()["fields"]["offer_target_name"] == "Veg Biryani", "offer: dish and value read, asks the day", a)
    a = chat(o, "7 naal")
    check(o.awaiting_confirm and "15%" in a, "offer: Yes / No", a)
    chat(o, "yes")
    r = one("SELECT o.offer_type, o.offer_value, o.offer_target_type, i.product_name, o.validity_to > UTC_TIMESTAMP() ok "
            "FROM offers o JOIN menu_items i ON i.id=o.offer_target_id WHERE o.vendor_id=2 ORDER BY o.id DESC LIMIT 1")
    check(r and r["offer_type"] == "percentage" and '"percentage": 15' in r["offer_value"] and r["product_name"] == "Veg Biryani" and r["ok"],
          "offer saved for the dish", str(r))
    a = chat(o, "create an offer", "fixed", "30", "all", "30 Dec")
    check(o.awaiting_confirm and "Rs.30" in a, "fixed offer on the whole menu: Yes / No", a)
    chat(o, "yes")
    check(one("SELECT COUNT(*) n FROM offers WHERE vendor_id=2 AND offer_type='fixed' AND offer_target_type IS NULL")["n"] >= 1,
          "fixed offer saved")

    # "candidate apply pannlam": no name in it -> ask the name (never "Apply"); "okey panniralam" -> shortlist / interview
    ph = "9123400077"
    for cmd in ("candidate apply pannlam", "candidate add pannanum", "pudhu candidate add pannu"):
        cx = Secretary(2, "hr")
        a = chat(cx, cmd)
        check("Candidate-oda peyar enna?" in a and "Apply" not in a, f"'{cmd}' asks the candidate's name first", a)
        cx.hr.cancel()
    n_app = one("SELECT COUNT(*) n FROM applicants")["n"]
    ca = Secretary(2, "hr")
    a = chat(ca, "candidate apply pannlam", "Ravikumar")
    check("Ravikumar" in a and "1." in a, "name taken from the answer, then the job", a)
    a = chat(ca, "1", ph)
    check(ca.awaiting_confirm and "Ravikumar" in a and "Apply" not in a, "confirm shows Ravikumar, not Apply", a)
    a = chat(ca, "yes")
    check(one("SELECT COUNT(*) n FROM applicants")["n"] == n_app + 1 and not one("SELECT id FROM employees WHERE name='Apply'"),
          "candidate Ravikumar added (no 'Apply' row)", a)
    a = chat(ca, "okey panniralam")
    check("Super! 'Ravikumar'-ah Shortlist pannava, illa neradiya Interview schedule pannava?" in a, "'okey panniralam' -> shortlist or interview", a)
    a = chat(ca, "shortlist pannu")
    check(ca.awaiting_confirm and "Ravikumar" in a, "'shortlist pannu' goes on for Ravikumar", a)
    chat(ca, "yes")
    check(one("SELECT a.selection_status st FROM applicants a JOIN employees e ON e.id=a.employee_id WHERE e.phone_number=%s", ph)["st"]
          == "shortlisted", "Ravikumar shortlisted")
    a = chat(ca, "okey panniralam")
    check("Super!" not in a, "'okey panniralam' later (no candidate just added) does not ask again", a)

    # live job posts: only this vendor's open posts, with salary, vacancies and date
    lj = Secretary(2, "hr")
    open_n = one("SELECT COUNT(*) n FROM hiring_posts WHERE vendor_id=2 AND is_jobavailable=1")["n"]
    for q in ("post live aggrichu pakkurthu", "live posts", "job posts enna irukku", "live job post kaattu", "open jobs"):
        a = chat(lj, q)
        check(f"({open_n})" in a and ("per venum" in a or "needed" in a) and re.search(r"\d{1,2} \w{3} 20\d\d", a)
              and not lj.switch_to and not lj.awaiting_confirm,
              f"'{q}' lists the {open_n} live job posts", a)

    # several in one message: questions answered together (another manager's too); changes one after another
    mq = Secretary(2, "sales")
    a = chat(mq, "inniku sales evlo apram top selling dish ethu?")
    check(a.startswith("1. inniku sales evlo") and "\n\n2. top selling dish ethu" in a and "vithathu" in a and not mq.switch_to,
          "two Sales questions in one message: both answered, numbered", a)
    a = chat(mq, "inniku sales evlo and pending bills evlo")
    check("2. pending bills evlo" in a and "[Accounts Manager]" in a and "pending bills" in a.lower() and not mq.switch_to,
          "Sales + Accounting question: the Accounting part answered by Accounting", a)
    sq = Secretary(2, "secretary")
    a = chat(sq, "biryani price enna and active offers enna?")
    check("1. biryani price enna" in a and "2. active offers enna" in a and "Rs." in a, "menu price + offers in one message", a)
    a = chat(sq, "Chicken Biryani ku poster and video podu")
    check("1. Chicken Biryani" not in a, "'poster and video' stays one request", a)
    sq._cancel_all()

    ch = Secretary(2, "hr")
    a = chat(ch, "job post podu and candidate add pannu")
    check("velaikku aal venum" in a.lower() and 'candidate add pannu' in a and ch.hr.pending, "chained: the job post starts, the candidate waits in the queue", a)
    a = chat(ch, "Helper", "1", "9000 maasam", "full time", "sari", "fresher", "yaar venaalum", "sari", "edhuvum illa")
    check(ch.awaiting_confirm and "Helper" in a, "chained: job post Yes / No", a)
    a = chat(ch, "yes")
    check(one("SELECT COUNT(*) n FROM hiring_posts WHERE vendor_id=2 AND job_role='Helper' AND is_jobavailable=1")["n"] >= 1
          and "Adutha task: candidate add pannu" in a and "Candidate-oda peyar enna?" in a,
          "chained: after Yes the candidate step starts by itself", a)
    a = chat(ch, "no")
    check(not ch.hr.pending and not getattr(ch, "_action_queue", []), "chained: 'no' ends the candidate step", a)
    ch2 = Secretary(2, "hr")
    chat(ch2, "job post podu and candidate add pannu")
    a = chat(ch2, "no")
    check("Adutha task" not in a and not ch2._action_queue and not ch2.hr.pending, "chained: 'no' to the first change drops the rest", a)

    # "naa new employess add pannum": one clear question, then candidate (1) or job post (2)
    ne = Secretary(2, "hr")
    for q in ("naa new employess add pannum", "new employee add pannanum", "new employe add pannu"):
        a = chat(ne, q)
        check("Pudhu candidate add pannava, illa pudhu job post podava? (1. Candidate add pannu / 2. Job post podu)" in a
              and "9876543210" not in a, f"'{q}': candidate or job post?", a)
        ne.hr.cancel()
    a = chat(ne, "new employee add pannanum", "1")
    check("Candidate-oda peyar enna?" in a, "choice 1 -> candidate name", a)
    ne.hr.cancel()
    a = chat(ne, "new employee add pannanum", "2")
    check("velaikku aal venum" in a.lower() and ne.hr.pending, "choice 2 -> job post role", a)
    ne.hr.cancel()

    # every applicant at once, never "endha job ku?"
    al = Secretary(2, "hr")
    n_all = one("SELECT COUNT(*) n FROM applicants WHERE vendor_id=2")["n"]
    for q in ("ellaryum kattu", "ellarayum kattu", "10aplications kattu", "10 applications kattu", "10 appliants details kudu",
              "all applicants", "applicants list"):
        a = chat(al, q)
        check(f"applicants ({n_all})" in a and "endha job" not in a and "which job" not in a.lower() and not al.hr.pending,
              f"'{q}' lists all {n_all} applicants", a)

    # a help question while a number is awaited: the step is dropped, HR's guide is shown
    hp = Secretary(2, "hr")
    for q in ("vera ennalam onkitta kekalam nee ennalam pannuvaa", "what can i ask", "help"):
        chat(hp, "candidate add pannu", "Ravi")
        a = chat(hp, q)
        check("List la irukura number" not in a and ("Staff recruitment" in a or "idhellaam pannuven" in a) and not hp.hr.pending, f"'{q}' while picking a job: HR guide", a)

    # log
    log = open(os.environ["SLM_HR_LOG"], encoding="utf-8").read()
    check(log.count('"result": "done"') >= 7 and '"db": "ziddu_test"' in log, "changes written to the log")

    reset_test_db.main()
    check(staff_count(2) == start_staff and not one("SELECT id FROM employee_layoff WHERE vendor_id=2"), "ziddu_test reset to a fresh copy")
    check(checksums() == before, "ziddu_db not changed at all", "checksums differ")

    passed = sum(ok for ok, _ in results)
    print(f"RESULT: {passed}/{len(results)} passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
