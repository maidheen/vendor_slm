"""Smart business advice: the model thinks over the vendor's real figures; anything it invents is dropped."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import secretary as S      # noqa: E402
import smalltalk           # noqa: E402

FACTS = ("Best sellers (quantity sold): Chicken biriyani 60, Chicken gravy 26\nBusiest hour: 11:00 (13 bills)\n"
         "Busiest day: Sunday (35 bills)")
NUMS = {60.0, 26.0, 11.0, 0.0, 13.0, 35.0}


def run(reply, lang="en", dish="Chicken biriyani"):
    sec = S.Secretary.__new__(S.Secretary)
    with mock.patch.object(S, "chat", return_value=reply):
        return sec._smart_advice("how can I grow my business", lang, FACTS, NUMS, dish)


class TestSmartAdvice(unittest.TestCase):
    def test_good_ideas_kept_and_numbered(self):
        out = run("1. Give 10% off on Chicken biriyani on Sunday.\n2. Promote Chicken gravy at 11:00 when it is busy.")
        self.assertIn("1. Give 10% off on Chicken biriyani on Sunday.", out)
        self.assertIn("2. Promote Chicken gravy", out)
        self.assertTrue(out.endswith("Shall I make an offer poster for Chicken biriyani right now?"))

    def test_invented_price_sentence_dropped(self):
        out = run("Sell a combo for Rs.90. Give 10% off on Chicken biriyani on Sunday. "
                  "Promote Chicken gravy at 11:00 when it is busy.")
        self.assertNotIn("90", out)
        self.assertIn("Sunday", out)

    def test_invented_number_sentence_dropped(self):
        out = run("Sales went up 47 percent last month. Give 10% off on Chicken biriyani on Sunday. "
                  "Promote Chicken gravy at 11:00 when it is busy.")
        self.assertNotIn("47", out)

    def test_too_little_left_falls_back(self):
        self.assertIsNone(run("Sell a combo for Rs.90. Raise prices to Rs.700."))

    def test_model_down_falls_back(self):
        sec = S.Secretary.__new__(S.Secretary)
        with mock.patch.object(S, "chat", side_effect=ConnectionError):
            self.assertIsNone(sec._smart_advice("grow", "en", FACTS, NUMS, None))

    def test_switch_off(self):
        with mock.patch.dict(os.environ, {"SLM_SMART_ADVICE": "0"}):
            self.assertIsNone(run("1. Give 10% off on Chicken biriyani on Sunday.\n2. Promote Chicken gravy."))

    def test_language_of_header(self):
        good = "1. Give 10% off on Chicken biriyani on Sunday.\n2. Promote Chicken gravy at 11:00 when it is busy."
        self.assertIn("En yosanai", run(good, "tanglish"))
        self.assertIn("யோசனை", run(good, "ta"))


class TestGrowDetection(unittest.TestCase):
    def test_grow_phrasings_are_advice(self):
        for q in ["namma business eppadi grow pannalam?", "how can I grow my business", "en kadai eppadi develop panrathu",
                  "வியாபாரம் எப்படி வளர்க்கலாம்?", "business growth ku enna pannanum", "shop expand panna idea"]:
            self.assertTrue(smalltalk.is_advice(q), q)

    def test_plain_questions_are_not(self):
        for q in ["inniku sales evlo", "staff list kaattu", "menu la evlo dishes"]:
            self.assertFalse(smalltalk.GROW.search(q), q)


if __name__ == "__main__":
    unittest.main()
