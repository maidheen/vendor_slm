"""Talk like a person (screenshots 2026-12-27): talk about the talk, follow-ups, held-out vendor phrasings, no robot
repeats. Read-only: posters / videos are blocked and every flow is cancelled before a Yes / No."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import language as L              # noqa: E402
import media_bridge as M          # noqa: E402
import smalltalk                  # noqa: E402
import tanglish_normalizer as T   # noqa: E402

from unittest import mock  # noqa: E402

_BLOCK = lambda *a, **k: {"ok": False, "text": "BLOCKED"}   # noqa: E731
_patches = [mock.patch.object(M.MediaBridge, "create_offer_poster", _BLOCK),
            mock.patch.object(M.MediaBridge, "create_offer_video", _BLOCK)]


def setUpModule():                 # posters / videos blocked for this module's tests only, restored afterwards
    for p in _patches:
        p.start()


def tearDownModule():
    for p in _patches:
        p.stop()


class TestWords(unittest.TestCase):
    def test_meta_talk(self):
        for q, k in [("நான் சொல்றதை நீ தப்பு தப்பா புரிஞ்சிக்கிறேன்.", "wrong"), ("nee thappu thappa purinjikkira", "wrong"),
                     ("naan pesuradhu onakku puriyala", "wrong"), ("you are not understanding me", "wrong"),
                     ("நான் பேசுவதை நீ புரிஞ்சுக்க முடியுதா உன்னால?", "understand"), ("naan solradhu unakku puriyudha", "understand"),
                     ("enna solren nu theriyudha unakku", "understand"), ("do you understand tamil", "understand")]:
            self.assertEqual(smalltalk.kind(q), k, q)
        for q in ["inniku sales puriyudha", "staff list puriyala", "inniku sales evlo"]:
            self.assertIsNone(smalltalk.kind(q), q)

    def test_voice_list_kaami(self):
        self.assertEqual(T.fix_voice_words("நீங்க வந்த உங்க லிஸ்ட்ட கம்மி."), "வந்தவங்க லிஸ்ட் காமி.")
        self.assertEqual(T.fix_voice_words("நான் பேசுவதை நீ புரிஞ்சுக்க முடியுதா உன்னால?"), "நான் பேசுவதை நீ புரிஞ்சுக்க முடியுதா உன்னால?")
        self.assertIn("கம்மியா", T.fix_voice_words("எது கம்மியா விக்குது"))

    def test_rewrites(self):
        cases = {"enakku keela ethana per": "how many staff do I have", "ethana vela vaaippu podirukken": "how many job posts",
                 "select aanavanga ethana": "how many applicants are shortlisted", "maasam motham evlo vandhuchu": "sales this month",
                 "customers romba vaangradhu edhu": "top selling dish", "star evlo kuduthurukkanga": "average rating",
                 "sambalam kudukka vendiyadhu evlo": "unpaid salary", "what dishes do I sell": "show menu",
                 "en kadai la enna kidaikkum": "show menu", "edhu yaarum orders pannala": "least selling dish",
                 "1 star kuduthavanga reviews": "show bad reviews", "how much do I pay each worker": "salary of each staff",
                 "kadai ku vandha aalunga evlo": "how many walk-ins", "staffs strength enna": "how many staff do I have"}
        for q, want in cases.items():
            self.assertEqual(L.casual_to_standard(q), want, q)
        ta = {"எத்தனை பேர் வேலைல இருக்காங்க": "how many staff do I have", "இன்னைக்கு யாரு லீவு போட்டுட்டு வரல": "who is absent today",
              "வேலைக்கு ஆள் தேடுற போஸ்ட் எத்தனை": "how many job posts", "யாரு வேலைய விட்டு போனாங்க": "who resigned",
              "கேஷ் எவ்வளவு யுபிஐ எவ்வளவு": "cash vs upi", "என் கடை வெரிஃபை ஆயிடுச்சா": "is my shop verified",
              "என்னோட பிளான் என்ன": "what is my plan", "பிளான் எப்போ முடியும்": "when does my plan expire"}
        for q, want in ta.items():
            self.assertEqual(L.casual_to_standard_ta(q), want, q)


class TestTalk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            Secretary(2, "hr")
            cls.S = Secretary
        except Exception as e:                     # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def talk(self, role, *qs):
        s = self.S(2, role)
        out = [s.ask(q) for q in qs]
        for _ in range(3):
            if s._busy():
                s.ask("cancel")
        return s, out

    def test_screenshot_answers(self):
        _, (a,) = self.talk("hr", "நான் சொல்றதை நீ தப்பு தப்பா புரிஞ்சிக்கிறேன்.")
        self.assertIn("சாரி பாஸ்", a)   # spoken Tamil since ca7a7fe: மன்னிக்கவும் -> சாரி பாஸ்
        self.assertNotIn("Rs.", a)
        _, (a,) = self.talk("sales", "நான் பேசுவதை நீ புரிஞ்சுக்க முடியுதா உன்னால?")
        self.assertIn("புரியுது", a)
        _, (a,) = self.talk("hr", "நீங்க வந்த உங்க லிஸ்ட்ட கம்மி.")
        self.assertNotIn("காலியிடம்", a)            # not the job post list
        self.assertRegex(a, r"வந்த|வருகை")

    def test_followups(self):
        _, (_, a) = self.talk("hr", "ethana staff irukkanga", "avanga per sollu")
        self.assertRegex(a, r"(?i)staff \(\d+\)")
        s, (_, a) = self.talk("accounting", "sambalam evlo baaki", "yaarukku adhigam")
        self.assertIsNone(s.switch_to)
        s, (_, a) = self.talk("admin", "en plan enna", "eppo mudiyum")
        self.assertIsNone(s.switch_to)

    def test_no_to_the_suggested_dish_asks_which(self):
        _, out = self.talk("secretary", "ippo enna offer odudhu", "seri athukku poster podu", "no")
        if "kadaisiya" in out[1]:
            self.assertNotIn("menu la illa", out[2])
            self.assertRegex(out[2], r"(?i)endha dish")

    def test_same_tip_said_once(self):
        _, out = self.talk("sales", "inniku vyabaram eppadi", "nethu?", "indha maasam")
        tips = [a for a in out if "idhuvaraikkum motham" in a]
        self.assertLessEqual(len(tips), 1)

    def test_greet_in_their_language(self):
        _, (a,) = self.talk("sales", "hi da")
        self.assertIn("Vanakkam", a)


if __name__ == "__main__":
    unittest.main()
