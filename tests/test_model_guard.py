"""Tests for the safety checks on model-written SQL (the local SLM fallback) and the new social / attendance rules.

    python tests\\test_model_guard.py

No model and no database writes: the helpers are tested directly.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["SLM_NAMES_FILE"] = os.path.join(tempfile.gettempdir(), "slm_test_names_guard.json")   # never the real file

import intents  # noqa: E402
import nicknames  # noqa: E402
from secretary import _drop_unasked_filters, _model_sql_relevant  # noqa: E402


class TestModelGuard(unittest.TestCase):
    def test_unrelated_column_is_not_an_answer(self):
        self.assertFalse(_model_sql_relevant("delivery radius enna", "SELECT geo_longitude FROM vendors LIMIT 1"))
        self.assertFalse(_model_sql_relevant("what is my wifi password", "SELECT business_name FROM vendors"))

    def test_related_queries_pass(self):
        self.assertTrue(_model_sql_relevant("am I making money this month",
                                            "SELECT COUNT(*) AS bills, SUM(total_price) AS total_sales FROM bills"))
        self.assertTrue(_model_sql_relevant("is anybody working for me as a cook",
                                            "SELECT name FROM staff s WHERE s.role LIKE '%cook%'"))
        self.assertTrue(_model_sql_relevant("where is my shop", "SELECT address FROM vendors"))
        self.assertTrue(_model_sql_relevant("which items do customers like", "SELECT product_name, sold FROM menu_items"))

    def test_unasked_filters_are_dropped(self):
        sql = ("SELECT x FROM staff s WHERE s.staff_type = 'ziddu' AND s.salary_type = 'daily' AND s.role LIKE '%cook%' "
               "LIMIT 50")
        self.assertEqual(_drop_unasked_filters(sql, "is anybody working as a cook"),
                         "SELECT x FROM staff s WHERE s.role LIKE '%cook%' LIMIT 50")
        # a value the question names stays; OR logic is left alone
        self.assertIsNone(_drop_unasked_filters("SELECT x FROM staff s WHERE s.staff_type = 'own_staff'", "own staff list"))
        self.assertIsNone(_drop_unasked_filters("SELECT x FROM staff WHERE role = 'cook' OR role = 'chef'", "cooks"))


class TestSocialAndAttendanceRules(unittest.TestCase):
    def test_check_ins(self):
        for q in ("டேய் இருக்கிறாயா?", "உயிருடன் இருக்கிறாயா", "are you there", "dei irukkiya", "hello are you there?"):
            self.assertTrue(nicknames.CHECK_IN.fullmatch(q), q)
        for q in ("dosa irukka", "biryani irukka?", "are you there for sales", "staff irukkanga"):
            self.assertFalse(nicknames.CHECK_IN.fullmatch(q), q)

    def test_all_agent_names(self):
        for q in ("what is your name HR name and sales manager name account manager name admin manager name",
                  "ella agent name sollu", "all agents names", "ella manager peru enna", "5 managers names"):
            self.assertTrue(nicknames.asks_all_names(q), q)
        for q in ("top selling dishes", "unga name enna", "sales manager", "HR la ethana staff"):
            self.assertFalse(nicknames.asks_all_names(q), q)

    def test_attendance_day_rule(self):
        for q in ("இன்று யார் வந்து இருக்கிறான்?", "how many staff today coming our shop", "today attendance",
                  "inniku yaaru vanthurukanga", "who came today"):
            r = intents.special(q, q, skip={"staff_person"})
            self.assertEqual(r and r[:2], ("py", "attendance_day"), q)
        for q in ("cash vs upi evlo vandhuchu", "who is absent today", "attendance this month", "who came most days"):
            r = intents.special(q, q, skip={"staff_person"})
            self.assertFalse(r and r[:2] == ("py", "attendance_day"), q)


if __name__ == "__main__":
    unittest.main(verbosity=1)
