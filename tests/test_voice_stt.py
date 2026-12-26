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


class TestSpeechLearning(unittest.TestCase):
    """speech_learn: only verified, recurring corrections are learned, and fix_speech applies them as whole words."""

    def setUp(self):
        import importlib
        import os
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SLM_VOICE_LOG_DIR"] = self.tmp.name
        os.environ["SLM_SPEECH_FIXES"] = str(Path(self.tmp.name) / "fixes.json")
        import speech_learn
        self.SL = importlib.reload(speech_learn)
        V._LEARNED.update(mtime=None, rx=None, map={})

    def tearDown(self):
        import os
        os.environ.pop("SLM_VOICE_LOG_DIR", None)
        os.environ.pop("SLM_SPEECH_FIXES", None)
        import importlib
        import speech_learn
        importlib.reload(speech_learn)
        V._LEARNED.update(mtime=None, rx=None, map={})
        self.tmp.cleanup()

    def _log(self, cleaned, sent, n=1):
        for _ in range(n):
            self.SL.log_transcript({"heard": cleaned, "cleaned": cleaned, "sent": sent, "engine": "browser", "lang": "ta-IN"})

    def test_three_same_corrections_are_learned(self):
        self._log("inniku salsu evlo", "inniku sales evlo", 3)
        self.assertEqual(self.SL.learn(self.SL.read_log(), protected=set()), {"salsu": "sales"})

    def test_two_are_not_enough(self):
        self._log("inniku salsu evlo", "inniku sales evlo", 2)
        self.assertEqual(self.SL.learn(self.SL.read_log(), protected=set()), {})

    def test_inconsistent_corrections_are_not_learned(self):
        self._log("salsu kaattu", "sales kaattu", 3)
        self._log("salsu kaattu", "staff kaattu", 2)
        self.assertEqual(self.SL.learn(self.SL.read_log(), protected=set()), {})

    def test_real_words_are_never_learned(self):
        self._log("biryani price evlo", "dosa price evlo", 4)           # a different dish, not a mishearing
        self.assertEqual(self.SL.learn(self.SL.read_log(), protected={"biryani"}), {})
        self._log("vadai venum", "vadai venum", 3)                        # "vadai" is also sent as it is
        self._log("vadai price", "dosa price", 3)
        self.assertNotIn("vadai", self.SL.learn(self.SL.read_log(), protected=set()))

    def test_unrelated_messages_and_numbers_are_ignored(self):
        self._log("inniku sales evlo", "staff list kaattu yaaru varala", 5)   # a new question
        self._log("10 percent offer", "20 percent offer", 4)
        self.assertEqual(self.SL.learn(self.SL.read_log(), protected=set()), {})

    def test_tamil_mishearing_learned_and_applied(self):
        self._log("இன்னிக்கு செல்ஸ் எவ்வளவு", "இன்னிக்கு சேல்ஸ் எவ்வளவு", 3)
        fixes = self.SL.learn(self.SL.read_log(), protected=set())
        self.assertEqual(fixes, {"செல்ஸ்": "சேல்ஸ்"})
        self.SL.save_fixes(fixes)
        self.assertEqual(V.fix_speech("இன்னிக்கு செல்ஸ் எவ்வளவு", "ta"), "inniku sales evlo")
        self.assertEqual(V.fix_speech("நான் வேலை செய்து முடித்தேன்", "ta"), "நான் வேலை செய்து முடித்தேன்")

    def test_fix_speech_whole_words_only(self):
        self.SL.save_fixes({"salsu": "sales"})
        self.assertEqual(V.fix_speech("salsu evlo", "en"), "sales evlo")
        self.assertEqual(V.fix_speech("salsuvaa", "en"), "salsuvaa")
        self.assertEqual(V.fix_speech("inniku galla evlo", "en"), "inniku galla evlo")

    def test_saved_fixes_are_kept(self):
        self.SL.save_fixes({"salsu": "sales"})
        self.SL.save_fixes({"staf": "staff"})
        self.assertEqual(self.SL.load_fixes(), {"salsu": "sales", "staf": "staff"})

    def test_log_is_text_only(self):
        self.SL.log_transcript({"heard": "a", "cleaned": "a", "sent": "b", "audio": "RIFF....", "phone": "9876543210"})
        e = self.SL.read_log()[0]
        self.assertNotIn("audio", e)
        self.assertNotIn("phone", e)


if __name__ == "__main__":
    unittest.main()
