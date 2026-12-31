"""HR job post by VOICE: speech-to-text text, turn by turn through web.answer, checking the STORED job details.

Two kinds of input, kept apart on purpose:
  REAL      - the "sent" text of real microphone turns from data/logs/voice_clips/transcripts.jsonl (2026-12-30,
              browser ta-IN and faster-whisper), copied here verbatim so the test does not depend on the log file.
  SIMULATED - typed text shaped like STT output (Tamil script, Tanglish, STT spellings). Not recordings.
Read-only on ziddu_db: no "yes" is ever sent.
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
BASE = ["Waiter job post podu", "2", "monthly", "15000", "full day", "ok", "fresher", "yaar venaalum", "ok", "food"]
ORDER = ["jrole", "vacancies", "jkind", "jsalary", "jshift", "jtiming", "jexp", "jgender", "jage", "jbenefits"]
ASK = {"vacancies": r"ethana per|எத்தனை பேர்|how many|number ah sollunga|எண்ணாக", "jkind": r"monthly ah|மன்த்லியா|மன்த்லி, டெய்லி|monthly, daily",
       "jsalary": r"amount evlo|அமௌன்ட்|how much salary|amount sollunga", "jshift": r"endha shift|எந்த ஷிஃப்ட்|which shift",
       "jtiming": r"vaikkalaa|வைக்கலா|keep|idhe time", "jexp": r"experience|எக்ஸ்பீரியன்ஸ்", "jgender": r"male, female|மேல், ஃபீமேல்",
       "jage": r"age range|ஏஜ் ரேஞ்ச்", "jbenefits": r"food, stay|ஃபுட், ஸ்டே", "jrole": r"endha velaikku|எந்த வேலைக்கு|which job|role"}


def setUpModule():
    import media_bridge as M
    for name in ("create_offer_poster", "create_offer_video", "refresh_poster"):
        if hasattr(M.MediaBridge, name):
            p = mock.patch.object(M.MediaBridge, name, lambda *a, **k: {"ok": False, "text": "BLOCKED"})
            p.start()
            _patches.append(p)
    for env in ({"SLM_UNRECOGNIZED_LOG": os.path.join(tempfile.gettempdir(), "slm_unrec_hr_stt.jsonl")},
                {"SLM_HR_LIVE_WRITES": "0"}):
        p = mock.patch.dict(os.environ, env)
        p.start()
        _patches.append(p)


def tearDownModule():
    while _patches:
        _patches.pop().stop()


class TestHrVoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import web
            cls.web = web
            web.answer("hr-stt-probe", 2, "hr", "vanakkam")
        except Exception as e:                                  # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    def setUp(self):
        self.src = f"hr-stt-{next(_ids)}"

    def tearDown(self):
        for (src, vid, role), s in list(self.web._sessions.items()):
            if src == self.src and getattr(s["sec"], "hr", None) and s["sec"].hr.pending:
                s["sec"].hr.cancel()
        self.web.reset_conversations(self.src, 2)

    def say(self, q):
        r = self.web.answer(self.src, 2, "hr", q)
        self.assertNotIn("switch_to", r, q)
        return r["answer"].replace("\n", " ")

    def data(self):
        s = self.web._sessions.get((self.src, 2, "hr"))
        p = s and s["sec"].hr and s["sec"].hr.pending
        return dict(p.data) if p else None

    def at(self, step):
        for q in BASE[:ORDER.index(step)]:
            self.say(q)

    def check(self, q, fields, nxt):
        a = self.say(q)
        d = self.data()
        self.assertIsNotNone(d, f"job post lost after {q!r}: {a}")
        for k, v in fields.items():
            self.assertEqual(d.get(k), v, f"{k} after {q!r}: {a}")
        self.assertRegex(a, "(?i)" + ASK[nxt], q)

    # ---------------------------------------------------------------- REAL transcripts
    def test_real_browser_session_waiter(self):
        """REAL (browser ta-IN, 2026-12-30 15:26): the role repeated in frustration never drops the post."""
        a = self.say("job post podalaamaa?")
        self.assertRegex(a, "(?i)" + ASK["jrole"])               # "shall we post?" starts one, not the job list
        self.check("enakku veyittar velaikku job post kudu.", {"jrole": "Waiter"}, "vacancies")
        for q in ("நான் சுடுதண்ணு புரியலையா வெயிட்டர் வேலைக்கு.", "நான் கேட்டதே வெயிட்டர்.",
                  "உனக்கு புரியலையா? வெயிட்டர் வேலைக்குன்னு சொன்னேன்."):
            self.check(q, {"jrole": "Waiter", "vacancies": None}, "vacancies")

    def test_real_whisper_session_manager(self):
        """REAL (faster-whisper, 2026-12-30 11:46): garbled STT words are no role; "twenty thousand?" is the salary."""
        self.say("job koஶd polaamaa")
        a = self.say("naan job podum sonnai")
        self.assertIsNone((self.data() or {}).get("jrole"), a)
        self.check("Manager post ikkai job post ikkai", {"jrole": "Manager"}, "vacancies")
        self.check("என்னைக்கு ரண்டி பேர் வேணும் மெனைஜர் போஸ்டிக்கே", {"vacancies": 2}, "jkind")
        self.check("விக்கிறி, விக்கிறி, குடலாம்", {"vacancies": 2, "kind": None}, "jkind")
        self.check("weekly", {"kind": "weekly"}, "jsalary")
        self.check("Or twenty thousand dollar?", {"amount": 20000.0, "kind": "weekly"}, "jshift")

    # ---------------------------------------------------------------- SIMULATED STT text
    def test_given_eight_utterances(self):
        self.check("Waiter velaikku job post podu.", {"jrole": "Waiter"}, "vacancies")
        self.check("Rendu peru venum.", {"vacancies": 2}, "jkind")
        self.check("monthly", {"kind": "monthly"}, "jsalary")
        self.check("Pathinanjayiram salary podu.", {"amount": 15000.0}, "jshift")
        self.check("Kaalaila shift venum.", {"shift": "Morning"}, "jtiming")
        self.tearDown(); self.setUp()
        self.check("Enakku waiter velai ku aal venum.", {"jrole": "Waiter"}, "vacancies")
        self.check("Irandu per podhum.", {"vacancies": 2}, "jkind")
        self.tearDown(); self.setUp()
        self.at("vacancies")
        self.check("Naalu peru venum.", {"vacancies": 4}, "jkind")
        self.tearDown(); self.setUp()
        self.at("jshift")
        self.check("Full day venum", {"shift": "Full day"}, "jtiming")

    def test_first_sentence_shapes(self):
        for q, f in [("delivery boy ku aal edukkanum", {"jrole": "Delivery Boy"}),
                     ("waiter ku rendu per venum 15000 salary", {"jrole": "Waiter", "vacancies": 2, "amount": 15000.0}),
                     ("3 cook venum", {"jrole": "Cook", "vacancies": 3}),
                     ("எனக்கு ரெண்டு வெயிட்டர் வேணும்", {"jrole": "Waiter", "vacancies": 2})]:
            self.say(q)
            d = self.data()
            self.assertIsNotNone(d, q)
            for k, v in f.items():
                self.assertEqual(d.get(k), v, f"{k} in {q!r}")
            self.tearDown(); self.setUp()

    def test_no_word_then_value_is_a_correction_not_a_cancel(self):
        for step, q, f in [("jshift", "illa salary 18000", {"amount": 18000.0}), ("jsalary", "illa weekly", {"kind": "weekly"}),
                           ("jkind", "illa moonu per", {"vacancies": 3}), ("jshift", "ரெண்டு இல்ல மூணு பேர்", {"vacancies": 3}),
                           ("jexp", "count 3 aakku", {"vacancies": 3}), ("jgender", "role cook ah maathu", {"jrole": "Cook"}),
                           ("vacancies", "illa illa cook ku", {"jrole": "Cook"})]:
            self.at(step)
            self.check(q, f, step)                    # the field changes, the same step is asked again
            self.tearDown(); self.setUp()

    def test_no_preference_and_stt_spellings(self):
        self.at("vacancies")
        self.check("ரண்டு பேர்", {"vacancies": 2}, "jkind")
        self.tearDown(); self.setUp()
        self.at("jshift")
        self.check("saayangalam", {"shift": "Evening"}, "jtiming")
        self.tearDown(); self.setUp()
        self.at("jgender")
        self.check("yaara irunthalum parava ila", {"gender": "any"}, "jage")
        self.check("athu prechana ila", {"age_range": "18-35"}, "jbenefits")

    def test_plain_no_still_cancels_and_no_benefits_still_works(self):
        self.at("jsalary")
        self.say("cancel pannu")
        self.assertIsNone(self.data())
        self.tearDown(); self.setUp()
        self.at("jbenefits")
        a = self.say("onnum illa")
        self.assertIsNotNone(self.data(), a)          # "no benefits" is an answer: the summary, post kept for Yes
        self.assertEqual(self.data().get("benefits"), [])


class TestParsers(unittest.TestCase):
    def test_people_count_strict(self):
        import hr_editor as h
        for t, n in [("3 cook venum", 3), ("எனக்கு ரெண்டு வெயிட்டர் வேணும்", 2), ("oru cook venum", None),
                     ("2 years experience venum", None), ("ரண்டு பேர்", 2)]:
            self.assertEqual(h.people_count(t, strict=True), n, t)

    def test_hire_shape_not_read_questions(self):
        import hr_editor as h
        for t in ("cook post ku evlo per apply pannanga", "Mani ku interview podu", "chicken biryani ku offer podu"):
            self.assertIsNone(h.hire_need(t, any_role=True), t)
        self.assertEqual(h.hire_need("enakku veyittar velaikku job post kudu.", any_role=True), "Waiter")


if __name__ == "__main__":
    unittest.main()
