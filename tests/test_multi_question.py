"""Splitting one message into its questions / commands (no database needed).

    python tests/test_multi_question.py
"""
import os
import sys
import tempfile
import unittest

os.environ.setdefault("SLM_UNRECOGNIZED_LOG", os.path.join(tempfile.gettempdir(), "slm_unrecognized_test.jsonl"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from secretary import ALL_APPLICANTS_RE, split_questions  # noqa: E402


class TestSplit(unittest.TestCase):
    def test_splits_independent_questions(self):
        cases = {
            "inniku sales evlo apram top selling dish ethu?": ["inniku sales evlo", "top selling dish ethu"],
            "biryani price enna and active offers enna?": ["biryani price enna", "active offers enna"],
            "inniku sales evlo, pending bills evlo": ["inniku sales evlo", "pending bills evlo"],
            "staff evlo peru appuram inniku yaaru varala": ["staff evlo peru", "inniku yaaru varala"],
            "rating enna koodave bad reviews kaattu": ["rating enna", "bad reviews kaattu"],
            "job post podu and candidate add pannu": ["job post podu", "candidate add pannu"],
            "masala dosa add pannu apram 20% offer poster podu": ["masala dosa add pannu", "20% offer poster podu"],
            "menu la evlo dishes irukku? sunday kadai irukka?": ["menu la evlo dishes irukku?", "sunday kadai irukka?"],
        }
        for text, want in cases.items():
            self.assertEqual(split_questions(text), want, text)

    def test_keeps_single_requests_whole(self):
        for text in ("Chicken Biryani ku poster and video podu", "poster and video venum", "Buy 1 Get 1 offer podu",
                     "cash and upi evlo vandhuchu", "Maidheen, Mani and Suhil ku interview", "naa ippo kavya and nisha and canditate seru",
                     "october vs november sales", "post vs offer share evlo", "Rif and Arun ku interview naalaiku 11 am",
                     "inniku sales evlo", "mutton biriyani poster venum offer buy 1 get 1 at 600 poster and video create pannu",
                     "video and poster venum biryani ku"):
            self.assertEqual(split_questions(text), [text], text)

    def test_all_applicants_phrases(self):
        for t in ("ellaryum kattu", "ellarayum kattu", "10aplications kattu", "10 applications kattu", "10 appliants details kudu",
                  "all applicants", "applicants list"):
            self.assertTrue(ALL_APPLICANTS_RE.search(t), t)
        for t in ("staff evlo", "inniku yaaru varala", "candidate add pannu"):
            self.assertFalse(ALL_APPLICANTS_RE.search(t), t)


if __name__ == "__main__":
    unittest.main(verbosity=2)
