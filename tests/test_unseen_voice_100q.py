"""100-Query Unseen Paraphrased Voice Stress Test (20 unseen queries per agent across all 5 manager tabs).

Tests natural, colloquial Tamil & Tanglish phrases, Chrome ta-IN phonetic mishearings,
indirect questions, regional slang, and casual conversational phrasing without mutating
production DB state permanently.
"""
import os
import sys
import re
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


BAD_FALLBACKS = (
    "சரியாகப் புரியவில்லை",
    "puriyala",
    "தயவுசெய்து மீண்டும்",
    "ziddu data la illa",
)


class TestUnseenVoice100Q(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from secretary import Secretary
            cls.S = Secretary
            Secretary(2, "secretary")
        except Exception as e:  # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def ask(self, role, q):
        s = self.S(2, role)
        return s, s.ask(q)

    def assert_grounded(self, ans, q):
        low = (ans or "").lower()
        self.assertTrue(len(low.strip()) > 0, f"Empty answer for: {q}")
        for bad in BAD_FALLBACKS:
            self.assertNotIn(bad.lower(), low, f"Fallback '{bad}' hit for '{q}': {ans}")

    def run_cases(self, cases):
        for label, fn in cases:
            with self.subTest(case=label):
                fn()

    # ------------------------------------------------------------------
    # 1. PERSONAL SECRETARY (20 unseen queries)
    # ------------------------------------------------------------------
    def test_01_secretary_20q(self):
        def c1():
            _, a = self.ask("secretary", "inniku kadai nilamai eppadi irukku, oru overview sollu")
            self.assert_grounded(a, "daily overview")
            self.assertTrue("sales" in a.lower() or "staff" in a.lower() or "விற்பனை" in a or "ஸ்டாப்" in a, a)

        def c2():
            _, a = self.ask("secretary", "business konjam dull-a irukku enna seiyalam?")
            self.assert_grounded(a, "business dull")
            self.assertTrue("1." in a or "offer" in a.lower() or "priority" in a.lower() or "plan" in a.lower(), a)

        def c3():
            _, a = self.ask("secretary", "வியாபாரம் கொஞ்சம் மந்தமா இருக்கு என்ன செய்யலாம் சஜஷன் சொல்லு")
            self.assert_grounded(a, "tamil growth suggestion")
            self.assertTrue("1." in a or "திட்டம்" in a or "ஆஃபர்" in a or "offer" in a.lower(), a)

        def c4():
            _, a = self.ask("secretary", "arun-ku inniku leave pottutu, chicken biryani-ku 15% offer poster podu, apram pending bill sollu")
            self.assert_grounded(a, "multitask chain")
            self.assertTrue("1." in a and "2." in a, a)

        def c5():
            _, a = self.ask("secretary", "shop-la edhaavadhu prachana irukka, alerts ellam check pannu")
            self.assert_grounded(a, "risk check")
            self.assertTrue("risk" in a.lower() or "alert" in a.lower() or "bill" in a.lower() or "பிரச்சனை" in a or "அலர்ட்" in a, a)

        def c6():
            _, a = self.ask("secretary", "கடையில ஏதாவது பிரச்சனை இருக்கா ரிஸ்க் செக் பண்ணு")
            self.assert_grounded(a, "tamil risk check")
            self.assertTrue("ரிஸ்க்" in a or "பில்" in a or "விற்பனை" in a or "alert" in a.lower() or "risk" in a.lower(), a)

        def c7():
            _, a = self.ask("secretary", "yen inniku viyabaram romba kammiya irukku?")
            self.assert_grounded(a, "why sales low")
            self.assertTrue("15%" in a or "offer" in a.lower() or "poster" in a.lower(), a)

        def c8():
            s, a1 = self.ask("secretary", "ஏன் இவ்ளோ செல் கம்மியா இருக்கு")
            self.assertTrue("15%" in a1 or "ஆஃபர்" in a1, a1)
            a2 = s.ask("சரி போடு")
            self.assert_grounded(a2, "follow-up sari podu")
            self.assertNotIn("என்ன பண்ணலாம்", a2)

        def c9():
            _, a = self.ask("secretary", "unkitta naa enna enna vishayam lam kettukalam?")
            self.assert_grounded(a, "sec capability tanglish")
            self.assertTrue("hr" in a.lower() or "marketing" in a.lower() or "accounts" in a.lower() or "summary" in a.lower() or "idhellaam pannuven" in a, a)

        def c10():
            _, a = self.ask("secretary", "உன்கிட்ட நான் என்னென்ன விஷயம் கேட்க முடியும்?")
            self.assert_grounded(a, "sec capability tamil")
            self.assertTrue("கேட்கலாம்" in a or "இதெல்லாம் பண்ணுவேன்" in a or "விற்பனை" in a or "ஸ்டாப்" in a or "hr" in a.lower(), a)

        def c11():
            _, a = self.ask("secretary", "vanakkam boss")
            self.assert_grounded(a, "greeting")
            self.assertLess(len(a), 250)

        def c12():
            _, a = self.ask("secretary", "inniku enna enna pending vishayam irukku sollunga")
            self.assert_grounded(a, "pending digest")
            self.assertTrue("pending" in a.lower() or "bill" in a.lower() or "staff" in a.lower() or "sales" in a.lower() or "பில்" in a, a)

        def c13():
            s = self.S(2, "secretary")
            s.ask("inniku sales evlo?")
            rep = s.ask("நான் கேட்டத திரும்ப சொல்லு")
            self.assert_grounded(rep, "repeat tamil")
            self.assertTrue(len(rep) >= 10)

        def c14():
            _, a = self.ask("secretary", "namma shop-oda total revenue ippo evlo irukku?")
            self.assert_grounded(a, "sec revenue")
            self.assertTrue("rs." in a.lower() or "bill" in a.lower() or "sales" in a.lower(), a)

        def c15():
            _, a = self.ask("secretary", "namma kadaiyila motham ethana aalunga vela paakuraanga?")
            self.assert_grounded(a, "sec staff count")
            self.assertTrue("staff" in a.lower() or "arun" in a.lower() or "பேர்" in a or "ஸ்டாப்" in a, a)

        def c16():
            _, a = self.ask("secretary", "inniku yaar yaar kadaiyuku varala?")
            self.assert_grounded(a, "sec absent")

        def c17():
            _, a = self.ask("secretary", "ippo enna offer ellam odittu irukku?")
            self.assert_grounded(a, "sec offers")

        def c18():
            _, a = self.ask("secretary", "endha saapadu romba adhigama pogudhu?")
            self.assert_grounded(a, "sec top dish")

        def c19():
            _, a = self.ask("secretary", "customers enna feedback kuduthurukkaanga?")
            self.assert_grounded(a, "sec reviews")

        def c20():
            _, a = self.ask("secretary", "naalaikku kadaiyila enna plan pannalam?")
            self.assert_grounded(a, "sec tomorrow plan")
            self.assertTrue("1." in a or "plan" in a.lower() or "offer" in a.lower() or "திட்டம்" in a, a)

        self.run_cases([
            ("sec_01_daily_overview", c1), ("sec_02_business_dull", c2), ("sec_03_tamil_growth", c3),
            ("sec_04_multitask", c4), ("sec_05_risk_tanglish", c5), ("sec_06_risk_tamil", c6),
            ("sec_07_sales_drop_why", c7), ("sec_08_followup_sari_podu", c8), ("sec_09_help_tanglish", c9),
            ("sec_10_help_tamil", c10), ("sec_11_greeting", c11), ("sec_12_pending_digest", c12),
            ("sec_13_repeat_tamil", c13), ("sec_14_revenue", c14), ("sec_15_staff_count", c15),
            ("sec_16_absent", c16), ("sec_17_offers", c17), ("sec_18_top_dish", c18),
            ("sec_19_reviews", c19), ("sec_20_tomorrow_plan", c20),
        ])

    # ------------------------------------------------------------------
    # 2. HR MANAGER (20 unseen queries)
    # ------------------------------------------------------------------
    def test_02_hr_20q(self):
        def c1():
            _, a = self.ask("hr", "arun indha maasam evlo leave pottaan, avanukku kaiyila evlo tharanum?")
            self.assert_grounded(a, "arun net salary tanglish")
            self.assertTrue("base" in a.lower() or "net" in a.lower() or "rs." in a.lower(), a)

        def c2():
            _, a = self.ask("hr", "அருணுக்கு இந்த மாசம் எவ்வளவு சம்பளம் கொடுக்கணும் லீவ் கழிச்சு சொல்லு")
            self.assert_grounded(a, "arun net salary tamil")
            self.assertTrue("rs." in a.lower() or "சம்பளம்" in a or "அருண்" in a or "arun" in a.lower(), a)

        def c3():
            _, a = self.ask("hr", "inniku kadaiyila yaaru yaaru leave-la irukkaanga?")
            self.assert_grounded(a, "hr absent tanglish")

        def c4():
            _, a = self.ask("hr", "மிக யாரால இன்னைக்கு")
            self.assert_grounded(a, "hr absent noisy tamil")

        def c5():
            _, a = self.ask("hr", "namma kitta vela seiyura ellaaroda peru kaattu")
            self.assert_grounded(a, "hr staff list")
            self.assertTrue("arun" in a.lower() or "staff" in a.lower(), a)

        def c6():
            _, a = self.ask("hr", "அருண் அட்டென்டன்ஸ் டீடெயில்ஸ் காமி")
            self.assert_grounded(a, "hr staff attendance tamil")
            self.assertTrue("arun" in a.lower() or "அருண்" in a, a)

        def c7():
            _, a = self.ask("hr", "அருணோட டீடெயில்ஸ் சொல்லு")
            self.assert_grounded(a, "hr staff details tamil")
            self.assertTrue("arun" in a.lower() or "அருண்" in a, a)

        def c8():
            _, a = self.ask("hr", "cook-ku 18000 masam full time 9 to 9 job post ready pannu")
            self.assert_grounded(a, "hr oneshot job post")
            self.assertTrue("cook" in a.lower() and re.search(r"(?i)yes|confirm|post pannidavaa|போஸ்ட் பண்ணிடவா", a), a)

        def c9():
            s = self.S(2, "hr")
            s.ask("pudhu job post podu")
            s.ask("waiter")
            a = s.ask("டுவெண்ட்டி தவுசண்ட்")
            self.assert_grounded(a, "hr spoken tamil salary")
            self.assertNotIn("puriyala", a.lower())

        def c10():
            s = self.S(2, "hr")
            s.ask("job post podu")
            a = s.ask("ட்வீட்டருக்கு")
            self.assert_grounded(a, "hr waiter voice mishearing")
            self.assertNotIn("ட்வீட்டருக்கு", a)

        def c11():
            _, a = self.ask("hr", "arun-ku naalaikku kaichal-nu leave podu")
            self.assert_grounded(a, "hr leave mark")
            self.assertTrue("arun" in a.lower(), a)

        def c12():
            _, a = self.ask("hr", "அருண் லீவ் கேன்சல் பண்ணு")
            self.assert_grounded(a, "hr leave cancel tamil")
            self.assertTrue("arun" in a.lower() or "அருண்" in a or "leave" in a.lower() or "லீவ்" in a, a)

        def c13():
            _, a = self.ask("hr", "ippo enna enna job openings irukku?")
            self.assert_grounded(a, "hr live jobs")

        def c14():
            _, a = self.ask("hr", "velaiku apply pannavanga list kaattu")
            self.assert_grounded(a, "hr applicants list")

        def c15():
            _, a = self.ask("hr", "yaar yaaruku interview fix aayirukku?")
            self.assert_grounded(a, "hr interviews")

        def c16():
            _, a = self.ask("hr", "unkitta enna enna kelvi lam kekalam?")
            self.assert_grounded(a, "hr help")
            self.assertTrue("staff" in a.lower() or "leave" in a.lower() or "job" in a.lower() or "salary" in a.lower(), a)

        def c17():
            s = self.S(2, "hr")
            s.ask("job post podu")
            a = s.ask("வேண்டாம் நிறுத்து")
            self.assert_grounded(a, "hr cancel")
            self.assertTrue("cancel" in a.lower() or "சரி" in a, a)

        def c18():
            _, a = self.ask("hr", "chicken biryani-ku oru offer poster ready panni poduvoma?")
            self.assertTrue("marketing" in a.lower() or "மார்க்கெட்டிங்" in a, a)

        def c19():
            _, a = self.ask("hr", "pending bills evlo irukku?")
            self.assertTrue("accounts" in a.lower() or "அக்கவுண்ட்ஸ்" in a, a)

        def c20():
            _, a = self.ask("hr", "chicken biryani price evlo?")
            self.assertTrue("admin" in a.lower() or "அட்மின்" in a, a)

        self.run_cases([
            ("hr_01_net_salary_tanglish", c1), ("hr_02_net_salary_tamil", c2), ("hr_03_absent_tanglish", c3),
            ("hr_04_absent_noisy", c4), ("hr_05_staff_list", c5), ("hr_06_staff_att_tamil", c6),
            ("hr_07_staff_details_tamil", c7), ("hr_08_oneshot_job", c8), ("hr_09_spoken_salary", c9),
            ("hr_10_role_mishearing", c10), ("hr_11_leave_mark", c11), ("hr_12_leave_cancel", c12),
            ("hr_13_live_jobs", c13), ("hr_14_applicants", c14), ("hr_15_interviews", c15),
            ("hr_16_help", c16), ("hr_17_cancel_flow", c17), ("hr_18_ood_marketing", c18),
            ("hr_19_ood_accounts", c19), ("hr_20_ood_admin", c20),
        ])

    # ------------------------------------------------------------------
    # 3. ADMIN MANAGER (20 unseen queries)
    # ------------------------------------------------------------------
    def test_03_admin_20q(self):
        def c1_2():
            s = self.S(2, "admin")
            a_out = s.ask("mutton biryani mudinjiruchu")
            self.assert_grounded(a_out, "admin sold out")
            self.assertTrue("out of stock" in a_out.lower() or "kaali" in a_out.lower() or "sold" in a_out.lower() or "mutton" in a_out.lower(), a_out)
            a_in = s.ask("mutton biryani vandhuruchu")
            self.assert_grounded(a_in, "admin back in stock")
            self.assertTrue("available" in a_in.lower() or "ready" in a_in.lower() or "mutton" in a_in.lower(), a_in)

        def c3():
            _, a = self.ask("admin", "chicken biryani oru plate enna vilai?")
            self.assert_grounded(a, "admin dish price tanglish")
            self.assertTrue("rs." in a.lower() or "chicken" in a.lower(), a)

        def c4():
            _, a = self.ask("admin", "சிக்கன் பிரியாணி எவ்வளவு ரேட்?")
            self.assert_grounded(a, "admin dish price tamil")
            self.assertTrue("rs." in a.lower() or "பிரியாணி" in a or "chicken" in a.lower(), a)

        def c5():
            _, a = self.ask("admin", "kadaiyila irukura ella saapadu list-um kaattu")
            self.assert_grounded(a, "admin full menu")
            self.assertNotIn("innum kaattu", a.lower())

        def c6():
            _, a = self.ask("admin", "show aal list")
            self.assert_grounded(a, "admin show all list")
            self.assertNotIn("hr manager", a.lower())

        def c7():
            _, a = self.ask("admin", "menu ful list kaami")
            self.assert_grounded(a, "admin ful list")

        def c8():
            _, a = self.ask("admin", "pudhu dish add pannanum")
            self.assert_grounded(a, "admin menu add start")

        def c9():
            _, a = self.ask("admin", "veg biryani rate 260-nu maathu")
            self.assert_grounded(a, "admin price update")
            self.assertTrue("veg" in a.lower() or "260" in a or "yes" in a.lower(), a)

        def c10():
            _, a = self.ask("admin", "inniku customers enna feedback kuduthurukkaanga?")
            self.assert_grounded(a, "admin feedback list")

        def c11():
            _, a = self.ask("admin", "customer review-ku enna badhil podalam?")
            self.assert_grounded(a, "admin feedback reply tanglish")
            self.assertTrue("reply" in a.lower() or "thank" in a.lower() or "நன்றி" in a or "review" in a.lower(), a)

        def c12():
            _, a = self.ask("admin", "கஸ்டமர் ரிவ்யூக்கு என்ன பதில் போடலாம் சஜஸ்ட் பண்ணு")
            self.assert_grounded(a, "admin feedback reply tamil")

        def c13():
            _, a = self.ask("admin", "namma kadai peru enna?")
            self.assert_grounded(a, "admin shop name")

        def c14():
            _, a = self.ask("admin", "ippo enna oda shop oda nem a change mudiyumaa?")
            self.assert_grounded(a, "admin shop name change")

        def c15():
            _, a = self.ask("admin", "kadai eppo open aagum eppo mooduvaanga?")
            self.assert_grounded(a, "admin timings")

        def c16():
            _, a = self.ask("admin", "namma shop address enga irukku?")
            self.assert_grounded(a, "admin location")

        def c17():
            _, a = self.ask("admin", "rating kammiya vandha reviews enna irukku?")
            self.assert_grounded(a, "admin low reviews")

        def c18():
            _, a = self.ask("admin", "நான் உன்கிட்ட என்னெல்லாம் கேட்கலாம்?")
            self.assert_grounded(a, "admin help tamil")
            self.assertTrue("menu" in a.lower() or "feedback" in a.lower() or "shop" in a.lower() or "மெனு" in a, a)

        def c19():
            _, a = self.ask("admin", "pudhu cook job post podu")
            self.assertTrue("hr" in a.lower() or "எச்.ஆர்" in a, a)

        def c20():
            _, a = self.ask("admin", "chicken biryani-ku offer poster podu")
            self.assertTrue("marketing" in a.lower() or "மார்க்கெட்டிங்" in a, a)

        self.run_cases([
            ("adm_01_02_stock_toggle", c1_2), ("adm_03_price_tanglish", c3), ("adm_04_price_tamil", c4),
            ("adm_05_full_menu", c5), ("adm_06_show_aal", c6), ("adm_07_ful_list", c7),
            ("adm_08_menu_add", c8), ("adm_09_price_update", c9), ("adm_10_feedback_list", c10),
            ("adm_11_feedback_reply_tg", c11), ("adm_12_feedback_reply_ta", c12), ("adm_13_shop_name", c13),
            ("adm_14_shop_name_change", c14), ("adm_15_timings", c15), ("adm_16_location", c16),
            ("adm_17_low_reviews", c17), ("adm_18_help_tamil", c18), ("adm_19_ood_hr", c19),
            ("adm_20_ood_marketing", c20),
        ])

    # ------------------------------------------------------------------
    # 4. MARKETING MANAGER (20 unseen queries)
    # ------------------------------------------------------------------
    def test_04_marketing_20q(self):
        def c1():
            _, a = self.ask("marketing", "chicken biryani-ku oru nalla promo video ready pannu")
            self.assert_grounded(a, "mkt promo video")
            self.assertTrue("offer" in a.lower() or "video" in a.lower() or "discount" in a.lower() or "biriyani" in a.lower(), a)

        def c2():
            _, a = self.ask("marketing", "veg biryani 250-la irundhu 200-aakki poster podu")
            self.assert_grounded(a, "mkt price drop poster")
            self.assertTrue("50" in a or "poster" in a.lower() or "veg" in a.lower(), a)

        def c3():
            _, a = self.ask("marketing", "veg biryani ku 200 offer video podu")
            self.assert_grounded(a, "mkt price drop video")
            self.assertTrue("50" in a or "video" in a.lower() or "veg" in a.lower(), a)

        def c4():
            _, a = self.ask("marketing", "chicken biryani ku 20% offer podu")
            self.assert_grounded(a, "mkt 3way choice")
            self.assertIn("1. Poster", a)
            self.assertIn("2. Video", a)
            self.assertIn("3. App Offer", a)

        def c5():
            s = self.S(2, "marketing")
            s.ask("chicken biryani ku 20% offer podu")
            a = s.ask("ஒண்ணு")
            self.assert_grounded(a, "mkt spoken option 1")

        def c6():
            _, a = self.ask("marketing", "offer video poster create panriyaa?")
            self.assert_grounded(a, "mkt generic video no dish")
            self.assertNotIn("panriyaa", a.lower())
            self.assertTrue("dish" in a.lower() or "biriyani" in a.lower() or "biryani" in a.lower(), a)

        def c7():
            _, a = self.ask("marketing", "business-ku inniku enna offer poster podalam sollu")
            self.assert_grounded(a, "mkt offer idea")
            self.assertTrue("off" in a.lower() or "poster" in a.lower() or "biriyani" in a.lower() or "biryani" in a.lower(), a)

        def c8():
            s = self.S(2, "marketing")
            s.ask("chicken biryani ku 15% offer video")
            a = s.ask("idhu vendaam vera offer podu")
            self.assert_grounded(a, "mkt vera offer")
            self.assertTrue("vera" in a.lower() or "offer" in a.lower(), a)

        def c9():
            _, a = self.ask("marketing", "ippo namma kadaiyila enna enna active offer odudhu?")
            self.assert_grounded(a, "mkt active offers")
            self.assertNotIn("innum kaattu", a.lower())

        def c10():
            _, a = self.ask("marketing", "namma potta poster ellam evlo views and likes poyirukku?")
            self.assert_grounded(a, "mkt campaign analytics")
            self.assertTrue("view" in a.lower() or "like" in a.lower() or "poster" in a.lower() or "campaign" in a.lower(), a)

        def c11():
            _, a = self.ask("marketing", "நான் போட்ட போஸ்டர் எவ்வளவு வியூஸ் போயிருக்கு?")
            self.assert_grounded(a, "mkt campaign analytics tamil")

        def c12():
            _, a = self.ask("marketing", "மட்டன் பிரியாணிக்கு ஒரு ஆஃபர் வீடியோ")
            self.assert_grounded(a, "mkt tamil video trigger")
            self.assertTrue("mutton" in a.lower() or "offer" in a.lower() or "வீடியோ" in a or "ஆஃபர்" in a, a)

        def c13():
            _, a = self.ask("marketing", "namma kadaiyila endha item romba nalla pogudhu?")
            self.assert_grounded(a, "mkt top selling")

        def c14():
            _, a = self.ask("marketing", "endha saapadu romba kammiya sale aagudhu?")
            self.assert_grounded(a, "mkt slow moving")

        def c15():
            _, a = self.ask("marketing", "ippo namma shop oda revanyoo laam evlo irukku sek panna")
            self.assert_grounded(a, "mkt phonetic revenue")
            self.assertTrue("rs." in a.lower() or "bill" in a.lower(), a)

        def c16():
            s = self.S(2, "marketing")
            s.ask("chicken biryani ku 20% offer poster podu")
            a = s.ask("veg biryani ku same offer video podu")
            self.assert_grounded(a, "mkt same offer")

        def c17():
            s = self.S(2, "marketing")
            s.ask("chicken biryani ku 20% offer podu")
            a = s.ask("podatha cancel pannu")
            self.assert_grounded(a, "mkt cancel")
            self.assertTrue("cancel" in a.lower() or "சரி" in a, a)

        def c18():
            _, a = self.ask("marketing", "enna questions lam onkitta kekealm?")
            self.assert_grounded(a, "mkt help")
            self.assertTrue("poster" in a.lower() or "video" in a.lower() or "offer" in a.lower() or "campaign" in a.lower(), a)

        def c19():
            _, a = self.ask("marketing", "arun salary evlo?")
            self.assertTrue("hr" in a.lower() or "எச்.ஆர்" in a, a)

        def c20():
            _, a = self.ask("marketing", "pending bills-la edhu first kattanum?")
            self.assertTrue("accounts" in a.lower() or "அக்கவுண்ட்ஸ்" in a, a)

        self.run_cases([
            ("mkt_01_promo_video", c1), ("mkt_02_price_drop_poster", c2), ("mkt_03_price_drop_video", c3),
            ("mkt_04_3way_choice", c4), ("mkt_05_spoken_option_1", c5), ("mkt_06_generic_no_dish", c6),
            ("mkt_07_offer_idea", c7), ("mkt_08_vera_offer", c8), ("mkt_09_active_offers", c9),
            ("mkt_10_campaign_analytics", c10), ("mkt_11_campaign_tamil", c11), ("mkt_12_tamil_video", c12),
            ("mkt_13_top_selling", c13), ("mkt_14_slow_moving", c14), ("mkt_15_phonetic_revenue", c15),
            ("mkt_16_same_offer", c16), ("mkt_17_cancel", c17), ("mkt_18_help", c18),
            ("mkt_19_ood_hr", c19), ("mkt_20_ood_accounts", c20),
        ])

    # ------------------------------------------------------------------
    # 5. ACCOUNTS MANAGER (20 unseen queries)
    # ------------------------------------------------------------------
    def test_05_accounting_20q(self):
        def c1():
            _, a = self.ask("accounting", "kadaiyila vandhu saaptavanga ethana peru?")
            self.assert_grounded(a, "acc walkin tanglish")
            self.assertTrue("walk" in a.lower() or "dine" in a.lower() or "bill" in a.lower() or "peru" in a.lower() or "பேர்" in a, a)

        def c2():
            _, a = self.ask("accounting", "நீங்க நேரா வந்து சாப்பிடுவாங்க எத்தனை பேருக்கா")
            self.assert_grounded(a, "acc walkin tamil")

        def c3():
            _, a = self.ask("accounting", "app vazhiya order pannavanga ethana peru?")
            self.assert_grounded(a, "acc online tanglish")
            self.assertTrue("online" in a.lower() or "order" in a.lower() or "ஆர்டர்" in a, a)

        def c4():
            _, a = self.ask("accounting", "ஆன்லைன்ல ஆர்டர் பண்ணவங்க எத்தனை பேரு?")
            self.assert_grounded(a, "acc online tamil")

        def c5():
            _, a = self.ask("accounting", "pending bills-la edhu first kattanum?")
            self.assert_grounded(a, "acc bill priority")
            self.assertTrue("bill" in a.lower() or "pending" in a.lower() or "priority" in a.lower() or "rs." in a.lower(), a)

        def c6():
            _, a = self.ask("accounting", "பெண்டிங் பில்லுல எதை முதல்ல கட்டணும்?")
            self.assert_grounded(a, "acc bill priority tamil")

        def c7():
            _, a = self.ask("accounting", "namma kadaiyoda motha expenses evlo aachu?")
            self.assert_grounded(a, "acc expenses tanglish")
            self.assertTrue("expense" in a.lower() or "bill" in a.lower() or "salary" in a.lower() or "rs." in a.lower(), a)

        def c8():
            _, a = self.ask("accounting", "நாம என்னென்ன எக்ஸ்பென்ஸ் எல்லாம் பார்த்தோம்?")
            self.assert_grounded(a, "acc expenses tamil")

        def c9():
            _, a = self.ask("accounting", "inniku billing motham evlo aayirukku?")
            self.assert_grounded(a, "acc today billing")
            self.assertTrue("rs." in a.lower() or "bill" in a.lower() or "sales" in a.lower() or "விற்பனை" in a, a)

        def c10():
            _, a = self.ask("accounting", "ella pending bills list-um kaattu")
            self.assert_grounded(a, "acc full pending bills")
            self.assertNotIn("innum kaattu", a.lower())

        def c11():
            _, a = self.ask("accounting", "kattina bills ellam kaattu")
            self.assert_grounded(a, "acc paid bills")

        def c12():
            _, a = self.ask("accounting", "போன மாசம் எவ்வளவு பில்லிங் ஆச்சு?")
            self.assert_grounded(a, "acc last month")

        def c13():
            _, a = self.ask("accounting", "indha maasam sales evlo?")
            self.assert_grounded(a, "acc this month")

        def c14():
            _, a = self.ask("accounting", "Call.")
            self.assert_grounded(a, "acc call greeting")
            self.assertNotIn("hr manager", a.lower())

        def c15():
            _, a = self.ask("accounting", "Now I got any questions!")
            self.assert_grounded(a, "acc help english mishearing")
            self.assertTrue("bill" in a.lower() or "walk" in a.lower() or "order" in a.lower(), a)

        def c16():
            _, a = self.ask("accounting", "நான் உன்கிட்ட என்னென்ன கேக்கலாம்?")
            self.assert_grounded(a, "acc help tamil")

        def c17():
            _, a = self.ask("accounting", "அப்போ எப்படி பார்க்கணும்?")
            self.assert_grounded(a, "acc how to view")

        def c18():
            _, a = self.ask("accounting", "arun inniku leave pottirukkaana?")
            self.assertTrue("hr" in a.lower() or "எச்.ஆர்" in a, a)

        def c19():
            _, a = self.ask("accounting", "chicken biryani evlo rate?")
            self.assertTrue("admin" in a.lower() or "அட்மின்" in a, a)

        def c20():
            _, a = self.ask("accounting", "chicken biryani-ku poster podu")
            self.assertTrue("marketing" in a.lower() or "மார்க்கெட்டிங்" in a, a)

        self.run_cases([
            ("acc_01_walkin_tanglish", c1), ("acc_02_walkin_tamil", c2), ("acc_03_online_tanglish", c3),
            ("acc_04_online_tamil", c4), ("acc_05_bill_priority_tg", c5), ("acc_06_bill_priority_ta", c6),
            ("acc_07_expenses_tg", c7), ("acc_08_expenses_ta", c8), ("acc_09_today_billing", c9),
            ("acc_10_full_pending", c10), ("acc_11_paid_bills", c11), ("acc_12_last_month", c12),
            ("acc_13_this_month", c13), ("acc_14_call_greeting", c14), ("acc_15_now_i_got_questions", c15),
            ("acc_16_help_tamil", c16), ("acc_17_how_to_view", c17), ("acc_18_ood_hr", c18),
            ("acc_19_ood_admin", c19), ("acc_20_ood_marketing", c20),
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
