"""Unit tests for the speech engine's settings and filters (no audio model is loaded).

    python -m unittest tests.test_voice_stt
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import voice_stt as V  # noqa: E402


class TestModel(unittest.TestCase):
    def test_default_is_large_v3_turbo(self):
        if "SLM_STT_MODEL" not in __import__("os").environ:
            self.assertEqual(V.MODEL_NAME, "large-v3-turbo")


class TestMenuPrompt(unittest.TestCase):
    def test_ocr_scraps_are_not_dishes(self):
        self.assertEqual(V._clean_dish("3. Greek Burger"), "Greek Burger")
        self.assertEqual(V._clean_dish("Chicken biriyani"), "Chicken biriyani")
        for scrap in ["5:50 ＊◎5G 1", "toast, and your choice of meat.", "of 2 meats", "", None, "ab"]:
            self.assertIsNone(V._clean_dish(scrap), scrap)

    def test_prompt_has_this_vendors_dishes_and_fits(self):
        V._menu_cache[999001] = (9e18, ["Chicken biriyani", "Chicken gravy"] + [f"Dish {i}" for i in range(60)])
        p = V.prompt_for(999001)
        self.assertIn("Chicken biriyani", p)
        self.assertIn("offer poster", p)
        self.assertLessEqual(len(p), V.PROMPT_MAX_CHARS + 1)

    def test_no_vendor_no_prompt(self):
        self.assertIsNone(V.prompt_for(None))
        V._menu_cache[999002] = (9e18, [])
        self.assertIsNone(V.prompt_for(999002))

    def test_vendors_do_not_mingle(self):
        V._menu_cache[999003] = (9e18, ["Only Mine Dosa"])
        V._menu_cache[999004] = (9e18, ["Other Shop Kebab"])
        self.assertNotIn("Other Shop Kebab", V.prompt_for(999003))

    def test_cache_expires_after_60s(self):
        self.assertEqual(V.MENU_TTL_S, 60)


class TestEchoAndHallucination(unittest.TestCase):
    P = "Ziddu vendor, chicken biriyani, sales, staff. Menu: Chicken biriyani, Chicken gravy, Red Sauce Pasta."

    def test_prompt_read_back_is_dropped(self):
        self.assertTrue(V._prompt_echo("Menu: Chicken biriyani, Chicken gravy, Red Sauce Pasta.", self.P))
        self.assertTrue(V._prompt_echo("Ziddu vendor, chicken biriyani, sales, staff, chicken gravy", self.P))

    def test_real_questions_are_kept(self):
        for q in ["Chicken gravy price evlo", "Red Sauce Pasta ku 20% offer poster podu", "sales evlo",
                  "chicken biriyani remove pannu"]:
            self.assertFalse(V._prompt_echo(q, self.P), q)
            self.assertFalse(V._hallucination(q, None), q)
        self.assertFalse(V._hallucination("சிக்கன் கிரேவி விலை எவ்வளவு ₹", None))

    def test_subtitle_credits_and_foreign_letters(self):
        for junk in ["Altyazı M.K", "Sous-titres réalisés par la communauté", "Untertitel im Auftrag", "字幕"]:
            self.assertTrue(V._hallucination(junk, None), junk)


if __name__ == "__main__":
    unittest.main()
