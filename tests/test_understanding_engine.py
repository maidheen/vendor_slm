"""Task 2: understanding natural requests across the five agents, context, corrections, honest failures.

Read-only on ziddu_db (vendors 2 and 58): no "yes" is ever sent, so nothing is written;
poster / video generation is blocked for this module only.
"""
import itertools
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_patches = []
_ids = itertools.count(1)


def _blocked(*a, **k):
    return {"ok": False, "text": "BLOCKED"}


def setUpModule():
    import media_bridge as M
    for name in ("create_offer_poster", "create_offer_video", "refresh_poster"):
        if hasattr(M.MediaBridge, name):
            p = mock.patch.object(M.MediaBridge, name, _blocked)
            p.start()
            _patches.append(p)
    p = mock.patch.dict(os.environ, {"SLM_UNRECOGNIZED_LOG": os.path.join(tempfile.gettempdir(), "slm_unrec_engine.jsonl")})
    p.start()
    _patches.append(p)


def tearDownModule():
    while _patches:
        _patches.pop().stop()


class TestUnits(unittest.TestCase):
    """No database needed."""

    def test_hire_need(self):
        import hr_editor as H
        for t, role in [("Oru cook venum da", "Cook"), ("Manager venum", "Manager"), ("oru waiter thevai", "Waiter"),
                        ("enakku 2 cook venum", "Cook"), ("எனக்கு ஒரு குக் வேணும்", "Cook")]:
            self.assertEqual(H.hire_need(t), role, t)
        for t in ["manager venam", "cook details sollu", "biryani venum", "manager kitta pesanum", "salary venum",
                  "staff evlo venum"]:
            self.assertIsNone(H.hire_need(t), t)

    def test_reminder_requests_are_recognised(self):
        import talk_route as T
        for t in ["naalaikku reminder vei 10 mani ku supplier call", "remind me tomorrow", "reminder podu", "set a reminder"]:
            self.assertTrue(T.REMIND_SET_RE.search(t), t)
        for t in ["reminders enna", "today reminders", "inniku summary"]:
            self.assertFalse(T.REMIND_SET_RE.search(t), t)

    def test_this_offer_points_back_to_the_listed_offer(self):
        import conversation as V
        convo = [("ippo enna offer odudhu", "Active offers (1):\n1. 50% off - Mutton Biryani (varai 3 Jan 2027, 11:59 PM)")]
        self.assertEqual(V.resolve_pronoun("Intha offer ku video create pannu", convo, ["Mutton Biryani", "Chicken biriyani"]),
                         "Mutton Biryani ku 50% offer video create pannu")
        two = [("offers", "Active offers (2):\n1. 50% off - Mutton Biryani (x)\n2. 20% off - Chicken biriyani (y)")]
        self.assertIsNone(V.resolve_pronoun("intha offer ku video podu", two, ["Mutton Biryani", "Chicken biriyani"]))


class _Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import web
            cls.web = web
            web.answer("engine-probe", 2, "secretary", "vanakkam")
        except Exception as e:                                  # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def setUp(self):
        self.src = f"engine-test-{next(_ids)}"

    def tearDown(self):
        for (src, vid, role), s in list(self.web._sessions.items()):
            if not src.startswith(self.src):
                continue
            sec = s["sec"]
            if getattr(sec, "media_flow", None) and sec.media_flow.pending:
                sec.media_flow.cancel()
            if getattr(sec, "hr", None) and sec.hr.pending:
                sec.hr.cancel()
            sec._media_confirm = None
        for vid in (2, 58):
            self.web.reset_conversations(self.src, vid)

    def ask(self, role, q, vendor=2):
        return self.web.answer(self.src, vendor, role, q)

    def sec(self, role, vendor=2):
        return self.web._sessions[(self.src, vendor, role)]["sec"]


class TestHrJobPost(_Live):
    def test_all_ten_steps_with_corrections(self):
        steps = [("Job post podu.", r"velai|role"), ("Oru cook venum da.", r"ethana per"), ("rendu per", r"monthly"),
                 ("monthly", r"amount"), ("Salary 25000", r"shift"),
                 ("Salary 25000 venam, 20000 podu.", r"20,000.*shift"), ("Openings 5 illa, 3 podu.", r"openings.*3.*shift"),
                 ("full day", r"9 AM"), ("ok", r"Experience"), ("fresher", r"[Mm]ale"), ("any", r"Age"),
                 ("18 to 35", r"[Bb]enefit|Food"), ("food", r"Cook")]
        for q, want in steps:
            r = self.ask("hr", q)
            self.assertRegex(r["answer"].replace("\n", " "), want, q)
        hr = self.sec("hr")
        d = hr.hr.pending.data
        self.assertEqual((d["jrole"], d["vacancies"], d["amount"], d["kind"]), ("Cook", 3, 20000, "monthly"))
        self.assertTrue(r["confirm"])                                   # at the Yes / No: nothing saved yet
        self.assertEqual(r["form_data"]["form_type"], "job_post")
        r = self.ask("hr", "Job post full ah cancel pannu")
        self.assertIsNone(hr.hr.pending)
        self.assertRegex(r["answer"], r"cancel|கேன்சல்")

    def test_context_follow_up_count(self):
        self.assertRegex(self.ask("hr", "Oru cook venum.")["answer"], r"Cook.*ethana per")
        self.assertRegex(self.ask("hr", "Rendu per.")["answer"], r"monthly")
        self.assertEqual(self.sec("hr").hr.pending.data["vacancies"], 2)

    def test_role_swap_is_not_a_cancel(self):
        self.ask("hr", "Manager venum")
        r = self.ask("hr", "Manager venam, cook ah maathu.")
        self.assertIn("Cook", r["answer"])
        self.assertEqual(self.sec("hr").hr.pending.data["jrole"], "Cook")

    def test_answers_are_not_taken_as_corrections(self):
        self.ask("hr", "job post podanum")
        self.ask("hr", "cook")
        self.ask("hr", "2")
        self.ask("hr", "monthly")
        self.ask("hr", "15000")
        self.ask("hr", "full day")
        self.ask("hr", "ok")
        self.ask("hr", "fresher")
        self.ask("hr", "any")
        self.ask("hr", "18 to 40 podu")                                 # an age range, never openings / salary
        d = self.sec("hr").hr.pending.data
        self.assertEqual((d["vacancies"], d["amount"]), (2, 15000))


class TestHrReading(_Live):
    def test_shortlist_list_in_tanglish(self):
        for q in ["shortlist pannavangala kaattu", "shortlist aanavanga yaaru", "shotlist list"]:
            r = self.ask("hr", q)
            self.assertNotRegex(r["answer"], r"Endha applicant|Which applicant", q)
            self.assertRegex(r["answer"], r"shortlist", q)

    def test_stt_misspellings(self):
        self.assertRegex(self.ask("hr", "aplicant list")["answer"], r"applicants? \(\d+\)|apply")
        self.assertRegex(self.ask("hr", "staf count")["answer"], r"\d+ staff")

    def test_role_wise_staff_and_attendance(self):
        self.assertRegex(self.ask("hr", "role wise staff evlo")["answer"], r"Motham \d+ staff")
        self.assertRegex(self.ask("hr", "inniku yaar yaar varala")["answer"], r"attendance|varala|leave")


class TestAgents(_Live):
    def test_secretary_hands_a_hire_to_hr_with_the_role(self):
        for q in ["எனக்கு ஒரு குக் வேணும்", "oru waiter venum boss"]:
            r = self.ask("secretary", q)
            self.assertEqual(r.get("switch_to"), "hr", q)
            self.assertRegex(r.get("handoff_answer") or "", r"Cook|Waiter", q)
            self.sec("hr").hr.cancel()

    def test_poster_follow_up_continues_after_the_switch(self):
        r = self.ask("secretary", "Poster create pannu.")
        self.assertEqual(r.get("switch_to"), "marketing")
        r = self.ask("marketing", "Chicken biryani.")
        self.assertNotIn("switch_to", r)
        self.assertRegex(r["answer"], r"Chicken")
        self.assertTrue(self.sec("marketing").media_flow.pending)

    def test_this_offer_video_uses_the_listed_offer(self):
        listed = self.ask("marketing", "ippo enna offer odudhu")["answer"]
        r = self.ask("marketing", "Intha offer ku video create pannu.")
        if "Mutton Biryani" in listed and listed.count("% off") >= 1:
            self.assertIn("Mutton Biryani", r["answer"])
        self.assertNotRegex(r["answer"], r"(?i)\bcreated\b|ready aagiduchu")   # never "done" before a Yes

    def test_each_agent_answers_its_own_data(self):
        cases = [("accounting", "Nethu evlo sales aachu?", r"Nethu"), ("accounting", "pending payments", r"pending"),
                 ("accounting", "walk-ins evlo", r"walk-ins"), ("marketing", "inniku sales", r"Inniku"),
                 ("admin", "kadai address enna", r"address"), ("admin", "blue tick irukka", r"verif"),
                 ("admin", "menu la evlo dish", r"\d+ dishes"), ("secretary", "இன்னைக்கு எவ்வளவு சேல்ஸ்", r"இன்னைக்கு"),
                 ("secretary", "what are my sales today", r"(?i)today")]
        for role, q, want in cases:
            r = self.ask(role, q)
            self.assertNotIn("switch_to", r, (role, q))
            self.assertRegex(r["answer"], want, (role, q))

    def test_reminder_is_honest(self):
        r = self.ask("secretary", "naalaikku reminder vei 10 mani ku supplier call")
        self.assertRegex(r["answer"], r"illa|can't|இல்ல")
        self.assertNotIn("switch_to", r)

    def test_database_down_is_said_plainly(self):
        import pymysql
        self.ask("accounting", "bills evlo")
        sec = self.sec("accounting")
        sec.conn.close()

        def boom(*a, **k):
            raise pymysql.err.OperationalError(2003, "Can't connect")

        with mock.patch("secretary.connect", boom):
            r = self.ask("accounting", "bills evlo")
        self.assertNotIn("switch_to", r)
        self.assertRegex(r["answer"], r"mudiyala|can't reach|முடியல")
        self.assertRegex(self.ask("accounting", "bills evlo")["answer"], r"\d+ bills")    # back once it is up

    def test_vendors_never_share_a_conversation(self):
        self.ask("hr", "Oru cook venum.", vendor=2)
        r = self.ask("hr", "Rendu per.", vendor=58)                      # vendor 58 never started a job post
        self.assertNotRegex(r["answer"], r"monthly")
        self.assertIsNone(getattr(self.sec("hr", 58).hr, "pending", None))
        self.assertEqual(self.sec("hr", 2).hr.pending.data.get("jrole"), "Cook")

    def test_an_expired_session_starts_clean(self):
        self.ask("hr", "Oru cook venum.")
        s = self.web._sessions[(self.src, 2, "hr")]
        s["sec"].hr.cancel()
        s["last"] = time.time() - 10 ** 7                               # idle far past SESSION_IDLE_S
        r = self.ask("hr", "Rendu per.")
        self.assertNotRegex(r["answer"], r"monthly")
        self.assertIsNot(self.web._sessions[(self.src, 2, "hr")], s)


if __name__ == "__main__":
    unittest.main(verbosity=2)
