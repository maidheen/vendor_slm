"""Offer / poster requests the mic garbles (live demo 2026-12-27). No poster or video is ever made here, and no offer
is saved: the media calls are blocked and every flow is cancelled before its Yes / No."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import media_bridge as M          # noqa: E402
import tanglish_normalizer as T   # noqa: E402
import understand as U            # noqa: E402

_BLOCK = lambda *a, **k: {"ok": False, "text": "BLOCKED-IN-TEST"}


class TestWords(unittest.TestCase):
    def test_percent_as_heard(self):
        for heard in ["20 pasttej", "20 parsandejnu", "20 persent", "20 percent", "20%"]:
            self.assertEqual(M.parse_offer(T.fix_voice_words(heard)), {"discount": 20.0, "offer_text": None}, heard)
        self.assertIsNone(M.parse_offer(T.fix_voice_words("biryani 20 pieces")))

    def test_filler_enna(self):
        self.assertEqual(T.fix_voice_words("chicken biryani ku 20 pasttej enna offer redi pannithaa?"),
                         "chicken biryani ku 20% offer ready pannithaa?")


class TestChooser(unittest.TestCase):
    menu = ["Chicken biriyani", "Parotta"]

    def ask(self, reply):
        return U.extract("chiken biriyaani kku oru promo 15 off", self.menu, lambda *a: json.dumps(reply))

    def test_valid_action(self):
        got = self.ask({"choice": "offer_poster", "dish": "chicken biriyani", "percent": 15})
        self.assertEqual(got, {"role": "secretary", "action": "offer_poster", "dish": "Chicken biriyani", "percent": 15.0})

    def test_invented_dish_or_choice_is_dropped(self):
        self.assertIsNone(self.ask({"choice": "offer_poster", "dish": "Pizza Royale", "percent": 15}))
        self.assertIsNone(self.ask({"choice": "delete_menu", "dish": "Parotta"}))
        self.assertIsNone(self.ask({"choice": "none"}))
        self.assertIsNone(U.extract("x", self.menu, lambda *a: "not json"))
        self.assertIsNone(self.ask({"choice": "offer_poster", "dish": "Parotta", "percent": 95})["percent"])


class TestFlows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("create_offer_poster", "create_offer_video"):    # scoped: undone in tearDownClass
            p = mock.patch.object(M.MediaBridge, name, _BLOCK)
            p.start()
            cls.addClassCleanup(p.stop)
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "secretary")
        except Exception as e:                     # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def run_(self, *msgs):
        s = self.S(2, "secretary")
        out = [s.ask(m) for m in msgs]
        for _ in range(3):
            if s._busy():
                s.ask("cancel")
        return out

    def test_garbled_percent_starts_the_offer(self):
        for q in ["chicken biryani ku 20 pasttej enna offer redi pannithaa?",
                  "chicken biryani ku 20 parsandejnu vassu enakku offer redi panniththaa?"]:
            a = self.run_(q)[0]
            self.assertNotIn("Active offers", a, q)
            self.assertNotIn("menu la illa", a, q)

    def test_dish_found_inside_the_talk(self):
        a = self.run_("chicken biryani poster podu vassu enakku romba seekiram ready")[0]
        self.assertIn("Chicken biriyani", a)
        self.assertNotIn("menu la illa", a)

    def test_ok_after_the_offer_list_takes_that_dish(self):
        a = self.run_("inniku ippo rettiyaa enna offers la irukku.", "seri offer redi pannu.")
        if "Active offers (1)" in a[0]:
            self.assertIn("Chicken biriyani", a[1])

    def test_new_dish_still_offered_to_add(self):
        self.assertIn("menu la illa", self.run_("rasmalai ku poster podu")[0])


if __name__ == "__main__":
    unittest.main()
