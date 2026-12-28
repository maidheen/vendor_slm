"""The mic's Tamil / Tanglish spellings in the guided offer poster / video flow (from a real vendor screenshot)."""
import os
import sys
import json
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import media_bridge as MB                                     # noqa: E402
import step_interpreter as SI                             # noqa: E402
import tanglish_normalizer as TN                              # noqa: E402
from tests.test_media_bridge import GuidedBase                # noqa: E402

KIND = {
    "rendume podanum posdarum of.": "both", "போத்தும் எனக்கு ரெண்டும் வேணும்.": "both", "போ பாத்.": "both",
    "rendume": "both", "rendum": "both", "ரெண்டும்": "both", "போத்தும்": "both", "bo path": "both",
    "posdarum": "both", "posterum videovum": "both", "ரெண்டும் வேணும்": "both", "both venum": "both", "1 & 2": "both",
    "farsd poster create.": "poster", "first poster": "poster", "posdar": "poster", "போஸ்டர்": "poster", "1st": "poster",
    "veediyo": "video", "வீடியோ": "video", "2nd": "video",
}
OFFER = {
    "பை ஒன் கெட் ஒன்.": "BUY 1 GET 1", "பை 1 கெட் 1": "BUY 1 GET 1", "ஒண்ணு வாங்கினா ஒண்ணு ஃப்ரீ": "BUY 1 GET 1",
    "buy one get one": "BUY 1 GET 1", "duventti parsand of.": "20% OFF", "டுவெண்ட்டி பர்சன்ட்.": "20% OFF",
    "twenty percent": "20% OFF", "டென் பர்சன்ட்": "10% OFF", "ten percent": "10% OFF", "ஃபிஃப்டீன் பர்சன்ட்": "15% OFF",
    "fifteen percent": "15% OFF", "ட்வெண்டி ஃபைவ் பர்சன்டேஜ்": "25% OFF", "twenty five percent": "25% OFF",
    "தேர்ட்டி பர்சன்ட்": "30% OFF", "thirty percent": "30% OFF", "ஃபிஃப்டி பர்சன்ட்": "50% OFF", "fifty percent": "50% OFF",
    "அம்பது ரூபாய் ஆஃப்": "RS.50 OFF", "50 roobai off": "RS.50 OFF", "50 rupees off": "RS.50 OFF",
}


class TestSpokenParsing(unittest.TestCase):
    def test_kind_answers(self):
        for text, want in KIND.items():
            with self.subTest(text=text):
                self.assertEqual(MB.spoken_kind(text), want)

    def test_offer_answers(self):
        for text, want in OFFER.items():
            with self.subTest(text=text):
                self.assertEqual(MB.offer_label(MB.parse_offer(text) or {}), want)

    def test_plain_words_left_alone(self):
        for text in ("one dosa", "ten minutes la ready", "fifty items irukku", "pathu naal leave"):
            with self.subTest(text=text):
                self.assertEqual(TN.spoken_offer(text), text)
                self.assertIsNone(MB.parse_offer(text))


class TestSpokenGuidedFlow(GuidedBase):
    def _to_kind(self):
        self.say("oru offer podu")
        a, f, _ = self.say("Chicken Biryani")
        self.assertEqual(f["step"], "kind")

    def test_screenshot_both_then_twenty_percent(self):
        for kind_text in ("rendume podanum posdarum of.", "போத்தும் எனக்கு ரெண்டும் வேணும்.", "போ பாத்."):
            for offer_text in ("duventti parsand of.", "டுவெண்ட்டி பர்சன்ட்."):
                with self.subTest(kind=kind_text, offer=offer_text):
                    self.sec.media_flow = MB.OfferMediaFlow(2, mb=self.mb)
                    self.poster.reset_mock()
                    self.video.reset_mock()
                    self._to_kind()
                    a, f, _ = self.say(kind_text)
                    self.assertEqual((f["step"], f["fields"]["media_type"]), ("offer", "both"), a)
                    self.say(offer_text)
                    self.assertEqual(self.poster.call_args[0][:3], (2, "Chicken biriyani", 20.0))
                    self.assertEqual(self.video.call_args[0][:3], (2, "Chicken biriyani", 20.0))

    def test_screenshot_poster_then_bogo(self):
        self._to_kind()
        a, f, _ = self.say("farsd poster create.")
        self.assertEqual((f["step"], f["fields"]["media_type"]), ("offer", "poster"), a)
        self.say("பை ஒன் கெட் ஒன்.")
        self.assertEqual(self.poster.call_args[1]["offer_text"], "BUY 1 GET 1")
        self.video.assert_not_called()


def fake_model(answers):
    """step_interpreter._chat that answers from a dict {user text: JSON}; records the prompts it got."""
    seen = []

    def _chat(messages):
        prompt = messages[-1]["content"]
        seen.append(prompt)
        said = prompt.rsplit("\n", 1)[-1].strip().strip('"->').strip().strip('"')
        return json.dumps(answers.get(said, {}))
    return _chat, seen


class TestStepInterpreter(unittest.TestCase):
    """Novel phrasings the rules do not know, read by meaning (fake model: the guards are what is tested)."""
    Q_KIND, Q_OFFER, Q_YES = "Poster create pannava illa Offer Video create pannava?", "Enna offer poda poringa?", "Add? (Yes / No)"

    def run_with(self, answers):
        chat, seen = fake_model(answers)
        p = mock.patch.object(SI, "_chat", chat)
        p.start()
        self.addCleanup(p.stop)
        return seen

    def test_kind_by_meaning(self):
        self.run_with({"asaiyura padam": {"choice": "video"}, "summa nikkura padam": {"choice": "poster"},
                       "ella vidhamum pannidu": {"choice": "both"}})
        self.assertEqual(SI.kind(self.Q_KIND, "asaiyura padam"), "video")
        self.assertEqual(SI.kind(self.Q_KIND, "summa nikkura padam"), "poster")
        self.assertEqual(SI.kind(self.Q_KIND, "ella vidhamum pannidu"), "both")

    def test_kind_needs_two_agreeing_readings(self):
        answers = iter([{"choice": "poster"}, {"choice": "both"}])
        with mock.patch.object(SI, "_chat", lambda m: json.dumps(next(answers))):
            self.assertIsNone(SI.kind(self.Q_KIND, "enna kekkura"))

    def test_kind_rejects_values_outside_the_list(self):
        self.run_with({"enna kekkura": {"choice": "50"}})
        self.assertIsNone(SI.kind(self.Q_KIND, "enna kekkura"))

    def test_offer_by_meaning(self):
        self.run_with({"oru plate vaangina innoru plate free": {"discount": "Buy 1 Get 1"},
                       "muppathu kammi pannidu": {"discount": "30% Off"}})
        self.assertEqual(SI.offer(self.Q_OFFER, "oru plate vaangina innoru plate free"),
                         {"discount": None, "offer_text": "BUY 1 GET 1"})
        self.assertEqual(SI.offer(self.Q_OFFER, "muppathu kammi pannidu"), {"discount": 30.0, "offer_text": None})

    def test_offer_number_must_come_from_the_vendor(self):
        self.run_with({"muppathu kammi pannidu": {"discount": "20% Off"},        # the vendor said 30, not 20
                       "nalla offer podu": {"discount": "25% Off"}})              # no number said at all
        self.assertIsNone(SI.offer(self.Q_OFFER, "muppathu kammi pannidu"))
        seen = self.run_with({"nalla offer podu": {"discount": "25% Off"}})
        self.assertIsNone(SI.offer(self.Q_OFFER, "nalla offer podu"))
        self.assertEqual(seen, [])                                                # not even asked

    def test_confirm_by_meaning(self):
        self.run_with({"seri boss pannidunga": {"confirm": "yes"}, "athellam vendaam": {"confirm": "no"},
                       "hmm paakalam": {"confirm": "unclear"}})
        self.assertIs(SI.confirm(self.Q_YES, "seri boss pannidunga"), True)
        self.assertIs(SI.confirm(self.Q_YES, "athellam vendaam"), False)
        self.assertIsNone(SI.confirm(self.Q_YES, "hmm paakalam"))

    def test_confirm_never_takes_yes_against_a_no_word(self):
        self.run_with({"vendaam vidu": {"confirm": "yes"}, "appuram paakalam": {"confirm": "yes"}})
        self.assertIsNone(SI.confirm(self.Q_YES, "vendaam vidu"))
        self.assertIsNone(SI.confirm(self.Q_YES, "appuram paakalam"))

    def test_off_switch_and_model_down(self):
        seen = self.run_with({"asaiyura padam": {"choice": "video"}})
        with mock.patch.dict(os.environ, {"SLM_STEP_LLM": "0"}):
            self.assertIsNone(SI.kind(self.Q_KIND, "asaiyura padam"))
        self.assertEqual(seen, [])
        with mock.patch.object(SI, "_chat", side_effect=RuntimeError("down")):
            self.assertIsNone(SI.kind(self.Q_KIND, "asaiyura padam"))
            self.assertIsNone(SI.confirm(self.Q_YES, "seri boss"))


class TestStepInterpreterInFlow(GuidedBase):
    def setUp(self):
        super().setUp()
        self.chat, self.seen = fake_model({"asaiyura padam": {"choice": "video"},
                                           "oru plate vaangina innoru plate free": {"discount": "Buy 1 Get 1"}})
        mock.patch.object(SI, "_chat", self.chat).start()

    def test_novel_kind_and_offer_make_the_video(self):
        self.say("oru offer podu")
        self.say("Chicken Biryani")
        a, f, _ = self.say("asaiyura padam")
        self.assertEqual((f["step"], f["fields"]["media_type"]), ("offer", "video"), a)
        self.assertIn("Poster create pannava", self.seen[0])                     # the bot's own question went along
        self.say("oru plate vaangina innoru plate free")
        self.assertEqual(self.video.call_args[1]["offer_text"], "BUY 1 GET 1")
        self.poster.assert_not_called()

    def test_not_understood_still_says_so(self):
        self.say("oru offer podu")
        self.say("Chicken Biryani")
        self.say("poster")
        a, f, _ = self.say("theriyala boss")
        self.assertIn("puriyala", a.lower())
        self.assertEqual(f["step"], "offer")
        self.poster.assert_not_called()



class TestGuidedReadBack(GuidedBase):
    """The guided flow's last answer is said back; the poster / video is made only after Yes."""

    def _to_offer(self, kind="poster"):
        self.say("oru offer podu")
        self.say("Chicken Biryani")
        self.say(kind)

    def test_fifteen_is_read_back_then_made_on_yes(self):
        self._to_offer()
        a, f, _ = self.say("15", confirm=False)
        self.assertIn("Naan purinjadhu: Chicken biriyani - 15% OFF - poster. Create pannava? (Yes / No)", a)
        self.assertEqual(f["step"], "confirm")
        self.poster.assert_not_called()
        a, f, m = self.say("yes")
        self.assertEqual(self.poster.call_args[0][:3], (2, "Chicken biriyani", 15.0))
        self.assertEqual(m["type"], "poster")
        self.assertIsNone(f)

    def test_no_makes_nothing_and_closes(self):
        self._to_offer("video")
        self.say("20%", confirm=False)
        a, f, _ = self.say("vendaam")
        self.assertIn("create pannala", a.lower())
        self.assertIsNone(f)
        self.poster.assert_not_called()
        self.video.assert_not_called()
        self.assertIsNone(self.sec.media_flow.pending)

    def test_tamil_yes(self):
        self._to_offer("both")
        self.say("பை ஒன் கெட் ஒன்.", confirm=False)
        self.say("ஆமா")
        self.assertEqual(self.poster.call_args[1]["offer_text"], "BUY 1 GET 1")
        self.assertEqual(self.video.call_args[1]["offer_text"], "BUY 1 GET 1")

    def test_novel_yes_by_meaning(self):
        chat, _ = fake_model({"seri boss pannidunga": {"confirm": "yes"}})
        mock.patch.object(SI, "_chat", chat).start()
        self._to_offer()
        self.say("20%", confirm=False)
        self.say("seri boss pannidunga")
        self.poster.assert_called_once()

    def test_one_shot_needs_one_yes_only(self):
        a, f, _ = self.say("Chicken Biryani ku 20% offer poster podu", confirm=False)
        self.assertIn("Create pannava? (Yes / No)", a)
        self.poster.assert_not_called()
        self.say("yes")
        self.poster.assert_called_once()


if __name__ == "__main__":
    unittest.main()
