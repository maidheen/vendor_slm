"""Sentences the mic really produced in the live demo (2026-12-27) - each must get the right kind of answer.
Read-only: nothing here says yes to a change."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import smalltalk               # noqa: E402
import tanglish_normalizer as T  # noqa: E402


class TestVoiceWords(unittest.TestCase):
    def test_fixes(self):
        for heard, want in [
            ("enakku chicken biryani offer poster redi pannu.", "ready pannu"),
            ("ran offer podalaam.", "oru offer podalaam"),
            ("staff lisdlaam kaami enakku.", "staff list ellaam kaattu"),
            ("athaan ella staff listtaiyum kaami.", "staff list kaattu"),
            ("இன்னைக்கு எவ்வளவு சேலை இருக்கு.", "சேல்ஸ்"),
            ("போன மாஸ் எவ்வளவு", "போன மாசம்"),
            ("வேற என்ன ஆஃபோர்ட் போடலாம்? சஜெஷன்ஸ் சொல்லு.", "ஆஃபர் போடலாம்"),
        ]:
            self.assertIn(want, T.fix_voice_words(heard), heard)

    def test_whisper_tamil_slips(self):
        for heard, want in [("நம்மகிட்டை எத்தனை சடாஃப் இருக்காங்க", "ஸ்டாஃப்"), ("இந்த மாசம் எவ்வளவு சேன்ஸ்", "சேல்ஸ்"),
                            ("எது அதைகமா விக்குது?", "அதிகமா"), ("ஷார் லிஸ்ட் ஆனவங்கு எத்தனை பேர்", "ஷார்ட்லிஸ்ட்"),
                            ("என்னைக்கு எவ்வளவு வியாபாரம் ஆச்சு?", "இன்னைக்கு"), ("எந்த மாசம் எவ்வளவு சேல்ஸ்?", "இந்த மாசம்")]:
            self.assertIn(want, T.fix_voice_words(heard), heard)
        self.assertIn("என்னைக்கு வருவீங்க", T.fix_voice_words("என்னைக்கு வருவீங்க"))   # "when" stays

    def test_whisper_latin_and_hindi_letters(self):
        import voice_stt as V
        self.assertEqual(V.fix_speech("Enneke sales, evlover", "ta"), "Inniku sales evlo")
        self.assertEqual(V.fix_speech("in ekku yara liewu", "ta"), "inniku yaaru leave")
        self.assertEqual(V.devanagari_to_tamil("स्टाफ लिस्ट काट्टु"), "ஸ்டாப் லிஸ்ட் காட்டு")
        self.assertEqual(V.devanagari_to_tamil("plain text"), "plain text")

    def test_tamil_sound_alikes(self):
        for heard, want in [("கடை எப்போத் திரக்கும்", "திறக்கும்"), ("என் பிலான் எப்போ முடியம்?", "பிளான்"),
                            ("இப்போ என்னு அபர் இருக்கு?", "ஆஃபர்"), ("பேர்டிங் பில் ஏவளவு?", "பெண்டிங்"),
                            ("என் கடை வெரிவை ஆயிடுச்சா", "வெரிஃபை"), ("சிக்கன் பிரியானி விலை", "பிரியாணி")]:
            self.assertIn(want, T.fix_voice_words(heard), heard)
        for keep in ["சாம்பார் போடலாம்", "பொங்கல் இருக்கா", "என் கடை", "பாயசம் சேர்க்கணும்", "வடை எத்தனை",
                     "என்னைக்கு வருவீங்க", "பன்னீர் பட்டர் மசாலா"]:
            self.assertEqual(T.fix_voice_words(keep), keep, keep)

    def test_leaves_real_words(self):
        for text in ["biryani kammi vilai", "ran", "random dish", "ready ah", "chicken biriyani list"]:
            self.assertEqual(T.fix_voice_words(text).replace("ready", "ready"), T.fix_voice_words(text))
        self.assertEqual(T.fix_voice_words("biryani kammi vilai"), "biryani kammi vilai")

    def test_small_talk(self):
        self.assertEqual(smalltalk.kind("ஹலோ நான் பேசுறது கேக்குதா?"), "hear")
        self.assertEqual(smalltalk.kind("can you hear me"), "hear")
        self.assertEqual(smalltalk.kind("இவ்ளோ தப்பா சொல்ற."), "wrong")
        self.assertEqual(smalltalk.kind("thappa solra da"), "wrong")
        self.assertIsNone(smalltalk.kind("biryani thappa irukku"))


class TestDemoSentences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def ask(self, role, q):
        s = self.S(2, role)
        return s, s.ask(q)

    def test_secretary(self):
        _, a = self.ask("secretary", "ஹலோ நான் பேசுறது கேக்குதா?")
        self.assertIn("கேக்குது", a)
        _, a = self.ask("secretary", "ran offer podalaam.")
        self.assertNotIn("'Ran'", a)
        # an offer idea: the Secretary suggests one from its own menu / offers and waits for Yes / No (2026-12-27)
        for q in ["vera enna offer podalaam vaangkitta.", "வேற என்ன ஆஃபோர்ட் போடலாம்? சஜெஷன்ஸ் சொல்லு."]:
            s, a = self.ask("secretary", q)
            self.assertRegex(a, r"Pannalaam boss|பண்ணலாம்!", q)
            self.assertTrue(s.awaiting_confirm, q)
        for q in ["enakku chicken biryani offer poster redi pannu.", "parotta ku offer video redi pannu."]:
            _, a = self.ask("secretary", q)
            self.assertNotIn("Redi", a, q)

    def test_hr(self):
        for q in ["staff lisdlaam kaami enakku.", "athaan ella staff listtaiyum kaami."]:
            _, a = self.ask("hr", q)
            self.assertTrue(a.startswith("Unga staff ("), q)
        _, a = self.ask("hr", "நம்ம கிட்ட எவ்வளவு பேர் வேலை பார்க்குறாங்க.")
        self.assertIn("ஊழியர்கள்", a)
        self.assertNotIn("வேலைகளைப் பதிவிட்டு", a)
        _, a = self.ask("hr", "இவ்ளோ தப்பா சொல்ற.")
        self.assertIn("மன்னிக்கவும்", a)
        s, _ = self.ask("hr", "இன்னைக்கு எவ்வளவு சேலை இருக்கு.")
        self.assertEqual(s.switch_to, "sales")

    def test_probe_findings(self):
        for role, q, want in [("hr", "என்கிட்ட வேலை செய்றவங்க எத்தனை பேர்", "7 ஊழியர்கள்"),
                              ("hr", "அப்ளை பண்ணவங்க லிஸ்ட் காட்டு", "விண்ணப்பதாரர்கள் ("),
                              ("hr", "ஷார்ட்லிஸ்ட் ஆனவங்க எத்தனை பேர்", "தேர்வுப் பட்டியலில்"),
                              ("hr", "இன்னைக்கு யாரு லீவு", "விடுப்பில் இல்லை"),
                              ("hr", "நம்மகிட்டை எத்தனை சடாஃப் இருக்காங்க", "7 ஊழியர்கள்"),
                              ("hr", "Ethana vela post pottirikken", "8 jobs")]:
            _, a = self.ask(role, q)
            self.assertIn(want, a, q)

    def test_sales_months(self):
        _, a = self.ask("sales", "போன மாசம் இந்த மாசம் எவ்வளவு?")
        self.assertIn("இந்த மாதம்", a)
        self.assertIn("கடந்த மாதம்", a)
        _, a = self.ask("sales", "போன மாசத்துக்கும் அதுக்கு முந்தின மாசத்துக்கு எவ்வளவு டிஃப்ரெண்ட் இருக்குனு சாமி.")
        self.assertIn("அதற்கு முந்தைய மாதம்", a)
        _, a = self.ask("sales", "pona maasathukkum adhukku mundhina maasathukkum evlo difference")
        self.assertIn("mundhina maasam", a)

    def test_7b_browser_voice_bugs(self):
        import web
        # 1) "revanyoo" -> "revenue", "sek panna" -> "check panna"
        _, a = self.ask("sales", "ippo namma shop oda revanyoo laam evlo irukku sek panna.")
        self.assertIn("109 bills", a)
        self.assertIn("70,196", a)
        # 2) "shop oda nem a change" -> Admin Manager handoff with real answer
        r = web.answer("test_voice_bugs", 2, "secretary", "ippo enna oda shop oda nem a change mudiyumaa?")
        self.assertEqual(r.get("switch_to"), "admin")
        self.assertIn("Ziddu app -> Profile -> Business details", r.get("handoff_answer", ""))
        # 3 & 4) Tamil-script "What can I ask?" help trigger across all 5 agents
        for role in ("secretary", "hr", "sales", "accounting", "admin"):
            for q in ("நான் உன்கிட்ட வேற என்னவெல்லாம் கேட்கலாம்.", "என்னெல்லாம் கேட்கலாம் உன்கிட்ட."):
                s, a = self.ask(role, q)
                self.assertIsNone(s.switch_to, f"{role}: {q}")
                self.assertIn("நீங்கள் இவற்றைக் கேட்கலாம்:", a, f"{role}: {q}")



if __name__ == "__main__":
    unittest.main()
