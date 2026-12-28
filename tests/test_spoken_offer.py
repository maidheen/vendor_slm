"""The mic's Tamil / Tanglish spellings in the guided offer poster / video flow (from a real vendor screenshot)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import media_bridge as MB                                     # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
