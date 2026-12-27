"""Small talk in Tamil, Tanglish and English (typed, or Tamil-script voice): "how are you", "enna panra",
"எப்படி இருக்க", "சொல்லுப்பா", "saapteengala", "I'm fine". A warm reply, then the help this manager gives.

Only when the WHOLE message is small talk (plus "da", "bro", "boss" ...): "eppadi irukku sales" is a sales question.
Greetings ("hi", "ஹலோ") and thanks / ok / bye are answered by secretary.py's own rules (with the nickname).
"""
from __future__ import annotations

import re

EN, TA, TG = "en", "ta", "tanglish"

_FILL = (r"da|di|dei|dey|bro|boss|machan|macha|machi|pa|ppa|nga|ma|anna|akka|sir|madam|buddy|friend|ji|ra|ri|dear|"
         r"pls|please|hi+|hello+|hey+|hai|hlo|vanakkam|டா|டி|டேய்|பா|ப்பா|ங்க|மா|அண்ணா|சார்|ஹலோ|ஹை|ஹாய்|வணக்கம்")
_PARTS = {
    "how": (r"how\s+(?:are|r)\s+(?:you|u|ya)(?:\s+doing)?|how'?s\s+it\s+going|how\s+are\s+things|how\s+do\s+you\s+do|"
            r"how\s+is\s+(?:everything|life)|"
            r"(?:eppadi|epdi|eppdi|yeppadi)\s+(?:irukk?a|irukk?e|irukk?inga|irukk?eenga|irukk?enga|irukk?inge|irukk?aa|"
            r"irukk?ingala|irukk?ira|irukk?eengala)|"
            r"nalla\s+(?:irukk?iya|irukk?ia|irukk?eengala|irukk?ingala|irukk?inglaa|irukk?eya)|nalama|sowkiyama|saukiyama|"
            r"எப்படி\s*இருக்\S*|நல்லா\s*இருக்கியா|நல்லா\s*இருக்கீங்களா|நல்லா\s*இருக்கிங்களா|நலமா|சௌக்கியமா"),
    "doing": (r"what'?s\s*up|wh?atsup|wassup|sup|what\s+are\s+(?:you|u)\s+doing|wyd|"
              r"enna\s+(?:panr[ae]|panringa|panreenga|pannura|pannringa|pandra|pandringa|seira|seiringa|seyyura|"
              r"pannitu\s+irukk?a|pannittu\s+irukk?inga)|"
              r"என்ன\s*பண்ற\S*|என்ன\s*பண்றீங்க\S*|என்ன\s*செய்ற\S*|என்ன\s*செய்றீங்க\S*|என்ன\s*பண்ணிட்டு\s*இருக்\S*"),
    "ate": (r"saa?pt(?:een?gala|iya|eeya|ingala)|saa?ppitt?(?:een?gala|iya|ingala)|saapadu\s+aacha|"
            r"(?:had|have\s+you\s+had)\s+(?:your\s+)?(?:lunch|dinner|breakfast|food)|did\s+(?:you|u)\s+eat|"
            r"சாப்டீங்களா|சாப்பிட்டீங்களா|சாப்டியா|சாப்பிட்டியா|சாப்பாடு\s*ஆச்சா"),
    "fine": (r"i'?m\s+(?:fine|good|ok|okay|great|doing\s+good|doing\s+well)|(?:i\s+am|am)\s+(?:fine|good|ok|okay|great)|"
             r"(?:naan\s+)?nalla\s+irukk?(?:en|een|aen)|fine\s+(?:thanks|thank\s+you)|"
             r"நான்\s*நல்லா\s*இருக்கேன்|நல்லா\s*இருக்கேன்|நலம்"),
    "hear": (r"(?:naan\s+)?(?:pesu\w*|pesrathu|pesradhu|soldradhu|sollradhu|solradhu)?\s*(?:kekkudh?a|kekkuth?a|ketkuth?a|"
             r"kekudh?a|keakkudha|kekkudhaa)|can\s+(?:you|u)\s+hear\s+me|(?:am\s+i|is\s+it)\s+audible|mic\s+(?:test|check)|"
             r"testing|(?:நான்\s*)?(?:பேசு\S*\s*)?(?:கேக்குதா|கேட்குதா|கேக்குதா\S*)"),
    "wrong": (r"(?:ivlo|ivvalavu|romba|ellaam|ellam)?\s*thapp?(?:a|aa|u)\s*(?:solr?a|sollura|sollra|sollringa|soldra|"
              r"soldringa|panra|pannura|irukku)?|wrong\s+answer|(?:that'?s|this\s+is|it'?s|you\s+are|ur)\s+wrong|"
              r"not\s+correct|(?:இவ்ளோ|இவ்வளவு|ரொம்ப)?\s*தப்பா\s*(?:சொல்ற\S*|பண்ற\S*)?|தப்பு\s*(?:சொல்ற\S*)?"),
    "tell": (r"sollu(?:pa|ppa|nga|ngo)?|sollunga|sollungo|solu|tell\s+me|"
             r"சொல்லு\S*|சொல்லுங்க\S*"),
}
_ANY = "|".join(f"(?P<{k}>{v})" for k, v in _PARTS.items())
_SMALL = re.compile(rf"^[\s\W]*(?:(?:{_ANY}|{_FILL})(?:[\s\W]+|$))+$", re.I)
_PRIORITY = ("wrong", "hear", "how", "doing", "ate", "fine", "tell")


# talk about the talk itself, anywhere in a short message: "naan solradhu unakku puriyudha", "nee thappu thappa
# purinjikkira". Answered kindly - never sent to the database rules or the model (which guessed a job / sales list).
_META = {
    "wrong": re.compile(
        r"thapp?u\s*thapp?(?:a|aa)|thapp?(?:a|aa)\s*purinj\w*|purinj\w*\s*(?:kka|kkala|kala)?\s*(?:maatt|mattr)\w*|"
        r"puriy?ala(?:ya|iya)?\s*(?:unakku|onakku|ungalukku)|(?:unakku|onakku)\s*puriy?ala|misunderstand\w*|"
        r"(?:you|u)\s*(?:don'?t|do\s*not|are\s*not|aren'?t)\s*understand\w*|not\s+understanding\s+me|"
        r"தப்பு\s*தப்பா|தப்பா\s*புரி\S*|புரிஞ்சுக்க\s*மாட்ட\S*|புரிஞ்சிக்க\s*மாட்ட\S*|"
        r"(?:உனக்கு|உங்களுக்கு)\s*புரியல\S*|புரியல\S*\s*(?:உனக்கு|உங்களுக்கு)", re.I),
    "understand": re.compile(
        r"puriy?udh?(?:a|aa)\b|purinjudh?(?:a|aa)\b|purinju(?:kk|k)?(?:a|o)?\s*mudiy?udh?(?:a|aa)|"
        r"(?:sol(?:r|ra|lra|dra|ren|lren|radhu|lradhu|dradhu)|pes(?:ra|ren|radhu|uradhu))\w*\s*(?:nu\s*)?(?:unakku\s*|onakku\s*|ungalukku\s*)?"
        r"(?:puri|theri)\w*(?:a|aa)\b|"
        r"(?:do|can|did)\s+(?:you|u)\s+understand|understand\s+me\b|are\s+(?:you|u)\s+understanding|"
        r"புரியுதா|புரிஞ்சுதா|புரிஞ்சுச்சா|புரிஞ்சு\S*\s*முடியு\S*|புரிஞ்சிக்க\s*முடியு\S*|"
        r"(?:சொல்ற|பேசு)\S*\s+(?:நீ\s+|உனக்கு\s+|உங்களுக்கு\s+)?புரி\S*", re.I),
}
# a business word in the message: it is a real question that happens to say "puriyudha"
_BUSINESS = re.compile(r"sales|sale|bill|staff|salary|sambal|offer|menu|dish|poster|video|leave|attendance|job|price|vilai|"
                       r"review|rating|plan|follow|pending|cash|upi|kadai|shop|biriyani|biryani|"
                       r"சேல்ஸ்|விற்பனை|பில்|ஸ்டாஃப்|சம்பள|ஆஃபர்|மெனு|போஸ்டர்|லீவு|வேலை|விலை|கடை|ரிவ்யூ", re.I)


def meta_kind(text: str) -> str | None:
    t = (text or "").strip()
    if not t or len(t) > 120 or _BUSINESS.search(t):
        return None
    for k in ("wrong", "understand"):
        if _META[k].search(t):
            return k
    return None


def kind(text: str) -> str | None:
    """'how' / 'doing' / 'ate' / 'fine' / 'tell', or None when the message is anything more than small talk."""
    t = (text or "").strip()
    if not t or len(t) > 80:
        return None
    meta = meta_kind(t)
    if meta:
        return meta
    m = _SMALL.fullmatch(t)
    if not m:
        return None
    found = {k for k in _PARTS for mm in re.finditer(rf"(?:^|[\s\W])(?:{_PARTS[k]})(?=[\s\W]|$)", " " + t + " ", re.I) if mm}
    for k in _PRIORITY:
        if k in found:
            return k
    return None


EXAMPLES = {
    "secretary": {EN: '"active offers" or "make an offer poster"', TG: '"active offers enna" illa "offer poster podu"',
                  TA: '"இப்போ என்ன ஆஃபர்" அல்லது "ஆஃபர் போஸ்டர் போடு"'},
    "hr": {EN: '"who is absent today" or "how many staff"', TG: '"inniku yaaru varala" illa "ethana staff irukkanga"',
           TA: '"இன்று யார் வரவில்லை" அல்லது "எத்தனை ஊழியர்கள்"'},
    "sales": {EN: '"today\'s sales" or "top selling dishes"', TG: '"inniku sales evlo" illa "edhu adhigama vithuchu"',
              TA: '"இன்று விற்பனை எவ்வளவு" அல்லது "அதிகம் விற்ற உணவு"'},
    "accounting": {EN: '"pending bills" or "salary due"', TG: '"pending kaasu evlo" illa "sambalam evlo baaki"',
                   TA: '"நிலுவை பில்கள்" அல்லது "சம்பளம் எவ்வளவு பாக்கி"'},
    "admin": {EN: '"is my shop verified" or "how many followers"', TG: '"kadai verified ah" illa "followers evlo"',
              TA: '"கடை சரிபார்க்கப்பட்டதா" அல்லது "பின்தொடர்பவர்கள் எத்தனை"'},
}


def _t(lang: str, en: str, ta: str, tg: str) -> str:
    return {EN: en, TA: ta, TG: tg}.get(lang, en)


def reply(k: str, role: str, lang: str, role_name: str, nick: str | None = None) -> str:
    ex = EXAMPLES.get(role, EXAMPLES["secretary"])[lang if lang in (EN, TA, TG) else EN]
    me = nick or role_name
    if k == "how":
        return _t(lang, f"I'm doing great, thanks for asking! 😊 How are you? I'm {me}, ready whenever you need - try {ex}.",
                  f"நான் நல்லா இருக்கேன், கேட்டதுக்கு நன்றி! 😊 நீங்க எப்படி இருக்கீங்க? நான் {me}, எப்போதும் தயார் - {ex} மாதிரி கேளுங்கள்.",
                  f"Naan super-ah irukken, kettadhukku nandri! 😊 Neenga eppadi irukkeenga? Naan {me}, eppovum ready - {ex} maadhiri kelunga.")
    if k == "doing":
        return _t(lang, f"Just keeping an eye on your business for you 😊 Anything I can check? For example {ex}.",
                  f"உங்கள் வியாபாரத்தைக் கவனிச்சுட்டு தயாரா இருக்கேன் 😊 ஏதாவது பார்க்கணுமா? உதாரணம் {ex}.",
                  f"Unga business-ah paathuttu ready-ah irukken boss 😊 Edhavadhu check pannanuma? {ex} maadhiri kelunga.")
    if k == "ate":
        return _t(lang, f"Ha, I'm your assistant, so no food for me 😄 Hope you've eaten well! Shall I check something - {ex}?",
                  f"ஹா, நான் உதவியாளர், சாப்பிட மாட்டேன் 😄 நீங்க சாப்டீங்களா? ஏதாவது வேண்டுமா - {ex}?",
                  f"Haha, naan assistant dhaane, saapida maatten 😄 Neenga saapteengala? Edhavadhu venumna sollunga - {ex}.")
    if k == "hear":
        return _t(lang, f"Yes, I can hear you clearly! 😊 Go ahead - for example {ex}.",
                  f"ஆமாம், நல்லா கேக்குது! 😊 சொல்லுங்கள் - உதாரணம் {ex}.",
                  f"Aama boss, nalla kekkudhu! 😊 Sollunga - {ex} maadhiri kelunga.")
    if k == "wrong":
        return _t(lang, "Sorry about that! 🙏 Please tell me once more what you wanted - say it a little differently "
                        f"and I'll get it right. For example {ex}.",
                  f"மன்னிக்கவும்! 🙏 என்ன வேண்டும் என்று இன்னொரு முறை கொஞ்சம் வேறு மாதிரி சொல்லுங்கள், சரியாகச் சொல்கிறேன். உதாரணம் {ex}.",
                  f"Sorry boss, thappa pochu! 🙏 Enna venum nu innoru thadava konjam vera maathiri sollunga, sariya solren. "
                  f"Udharanam {ex}.")
    if k == "understand":
        return _t(lang, f"Yes, I understand you! 😊 Ask me in your own words - for example {ex}. If I get it wrong, just "
                        "say it once more a little differently.",
                  f"ஆமாம், புரியுது! 😊 உங்க ஸ்டைல்லயே கேளுங்க - உதாரணம் {ex}. நான் தப்பா புரிஞ்சா, கொஞ்சம் வேற மாதிரி இன்னொரு முறை சொல்லுங்க.",
                  f"Aama boss, puriyudhu! 😊 Unga style la ye kelunga - {ex} maadhiri. Naan thappa purinjaa, konjam vera "
                  "maadhiri innoru thadava sollunga.")
    if k == "fine":
        return _t(lang, f"Great to hear! 😊 What shall we look at today - {ex}?",
                  f"ரொம்ப சந்தோஷம்! 😊 இன்று என்ன பார்க்கலாம் - {ex}?",
                  f"Super, romba santhosham! 😊 Inniku enna paakalam - {ex}?")
    return _t(lang, f"I'm listening! Tell me what you need - for example {ex}.",
              f"சொல்லுங்கள், நான் தயார்! உதாரணம் {ex}.",
              f"Sollunga, naan ready! {ex} maadhiri edhavadhu kelunga.")


# ------------------------------------------------------------------ advice / "what if" questions
_WHAT_IF = re.compile(
    r"\b(?:potta+|pottal|pottaal|podalaama\w*|podalama\w*|poduvoma|kuduthaa?|kodutha|vechaa|vecha|pannaa|panna|"
    r"kammi\s+pannaa|kurachaa)\b.*\b(?:eppadi|epdi|eppdi)\s+(?:irukkum|irukum|irukku|iruku)\b|"
    r"\b(?:eppadi|epdi)\s+(?:irukkum|irukum)\b.*\b(?:offer|discount|combo|potta\w*)\b|"
    r"போட்டா\S*\s*எப்படி\s*இருக்கும்|போட்டால்\S*\s*எப்படி\s*இருக்கும்|கொடுத்தா\S*\s*எப்படி\s*இருக்கும்|"
    r"\bwhat\s+if\s+i\s+(?:put|run|give|offer|start|make|do)\b|\b(?:is\s+it|would\s+it\s+be)\s+(?:a\s+)?good\s+(?:idea|to)\b|"
    r"\bshould\s+i\s+(?:put|run|give|offer|start|make|promote|push)\b|\bhow\s+about\s+(?:an?\s+)?(?:offer|discount|combo)\b|"
    r"\bgood\s+idea\b.*\b(?:offer|discount|combo)\b", re.I)
_BOOST = re.compile(
    r"(?:\b(?:sales?|business|vyabaram|vyaparam|customers?|orders?|vithurathu|vikkala|kalla|galla)\b|விற்பனை|சேல்ஸ்|வியாபாரம்)"
    r".*(?:\b(?:enna\s+(?:pannalaam|pannalam|pannuvom|seyyalaam|seyyalam|pannanum|seiyanum)|what\s+(?:can|should|do)\s+i\s+do|"
    r"how\s+(?:can|do|to|should)\s+(?:i\s+)?(?:increase|boost|improve|grow|get\s+more|raise)|ideas?|tips?|suggestions?|"
    r"advice|yosanai|vazhi|eppadi\s+(?:adhigam|athigam|jaasthi|increase|boost)\s+(?:pannalaam|pannalam|panradhu|pannuradhu|panna))\b|"
    r"என்ன\s*(?:செய்யலாம்|பண்ணலாம்)|எப்படி\s*அதிகரிக்க\S*|ஐடியா|யோசனை)|"
    r"\b(?:increase|boost|improve|grow)\s+(?:my\s+)?(?:sales|business|orders|customers)\b|"
    r"\b(?:sales|business)\s+(?:increase|boost|adhigam|athigam|jaasthi)\s+(?:panna|pannanum|pannalaam)\b", re.I)
_PROMOTE = re.compile(
    r"\b(?:which|what|endha|entha|edhu|ethu)\s+(?:dish|item|food|saapadu|menu)?\w*\s*(?:should|ku|kku|ah|a)?\s*.*"
    r"\b(?:promote|push|highlight|feature|offer\s+podalaam|offer\s+podalam|offer\s+podanum|offer\s+kodukkalaam)\w*|"
    r"\bpromote\s+(?:pannalaam|pannalam|panna|pannanum)\b|"
    r"எந்த\s*(?:உணவு|டிஷ்|dish|item|food)\S*\s*.*(?:விளம்பர|ப்ரமோட்|ஆஃபர்|offer|promote)", re.I)


_KIND = r"(?:entha|endha|enna|edhu|ethu|what|which)\s+(?:maathiri\w*|mathiri\w*|madhiri\w*|maadhiri\w*|type|kind|vagai\w*|sort)"
_IDEA = re.compile(
    # "vera enna offer podalaam", "enna offer podalam", "வேற என்ன ஆஃபர் போடலாம்", "offer ku idea sollu"
    r"\b(?:vera|veru|veera|innum|enna|what|which|any)\s+(?:enna\s+|other\s+|new\s+)?(?:offers?|discounts?|deals?|combos?)\s+"
    r"(?:podalaam\w*|podalam\w*|poda\s*lam|kudukkalaam\w*|kudukalam\w*|pannalaam\w*|pannalam\w*|should|can|to\s+run)\b|"
    r"\b(?:offers?|discounts?)\b.*\b(?:ideas?|suggestions?|yosanai)\b|"
    r"(?:வேற|வேறு|என்ன|இன்னும்)\s*(?:என்ன\s*)?(?:ஆஃபர்|ஆபர்|டிஸ்கவுண்ட்)\S*\s*போடலாம்|(?:ஆஃபர்|ஆபர்)\S*.*(?:ஐடியா|யோசனை)|"
    # "entha maathiri offer podalam", "offer post podalam entha maathiri podalam", "what kind of offer should I run"
    rf"\b{_KIND}\b.*\b(?:offers?|discounts?|combos?|posts?|posters?|deals?)\b|\b(?:offers?|discounts?|combos?|posts?|posters?|deals?)\b.*\b{_KIND}\b|"
    r"எந்த\s*மாதிரி\S*.*(?:ஆஃபர்|ஆபர்|offer|போஸ்ட்|டிஸ்கவுண்ட்)|(?:ஆஃபர்|ஆபர்|offer|போஸ்ட்)\S*.*எந்த\s*மாதிரி|"
    # "epdi sales boost pannalam", "how to increase sales", "sales adhigam panna enna pannalam"
    r"\b(?:eppadi|epdi|eppdi|epadi|how)\b.*\b(?:sales?|vyabaram|orders?|customers?)\b.*"
    r"\b(?:boost\w*|increase\w*|improve\w*|grow\w*|adhigam\w*|athigam\w*|jaasthi\w*|koot\w*|kooda\w*|more)\b|"
    r"\b(?:sales?|orders?)\s+(?:boost|increase|improve|grow)\s+(?:panna\w*|seyya\w*|seiya\w*)\b|"
    # "oru offer idea sollu", "offer suggestion venum"
    r"\b(?:offers?|discounts?|combos?|posts?|posters?)\s+(?:ideas?|suggestions?|yosanai|tips?)\b|"
    r"\b(?:ideas?|suggestions?|yosanai|tips?)\s+(?:for\s+)?(?:an?\s+)?(?:offers?|discounts?|combos?|posts?)\b", re.I)
# a bare "idea sollu" / "suggestion kudu" / "give me ideas"
BARE_IDEA = re.compile(
    r"^\s*(?:(?:oru|some|any|nalla|good|konjam)\s+)?(?:ideas?|suggestions?|yosanai|tips?|ஐடியா|யோசனை)\s*"
    r"(?:sollu\w*|sollalam\w*|kudu\w*|venum|vendum|please|pls|tha|thaa|tharuviya|give|சொல்லு\S*|கொடு\S*)?\s*[?.!]*\s*$|"
    r"^\s*(?:give|tell|share)\s+(?:me\s+)?(?:some\s+)?(?:ideas?|suggestions?|tips?)\s*[?.!]*\s*$", re.I)


GROW = re.compile(
    # "namma business eppadi grow pannalam", "how do I grow my business", "கடையை எப்படி வளர்க்கலாம்"
    r"\b(?:business|vyabaram|vyaparam|vyaabaaram|kadai|shop|restaurant|hotel)\w*\b.*\b(?:grow\w*|growth|valar\w*|"
    r"develop\w*|munner\w*|expand\w*|scale)\b|\b(?:grow\w*|growth|valar\w*|develop|expand)\b.*\b(?:business|vyabaram|"
    r"kadai|shop)\w*\b|(?:வியாபார|கடை|தொழில்|பிசினஸ்)\S*.*(?:வளர்|வளர்ச்சி|முன்னேற)", re.I)


def is_advice(text: str) -> bool:
    """'biryani ku offer pottaa eppadi irukkum', 'இதைப் போட்டா எப்படி இருக்கும்', 'sales kammiya irukku enna
    pannalam', 'which dish should I promote': the owner asks for an idea, not for a figure."""
    t = text or ""
    return bool(_WHAT_IF.search(t) or _BOOST.search(t) or _PROMOTE.search(t) or _IDEA.search(t) or BARE_IDEA.search(t) or GROW.search(t))


def is_dish_advice(text: str) -> bool:
    """The idea is about a dish or an offer ("biryani ku offer pottaa eppadi irukkum", "which dish should I promote",
    "sales kammiya irukku"), not a general "business improve panna idea" (which every manager answers from its own data)."""
    t = text or ""
    return bool(_WHAT_IF.search(t) or _PROMOTE.search(t) or _IDEA.search(t) or GROW.search(t) or re.search(r"\bsales?\b|\bvi[kc]\w*|\bvy?aabaar\w*|விற்பனை|சேல்ஸ்", t, re.I))
