"""Real HR job-post conversations, turn by turn through web.answer (the path the app uses).

Each conversation checks the STORED job details after every turn - not only the reply text - so a question asked
twice, a lost role or a silently wrong count fails here. Read-only on ziddu_db: no "yes" is ever sent.
"""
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
ASK_ROLE = r"(?i)endha velaikku|எந்த வேலைக்கு|which role|what role"
ASK_COUNT = r"(?i)ethana per|எத்தனை பேர்|how many people|evlo per"
ASK_KIND = r"(?i)monthly ah|மன்த்லியா|monthly, daily"


def setUpModule():
    import media_bridge as M
    for name in ("create_offer_poster", "create_offer_video", "refresh_poster"):
        if hasattr(M.MediaBridge, name):
            p = mock.patch.object(M.MediaBridge, name, lambda *a, **k: {"ok": False, "text": "BLOCKED"})
            p.start()
            _patches.append(p)
    p = mock.patch.dict(os.environ, {"SLM_UNRECOGNIZED_LOG": os.path.join(tempfile.gettempdir(), "slm_unrec_hr_conv.jsonl")})
    p.start()
    _patches.append(p)


def tearDownModule():
    while _patches:
        _patches.pop().stop()


class TestJobPostConversations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import web
            cls.web = web
            web.answer("hr-conv-probe", 2, "hr", "vanakkam")
        except Exception as e:                                  # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def setUp(self):
        self.src = f"hr-conv-{next(_ids)}"

    def tearDown(self):
        for (src, vid, role), s in list(self.web._sessions.items()):
            if src == self.src:
                sec = s["sec"]
                if getattr(sec, "hr", None) and sec.hr.pending:
                    sec.hr.cancel()
                if getattr(sec, "media_flow", None) and sec.media_flow.pending:
                    sec.media_flow.cancel()
        self.web.reset_conversations(self.src, 2)

    def say(self, q, role="hr"):
        return self.web.answer(self.src, 2, role, q)

    def data(self):
        s = self.web._sessions.get((self.src, 2, "hr"))
        p = s and s["sec"].hr and s["sec"].hr.pending
        return dict(p.data) if p else None

    def talk(self, turns):
        """turns: [(say, reply regex, {field: value} expected after it)]"""
        for q, want, fields in turns:
            r = self.say(q)
            self.assertNotIn("switch_to", r, q)
            if want:
                self.assertRegex(r["answer"].replace("\n", " "), want, q)
            d = self.data()
            self.assertIsNotNone(d, f"the job post was lost after {q!r}")
            for k, v in (fields or {}).items():
                self.assertEqual(d.get(k), v, f"{k} after {q!r}")
        return r

    # --- the screenshot conversation, and the role / count never asked twice
    def test_screenshot_waiter_two_people(self):
        r = self.talk([("Waiter velaikku job post podu.", ASK_COUNT, {"jrole": "Waiter", "vacancies": None}),
                       ("Rendu peru venum.", ASK_KIND, {"jrole": "Waiter", "vacancies": 2})])
        self.assertNotRegex(r["answer"], ASK_ROLE)
        self.assertNotRegex(r["answer"], ASK_COUNT)

    def test_two_people_said_many_ways(self):
        for said in ["Rendu peru venum.", "ரெண்டு பேரு வேணும்", "இரண்டு பேர்", "ரெண்டு", "2 பேர் போதும்", "rendu aalu podhum",
                     "two people", "renduper", "rendu pear", "irandu", "a couple", "rendu peru venum boss", "ரெண்டு ஆளு", "2"]:
            with self.subTest(said=said):
                self.tearDown()
                self.setUp()
                r = self.talk([("waiter job post podu", ASK_COUNT, {"jrole": "Waiter"}),
                               (said, ASK_KIND, {"jrole": "Waiter", "vacancies": 2})])
                self.assertNotRegex(r["answer"], r"maathitten")        # an answer is never reported as a correction

    def test_role_and_count_in_the_first_sentence_are_kept(self):
        for first, role, n in [("need 2 waiters", "Waiter", 2), ("waiter post podu rendu per", "Waiter", 2),
                               ("enakku waiter venum, job post podu", "Waiter", None),
                               ("3 delivery boys venum", "Delivery Boy", 3), ("kitchen helper job post podu", "Kitchen Helper", None),
                               ("oru tea master venum", "Tea Master", None), ("waiter ah hire pannanum", "Waiter", None),
                               ("job post for waiter", "Waiter", None), ("supplier venum", "Waiter", None),
                               ("சர்வர் வேணும்", "Waiter", None), ("வெயிட்டர் வேலைக்கு ஜாப் போஸ்ட் போடு", "Waiter", None),
                               ("கேஷியர் ஜாப் போஸ்ட் போடணும்", "Cashier", None), ("Oru Steward venum da", "Steward", None)]:
            with self.subTest(first=first):
                self.tearDown()
                self.setUp()
                r = self.say(first)
                d = self.data()
                self.assertIsNotNone(d, first)
                self.assertEqual((d["jrole"], d["vacancies"]), (role, n), first)
                self.assertNotRegex(r["answer"], ASK_ROLE, first)
                if n:
                    self.assertNotRegex(r["answer"], ASK_COUNT, first)

    def test_tamil_conversation_stays_tamil_and_advances(self):
        self.talk([("ஜாப் போஸ்ட் போடணும்", r"எந்த வேலைக்கு", {"jrole": None}),
                   ("வெயிட்டர்", r"எத்தனை பேர்", {"jrole": "Waiter"}),
                   ("ரெண்டு பேர் வேணும்", r"மன்த்லியா", {"vacancies": 2}),
                   ("மாசம்", r"எவ்ளோ", {"kind": "monthly"}),
                   ("பதினஞ்சாயிரம்", r"ஷிஃப்ட்", {"amount": 15000}),
                   ])

    def test_unclear_answer_asked_again_then_understood(self):
        self.talk([("cook job post podu", ASK_COUNT, {"jrole": "Cook"}),
                   ("theriyala", r"(?i)number|எண்", {"vacancies": None}),          # unclear: asked again, nothing guessed
                   ("2-3 per", r"(?i)number|எண்", {"vacancies": None}),           # a range is not one number
                   ("moonu", ASK_KIND, {"vacancies": 3})])

    def test_corrections_keep_everything_else(self):
        self.talk([("Waiter velaikku job post podu.", ASK_COUNT, {"jrole": "Waiter"}),
                   ("rendu per", ASK_KIND, {"vacancies": 2}),
                   ("monthly", r"(?i)amount|evlo", {"kind": "monthly"}),
                   ("18000", r"(?i)shift", {"amount": 18000}),
                   ("Waiter venam, cashier ah maathu", r"Cashier", {"jrole": "Cashier", "vacancies": 2, "amount": 18000}),
                   ("Openings 2 illa, 4 podu", r"4", {"jrole": "Cashier", "vacancies": 4, "amount": 18000}),
                   ("Salary 18000 venam, 20000 podu", r"20,000", {"jrole": "Cashier", "vacancies": 4, "amount": 20000}),
                   ("full day", r"9 AM", {"shift": "Full day", "amount": 20000})])

    def test_marketing_trip_continues_the_exact_question(self):
        self.talk([("Waiter velaikku job post podu.", ASK_COUNT, {"jrole": "Waiter"})])
        self.assertEqual(self.say("Marketing Manager-க்கு மாறு").get("switch_to"), "marketing")
        self.assertNotIn("switch_to", self.say("inniku sales evlo", role="marketing"))
        self.assertEqual(self.say("HR Manager-ஐ வரச் சொல்லு", role="marketing").get("switch_to"), "hr")
        self.talk([("Rendu peru venum.", ASK_KIND, {"jrole": "Waiter", "vacancies": 2})])   # the count question was waiting

    def test_secretary_hands_over_and_hr_continues(self):
        r = self.say("waiter venum, rendu per", role="secretary")
        self.assertEqual(r.get("switch_to"), "hr")
        d = self.data()
        self.assertEqual((d["jrole"], d["vacancies"]), ("Waiter", 2))
        self.talk([("monthly", r"(?i)amount|evlo|எவ்ளோ", {"jrole": "Waiter", "vacancies": 2, "kind": "monthly"})])

    def test_whole_flow_to_the_yes_no_without_repeats(self):
        asked = []
        for q in ["Waiter velaikku job post podu.", "Rendu peru venum.", "maasam", "15000", "full day", "sari", "fresher",
                  "yaar venaalum", "18 to 35", "food"]:
            r = self.say(q)
            asked.append(r["answer"].split("\n")[-1][:40])
        self.assertTrue(r["confirm"])
        self.assertEqual(len(asked), len(set(asked)), f"a question was repeated: {asked}")
        f = r["form_data"]["fields"]
        self.assertEqual((f["job_role"], f["vacancies"]), ("Waiter", 2))
        self.assertFalse(self.say("no")["confirm"])                      # "no": nothing saved, the flow ends


class TestCountParser(unittest.TestCase):
    def test_people_count(self):
        import hr_editor as H
        for t, n in [("rendu peru venum", 2), ("ரெண்டு ஆளு", 2), ("irandu", 2), ("a couple", 2), ("oruthar podhum", 1),
                     ("மூணு பேர்", 3), ("anju per venum", 5), ("pathu per", 10), ("7", 7)]:
            self.assertEqual(H.people_count(t), n, t)
        for t in ["2-3 per", "rendu moonu", "theriyala", "15000"]:
            self.assertIsNone(H.people_count(t), t)

    def test_spoken_salary(self):
        import hr_editor as H
        for t, v in [("பதினஞ்சாயிரம்", 15000), ("pathinanjayiram", 15000), ("iruvathu aayiram", 20000), ("இருபத்தஞ்சாயிரம்", 25000),
                     ("pathinettaayiram", 18000), ("pathaayiram", 10000), ("anju aayiram", 5000), ("salary 12k monthly", 12000)]:
            self.assertEqual(H.parse_salary(t)[0], v, t)
        self.assertIsNone(H.parse_salary("pathu")[0])                   # "ten" alone is not a salary

    def test_first_sentence_count_is_strict(self):
        import hr_editor as H
        for t, n in [("need 2 waiters", 2), ("waiter post podu rendu per", 2), ("3 delivery boys venum", 3),
                     ("waiter job post podu 3 per 15000 monthly", 3)]:
            self.assertEqual(H.people_count(t, strict=True), n, t)
        for t in ["Oru cook venum", "one waiter please", "waiter job post podu 15000 salary", "cook with 2 years experience"]:
            self.assertIsNone(H.people_count(t, strict=True), t)


if __name__ == "__main__":
    unittest.main(verbosity=2)
