"""Tests for tanglish_normalizer.py and the unrecognized-question log.

    python tests\\test_tanglish_normalizer.py

The normalizer tests need nothing else. The end-to-end tests read ziddu_db (vendor 2) like tests/test_edge_cases.py
and change nothing in it. The unrecognized log is written to a temp file, never logs/unrecognized_tanglish.jsonl.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

LOG = os.path.join(tempfile.gettempdir(), "slm_unrecognized_test.jsonl")
os.environ["SLM_UNRECOGNIZED_LOG"] = LOG
os.environ["SLM_NAMES_FILE"] = os.path.join(tempfile.gettempdir(), "slm_test_names.json")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import secretary as S  # noqa: E402
import tanglish_normalizer as T  # noqa: E402


class TestNormalize(unittest.TestCase):
    def test_sample_phrases(self):
        self.assertEqual(T.normalize("inniku galla evlo aachu"), "inniku sales how much aachu")
        self.assertEqual(T.normalize("kadai la ethana aalu irukanga"), "kadai la ethana staff irukanga")
        self.assertEqual(T.normalize("sambalam evlo pending"), "salary how much pending")
        self.assertEqual(T.normalize("biriyani ku thallupadi poster podu"), "biryani ku discount poster podu")

    def test_money_words(self):
        for w in ("kalla", "galla", "kaasu", "vasool", "varumanam", "Galla"):
            self.assertEqual(T.normalize(f"inniku {w}"), "inniku sales", w)
        self.assertEqual(T.normalize("enna vikka"), "enna sold")
        self.assertEqual(T.normalize("adhigam vithathu"), "adhigam sold")

    def test_staff_words(self):
        for w in ("aalu", "aalunga", "paiyan"):
            self.assertIn("staff", T.normalize(f"ethana {w} irukanga"), w)
        self.assertEqual(T.normalize("ethana per velaikku irukanga"), "ethana per staff irukanga")
        self.assertEqual(T.normalize("kooli kuduthachu"), "salary kuduthachu")
        self.assertEqual(T.normalize("raashid leaveu"), "raashid leave")
        self.assertEqual(T.normalize("yaaru varala"), "yaaru absent")

    def test_menu_and_offer_words(self):
        self.assertEqual(T.normalize("saapadu list"), "food list")
        self.assertEqual(T.normalize("dosa thooku"), "dosa remove")
        self.assertEqual(T.normalize("pudu dish"), "new dish")
        self.assertEqual(T.normalize("puthu dish"), "new dish")
        self.assertEqual(T.normalize("dosa ku 10% kurai"), "dosa ku 10% discount")
        self.assertEqual(T.normalize("vilai kurainjathu"), "vilai kurainjathu")        # "became cheaper": not an offer

    def test_voice_to_text_spellings(self):
        self.assertEqual(T.normalize("briyani evlo"), "biryani how much")
        self.assertEqual(T.normalize("biriyani vilai"), "biryani vilai")
        self.assertEqual(T.normalize("panipuri poster"), "pani poori poster")
        self.assertEqual(T.normalize("paanipuri"), "pani poori")
        self.assertEqual(T.normalize("masal dosa vilai"), "masala dosa vilai")
        for w in ("evlo", "evvalavu", "yevlo"):
            self.assertEqual(T.normalize(f"dosa {w}"), "dosa how much", w)

    def test_words_are_whole_words_only(self):
        self.assertEqual(T.normalize("galaxy biryani"), "galaxy biryani")             # "gala" inside a word
        self.assertEqual(T.normalize("chicken 65"), "chicken 65")
        self.assertEqual(T.normalize(""), "")

    def test_tamil_script_is_untouched(self):
        self.assertEqual(T.normalize("இன்று விற்பனை எவ்வளவு"), "இன்று விற்பனை எவ்வளவு")

    def test_tamil_script_tanglish_from_voice(self):
        # Whisper (language="ta") writes Tanglish in Tamil script: English words in it make it Latin Tanglish
        f = T.from_tamil_script
        self.assertEqual(f("எனக்கு ஆஃபர் போஸ்ட் கிரியேட் பண்ணு"), "enakku offer poster create pannu")
        self.assertEqual(f("இன்னிக்கு சேல்ஸ் எவ்வளவு"), "inniku sales evlo")
        self.assertEqual(f("ஸ்டாஃப் லிஸ்ட் காட்டு"), "staff list kaattu")
        self.assertEqual(f("பிரியாணிக்கு 20 பர்சென்ட் ஆஃபர் வீடியோ போடு"), "biryani ku 20% offer video podu")
        self.assertEqual(f("ஜாப் போஸ்ட் போடு"), "job post podu")                  # a job post is not a poster
        # pure Tamil is left for the Tamil rules (and answered in Tamil)
        self.assertEqual(f("இன்று விற்பனை எவ்வளவு"), "இன்று விற்பனை எவ்வளவு")
        self.assertEqual(f("சம்பளம் எவ்வளவு"), "சம்பளம் எவ்வளவு")
        self.assertEqual(f("inniku sales evlo"), "inniku sales evlo")

    def test_misheard_media_words(self):
        # Whisper's phonetic mishearings of offer / poster / video / create, in a media request
        f = T.from_tamil_script
        self.assertEqual(f("அவ்வார் கோஷ்ட்டு கிரியேட் பண்ணு"), "offer poster create pannu")
        self.assertEqual(f("எனக்கு ஆத்திற்கு போஷ்ட்டு போடு"), "enakku offer poster podu")
        self.assertEqual(f("பிரியாணிக்கு 20 பர்சென்ட் அவ்வார் வீடியோ போடு"), "biryani ku 20% offer video podu")
        self.assertEqual(f("ஆஃபர் போஸ்ட் கிரியேட் பண்ணு"), "offer poster create pannu")
        self.assertEqual(f("எனக்கு அவ்வர் விடியோ கிரியேட் பண்ணு"), "enakku offer video create pannu")
        # heard in the fast (greedy) decoder: the Arabic "ف" for f, "போஷ்ட்ர", "பிரியானைக்கு", "இனிக்கு"
        self.assertEqual(f("பிரியானைக்கு 20% ஆفர் போஷ்ட்ர போடு"), "biryani ku 20% offer poster podu")
        self.assertEqual(f("இனிக்கு சேல்ஸ் எவ்வளவு"), "inniku sales evlo")
        self.assertEqual(f("இன்று காப்பிற்குப் போடு"), "inniku offer podu")
        # a sound-alike alone (no media request around it) is left as Tamil
        self.assertEqual(f("கோஷ்ட்டு"), "கோஷ்ட்டு")
        self.assertEqual(f("அவன் ஓவர் ஆ பேசுறான்"), "அவன் ஓவர் ஆ பேசுறான்")
        self.assertEqual(f("ஜாப் போஸ்ட் போடு"), "job post podu")

    def test_misheard_words_reach_the_media_intent(self):
        import media_bridge as M
        cmd = M.parse_media_command("பிரியாணிக்கு 20 பர்சென்ட் அவ்வார் கோஷ்ட்டு போடு")
        self.assertEqual((cmd["kind"], cmd["dish"], cmd["discount"]), ("poster", "Biryani", 20.0))
        cmd = M.parse_media_command("பிரியாணிக்கு 20 பர்சென்ட் அவ்வார் வீடியோ கிரியேட் பண்ணு")
        self.assertEqual((cmd["kind"], cmd["dish"], cmd["discount"]), ("video", "Biryani", 20.0))
        self.assertTrue(M.starts_guided_offer("அவ்வார் கோஷ்ட்டு கிரியேட் பண்ணு"))

    def test_spoken_sound_alikes_latin(self):
        p = T.phonetic
        for q in ("yattana", "ethana", "ethna", "eththana", "yettana"):
            self.assertEqual(p(f"{q} applicants"), "ethana applicants", q)
        for q in ("birukavu", "irukanga", "irukagaa", "irukaanga"):
            self.assertEqual(p(f"applicants ethana {q}"), "applicants ethana irukanga", q)
        self.assertEqual(p("yattana pedu"), "ethana peru")
        self.assertEqual(p("ethana peru"), "ethana peru")
        self.assertEqual(p("yattana pedu irukanga"), "ethana staff irukanga")       # people "there" = the staff
        self.assertEqual(p("ethana peru irukku"), "ethana staff irukanga")
        self.assertEqual(p("ethana applicants irukanga"), "ethana applicants irukanga")
        for q in ("ni yari", "nee yru", "nee yaaru", "Ni yari?"):
            self.assertEqual(p(q).lower(), "nee yaaru" + ("?" if q.endswith("?") else ""), q)
        for q in ("innu yarum vanthu varugira", "innu yaaru varala", "inniku yaarum varala", "enna yaaru varala"):
            self.assertEqual(p(q), "inniku yaaru varala", q)
        for q in ("inikkum", "inikku", "innikum"):                                    # heard by the medium model
            self.assertEqual(p(f"{q} sales evlo"), "inniku sales evlo", q)
        for q in ("namagite", "namma kitta", "enga kitta", "nammakitta"):
            self.assertEqual(p(f"{q} ethana staff"), "enga kitta ethana staff", q)

    def test_spoken_sound_alikes_tamil_script(self):
        p = T.phonetic
        for q in ("எத்தனை பேரு இருக்காங்க", "எத்தனை பேர்யிருக்காங்க", "எத்தனை பேர் இருக்காங்க"):
            self.assertEqual(p(q), "எத்தனை ஊழியர்கள்", q)
        for q in ("நீ யாரு", "நியாரு", "மியாரு", "நீ யாரு?"):
            self.assertTrue(p(q).startswith("நீ யார்"), q)
        for q in ("இன்றுக்கு யார் வரலை", "இன்று யாரும் வரலேன்", "எனக்கு யார வரவல்லை", "இன்னிக்கு யாரு வரல"):
            self.assertEqual(p(q), "இன்று யார் வரவில்லை", q)
        self.assertEqual(p("நம்ம கிட்ட"), "எங்களிடம்")

    def test_fuzzy_keywords_and_what_is_left_alone(self):
        p = T.phonetic
        self.assertEqual(p("inniku saeles evlo"), "inniku sales evlo")
        self.assertEqual(p("pendng bills evlo"), "pending bills evlo")
        self.assertEqual(p("attendence kaattu"), "attendance kaattu")
        self.assertEqual(p("aplicants evlo"), "applicants evlo")
        self.assertEqual(p("subscripton enna"), "subscription enna")
        # dish names, people's names, short words and plain Tamil are never "corrected"
        self.assertEqual(p("chicken biriyani vilai"), "chicken biriyani vilai")
        self.assertEqual(p("Tawfeeq leave ah"), "Tawfeeq leave ah")
        self.assertEqual(p("dosa irukka"), "dosa irukka")
        self.assertEqual(p("evlo dishes irukku"), "evlo dishes irukku")
        self.assertEqual(p("இன்று விற்பனை எவ்வளவு"), "இன்று விற்பனை எவ்வளவு")
        self.assertEqual(p("Arun salary", fuzzy=False), "Arun salary")

    def test_whisper_loops_are_rejected(self):
        import voice_stt as V
        for loop in ("டிக்ஜின்னிவின்னிவின்னிவின்னிவின்னி", "na na na na na na na", "enna enna enna enna enna enna",
                     "வின்னி வின்னி வின்னி வின்னி"):
            self.assertTrue(V._looping(loop), loop)
        for real in ("inniku sales evlo", "yaaru yaaru leave", "biryani ku 20% offer poster podu", "எத்தனை ஊழியர்கள்",
                     "Rs.100000 salary", "இன்று யார் வரவில்லை"):
            self.assertFalse(V._looping(real), real)

    def test_media_bridge_reads_tamil_script_tanglish(self):
        import media_bridge as M
        cmd = M.parse_media_command("பிரியாணிக்கு 20 பர்சென்ட் ஆஃபர் வீடியோ போடு")
        self.assertEqual((cmd["kind"], cmd["dish"], cmd["discount"]), ("video", "Biryani", 20.0))
        self.assertTrue(M.starts_guided_offer("எனக்கு ஆஃபர் கிரியேட் பண்ணு"))

    def test_routing_copy_keeps_native_words(self):
        # words the rules already understand are not rewritten on the routing copy; dish spellings stay as typed
        self.assertEqual(T.normalize("inniku galla evlo aachu", for_routing=True), "inniku sales evlo aachu")
        self.assertEqual(T.normalize("briyani evvalavu", for_routing=True), "briyani evvalavu")
        self.assertEqual(T.normalize("dosa thooku", for_routing=True), "dosa thooku")
        self.assertEqual(T.normalize("sambalam evlo pending", for_routing=True), "salary evlo pending")

    def test_terms(self):
        self.assertEqual(T.terms("inniku galla evlo aachu"), {"sales", "how much"})
        self.assertEqual(T.terms("ethana paiyan velaikku irukanga"), {"staff"})
        self.assertEqual(T.terms("dosa ku 10% kurai"), {"discount"})


class TestUnrecognizedLog(unittest.TestCase):
    def setUp(self):
        if os.path.exists(LOG):
            os.remove(LOG)

    def lines(self):
        if not os.path.exists(LOG):
            return []
        with open(LOG, encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]

    def test_fallback_is_logged_with_only_the_four_fields(self):
        refusal = S.L.MSG["refusal_sales"][S.L.TANGLISH]
        self.assertTrue(S.log_unrecognized("sales", "kadai pakkam enna nadakkudhu", refusal))
        (e,) = self.lines()
        self.assertEqual(set(e), {"timestamp", "role", "lang", "query"})
        self.assertEqual((e["role"], e["query"]), ("sales", "kadai pakkam enna nadakkudhu"))

    def test_real_answers_are_not_logged(self):
        self.assertFalse(S.log_unrecognized("sales", "inniku sales evlo", "Inniku: Rs.1,200 (4 bills)."))
        self.assertEqual(self.lines(), [])

    def test_personal_data_is_masked(self):
        refusal = S.L.MSG["refusal_hr"][S.L.EN]
        S.log_unrecognized("hr", "call 98765 43210 or mail raj@example.com https://x.y/z", refusal)
        q = self.lines()[0]["query"]
        for secret in ("98765", "43210", "raj@example.com", "https://x.y/z"):
            self.assertNotIn(secret, q)
        self.assertIn("<number>", q)
        self.assertIn("<email>", q)

    def test_every_role_logs_its_fallback(self):
        for role in ("secretary", "hr", "sales", "accounting", "admin"):
            self.assertTrue(S.log_unrecognized(role, "xyz", S.L.MSG[f"refusal_{role}"][S.L.EN]), role)
        self.assertEqual([e["role"] for e in self.lines()], ["secretary", "hr", "sales", "accounting", "admin"])


class TestEndToEnd(unittest.TestCase):
    """vendor 2 in ziddu_db, read only."""

    def ask(self, role, q):
        s = S.Secretary(2, role)
        return s.ask(q), s

    def test_galla_is_sales(self):
        a, s = self.ask("sales", "inniku galla evlo aachu")
        self.assertIn("Inniku", a)
        self.assertNotIn("Mannikkavum", a)

    def test_aalu_is_staff_in_hr(self):
        a, s = self.ask("hr", "kadai la ethana aalu irukanga")
        self.assertRegex(a, r"\d+ staff")
        self.assertIsNone(s.switch_to)

    def test_sambalam_is_salary(self):
        a, s = self.ask("accounting", "sambalam evlo pending")
        self.assertIn("baaki", a)

    def test_thallupadi_poster_keeps_the_dish(self):
        a, s = self.ask("secretary", "biriyani ku thallupadi poster podu")
        self.assertNotIn("Thallupadi", a)
        f = s.form_data or {}
        self.assertEqual(f.get("form_type"), "offer_media")
        s.media_flow.cancel()

    def test_refusal_is_logged_live(self):
        if os.path.exists(LOG):
            os.remove(LOG)
        a, s = self.ask("sales", "oru kavithai ezhudhu")       # a poem: off topic, refused
        self.assertTrue(a.startswith(S.L.MSG["refusal_sales"][S.L.TANGLISH][:30]) or "Mannikkavum" in a, a)
        with open(LOG, encoding="utf-8") as f:
            self.assertIn("oru kavithai ezhudhu", f.read())



class TestCleanTyping(unittest.TestCase):
    """Typos, Tamil case endings and run-together words are cleaned before any intent or lookup."""

    def test_typos(self):
        for bad, good in [("vidoe", "video"), ("vedio", "video"), ("postar", "poster"), ("pster", "poster"),
                          ("offr", "offer"), ("ofer", "offer"), ("briyani", "biryani"), ("brinji", "biryani"),
                          ("chiken", "chicken"), ("masla", "masala"), ("dosai", "dosa"), ("parota", "parotta"),
                          ("sambalm", "sambalam"), ("attendnce", "attendance"), ("pendng", "pending"), ("Vidoe", "Video")]:
            self.assertEqual(T.clean_typing(bad), good, bad)

    def test_case_endings(self):
        own = {"arun", "raja", "rif", "chandrakala"}
        for text, want in [("briyanikuu", "biryani kuu"), ("Arunkuu salary", "Arun kuu salary"),
                           ("Arunukku", "Arun ukku"), ("Rajaoda", "Raja oda"), ("menula", "menu la"),
                           ("dosaikku offer", "dosa kku offer"), ("parottaa", "parotta"), ("Rifkku", "Rif kku")]:
            self.assertEqual(T.clean_typing(text, own), want, text)

    def test_words_typed_together(self):
        self.assertEqual(T.clean_typing("chikenbriyani ku postar"), "chicken biryani ku poster")
        self.assertEqual(T.clean_typing("masaladosaikku"), "masala dosa kku")

    def test_never_changed(self):
        own = {"chandrakala", "biriyani"}
        for text in ("masala dosa", "Chandrakala salary", "pannum", "irukku", "naanum varen", "Chicken biriyani",
                     "kadai address", "Mushroom Kulfi"):
            self.assertEqual(T.clean_typing(text, own), text, text)

    def test_vendor_spelling_is_kept(self):
        self.assertEqual(T.clean_typing("Veg biriyani price", {"biriyani"}), "Veg biriyani price")
        self.assertEqual(T.clean_typing("Veg biriyani price"), "Veg biryani price")


class TestVoiceRepair(unittest.TestCase):
    """Tamil speech-to-text mishearings -> the Tanglish that was said; plain Tamil is never touched."""

    def test_screenshot_mishearings(self):
        for heard, said in [("செய்து ஆயிருக்கும்னு சொல்லுவாஸ்டு", "sales evlo aayirukku sollu"),
                            ("ஆமாம் போடலாம் எந்த மாதிரியை", "offer podalam entha maathiri"),
                            ("பாய் சொல்லலாம்", "idea sollalam"),
                            ("யார் யாரெல்லாம் அப்படியே காண் சொல்ல முடியுமா", "yaar yaar ellaam irukkaanga list sollu")]:
            self.assertEqual(T.repair_voice(heard), said, heard)

    def test_offer_post_becomes_poster(self):
        self.assertEqual(T.from_tamil_script("ஆஃப் போஸ்ட் போடலாம்"), "offer poster podalam")
        self.assertEqual(T.from_tamil_script("ஆப் போஸ்ட் போடலாம்"), "offer poster podalam")

    def test_plain_tamil_untouched(self):
        for t in ["நான் வேலை செய்து முடித்தேன்", "இன்று விற்பனை எவ்வளவு", "சாம்பார் போடலாம்", "எந்த மாதிரி உணவு",
                  "ஆமாம்", "பாய் வாங்கணும்", "யார் வந்தார்கள்"]:
            self.assertEqual(T.repair_voice(t), t, t)
            self.assertEqual(T.from_tamil_script(t), t, t)

    def test_latin_untouched(self):
        self.assertEqual(T.repair_voice("inniku sales evlo"), "inniku sales evlo")

    def test_loanwords_still_work(self):
        self.assertEqual(T.from_tamil_script("எனக்கு ஆஃபர் போஸ்ட் கிரியேட் பண்ணு"), "enakku offer poster create pannu")


if __name__ == "__main__":
    unittest.main(verbosity=2)
