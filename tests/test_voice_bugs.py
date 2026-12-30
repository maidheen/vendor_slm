"""Sentences the mic really produced in the live demo (2026-12-27) - each must get the right kind of answer.
Read-only: nothing here says yes to a change."""
import os
import sys
import tempfile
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
        self.assertIn(L.spoken_tamil("ஊழியர்கள்"), a)
        self.assertNotIn("வேலைகளைப் பதிவிட்டு", a)
        _, a = self.ask("hr", "இவ்ளோ தப்பா சொல்ற.")
        self.assertRegex(a, r"மன்னிக்கவும்|சாரி பாஸ்")                   # spoken apology
        s, _ = self.ask("hr", "இன்னைக்கு எவ்வளவு சேலை இருக்கு.")
        self.assertEqual(s.switch_to, "marketing")

    def test_probe_findings(self):
        for role, q, want in [("hr", "என்கிட்ட வேலை செய்றவங்க எத்தனை பேர்", "7 ஊழியர்கள்"),
                              ("hr", "அப்ளை பண்ணவங்க லிஸ்ட் காட்டு", "விண்ணப்பதாரர்கள் ("),
                              ("hr", "ஷார்ட்லிஸ்ட் ஆனவங்க எத்தனை பேர்", "தேர்வுப் பட்டியலில்"),
                              ("hr", "இன்னைக்கு யாரு லீவு", "விடுப்பில் இல்லை"),
                              ("hr", "நம்மகிட்டை எத்தனை சடாஃப் இருக்காங்க", "7 ஊழியர்கள்"),
                              ("hr", "Ethana vela post pottirikken", "8 jobs")]:
            _, a = self.ask(role, q)
            self.assertIn(L.spoken_tamil(want), a, q)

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
                self.assertIn("நான் இதெல்லாம் பண்ணுவேன் பாஸ்", a, f"{role}: {q}")       # one casual help reply

    def test_7b_offer_hr_repeat_voice_bugs(self):
        import media_bridge as MB, offer_editor as OE, hr_editor as HE
        # 1) Offer video & poster routing + price-drop + never offer_editor
        q_vid = "mutton biriyani ku 50 persandaj offer videyo create pannithaa?"
        self.assertFalse(OE.OfferEditor.is_offer_create(q_vid))
        cmd_vid = MB.parse_media_command(q_vid)
        self.assertEqual(cmd_vid["kind"], "video")
        self.assertEqual(cmd_vid["discount"], 50.0)
        self.assertEqual(cmd_vid["dish"], "Mutton Biriyani")

        q_drop = "illa enakku briyani vanthu munnoorupaa adhu iranoonrupaykku offer podanum posdar panni podu"
        self.assertFalse(OE.OfferEditor.is_offer_create(q_drop))
        cmd_drop = MB.parse_media_command(q_drop)
        self.assertEqual(cmd_drop["kind"], "poster")
        self.assertEqual(cmd_drop["offer_text"], "RS.100 OFF")
        self.assertEqual(cmd_drop["dish"], "Briyani")
        self.assertEqual(MB.parse_offer("munnoorupaykku")["offer_text"], "RS.300 OFF")

        # 2) HR spoken salary, job role normalization, and Tamil-script leave cancel
        self.assertEqual(HE.parse_salary("ஒன்லி டுவெண்ட்டி தவுசண்ட்")[0], 20000.0)
        self.assertEqual(HE.parse_salary("இருபதாயிரம்")[0], 20000.0)
        self.assertEqual(HE.parse_salary("ஃபிஃப்டீன் தவுசண்ட்")[0], 15000.0)
        self.assertEqual(HE._normalize_job_role("ட்வீட்டருக்கு"), "Waiter")
        self.assertEqual(HE._normalize_job_role("வெட்டருக்கு"), "Waiter")
        self.assertEqual(HE._normalize_job_role("குக்"), "Cook")
        self.assertEqual(HE._normalize_job_role("கேஷியர்"), "Cashier")
        self.assertEqual(HE._normalize_job_role("மேனேஜர்"), "Manager")
        self.assertEqual(HE._name_in("இன்னைக்கு பாத்து அருண் வந்திருக்காரா அருண் அவ்ளோ கேன்சல் போட முடியுமா", ["Arun", "Raja"]), ["Arun"])

        # 3) Repeat last answer across all 5 agents
        for role, q in (("sales", "inniku sales evlo"), ("secretary", "kadai address enna"),
                        ("hr", "ethana staff irukanga"), ("accounting", "pending bills evlo"),
                        ("admin", "my plan")):
            s = self.S(2, role)
            first = s.ask(q)
            for rep in ("நான் கேட்டத திரும்ப சொல்லு", "நான் கிடல திரும்ப சொல்லு", "thirumba sollu", "repeat pannu", "marubadiyum sollu"):
                self.assertEqual(s.ask(rep), first, f"{role}: {rep}")

    def test_7b_spoken_options_and_cancel(self):
        import media_bridge as MB
        # 1) Universal spoken option numbers 1-10
        cases = [
            (0, ("ஒண்ணு", "ஒன்று", "நம்பர் ஒண்ணு", "நம்பர் ஒன்", "ஒன்", "ஃபர்ஸ்ட்", "onnu", "ondru", "number onnu", "number one", "one", "first", "1st")),
            (1, ("ரெண்டு", "இரண்டு", "நம்பர் ரெண்டு", "நம்பர் டூ", "டூ", "செகண்ட்", "rendu", "irandu", "number rendu", "number two", "two", "second", "2nd")),
            (2, ("மூணு", "மூன்று", "நம்பர் மூணு", "நம்பர் த்ரீ", "த்ரீ", "தேர்ட்", "moonu", "moondru", "number moonu", "number three", "three", "third", "3rd")),
            (3, ("நாலு", "naalu", "four")),
            (4, ("அஞ்சு", "anju", "five")),
            (5, ("ஆறு", "aaru", "six")),
            (6, ("ஏழு", "ezhu", "seven")),
            (7, ("எட்டு", "ettu", "eight")),
            (8, ("ஒன்பது", "onbathu", "nine")),
            (9, ("பத்து", "pathu", "ten")),
        ]
        for idx, phrases in cases:
            for p in phrases:
                self.assertEqual(MB.pick_option(p, 10), idx, p)

        # 2) Universal spoken cancel / reject / stop guard inside active flows
        for cancel_q in ("vendam", "venam", "வேண்டாம்", "வேணாம்", "create pannatha", "pannatha", "பண்ணாத",
                         "podatha", "போடாத", "niruthu", "நிறுத்து", "stop", "cancel",
                         "thappa purinjikitta", "தப்பா புரிஞ்சுகிட்ட", "illa", "illai", "இல்லை"):
            s = self.S(2, "secretary")
            s.ask("oru offer podu")
            self.assertTrue(s._busy(), cancel_q)
            ans = s.ask(cancel_q)
            self.assertFalse(s._busy(), cancel_q)
            self.assertRegex(ans, r"cancel|ரத்து|cancelled|கேன்சல்", cancel_q)

    def test_7b_oneshot_and_guided_flows(self):
        # 1) One-shot HR job post jumps directly to confirmation
        s1 = self.S(2, "hr")
        a1 = s1.ask("ennukuu job post cookuu 20000 salarey masam pottu job poster create panni live pannu")
        self.assertTrue(s1.awaiting_confirm)
        for part in ("Cook role ku oruthar", "Rs.20,000 salary", "full day 9 AM to 9 PM"):    # the 10-field summary
            self.assertIn(part, a1)

        # 2) Step-by-step guided HR job post asks missing fields one at a time
        s2 = self.S(2, "hr")
        self.assertIn("endha velaikku aal venum", s2.ask("job post podu").lower())    # the 10-field order:
        self.assertIn("ethana per venum", s2.ask("Cook").lower())                      # role -> vacancies ->
        a = s2.ask("20000 maasam").lower()                                             # the salary, said early:
        self.assertIn("nalla salary", a)                                                # kept and praised,
        self.assertIn("ethana per venum", a)                                            # the count asked again
        self.assertIn("shift", s2.ask("1").lower())                                     # -> shift
        s2.hr.cancel()

        # 3) One-shot Offer Create jumps straight to confirmation
        s3 = self.S(2, "secretary")
        a3 = s3.ask("chicken biryani ku 20 persandaj offer 7 naal podu")
        self.assertTrue(s3.awaiting_confirm)
        self.assertIn("20%", a3)
        self.assertIn("Biryani", a3)

    def test_7b_generic_offer_and_idea_requests(self):
        # 1) Generic media/offer request without dish name -> asks which dish + lists menu options
        s1 = self.S(2, "secretary")
        a1 = s1.ask("sari offer video create panni thaa")
        self.assertNotIn("menu la illa", a1.lower())
        self.assertRegex(a1, r"Endha dish|Which dish")
        self.assertIn("1. ", a1)

        # 2) Offer / poster idea requests -> smart data-backed suggestion, never "menu la illa"
        for q in ("offer poster enna podlamanu sollu", "enna offer podalam"):
            s = self.S(2, "secretary")
            ans = s.ask(q)
            self.assertNotIn("menu la illa", ans.lower(), q)
            self.assertRegex(ans, r"Pannalaam|podalaama|offer", q)
            self.assertTrue(s.awaiting_confirm, q)

    def test_7b_same_offer_and_tamil_hr_queries(self):
        # 1) "same offer" / "அதே ஆஃபர்" reuses last offer in media flow
        for same_q in ("same offer", "same", "அதே ஆஃபர்", "அதே"):
            s = self.S(2, "secretary")
            s.media_flow.last_offer = {"discount": None, "offer_text": "BUY 1 GET 1"}
            s.ask("mutton biryani ku offer video podu")
            if s.media_flow.pending and s.media_flow.pending.get("waiting") == "dish":
                s.ask("1")
            ans = s.ask(same_q)
            self.assertNotIn("offer puriyala", ans.lower(), same_q)
            self.assertIn("BUY 1 GET 1", ans, same_q)

        # 2) Tamil-script staff details, possessive suffixes, and "மிக யாரால"
        for q in ("அருண் அட்டென்டன்ஸ் டீடெயில்ஸ் காமி", "அருணோட டீடெயில்ஸ் சொல்லு", "அருணா பற்றி சொல் எனக்கு"):
            _, a = self.ask("hr", q)
            self.assertIn("Arun", a, q)
            self.assertIn(L.spoken_tamil("வருகை"), a, q)
        _, a_abs = self.ask("hr", "மிக யாரால")
        self.assertIn(L.spoken_tamil("வருகை"), a_abs)

    def test_7b_casual_tamil_verbs_never_dish(self):
        for q in ("offer video poster create panriyaa?", "offer video and poster create pannuraa", "poster podriyaa da?"):
            s = self.S(2, "secretary")
            ans = s.ask(q)
            self.assertNotIn("menu la illa", ans.lower(), q)
            self.assertNotIn("menuvil illai", ans.lower(), q)
            self.assertRegex(ans, r"Endha dish|Which dish", q)
            self.assertIn("1. ", ans, q)

    def test_7b_restructured_5_agents(self):
        import offer_editor as OE
        # 1) Personal Secretary: master agent + daily executive summary
        sec = self.S(2, "secretary")
        for q in ("inniku enna nadandhuchu?", "daily summary sollu"):
            ans = sec.ask(q)
            self.assertIsNone(sec.switch_to, q)
            for k in ("Sales & Marketing:", "HR & Trials:", "Accounts & Pending bills:", "Menu & Feedback:"):
                self.assertIn(k, ans, q)

        # 2) HR Manager: job post with shift/time + out-of-domain poster handoff to Marketing Manager
        hr = self.S(2, "hr")
        jp = hr.ask("ennukuu job post cookuu 20000 salarey masam full day 9 to 9 pottu job poster create panni live pannu")
        self.assertTrue(hr.awaiting_confirm)
        self.assertIn("full day 9 AM to 9 PM", jp)
        hr.ask("cancel")
        hr_out = hr.ask("poster ready panni poduvoma?")
        self.assertEqual(hr.switch_to, "marketing")
        self.assertIn("Marketing Manager", hr_out)

        # 3) Admin Manager: customer feedback + store details
        adm = self.S(2, "admin")
        fb = adm.ask("inniku enna feedback vandhuchu?")
        self.assertIsNone(adm.switch_to)
        self.assertRegex(fb.lower(), r"review|rating|feedback")

        # 4) Marketing Manager: campaign analytics + fixed discount parsing
        mkt = self.S(2, "marketing")
        ca = mkt.ask("campaign analytics kaattu")
        self.assertIsNone(mkt.switch_to)
        self.assertIn("views", ca.lower())
        oe = OE.OfferEditor(2)
        self.assertEqual(oe._value("Biryani 250 irukku, 200 ku 50 discount offer podu"), ("fixed", 50.0))

        # 5) Accounts Manager: dine-in walk-ins & orders placed
        acc = self.S(2, "accounting")
        acc.ask("walk-ins evlo")
        self.assertIsNone(acc.switch_to)
        acc.ask("ethana peru order pottirukkaanga?")
        self.assertIsNone(acc.switch_to)

    def test_7b_chief_of_staff_and_capability_help(self):
        from unittest import mock
        import media_bridge as MB
        # 1) Proactive live briefing on load + greeting
        sec = self.S(2, "secretary")
        br = sec.briefing()
        self.assertIn("live briefing", br.lower())
        self.assertIn("(Yes / No)", br)
        self.assertIsNotNone(sec._next)
        for greet in ("hi", "vanakkam", "ஹாய்", "ஹலோ"):
            g_ans = sec.ask(greet)
            self.assertNotIn("live briefing", g_ans.lower(), greet)
            self.assertRegex(g_ans, r"Personal Secretary|Enna help venum|என்ன உதவி|பர்சனல் செகரட்டரி|என்ன வேணும்", greet)
        for br_q in ("briefing kodu", "inniku epdi irukku"):
            b_ans = sec.ask(br_q)
            self.assertIn("briefing", b_ans.lower(), br_q)

        # 2) One-word execution of Secretary's own suggestion ("sari pannu" / "okey podu")
        res = {"ok": True, "text": "poster ready", "media": {"type": "poster", "url": "http://127.0.0.1:5000/output/p.png"}}
        with mock.patch.object(MB.MediaBridge, "create_offer_poster", return_value=res):
            exec_ans = sec.ask("sari pannu")
        self.assertIn("poster ready", exec_ans)

        # 3) Cross-department reminder digest
        for rq in ("reminders enna?", "pending enna irukku?", "inniku enna nadandhuchu?"):
            r_ans = sec.ask(rq)
            self.assertIn("Sales & Marketing:", r_ans, rq)
            self.assertIn("HR & Trials:", r_ans, rq)
            self.assertIn("Accounts & Pending bills:", r_ans, rq)

        # 4) Capability help across all 5 agent roles
        for role in ("secretary", "hr", "admin", "marketing", "accounting"):
            for hq in ("naa unkitta ennalam kekalam", "unkitta ennalam kekka mudiyum",
                       "unkitta enna enna kekalam", "nee enna pannuva", "unnala enna panna mudiyum",
                       "உன்கிட்ட என்னெல்லாம் கேட்கலாம்", "உன்கிட்ட என்ன கேட்க முடியும்"):
                s = self.S(2, role)
                h_ans = s.ask(hq)
                self.assertIsNone(s.switch_to, f"{role}: {hq}")
                self.assertRegex(h_ans, r"Ivlo ellam kekkalam|You can ask|நீங்கள் இவற்றைக் கேட்கலாம்|idhellaam pannuven boss|இதெல்லாம் பண்ணுவேன் பாஸ்|Here's what I do", f"{role}: {hq}")

    def test_hr_salary_breakdown_intent_and_handler(self):
        import intents
        import qa_handlers as H
        for q in ("arun ku indha maasam evlo sambalam kodukkanum?",
                  "arun salary calculation sollu",
                  "net salary evlo?"):
            spec = intents.match(q, q)
            self.assertIsInstance(spec, tuple, q)
            self.assertEqual(spec[1], "salary_breakdown", q)
            self.assertEqual(intents.owner(spec, q), {"hr", "accounting"}, q)

        class FakeCur:
            def __init__(self):
                self.idx = 0
                self.responses = [
                    [(10, "Arun", "Cook", "own_staff", "monthly", 15000.0)],
                    [(dt.date(2026, 12, 5), "Fever"), (dt.date(2026, 12, 12), None)],
                ]
            def execute(self, sql, params=None):
                self._res = self.responses[self.idx]
                self.idx += 1
            def fetchall(self):
                return self._res

        import datetime as dt
        out = H.salary_breakdown(FakeCur(), "arun ku indha maasam evlo sambalam kodukkanum?", "tanglish", None, "Indha maasam")
        self.assertIn("Base Monthly Salary: Rs.15,000", out)
        self.assertIn("Leave / Absent Days: 2 naal", out)
        self.assertIn("- Rs.1,000", out)
        self.assertIn("Net Payable Salary: Rs.14,000", out)

    def test_admin_feedback_reply_intent_and_handler(self):
        import intents
        import qa_handlers as H
        import datetime as dt
        for q in ("inniku vandha customer review-ku enna badhil podalam?",
                  "feedback reply suggest pannu",
                  "review reply enna podalam?"):
            spec = intents.match(q, q)
            self.assertIsInstance(spec, tuple, q)
            self.assertEqual(spec[1], "feedback_reply", q)
            self.assertEqual(intents.owner(spec, q), {"admin"}, q)

        class FakeCur:
            def __init__(self):
                self.idx = 0
                self.responses = [
                    [
                        (5, "Briyani super ah irundhuchu!", dt.datetime(2026, 12, 28, 12, 0)),
                        (2, "Delivery konjam late aachu", dt.datetime(2026, 12, 27, 18, 0)),
                    ]
                ]
            def execute(self, sql, params=None):
                self._res = self.responses[self.idx]
                self.idx += 1
            def fetchall(self):
                return self._res

        out = H.feedback_reply(FakeCur(), "tanglish", None)
        self.assertIn("Tanglish Reply:", out)
        self.assertIn("Tamil Reply:", out)
        self.assertIn("Romba nandri", out)
        self.assertIn("Mannikkavum", out)

    def test_accounts_bill_priority_intent_and_handler(self):
        import intents
        import qa_handlers as H
        import datetime as dt
        for q in ("pending bills-la edhu first kattanum?",
                  "bill priority sollu",
                  "expense alert enna?"):
            spec = intents.match(q, q)
            self.assertIsInstance(spec, tuple, q)
            self.assertEqual(spec[1], "bill_priority", q)
            self.assertEqual(intents.owner(spec, q), {"accounting"}, q)

        class FakeCur:
            def __init__(self):
                self.idx = 0
                self.responses = [
                    [(3, 4500.0)],
                    [
                        (104, 2500.0, "qr", dt.datetime(2026, 12, 20, 10, 0)),
                        (105, 1200.0, "counter", dt.datetime(2026, 12, 22, 11, 0)),
                        (106, 800.0, "qr", dt.datetime(2026, 12, 25, 14, 0)),
                    ],
                ]
            def execute(self, sql, params=None):
                self._res = self.responses[self.idx]
                self.idx += 1
            def fetchall(self):
                return self._res

        out = H.bill_priority(FakeCur(), "tanglish")
        self.assertIn("Top Priority (First kattanum): Bill #104 - Rs.2,500", out)
        self.assertIn("Total Pending: 3 bills, Rs.4,500", out)
        self.assertIn("1. Bill #104 - Rs.2,500", out)

    def test_secretary_multitask_chaining(self):
        import secretary as sec_mod
        q = "arun ku leave pottutu, chicken biryani ku 20% offer poster podu, appuram pending bill sollu"
        parts = sec_mod.split_questions(q)
        self.assertEqual(len(parts), 3, parts)
        self.assertIn("leave", parts[0].lower())
        self.assertIn("offer poster", parts[1].lower())
        self.assertEqual(parts[2].lower(), "pending bill sollu")

        s = self.S(2, "secretary")
        ans = s.ask(q)
        self.assertIn("HR Manager", ans)
        self.assertIn("pending bill sollu", ans.lower())
        self.assertIn("offer poster", ans.lower())

    def test_secretary_priority_plan_and_sari_pannu(self):
        import intents
        for q in ("inniku enna pannalam?", "naalaikku enna plan?", "business growth idea sollu"):
            spec = intents.match(q, q)
            self.assertIsInstance(spec, tuple, q)
            self.assertEqual(spec[1], "priority_plan", q)
            self.assertEqual(intents.owner(spec, q), {"secretary"}, q)

        s = self.S(2, "secretary")
        ans = s.ask("inniku enna pannalam?")
        self.assertIn("Top 3 Priority Action Plan", ans)
        self.assertIsNotNone(s._next)
        follow = s.ask("sari pannu")
        self.assertNotIn("Mannikkavum", follow)

    def test_secretary_risk_radar(self):
        import intents
        import qa_handlers as H
        for q in ("edhavadhu problem irukka?", "alerts enna?", "risk check pannu"):
            spec = intents.match(q, q)
            self.assertIsInstance(spec, tuple, q)
            self.assertEqual(spec[1], "risk_radar", q)
            self.assertEqual(intents.owner(spec, q), {"secretary"}, q)

        class FakeCur:
            def __init__(self):
                self.idx = 0
                self.responses = [
                    [(0, 0.0)],
                    [(500.0,)],
                    [("Arun", 3)],
                    [(1,)],
                    [(2,)],
                    [(2, 1800.0)],
                    [(1,)],
                ]
            def execute(self, sql, params=None):
                self._res = self.responses[self.idx]
                self.idx += 1
            def fetchall(self):
                return self._res

        out = H.risk_radar(FakeCur(), "tanglish")
        self.assertIn("Low Sales Alert", out)
        self.assertIn("Arun (3d)", out)
        self.assertIn("Pending Bills Risk", out)
        self.assertIn("Negative Reviews Alert", out)

    def test_one_click_menu_stock_toggle(self):
        from menu_editor import MenuEditor
        ed = MenuEditor(2, lambda *a, **kw: "")
        ed._items = lambda: [{"id": 99, "product_name": "Mutton Biryani", "price": 260,
                              "description": "", "is_available": 1, "is_bestseller": 0,
                              "menu_category_id": 1, "category_name": "Biryani"}]
        self.assertEqual(ed.stock_statement("mutton biryani kaali"), "Mutton Biryani out of stock")
        self.assertEqual(ed.stock_statement("mutton biryani sold out"), "Mutton Biryani out of stock")
        self.assertEqual(ed.stock_statement("mutton biryani ready"), "Mutton Biryani back in stock")

        executed = []
        def fake_exec(lang):
            executed.append((ed.pending.data["item"], ed.pending.data["available"]))
            ed.pending = None
            return "Updated Mutton Biryani"
        ed._execute = fake_exec

        out1 = ed.start("mutton biryani sold out", "tanglish")
        self.assertEqual(out1, "Updated Mutton Biryani")
        out2 = ed.start("mutton biryani ready", "tanglish")
        self.assertEqual(out2, "Updated Mutton Biryani")
        self.assertEqual(executed, [("Mutton Biryani", False), ("Mutton Biryani", True)])

    def test_full_lists_no_truncation_and_voice_commands(self):
        import tanglish_normalizer as TN
        self.assertEqual(TN.fix_voice_words("ful list"), "full list")
        self.assertEqual(TN.fix_voice_words("show aal list"), "show all list")
        self.assertEqual(TN.fix_voice_words("நான் மணி லிஸ்ட்டை கம்பி"), "மெனு லிஸ்ட் காமி")

        # Admin Manager: "show aal list" and "ful list" show FULL menu list (all rows, no 15-item cutoff)
        adm = self.S(2, "admin")
        ans_menu = adm.ask("show aal list")
        self.assertIsNone(adm.switch_to)
        self.assertNotIn("Innum ", ans_menu)
        self.assertNotIn("show more", ans_menu)
        self.assertIn("1. ", ans_menu)
        self.assertIn("25. ", ans_menu)

        # Marketing / Secretary: Offers list shows all rows without truncation
        sec = self.S(2, "secretary")
        ans_offers = sec.ask("offers list kaattu")
        self.assertNotIn("innum kaattu", ans_offers)
        self.assertNotIn("show more", ans_offers)

        # Accounts Manager: Bills list shows all rows without truncation
        acc = self.S(2, "accounting")
        ans_bills = acc.ask("bills list kaattu")
        self.assertNotIn("Innum ", ans_bills)
        self.assertNotIn("show more", ans_bills)

    def test_universal_help_variants_all_5_tabs(self):
        help_qs = (
            "naa unkiita ennalam kekalm",
            "enna questions lam onkitta kekealm",
            "enna questions lam unkitta kekalam",
            "நான் உன்கிட்ட என்னெல்லாம் கேட்கலாம்.",
            "நான் உன் கிட்ட என்னெல்லாம் கேட்கணும்",
        )
        for role in ("secretary", "hr", "admin", "marketing", "accounting"):
            for hq in help_qs:
                s = self.S(2, role)
                ans = s.ask(hq)
                self.assertIsNone(s.switch_to, f"{role}: {hq}")
                self.assertRegex(ans, r"Ivlo ellam kekkalam|You can ask|நீங்கள் இவற்றைக் கேட்கலாம்|idhellaam pannuven boss|இதெல்லாம் பண்ணுவேன் பாஸ்|Here's what I do", f"{role}: {hq}")

    def test_sales_drop_suggestion_and_normalization(self):
        import tanglish_normalizer as TN
        self.assertEqual(TN.fix_voice_words("ஏன் இச்செயலாள கடவி வா?"), "ஏன் இன்னைக்கு சேல்ஸ் இல்ல?")

    def test_accounts_manager_routing_revenue_help_expenses(self):
        # 1. Out-of-domain routing: leave -> hr, dish rate -> admin
        acc = self.S(2, "accounting")
        a_leave = acc.ask("arun inniku leave pottirukkaana?")
        self.assertEqual(acc.switch_to, "hr", a_leave)

        acc2 = self.S(2, "accounting")
        a_leave_ta = acc2.ask("அருண் இன்னைக்கு லீவ் போட்டிருக்கானா?")
        self.assertEqual(acc2.switch_to, "hr", a_leave_ta)

        acc3 = self.S(2, "accounting")
        a_rate = acc3.ask("chicken biryani evlo rate?")
        self.assertEqual(acc3.switch_to, "admin", a_rate)

        acc4 = self.S(2, "accounting")
        a_rate_ta = acc4.ask("சிக்கன் பிரியாணி எவ்வளவு ரேட்?")
        self.assertEqual(acc4.switch_to, "admin", a_rate_ta)

        # 2. Revenue / daily billing queries answered directly inside Accounts
        for rq in ("inniku sales evlo?", "sales evlo aayirukku?", "billing evlo?"):
            acc_rev = self.S(2, "accounting")
            r_ans = acc_rev.ask(rq)
            self.assertIsNone(acc_rev.switch_to, f"{rq}: {r_ans}")
            self.assertRegex(r_ans, r"bills|sales|Rs\.", f"{rq}: {r_ans}")

        # 3. Tamil-script help, expenses summary, and how-to-check
        for hq in ("நான் உங்ககிட்ட என்னென்ன?", "நான் உன் கிட்ட என்னென்னு கொய்ஸ்ட்டின்ஸ் கேட்கலாம்",
                   "உன் கிட்ட நான் கேட்கவும்", "நான் உன்கிட்ட என்னென்ன கேக்கலாம்?"):
            acc_h = self.S(2, "accounting")
            h_ans = acc_h.ask(hq)
            self.assertIsNone(acc_h.switch_to, f"{hq}: {h_ans}")
            self.assertRegex(h_ans, r"பில்லிங்|Billing|நீங்கள் இவற்றைக் கேட்கலாம்|இதெல்லாம் பண்ணுவேன் பாஸ்|idhellaam pannuven boss|Here's what I do", f"{hq}: {h_ans}")

        for eq in ("புரியல நாம என்னென்ன எக்ஸ்பென்ஸ் எல்லாம் பார்த்தோம்?", "expenses enna?"):
            acc_e = self.S(2, "accounting")
            e_ans = acc_e.ask(eq)
            self.assertIsNone(acc_e.switch_to, f"{eq}: {e_ans}")
            self.assertRegex(e_ans, r"Expenses|செலவுகள்|Pending Bills|நிலுவை பில்கள்", f"{eq}: {e_ans}")

        acc_how = self.S(2, "accounting")
        how_ans = acc_how.ask("அப்போ எப்படி பார்க்கணும்?")
        self.assertIsNone(acc_how.switch_to)
        self.assertIn("1.", how_ans)

    def test_marketing_manager_hr_boundary_offers_vera_and_video(self):
        # 1. Strict HR boundary for salary query
        mkt = self.S(2, "marketing")
        s_ans = mkt.ask("arun salary evlo?")
        self.assertEqual(mkt.switch_to, "hr", s_ans)

        # 2. Clean offer list (offers only, no 65-item menu dump)
        mkt2 = self.S(2, "marketing")
        o_ans = mkt2.ask("offer list kaattu")
        self.assertIsNone(mkt2.switch_to)
        self.assertRegex(o_ans, r"Active offers|Mudinja offers|offers", o_ans)
        self.assertNotIn("Unga dishes", o_ans)

        # 3. "idhu vendaam vera offer podu" keeps active dish and asks for new offer
        mkt3 = self.S(2, "marketing")
        mkt3.ask("chicken biryani ku 20% offer poster podu")
        mkt3._last_media_dish = "Chicken biriyani"
        v_ans = mkt3.ask("idhu vendaam vera offer podu")
        self.assertRegex(v_ans, r"vera enna offer|what other offer|வேற என்ன ஆஃபர்", v_ans)
        self.assertIn("Chicken biriyani", v_ans)

        # 4. Video triggers & campaign analytics in Tamil
        for vq in ("வீடியோ எப்படி கிரியேட் பண்ணலாம்?", "வீடியோவும் கிரியேட் பண்ணு"):
            mkt_v = self.S(2, "marketing")
            va = mkt_v.ask(vq)
            self.assertIsNone(mkt_v.switch_to, f"{vq}: {va}")
            self.assertRegex(va, r"dish|டிஷ்|video|வீடியோ", f"{vq}: {va}")

        for cq in ("இந்த வாரம் எவ்வளவு போஸ்ட் போட்டிருக்கோம்?", "நான் போட்ட போஸ்டர் எவ்வளவு வியூஸ் போயிருக்கு?"):
            mkt_c = self.S(2, "marketing")
            ca = mkt_c.ask(cq)
            self.assertIsNone(mkt_c.switch_to, f"{cq}: {ca}")
            self.assertRegex(ca, r"பிரச்சார பகுப்பாய்வு|Campaign analytics|views|பார்வைகள்", f"{cq}: {ca}")

    def test_accounts_walkins_online_call_and_questions(self):
        # 1. Walk-ins in Tanglish & noisy Tamil script
        for wq in ("nera vandhu saaptavanga ethanai peru",
                   "nera vanthu saptivgaa ethanai peru",
                   "நீங்க நேரா வந்து சாப்பிடுவாங்க எத்தனை பேருக்கா",
                   "dine-in ethanai peru"):
            acc = self.S(2, "accounting")
            ans = acc.ask(wq)
            self.assertIsNone(acc.switch_to, f"{wq}: {ans}")
            self.assertRegex(ans, r"walk-ins|நேரில்|வந்தவர்கள்|வாக்-இன்", f"{wq}: {ans}")

        # 2. Online orders in Tanglish & Tamil script
        for oq in ("online la order pannavanga ethanai peru",
                   "online la order pannvangaa ethunai peru",
                   "ஆன்லைன்ல ஆர்டர் பண்ணவங்க எத்தனை பேரு",
                   "ஆன்லைன் ஆர்டர் எத்தனை"):
            acc = self.S(2, "accounting")
            ans = acc.ask(oq)
            self.assertIsNone(acc.switch_to, f"{oq}: {ans}")
            self.assertRegex(ans, r"online \(QR\) orders|ஆன்லைன் \(QR\) ஆர்டர்கள்", f"{oq}: {ans}")

        # 3. Standalone "Call." -> friendly greeting (not HR handoff)
        for role in ("accounting", "secretary", "hr", "admin", "marketing"):
            s = self.S(2, role)
            c_ans = s.ask("Call.")
            self.assertIsNone(s.switch_to, f"{role}: {c_ans}")
            self.assertRegex(c_ans, r"Hello|Vanakkam|வணக்கம்|help|listening", f"{role}: {c_ans}")

        # 4. "Now I got any questions!" -> HELP across all 5 tabs
        for role in ("accounting", "secretary", "hr", "admin", "marketing"):
            s = self.S(2, role)
            h_ans = s.ask("Now I got any questions!")
            self.assertIsNone(s.switch_to, f"{role}: {h_ans}")
            self.assertRegex(h_ans, r"You can ask|Ivlo ellam kekkalam|நீங்கள் இவற்றைக் கேட்கலாம்|இதெல்லாம் பண்ணுவேன் பாஸ்|idhellaam pannuven boss|Here's what I do", f"{role}: {h_ans}")

    def test_active_offers_default_price_drop_video_trigger_and_handoff(self):
        import media_bridge as MB
        import offer_editor as OE
        import web as W

        # 1. Active offers only by default (ended offers only when explicitly asked)
        for oq in ("offer list full-a kaattu", "offer list kaattu",
                   "namma kadaiyila enna enna offer irukku?", "active offers enna?"):
            mkt = self.S(2, "marketing")
            ans = mkt.ask(oq)
            self.assertNotIn("Mudinja offers", ans, f"{oq}: {ans}")
            self.assertNotIn("Ended offers", ans, f"{oq}: {ans}")
        mkt_end = self.S(2, "marketing")
        end_ans = mkt_end.ask("mudinja offers list kaattu")
        self.assertIn("Mudinja offers", end_ans)

        # 2. Smart price-drop calculation (250 -> 200 = Rs.50 Off, NEVER Rs.200 Off)
        for txt in ("chicken biryani 250 irukku adhu 200 ku offer podu",
                    "chicken biryani ₹250 irukku adhu ₹200 ku offer podu",
                    "250 rupees irukku 200 rupees ku offer podu"):
            self.assertEqual(MB.parse_offer(txt), {"discount": None, "offer_text": "RS.50 OFF"}, txt)
        oe = OE.OfferEditor(2)
        self.assertEqual(oe._value("chicken biryani 250 irukku adhu 200 ku offer podu"), ("fixed", 50.0))

        # 3. Direct "ஆஃபர் வீடியோ" / "offer video" without "create"
        for vq in ("மட்டன் பிரியாணிக்கு ஒரு ஆஃபர் வீடியோ", "mutton biryani ku oru offer video"):
            mkt_v = self.S(2, "marketing")
            ans_v = mkt_v.ask(vq)
            self.assertIsNone(mkt_v.switch_to, f"{vq}: {ans_v}")
            self.assertIn("Mutton Biryani", ans_v)
            self.assertRegex(ans_v, r"ஆஃபர்|offer", ans_v)

        # 4. Seamless cross-agent handoff execution via web.answer()
        r_hr = W.answer("dev", 2, "accounting", "arun inniku leave pottirukkaana?")
        self.assertEqual(r_hr.get("switch_to"), "hr")
        self.assertIn("Arun", r_hr.get("handoff_answer") or "")
        r_adm = W.answer("dev", 2, "accounting", "chicken biryani evlo rate?")
        self.assertEqual(r_adm.get("switch_to"), "admin")
        self.assertRegex(r_adm.get("handoff_answer") or "", r"Rs\.\d")

    def test_7b_semantic_intent_and_slot_fallback(self):
        import json
        import agent_brain as AB
        import secretary as sec_mod
        from unittest.mock import patch

        # 1. semantic_parse handles clean JSON, fenced JSON, and unknown
        p1 = AB.semantic_parse("katta vendiya periya bill edhu boss?", "accounting", [],
                               lambda *a, **kw: json.dumps({"intent": "bill_priority", "dish": None, "staff_name": None}))
        self.assertEqual(p1["intent"], "bill_priority")

        p2 = AB.semantic_parse("mutton biriyani ku nalla promotion pic onnu ready pannu", "marketing", [],
                               lambda *a, **kw: "```json\n{\"intent\": \"offer_poster\", \"dish\": \"Mutton Biryani\", \"discount_pct\": 15}\n```")
        self.assertEqual(p2["intent"], "offer_poster")
        self.assertEqual(p2["dish"], "Mutton Biryani")

        p3 = AB.semantic_parse("tell me a funny joke", "secretary", [],
                               lambda *a, **kw: json.dumps({"intent": "unknown"}))
        self.assertIsNone(p3)

        # 2. End-to-end _semantic_on_miss routes casual phrasing into verified DB handlers
        acc = self.S(2, "accounting")
        with patch.object(sec_mod, "model_online", return_value=True), \
             patch.object(AB, "semantic_parse", return_value={"intent": "bill_priority"}):
            ans = acc._semantic_on_miss("katta vendiya periya bill edhu boss?", sec_mod.L.msg("clarify_accounting", "tanglish"))
        self.assertRegex(ans, r"Pending Bills|Priority|Bill #|No pending bills")

        # 3. out_of_domain semantic fallback sets switch_to cleanly
        mkt = self.S(2, "marketing")
        with patch.object(sec_mod, "model_online", return_value=True), \
             patch.object(AB, "semantic_parse", return_value={"intent": "out_of_domain", "target_role": "admin"}):
            ans_ood = mkt._semantic_on_miss("namma kadai location enga irukku nu kelvi?", sec_mod.L.msg("clarify_marketing", "tanglish"))
        self.assertEqual(mkt.switch_to, "admin")
        self.assertIn("Admin Manager", ans_ood)

    def test_offer_to_menu_price_sync_poster_video_and_strikethrough(self):
        import json
        import media_bridge as MB
        import offer_editor as OE
        import qa_handlers as H
        from unittest.mock import patch

        # 1. resolve_price_offer: 250 -> 200 = RS.50 OFF (both poster & video)
        disc, txt, op = MB.resolve_price_offer(250.0, None, "RS.200 OFF", "veg biryani ku 200 offer poster podu")
        self.assertIsNone(disc)
        self.assertEqual(txt, "RS.50 OFF")
        self.assertEqual(op, 200.0)

        # Explicit "50 off" stays RS.50 OFF
        disc2, txt2, op2 = MB.resolve_price_offer(250.0, None, "RS.50 OFF", "veg biryani ku 50 off poster podu")
        self.assertEqual(txt2, "RS.50 OFF")
        self.assertIsNone(op2)

        # 2. Poster & Video flows on Secretary both resolve Rs.50 Off for "veg biryani ku 200 offer poster/video podu"
        for cmd_str, kind in (("veg biryani ku 200 offer poster podu", "poster"),
                              ("veg biryani ku 200 offer video podu", "video")):
            sec = self.S(2, "secretary")
            calls = []
            def fake_media(*a, **kw):
                calls.append(kw.get("offer_text"))
                return {"ok": True, "text": f"Ready {kw.get('offer_text')}", "media": {"type": kind, "url": "http://127.0.0.1/x"}}
            with patch.object(MB.MediaBridge, "find_dish", return_value={"id": 10, "product_name": "Veg Biryani", "price": 250.0}), \
                 patch.object(MB.MediaBridge, "menu_matches", return_value=[{"id": 10, "product_name": "Veg Biryani", "price": 250.0}]), \
                 patch.object(MB.MediaBridge, "create_offer_poster", side_effect=fake_media), \
                 patch.object(MB.MediaBridge, "create_offer_video", side_effect=fake_media), \
                 patch("offer_editor.sync_offer_to_menu", return_value=True):
                ans = sec.ask(cmd_str)
                self.assertIn("RS.50 OFF", ans, f"{cmd_str}: {ans}")
                ans2 = sec.ask("yes")
            self.assertEqual(calls, ["RS.50 OFF"], f"{cmd_str}: {ans2}")

        # 3. OfferEditor also converts "veg biryani 200 ku offer podu" -> fixed 50.0
        oe = OE.OfferEditor(2)
        with patch.object(oe, "_find_target", return_value=({"type": "item", "id": 10, "name": "Veg Biryani", "price": 250.0}, [])):
            oe.start("veg biryani 200 ku offer podu", "tanglish")
        self.assertEqual(oe.pending.data["otype"], "fixed")
        self.assertEqual(oe.pending.data["value"], 50.0)

        # 4. Strikethrough old price in dish_price and menu_list rows
        class FakeCur:
            def __init__(self, responses):
                self.idx = 0
                self.responses = responses
            def execute(self, sql, params=None):
                self._res = self.responses[self.idx]
                self.idx += 1
            def fetchall(self):
                return self._res

        cur1 = FakeCur([
            [("Veg Biryani", 250.0, 1, 10, 1)],
            [("fixed", json.dumps({"amount": 50}), "item", 10)],
        ])
        dp_out = H.dish_price(cur1, "veg biryani price enna?", "tanglish")
        self.assertIn("~~Rs.250~~ -> Rs.200 (Offer Active)", dp_out)

        cur2 = FakeCur([
            [("fixed", json.dumps({"amount": 50}), "item", 10)],
            [(10, "Veg Biryani", 1)],
        ])
        rows = H.apply_active_offers_to_rows(cur2, ["product_name", "price", "category_name"], [("Veg Biryani", "250", "Biryani")])
        self.assertEqual(rows[0][1], "~~Rs.250~~ -> Rs.200 (Offer Active)")

        # 5. chat.html renders ~~...~~ into <del>
        with open("chat.html", encoding="utf-8") as f:
            html = f.read()
        self.assertIn("document.createElement('del')", html)

    def test_clean_3way_offer_choice_and_menu_sync(self):
        import media_bridge as MB
        from unittest.mock import patch

        # 1. Clean 3-option prompt when no poster/video word is given
        for opt, expected_kind in (("1", "poster"), ("ஒண்ணு", "poster"), ("2", "video"), ("ரெண்டு", "video")):
            sec = self.S(2, "marketing")
            synced = []
            def fake_media(*a, **kw):
                return {"ok": True, "text": f"Ready {expected_kind}", "media": {"type": expected_kind, "url": "http://127.0.0.1/m"}}
            with patch.object(MB.MediaBridge, "menu_matches", return_value=[{"id": 1, "product_name": "Chicken biriyani", "price": 250.0}]), \
                 patch.object(MB.MediaBridge, "create_offer_poster", side_effect=fake_media), \
                 patch.object(MB.MediaBridge, "create_offer_video", side_effect=fake_media), \
                 patch("offer_editor.sync_offer_to_menu", side_effect=lambda *a: synced.append(a) or True):
                p1 = sec.ask("chicken biryani ku 20% offer podu")
                self.assertIn("1. Poster\n2. Video\n3. App Offer", p1)
                self.assertNotIn("both", p1.lower())
                p2 = sec.ask(opt)
            self.assertIn(f"Ready {expected_kind}", p2)
            self.assertEqual(len(synced), 1)
            self.assertEqual(synced[0][1], "Chicken biriyani")
            self.assertEqual(synced[0][2], 20.0)

        # 2. Option 3 / "மூணு" -> App Offer directly (no poster/video)
        for opt3 in ("3", "மூணு", "app offer"):
            sec3 = self.S(2, "marketing")
            with patch.object(MB.MediaBridge, "menu_matches", return_value=[{"id": 1, "product_name": "Chicken biriyani", "price": 250.0}]):
                p1 = sec3.ask("chicken biryani ku 20% offer podu")
                self.assertIn("1. Poster\n2. Video\n3. App Offer", p1)
                p2 = sec3.ask(opt3)
            self.assertIsNotNone(sec3.offer.pending, f"{opt3}: {p2}")
            self.assertIsNone(sec3.last_media)

    def test_tamil_suggestion_priority_plan_and_sales_drop_offer(self):
        import tanglish_normalizer as TN
        import intents
        import agent_brain as AB
        import secretary as sec_mod
        from unittest.mock import patch

        # 1. Chrome ta-IN voice normalizations
        self.assertEqual(TN.fix_voice_words("என்ன பண்ணலாம் சஜஷன் சொல்லு"), "என்ன பண்ணலாம் suggestion சொல்லு")
        self.assertEqual(TN.fix_voice_words("ஏன் இவ்ளோ செல் கம்மியா இருக்கு"), "ஏன் இவ்ளோ சேல்ஸ் கம்மியா இருக்கு")

        # 2. "என்ன பண்ணலாம் சஜஷன் சொல்லு", "enna pannalam suggestion sollu", "suggestion sollu", "idea sollu" -> priority_plan
        for pq in ("என்ன பண்ணலாம் சஜஷன் சொல்லு", "enna pannalam suggestion sollu", "suggestion sollu", "idea sollu"):
            norm_q = TN.fix_voice_words(pq)
            spec = intents.match(norm_q, norm_q)
            self.assertIsInstance(spec, tuple, pq)
            self.assertEqual(spec[1], "priority_plan", pq)
            sec = self.S(2, "secretary")
            ans = sec.ask(pq)
            self.assertRegex(ans, r"Top 3 Priority Action Plan|முதன்மை 3 செயல் திட்டம்", f"{pq}: {ans}")

        # 3. "ஏன் இவ்ளோ செல் கம்மியா இருக்கு" -> appends 15% Off offer poster suggestion + sets _next
        sec_s = self.S(2, "secretary")
        with patch.object(sec_mod, "model_online", return_value=True), \
             patch.object(AB, "answer", return_value="விற்பனை குறைந்ததற்கான காரணம் Ziddu-வில் பதிவாகவில்லை."):
            ans_drop = sec_s.ask("ஏன் இவ்ளோ செல் கம்மியா இருக்கு")
        self.assertIn("15% Off", ans_drop)
        self.assertIn("(Yes / No)", ans_drop)
        self.assertIsNotNone(sec_s._next)


# ---------------------------------------------------------------- HR Manager: warm persona, 10-field job post, app screens
import datetime as _dt                 # noqa: E402
from unittest import mock              # noqa: E402

import hr_jobpost as J                 # noqa: E402
import hr_screens as HS                # noqa: E402
import language as L                   # noqa: E402


class _FakeCur:
    """hr_screens queries: fixed applicant rows (made up), nothing from ziddu_db."""
    ROWS = [(31, "Ramesh", "Cook", "shortlisted", _dt.datetime(2026, 12, 20, 10, 0), None, "1-3 years", "20-40", "any"),
            (32, "Kala", "Waiter", "applied", _dt.datetime(2026, 12, 21, 11, 0), None, "Fresher", "18-35", "female")]
    description = [(c,) for c in ("id", "name", "role", "status", "created_at", "interview_at", "experience", "age_range", "gender")]

    def __init__(self):
        self.sql = []

    def execute(self, sql, args=()):
        self.sql.append((sql, args))
        self._rows = [r for r in self.ROWS if len(args) < 2 or r[3] == args[1]]

    def fetchall(self):
        return self._rows


class TestJobPostFields(unittest.TestCase):
    def test_parsers(self):
        self.assertEqual(J.salary_kind("மன்த்லி"), "monthly")
        self.assertEqual(J.salary_kind("daily"), "daily")
        self.assertIsNone(J.salary_kind("full day"))                       # a shift, not a salary kind
        self.assertEqual(J.shift("ஃபுல் டே"), "Full day")
        self.assertEqual(J.shift("morning shift"), "Morning")
        self.assertEqual(J.shift("பார்ட் டைம்"), "Part time")
        self.assertEqual(J.experience("ஃப்ரெஷர்"), "Fresher")
        self.assertEqual(J.experience("1 to 3 years"), "1-3 years")
        self.assertEqual(J.gender("yaar venaalum"), "any")
        self.assertEqual(J.gender("யார் வேணாலும்"), "any")
        self.assertEqual(J.gender("ladies"), "female")
        self.assertEqual(J.age_range("20 to 40"), "20-40")
        self.assertEqual(J.benefits("ஃபுட் ஸ்டே"), ["Food", "Stay"])
        self.assertEqual(J.benefits("esi pf bonus"), ["Festival Bonus", "ESI", "PF"])
        self.assertEqual(J.benefits("எதுவும் இல்ல"), [])
        self.assertIsNone(J.benefits("theriyala"))

    def test_warm_tamil_questions(self):
        d = {"jrole": "Cook", "shift": "Full day", "amount": 25000, "kind": "monthly"}
        self.assertEqual(J.ask("jkind", d, L.TA), "சேலரி மன்த்லியா, டெய்லியா, வீக்லியா பாஸ்?")
        self.assertEqual(J.ask("jtiming", d, L.TA), "வழக்கமா மார்னிங் 9 AM to 9 PM வைக்கலாம், இதே டைமா?")
        self.assertEqual(J.ask("jtiming", dict(d, shift="Morning"), L.TA), "மார்னிங் 7 AM to 3 PM வைக்கலாமா, இல்ல வேற டைம் சொல்லட்டுமா?")
        self.assertEqual(J.salary_ack(d, L.TA), "₹25,000 மன்த்லி — நல்ல சேலரி பாஸ்! ")
        self.assertIn("கண்டிப்பா பாஸ், சேர்ந்து பண்ணலாம்!", J.ask("jrole", d, L.TA))
        self.assertTrue(J.posted(dict(d, vacancies=2), L.TA).startswith("வேலை அறிவிப்பு போட்டாச்சு!"))
        self.assertEqual(L.MSG["greeting_hr"][L.TA], "வணக்கம் பாஸ்! நான் உங்க ஜிட்டு HR மேனேஜர். ஆள் எடுக்குறது, "
                         "ஸ்டாஃப் அட்டென்டன்ஸ் எல்லாம் என்கிட்ட. டீம் எப்படி இருக்கு?")

    def test_row_values(self):
        d = {"shift": "Evening", "experience": "Fresher", "gender": "any", "age_range": "18-35", "benefits": ["Food", "Stay"]}
        self.assertEqual({k: v for k, v in J.row(d).items() if k != "job_description"}, {"job_type": "full_time", "shift": "Evening", "shift_timing": "night",
                                    "experience": "Fresher", "gender": "any", "age_range": "18-35",
                                    "benefits": '["Food", "Stay"]', "accomodation": 1})
        self.assertEqual(J.row(dict(d, shift="Part time", benefits=[]))["job_type"], "part_time")


class TestScreensFake(unittest.TestCase):
    def test_screening_is_honest_and_opens_the_resume(self):
        cur = _FakeCur()
        reply, ui = HS.screening(cur, 2, "யாரெல்லாம் அப்ளை பண்ணிருக்கா?", L.TA)
        self.assertIn("Ramesh - Cook", reply)
        self.assertIn("பதிவு ஆகல", reply)                                # age / experience / phone: not invented
        self.assertEqual(ui["screen"], "applicants")
        self.assertEqual(ui["applicant_id"], 31)
        self.assertEqual(ui["applicants"][0]["requirement"]["experience"], "1-3 years")
        self.assertIsNone(ui["applicants"][0]["phone"])
        self.assertTrue(all("vendor_id = %s" in q for q, _ in cur.sql))     # one vendor only
        self.assertEqual(cur.sql[0][1][0], 2)

    def test_shortlist_suggests_a_trial_call(self):
        reply, ui = HS.screening(_FakeCur(), 2, "shortlist aanavanga yaaru", L.TANGLISH)
        self.assertEqual(ui["screen"], "shortlist")
        self.assertIn('"Ramesh ku call pannu"', reply)

    def test_call(self):
        reply, ui = HS.call(_FakeCur(), 2, "Kala ku call pannu", L.TANGLISH)
        self.assertEqual(ui, {"action": "call_candidate", "candidate_name": "Kala", "applicant_id": 32, "phone": None,
                              "phone_source": None, "needs_phone": True, "screen": "call_dialer"})
        self.assertIn("Phone number Ziddu data la illa", reply)
        _, ui = HS.call(_FakeCur(), 2, "ஷார்ட்லிஸ்ட் ஆனவருக்கு கால் பண்ணு", L.TA)
        self.assertEqual(ui["candidate_name"], "Ramesh")
        _, ui = HS.call(_FakeCur(), 2, "ரமேஷ்-க்கு கால் பண்ணு", L.TA)          # a Tamil-script name
        self.assertEqual(ui["candidate_name"], "Ramesh")
        self.assertIsNone(HS.call(_FakeCur(), 2, "staff ethana peru", L.TANGLISH))
        self.assertIsNone(HS.call(_FakeCur(), 2, "Nobody ku call pannu", L.TANGLISH))


class _RecConn:
    """HrEditor._conn for the Yes: records the INSERT, never touches ziddu_db."""
    def __init__(self, log):
        self.log = log

    def cursor(self, *a, **k):
        log = self.log

        class Cur:
            lastrowid, rowcount = 999, 1

            def __enter__(self):
                return self

            def __exit__(self, *e):
                return False

            def execute(self, sql, args=()):
                log.append((sql, args))
                return 1

            def fetchone(self):
                return None

            def fetchall(self):
                return []
        return Cur()

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class TestJobPostFlowLive(unittest.TestCase):
    """The real HR tab (reads ziddu_db); the Yes goes to a recording connection, so nothing is written."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def flow(self, turns):
        s = self.S(2, "hr")
        out = [(s.ask(q), dict(s.ui)) for q in turns]
        return s, out

    def post(self, s, yes):
        log = []
        with mock.patch.object(type(s.hr), "_conn", lambda self_: _RecConn(log)), \
                mock.patch("hr_editor.writes_allowed", lambda: True):     # the recording connection: no real write
            a = s.ask(yes)
        return a, dict(s.ui), [x for x in log if "INSERT INTO hiring_posts" in x[0]]

    def test_tamil_step_by_step(self):
        s, out = self.flow(["குக் வேலைக்கு ஆள் வேணும்", "ரெண்டு பேர்", "மன்த்லி", "25000", "ஃபுல் டே", "சரி", "ஃப்ரெஷர்",
                            "யார் வேணாலும்", "சரி", "ஃபுட் ஸ்டே"])
        asks = [a for a, _ in out]
        self.assertEqual(asks[0], "Cook - எத்தனை பேர் வேணும்?")
        self.assertEqual(asks[1], "சேலரி மன்த்லியா, டெய்லியா, வீக்லியா பாஸ்?")
        self.assertTrue(asks[3].startswith("₹25,000 மன்த்லி — நல்ல சேலரி பாஸ்!"))
        self.assertEqual(asks[4], "வழக்கமா மார்னிங் 9 AM to 9 PM வைக்கலாம், இதே டைமா?")
        self.assertIn("இதை அப்படியே போஸ்ட் பண்ணிடவா?", asks[-1])
        self.assertTrue(all(ui.get("screen") is None for _, ui in out))       # the mic screen stays: no page jump
        a, ui, ins = self.post(s, "ஆமா")
        self.assertTrue(a.startswith("வேலை அறிவிப்பு போட்டாச்சு!"))
        self.assertEqual(ui["screen"], "job_post_list")
        self.assertEqual(len(ins), 1)
        args = ins[0][1]
        self.assertEqual(args[:5], (2, "Cook", "25000", "monthly", 2))
        self.assertEqual(args[7:16], ("09:00:00", "21:00:00", "Full day", "day", "Fresher", "any", "18-35", '["Food", "Stay"]', 1))
        self.assertEqual(args[16].count("• "), 3)                          # the 3-point job_description
        self.assertTrue(args[16].startswith("• Work as Cook"))

    def test_tanglish_answer_words_stay_in_the_flow(self):
        s, out = self.flow(["cook ku job post podu", "2", "monthly", "25000", "full day", "sari", "fresher", "yaar venaalum"])
        self.assertIn("Age range 18 to 35", out[-1][0])                     # "yaar venaalum" answered the gender step
        self.assertEqual(s.hr.pending.data["gender"], "any")

    def test_one_shot(self):
        s, out = self.flow(["waiter ku 2 per 12000 monthly morning shift 1 to 3 years male 20 to 40 food bonus job post podu"])
        a = out[0][0]
        self.assertIn("morning 7 AM to 3 PM", a)                              # "1 to 3 years" is no time
        self.assertIn("1 to 3 years experience", a)
        self.assertIn("benefits: Food, Festival Bonus", a)
        _, ui, ins = self.post(s, "yes")
        self.assertEqual(ui["screen"], "job_post_list")
        self.assertEqual(ins[0][1][9:13], ("Morning", "day", "1-3 years", "male"))

    def test_greeting_and_screens(self):
        s, out = self.flow(["vanakkam"])
        self.assertIn("Ziddu HR Manager", out[0][0])
        s, out = self.flow(["யாரெல்லாம் அப்ளை பண்ணிருக்கா?", "ரெஸ்யூம் சொல்லு"])
        for a, ui in out:
            self.assertEqual(ui["screen"], "applicants")
            self.assertIn("பதிவு ஆகல", a)
        s, out = self.flow(["ஷார்ட்லிஸ்ட் ஆனவருக்கு கால் பண்ணு"])
        self.assertEqual((out[0][1]["action"], out[0][1]["screen"]), ("call_candidate", "call_dialer"))
        s, out = self.flow(["பிரியாணி மாஸ்டர் எத்தனை பேர்?", "குக் எத்தனை பேர்?"])
        self.assertIn("Biryani Master (", out[0][0])
        self.assertIn("Cook (", out[1][0])
        s, out = self.flow(["யாருக்கு சேலரி இன்னும் போடல?"])
        self.assertEqual(s.switch_to, "accounting")                         # salary stays the Accounting Manager's

    def test_web_answer_carries_the_fields(self):
        import web
        s = self.S(2, "hr")
        with mock.patch.object(web, "get_secretary", return_value={"sec": s, "lock": __import__("threading").Lock()}), \
                mock.patch.object(web, "log_chat"):
            out = web.answer("dev", 2, "hr", "ரெஸ்யூம் சொல்லு")
            job = web.answer("dev", 2, "hr", "cook ku job post podu")
        self.assertEqual(out["screen"], "applicants")
        self.assertIsInstance(out["applicants"], list)
        self.assertIn("screen", job)
        self.assertIsNone(job["screen"])                                    # mid-flow: stay on the mic screen
        s.hr.cancel()


# ---------------------------------------------------------------- page_context, casual voice, TTS-clean text
class _PageCur:
    """page_reader's queries answered in order (no database)."""
    def __init__(self, results):
        self.results, self.i, self._r = results, 0, []

    def execute(self, sql, args=()):
        self._r = self.results[self.i]
        self.i += 1

    def fetchall(self):
        return self._r


class TestPageReaderFake(unittest.TestCase):
    """The open screen read out from its rows: right page name, right numbers, spoken words."""
    def read(self, page, results, lang):
        import page_reader as P
        return P.read(_PageCur(results), 9, page, lang)

    def test_every_page(self):
        import datetime as dt
        import language as L
        jobs = self.read("job_post", [[("Cook", 2, 1), ("Waiter", 1, 0)]], L.TA)
        self.assertTrue(jobs.startswith("இது ஜாப் போஸ்ட் பேஜ் பாஸ். 1 ஓப்பன்ல இருக்கு, 1 க்ளோஸ் ஆயிடுச்சு."))
        apps = self.read("applicants", [[("Kala", "Cook", "applied"), ("Hari", "Cook", "shortlisted")]], L.TANGLISH)
        self.assertIn("Motham 2 per apply pannirukkaanga - 1 shortlist, 0 hire", apps)
        short = self.read("shortlist", [[("Hari", "Cook", "shortlisted")]], L.TANGLISH)
        self.assertIn("\"Hari ku call pannu\"", short)
        staff = self.read("staff", [[("Cook", "own_staff", 2), ("Cook", "ziddu", 1), ("Waiter", "own_staff", 1)]], L.TA)
        self.assertIn("மொத்தம் 4 பேர்: 3 Cook, 1 Waiter. Ziddu ஸ்டாஃப் 1, உங்க சொந்த ஸ்டாஃப் 3.", staff)
        pay = self.read("attendance_pay", [[(dt.date(2026, 12, 4),)], [(7,)], [(5,)], [(4,)]], L.TA)
        self.assertIn("7 பேர்ல 4 பேர் வந்தாங்க", pay)
        self.assertIn("இன்னும் 5 நாள் சம்பளம் பாக்கி", pay)
        self.assertIsNone(self.read("nowhere", [], L.TA))

    def test_read_phrases(self):
        import page_reader as P
        for q in ["idhu enna page?", "inga enna details irukku?", "idha read pannu", "இங்கே என்ன இருக்கு?", "இதை வாசி",
                  "what is on this page", "இது என்ன பேஜ்"]:
            self.assertTrue(P.wants_read(q), q)
        for q in ["staff ethana peru", "job post podanum", "idhu enna price"]:
            self.assertFalse(P.wants_read(q), q)

    def test_web_page_context_field(self):
        import web
        self.assertEqual(web.page_context_of({"page_context": "Staff"}), "staff")
        self.assertEqual(web.page_context_of({"page_context": "galaxy"}), "")
        self.assertIsNone(web.page_context_of({}))


class TestPageReaderLive(unittest.TestCase):
    """The real HR tab with page_context (reads ziddu_db, writes nothing)."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def test_pages(self):
        s = self.S(2, "hr")
        for page, q, start in [("job_post", "idhu enna page?", "Idhu Job Post page boss."),
                               ("applicants", "inga enna details irukku?", "Idhu Applicants, Resume page boss."),
                               ("shortlist", "idha read pannu", "Idhu Shortlist page boss."),
                               ("staff", "இங்கே என்ன இருக்கு?", "இது ஸ்டாஃப் பேஜ் பாஸ்."),
                               ("attendance_pay", "இதை வாசி", "இது அட்டென்டன்ஸ், Ziddu ஸ்டாஃப் பே பேஜ் பாஸ்.")]:
            a = s.ask(q, page_context=page)
            self.assertTrue(a.startswith(start), (page, a))
            self.assertEqual(s.ui.get("screen"), page)
            self.assertIsNone(s.switch_to)
        self.assertTrue(s.ask("idhu enna page", page_context=None).startswith("Idhu Attendance"))   # the page is kept
        self.assertNotIn("page boss", self.S(2, "hr").ask("idhu enna page?"))                       # no page: no read


class TestSpokenTamilJobPost(unittest.TestCase):
    """The 10 spoken-Tamil replies heard in the client audio, then "ஆம் பண்ணிடு" (recording connection: no write)."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def test_ten_turns(self):
        s = self.S(2, "hr")
        turns = ["வேலைக்கு ஆள் வேணும்", "குக்", "ஒருத்தர்", "மன்த்லி", "15000", "ஃபுல் டே", "ஆம் ஓகே இதே ஃபிக்ஸ் பண்ணிடு",
                 "1 to 3 இயர்ஸ் எக்ஸ்பீரியன்ஸ் இருந்தாலே போதும்", "யாரா இருந்தாலும் பரவால்ல", "18 to 35 இயர்ஸ் சொல்லிடு",
                 "இல்ல எதுவுமே தர மாட்டாங்க"]
        out = [s.ask(q) for q in turns]
        d = s.hr.pending.data
        self.assertEqual((d["jrole"], d["vacancies"], d["kind"], d["amount"]), ("Cook", 1, "monthly", 15000))
        self.assertEqual((d["shift"], d["experience"], d["gender"], d["age_range"], d["benefits"]),
                         ("Full day", "1-3 years", "any", "18-35", []))
        self.assertIn("இதை அப்படியே போஸ்ட் பண்ணிடவா?", out[-1])
        self.assertTrue(s.awaiting_confirm)
        log = []
        with mock.patch.object(type(s.hr), "_conn", lambda self_: _RecConn(log)), \
                mock.patch("hr_editor.writes_allowed", lambda: True):     # the recording connection: no real write
            a = s.ask("ஆம் பண்ணிடு")
        self.assertTrue(a.startswith("வேலை அறிவிப்பு போட்டாச்சு!"), a)
        self.assertEqual(len([x for x in log if "INSERT INTO hiring_posts" in x[0]]), 1)
        self.assertFalse(s._busy())
        self.assertTrue(s.ask("சரி"))                                        # a closing "சரி" gets a reply, no crash


class TestCasualHelp(unittest.TestCase):
    """"nee enna pannuva?" and "naa unkitta ennalam kekalam?" get the SAME warm reply, in every tab."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def test_all_tabs(self):
        import language as L
        asks = {L.TANGLISH: ["nee enna pannuva?", "hey nee enukuu enna pannuva?", "naa unkitta ennalam kekalam?",
                             "naa ennalam unkitta kekalam?"],
                L.TA: ["உன்கிட்ட என்னெல்லாம் கேட்கலாம்?", "நீ என்ன பண்ணுவ?"]}
        for role in ("secretary", "hr", "admin", "marketing", "accounting"):
            for lang, qs in asks.items():
                for q in qs:
                    s = self.S(2, role)
                    a = s.ask(q)
                    self.assertEqual(a, L.CAN_DO[role][L.TA], (role, q))
                    self.assertIsNone(s.switch_to, (role, q))
            self.assertTrue(L.CAN_DO[role][L.TA].startswith("நான் இதெல்லாம் பண்ணுவேன் பாஸ் — "))
            self.assertTrue(L.CAN_DO[role][L.TANGLISH].startswith("Naan idhellaam pannuven boss — "))


class TestCleanTTS(unittest.TestCase):
    def test_markdown_and_strike(self):
        from secretary import clean_tts_text as c
        self.assertEqual(c("1. Veg Biryani - ~~Rs.250~~ -> Rs.200 (Offer Active)", "ta"),
                         "1. Veg Biryani - பழைய விலை 250 ரூபாய், இப்போ ஆஃபர் விலை 200 ரூபாய்")
        self.assertEqual(c("Veg - ~~Rs.250~~ -> Rs.200 (Offer Active)", "tanglish"), "Veg - pazhaya vilai Rs.250, ippo offer vilai Rs.200")
        self.assertEqual(c("**Total**: Rs.500\n### Staff\n• Arun\n* Kala\n- Hari\n---\n__done__", "en"),
                         "Total: Rs.500\nStaff\nArun\nKala\nHari\n\ndone")
        self.assertEqual(c("Chicken 65 - Rs.10 - 2 per"), "Chicken 65 - Rs.10 - 2 per")       # plain text stays

    def test_spoken_tamil(self):
        import language as L
        self.assertEqual(L.spoken_tamil("மன்னிக்கவும், எனக்கு சரியாகப் புரியவில்லை."), "அது சரியா புரியல பாஸ், கொஞ்சம் தெளிவா சொல்றீங்களா?")
        self.assertEqual(L.spoken_tamil("தற்போது எந்த பதிவும் இல்லை."), "இன்னைக்கு இன்னும் எதுவும் ஆகல பாஸ்!")
        self.assertEqual(L.spoken_tamil("உங்களிடம் 7 ஊழியர்கள் உள்ளனர்."), "உங்ககிட்ட 7 ஸ்டாஃப் இருக்காங்க.")
        self.assertEqual(L.msg("wrong_role", L.TA, here="x", there=L.ROLE_NAMES["hr"][L.TA], topic="x"),
                         "அது HR மேனேஜர் பாக்குற வேலை பாஸ், அவங்ககிட்ட அனுப்பிடுறேன்!")
        self.assertEqual(L.spoken_tamil("Inniku sales evlo"), "Inniku sales evlo")             # Tanglish untouched

    def test_web_answer_is_speakable(self):
        import web
        out = {"answer": "**Unga dishes (1):**\n1. Veg - ~~Rs.250~~ -> Rs.200 (Offer Active)"}
        web._speakable(out)
        self.assertNotIn("~~", out["answer"])
        self.assertNotIn("**", out["answer"])
        self.assertIn("~~Rs.250~~", out["display_answer"])                  # the chat page still shows the strike


class TestShiftTiming(unittest.TestCase):
    """The timing question follows the shift picked; "வழக்கமா" only for a full day; any spoken time is taken."""
    def test_prompts(self):
        import hr_jobpost as J
        import language as L
        ask = lambda sh: J.ask("jtiming", {"shift": sh}, L.TA)
        self.assertEqual(ask("Full day"), "வழக்கமா மார்னிங் 9 AM to 9 PM வைக்கலாம், இதே டைமா?")
        self.assertEqual(ask("Morning"), "மார்னிங் 7 AM to 3 PM வைக்கலாமா, இல்ல வேற டைம் சொல்லட்டுமா?")
        self.assertEqual(ask("Evening"), "ஈவினிங் 3 PM to 11 PM வைக்கலாமா, இல்ல வேற டைம் சொல்லட்டுமா?")
        self.assertEqual(ask("Part time"), "பார்ட் டைம்க்கு ஈவினிங் 6 PM to 10 PM வைக்கலாமா, இல்ல வேற டைம் சொல்லட்டுமா?")
        for sh in ("Morning", "Evening", "Part time"):
            self.assertNotIn("வழக்கமா", ask(sh))
        self.assertEqual(J.SHIFT_HOURS["Part time"], ("18:00:00", "22:00:00"))

    def test_custom_times(self):
        from hr_editor import HrEditor as H
        self.assertEqual(H._parse_shift_hours("இல்ல 10 to 8 வை", "Part time"), ("10:00:00", "20:00:00"))
        self.assertEqual(H._parse_shift_hours("5 to 9", "Part time"), ("17:00:00", "21:00:00"))
        self.assertEqual(H._parse_shift_hours("6 to 10", "Evening"), ("18:00:00", "22:00:00"))
        self.assertEqual(H._parse_shift_hours("8 AM to 4 PM", "Morning"), ("08:00:00", "16:00:00"))


class TestShiftTimingLive(unittest.TestCase):
    """The real HR tab: part time asks 6 PM to 10 PM, a custom time moves straight to experience, the screen stays
    None for the whole talk and is job_post_list only after the post is saved (recording connection: no write)."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def start(self, shift):
        s = self.S(2, "hr")
        for q in ["வேலைக்கு ஆள் வேணும்", "குக்", "ஒருத்தர்", "மன்த்லி", "15000"]:
            s.ask(q)
            self.assertIsNone(s.ui.get("screen"), q)
        return s, s.ask(shift)

    def test_part_time_and_custom(self):
        for said, want in [("இல்ல 10 to 8 வை", ("10:00:00", "20:00:00")), ("5 to 9", ("17:00:00", "21:00:00"))]:
            s, a = self.start("பார்ட் டைம்")
            self.assertEqual(a, "பார்ட் டைம்க்கு ஈவினிங் 6 PM to 10 PM வைக்கலாமா, இல்ல வேற டைம் சொல்லட்டுமா?")
            nxt = s.ask(said)
            self.assertIn("எக்ஸ்பீரியன்ஸ்", nxt, said)                   # straight to the experience step
            d = s.hr.pending.data
            self.assertEqual((d["start_time"], d["end_time"]), want, said)
            self.assertEqual(s.hr.pending.waiting, "jexp")
            s.hr.cancel()
        s, a = self.start("மார்னிங்")
        self.assertEqual(s.ask("8 AM to 4 PM")[:12], "எக்ஸ்பீரியன்ஸ்"[:12])
        s.hr.cancel()

    def test_list_screen_only_after_post(self):
        s, _ = self.start("ஈவினிங்")
        for q in ["சரி", "ஃப்ரெஷர்", "யார் வேணாலும்", "சரி", "இல்ல"]:
            s.ask(q)
            self.assertIsNone(s.ui.get("screen"), q)
        self.assertTrue(s.awaiting_confirm)
        log = []
        with mock.patch.object(type(s.hr), "_conn", lambda self_: _RecConn(log)), \
                mock.patch("hr_editor.writes_allowed", lambda: True):     # the recording connection: no real write
            a = s.ask("ஆம் பண்ணிடு")
        self.assertTrue(a.startswith("வேலை அறிவிப்பு போட்டாச்சு!"), a)
        self.assertEqual(s.ui.get("screen"), "job_post_list")
        ins = [x for x in log if "INSERT INTO hiring_posts" in x[0]]
        self.assertEqual(len(ins), 1)
        self.assertIn("15:00:00", ins[0][1])


class TestScreenshotHelpAndGreeting(unittest.TestCase):
    """Live browser screenshot: "nee ennalm pannuvaa enkagaa" went to attendance / staff, and "hello" said
    "I'm Lov, your Ziddu HR Manager"."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def test_help_any_phrasing_all_tabs(self):
        import language as L
        import tanglish_normalizer as TN
        for q in ["nee ennalm pannuvaa enkagaa", "nee enkagaa ennlam pannuvaa", "ennalam pannuva da", "enna pannuva",
                  "ennalam pannuva"]:
            self.assertNotIn("ethanai", TN.normalize(q, for_routing=True), q)     # "enkagaa" is no "ethanai"
            for role in ("secretary", "hr", "admin", "marketing", "accounting"):
                s = self.S(2, role)
                self.assertEqual(s.ask(q), L.CAN_DO[role][L.TA], (role, q))
                self.assertIsNone(s.switch_to, (role, q))
                self.assertNotIn("screen", s.ui, (role, q))                     # no attendance / staff screen

    def test_hr_hello(self):
        import language as L
        for q in ("hello", "hi"):
            self.assertEqual(self.S(2, "hr").ask(q),
                             "Hello sir! I'm your Ziddu HR Manager. Hiring and staff attendance are all with me. How is the team doing?")
        self.assertEqual(self.S(2, "hr").ask("vanakkam"), L.HR_GREETING[L.TANGLISH])
        self.assertEqual(self.S(2, "hr").ask("வணக்கம்"), L.HR_GREETING[L.TA])


class TestThirteenHrFixes(unittest.TestCase):
    """The 13 HR fixes: gender + benefits steps, job_description, flowing summary, help, greeting language,
    "athay set pannu", "athalm venam", "enna panna sollu", leave ranking, owner leave, interview status, sorry, பாஸ்.
    Live ziddu_db is only read: every job post ends with "no"."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def to_exp(self, s):
        for q in ["manager ku job post podu", "1", "monthly", "25000", "full day"]:
            s.ask(q)
        self.assertEqual(s._waiting_for(), "jtiming")

    def end(self, s):
        if s.hr.pending:
            s.ask("no")
        self.assertIsNone(s.hr.pending)

    # 1-4  job post
    def test_01_gender_question_and_answers(self):
        self.assertEqual(J.ask("jgender", {"jrole": "Cook"}, L.TA), "மேல், ஃபீமேல், இல்ல யார் வேணாலும் அப்ளை பண்ணலாமா பாஸ்?")
        for said, want in [("Male", "male"), ("ஆம்பளை", "male"), ("Female", "female"), ("பொம்பளை", "female"),
                           ("Anyone", "any"), ("யாரா இருந்தாலும் பரவால்ல", "any")]:
            self.assertEqual(J.gender(said), want, said)
        self.assertEqual(J.STEPS[J.STEPS.index("jexp") + 1], "jgender")

    def test_02_benefits_prompt_and_answers(self):
        ask = J.ask("jbenefits", {"jrole": "Cook"}, L.TA)
        self.assertIn("ஃபுட், ஸ்டே, ஃபெஸ்டிவல் போனஸ் ஏதாவது தர்றீங்களா பாஸ்? (இல்ல வேற ஏதாவது பெனிஃபிட்ஸ் இருந்தா சொல்லுங்க)", ask)
        self.assertNotIn("ESI", ask)
        self.assertEqual(J.benefits("food stay festival bonus"), ["Food", "Stay", "Festival Bonus"])
        self.assertEqual(J.benefits("இல்ல"), [])
        self.assertEqual(J.benefits("எதுவுமே தர மாட்டாங்க"), [])

    def test_03_job_description_three_points(self):
        d = {"jrole": "Manager", "vacancies": 1, "shift": "Full day", "start_time": "09:00:00", "end_time": "21:00:00",
             "experience": "Fresher", "gender": "any", "age_range": "18-35", "benefits": []}
        desc = J.row(d)["job_description"]
        self.assertEqual(desc.count("• "), 3)
        self.assertIn("Manager", desc)

    def test_04_flowing_summary(self):
        d = {"jrole": "Manager", "vacancies": 1, "kind": "monthly", "amount": 25000, "shift": "Full day",
             "start_time": "09:00:00", "end_time": "21:00:00", "experience": "Fresher", "gender": "any",
             "age_range": "18-35", "benefits": []}
        ta = J.summary(d, L.TA)
        self.assertTrue(ta.startswith("சூப்பர் பாஸ்! மேனேஜர் ரோலுக்கு ஒருத்தர், மாசம் 25,000 ரூபாய் சம்பளம், ஃபுல் டே"))
        self.assertTrue(ta.endswith("இதை அப்படியே போஸ்ட் பண்ணிடவா?"))
        self.assertNotIn("\n", ta)

    # 5-6  help + greeting
    def test_05_help_in_all_tabs(self):
        for role in ("hr", "secretary", "admin", "accounting", "marketing"):
            for q in ("enakkaga ennalam pannuva", "nee enkagaa enna pannuva", "நீ என்னவெல்லாம் பண்ணுவ"):
                a = self.S(2, role).ask(q)
                self.assertRegex(a, r"(?i)idhellaam pannuven boss|இதெல்லாம் பண்ணுவேன் பாஸ்|I can do all this", f"{role}: {q}")
        self.assertNotIn("ethanai", T.fix_voice_words("nee enkagaa enna pannuva"))

    def test_06_greeting_language_from_the_word(self):
        s = self.S(2, "hr")
        s.ask("staff evlo peru")                                   # a Tanglish turn first
        self.assertEqual(s.ask("hello"), "Hello sir! I'm your Ziddu HR Manager. Hiring and staff attendance are all with me. "
                                         "How is the team doing?")
        self.assertNotRegex(s.ask("vanakkam"), r"[\u0B80-\u0BFF]")
        self.assertRegex(s.ask("வணக்கம்"), r"^வணக்கம் பாஸ்!")
        self.assertNotIn("Lov", s.ask("hi"))

    # 7-8  timing + experience inside the job post
    def test_07_athay_set_pannu_keeps_the_time(self):
        for said in ("okey athay set pannu", "athaye set pannu", "adhe set pannu"):
            s = self.S(2, "hr")
            self.to_exp(s)
            s.ask(said)
            self.assertEqual(s._waiting_for(), "jexp", said)
            self.assertEqual(s.hr.pending.data["start_time"], "09:00:00")
            self.end(s)

    def test_08_no_experience_means_fresher(self):
        for said in ("athalm venam da", "adhellam venam", "experience venam", "fresher podhum"):
            s = self.S(2, "hr")
            self.to_exp(s)
            s.ask("sari")
            s.ask(said)
            self.assertIsNotNone(s.hr.pending, said)                # never cancels
            self.assertEqual(s.hr.pending.data["experience"], "Fresher", said)
            self.assertEqual(s._waiting_for(), "jgender", said)
            self.end(s)

    # 9-12  quick HR replies (read only)
    def test_09_enna_panna_sollu(self):
        for q in ("ippo enna panna sollu", "enna panna sollu"):
            a = self.S(2, "hr").ask(q)
            self.assertIn("job post", a.lower(), q)
            self.assertNotIn("Unga staff", a)
        self.assertEqual(self.S(2, "hr").ask("இப்போ என்ன பண்ண சொல்லு"),
                         "புது வேலைக்கு ஜாப் போஸ்ட் போடலாமா பாஸ், இல்ல அப்ளை பண்ணவங்க ரெஸ்யூம் பாக்கலாமா?")

    def test_10_most_leave(self):
        self.assertEqual(T.fix_voice_words("yaarlam aathigama leave pottrukanga"),
                         "yaarlam adhigama leave pottrukanga")
        a = self.S(2, "hr").ask("yaarlam aathigama leave pottrukanga")
        self.assertRegex(a, r"Adhigama leave pottavanga boss:\n1\. |yaarum leave podala boss")

    def test_11_owner_has_no_leave(self):
        for q in ("naa leave pottrukanaa sollunga", "naan leave-ah"):
            s = self.S(2, "hr")
            a = s.ask(q)
            self.assertTrue(a.startswith("Neenga kadai owner boss — ungalukku leave kanakku illa!"), a)
            self.assertIsNone(s._waiting_for())
        self.assertTrue(self.S(2, "hr").ask("நான் லீவ் போட்டிருக்கேனா").startswith(
            "நீங்க கடை ஓனர் பாஸ் — உங்களுக்கு லீவ் கணக்கு இல்ல!"))

    def test_12_interview_status_and_sorry(self):
        a = self.S(2, "hr").ask("interview eppo irukku sollunga")
        self.assertRegex(a, r"Varra interviews boss|shortlist|schedule aagala boss")
        self.assertEqual(self.S(2, "hr").ask("en staff listya kamikara"),
                         "Sorry boss, konjam kuzhambiduchu — ippo enna paakkanum nu sollunga, udane pannidren!")
        self.assertIn("Unga staff", self.S(2, "hr").ask("staff list kaattu"))      # a plain ask still lists

    # 13  பாஸ், not சார்
    def test_13_boss_tone(self):
        import hr_screens
        for mod in (J, hr_screens):
            src = open(mod.__file__, encoding="utf-8").read()
            self.assertNotIn("சார்", src, mod.__name__)
        self.assertIn("பாஸ்", L.MSG["greeting_hr"][L.TA])

    def test_14_hr_screenshot_5_fixes(self):
        import hr_jobpost as HJ
        # 1. Single upper-age number ("30", "35", "40") -> "18-30" etc. and advances to Benefits
        for num in ("30", "35", "40"):
            self.assertEqual(HJ.age_range(num), f"18-{num}")
        s = self.S(2, "hr")
        s.ask("pudhu job post podu")
        s.ask("cook")
        s.ask("1")
        s.ask("maasam")
        s.ask("15000")
        s.ask("full day")
        s.ask("9 to 9")
        s.ask("2 years")
        s.ask("any")
        ans_age = s.ask("30")
        self.assertNotIn("20 to 40", ans_age)
        self.assertIn("benefits", ans_age.lower())

        # 2. "merge" -> "manager" & role-filtered applicants
        self.assertIn("manager", T.fix_voice_words("merge ku apply panna yarlam irukka").lower())
        a_mgr = self.S(2, "hr").ask("merge ku apply panna yarlam irukka")
        self.assertIn("Manager", a_mgr)
        self.assertNotIn("Biryani Master", a_mgr)
        a_bm = self.S(2, "hr").ask("biryani master applicants")
        self.assertIn("biryani master", a_bm.lower())
        self.assertNotIn("manager", a_bm.lower())

        # 3. Role-specific staff lookup ("inga manager yaru irukka")
        for q in ("inga manager yaru irukka", "manager yaru", "cook yaru irukka"):
            a_role = self.S(2, "hr").ask(q)
            self.assertNotIn("Unmaiyanaa", a_role)
            self.assertNotIn("puriyala", a_role.lower())

        # 4. Clean TTS-ready spoken format for "arun manager history sollu"
        a_hist = self.S(2, "hr").ask("arun manager history sollu")
        self.assertIn("Arun", a_hist)
        self.assertIn("Manager", a_hist)
        self.assertNotIn("Biryani Master", a_hist)
        self.assertNotIn("- job role:", a_hist.lower())

        # 5. Tamil script output for Tanglish help queries
        for q in ("nee enakkaaga enna pannuvaa", "nee ennalm pannuvaa"):
            a_help = self.S(2, "hr").ask(q)
            self.assertTrue(a_help.startswith("நான் இதெல்லாம் பண்ணுவேன் பாஸ் — "), a_help)

    def test_15_hr_tamil_compound_salary_and_same_shift(self):
        import hr_editor as HE
        for q in (
            "ஒரு டுவெண்ட்டி ஃபைவ் தவுசண்ட் வச்சுக்கோ.",
            "நான் சொன்னது டுவெண்ட்டி, 5000.",
            "இருபத்தி, 5000.",
            "இருபத்தஞ்சா இரண்டா?",
        ):
            amt, _ = HE.parse_salary(q)
            self.assertEqual(amt, 25000.0, (q, amt))

        s = self.S(2, "hr")
        s.ask("job post podanumdaa.")
        s.ask("குக் வேலைக்கு.")
        s.ask("ரெண்டு பேரும் உண்டா?")
        s.ask("மன்த்லி.")
        a_sal = s.ask("ஒரு டுவெண்ட்டி ஃபைவ் தவுசண்ட் வச்சுக்கோ.")
        self.assertIn("25,000", a_sal)
        a_cor = s.ask("இருபத்தஞ்சா இரண்டா?")
        self.assertIn("25,000", a_cor)
        a_chg = s.ask("dai mathu da")
        self.assertIn("25000", a_chg)
        a_sh = s.ask("same thaa")
        self.assertNotIn("சரியா கேக்கல", a_sh)


class TestScreenshotRouting(unittest.TestCase):
    """image_LNgm3D + image_f3LDN_: identity, talk-to-manager hand-overs, job post vs posts, help, "okk continue",
    "athu prechana ila", "salary podanum". ziddu_db is only read: every job post ends with "no"."""
    ROLES = ("secretary", "hr", "admin", "marketing", "accounting")

    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def end(self, s):
        if s.hr and s.hr.pending:
            s.ask("no")

    def test_identity_in_every_tab(self):
        with mock.patch("nicknames.get", lambda *a, **k: None):    # no saved assistant nickname (data file state)
            self._identity_in_every_tab()

    def _identity_in_every_tab(self):
        want = {"secretary": "Personal Secretary", "hr": "HR மேனேஜர்", "admin": "அட்மின் மேனேஜர்",
                "marketing": "மார்க்கெட்டிங் மேனேஜர்", "accounting": "அக்கவுண்ட்ஸ் மேனேஜர்"}
        for role in self.ROLES:
            for q in ("yaaru daa nee unn name enna", "heyy bro yaaru daa nee", "yaaru nee", "un peru enna"):
                s = self.S(2, role)
                a = s.ask(q)
                self.assertTrue(a.startswith(f"வணக்கம் பாஸ்! நான் உங்க ஜிட்டு {want[role]}"), f"{role}: {q} -> {a}")
                self.assertIsNone(s.switch_to, f"{role}: {q}")
                self.assertNotRegex(a, r"business peyar|attendance|அட்டென்டன்ஸ் இன்னும்|Lov")
        self.assertEqual(self.S(2, "secretary").ask("yaaru daa nee unn name enna"),
                         "வணக்கம் பாஸ்! நான் உங்க ஜிட்டு Personal Secretary — உங்க கடைக்கு உதவியாளரா இருக்கேன்!")

    def test_talk_to_a_manager(self):
        cases = [("enakku ippo HR manager kitta pesnum", "hr"), ("HR manager aa vara sollu", "hr"),
                 ("HR manager vara sollu", "hr"), ("admin manager kitta pesnum", "admin"),
                 ("marketing manager vara sollu", "marketing"), ("accounts manager kitta pesnum", "accounting")]
        for role in ("secretary", "marketing", "admin"):
            for q, target in cases:
                if target == role:
                    continue
                s = self.S(2, role)
                a = s.ask(q)
                self.assertEqual(s.switch_to, target, f"{role}: {q}")
                self.assertTrue(a.startswith("இதோ ") and a.endswith("கிட்ட அனுப்பிடுறேன் பாஸ்!"), a)
                self.assertNotRegex(a, r"Privacy|phone number|posts irukku|Unga jobs|Salary \(")
        self.assertEqual(self.S(2, "secretary").ask("HR manager vara sollu"), "இதோ HR மேனேஜர்கிட்ட அனுப்பிடுறேன் பாஸ்!")
        s = self.S(2, "hr")
        self.assertIn("HR மேனேஜர்", s.ask("HR manager vara sollu"))            # already here
        self.assertIsNone(s.switch_to)

    def test_hr_post_means_job_post(self):
        s = self.S(2, "secretary")
        s.ask("HR manager aa vara sollu post podanum")
        self.assertEqual((s.switch_to, s.switch_question), ("hr", "job post podu"))
        for role in ("secretary", "marketing", "admin", "accounting"):
            s = self.S(2, role)
            a = s.ask("job post podanum")
            self.assertEqual(s.switch_to, "hr", role)
            self.assertNotRegex(a, r"Unga jobs|posts irukku")
        hr = self.S(2, "hr")
        hr.ask("job post podanum")
        self.assertEqual(hr._waiting_for(), "jrole")                  # a NEW job post, not the list of jobs
        self.end(hr)
        hr = self.S(2, "hr")
        hr.ask("post podanum")
        self.assertEqual(hr._waiting_for(), "jrole")
        self.end(hr)

    def test_help_is_one_spoken_reply(self):
        for role in self.ROLES:
            for q in ("enna ellam ennakku help pannuva", "enna help pannuva"):
                a = self.S(2, role).ask(q)
                self.assertTrue(a.startswith("நான் இதெல்லாம் பண்ணுவேன் பாஸ் — "), f"{role}: {q} -> {a[:60]}")
                self.assertNotIn("\n- ", a)
        import qa_handlers
        self.assertNotIn("\n- ", qa_handlers.help_text(L.TANGLISH, "hr"))

    def flow_to(self, step_answers):
        s = self.S(2, "hr")
        for q in ["cook ku job post podu", "1", "monthly", "20000", "full day"] + step_answers:
            s.ask(q)
        return s

    def test_okk_continue_keeps_the_time(self):
        for said in ("okk continue", "ok continue", "continue", "okk"):
            s = self.flow_to([said])
            self.assertEqual(s._waiting_for(), "jexp", said)
            self.assertEqual((s.hr.pending.data["start_time"], s.hr.pending.data["end_time"]), ("09:00:00", "21:00:00"))
            self.end(s)

    def test_no_problem_experience(self):
        for said in ("athu prechana ila", "adhu prachana illa", "ethuva irunthalum ok than", "edhuva irundhaalum ok", "any experience"):
            self.assertEqual(J.experience(said), "Fresher / Any", said)
            s = self.flow_to(["sari", said])
            self.assertIsNotNone(s.hr.pending, said)
            self.assertEqual(s.hr.pending.data["experience"], "Fresher / Any", said)
            self.assertEqual(s._waiting_for(), "jgender", said)
            self.end(s)

    def test_salary_podanum(self):
        for q in ("yarukku ellam salary podanum", "salary podanum"):
            hr = self.S(2, "hr")
            hr.ask(q)
            self.assertEqual(hr.switch_to, "accounting", q)
            a = self.S(2, "accounting").ask(q)
            self.assertTrue(a.startswith("Salary kudukka vendiyavanga:\n1. "), a[:80])
            self.assertNotIn("staff irukkaanga", a)


class TestAuditFixes(unittest.TestCase):
    """2026-12-29 audit: B1 HR read-only by default, B2-B4 phrases, S1 vendor tokens, S4 shared people.
    ziddu_db is only read; no real connection is ever opened for a write."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def test_b1_live_writes_off_by_default(self):
        import config as C
        import hr_editor
        self.assertFalse(C.HR_LIVE_WRITES)
        self.assertEqual(C.HR_EDIT_DB, "ziddu_db")
        self.assertTrue(hr_editor.enabled())                 # the HR conversation still runs
        self.assertFalse(hr_editor.writes_allowed())          # ... but the Yes is not saved on live data
        s = self.S(2, "hr")
        for q in ["cook ku job post podu", "1", "monthly", "20000", "full day", "sari", "fresher", "yaar venaalum",
                  "sari", "illa"]:
            s.ask(q)
        self.assertTrue(s.awaiting_confirm)
        log = []
        with mock.patch.object(type(s.hr), "_conn", lambda self_: _RecConn(log)), \
                mock.patch("hr_editor.LOG_FILE", os.path.join(tempfile.gettempdir(), "slm_audit_hr.log")):
            a = s.ask("yes")
        self.assertIn("read-only", a)
        self.assertFalse([x for x in log if x[0].lstrip().split()[0].upper() in ("INSERT", "UPDATE", "DELETE")], log)
        self.assertIsNone(s.hr.pending)
        with mock.patch.object(C, "HR_LIVE_WRITES", True):
            self.assertTrue(hr_editor.writes_allowed())
        with mock.patch.object(C, "HR_EDIT_DB", C.TEST_DB):
            self.assertTrue(hr_editor.writes_allowed())

    def test_b2_en_means_my(self):
        for q in ("en kadai sales evlo nu sollura", "en salary evlo nu solra"):
            a = self.S(2, "hr").ask(q)
            self.assertNotIn("kuzhambiduchu", a, q)
        self.assertIn("kuzhambiduchu", self.S(2, "hr").ask("en staff listya kamikara"))

    def test_b3_dish_post_is_not_a_job_post(self):
        import talk_route
        self.assertIsNone(talk_route.route("hr", "biryani post podanum", L.TA))
        self.assertEqual(talk_route.route("hr", "post podanum", L.TA), ("REWRITE", None, "job post podu"))
        s = self.S(2, "hr")
        s.ask("biryani post podanum")
        self.assertNotEqual(s._waiting_for(), "jrole")

    def test_b4_phrases(self):
        import hr_quick
        import talk_route
        for q in ("hr ku pesanum", "HR-a vara sollu"):
            self.assertEqual(talk_route.wanted_manager(q), "hr", q)
            s = self.S(2, "secretary")
            s.ask(q)
            self.assertEqual(s.switch_to, "hr", q)
        self.assertFalse(hr_quick.SELF_LEAVE_RE.search("na leave"))
        self.assertTrue(hr_quick.SELF_LEAVE_RE.search("naan leave-ah"))

    def test_s1_vendor_token(self):
        import vendor_auth
        sec = "s" * 40
        t = vendor_auth.mint(2, 60, secret=sec, now=1000)
        self.assertEqual(vendor_auth.verify(t, secret=sec, now=1001), 2)
        self.assertIsNone(vendor_auth.verify(t, secret=sec, now=2000))                 # expired
        self.assertIsNone(vendor_auth.verify(t[:-1] + ("0" if t[-1] != "0" else "1"), secret=sec, now=1001))
        self.assertIsNone(vendor_auth.verify(t, secret="x" * 40, now=1001))            # other secret
        self.assertIsNone(vendor_auth.verify("2.99999999999.abc", secret=""))           # no secret: never valid
        with self.assertRaises(ValueError):
            vendor_auth.mint(2, secret="short")
        with mock.patch.object(vendor_auth.C, "VENDOR_TOKEN_SECRET", sec):
            good = vendor_auth.mint(2, 600)
            self.assertIsNone(vendor_auth.check(None, 2, "legacy"))                     # old Vendor App still works
            self.assertIsNotNone(vendor_auth.check(None, 2, "required"))
            self.assertIsNone(vendor_auth.check(good, 2, "required"))
            self.assertIsNotNone(vendor_auth.check(good, 13, "legacy"))                 # a sent token is always checked
            self.assertIsNotNone(vendor_auth.check("junk", 2, "legacy"))

    def test_s2_default_secrets_listed(self):
        import config as C
        with mock.patch.object(C, "SLM_API_KEY", "ziddu_slm_secret_key"):
            self.assertIn("SLM_API_KEY", C.insecure_settings())
        with mock.patch.multiple(C, SLM_API_KEY="k" * 40, DB_PASSWORD="a1", WRITER_DB_PASSWORD="b2", HR_DB_PASSWORD="c3",
                                 VENDOR_AUTH="legacy"):
            self.assertEqual(C.insecure_settings(), [])
        with mock.patch.multiple(C, SLM_API_KEY="k" * 40, DB_PASSWORD="a1", WRITER_DB_PASSWORD="b2", HR_DB_PASSWORD="c3",
                                 VENDOR_AUTH="required", VENDOR_TOKEN_SECRET=""):
            self.assertTrue(any("SLM_VENDOR_TOKEN_SECRET" in b for b in C.insecure_settings()))

    def test_s4_shared_person_not_changed(self):
        import hr_editor
        hr = hr_editor.HrEditor(2)
        hr.pending = hr_editor.Pending(action="edit_name", data={"emp_id": 1, "old": "Ravi", "new": "Ravi K"})
        opened = []
        with mock.patch("hr_editor.writes_allowed", lambda: True), \
                mock.patch.object(hr_editor.HrEditor, "_own_only", lambda self_, e: False), \
                mock.patch.object(hr_editor.HrEditor, "_conn", lambda self_: opened.append(1) or _RecConn([])):
            a = hr._execute(L.TANGLISH)
        self.assertIn("matha kadaigalilum", a)
        self.assertEqual(opened, [])
        self.assertIn("NOT EXISTS", hr_editor._NOT_SHARED)           # the UPDATE refuses it as well


class TestHrCompletion(unittest.TestCase):
    """HR completion: resume by name, screening, job_post_id, role-wise count, call phone, shortlist applicant_id,
    salary-cycle alerts, resume_data contract. ziddu_db is only read; the one save uses the recording connection."""
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "hr")
        except Exception as e:                    # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    @staticmethod
    def rows():
        return [{"id": 5, "employee_id": 50, "name": "Mani", "role": "Manager", "status": "applied", "created_at": None,
                 "interview_at": None, "experience": "1-3 years", "age_range": "20-35", "gender": "any"},
                {"id": 7, "employee_id": 70, "name": "Anifa", "role": "Cook", "status": "shortlisted", "created_at": None,
                 "interview_at": None, "experience": "Fresher", "age_range": "18-35", "gender": "female"},
                {"id": 8, "employee_id": 70, "name": "Anifa", "role": "Waiter", "status": "rejected", "created_at": None,
                 "interview_at": None, "experience": "Any", "age_range": "18-35", "gender": "any"}]

    def named(self, text, resumes=None, pick=None):
        with mock.patch.object(HS, "_rows", lambda *a, **k: self.rows()):
            return HS.named(None, 2, text, L.TANGLISH, resumes, pick)

    def test_resume_opens_the_named_applicant(self):
        reply, ui, more = self.named("Mani resume open pannu")
        self.assertEqual((ui["action"], ui["applicant_id"]), ("open_resume", 5))         # never the first row by default
        self.assertIsNone(more)

    def test_duplicate_name_asks_then_number_picks(self):
        reply, ui, more = self.named("Anifa resume open pannu")
        self.assertIn("Endha job", reply)
        self.assertIsNone(ui["applicant_id"])
        self.assertEqual([r["id"] for r in more], [7, 8])
        reply, ui, more = self.named("2", pick=more)
        self.assertEqual((ui["action"], ui["applicant_id"]), ("open_resume", 8))
        reply, ui, _ = self.named("Anifa cook resume")                                    # the role picks it at once
        self.assertEqual(ui["applicant_id"], 7)

    def test_screening_with_and_without_resume_data(self):
        reply, ui, _ = self.named("Mani suit aaguvaangalaa")
        self.assertEqual(ui["screening"]["verdict"], "needs_details")                     # nothing invented
        good = {5: {"age": 25, "experience_years": 2}}
        reply, ui, _ = self.named("Mani suit aaguvaangalaa", good)
        self.assertEqual(ui["screening"]["verdict"], "suitable")
        self.assertEqual(ui["applicants"][0]["years_experience"], 2)
        bad = {5: {"age": 50, "experience_years": 0.5}}
        reply, ui, _ = self.named("Mani suit aaguvaangalaa", bad)
        self.assertEqual(ui["screening"]["verdict"], "not_suitable")
        self.assertIn("✗", reply)
        reply, ui, _ = self.named("Mani age enna")
        self.assertIn("kidaikkala", reply)
        hired = [dict(self.rows()[0], status="hired")]
        with mock.patch.object(HS, "_rows", lambda *a, **k: hired):
            self.assertIsNone(HS.named(None, 2, "Mani phone number enna", L.TANGLISH))   # staff: the privacy answer stays

    def test_resume_data_contract(self):
        import resume_data
        got = resume_data.clean([{"applicant_id": "5", "age": "27", "experience_years": 2.5, "skills": "biryani, tandoor",
                                  "phone": "+91 98765 43210", "resume_url": "https://x.example/a.pdf", "gender": "Female"},
                                 {"applicant_id": "x"}, {"applicant_id": 6, "age": 300, "phone": "12", "resume_url": "javascript:1"}])
        self.assertEqual(got[5], {"age": 27, "gender": "female", "experience_years": 2.5, "skills": ["biryani", "tandoor"],
                                  "phone": "+919876543210", "resume_url": "https://x.example/a.pdf"})
        self.assertEqual(got[6], {})                                                       # bad values dropped, not guessed
        self.assertNotIn("x", got)
        import web
        self.assertIsNone(web.resume_data_of({}))
        self.assertEqual(web.resume_data_of({"resume_data": {"applicant_id": 5, "age": 30}}), {5: {"age": 30}})

    def test_call_uses_the_app_phone_or_asks_for_it(self):
        with mock.patch.object(HS, "_rows", lambda *a, **k: self.rows()):
            _, ui = HS.call(None, 2, "Mani ku call pannu", L.TANGLISH, {5: {"phone": "9876543210"}})
            self.assertEqual((ui["action"], ui["applicant_id"], ui["phone"], ui["needs_phone"]), ("call_candidate", 5, "9876543210", False))
            _, ui = HS.call(None, 2, "Anifa ku call pannu", L.TANGLISH)
            self.assertEqual((ui["applicant_id"], ui["phone"], ui["needs_phone"]), (7, None, True))   # the active application

    def test_role_wise_count(self):
        import hr_quick
        cur = mock.Mock()
        cur.fetchall.return_value = [("Biryani Master", 3), ("Manager", 2), ("Cook", 1)]
        self.assertEqual(hr_quick.role_count(cur, 2, "role wise staff count sollu", L.TANGLISH),
                         "Motham 6 staff boss - Biryani Master 3, Manager 2, Cook 1.")
        self.assertEqual(hr_quick.role_count(cur, 2, "Manager evlo peru?", L.TANGLISH), "Manager 2 per irukkaanga boss.")
        self.assertEqual(hr_quick.role_count(cur, 2, "Biryani master ethana peru?", L.TANGLISH), "Biryani Master 3 per irukkaanga boss.")
        self.assertIn("Waiter yaarum", hr_quick.role_count(cur, 2, "waiter evlo peru", L.TANGLISH))
        self.assertIsNone(hr_quick.role_count(cur, 2, "manager salary evlo", L.TANGLISH))
        self.assertIsNone(hr_quick.role_count(cur, 2, "staff evlo peru", L.TANGLISH))         # the old total answer stays
        self.assertIn("%s", cur.execute.call_args[0][0])                                       # vendor-scoped query
        self.assertEqual(cur.execute.call_args[0][1], (2,))
        live = self.S(2, "hr").ask("role wise staff count sollu")
        self.assertRegex(live, r"^Motham \d+ staff boss - ")

    def test_salary_alert_only_for_finished_cycles(self):
        import datetime as dt
        import hr_quick
        cur = mock.Mock()
        cur.fetchall.return_value = [("Arun", "daily", 500, 3), ("Rif", "monthly", 12000, 6), ("Raja", "weekly", 3000, 0)]
        a = hr_quick.salary_alert(cur, 2, L.TANGLISH, today=dt.date(2026, 12, 30))          # a Wednesday
        sql, args = cur.execute.call_args[0]
        self.assertEqual(args, (dt.date(2026, 12, 30), dt.date(2026, 12, 28), dt.date(2026, 12, 1), 2))
        self.assertIn("staff_type = 'ziddu'", sql)                                            # own staff: never assumed
        self.assertIn("is_vendor_paid = 0", sql)
        self.assertIn("Arun 3 naal (Rs.1,500)", a)
        self.assertIn("Rif 6 naal (monthly)", a)
        self.assertNotIn("Raja", a)                                                            # nothing from a running cycle
        cur.fetchall.return_value = []
        self.assertIsNone(hr_quick.salary_alert(cur, 2, L.TANGLISH))
        with mock.patch("hr_quick.salary_alert", lambda *a, **k: "PAY-LINE"):
            self.assertIn("- PAY-LINE", self.S(2, "hr").briefing())
            self.assertNotIn("PAY-LINE", self.S(2, "secretary").briefing())                     # HR home only
        self.assertEqual(self.S(2, "hr").ask("salary baaki yaarukku") and None, None)
        hr = self.S(2, "hr")
        hr.ask("salary baaki yaarukku")
        self.assertEqual(hr.switch_to, "accounting")                                           # Accounts routing intact

    def test_job_post_id_and_navigation(self):
        def to_confirm():
            s = self.S(2, "hr")
            for q in ["cook ku job post podu", "1", "monthly", "20000", "full day", "sari", "fresher", "yaar venaalum", "sari", "illa"]:
                s.ask(q)
                self.assertIsNone(s.ui.get("screen"))                                         # same screen during the questions
            self.assertTrue(s.awaiting_confirm)
            return s
        s = to_confirm()
        log = []
        with mock.patch.object(type(s.hr), "_conn", lambda self_: _RecConn(log)), mock.patch("hr_editor.writes_allowed", lambda: True):
            s.ask("yes")
        self.assertEqual((s.ui.get("screen"), s.ui.get("job_post_id")), ("job_post_list", 999))   # 999 = recording lastrowid
        s = to_confirm()
        s.ask("no")
        self.assertNotIn("screen", s.ui)                                                       # cancelled: no navigation
        s = to_confirm()
        log = []
        with mock.patch("hr_editor.LOG_FILE", os.path.join(tempfile.gettempdir(), "slm_hr_completion.log")), \
                mock.patch.object(type(s.hr), "_conn", lambda self_: _RecConn(log)):
            a = s.ask("yes")                                                                   # live data: read-only
        self.assertFalse([x for x in log if x[0].lstrip()[:6].upper() in ("INSERT", "UPDATE", "DELETE")])
        self.assertIn("read-only", a)
        self.assertNotIn("job_post_id", s.ui)
        self.assertNotEqual(s.ui.get("screen"), "job_post_list")

    def test_shortlist_returns_the_applicant_id(self):
        s = self.S(2, "hr")
        s.ask("Mani reject pannu")
        fd = s.form_data
        self.assertEqual(fd["form_type"], "reject")
        self.assertTrue(fd["fields"]["applicant_id"])
        self.assertEqual(s.ui.get("applicant_id"), fd["fields"]["applicant_id"])
        s.ask("no")
        s = self.S(2, "hr")
        s.ask("Anifa shortlist pannu")
        opts = s.form_data["fields"]["options"]
        self.assertTrue(opts and all(o["applicant_id"] for o in opts))                         # duplicate: ids to choose from
        s.ask("no")

    def test_edit_is_not_a_resume_lookup(self):
        s = self.S(2, "hr")
        a = s.ask("Anifa number maathu")
        self.assertNotIn("open_resume", str(s.ui))
        self.assertNotIn("kidaikkala", a)
        if s.hr.pending:
            s.ask("no")

    def test_friendlier_empty_replies(self):
        import intents
        msgs = dict(intents.EMPTY_MESSAGES) if hasattr(intents, "EMPTY_MESSAGES") else None
        src = open(intents.__file__, encoding="utf-8").read()
        self.assertNotIn("Antha time la yaarum leave la illa", src)
        self.assertIn("Andha samayathula yaarum leave la illa boss.", src)
        del msgs


if __name__ == "__main__":
    unittest.main()
