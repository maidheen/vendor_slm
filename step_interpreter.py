"""Meaning-based fallback for an active step (poster / video / both, the offer, Yes / No).

The rules read the vendor's answer first. Only when they found nothing - just before "Sorry, puriyala" - the local
model (ziddu-tanglish) is asked what the answer MEANS, as strict JSON. Its answer is used only when it is one of the
allowed values; an offer must parse with the normal offer parser and its numbers must come from the vendor's own
words. Anything else is treated as "not understood", exactly as before.

    SLM_STEP_LLM=0   turns it off.
"""
from __future__ import annotations

import json
import os
import re

import config as C

KINDS = ("poster", "video", "both")
# words that can carry an offer: a digit, a number word (Latin or Tamil), percent / rupees / free
_OFFERISH = re.compile(
    r"\d|\b(one|two|three|four|five|ten|fifteen|twenty|thirty|forty|fifty|onnu|rendu|moonu|anju|pathu|paththu|irubathu|"
    r"irupathu|muppathu|naarpathu|ambathu|aimbathu|buy|get|free|percent\w*|rupees?|roobai|rubai|off|discount|kurai\w*|"
    r"thallupadi)\b|ஒன்|ஒண்ணு|ரெண்டு|மூணு|அஞ்சு|பத்து|இருபது|முப்பது|நாற்பது|அம்பது|ஐம்பது|ஃப்ரீ|இலவசம்|"
    r"பர்ச|சதவீத|ரூபாய்|தள்ளுபடி|ஆஃப்", re.I)
_NUM_WORD = {"10": r"ten|pathu|paththu|பத்து|டென்", "15": r"fifteen|பதினஞ்சு|பதினைந்து|ஃபிஃப்டீன்",
             "20": r"twenty|irubathu|irupathu|இருபது|ட்வெண்டி|டுவெண்ட்டி", "25": r"twenty\s*five|இருபத்தஞ்சு|இருபத்தைந்து",
             "30": r"thirty|muppathu|முப்பது|தேர்ட்டி", "40": r"forty|naarpathu|நாற்பது", "50": r"fifty|ambathu|aimbathu|அம்பது|ஐம்பது|ஃபிஃப்டி",
             "5": r"five|anju|அஞ்சு|ஐந்து", "1": r"one|onnu|oru|innoru|orru|ஒன்|ஒண்ணு|ஒன்னு|ஒரு", "2": r"two|rendu|ரெண்டு|இரண்டு"}

_KIND_EX = [("poster podu", "poster"), ("video venum", "video"), ("rendum pannu", "both"), ("theriyala", "none"),
            ("photo maadhiri podu", "poster"), ("reels maadhiri oodura madhiri", "video"), ("ellam venum", "both"),
            ("enna solreenga", "none")]
_OFFER_EX = [("20 percent kurai", "20% Off"), ("onnu vaangina onnu free", "Buy 1 Get 1"), ("50 rupees kammi", "Rs.50 Off"),
             ("theriyala", "none"), ("pathu sathaveedham", "10% Off"), ("rendu vaangina onnu free", "Buy 2 Get 1"),
             ("nalla offer podu", "none")]
_CONFIRM_EX = [("aamam", "yes"), ("pannu", "yes"), ("vendaam", "no"), ("venaam vidu", "no"), ("appuram paakalam", "unclear"),
               ("seri podunga", "yes"), ("illa nirutthu", "no")]
_HEAD = {"kind": ('A restaurant owner was asked: "{q}". Which did they choose? "both" = poster and video together, '
                  '"none" = no clear choice.', "choice"),
         "offer": ('A restaurant owner was asked: "{q}". Which offer did they say, as "20% Off", "Rs.50 Off", '
                   '"Buy 1 Get 1" or "none"? Never guess a number.', "discount"),
         "confirm": ('A restaurant owner was asked: "{q}". Did they say yes, no, or is it unclear?', "confirm")}
_EXAMPLES = {"kind": _KIND_EX, "offer": _OFFER_EX, "confirm": _CONFIRM_EX}
# a "yes" from the model is never taken when the answer itself has a "no" word (a wrong yes would change the data)
_NO_WORD = re.compile(r"\b(no|not|illa\w*|ille|vend\w*|ven\w*am\w*|vena\w*|stop|cancel|nirut\w*|nirth\w*|vidu|"
                      r"apparam|appuram|later|yosi\w*|wait|venaa)\b|வேண்டா|வேணா|இல்ல|நிறுத்து|வேண்டாம்|அப்புறம்", re.I)


def _prompt(want: str, question: str, text: str, flip: bool = False) -> str:
    head, key = _HEAD[want]
    ex = _EXAMPLES[want][::-1] if flip else _EXAMPLES[want]
    lines = [head.format(q=question), "Reply only JSON. Examples:"]
    lines += [f'"{a}" -> {{"{key}": "{b}"}}' for a, b in ex]
    lines.append(f'"{text.strip()[:300]}" ->')
    return "\n".join(lines)


def enabled() -> bool:
    return os.getenv("SLM_STEP_LLM", "1") != "0"


def _chat(messages: list[dict]) -> str:
    import secretary                          # late: secretary imports the flows that import this module
    if not secretary.model_online():
        return ""
    return secretary.chat(messages, temperature=0.0, fmt="json", model=C.MODEL)


def _ask(want: str, question: str, text: str, flip: bool = False) -> dict:
    if not enabled() or not (text or "").strip():
        return {}
    try:
        raw = _chat([{"role": "user", "content": _prompt(want, question, text, flip)}])
        got = json.loads(raw) if raw else {}
    except Exception:                          # model down, slow, or not JSON: not understood, as before
        return {}
    return got if isinstance(got, dict) else {}


def kind(question: str, text: str) -> str | None:
    """'poster' / 'video' / 'both', or None."""
    if len((text or "").split()) > 12:
        return None
    c = str(_ask("kind", question, text).get("choice", "")).strip().lower()
    if c not in KINDS:
        return None
    again = str(_ask("kind", question, text, flip=True).get("choice", "")).strip().lower()
    return c if again == c else None             # two readings must agree: a guess is "not understood"


def _numbers_said(numbers: list[str], text: str) -> bool:
    """Every number of the model's offer is in the vendor's words, as a digit or a number word."""
    for n in numbers:
        if re.search(rf"(?<!\d){n}(?!\d)", text):
            continue
        words = _NUM_WORD.get(n)
        if not words or not re.search(words, text, re.I):
            return False
    return True


def offer(question: str, text: str) -> dict | None:
    """{"discount": 20.0, "offer_text": None} / {"discount": None, "offer_text": "BUY 1 GET 1"}, or None."""
    import media_bridge
    if len((text or "").split()) > 14 or not _OFFERISH.search(text or ""):
        return None                           # nothing in the answer could be an offer: never let the model invent one
    d = str(_ask("offer", question, text).get("discount", "")).strip()
    if not d or d.lower() == "none":
        return None
    got = media_bridge.parse_offer(d)
    if not got:
        return None
    if not _numbers_said(re.findall(r"\d+", d), text):
        return None
    return got


def confirm(question: str, text: str) -> bool | None:
    """True = yes, False = no, None = unclear. Short answers only (a long one is a new request)."""
    if len((text or "").split()) > 8 or re.search(r"\d", text or ""):
        return None
    c = str(_ask("confirm", question, text).get("confirm", "")).strip().lower()
    if c == "yes" and _NO_WORD.search(text or ""):
        return None
    return {"yes": True, "no": False}.get(c)
