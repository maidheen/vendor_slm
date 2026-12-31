"""HR Manager final verification: the 8 requirements end to end through web.answer, checked against the real data.

Read-only on ziddu_db (vendor 2): no "yes" is ever sent here (the saved job post is verified on ziddu_test in
test_hr_editor.py). resume_data is what the Vendor App would send; it is passed in the call, never invented.
"""
import datetime as dt
import itertools
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import language as L  # noqa: E402

_patches = []
_ids = itertools.count(1)
TA = L.TAMIL_SCRIPT_RE


def setUpModule():
    p = mock.patch.dict(os.environ, {"SLM_UNRECOGNIZED_LOG": os.path.join(tempfile.gettempdir(), "slm_unrec_hr_final.jsonl")})
    p.start()
    _patches.append(p)


def tearDownModule():
    while _patches:
        _patches.pop().stop()


def _db():
    import pymysql
    import config as C
    return pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.DB_USER, password=C.DB_PASSWORD,
                           database=C.DB_NAME, charset="utf8mb4").cursor()


class _HR(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import web
            cls.web = web
            cls.cur = _db()
            web.answer("hr-final-probe", 2, "hr", "vanakkam")
        except Exception as e:                                  # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def setUp(self):
        self.src = f"hr-final-{next(_ids)}"

    def tearDown(self):
        for (src, vid, role), s in list(self.web._sessions.items()):
            if src == self.src and getattr(s["sec"], "hr", None) and s["sec"].hr.pending:
                s["sec"].hr.cancel()
        self.web.reset_conversations(self.src, 2)

    def ask(self, q, page=None, resumes=None, role="hr"):
        return self.web.answer(self.src, 2, role, q, page_context=page, resume_data=resumes)

    def sql(self, q, *a):
        self.cur.execute(q, a)
        return self.cur.fetchall()


class TestR1Screens(_HR):
    """1 + 5: the six HR screens, and the open screen read through page_context."""

    def test_each_screen_in_tamil_and_tanglish(self):
        for page in ("home", "job_post", "applicants", "shortlist", "staff", "attendance_pay"):
            r = self.ask("idhu enna page?", page)
            self.assertEqual(r.get("screen"), page, page)
            self.assertRegex(r["answer"], r"boss", page)                    # Tanglish, friendly
            r = self.ask("இது என்ன பேஜ்?", page)
            self.assertTrue(TA.search(r["answer"]), page)
            self.assertIn("பாஸ்", r["answer"], page)

    def test_screen_numbers_match_the_data(self):
        staff = self.sql("SELECT COUNT(*) FROM staff WHERE vendor_id=2")[0][0]
        self.assertIn(f"{staff} per", self.ask("idhu enna page?", "staff")["answer"])
        short = self.sql("SELECT COUNT(*) FROM applicants WHERE vendor_id=2 AND selection_status='shortlisted'")[0][0]
        self.assertIn(f"{short} per shortlist", self.ask("idhu enna page?", "shortlist")["answer"])

    def test_no_page_is_not_guessed(self):
        self.assertNotIn("page boss", self.ask("idhu enna page?")["answer"])


class TestR2R3R4JobPost(_HR):
    """2-4: friendly Tamil / Tanglish, a continuous 10-step flow, corrections, the Yes / No, cancel, switching."""

    def test_tamil_job_post_with_a_correction(self):
        flow = [("ஜாப் போஸ்ட் போடணும்", r"எந்த வேலைக்கு"), ("குக்", r"எத்தனை பேர்"), ("ரெண்டு பேர்", r"மன்த்லியா"),
                ("மாசம்", r"எவ்ளோ"), ("20000", r"ஷிஃப்ட்"), ("சம்பளம் 20000 வேண்டாம், 18000 போடு", r"18,000")]
        for q, want in flow:
            r = self.ask(q)
            self.assertNotIn("switch_to", r, q)
            self.assertRegex(r["answer"], want, q)
        d = self.web._sessions[(self.src, 2, "hr")]["sec"].hr.pending.data
        self.assertEqual((d["jrole"], d["vacancies"], d["amount"]), ("Cook", 2, 18000))

    def test_tanglish_ten_steps_to_the_yes_no_then_no_saves_nothing(self):
        n0 = self.sql("SELECT COUNT(*) FROM hiring_posts WHERE vendor_id=2")[0][0]
        for q in ["Oru Steward venum da", "rendu per", "monthly", "15000", "Openings 2 illa, 3 podu", "full day", "ok",
                  "fresher", "any", "18 to 35", "food"]:
            r = self.ask(q)
        self.assertTrue(r["confirm"])
        f = r["form_data"]["fields"]
        self.assertEqual((f["job_role"], f["vacancies"]), ("Steward", 3))
        for k in ("salary_type", "salary", "shift", "experience", "gender", "age_range", "benefits"):
            self.assertIn(k, f, k)
        self.assertRegex(r["answer"], r"Steward.*moonu per.*15,000")
        r = self.ask("no")
        self.assertFalse(r["confirm"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM hiring_posts WHERE vendor_id=2")[0][0], n0)

    def test_switching_away_keeps_the_job_post(self):
        self.ask("Oru cook venum da")
        self.ask("rendu per")
        self.assertEqual(self.ask("Marketing Manager-க்கு மாறு").get("switch_to"), "marketing")
        self.assertEqual(self.ask("munnadi irundha manager ku po", role="marketing").get("switch_to"), "hr")
        r = self.ask("monthly")
        self.assertRegex(r["answer"], r"amount")
        self.assertEqual(self.web._sessions[(self.src, 2, "hr")]["sec"].hr.pending.data["vacancies"], 2)

    def test_live_writes_stay_off(self):
        import config as C
        import hr_editor
        self.assertFalse(C.HR_LIVE_WRITES)
        if C.HR_EDIT_DB != C.TEST_DB:
            self.assertFalse(hr_editor.writes_allowed())


class TestR6Resume(_HR):
    """6: resume reading and comparison use only the resume_data the app sends."""

    def _mani(self):
        """Mani: one application only in this data (others applied twice and are asked "which job?" first)."""
        rows = self.sql("SELECT a.id FROM applicants a JOIN employees e ON e.id=a.employee_id "
                        "WHERE a.vendor_id=2 AND e.name='Mani' AND a.selection_status IN ('applied','shortlisted')")
        if len(rows) != 1:
            self.skipTest("Mani must have exactly one open application for this check")
        return rows[0][0]

    def test_without_resume_data_nothing_is_invented(self):
        self._mani()
        r = self.ask("Mani suit aaguvaangalaa")
        self.assertEqual((r.get("screening") or {}).get("verdict"), "needs_details")
        self.assertRegex(self.ask("Mani age enna")["answer"], r"kidaikkala|இல்ல|illa")

    def test_two_applications_ask_which_job_first(self):
        r = self.ask("Anifa resume kaattu")
        self.assertRegex(r["answer"], r"Endha job")
        self.assertEqual(r.get("screen"), "applicants")

    def test_with_resume_data_compares_against_the_job(self):
        aid = self._mani()
        r = self.ask("Mani suit aaguvaangalaa", resumes={aid: {"age": 27, "experience_years": 2}})
        self.assertIn(r["screening"]["verdict"], ("suitable", "not_suitable"))
        self.assertEqual(r["applicants"][0]["years_experience"], 2)

    def test_tamil_name_opens_the_resume(self):
        self._mani()
        r = self.ask("மணி ரெஸ்யூம் காட்டு")
        self.assertEqual(r.get("screen"), "applicants")          # the contract: the applicants screen opens that resume
        self.assertEqual(r.get("applicant_id"), self._mani())
        self.assertTrue(TA.search(r["answer"]))
        r = self.ask("லக்கி ரெஸ்யூம் காட்டு")                     # Lucky applied twice: asks which job, in Tamil
        self.assertIn("Lucky", r["answer"])
        self.assertTrue(TA.search(r["answer"]))


class TestR7ShortlistCall(_HR):
    """7: shortlist, a trial-call suggestion, calling only with a real phone number."""

    def test_shortlist_list_and_trial_call_suggestion(self):
        r = self.ask("shortlist pannavangala kaattu")
        self.assertEqual(r.get("screen"), "shortlist")
        self.assertRegex(r["answer"], r"(?i)trial call|call panna")      # the next step is suggested
        self.assertTrue(TA.search(self.ask("ஷார்ட்லிஸ்ட் ஆனவங்க யாரு")["answer"]))

    def test_call_without_and_with_a_phone(self):
        r = self.ask("Mani ku call pannu")
        self.assertEqual(r.get("action"), "call_candidate")
        self.assertTrue(r.get("needs_phone"))
        self.assertIsNone(r.get("phone"))                                 # never a made-up number
        aid = r.get("applicant_id")
        r = self.ask("Mani ku call pannu", resumes={aid: {"phone": "9876543210"}})
        self.assertEqual((r.get("phone"), r.get("needs_phone")), ("9876543210", False))
        self.assertTrue(TA.search(self.ask("மணி கு கால் பண்ணு")["answer"]))

    def test_shortlist_never_happens_without_a_yes(self):
        n0 = self.sql("SELECT COUNT(*) FROM applicants WHERE vendor_id=2 AND selection_status='shortlisted'")[0][0]
        r = self.ask("Mani ah shortlist pannu")
        self.ask("no")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM applicants WHERE vendor_id=2 AND selection_status='shortlisted'")[0][0],
                         n0, r["answer"])


class TestR8StaffAttendanceSalary(_HR):
    """8: role-wise counts, attendance and the overdue salary alert, checked against independent queries."""

    def test_role_wise_count_matches_the_staff_table(self):
        rows = self.sql("SELECT COALESCE(NULLIF(TRIM(role), ''), '-'), COUNT(*) FROM staff WHERE vendor_id=2 "
                        "GROUP BY LOWER(COALESCE(NULLIF(TRIM(role), ''), '-'))")
        total = sum(n for _, n in rows)
        for q, ta in (("role wise staff evlo", False), ("ரோல் வைஸ் ஸ்டாஃப் எத்தனை", True)):
            a = self.ask(q)["answer"]
            self.assertIn(f"{total} ", a, q)
            for role, n in rows:
                self.assertRegex(a, rf"(?i){role}\s+{n}\b", (q, role))
            self.assertEqual(bool(TA.search(a)), ta, q)

    def test_attendance_today_matches_the_attendance_table(self):
        marked = self.sql("SELECT COUNT(*) FROM attendance WHERE vendor_id=2 AND attendance_date=CURDATE()")[0][0]
        a = self.ask("inniku yaaru varala")["answer"]
        if marked == 0:
            self.assertRegex(a, r"attendance innum podala")             # never "nobody absent" from no data
        else:
            self.assertNotRegex(a, r"attendance innum podala")
        self.assertTrue(TA.search(self.ask("இன்னைக்கு யாரு வரல")["answer"]))

    def test_salary_alert_matches_unpaid_finished_cycles(self):
        import hr_quick
        today = dt.date.today()
        week, month = today - dt.timedelta(days=today.weekday()), today.replace(day=1)
        rows = self.sql("SELECT COALESCE(e.name, s.role, '-'), s.salary_type, COUNT(*) FROM attendance a "
                        "JOIN staff s ON s.id=a.staff_id AND s.vendor_id=a.vendor_id LEFT JOIN employees e ON e.id=s.employee_id "
                        "WHERE a.vendor_id=2 AND a.staff_type='ziddu' AND s.staff_type='ziddu' AND a.is_leave=0 "
                        "AND a.is_vendor_paid=0 AND ((s.salary_type='daily' AND a.attendance_date<%s) OR "
                        "(s.salary_type='weekly' AND a.attendance_date<%s) OR (s.salary_type='monthly' AND a.attendance_date<%s)) "
                        "GROUP BY s.id, e.name, s.role, s.salary_type", today, week, month)
        alert = hr_quick.salary_alert(self.cur, 2, L.TANGLISH)
        if not rows:
            self.assertIsNone(alert)
            return
        self.assertIsNotNone(alert)
        for name, kind, days in sorted(rows, key=lambda x: -x[2])[:5]:
            self.assertIn(f"{name} {days} naal", alert)
        self.assertIn("Mudinja pay cycle", alert)
        self.assertTrue(TA.search(hr_quick.salary_alert(self.cur, 2, L.TA)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
