"""HR job post: the conversation STATE after every turn, in real-life orders (answers out of order, corrections,
repeats, complaints, Tamil / Tanglish / spoken-English speech text, agent trips, the whole flow to the Yes / No).

REAL = the exact "sent" text of the manual microphone test of 2026-12-30 16:44 (data/logs/voice_clips/transcripts.jsonl,
browser ta-IN); everything else is SIMULATED speech-to-text text. Read-only on ziddu_db: no "yes" is ever sent.
"""
import itertools
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_patches = []
_ids = itertools.count(1)
Q = {"role": r"endha velaikku|எந்த வேலைக்கு|which job|role peru|வேலையின் பெயர|குக், வெயிட்டர்|cook, waiter",
     "count": r"ethana per|எத்தனை பேர்|how many|number|எண்",
     "kind": r"monthly ah|மன்த்லியா|monthly, daily|மன்த்லி, டெய்லி",
     "amount": r"amount|அமௌன்ட்|how much salary|15000",
     "shift": r"endha shift|எந்த ஷிஃப்ட்|which shift|morning, evening|மார்னிங், ஈவினிங்|மார்னிங் / ஈவினிங்",
     "timing": r"vaikkalaa|வைக்கலா|keep|idhe time|இதே டைம|8 AM to 4 PM|10 to 8",
     "exp": r"experience|எக்ஸ்பீரியன்ஸ்|ஃப்ரெஷர்|fresher",
     "gender": r"male, female|மேல், ஃபீமேல்|மேல் / ஃபீமேல்|male / female",
     "age": r"age range|ஏஜ் ரேஞ்ச்|20 to 40",
     "benefits": r"food, stay|ஃபுட், ஸ்டே|ஃபுட் / ஸ்டே|food / stay",
     "summary": r"(?s)yes|ஆமா|confirm|சரியா|podalaamaa|போடலாமா|pannalaamaa|பண்ணலாமா|post\s+pann|போஸ்ட்"}
STEP_OF = {"role": "jrole", "count": "vacancies", "kind": "jkind", "amount": "jsalary", "shift": "jshift",
           "timing": "jtiming", "exp": "jexp", "gender": "jgender", "age": "jage", "benefits": "jbenefits", "summary": "confirm"}
TO = {"role": [], "count": ["Waiter job post podu"], "kind": ["Waiter job post podu", "2"],
      "amount": ["Waiter job post podu", "2", "monthly"], "shift": ["Waiter job post podu", "2", "monthly", "15000"],
      "timing": ["Waiter job post podu", "2", "monthly", "15000", "full day"],
      "exp": ["Waiter job post podu", "2", "monthly", "15000", "full day", "ok"],
      "gender": ["Waiter job post podu", "2", "monthly", "15000", "full day", "ok", "fresher"],
      "age": ["Waiter job post podu", "2", "monthly", "15000", "full day", "ok", "fresher", "yaar venaalum"],
      "benefits": ["Waiter job post podu", "2", "monthly", "15000", "full day", "ok", "fresher", "yaar venaalum", "ok"]}
KEEP = ("jrole", "vacancies", "kind", "amount", "shift", "start_time", "experience", "gender", "age_range", "benefits")


def setUpModule():
    import media_bridge as M
    for name in ("create_offer_poster", "create_offer_video", "refresh_poster"):
        if hasattr(M.MediaBridge, name):
            p = mock.patch.object(M.MediaBridge, name, lambda *a, **k: {"ok": False, "text": "BLOCKED"})
            p.start()
            _patches.append(p)
    for env in ({"SLM_UNRECOGNIZED_LOG": os.path.join(tempfile.gettempdir(), "slm_unrec_hr_state.jsonl")},
                {"SLM_HR_LIVE_WRITES": "0"}):
        p = mock.patch.dict(os.environ, env)
        p.start()
        _patches.append(p)


def tearDownModule():
    while _patches:
        _patches.pop().stop()


class TestJobPostState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import web
            cls.web = web
            web.answer("hr-state-probe", 2, "hr", "vanakkam")
        except Exception as e:                                  # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def setUp(self):
        self.src = f"hr-state-{next(_ids)}"

    def tearDown(self):
        for (src, vid, role), s in list(self.web._sessions.items()):
            if src == self.src and getattr(s["sec"], "hr", None) and s["sec"].hr.pending:
                s["sec"].hr.cancel()
        self.web.reset_conversations(self.src, 2)

    def pend(self):
        s = self.web._sessions.get((self.src, 2, "hr"))
        return s and s["sec"].hr and s["sec"].hr.pending

    def run_turns(self, start, turns, role="hr"):
        """start: a step name to reach with plain answers; turns: [(say, {field: value}, next question key)].
        After EVERY turn: the post still exists, the named fields hold, every earlier field is unchanged unless
        named, and the question asked is the expected one (by the stored step, not only the text)."""
        for q in TO[start]:
            self.web.answer(self.src, 2, "hr", q)
        p = self.pend()
        for q, fields, nxt in turns:
            p = self.pend()
            before = {k: p.data.get(k) for k in KEEP} if p else {}
            r = self.web.answer(self.src, 2, role, q)
            a = r["answer"].replace("\n", " ")
            self.assertNotIn("switch_to", r, q)
            p = self.pend()
            self.assertIsNotNone(p, f"job post lost after {q!r}: {a}")
            for k, v in fields.items():
                self.assertEqual(p.data.get(k), v, f"{k} after {q!r}: {a}")
            for k, v in before.items():
                if k not in fields and not (k in ("start_time",) and "shift" in fields) and v is not None:
                    self.assertEqual(p.data.get(k), v, f"{k} changed by {q!r}: {a}")
            self.assertEqual(p.waiting, STEP_OF[nxt], f"pending step after {q!r}: {a}")
            self.assertRegex(a, "(?i)" + Q[nxt], q)
        return p

    # ---------------------------------------------------------------- REAL (manual mic test, 2026-12-30 16:44)
    def test_real_manual_session(self):
        self.run_turns("role", [
            ("seri job post podalaamaa?", {"jrole": None}, "role"),          # "seri" is no role
            ("என்ன ஜாபுனு கேட்க வரல.", {"jrole": None}, "role"),           # a complaint: the role question again
            ("போஸ்ட்டு போடலான்னு கேட்டேன்.", {"jrole": None}, "role"),       # stays in HR, never Marketing
            ("குக்கு.", {"jrole": "Cook"}, "count"),
            ("ரெண்டு பேரும் போடு.", {"vacancies": 2}, "kind"),
            ("டெய்லி.", {"kind": "daily"}, "amount"),
            ("தவுசண்ட் ருபீஸ் தர.", {"amount": 1000.0}, "shift"),           # spoken English "thousand rupees"
            ("ஈவினிங் ஷிஃப்ட்.", {"shift": "Evening"}, "timing"),
            ("வச்சுக்கோ.", {"start_time": "15:00:00"}, "exp"),               # "keep it"
            ("உன் இருந்தால் போதும்.", {"experience": "1+ years", "vacancies": 2}, "gender"),
            ("த்ரீ இயர்ஸ் எக்ஸ்பீரியன்ஸ்.", {"experience": "3+ years"}, "gender"),   # a correction, out of order
            ("இதுகூட உன்னால் புரிஞ்சுக்கமுல்ல.", {"kind": "daily", "gender": None}, "gender"),
        ])

    def test_real_session_replies_in_tamil(self):
        self.web.answer(self.src, 2, "hr", "ஹலோ.")
        self.web.answer(self.src, 2, "hr", "naan job post podalaamaannu ketten.")
        a = self.web.answer(self.src, 2, "hr", "குக்கு.")["answer"]
        self.assertRegex(a, r"எத்தனை பேர்")                               # Tamil spoken: Tamil reply, not Tanglish
        a = self.web.answer(self.src, 2, "hr", "ரெண்டு பேரும் போடு.")["answer"]
        self.assertRegex(a, r"மன்த்லியா")

    # ---------------------------------------------------------------- answers in the wrong order
    def test_gender_said_at_salary_type(self):
        self.run_turns("kind", [("Female venum.", {"gender": "female", "kind": None}, "kind"),
                                ("monthly", {"kind": "monthly", "gender": "female"}, "amount")])

    def test_shift_said_at_count(self):
        self.run_turns("count", [("evening shift venum", {"shift": "Evening", "vacancies": None}, "count"),
                                 ("rendu per", {"vacancies": 2}, "kind")])

    def test_salary_said_at_count(self):
        self.run_turns("count", [("20000 maasam", {"amount": 20000.0, "kind": "monthly"}, "count"),
                                 ("moonu", {"vacancies": 3}, "shift")])          # kind + amount known: never asked

    def test_experience_said_at_gender(self):
        self.run_turns("gender", [("Experience 3 years.", {"experience": "3+ years", "gender": None}, "gender"),
                                  ("anyone", {"gender": "any"}, "age")])

    def test_age_said_at_shift(self):
        self.run_turns("shift", [("Age 18 to 35.", {"age_range": "18-35", "shift": None}, "shift"),
                                 ("morning", {"shift": "Morning"}, "timing")])

    def test_benefits_said_at_experience(self):
        self.run_turns("exp", [("Food and stay venum.", {"benefits": ["Food", "Stay"]}, "exp"),
                               ("fresher dhaan", {"experience": "Fresher"}, "gender")])

    def test_count_said_before_the_role(self):
        self.run_turns("role", [("job post podu", {}, "role"),
                                ("rendu per venum", {"vacancies": 2, "jrole": None}, "role"),
                                ("cook", {"jrole": "Cook", "vacancies": 2}, "kind")])

    def test_kind_said_at_salary_amount(self):
        self.run_turns("amount", [("illa daily", {"kind": "daily", "amount": None}, "amount"),
                                  ("800", {"amount": 800.0, "kind": "daily"}, "shift")])

    def test_gender_named_at_age(self):
        self.run_turns("age", [("Gender female podu.", {"gender": "female"}, "age"),
                               ("athu prechana illa", {"age_range": "18-35"}, "benefits")])

    # ---------------------------------------------------------------- several fields in one sentence
    def test_role_count_salary_one_sentence(self):
        self.run_turns("role", [("waiter ku rendu per venum 15000 salary",
                                 {"jrole": "Waiter", "vacancies": 2, "amount": 15000.0}, "kind"),
                                ("monthly", {"kind": "monthly", "amount": 15000.0}, "shift")])

    def test_count_and_role_tamil(self):
        self.run_turns("role", [("எனக்கு ரெண்டு வெயிட்டர் வேணும்", {"jrole": "Waiter", "vacancies": 2}, "kind")])

    def test_kind_and_amount_together(self):
        self.run_turns("kind", [("15000 monthly", {"kind": "monthly", "amount": 15000.0}, "shift")])

    # ---------------------------------------------------------------- corrections
    def test_salary_correction_with_no(self):
        self.run_turns("shift", [("Illa salary 18000 podu.", {"amount": 18000.0}, "shift"),
                                 ("Evening venum.", {"shift": "Evening", "amount": 18000.0}, "timing")])

    def test_shift_correction_resets_timing(self):
        p = self.run_turns("exp", [("illa evening shift", {"shift": "Evening"}, "timing")])
        self.assertIsNone(p.data.get("start_time"))
        self.run_turns("role", [("Nee sonna timing sari.", {"start_time": "15:00:00"}, "exp")])

    def test_count_correction_tamil(self):
        self.run_turns("shift", [("ரெண்டு இல்ல மூணு பேர்", {"vacancies": 3}, "shift")])

    def test_role_swap_keeps_rest(self):
        self.run_turns("shift", [("Waiter venam, cashier ah maathu", {"jrole": "Cashier", "amount": 15000.0}, "shift")])

    def test_experience_correction_after_answer(self):
        self.run_turns("gender", [("illa experience 2 years", {"experience": "2+ years"}, "gender")])

    # ---------------------------------------------------------------- repeats and complaints
    def test_role_repeated_in_frustration(self):
        self.run_turns("count", [("நான் கேட்டதே வெயிட்டர்.", {"jrole": "Waiter", "vacancies": None}, "count"),
                                 ("உனக்கு புரியலையா? வெயிட்டர் வேலைக்குன்னு சொன்னேன்.", {"jrole": "Waiter"}, "count"),
                                 ("rendu", {"vacancies": 2}, "kind")])

    def test_complaint_never_stored_as_value(self):
        self.run_turns("kind", [("puriyala da", {"kind": None}, "kind"),
                                ("என்ன சொல்ல வர எனக்கு புரியல.", {"kind": None}, "kind"),
                                ("weekly", {"kind": "weekly"}, "amount")])

    def test_never_dropped_after_many_misses(self):
        self.run_turns("exp", [("hmm", {}, "exp"), ("adhu", {}, "exp"), ("enna", {}, "exp"), ("sollu", {}, "exp"),
                               ("theriyala", {}, "exp"), ("fresher", {"experience": "Fresher"}, "gender")])

    def test_second_miss_is_a_simple_example(self):
        self.run_turns("gender", [("hmm", {}, "gender")])
        a = self.web.answer(self.src, 2, "hr", "adhu")["answer"]
        self.assertRegex(a, r"(?i)udharanam|example|உதாரணம்")

    # ---------------------------------------------------------------- short answers and speech spellings
    def test_short_answers(self):
        self.run_turns("count", [("2", {"vacancies": 2}, "kind"), ("maasam", {"kind": "monthly"}, "amount"),
                                 ("15k", {"amount": 15000.0}, "shift"), ("full day", {"shift": "Full day"}, "timing"),
                                 ("sari", {"start_time": "09:00:00"}, "exp")])

    def test_spoken_english_numbers(self):
        self.run_turns("amount", [("ஃபைவ் தவுசண்ட்", {"amount": 5000.0}, "shift")])

    def test_spoken_experience_variants(self):
        self.run_turns("exp", [("on year raa ekspeeriyans.", {"experience": "1+ years"}, "gender")])

    def test_three_years_spoken_english(self):
        self.run_turns("exp", [("3years experice", {"experience": "3+ years"}, "gender")])

    def test_keep_timing_variants(self):
        for q in ("வச்சுக்கோ.", "athe nee sonna timing aa vassukko.", "Nee sonna timing sari."):
            self.run_turns("timing", [(q, {"start_time": "09:00:00"}, "exp")])
            self.tearDown()
            self.setUp()

    def test_no_preference_variants(self):
        self.run_turns("gender", [("Yaara irundhalum paravala.", {"gender": "any"}, "age"),
                                  ("Age 18 to 35.", {"age_range": "18-35"}, "benefits")])

    def test_stt_job_post_spelling(self):
        self.run_turns("role", [("ippo new vaa oru jaakkposd podanum.", {"jrole": None}, "role"),
                                ("cook", {"jrole": "Cook"}, "count")])

    # ---------------------------------------------------------------- agent trips
    def test_marketing_trip_and_back(self):
        self.run_turns("amount", [])
        self.assertEqual(self.web.answer(self.src, 2, "hr", "Marketing Manager-க்கு மாறு").get("switch_to"), "marketing")
        self.web.answer(self.src, 2, "marketing", "inniku sales evlo")
        self.assertEqual(self.web.answer(self.src, 2, "marketing", "HR Manager-ஐ வரச் சொல்லு").get("switch_to"), "hr")
        self.run_turns("role", [("15000", {"amount": 15000.0, "jrole": "Waiter", "vacancies": 2, "kind": "monthly"}, "shift")])

    def test_secretary_hands_over_with_fields(self):
        r = self.web.answer(self.src, 2, "secretary", "waiter venum, rendu per")
        self.assertEqual(r.get("switch_to"), "hr")
        self.run_turns("role", [("monthly", {"jrole": "Waiter", "vacancies": 2, "kind": "monthly"}, "amount")])

    # ---------------------------------------------------------------- the whole flow, no repeats, to the Yes / No
    def test_whole_flow_tamil_to_confirmation(self):
        p = self.run_turns("role", [
            ("வெயிட்டர் வேலைக்கு ஜாப் போஸ்ட் போடு", {"jrole": "Waiter"}, "count"),
            ("ரெண்டு பேர் வேணும்", {"vacancies": 2}, "kind"), ("மன்த்லி", {"kind": "monthly"}, "amount"),
            ("பதினஞ்சாயிரம்", {"amount": 15000.0}, "shift"), ("காலையில ஷிஃப்ட் வேணும்", {"shift": "Morning"}, "timing"),
            ("சரி", {"start_time": "07:00:00"}, "exp"), ("ஃப்ரெஷர்", {"experience": "Fresher"}, "gender"),
            ("யார் வேணாலும்", {"gender": "any"}, "age"), ("சரி", {"age_range": "18-35"}, "benefits"),
            ("சாப்பாடு", {"benefits": ["Food"]}, "summary")])
        self.assertEqual(p.waiting, "confirm")

    def test_whole_flow_mixed_out_of_order_to_confirmation(self):
        p = self.run_turns("role", [
            ("cook job post podu", {"jrole": "Cook"}, "count"),
            ("Female venum", {"gender": "female"}, "count"), ("3 per", {"vacancies": 3}, "kind"),
            ("daily 900", {"kind": "daily", "amount": 900.0}, "shift"), ("full day", {"shift": "Full day"}, "timing"),
            ("ok", {"start_time": "09:00:00"}, "exp"), ("2 years experience", {"experience": "2+ years"}, "age"),
            ("20 to 40", {"age_range": "20-40"}, "benefits"), ("food and stay", {"benefits": ["Food", "Stay"]}, "summary")])
        self.assertEqual((p.data["gender"], p.data["vacancies"]), ("female", 3))   # nothing asked twice, nothing lost

    def test_plain_cancel_still_cancels(self):
        for q in TO["amount"]:
            self.web.answer(self.src, 2, "hr", q)
        self.web.answer(self.src, 2, "hr", "cancel pannu")
        self.assertIsNone(self.pend())


if __name__ == "__main__":
    unittest.main()
