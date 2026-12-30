"""Roundabout questions: 'en kitta vela seiyuravanga evlo peru?' must mean 'how many staff do I have'."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import understand as U    # noqa: E402

CASES = [
    ("en kitta vela seiyuravanga evlo peru?", "hr", "how many staff do I have"),
    ("how many people work for me", "hr", "how many staff do I have"),
    ("நம்மிடம் எவ்வளவு சுத்தம் இருக்கிறார்கள்", "hr", "how many staff do I have"),
    ("how many people are employed here", "hr", "how many staff do I have"),
    ("who all showed up today", "hr", "who is present today"),
    ("who skipped work today", "hr", "who is absent today"),
    ("how much did I make today", "marketing", "what are my sales today"),
    ("இன்னைக்கு எவ்வளவு சண்டை இருக்கு", "marketing", "what are my sales today"),
    ("which dish do people buy the most", "marketing", "top selling dish"),
    ("who complained about my food", "marketing", "show bad reviews"),
    ("is this month better than last month", "marketing", "compare this month and last month"),
    ("how much money is still due", "accounting", "pending payments"),
    ("how much do I pay each worker", "accounting", "salary of each staff"),
    ("blue tick irukka", "admin", "is my shop verified"),
    ("வாக்கினி எவ்வளோ இருக்கு", "accounting", "how many walk-ins"),
    ("how many people visited the shop in person", "accounting", "how many walk-ins"),
    ("what time do we open", "secretary", "shop timing"),
    ("கடை எங்க இருக்கு", "secretary", "shop address"),
    ("what's my store called", "secretary", "what is my shop name"),
]
NOT_QUESTIONS = ["tell me a joke", "enna panra", "inniku mazhai varuma", "cricket score enna", "naan saapten",
                 "what is the capital of india", "un peru enna", "who are you", "thanks da",
                 "staff ku birthday wish pannu", "staff ah add pannu", "biryani offer podu"]


class TestMatch(unittest.TestCase):
    def test_roundabout_questions(self):
        for q, role, want in CASES:
            m = U.match(q)
            self.assertIsNotNone(m, q)
            self.assertEqual((m.role, m.question_en), (role, want), q)

    def test_not_a_shop_question_or_a_request(self):
        for q in NOT_QUESTIONS:
            self.assertIsNone(U.match(q), q)

    def test_every_known_question_finds_itself(self):
        for role, q, tg, _ in U.BANK:
            m = U.match(q)
            self.assertIsNotNone(m, q)
            self.assertEqual(m.question_en, q)
            self.assertGreaterEqual(m.score, U.SURE, q)


class TestEndToEnd(unittest.TestCase):
    """Real agents on vendor 2, read-only (questions only)."""
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("SLM_OLLAMA_URL", "http://127.0.0.1:1")      # rules + matcher, no model
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                                             # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def same(self, role, q, canon):
        a = self.S(2, role).ask(q, lang="en")
        b = self.S(2, role).ask(canon, lang="en")
        self.assertEqual(a.split("\n")[0][:60], b.split("\n")[0][:60], q)

    def test_answers_like_the_plain_question(self):
        self.same("hr", "en kitta vela seiyuravanga evlo peru?", "how many staff do I have")
        self.same("hr", "who all showed up today", "who is present today")
        self.same("sales", "how much did I make today", "what are my sales today")
        self.same("sales", "which dish is not selling", "least selling dish")
        self.same("accounting", "how much money is still due", "pending payments")
        self.same("admin", "blue tick irukka", "is my shop verified")
        self.same("secretary", "what time do we open", "shop timing")

    def test_other_agents_work_is_handed_over(self):
        s = self.S(2, "sales")
        s.ask("en kitta vela seiyuravanga evlo peru?")
        self.assertEqual(s.switch_to, "hr")


if __name__ == "__main__":
    unittest.main()
