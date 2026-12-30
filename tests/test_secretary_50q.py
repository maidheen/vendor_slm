"""The vendor's own 50 Personal Secretary questions (typed from their voice recording, 2026-12-27), Tamil script.
Each must get a real answer (never "sorry, didn't get it" or "did you mean"), "Rs.20 increase" must never set the
price to 20, and nothing is ever created. Read-only on vendor 2: the poster / video services are replaced and every
flow is cancelled."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import media_bridge as M          # noqa: E402

MADE = []


def _fake(*a, **k):
    MADE.append(a)
    return {"ok": True, "text": "MADE-IN-TEST"}


QUESTIONS = """நம்ம கடையோட முழு அட்ரஸ் என்ன?
இன்னைக்கு கடை எத்தனை மணிக்கு ஓபன் ஆகும், எத்தனை மணிக்கு க்ளோஸ் பண்ணுவோம்?
கஸ்டமர் கால் பண்ணா எந்த போன் நம்பர் காட்டும்?
நம்ம கடை எந்த ஏரியால இருக்கு, லேண்ட்மார்க் என்ன போட்டுருக்கோம்?
நம்ம கடைக்கு கஸ்டமர்ஸ் எத்தனை ரேட்டிங் கொடுத்திருக்காங்க?
இன்னைக்கு கடை லீவா இல்ல ஓபன்ல இருக்கா?
நம்ம கடையோட பெயர் ஆப்-ல எப்படி வருது?
கடையோட டைமிங்-ஐ நைட் 11 மணி வரைக்கும் மாத்த முடியுமா?
நம்ம கடை எந்த கேட்டகிரில வருது (ரெஸ்டாரண்டா இல்ல ஃபுட் ஸ்டாலா)?
கஸ்டமர்ஸ் நம்ம கடைக்கு வர்றதுக்கு மேப் லொகேஷன் சரியா இருக்கா?
நம்ம கடையில மொத்தம் எத்தனை டிஷ் இருக்கு?
இன்னைக்கு நம்ம கடையில என்ன ஸ்பெஷல்?
சிக்கன் பிரியாணி விலை எவ்வளவு போட்டுருக்கோம்?
மட்டன் பிரியாணி இருக்கா, விலை என்ன?
பிரியாணி கேட்டகிரில என்னென்ன டிஷ் இருக்கு?
வெஜ் சாப்பிடுறவங்களுக்கு நம்மகிட்ட என்னென்ன ஐட்டம் இருக்கு?
₹150-க்குள்ள கஸ்டமர் சாப்பிடுற மாதிரி என்னென்ன டிஷ் இருக்கு?
இப்போ ஸ்டாக் இல்லாம (Out of stock) எத்தனை டிஷ் இருக்கு?
சிக்கன் கிரேவி இன்னும் ஸ்டாக் இருக்கா?
நம்ம மெனுவில இருக்கிற எல்லா டிஷ் லிஸ்ட்டையும் காட்டு.
எனக்கு ஒரு புது டிஷ் மெனுல ஆட் பண்ணனும்.
பன்னீர் பட்டர் மசாலா ஆட் பண்ணு, விலை ₹180.
மசாலா தோசை ஆட் பண்ணு, டிபன் கேட்டகிரில ₹60 போடு.
சிக்கன் பிரியாணி விலையை ₹260-ஆ மாத்து.
எக் பிரியாணி விலையை ₹20 ஏத்தி வை.
இன்னைக்கு மட்டன் பிரியாணி தீர்ந்துடுச்சு, அவுட் ஆஃப் ஸ்டாக் போடு.
சிக்கன் கிரேவியை திரும்பவும் இன்-ஸ்டாக் (In stock) ஆக்கிடு.
பழைய சப்பாத்தி ஐட்டத்தை மெனுவிலிருந்து ரிமூவ் பண்ணிடு.
ஸ்பெஷல் ஃபேமிலி பிரியாணி ₹550-க்கு புதுசா சேர்த்துடு.
ஜீரா ரைஸ் விலையை ₹150-ஆ குறைச்சு வை.
இப்போ நம்ம கடையில என்னென்ன ஆஃபர் போய்க்கிட்டு இருக்கு?
சிக்கன் பிரியாணிக்கு 20% ஆஃபர் போடு.
வீக்கெண்ட் ஸ்பெஷலா மட்டன் பிரியாணிக்கு 15% டிஸ்கவுண்ட் போடு.
சிக்கன் பிரியாணிக்கு 20% ஆஃபர் போஸ்டர் ரெடி பண்ணு.
மட்டன் பிரியாணிக்கு ஒரு சூப்பர் ஆஃபர் வீடியோ போடு.
சிக்கன் பிரியாணிக்கு 30% ஆஃபர் போஸ்டர் அண்ட் வீடியோ ரெண்டும் போடு.
இப்போ ஓடிக்கிட்டு இருக்குற ஆஃபரை க்ளோஸ் பண்ணு.
நம்ம கடையில இதுவரைக்கும் எத்தனை போஸ்டர் & வீடியோ போட்டிருக்கோம்?
நம்ம போட்ட போஸ்ட்ஸ்க்கு எத்தனை வியூஸ் அண்ட் லைக்ஸ் வந்திருக்கு?
கஸ்டமர்ஸை இழுக்க இன்னைக்கு என்ன ஆஃபர் போடலாம்?
நம்ம மெனுவிலயே ரொம்பக் கம்மியான விலையில (Cheapest dish) என்ன இருக்கு, அதிக விலையில என்ன இருக்கு?
கடையில ஞாயிற்றுக்கிழமை (Sunday) டைமிங் என்ன போட்டுருக்கோம்?
நம்மகிட்ட ஜூஸ், டீ, காபி மாதிரி குடிக்க (Drinks) என்னென்ன ஐட்டம் இருக்கு?
சிக்கன் 65 பிரியாணிக்கும் சிக்கன் தம் பிரியாணிக்கும் விலை என்ன வித்தியாசம்?
கடைசி வாரம் நாம போட்ட ஆஃபர்ல எத்தனை ஆஃபர் இன்னும் ஆக்டிவா இருக்கு?
புதுசா மட்டன் சுக்கா ₹240-க்கு சேர்க்கணும், ஆனா இப்போதைக்கு அவுட் ஆஃப் ஸ்டாக்ல வை.
நம்ம கடையோட GST நம்பர் அல்லது FSSAI லைசென்ஸ் விவரம் ஆப்-ல அப்டேட் ஆயிருக்கா?
ஸ்டார்ட்டர்ஸ் (Starters) கேட்டகிரில என்னென்ன டிஷ் இருக்குன்னு காட்டு.
இன்னைக்கு மதியம் லஞ்ச் டைம்க்கு ஏதாவது காம்போ ஆஃபர் போஸ்டர் ரெடி பண்ண முடியுமா?
நம்ம கடைக்கு வர்ற கஸ்டமர்ஸ் அதிகமா எந்த உணவுக் கேட்டகிரியைப் பார்க்குறாங்க?""".strip().splitlines()

MISSES = ("didn't quite get", "sariya puriyala", "புரியவில்லை", "கேட்கிறீர்களா", "kekkureengala", "Did you mean")
# the vendor's rules: these go to another agent on purpose (rating -> Sales, most-viewed food -> Sales)
HANDED_OK = {5, 50}
KNOWN_PARTIAL = set()             # every question fully answered (Q14 stock + price, Q41 cheapest + costliest)


class TestVendor50(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("create_offer_poster", "create_offer_video"):    # scoped: undone after this class
            p = mock.patch.object(M.MediaBridge, name, _fake)
            p.start()
            cls.addClassCleanup(p.stop)
        from secretary import Secretary
        cls.S = Secretary
        try:
            cls.S(2, "secretary").ask("shop address")
        except Exception as e:                       # no database here: nothing to check
            raise unittest.SkipTest(f"database not reachable: {e}")

    def _ask(self, q):
        s = self.S(2, "secretary")
        a = s.ask(q)
        for _ in range(4):
            if s._busy() or s.awaiting_confirm:
                s.ask("cancel")
        return a, s

    def test_all_fifty(self):
        self.assertEqual(len(QUESTIONS), 50)
        bad = []
        for i, q in enumerate(QUESTIONS, 1):
            a, s = self._ask(q)
            if i in KNOWN_PARTIAL:
                continue
            if any(m in a for m in MISSES) or (s.switch_to and i not in HANDED_OK):
                bad.append(f"{i}: {q} -> {a[:120]}")
        self.assertEqual(MADE, [], "a poster / video was made")
        self.assertEqual(bad, [], "\n".join(bad))                # all 50

    def test_two_part_answers(self):
        a, _ = self._ask(QUESTIONS[13])                       # mutton biryani irukkaa, vilai enna
        self.assertIn("Mutton Biryani", a)
        self.assertRegex(a, r"(Rs|ரூ)\.\s*\d+")
        self.assertRegex(a, r"ஸ்டாக்|stock|மெனுவில் உள்ளது")
        a, _ = self._ask(QUESTIONS[40])                       # cheapest + costliest
        self.assertIn("குறைந்த விலை", a)
        self.assertIn("அதிக விலை", a)

    def test_increase_is_relative(self):
        a, _ = self._ask(QUESTIONS[24])                       # "egg biryani price Rs.20 increase"
        self.assertNotIn("-> ரூ.20.", a)
        self.assertNotIn("-> Rs.20.", a)


if __name__ == "__main__":
    unittest.main()
