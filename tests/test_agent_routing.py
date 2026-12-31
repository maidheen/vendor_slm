"""Central agent routing (agent_router.py + web.answer): automatic and manual switching, stay, go back, context.

Read-only on ziddu_db (vendor 2): no "yes" is ever sent, so no HR / menu write can happen;
poster / video generation is blocked for this module only.
"""
import itertools
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_router as R  # noqa: E402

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
    p = mock.patch.dict(os.environ, {"SLM_UNRECOGNIZED_LOG": os.path.join(tempfile.gettempdir(), "slm_unrec_routing.jsonl")})
    p.start()
    _patches.append(p)


def tearDownModule():
    while _patches:
        _patches.pop().stop()


class TestCommands(unittest.TestCase):
    """agent_router.command: no database needed."""

    def test_switch_commands_in_tamil_tanglish_english(self):
        for text, role in [("Sales Manager-ஐ கூப்பிடு.", "marketing"), ("Marketing Manager-க்கு மாறு.", "marketing"),
                           ("HR Manager-ஐ வரச் சொல்லு.", "hr"), ("Personal Secretary-க்கு போ.", "secretary"),
                           ("accounts manager kitta pesanum", "accounting"), ("admin manager ah koopdu", "admin"),
                           ("switch to the admin manager", "admin"), ("talk to marketing manager", "marketing")]:
            self.assertEqual(R.command(text), ("switch", role), text)

    def test_stay_commands(self):
        for text in ["HR Manager-லேயே இரு", "HR Manager-லேயே நில்லு", "HR manager laye iru", "stay with the HR manager"]:
            self.assertEqual(R.command(text), ("stay", "hr"), text)

    def test_go_back(self):
        for text in ["munnadi irundha manager ku po", "previous manager", "go back", "முன்னாடி இருந்த மேனேஜர் கிட்ட போ"]:
            self.assertEqual(R.command(text), ("back", None), text)

    def test_not_a_command(self):
        for text in ["Manager வேண்டாம், Cook-ஆ மாற்று", "manager vendaam cook ah maathu", "marketing manager role venum",
                     "poster podu", "go back to the menu", "staff evlo", "Job Post முழுவதும் cancel பண்ணு", "admin la po"]:
            self.assertIsNone(R.command(text), text)

    def test_task_owner(self):
        self.assertEqual(R.task_owner("secretary", "எனக்கு ஒரு offer poster and video create பண்ணு."), "marketing")
        self.assertEqual(R.task_owner("secretary", "biryani ku poster podu"), "marketing")
        self.assertIsNone(R.task_owner("secretary", "posters evlo iruku"))     # reading old posts: not a new task
        self.assertIsNone(R.task_owner("marketing", "biryani ku poster podu"))  # already the owner
        self.assertIsNone(R.task_owner("secretary", "shop address enna"))

    def test_only_five_real_agents(self):
        import config as C
        self.assertEqual(set(R.AGENTS), set(C.ROLES))
        self.assertEqual(set(R.RESPONSIBILITIES), set(C.ROLES))
        self.assertNotIn("sales", C.ROLES)                                      # an alias of marketing, not an agent
        self.assertEqual(C.ROLE_ALIASES["sales"], "marketing")


class TestRouting(unittest.TestCase):
    """web.answer on vendor 2 (read only)."""

    @classmethod
    def setUpClass(cls):
        try:
            import web
            cls.web = web
            web.answer("routing-probe", 2, "secretary", "vanakkam")
        except Exception as e:                                  # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def setUp(self):
        self.src = f"routing-test-{next(_ids)}"

    def tearDown(self):
        for role in ("secretary", "hr", "admin", "marketing", "accounting"):
            s = self.web._sessions.get((self.src, 2, role))
            if s:
                sec = s["sec"]
                if getattr(sec, "media_flow", None) and sec.media_flow.pending:
                    sec.media_flow.cancel()
                if getattr(sec, "hr", None) and sec.hr.pending:
                    sec.hr.cancel()
        self.web.reset_conversations(self.src, 2)

    def ask(self, role, q):
        return self.web.answer(self.src, 2, role, q)

    def st(self):
        return R.state(self.src, 2)

    # 1
    def test_secretary_to_marketing_automatically_with_the_task(self):
        r = self.ask("secretary", "எனக்கு ஒரு offer poster and video create பண்ணு.")
        self.assertEqual(r.get("switch_to"), "marketing")
        self.assertIn("பார்த்துப்பாரு", r["answer"])
        self.assertIn("மாற்றிட்டேன்", r["answer"])
        self.assertEqual((self.st().active, self.st().previous), ("marketing", "secretary"))
        self.assertTrue(r["routing"]["switched"])
        mk = self.web._sessions[(self.src, 2, "marketing")]["sec"]
        self.assertTrue(mk.media_flow and mk.media_flow.pending, "Marketing must carry on with the poster / video")
        self.assertEqual(mk.media_flow.pending.get("kind"), "both")
        self.assertNotIn("மெனுவில் இல்ல", r.get("handoff_answer") or "")   # no talk words taken as a dish
        r2 = self.ask("marketing", "chicken biryani")                         # the next turn continues there
        self.assertNotIn("switch_to", r2)
        self.assertIn("Chicken", r2["answer"])

    # 2
    def test_secretary_to_hr_automatically_for_a_job_post(self):
        r = self.ask("secretary", "job post podanum")
        self.assertEqual(r.get("switch_to"), "hr")
        self.assertRegex(r.get("handoff_answer") or "", r"velai|வேலை|cook|role")
        self.assertEqual(self.st().active, "hr")
        hr = self.web._sessions[(self.src, 2, "hr")]["sec"]
        self.assertEqual(hr.hr.pending.action, "job_create")

    # 3
    def test_hr_to_sales_manager_manually_goes_to_marketing(self):
        r = self.ask("hr", "Sales Manager-ஐ கூப்பிடு.")
        self.assertEqual(r.get("switch_to"), "marketing")
        self.assertIn("மாற்றிட்டேன்", r["answer"])
        self.assertIn("Sales", r["answer"])                                  # told that Marketing handles sales
        self.assertIn("Marketing", r.get("handoff_answer") or "")
        self.assertEqual((self.st().active, self.st().previous), ("marketing", "hr"))

    # 4
    def test_sales_manager_to_secretary_manually(self):
        self.ask("hr", "Sales Manager-ஐ கூப்பிடு.")
        r = self.ask("marketing", "Personal Secretary-க்கு போ.")
        self.assertEqual(r.get("switch_to"), "secretary")
        self.assertIn("Personal Secretary", r.get("handoff_answer") or "")
        self.assertEqual((self.st().active, self.st().previous), ("secretary", "marketing"))

    # 5
    def test_every_agent_to_every_other_agent(self):
        say = {"secretary": "Personal Secretary-க்கு போ", "hr": "HR Manager-ஐ வரச் சொல்லு", "admin": "admin manager ku maaru",
               "marketing": "Marketing Manager-க்கு மாறு", "accounting": "switch to accounts manager"}
        for frm in say:
            for to, text in say.items():
                if frm == to:
                    continue
                r = self.ask(frm, text)
                self.assertEqual(r.get("switch_to"), to, (frm, text, r.get("answer")))
                self.assertTrue(r.get("handoff_answer"), (frm, to))
                self.assertEqual(self.st().active, to)

    # 6
    def test_staying_with_the_current_agent(self):
        r = self.ask("hr", "HR Manager-லேயே இரு")
        self.assertNotIn("switch_to", r)
        self.assertIn("இருக்கேன்", r["answer"])
        self.assertEqual(self.st().active, "hr")
        r = self.ask("hr", "stay with the HR manager")
        self.assertNotIn("switch_to", r)
        self.assertFalse(r["routing"]["switched"])

    # 7
    def test_context_is_kept_after_switching(self):
        self.ask("marketing", "chicken biryani ku poster podu")         # Marketing's flow is waiting for a choice
        mk = self.web._sessions[(self.src, 2, "marketing")]["sec"]
        pending = dict(mk.media_flow.pending or {})
        self.assertTrue(pending)
        r = self.ask("marketing", "HR Manager-ஐ வரச் சொல்லு")
        self.assertEqual(r.get("switch_to"), "hr")
        self.assertEqual(mk.media_flow.pending, pending, "the Marketing flow must wait, untouched")
        self.assertEqual(self.st().original_request, "HR Manager-ஐ வரச் சொல்லு")
        self.assertEqual([h["to"] for h in self.st().history][-1], "hr")

    # 8
    def test_returning_to_the_previous_agent(self):
        self.ask("hr", "Marketing Manager-க்கு மாறு")
        r = self.ask("marketing", "munnadi irundha manager ku po")
        self.assertEqual(r.get("switch_to"), "hr")
        self.assertEqual((self.st().active, self.st().previous), ("hr", "marketing"))
        fresh = f"{self.src}-fresh"
        r = self.web.answer(fresh, 2, "secretary", "go back")             # nothing to go back to
        self.assertNotIn("switch_to", r)
        self.assertRegex(r["answer"].lower(), r"illa|இல்ல|no earlier")
        self.web.reset_conversations(fresh, 2)

    # 9
    def test_ambiguous_requests_do_not_switch(self):
        for role, q in [("secretary", "posters evlo iruku"), ("hr", "staff evlo"), ("marketing", "posters evlo iruku"),
                        ("secretary", "marketing pathi sollu")]:
            r = self.ask(role, q)
            self.assertNotIn("switch_to", r, (role, q, r.get("answer")))

    # 10
    def test_tamil_and_tanglish_replies(self):
        r = self.ask("hr", "Marketing Manager-க்கு மாறு")
        self.assertIn("சரி பாஸ்", r["answer"])
        r = self.ask("marketing", "hr manager kitta pesanum")      # Tanglish -> spoken Tamil reply (since f0ff57a)
        self.assertIn("சரி பாஸ்", r["answer"])
        r = self.ask("hr", "stay with the HR manager")
        self.assertIn("boss", r["answer"].lower())

    # 11
    def test_failed_routing_never_claims_a_switch(self):
        real = self.web.get_secretary

        def broken(source, vendor_id, role):
            if role == "marketing":
                raise RuntimeError("agent unavailable")
            return real(source, vendor_id, role)

        with mock.patch.object(self.web, "get_secretary", broken):
            r = self.ask("hr", "Marketing Manager-க்கு மாறு")
        self.assertNotIn("switch_to", r)
        self.assertNotIn("மாற்றிட்டேன்", r["answer"])
        self.assertIn("முடியல", r["answer"])
        self.assertFalse(r["routing"]["switched"])
        self.assertEqual(self.st().active, "hr")

    # 12
    def test_job_post_survives_role_swap_and_switching(self):
        self.ask("hr", "job post podanum")
        self.ask("hr", "Manager")
        r = self.ask("hr", "Manager வேண்டாம், Cook-ஆ மாற்று")
        self.assertNotIn("switch_to", r)
        hr = self.web._sessions[(self.src, 2, "hr")]["sec"]
        self.assertIsNotNone(hr.hr.pending, "the job post must not be cancelled")
        self.assertEqual(hr.hr.pending.data.get("jrole"), "Cook")
        r = self.ask("hr", "HR Manager-லேயே இரு")                    # stay: the job post keeps waiting
        self.assertNotIn("switch_to", r)
        self.assertEqual(hr.hr.pending.data.get("jrole"), "Cook")
        self.ask("hr", "Marketing Manager-க்கு மாறு")                 # leave and come back: still there
        self.ask("marketing", "munnadi irundha manager ku po")
        self.assertEqual(hr.hr.pending.data.get("jrole"), "Cook")
        r = self.ask("hr", "Job Post முழுவதும் cancel பண்ணு")          # a clear cancel ends it
        self.assertIsNone(hr.hr.pending)
        self.assertRegex(r["answer"], r"கேன்சல்|cancel")


if __name__ == "__main__":
    unittest.main(verbosity=2)
