"""Agent brain (agent_brain.py): Think -> Tool -> Grounded reply, for all 5 tabs.

The model is replaced by a fake (fast, repeatable, works offline). Tool tests read vendor 2's rows read-only through the
Secretary's vendor-scoped tables; the reply tests use small made-up tool results with and without a recorded reason."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent_brain as B          # noqa: E402
import language as L             # noqa: E402


def fake_chat(reword=None, tools=None):
    """A stand-in model: the plan step gets {"tools": [...]}, the re-word step gets `reword` (None = echo back)."""
    def chat(messages, temperature=0.1, fmt=None, model=None):
        if fmt == "json":
            return '{"tools": %s}' % (str(tools or []).replace("'", '"'))
        if reword is None:
            return messages[0]["content"].split("ANSWER: ", 1)[-1]
        return reword
    return chat


LEAVE = {"query_hr_attendance_details": {"staff": [{"id": 1, "name": "Arun", "role": "Cook"}],
                                         "today": {"marked": 0}, "last_marked_day": "04 Dec 2026",
                                         "recent_leaves": [{"name": "Arun", "day": "10 Nov 2026", "leave_reason": "Emergency"}]}}
NO_REASON = {"query_hr_attendance_details": {"staff": [{"id": 1, "name": "Arun", "role": "Cook"}],
                                             "today": {"marked": 0}, "last_marked_day": "04 Dec 2026",
                                             "recent_leaves": [{"name": "Arun", "day": "10 Nov 2026"}]}}
SALES = {"query_sales_insights": {"sales_today": {"bills": 0, "sales": 0}, "sales_this_month": {"bills": 0, "sales": 0},
                                  "sales_last_month": {"bills": 12, "sales": 10160}, "sales_all_time": {"bills": 103, "sales": 70196},
                                  "top_dishes": [{"dish": "Chicken biriyani", "sold": 40}]}}


class TestReply(unittest.TestCase):
    def test_why_with_reason_recorded(self):
        a = B.reply("yen arun leave pottaan?", L.TANGLISH, "HR Manager", "Shop", LEAVE, [], fake_chat())
        self.assertIn("Emergency", a)
        self.assertNotIn("record aagala", a)

    def test_why_without_reason_is_honest(self):
        a = B.reply("yen arun leave pottaan?", L.TANGLISH, "HR Manager", "Shop", NO_REASON, [], fake_chat())
        self.assertIn("kaaranam edhuvum Ziddu data la record aagala", a)
        for lang, words in ((L.EN, "No reason has been recorded"), (L.TA, "காரணம் எதுவும்")):
            self.assertIn(words, B.reply("why did arun take leave?" if lang == L.EN else "அருண் ஏன் லீவ்?", lang, "HR Manager",
                                         "Shop", NO_REASON, [], fake_chat()))

    def test_invented_reason_is_thrown_away(self):
        made_up = "Mazhai adhanaala sales kammi aachu boss, inniku 0 bills, pona maasam Rs.10,160."
        a = B.reply("yen sales kammi aachu?", L.TANGLISH, "Sales Manager", "Shop", SALES, [], fake_chat(made_up))
        self.assertNotIn("Mazhai", a)
        self.assertIn("record aagala", a)
        self.assertIn("Rs.10,160", a)

    def test_invented_number_and_garbage_are_thrown_away(self):
        for bad in ("Inniku 55 bills vandhuchu boss, Rs.99,999 sales!", "Ungga kadhai vadaan unga star dish hoga ugyen moolam."):
            a = B.reply("business overall eppadi poguthu?", L.TANGLISH, "Sales Manager", "Shop", SALES, [], fake_chat(bad))
            self.assertNotIn("99,999", a)
            self.assertNotIn("ugyen", a)
            self.assertIn("Chicken biriyani", a)

    def test_good_reword_is_used(self):
        good = ("Boss, inniku 0 bills (Rs.0); indha maasam Rs.0, pona maasam Rs.10,160. "
                "Adhigam vithadhu Chicken biriyani (40), motham 103 paid bills la.")
        a = B.reply("business overall eppadi poguthu?", L.TANGLISH, "Sales Manager", "Shop", SALES, [], fake_chat(good))
        self.assertTrue(a.startswith("Boss"), a)

    def test_no_model_still_grounded(self):
        a = B.reply("why did sales drop?", L.EN, "Sales Manager", "Shop", SALES, [], None)
        self.assertIn("No reason has been recorded", a)
        self.assertIn("Rs.10,160", a)

    def test_reasons_are_found(self):
        self.assertEqual(B.reasons_in(LEAVE), ["Emergency"])
        self.assertEqual(B.reasons_in(NO_REASON), [])
        self.assertEqual(B.reasons_in({"x": {"vendor_payments": [{"note": "advance for rent"}]}}), ["advance for rent"])

    def test_why_and_open_words(self):
        for q in ["yen sales kammi aachu?", "why is my rating low", "ஏன் லீவ்?", "karanam enna", "reason sollu"]:
            self.assertTrue(B.WHY_RE.search(q), q)
        for q in ["business overall eppadi poguthu?", "full report kudu", "staff analysis", "எப்படி போகுது"]:
            self.assertTrue(B.OPEN_RE.search(q), q)
        for q in ["inniku sales evlo", "chicken biryani price enna", "staff list"]:
            self.assertFalse(B.WHY_RE.search(q) or B.OPEN_RE.search(q), q)


class TestToolsOnRealRows(unittest.TestCase):
    """Vendor 2, read-only: each tab's tools see only that tab's tables."""
    @classmethod
    def setUpClass(cls):
        from secretary import Secretary
        cls.S = Secretary
        try:
            Secretary(2, "secretary")._ensure_conn()
        except Exception as e:
            raise unittest.SkipTest(f"database not reachable: {e}")

    def _data(self, role):
        s = self.S(2, role)
        s._ensure_conn()
        s._apply_scope()
        with s.conn.cursor() as cur:
            allowed = B.tools_for(role, s.columns)
            return allowed, B.run_tools(cur, s.columns, allowed), s

    def test_each_tab_has_its_own_tool(self):
        for role, tool in B.OWN_TOOL.items():
            allowed, data, _ = self._data(role)
            self.assertEqual(allowed[0], tool, role)
            self.assertIn(tool, data, role)

    def test_isolation(self):
        allowed, data, _ = self._data("hr")
        self.assertNotIn("query_sales_insights", allowed)
        self.assertNotIn("query_sales_insights", data)
        allowed, _, _ = self._data("marketing")
        self.assertNotIn("query_hr_attendance_details", allowed)
        allowed, _, _ = self._data("secretary")
        self.assertIn("query_menu_offers_db", allowed)

    def test_answers_all_five_tabs(self):
        cases = [("hr", "yen arun leave pottaan?", ["Arun"]),
                 ("hr", "staff attendance overall eppadi irukku?", ["staff"]),
                 ("marketing", "yen sales kammi aachu?", ["record aagala"]),
                 ("admin", "why is my rating low?", ["Rating"]),
                 ("accounting", "pending bills yen ivlo irukku?", ["pending", "record aagala"]),
                 ("admin", "overall summary sollu", ["verified"]),
                 ("admin", "ஏன் followers கம்மியா இருக்கு?", ["பதிவு ஆகல", "followers"]),
                 ("secretary", "menu overall analysis sollu", ["dishes"])]
        for role, q, want in cases:
            s = self.S(2, role)
            s._ensure_conn()
            s._apply_scope()
            lang = L.TA if L.TAMIL_SCRIPT_RE.search(q) else s._talk_lang(q)
            with s.conn.cursor() as cur:
                a = B.answer(q, lang, role, L.ROLE_NAMES[role][L.EN], s.vendor_name, cur, s.columns, [], fake_chat())
            for w in want:
                self.assertIn(w, a or "", f"{role}: {q} -> {a}")

    def test_wired_into_the_tabs(self):
        import secretary as S
        old_chat, old_online = S.chat, S.model_online
        S.chat, S.model_online = fake_chat(), (lambda: True)
        try:
            s = self.S(2, "hr")
            a = s.ask("yen arun leave pottaan?")
            self.assertIn("Emergency", a)
            self.assertEqual(s.last_sql, "(agent brain: read-only tools)")
            s = self.S(2, "marketing")
            self.assertIn("record aagala", s.ask("yen sales kammi aachu?"))
            # fixed rules and write flows are untouched
            self.assertIn("Rs.", self.S(2, "marketing").ask("inniku sales evlo"))
            m = self.S(2, "secretary")
            self.assertIn("209", m.ask("egg biryani vilai 20 roobai eththu"))
            m.ask("no")
        finally:
            S.chat, S.model_online = old_chat, old_online

    def test_off_switch(self):
        import secretary as S
        os.environ["SLM_AGENT_BRAIN"] = "0"
        old_online = S.model_online
        S.model_online = lambda: True
        try:
            self.assertFalse(self.S(2, "hr")._brain_wanted("yen arun leave pottaan?"))
        finally:
            os.environ.pop("SLM_AGENT_BRAIN", None)
            S.model_online = old_online


if __name__ == "__main__":
    unittest.main()
