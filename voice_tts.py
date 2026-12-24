"""Voice replies for the chat page: Microsoft Edge neural voices through `edge-tts` (free, no API key).

    Tamil script  -> ta-IN-PallaviNeural
    Tanglish      -> Tamil script first (words + numbers), then ta-IN-PallaviNeural, so it sounds like a Tamil speaker
    English       -> en-IN-NeerjaNeural

The text sent to the voice service is the reply only, with links, markdown and emojis removed.
"""
from __future__ import annotations

import asyncio
import re
import threading
from collections import OrderedDict

import language as L

TA_VOICE = "ta-IN-PallaviNeural"
EN_VOICE = "en-IN-NeerjaNeural"
MAX_CHARS = 1500

# ---------------------------------------------------------------- cleaning
_URL = re.compile(r"https?://\S+|www\.\S+")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\u2B00-\u2BFF\uFE0F\u200D\u20E3]")
_MD = re.compile(r"[*_`#>|~\[\]{}<>]+")


def clean(text: str) -> str:
    """What is worth saying aloud: no links, markdown, emojis or list bullets."""
    t = _URL.sub(" ", text or "")
    t = _EMOJI.sub(" ", t)
    t = _MD.sub(" ", t)
    t = re.sub(r"^\s*(?:[-•]|\d+\.)\s+", "", t, flags=re.M)        # list markers
    t = re.sub(r"\s*\n+\s*", ". ", t)                                # lines become sentences
    t = re.sub(r"\(\s*\)", " ", t)
    t = re.sub(r"([.!?])(\s*[.!?])+", r"\1", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" .")
    return t[:MAX_CHARS]


# ---------------------------------------------------------------- Tanglish -> Tamil script
# words that a letter-by-letter reading would get wrong (English loan words, common chat words)
WORDS = {
    # Tanglish
    "unga": "உங்க", "ungalukku": "உங்களுக்கு", "ungaloda": "உங்களோட", "enna": "என்ன", "ena": "என்ன", "irukku": "இருக்கு",
    "iruku": "இருக்கு", "illa": "இல்ல", "illai": "இல்லை", "sari": "சரி", "seri": "சரி", "aama": "ஆமா", "inniku": "இன்னிக்கு",
    "innikku": "இன்னிக்கு", "naalaiku": "நாளைக்கு", "naalaikku": "நாளைக்கு", "ippo": "இப்போ", "ipo": "இப்போ", "evlo": "எவ்வளவு",
    "evalo": "எவ்வளவு", "motham": "மொத்தம்", "maasam": "மாசம்", "vaaram": "வாரம்", "naal": "நாள்", "pannunga": "பண்ணுங்க",
    "pannu": "பண்ணு", "pannava": "பண்ணவா", "pannalaam": "பண்ணலாம்", "pannalam": "பண்ணலாம்", "pannanum": "பண்ணணும்",
    "panniten": "பண்ணிட்டேன்", "pannitten": "பண்ணிட்டேன்", "sollunga": "சொல்லுங்க", "sollu": "சொல்லு", "venum": "வேணும்",
    "vendaam": "வேண்டாம்", "mudinjuduchu": "முடிஞ்சுடுச்சு", "mudinjiduchu": "முடிஞ்சிடுச்சு", "aagiduchu": "ஆகிடுச்சு",
    "aachu": "ஆச்சு", "romba": "ரொம்ப", "nalla": "நல்ல", "konjam": "கொஞ்சம்", "yaaru": "யாரு", "yaarum": "யாரும்",
    "eppo": "எப்போ", "enga": "எங்க", "inga": "இங்க", "anga": "அங்க", "adhu": "அது", "idhu": "இது", "ku": "க்கு", "kku": "க்கு",
    "la": "ல", "le": "ல", "nu": "னு", "um": "உம்", "dhaan": "தான்", "than": "தான்", "mattum": "மட்டும்", "pona": "போன",
    "vandhuchu": "வந்துச்சு", "vithathu": "வித்தது", "vithadhu": "வித்தது", "kudunga": "குடுங்க", "paarunga": "பாருங்க",
    "kaattu": "காட்டு", "super": "சூப்பர்", "neradiya": "நேரடியா", "illana": "இல்லன்னா", "peyar": "பெயர்", "peru": "பேரு",
    "oda": "ஓட", "entha": "எந்த", "endha": "எந்த", "ellam": "எல்லாம்", "ellaam": "எல்லாம்", "sariya": "சரியா",
    "inniki": "இன்னிக்கி", "vanthaanga": "வந்தாங்க", "varala": "வரல", "kitta": "கிட்ட", "ah": "அ", "ok": "ஓகே", "okay": "ஓகே", "yes": "எஸ்", "no": "நோ",
    # English loan words common in replies
    "chicken": "சிக்கன்", "mutton": "மட்டன்", "biryani": "பிரியாணி", "biriyani": "பிரியாணி", "veg": "வெஜ்", "egg": "எக்",
    "paneer": "பனீர்", "dosa": "தோசை", "idli": "இட்லி", "parotta": "பரோட்டா", "tea": "டீ", "coffee": "காபி", "fish": "ஃபிஷ்",
    "offer": "ஆஃபர்", "offers": "ஆஃபர்ஸ்", "ready": "ரெடி", "poster": "போஸ்டர்", "video": "வீடியோ", "menu": "மெனு",
    "dish": "டிஷ்", "dishes": "டிஷஸ்", "price": "ப்ரைஸ்", "discount": "டிஸ்கவுண்ட்", "staff": "ஸ்டாஃப்", "salary": "சேலரி",
    "bill": "பில்", "bills": "பில்ஸ்", "pending": "பெண்டிங்", "paid": "பெய்ட்", "sales": "சேல்ஸ்", "order": "ஆர்டர்",
    "orders": "ஆர்டர்ஸ்", "candidate": "கேண்டிடேட்", "interview": "இன்டர்வியூ", "shortlist": "ஷார்ட்லிஸ்ட்", "hire": "ஹயர்",
    "job": "ஜாப்", "jobs": "ஜாப்ஸ்", "post": "போஸ்ட்", "posts": "போஸ்ட்ஸ்", "open": "ஓப்பன்", "full": "ஃபுல்", "part": "பார்ட்",
    "time": "டைம்", "today": "டுடே", "total": "டோட்டல்", "list": "லிஸ்ட்", "add": "ஆட்", "remove": "ரிமூவ்", "update": "அப்டேட்",
    "change": "சேஞ்ச்", "confirm": "கன்ஃபர்ம்", "available": "அவைலபிள்", "stock": "ஸ்டாக்", "out": "அவுட்", "profile": "ப்ரொஃபைல்",
    "plan": "ப்ளான்", "subscription": "சப்ஸ்கிரிப்ஷன்", "payment": "பேமெண்ட்", "payments": "பேமெண்ட்ஸ்", "account": "அக்கவுண்ட்",
    "app": "ஆப்", "ziddu": "சித்து", "help": "ஹெல்ப்", "problem": "ப்ராப்ளம்", "work": "வொர்க்", "aagudhu": "ஆகுது",
    "cash": "கேஷ்", "upi": "யூபிஐ", "card": "கார்டு", "online": "ஆன்லைன்", "review": "ரிவ்யூ", "reviews": "ரிவ்யூஸ்",
    "rating": "ரேட்டிங்", "followers": "ஃபாலோயர்ஸ்", "visits": "விசிட்ஸ்", "walk": "வாக்", "in": "இன்", "and": "அண்ட்",
    "the": "த", "for": "ஃபார்", "with": "வித்", "vacancy": "வேகன்சி", "manager": "மேனேஜர்", "cook": "குக்", "waiter": "வெயிட்டர்",
    "cashier": "கேஷியர்", "master": "மாஸ்டர்", "done": "டன்", "logo": "லோகோ", "email": "ஈமெயில்", "address": "அட்ரஸ்",
}

_VOWELS = [("aa", "ஆ", "ா"), ("ee", "ஈ", "ீ"), ("ii", "ஈ", "ீ"), ("oo", "ஊ", "ூ"), ("uu", "ஊ", "ூ"), ("ai", "ஐ", "ை"),
           ("au", "ஔ", "ௌ"), ("ae", "ஏ", "ே"), ("a", "அ", ""), ("i", "இ", "ி"), ("u", "உ", "ு"), ("e", "எ", "ெ"),
           ("o", "ஒ", "ொ"), ("y", "இ", "ி")]
_CONS = [("ksh", "க்ஷ"), ("zh", "ழ"), ("th", "த"), ("dh", "த"), ("ch", "ச"), ("sh", "ஷ"), ("ng", "ங"), ("nj", "ஞ"),
         ("gn", "ஞ"), ("ph", "ஃப"), ("k", "க"), ("g", "க"), ("c", "க"), ("q", "க"), ("s", "ச"), ("j", "ஜ"), ("t", "ட"),
         ("d", "ட"), ("n", "ன"), ("p", "ப"), ("b", "ப"), ("m", "ம"), ("y", "ய"), ("r", "ர"), ("l", "ல"), ("v", "வ"),
         ("w", "வ"), ("h", "ஹ"), ("f", "ஃப"), ("z", "ஸ"), ("x", "க்ஸ")]


def _translit(word: str) -> str:
    """A romanised Tamil word, letter by letter (consonant + vowel sign; a bare consonant gets a pulli)."""
    w, out, i = word.lower(), [], 0
    while i < len(w):
        cons = next(((k, v) for k, v in _CONS if w.startswith(k, i)), None)
        if cons and not (cons[0] == "y" and (i + 1 >= len(w) or w[i + 1] not in "aeiou")) or (cons and i == 0):
            k, v = cons
            if k == "n" and (i == 0 or w.startswith(("th", "dh"), i + 1)):
                v = "ந"                                    # "nalla", "entha": the dental n
            i += len(k)
            vow = next(((vk, vs) for vk, _, vs in _VOWELS if vk != "y" and w.startswith(vk, i)), None)
            if vow:
                out.append(v + vow[1])
                i += len(vow[0])
            else:
                out.append(v + "்")
            continue
        vow = next(((vk, vi) for vk, vi, _ in _VOWELS if w.startswith(vk, i)), None)
        if vow:
            out.append(vow[1])
            i += len(vow[0])
        else:
            i += 1
    return "".join(out)


def _num_words(m: re.Match) -> str:
    return m.group(1).replace(",", "") + " ரூபாய்"


def tanglish_to_tamil(text: str) -> str:
    """'Unga Chicken Biryani offer ready, Rs.250' -> 'உங்க சிக்கன் பிரியாணி ஆஃபர் ரெடி, 250 ரூபாய்'."""
    t = re.sub(r"(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)", _num_words, text, flags=re.I)
    t = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1 சதவீதம்", t)
    t = re.sub(r"\b(\d{1,2}):(\d{2})\s*([AP])\.?M\.?\b", lambda m: f"{m.group(1)} {m.group(2)} " +
               ("காலை" if m.group(3).upper() == "A" else "மாலை"), t, flags=re.I)

    def word(m: re.Match) -> str:
        w = m.group(0)
        lw = w.lower()
        if lw in WORDS:
            return WORDS[lw]
        if w.isupper() and len(w) <= 4:                # "UPI", "HR": letter names read fine in English
            return w
        return _translit(lw)
    return re.sub(r"[A-Za-z]+", word, t)


# ---------------------------------------------------------------- voice choice + synthesis
def plan(text: str, lang: str | None = None) -> tuple[str, str, str]:
    """(voice, text to speak, browser fallback language) for a reply."""
    spoken = clean(text)
    if not lang:
        tamil, latin = len(re.findall(r"[\u0B80-\u0BFF]", spoken)), len(re.findall(r"[A-Za-z]", spoken))
        lang = L.TA if tamil and tamil >= latin else L.detect(spoken)
    if lang == L.TA:
        return TA_VOICE, tanglish_to_tamil(spoken), "ta-IN"
    if lang == L.TANGLISH:
        return TA_VOICE, tanglish_to_tamil(spoken), "ta-IN"
    return EN_VOICE, spoken, "en-IN"


_cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()
_lock = threading.Lock()


async def _speak(voice: str, text: str) -> bytes:
    import edge_tts
    out = bytearray()
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk.get("type") == "audio":
            out += chunk["data"]
    return bytes(out)


def synthesize(voice: str, text: str, timeout: float = 20) -> bytes:
    """MP3 bytes for the text. Raises when the voice service cannot be reached (the page then uses the browser voice)."""
    key = (voice, text)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    audio = asyncio.run(asyncio.wait_for(_speak(voice, text), timeout))
    if not audio:
        raise RuntimeError("no audio returned")
    with _lock:
        _cache[key] = audio
        while len(_cache) > 64:
            _cache.popitem(last=False)
    return audio
