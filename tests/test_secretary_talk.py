"""Personal Secretary talks like a person (screenshot 2026-12-27): spoken Yes / No, offer ideas from its own data,
dish / % / poster-video from a misheard sentence, and "I understood ... create it?" before anything is made.
Read-only: the poster / video services are replaced, every flow is cancelled."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import language as L              # noqa: E402
import media_bridge as M          # noqa: E402
import tanglish_normalizer as T   # noqa: E402

MADE = []


def _fake(*a, **k):
    MADE.append(a)
    return {"ok": True, "text": "MADE-IN-TEST"}


from unittest import mock  # noqa: E402

_patches = [mock.patch.object(M.MediaBridge, "create_offer_poster", _fake),
            mock.patch.object(M.MediaBridge, "create_offer_video", _fake)]


def setUpModule():                 # the fake services for this module's tests only, restored afterwards
    for p in _patches:
        p.start()


def tearDownModule():
    for p in _patches:
        p.stop()


class TestWords(unittest.TestCase):
    def test_spoken_yes_no(self):
        for w in ["yes", "aama", "seri pannu", "okey", "ஆமா", "சரி", "பண்ணு", "podu", "panniru", "ஓகே"]:
            self.assertTrue(L.YES_RE.match(w), w)
        for w in ["no", "illa", "vendaam", "நோ வேணா", "வேணாம்", "வேணா", "no thanks", "apram paakalaam", "venaa", "நோ"]:
            self.assertTrue(L.NO_RE.match(w), w)

    def test_voice_kinds(self):
        self.assertEqual(T.fix_voice_words("mutton biryani ku 20 parsands offer pottu veediyokkal pannithaa?"),
                         "mutton biryani ku 20% offer pottu video pannithaa?")
        for heard, want in [("vidiyo", "video"), ("bostar", "poster"), ("postar", "poster"), ("posters list", "posters list"),
                            ("videos kaattu", "videos kaattu")]:
            self.assertEqual(T.fix_voice_words(heard), want)


class TestSecretary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            Secretary(2, "secretary")
            cls.S = Secretary
        except Exception as e:                     # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def talk(self, *qs, vendor=2):
        s = self.S(vendor, "secretary")
        out = [s.ask(q) for q in qs]
        for _ in range(3):
            if s._busy():
                s.ask("cancel")
        return s, out

    def test_one_sentence_is_said_back_before_making(self):
        MADE.clear()
        s, (a,) = self.talk("chicken biryani ku 20 parsands offer pottu veediyokkal pannithaa?")
        self.assertIn("Naan purinjadhu: Chicken biriyani - 20% OFF - video", a)
        self.assertEqual(MADE, [])                  # nothing made before the Yes
        _, (_, b) = self.talk("masala dosa ku 15% poster", "நோ வேணா")
        self.assertIn("create pannala", b)
        self.assertEqual(MADE, [])
        _, (_, c) = self.talk("masala dosa ku 15% poster", "aama")
        self.assertIn("MADE-IN-TEST", c)

    def test_idea_yes_no(self):
        s, (a,) = self.talk("ippothu offer create pannalaamaa?")
        self.assertIn("Pannalaam boss", a)
        self.assertNotIn("Ippothu", a)
        _, (_, b) = self.talk("offer idea kudu", "நோ வேணா")
        self.assertIn("vittutten", b)
        _, (x, y) = self.talk("offer idea kudu", "vera idea")
        self.assertIn("Pannalaam boss", y)
        self.assertNotEqual(x, y)
        for q in ["ஆஃபர் ஏதாவது போடலாமா?", "ஆஃபர் ஐடியா குடு", "any offer ideas", "poster podalaamaa enna sollra", "give me an offer idea"]:
            _, (a,) = self.talk(q)
            self.assertRegex(a, r"Pannalaam boss|பண்ணலாம்!|let's do one", q)

    def test_idea_never_names_a_live_offer_dish(self):
        s, (a,) = self.talk("ippo enna offer odudhu")
        _, (b,) = self.talk("offer idea kudu")
        if "Active offers (1)" in a and "Chicken biriyani" in a:
            self.assertNotIn("Chicken biriyani ku", b)

    def test_named_dish_keeps_its_flow(self):
        _, (a,) = self.talk("chicken biriyani ku offer podalaamaa", vendor=1)
        self.assertNotIn("Pannalaam boss", a)

    def test_i_said_no(self):
        _, (a,) = self.talk("வேணாம் சொன்னேன்.")
        self.assertIn("சாரி பாஸ்", a)   # spoken Tamil since ca7a7fe
        self.assertNotIn("உதவ முடியும்", a)
        _, (b,) = self.talk("cancel")
        self.assertIn("no problem", b)


if __name__ == "__main__":
    unittest.main()
