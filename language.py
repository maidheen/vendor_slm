"""Language handling: English, Tamil (script) and Tanglish (Tamil in English letters).

The assistant answers in the language the question was asked in. Fixed messages are
hand-written per language; free-form answers are produced by the model with a
language instruction.
"""
from __future__ import annotations

import re

EN, TA, TANGLISH = "en", "ta", "tanglish"

TAMIL_SCRIPT_RE = re.compile(r"[஀-௿]")

# Common Tanglish words. One clear hit (on an otherwise Latin-script message) = Tanglish.
TANGLISH_WORDS = {"en", "aana", "mudinja", "mudincha", "mudinjadhu", "mudinjidhu", "pazhaya", "palaya", 
    "enna", "ennoda", "enaku", "enakku", "enakuu", "ennaku", "unga", "ungaluku", "ungalukku", "naa", "naan", "nan",
    "evlo", "evalavu", "evvalavu", "ethana", "ethanai", "yethana", "irukku", "iruku", "irukka", "iruka", "irundhu",
    "pannu", "pannunga", "panna", "pannanum", "pannura", "pannuren", "pannitu", "pannidu", "pannu", "sollu", "solla",
    "sollunga", "kaatu", "kaattu", "kattu", "venum", "venam", "vendam", "vendaam", "illa", "illai", "ille",
    "ippo", "ipo", "inniku", "innaiku", "nethu", "netru", "indha", "intha", "antha", "andha", "maasam", "masam",
    "varusam", "vaaram", "vaaramm", "ethu", "edhu", "yaaru", "yaru", "eppo", "epo", "epdi", "eppadi", "eppudi",
    "kudu", "kudunga", "podu", "podunga", "neekku", "neeku", "thookku", "thooku", "maathu", "mathu", "maathanum",
    "maatru", "vilai", "saapadu", "kadai", "sethu", "serthu", "serkka", "da", "dhan", "thaan", "than", "ah", "ku",
    "la", "le", "oda", "kitta", "romba", "konjam", "seri", "sari", "aama", "aamaa", "mattum", "ellam", "ellaam",
    "irukkanga", "vandhanga", "vanthanga", "aachu", "achu", "aagum", "aaguma", "mudiyuma", "theriyuma",
    "athula", "adhula", "athile", "ithula", "idhula", "avar", "avaru", "avaroda", "avarudaiya", "avan", "avanoda",
    "aval", "avaloda", "athoda", "adhoda", "apram", "appuram", "aprom", "irukka", "edhu",
    "endha", "entha", "yendha", "naal", "naalu", "adhigam", "athigam", "adhigama", "kammi", "kammiya", "vithadhu",
    "vithathu", "vandhuchu", "vanthuchu", "achu", "aanavanga", "aanaanga", "varala", "varalai", "kudukkatha",
    "kudukkala", "kettanga", "paathanga", "kekkalam", "kekalam", "vandhan", "vanthan", "vandha", "selavu",
    "nandri", "nanri", "okey", "seri", "peru", "per", "puthu", "pudhu", "podunga", "pottu", "kami", "kaami", "solunga", "paaru", "paarunga", "vaanga", "edu",
    "eduthu", "ponga", "nu", "ithu", "idhu", "athu", "adhu", "ethavathu", "evvalo", "evlavu", "enga", "engal",
}
TANGLISH_WORDS |= {
    "epadi", "yepdi", "yeppadi", "eppidi", "enukku", "enuku", "enukuu", "enakkuu", "unaku", "unakku", "ungaluku",
    "pandrathu", "pandradhu", "panrathu", "panradhu", "pannrathu", "pannuradhu", "panren", "pandren", "pannalam",
    "pannalaama", "pannuvom", "pannu", "pannikalam", "pannikiren", "pannikiran", "pannitten", "pannitaen",
    "sollunga", "solren", "sollren", "sollala", "theriyala", "therla", "puriyala", "puriyuthu", "venuma",
    "irukkum", "irukkaa", "irukkuma", "irukkudhu", "irukuthu", "irundha", "illaya", "illaiya", "yen", "yenna",
    "ennanu", "enanu", "evalo", "evlo", "evlavu", "yevlo", "ethanai", "ethna", "yaarellam", "engae", "inga",
    "anga", "ingae", "angae", "ipdi", "ippadi", "appadi", "apdi", "konjam", "nalla", "nallaa", "periya", "chinna",
    "mudiyum", "mudiyadhu", "mudiyathu", "aagudhu", "aaguthu", "aagala", "varudhu", "varuthu", "varala", "poguthu",
    "pochu", "ponom", "vandhu", "vanthu", "kudukka", "kuduthu", "vaangu", "vaanga", "vithu", "vikka", "vikkudhu",
    "kadai", "kadaila", "saapadu", "sapadu", "veetla", "naalaiku", "naalaikku", "monthla", "weekla", "todayku",
    "ennoda", "enodaya", "ennudaya", "namma", "nammaku", "avanga", "ivanga", "yaarukku", "ellarum", "ellame",
    "ellamey", "panni", "pani", "thaa", "kudu", "kodu", "kudunga", "kodunga", "databasela", "listla", "menula",
    "kadaila", "irrukuu", "irruku", "ennudya", "ennudaiya", "illana", "ilana", "aprom", "apram", "appuram", "mela", "keela", "ulla", "veliya", "thirumba",
}
# Tamil word endings that English words practically never have
TANGLISH_SUFFIX_RE = re.compile(r"^[a-z]{2,}(rathu|radhu|dhu|thu|nga|ngala|ngal|kku|ukku|ikku|anum|alam|laam|"
                                r"aama|ttu|ichu|achu|aanga|kitta|uthu|udhu|iyala|kalam|kiren|kiran|vom|tten|"
                                r"taen)$")
_ENGLISH_ENDINGS_OK = {"children", "siren", "screen", "green", "queen", "seven", "even", "oven", "eleven", "heaven",
                       "given", "driven", "taken", "linen", "kitten", "written", "often", "gotten", "button",
                       "listen", "chicken", "kitchen", "garden", "golden", "hidden", "broken", "token", "women",
                       "arena", "scala", "gala", "koala", "taco", "mattu", "mantu", "tattu", "alamu", "catchu",
                       "nachu", "gala", "salam", "eva", "anu", "venu", "manu", "bhanu"}
# words that are also plain English (or names) - need a second hit to count
_WEAK = {"da", "ah", "ku", "la", "le", "than", "nan", "oda", "naa", "na", "nu", "inga", "anga", "tha",
         "per", "okey",
         "edu", "ulla", "mela", "yen", "vanga"}


def _norm(w: str) -> str:
    """enukuu / enakkuu / ennaku -> collapse doubled letters so spelling variants match."""
    return re.sub(r"(.)\1+", r"\1", w)


_NORM_WORDS = {_norm(w) for w in TANGLISH_WORDS - _WEAK}


def detect(text: str) -> str:
    if TAMIL_SCRIPT_RE.search(text):
        return TA
    words = re.findall(r"[a-z]+", text.lower())
    strong = weak = 0
    for w in words:
        if w in _WEAK:
            weak += 1
        elif w in TANGLISH_WORDS or _norm(w) in _NORM_WORDS:
            strong += 1
        elif TANGLISH_SUFFIX_RE.match(w) and w not in _ENGLISH_ENDINGS_OK:
            strong += 1
    if strong >= 1 or weak >= 2:
        return TANGLISH
    return EN


# "open jobs list", "october vs november sales": topic words only. Tanglish and Tamil speakers write these the same way,
# so such a message keeps the language of the conversation. A real English sentence has one of these words.
_ENGLISH_SENTENCE = re.compile(r"\b(is|are|was|were|am|do|did|does|has|have|had|what|which|who|how|when|where|why|show|tell|give|get|my|i|me|"
                               r"we|our|the|a|an|of|to|for|in|on|from|with|please|can|could|you|your|hi|hello|hey|good|thanks?|bye|yes|no|not|"
                               r"any|this|that|there|it|want|need)\b", re.I)


def is_neutral(text: str) -> bool:
    return len(text.split()) <= 6 and detect(text) == EN and not _ENGLISH_SENTENCE.search(text)


# "tamil la sollu", "in tamil", "english la sollu", "தமிழில் சொல்லு", "tanglish la"
_SWITCH = [
    (TA, re.compile(r"(\btamil\s*(la|le|il|ile|a)?\b|\bin\s+tamil\b|தமிழ)", re.I)),
    (TANGLISH, re.compile(r"\btanglish\b", re.I)),
    (EN, re.compile(r"(\benglish\s*(la|le|il|a)?\b|\bin\s+english\b|ஆங்கில)", re.I)),
]
_SWITCH_VERB = re.compile(r"(sollu|solla|sollunga|say|tell|reply|answer|explain|translate|"
                          r"சொல்|பதில்|மாற்று)", re.I)


def switch_request(text: str) -> str | None:
    """Return the target language if the message only asks to repeat the answer in another language."""
    if len(text.split()) > 6 or not _SWITCH_VERB.search(text):
        return None
    for lang, rx in _SWITCH:
        if rx.search(text):
            return lang
    return None


# Word-by-word hints so the small model does not have to guess common words.
GLOSSARY = {
    # Tanglish
    "enakku": "I have / my", "enaku": "I have / my", "ennaku": "I have / my", "ennoda": "my", "en": "my",
    "unga": "your", "evlo": "how many / how much", "evalavu": "how much", "evvalavu": "how much",
    "evvalo": "how much", "ethana": "how many", "ethanai": "how many", "yethana": "how many",
    "irukku": "are there", "iruku": "are there", "irukka": "is there", "enna": "what", "yaaru": "who",
    "yaru": "who", "eppo": "when", "ethu": "which", "edhu": "which", "inniku": "today", "innaiku": "today",
    "nethu": "yesterday", "netru": "yesterday", "indha": "this", "intha": "this", "maasam": "month",
    "masam": "month", "vaaram": "week", "varusam": "year", "vilai": "price", "kaattu": "show",
    "kaatu": "show", "sollu": "tell", "sollunga": "tell", "vandhanga": "came", "vanthanga": "came",
    "mattum": "only", "ellam": "all", "romba": "most", "kammi": "least", "kami": "least",
    "vithurukku": "sold", "vithathu": "sold", "vikkuthu": "sells", "kadaila": "in my shop",
    "na": "I", "naa": "I", "naan": "I", "epadi": "how", "epdi": "how", "eppadi": "how", "yepdi": "how",
    "pandrathu": "to do", "panrathu": "to do", "pannrathu": "to do", "pannanum": "want to do", "pannu": "do",
    "pannunga": "please do", "pannidu": "do it", "pannikalam": "let us do", "venum": "want", "vendam": "don't want",
    "maathanum": "want to change", "maathu": "change", "neekku": "remove", "thookku": "remove",
    "oru": "one", "rendu": "two", "balance": "remaining / other", "matha": "other", "mathathu": "the others",
    "namma": "our / my", "nama": "our / my", "nammaku": "for us", "enthana": "how many", "enthanai": "how many",
    "ethna": "how many", "hotela": "in my hotel", "hotel": "hotel", "irukanga": "are there", "irukkanga": "are there",
    "iruku": "are there", "send": "send / show", "anuppu": "send / show",
    "address": "address", "kadai": "shop", "neram": "time", "timing": "timings",
    "wise": "for each", "panniruken": "have I done", "pannirukken": "have I done", "pottiruken": "have I posted",
    "pottirukken": "have I posted", "panniruka": "have I done", "kaattu": "show", "kaatu": "show", "latest": "latest",
    "list": "list", "peru": "names", "peyar": "name", "items": "items", "puthu": "new", "pudhu": "new", "dish": "dish", "enukuu": "I have / my",
    "enukku": "I have / my", "ennoda": "my", "daily": "daily", "vandhuchu": "came", "vanthuchu": "came",
    # Tamil script
    "எனக்கு": "I have / my", "என்": "my", "என்னுடைய": "my", "உங்கள்": "your", "எத்தனை": "how many",
    "எவ்வளவு": "how much", "உள்ளன": "are there", "இருக்கு": "are there", "இருக்கிறது": "is there",
    "என்ன": "what", "யார்": "who", "எப்போது": "when", "எந்த": "which", "இன்று": "today",
    "நேற்று": "yesterday", "இந்த": "this", "மாதம்": "month", "மாதத்தில்": "in month", "வாரம்": "week",
    "வருடம்": "year", "விலை": "price", "பில்கள்": "bills", "பில்": "bill", "மெனு": "menu",
    "மெனுவில்": "in menu", "உணவுகள்": "dishes", "உணவு": "dish", "விற்பனை": "sales", "ஊழியர்கள்": "staff",
    "ரிவ்யூ": "review", "ரிவ்யூக்கள்": "reviews", "மதிப்பீடு": "rating", "சராசரி": "average",
    "வாடிக்கையாளர்கள்": "customers", "ஆஃபர்": "offer", "ஆஃபர்கள்": "offers", "மொத்த": "total",
}


# Tamil-script words -> plain English, used INSTEAD of the model for Tamil questions (instant, never garbled).
# Keys are word stems: a Tamil word is matched by its longest known beginning (உணவுகளை -> உணவு).
TAMIL_WORDS = {
    "எத்தனை": "how many", "எவ்வளவு": "how much", "எண்ணிக்கை": "count", "மொத்த": "total", "மொத்தம்": "total",
    "என்ன": "what", "எது": "which", "எவை": "which", "யார்": "who", "எப்போது": "when", "எங்கே": "where",
    "எப்படி": "how", "ஏன்": "why",
    "என்": "my", "எனது": "my", "என்னுடைய": "my", "எனக்கு": "I have", "எங்கள்": "our", "உங்கள்": "your",
    "நான்": "I", "நாங்கள்": "we",
    "உள்ளன": "are there", "உள்ளது": "is there", "உள்ளனர்": "are there", "இருக்கு": "are there",
    "இருக்கிறது": "is there", "இருக்கின்றன": "are there", "இல்லை": "not", "வேண்டும்": "want",
    "காட்டு": "show", "காட்டவும்": "show", "காட்டுங்கள்": "show", "சொல்லு": "tell", "சொல்லுங்கள்": "tell",
    "கொடு": "give", "அனுப்பு": "send", "பட்டியல்": "list", "விவரம்": "details", "விவரங்கள்": "details",
    "எல்லா": "all", "அனைத்து": "all", "முழு": "full",
    "மெனு": "menu", "உணவு": "dish", "உணவுகள்": "dishes", "டிஷ்": "dish", "ஐட்டம்": "item", "பொருள்": "item",
    "விலை": "price", "வகை": "category", "வாரியாக": "wise", "ஒவ்வொரு": "each",
    "அதிக": "high", "உயர்ந்த": "expensive", "குறைந்த": "low", "மலிவான": "cheapest",
    "ஸ்டாக்": "stock", "இருப்பு": "stock", "கிடைக்காத": "unavailable", "கிடைக்கும்": "available",
    "விற்பனை": "sales", "பில்": "bill", "பில்கள்": "bills", "வருமானம்": "revenue", "வருவாய்": "revenue",
    "ஆர்டர்": "order", "வியாபாரம்": "sales", "தினசரி": "daily",
    "இன்று": "today", "இன்னைக்கு": "today", "நேற்று": "yesterday", "இந்த": "this", "கடந்த": "last",
    "போன": "last", "மாதம்": "month", "மாத": "month", "வாரம்": "week", "வருடம்": "year", "ஆண்டு": "year",
    "நாள்": "day", "நாட்கள்": "days",
    "ஊழியர்": "staff", "ஊழியர்கள்": "staff", "பணியாளர்": "staff", "ஸ்டாஃப்": "staff", "பெயர்": "name",
    "பெயர்கள்": "names", "சம்பளம்": "salary", "வருகை": "attendance", "வந்தார்கள்": "came", "விடுப்பு": "leave",
    "ரிவ்யூ": "review", "ரிவ்யூக்கள்": "reviews", "மதிப்பீடு": "rating", "ரேட்டிங்": "rating",
    "சராசரி": "average", "கருத்து": "comment", "சமீபத்திய": "latest", "புதிய": "new", "கடைசி": "last",
    "வேலை": "job", "வாய்ப்பு": "opening", "வாய்ப்புகள்": "openings", "பதிவிட்ட": "posted", "விண்ணப்ப": "applicant",
    "திட்டம்": "plan", "சந்தா": "subscription", "காலாவதி": "expiry", "ஆஃபர்": "offer", "ஆஃபர்கள்": "offers",
    "தள்ளுபடி": "discount", "சலுகை": "offer", "பின்தொடர்": "follower", "பின்தொடர்பவர்கள்": "followers",
    "கடை": "shop", "கடையின்": "shop", "வணிக": "business", "முகவரி": "address", "இடம்": "location",
    "நேரம்": "timings", "திறக்கும்": "open", "மூடும்": "close",
    "சேர்": "add", "சேர்க்க": "add", "நீக்கு": "remove", "நீக்க": "remove", "மாற்று": "change", "மாற்ற": "change",
    "ஒரு": "one", "ஆம்": "yes", "சரி": "ok",
    # English words written in Tamil letters (staff roles and dish names are stored in English)
    "மேனேஜர்": "manager", "மேலாளர்": "manager", "குக்": "cook", "சமையல்காரர்": "cook", "கேஷியர்": "cashier",
    "காசாளர்": "cashier", "வெயிட்டர்": "waiter", "பரிமாறுபவர்": "waiter", "மாஸ்டர்": "master",
    "பிரியாணி": "biryani", "பிரியானி": "biryani", "சிக்கன்": "chicken", "கோழி": "chicken", "மட்டன்": "mutton",
    "ஆட்டுக்கறி": "mutton", "முட்டை": "egg", "எக்": "egg", "சைவ": "veg", "வெஜ்": "veg", "பனீர்": "paneer",
    "இறால்": "prawn", "மீன்": "fish", "தோசை": "dosa", "இட்லி": "idli", "பரோட்டா": "parotta", "டீ": "tea",
    "காபி": "coffee", "ஜூஸ்": "juice", "ரைஸ்": "rice", "சாதம்": "rice", "நூடுல்ஸ்": "noodles", "சூப்": "soup",
    "பர்கர்": "burger", "தந்தூரி": "tandoori", "கிரேவி": "gravy", "ஃபேமிலி": "family", "குடும்ப": "family",
    "உள்ள": "with", "இல்லாத": "without", "தற்போதைய": "current", "தற்போது": "current", "நடப்பு": "current",
    "சரிபார்": "verified", "வெரிஃபை": "verified", "பிரபல": "popular", "அதிகம்": "most",
    # spoken Tamil (voice typing) and English loanwords in Tamil letters
    "சேல்ஸ்": "sales", "சேல்": "sales", "சேல்சு": "sales", "கலெக்ஷன்": "collection", "கலெக்சன்": "collection", "கல்லா": "sales",
    "மாசம்": "month", "வாரத்துல": "week", "வித்துச்சு": "sold", "வித்தது": "sold", "விற்றது": "sold",
    "வித்திருக்கு": "sold", "எந்த": "which", "இன்னிக்கு": "today", "நேத்து": "yesterday",
    "போஸ்டர்": "poster", "வீடியோ": "video", "பிளான்": "plan", "பில்ஸ்": "bills", "ரிவ்யூஸ்": "reviews",
    "பெண்டிங்": "pending", "வாக்-இன்": "walk-in", "வெண்டர்": "vendor", "ஐடி": "id", "கேஷ்": "cash", "வந்துச்சு": "came", "வந்தது": "came", "வித்த": "sold",
    "வித்தியாசம்": "difference", "வேறுபாடு": "difference", "ஒப்பிடு": "compare", "ஒப்பீடு": "compare",
    "வருது": "comes", "போடு": "put", "போச்சு": "went", "நேத்து": "yesterday", "முந்தைய": "previous",
}
_TAMIL_STEMS = sorted(TAMIL_WORDS, key=len, reverse=True)
_TAMIL_TOKEN = re.compile(r"[஀-௿]+")


def tamil_to_english(text: str) -> str:
    """'என் மெனுவில் எத்தனை உணவுகள் உள்ளன?' -> 'my menu how many dishes are there?' (word by word, no model)."""
    def rep(m):
        w = m.group(0)
        if w in TAMIL_WORDS:
            return TAMIL_WORDS[w]
        for stem in _TAMIL_STEMS:              # longest known beginning: உணவுகளை -> உணவு
            if len(stem) >= 3 and w.startswith(stem):
                return TAMIL_WORDS[stem]
        return w
    return re.sub(r"\s+", " ", _TAMIL_TOKEN.sub(rep, text)).strip()


# ---------------- spelling correction ----------------
# Business words vendors type, and common misspellings. Unknown words close to one of these are corrected.
KEY_WORDS = ["address", "sales", "staff", "dishes", "dish", "menu", "reviews", "review", "rating", "timings",
             "timing", "followers", "applicants", "category", "price", "bills", "orders", "salary", "attendance",
             "offers", "subscription", "location", "items", "today", "yesterday", "month", "week", "average",
             "available", "stock", "costliest", "cheapest", "employees", "revenue", "total", "verified"]
TYPOS = {"adress": "address", "addres": "address", "adres": "address", "addrss": "address", "adrs": "address",
         "sles": "sales", "sale": "sales", "salse": "sales", "staf": "staff", "satff": "staff", "dishs": "dishes",
         "dises": "dishes", "reviw": "review", "reveiw": "review", "reviws": "reviews", "raiting": "rating",
         "rateing": "rating", "menue": "menu", "mnu": "menu", "timimg": "timing", "itmes": "items",
         "folowers": "followers", "aplicants": "applicants", "catagory": "category", "categry": "category",
         "todays": "today", "tday": "today", "mnth": "month",
         # spelling variants of inniku (today) / nethu (yesterday)
         "innikuu": "inniku", "innikku": "inniku", "inikku": "inniku", "iniku": "inniku", "innaikku": "inniku",
         "innaikuu": "inniku", "innikki": "inniku", "inniki": "inniku", "indaiku": "inniku", "innaiki": "inniku",
         "innaku": "inniku", "inikki": "inniku", "nethiku": "nethu", "nethikku": "nethu", "neththu": "nethu",
         "nethuu": "nethu",
         # informal Tanglish spellings -> one standard spelling (so the rules always recognise them)
         "inikuu": "inniku", "innikuu": "inniku", "avngaa": "avanga", "avnga": "avanga", "avangaa": "avanga",
         "avangha": "avanga", "avangalo": "avangaloda", "avngaloda": "avangaloda", "avangaloda": "avangaloda",
         "irrukura": "irukkura", "irukura": "irukkura", "irrukkura": "irukkura", "iruka": "irukka",
         "irrukka": "irukka", "irrukaa": "irukka", "irrugaa": "irukka", "irruku": "irukku", "irukuu": "irukku",
         "irukkuu": "irukku", "irrukuu": "irukku", "irukanga": "irukkanga", "irrukanga": "irukkanga",
         "evvlo": "evlo", "yevlo": "evlo", "evloo": "evlo", "evlooo": "evlo", "evalo": "evlo", "evelo": "evlo",
         "evvalo": "evlo", "ethanai": "ethana", "ethna": "ethana", "ethanaa": "ethana", "yethana": "ethana",
         "solu": "sollu", "solluu": "sollu", "sollu": "sollu", "sollungo": "sollunga", "solunga": "sollunga",
         "pannura": "pannura", "panura": "pannura", "panra": "pannura", "pandra": "pannura", "pannra": "pannura",
         "pannu": "pannu", "panu": "pannu", "pannuu": "pannu", "kudu": "kudu", "kuduu": "kudu", "kodu": "kudu",
         "kudunga": "kudunga", "kodunga": "kudunga", "mathu": "maathu", "maathu": "maathu", "mathanum": "maathanum",
         "maathanum": "maathanum", "kaatu": "kaattu", "kattu": "kaattu", "kaatuu": "kaattu", "kaattunga": "kaattu",
         "peyar": "peyar", "perru": "peru", "peruu": "peru", "naames": "names", "nams": "names", "nmaes": "names",
         "yaru": "yaaru", "yaarru": "yaaru", "yaaruu": "yaaru", "enaa": "enna", "ennaa": "enna", "ena": "enna",
         "vandhangala": "vandhanga", "vanthangala": "vandhanga", "varalaa": "varala", "varla": "varala",
         "mattum": "mattum", "mutum": "mattum", "muttum": "mattum", "matum": "mattum"}

# short spoken Tanglish that once got English replies ("ok podu", "thanks boss", "kyc mudinjuthaa")
TANGLISH_WORDS |= {"boss", "theernthuduchu", "theerndhuduchu", "theernthuruchu", "aachaa", "aacha", "achaa", "aachu",
                   "mudinjuthaa", "mudinjutha", "mudinjudha", "mudinjuducha", "podunga", "pannidu", "vaanga", "vanga", "kurai", "kuraichu",
                   "eththu", "eththi", "roobai", "rubai", "vilai"}
TANGLISH_WORDS |= {"pannum", "pannunga", "puthasaa", "puthasa", "pudhusaa", "puthusaa", "nallikuu", "nalliku", "naalaiku", "kami", "kaami",
                   "munnadi", "mundi", "munndi", "ithukuu", "ithuku", "idhuku", "edukkanum", "edukanum", "venum", "vendum", "pona", "poona", "ponna", "kadantha", "varusam", "maasam", "nalla", "vyabaram", "vyaparam", "pochu", "poguthu", "kaasu", "panam", "odura", "pogura", "kedakura",
                   "kidakura", "suma", "summa", "pasanga", "vandhuttangala", "vandhangala", "vanthangala", "yaaravathu",
                   "yaarachum", "velaikku", "kaiyila", "kaila", "baaki", "balance", "varanum", "aagiducha", "mudiyapotha",
                   "thedi", "puthusa", "pudhusa", "onkitta", "unkitta", "kekaa", "mudiyum", "pendings", "leavu",
                   "apram", "aprom", "vera", "thana", "thaana", "mattum", "epdi", "eppadi",
                   "vanakkam", "vanakam", "vannakkam", "avanga", "avangaloda", "avangalukku", "irukkura", "irukka", "irukku", "kaattu", "maathu",
                   "maathanum", "sollu", "sollunga", "pannura", "kudu", "kudunga", "yaaru", "evlo", "ethana", "peru",
                   "peyar", "varala", "vandhanga", "mattum", "enna"}
_NORM_WORDS |= {_norm(w) for w in TANGLISH_WORDS - _WEAK}

# double letters collapsed -> standard spelling, for every Tanglish word we know ("sollluu" -> "sollu")
_CANON: dict[str, str] = {}
for _w in sorted(set(TYPOS.values()) | TANGLISH_WORDS - _WEAK, key=len, reverse=True):
    _CANON.setdefault(_norm(_w), _w)
for _w, _std in TYPOS.items():
    _CANON[_norm(_w)] = _std


TYPOS.update({
    "leavu": "leave", "leevu": "leave", "leav": "leave", "lev": "leave", "leve": "leave", "leaveu": "leave",
    "onkitta": "unga kitta", "unkitta": "unga kitta", "ungitta": "unga kitta", "onga": "unga",
    "kekaa": "kekkalam", "kekka": "kekkalam", "kekalaam": "kekkalam", "kekkalaam": "kekkalam", "kekalam": "kekkalam",
    "ennalam": "enna ellam", "enalam": "enna ellam", "ennellam": "enna ellam", "yar": "yaar", "yaru": "yaaru",
    "pendings": "pending", "pendingu": "pending", "baaki": "balance", "baki": "balance",
    "pendigs": "pending", "pendig": "pending", "pendng": "pending", "pnding": "pending", "pening": "pending",
    "pendin": "pending", "billa": "bills", "billu": "bills", "billsu": "bills", "bilss": "bills", "bils": "bills",
    "ethulam": "which all", "ethulaam": "which all", "edhulam": "which all", "ethellam": "which all",
    "salry": "salary", "salery": "salary", "sallary": "salary", "stafs": "staff", "staffs": "staff",
    "sals": "sales", "seles": "sales", "ordr": "orders", "oders": "orders", "ordres": "orders",
    "menuu": "menu", "manu": "menu", "reviwes": "reviews", "reveiws": "reviews",
    "eatha": "ethana", "eathana": "ethana", "etha": "ethana", "ethanna": "ethana",
    "diah": "dish", "dihs": "dish", "dsih": "dish", "dishh": "dish", "enukuu": "enakku", "enukku": "enakku",
    "onlinela": "online", "onlinele": "online", "onlineil": "online", "onlin": "online", "onlien": "online",
    "panaga": "pannanga", "pananga": "pannanga", "pannaga": "pannanga", "panninanga": "pannanga",
})
# fuzzy spelling correction targets (difflib): the business words vendors mistype most
KEY_WORDS.extend(["applicant", "candidate", "application"])
KEY_WORDS.extend(w for w in ["pending", "orders", "salary", "staff", "sales", "menu", "reviews", "bills"]
                 if w not in KEY_WORDS)
for _w, _std in TYPOS.items():
    _CANON[_norm(_w)] = _std

# ---------------- casual, friend-style phrases -> the standard question ----------------
# A shop owner talks to the assistant like a friend. These phrases are turned into the standard
# question (that the tested rules know) before anything else. Order matters: most specific first.
CASUAL = [
    # roundabout questions -> the whole question becomes the standard one (".*" on both sides)
    (r"^.*\b(?:vela\w*\s+ku\s+aal|velaikku\s+aal|aal)\s+thed\w*.*$", "how many job posts"),
    # held-out audit 2026-12-27: ways vendors really ask
    (r"^.*\b(?:enakku|en|namma)\s+keez?h?a?\w*\b.*\b(?:ethana|evlo|evalo)\b.*$", "how many staff do I have"),
    (r"^.*\b(?:ethana|evlo|evalo|how\s+many)\b.*\b(?:vela\s+vaaipp?u|vacanc\w*)\b.*$|^.*\bhiring\s+posts?\b.*$",
     "how many job posts"),
    (r"^.*\bselect\s+(?:aana(?:vanga|vaanga|anga)|aag\w*)\b.*$", "how many applicants are shortlisted"),
    (r"^.*\bvela\s+vaaip+u\b.*$", "how many job posts"),
    (r"^.*\bstaffs?\s+strength\b.*$", "how many staff do I have"),
    (r"^.*\bmenu\s+size\b.*$", "how many dishes in menu"),
    (r"\bmoney\s+came\s+in\b", "sales"),
    (r"^.*\bkaasu\s+var(?:aadha|aatha|ala|alai)\s+bills?\b.*$", "pending payments"),
    (r"^.*\b(?:pay|salary)\s+each\s+(?:worker|employee|staff)\w*\b.*$|"
     r"^.*\b(?:ovvoru|each)\s+(?:worker|staff|employee|aal)\w*\b.*\b(?:pay|salary|sambal\w*)\b.*$", "salary of each staff"),
    (r"^.*\b(?:nera|nerla|nerula|neril)\b.*\bvandh\w*.*$|^.*\bkadai\s*(?:ku|kku)\s+vandha\s+(?:aalunga|customers?|makkal)\b.*$",
     "how many walk-ins"),
    (r"^.*\byaarum\s+orders?\s+pann?al?a\b.*$", "least selling dish"),
    (r"^.*\b(?:vikkave|vikkavae|pogave|vikala|vikkala)\s+(?:illa|illai|ila)\b.*$|^.*\bslow\s+moving\b.*$", "least selling dish"),
    (r"^.*\b(?:kurai|complaint)\s+sonn\w*\b.*$|^.*\b(?:low|bad|negative)\s+(?:rating\s+)?reviews?\b.*$", "show bad reviews"),
    (r"^\s*(?:indha\s+)?maas(?:am|a)\s+sales\b.*$", "sales this month"),
    # a plan's days left, never the price list of plans for sale; a bare "sales sollu" is the sales total
    (r"^.*\b(?:subscription|plan)\b.*\b(?:evlo|ethana|evvalavu|how\s+many)\s+(?:naal|naatkal|days?)\b.*$|"
     r"^.*\b(?:evlo|ethana)\s+(?:naal|days?)\b.*\b(?:subscription|plan)\b.*$", "plan eppo expire"),
    (r"^\W*(?:en\s+|namma\s+)?sales\s+(?:sollu|sollunga|kaattu|kaatu|enna)\W*$", "total sales evlo"),
    (r"^.*\b(?:inniku|innaiku|today'?s?)\b.*\bspecial\b.*$", "ippo enna offers"),
    (r"^\W*(?:naalaikku|naalaiku|nalaiku|nalaikku|tomorrow)\s+(?:kadai\s+|shop\s+)?(?:leave\w*|leev\w*|leav\w*|open\w*|irukk\w*|thira\w*)\W*$",
     "is the shop open tomorrow"),
    (r"^.*\byaar\s+yaar\w*\s+(?:ellaam|ellam|lam)?\s*(?:irukk\w*|velai\s+paak\w*|work\s+pann\w*)\b.*$", "staff list"),
    (r"^\s*(?:(?:en|enga|namma|my|unga)\s+)?(?:kadai\w*\s+)?staff\s+(?:yaaru|yaar|yaarellam|yaar\s+yaar)\s*[?.!]*$", "show staff list"),
    (r"^.*\bnalla\s+(?:vikkudhu|vikkuthu|pogudhu|poguthu|vikkura|pora)\b.*$", "top selling dish"),
    (r"^.*\b1\s*star\s+kud\w*.*$|^.*\b(?:kettadha|kettadhu|mosam\w*)\s+sonna\b.*$", "show bad reviews"),
    (r"^.*\b(?:evlo|ethana|evalo)\s+stars?\b.*$|^.*\bstar\s+rating\b.*$|^.*\bstars?\b.*\bkudukk?u?r\w*.*$", "average rating"),
    (r"^.*\b(?:gpay|phonepe|paytm)\b.*\bpay\s+pann\w*.*$", "cash vs upi"),
    (r"^.*\bmaas\w*\b.*\b(?:motham|total)\b.*\bvandh\w*.*$", "sales this month"),
    (r"^.*\b(?:romba|adhigama|niraya|neraya)\s+vaang(?:ra|ura|uradhu|radhu|ranga|uranga)\w*\b.*$", "top selling dish"),
    (r"^.*\bstars?\s+(?:evlo|ethana|evalo)\s+kud\w*.*$", "average rating"),
    (r"^.*\b(?:sambal\w*|salary|pay)\b.*\bkud(?:ukka|u)\s+vendi\w*.*$|^.*\bkud(?:ukka|u)\s+vendi\w*\s+(?:sambal\w*|salary|pay)\b.*$",
     "unpaid salary"),
    (r"^.*\bwhat\s+(?:dishes|items|food)\s+do\s+(?:i|we)\s+(?:sell|have|serve)\b.*$|^.*\benna\s+(?:enna\s+)?kidaikk?\w*.*$",
     "show menu"),
    (r"^.*\b(?:ethana|evlo|evalo|how\s+many)\b.*\bvela\w*\s+posts?\b.*$|^.*\bvela\w*\s+posts?\b.*\b(?:ethana|evlo)\b.*$",
     "how many job posts"),
    (r"^\s*(?:inniku|innaiku|today)\s+(?:yaaru|yaar|who)\s+(?:leave|leevu|leeve)\s*[?.!]*\s*$", "who is on leave today"),
    (r"^.*\bpona\s+maas\w*.*\b(?:mundh?ina|munthina|adhukku\s+munn?\w*)\s+maas\w*.*$", "compare last month and the month before"),
    (r"^.*\b(?:evlo|evalo|ethana|how\s+many)\b.*\bjob\s*pa+(?:k|r)\w*.*$", "how many staff do I have"),
    (r"^.*\boutstanding\b.*\bcustomers?\b.*$|^.*\bcustomers?\b.*\boutstanding\b.*$", "pending payments"),
    (r"^.*\bselect\s+(?:panna|pannuna|aana|aagi\w*)\s+(?:candidates?|aalunga|applicants?)\b.*$",
     "how many applicants are shortlisted"),
    (r"^.*\b(?:account|kadai|shop|business|profile)\s+(?:approve|verify|verified)\w*\s*(?:aagi\w*|aach\w*|aa|ah)?\b.*$",
     "is my business verified"),
    (r"^.*\b(?:sambalam|salary)\b.*\b(?:kudukkanum|kodukkanum|kudukkaadha\w*|kudukkala|kudukala|baaki|balance)\b.*$",
     "salary kudukkatha attendance days evlo"),
    (r"^.*\b(?:kudukkaadha|kudukkatha|innum\s+kudukk\w*)\s+(?:sambalam|salary)\b.*$",
     "salary kudukkatha attendance days evlo"),
    (r"^.*\b(?:inniku|innaiku|today)\b.*\bvandha\s+(?:staff|aalunga|workers?|pasanga)\b.*$", "who is present today"),
    # sales
    (r"\b(vyabaram|vyaparam|viyabaram|business|biz|sales?)\s+(epdi|eppadi|epadi|yepdi)\s*(pochu|irukku|iruku|poguthu|"
     r"pogudhu|ponuchu|iruntuchu)?", "sales evlo"),
    (r"\b(kaasu|panam|cash|collection)\s+evlo\s+(vandhuchu|vanthuchu|vanduchu|aachu|achu)\b", "sales evlo"),
    (r"\bevlo\s+(kaasu|panam|collection)\s+(vandhuchu|vanthuchu|aachu|achu)\b", "sales evlo"),
    (r"\b(nalla|nallaa|nalla\s+than)\s+(odura|oodura|pogura|poguthu|vikkura|vikkudhu|vikkuthu)\s+(dish|item|saapadu)\w*",
     "top selling dishes"),
    (r"\b(suma|summa|chumma)\s+(kedakura|kidakura|kedakkura|kidakkura|irukkura|iruku)\s+(dish|item|saapadu)\w*",
     "least selling dishes"),
    (r"\b(odatha|vikkatha|pogatha|vikkaadha)\s+(dish|item|saapadu)\w*", "least selling dishes"),
    # staff / HR
    (r"\b(pasanga|payyanga|aalunga|staff|velaiyaalunga)\s+(ellam|ellaam|ellarum)?\s*(vandhuttangala|vanthuttangala|"
     r"vandhangala|vanthangala|vandhutaangala|vandhacha|vanthacha)\b", "inniku yaaru vandhanga attendance"),
    (r"\b(velaikku|velaiku)\s+(yaaravathu|yaarachum|yaaru)\s+(vandhangala|vanthangala|vandhanga|vanthanga)\b",
     "inniku yaaru vandhanga attendance"),
    (r"\b(yaaravathu|yaarachum|yaaraavathu)\s+(leave|lev)\s*(ah|aa|la|ilaya)?\b", "inniku leave la yaaru"),
    (r"\b(yaar|yaaru)\s+(yaaru|yaar)\s+(irukkanga|irukanga|irukkaanga|velai\s+seiyuranga)\b", "staff names sollu"),
    # accounting
    (r"\b(kaiyila|kaila|kaiyil|kaiyile)\s+(evlo|evalo)\s+(kaasu|panam|cash)\b", "cash vs upi payment method"),
    (r"\b(yaarukku|yaaruku|yaruku)\s+(sambalam|salary)\s+(balance|pending|kudukkanum|tharanum)\b",
     "salary kudukkatha attendance days evlo"),
    (r"\b(sambalam|salary)\s+(balance|pending)\b", "salary kudukkatha attendance days evlo"),
    (r"\b(pending|balance)\s+(kaasu|panam|amount)\s+(evlo|evalo)?\s*(varanum|varuma|varum|irukku)?\b", "pending bills evlo"),
    (r"\b(evlo|evalo)\s+(kaasu|panam)\s+(varanum|baaki|balance)\b", "pending bills evlo"),
    # admin
    (r"\bkadai\s+(ok|approve|verify|verified)\s*(aagiducha|aachu|achaa|aaguducha|ah|aa)?\b", "is my business verified"),
    (r"\bplan\s+(mudiya\s*potha|mudiyapotha|mudiya\s*pogutha|mudiyuma|eppo\s+mudiyum|mudinjucha|mudinjidicha)\b",
     "plan eppo expire aagum"),
    (r"\b(evlo|ethana|evalo)\s+(per|peru|people)\s+(kadai|kadaiya|kadaiyai|shop|hotel)\s+(thedi|search|thedi\s+vandhu)\s*"
     r"(vandhanga|vanthanga|vandhaanga)?\b", "walk-ins evlo"),
    # secretary
    (r"\b(namma|ennoda|en|unga)?\s*(kadai|kadaiyoda|kadaiyin|shop|hotel|business)\s+(name|peru|peyar|per)\b", "shop name"),
    (r"\b(ennoda|en|namma)?\s*(hotel|kadai|restaurant)\s+(address|adress|vilasam|location)\b", "shop address"),
    (r"\b(puthusa|pudhusa|puthu|pudhu)\s+(oru\s+)?(dish|item|saapadu)\s+(podu|podunga|add\s+pannu|sethu|serthu)\b",
     "add pannanum dish"),
    # help (bug 5)
    (r"\b(naa|naan|na)?\s*(enna\s+ellam|enna\s+lam|enna)\s+(unga\s+kitta\s+)?(kekkalam|kekka\s+mudiyum|"
     r"kekkalam\s+mudiyum)\b", "enna ellam kekkalam"),
]
_CASUAL = [(re.compile(p, re.I), r) for p, r in CASUAL]


# Tamil-script questions read as Latin Tanglish (Personal Secretary, the vendor's own 50 questions, 2026-12-27).
# Kept apart from _CASUAL: loose on purpose, so they only run on text that came from Tamil script.
_TA_LATIN = [(re.compile(rx, re.I), rep) for rx, rep in [
    # "mutton biryani irukka, price enna" -> "is it on the menu" answer, which gives the price and stock too
    (r"^\s*(.+?)\s+irukk?a\s*[,.?]?\s*(?:price|vilai|rate)\s+(?:enna|evlo|evvalavu)\s*\??\s*$",
     lambda m: f"{m.group(1)} available ah"),
    (r"^\s*enakku\s+(?:intha|indha)\s+|\b(?:vishayam|visayam|vishayatha|vishayathai)\b", ""),   # "enakku intha X vishayam remove"
    (r"^.*\binniku\b.*\b(?:open|close|leave|leevaa|leeva|leava|thirakk\w*|moodu\w*)\b.*$", "is the shop open today"),
    (r"^.*\b(?:sunday|monday|tuesday|wednesday|thursday|friday|saturday)\b.*\b(?:timing|time|open|close)\b.*$|"
     r"^.*\b(?:timing|time)\b.*\b(?:sunday|monday|tuesday|wednesday|thursday|friday|saturday)\b.*$",
     lambda m: "shop timing on " + re.search(r"(?i)sunday|monday|tuesday|wednesday|thursday|friday|saturday", m.group(0)).group(0).lower()),
    (r"^.*\b(?:ethana|evlo)\s+manikku\s+(?:open|close|thirakk\w*)\b.*$", "shop timing"),
    (r"^.*\b(?:area|landmark|location|map)\b.*$", "shop address"),
    (r"^.*\b(?:entha|endha|which)\s+category\s+la\s+var\w*.*$|^.*\b(?:restaurant|food\s+stall)\s+(?:ah|aa)\b.*$",
     "what is my shop category"),
    (r"^.*\b(?:out\s+of\s+stock|stock\s+illa\w*)\b.*\b(?:ethana|evlo)\b.*$|^.*\b(?:ethana|evlo)\b.*\b(?:out\s+of\s+stock|stock\s+illa\w*)\b.*$",
     "how many dishes out of stock"),
    (r"^.*\boffers?\b.*\b(?:ethana|evlo)\b.*\bactive\b.*$", "which offers are active"),
    (r"^.*\b(?:motham\s+)?(?:ethana|evlo)\s+(?:dish|dishes|item|items)\s+irukk\w*.*$", "how many dishes in menu"),
    (r"^.*\b(?:inniku|today'?s?)\b.*\bspecial\b.*$|^\s*(?:enna\s+)?special\s+(?:enna|irukku)\b.*$", "ippo enna offers"),
    (r"^.*(?:₹|rs\.?\s*)(\d+)\s*-?\s*kk?ulla\b.*$|^.*\b(\d+)\s*(?:rupees?|rs)?\s*kk?ulla\b.*$",
     lambda m: f"dishes under {m.group(1) or m.group(2)}"),
    (r"^.*\b(?:drinks|juice|kudikka)\b.*$", "show drinks"),
    (r"^.*\bcheap\w*\b.*\b(?:adhiga|athika|athiga|adhigam|athigam|high)\b.*$", "cheapest dish? costliest dish?"),
    (r"^.*\b(?:customers?)\b.*\b(?:category|food)\b.*\b(?:paark\w*|paakk\w*|view\w*)\b.*$", "top selling dish"),
    (r"^.*\b(?:starters?)\b.*\b(?:category|dish\w*|kaattu|enna)\b.*$", "show starters"),
    (r"^.*\b(?:views?|likes?)\b.*$", "how many posts"),
    (r"^\s*(?:pudhusa\s+)?(.+?)\s+(?:₹|rs\.?\s*)?(\d+)\s*-?\s*(?:ku|kku)\s+(?:pudhusa\s+)?add\s+pann\w*\b.*$",
     lambda m: f"add {m.group(1)} for {m.group(2)}"),
    (r"^\s*(.+?)\s+add\s+pannu,?\s+(\w+)\s+category\s+la\s+(?:₹|rs\.?\s*)?(\d+)\s+podu\b.*$",
     lambda m: f"add {m.group(1)} for {m.group(3)} in {m.group(2)}"),
    (r"^\s*(.+?)\s+(?:again\s+)?in[\s-]*stock\b.*$", lambda m: f"{m.group(1)} back in stock"),
    (r"^\s*(.+?)\s+(?:innum\s+)?stock\s+(?:la\s+)?irukk?a\b.*$", lambda m: f"{m.group(1)} available ah"),
    (r"^.*\bveg\b.*\b(?:item|items|dish|dishes|enna|ennenna)\b.*$", "show veg dishes"),
]]


def ta_latin_to_standard(text: str) -> str:
    """'namma kadaiyila motham ethana dish irukku' (read from Tamil script) -> 'how many dishes in menu'."""
    for rx, rep in _TA_LATIN:
        text = rx.sub((lambda m, f=rep: f" {f(m)} ") if callable(rep) else f" {rep} ", text)
    return re.sub(r"\s+", " ", text).strip()


def casual_to_standard(text: str) -> str:
    """'inniku vyabaram epdi pochu?' -> 'inniku sales evlo?' (only Latin-letter Tanglish phrases)."""
    for rx, rep in _CASUAL:
        # spaces on both sides: "my shop name" must not become "myshop name"; a function builds the text from the match
        text = rx.sub((lambda m, f=rep: f" {f(m)} ") if callable(rep) else f" {rep} ", text)
    return re.sub(r"\s+", " ", text).strip()


# Tamil casual phrases (Tamil script)
CASUAL_TA = [
    (r"வியாபாரம்\s*எப்படி\s*(போச்சு|இருக்கு|போகுது)", "இன்று விற்பனை எவ்வளவு"),
    (r"(பசங்க|ஊழியர்கள்)\s*(எல்லாம்)?\s*வந்துட்டாங்களா", "இன்று யார் வந்தார்கள் வருகை"),
    (r"யாராவது\s*(லீவ்|விடுப்பு)", "இன்று விடுப்பில் யார்"),
    (r"கடை\s*(பெயர்|பேர்)", "என் கடையின் பெயர் என்ன"),
    (r"^.*(?:எவ்வளவு|எத்தனை)\s*(?:பேர்|ஆள்\S*|ஆளுங்க\S*).*வேலை\s*(?:செய்|பார்|பாக்)\S*.*$", "how many staff do I have"),
    (r"^.*(?:போன|கடந்த)\s*மாச\S*.*(?:முந்தின|முந்தைய|அதுக்கு\s*முன்)\S*\s*மாச\S*.*$", "compare last month and the month before"),
    (r"^.*(?:முந்தின|முந்தைய)\s*மாச\S*.*(?:போன|கடந்த)\s*மாச\S*.*$", "compare last month and the month before"),
    (r"^.*(?:போன|கடந்த)\s*மாச\S*.*இந்த\s*மாச\S*.*$|^.*இந்த\s*மாச\S*.*(?:போன|கடந்த)\s*மாச\S*.*$",
     "compare this month and last month sales"),
    (r"^.*வேலை\s*(?:செய்|பார்|பாக்)\S*.*(?:எவ்வளவு|எத்தனை)\s*(?:பேர்|ஆள்\S*).*$", "how many staff do I have"),
    (r"^.*(?:அப்ளை\s*(?:பண்ண|செஞ்ச|செய்த)\S*|விண்ணப்பி\S*|விண்ணப்பதாரர்\S*).*$", "applicants list"),
    (r"^.*ஷார்ட்\s*லிஸ்ட்\S*.*(?:எத்தனை|எவ்வளவு)\S*.*$|^.*(?:எத்தனை|எவ்வளவு)\S*.*ஷார்ட்\s*லிஸ்ட்\S*.*$",
     "how many applicants are shortlisted"),
    (r"^.*ஷார்ட்\s*லிஸ்ட்\S*.*$", "shortlisted applicants list"),
    (r"^.*(?:இன்னைக்கு|இன்று|இன்னிக்கு).*(?:யார்|யாரு)\S*.*வரல\S*.*$", "who is absent today"),
    (r"^.*(?:இன்னைக்கு|இன்று|இன்னிக்கு).*(?:யார்|யாரு)\S*\s*(?:லீவ்|லீவு|விடுப்பு|விடுமுறை)\S*.*$", "who is on leave today"),
    (r"^.*(?:எவ்வளவு|எத்தனை)\s*(?:பேர்|ஆள்\S*).*வேலை\S*\s*இருக்\S*.*$", "how many staff do I have"),
    (r"^.*ஆள்\s*தேட?\S*.*$|^.*வேலை\s*போஸ்ட்\S*.*$|^.*(?:வேலை\s*வாய்ப்பு|வேகன்சி)\S*.*$", "how many job posts"),
    (r"^.*(?:எவ்வளவு|எத்தனை)\s*(?:பேர்|ஆள்\S*|ஸ்டாஃப்)\s*(?:இருக்காங்க|இருக்கா\S*|வச்சிருக்\S*)\S*.*$", "how many staff do I have"),
    (r"^.*(?:இன்னைக்கு|இன்று|இன்னிக்கு)\S*\s*(?:மொத்தம்\s*)?எவ்வளவு\s*(?:வந்துச்சு|வந்தது|ஆச்சு|கிடைச்சுது)\S*.*$",
     "what are my sales today"),
    (r"^.*(?:விக்கவே|விற்கவே|விக்கல|போகவே)\s*(?:இல்ல|இல்லை)\S*.*$", "least selling dish"),
    (r"^.*(?:கெட்ட|மோசமான|குறை\s*சொன்ன|நெகட்டிவ்)\s*(?:ரிவ்யூ|விமர்சன)\S*.*$", "show bad reviews"),
    (r"^.*பிளான்\S*.*(?:முடி|எக்ஸ்பைர்|காலாவதி)\S*.*$", "when does my plan expire"),
    (r"^.*எந்த\s*பிளான்\S*.*$", "what is my plan"),
    (r"^.*(?:லீவு|லீவ்|விடுப்பு)\S*\s*(?:யாரு|யார்|யாரெல்லாம்)\S*\s*[?.!]*$", "who is on leave today"),
    (r"^.*(?:நல்லா|அதிகமா|நல்ல)\s*(?:விக்குது|விக்கிற|விற்குது|போகுது|போற)\S*.*$", "top selling dish"),
    (r"^.*வேலை\S*\s*விட்டு\s*(?:போன|நின்ன|போயிட்ட)\S*.*$", "who resigned"),
    (r"^.*இந்த\s*மாச\S*.*(?:கொடுத்த|குடுத்த)\S*\s*சம்பள\S*.*$", "salary paid this month"),
    (r"^.*(?:பணம|கேஷ்)\S*\s*(?:UPI|upi|யுபிஐ).*$|^.*கேஷ்\S*.*யுபிஐ\S*.*$|^.*யுபிஐ\S*.*கேஷ்\S*.*$", "cash vs upi"),
    (r"^.*(?:வெரிஃப\S*|வெரிபை\S*|சரிபார்\S*).*$", "is my shop verified"),
    (r"^.*பிளான்\S*.*(?:எப்போ|எப்ப|என்னைக்கு|எப்பொழுது)\s*(?:முடி|எக்ஸ்பைர்|காலாவதி)\S*.*$", "when does my plan expire"),
    (r"^.*பிளான்\S*\s*(?:என்ன|எது)\S*.*$", "what is my plan"),
    (r"^.*யார\S*.*வேலை\s*(?:செய்|பார்|பாக்)\S*.*$", "staff list"),
]
_CASUAL_TA = [(re.compile(p), r) for p, r in CASUAL_TA]


def casual_to_standard_ta(text: str) -> str:
    for rx, rep in _CASUAL_TA:
        text = rx.sub(f" {rep} ", text)
    return re.sub(r"\s+", " ", text).strip()


# English words whose collapsed spelling equals a Tanglish word: never "correct" these
ENGLISH_KEEP = {"see", "seen", "feel", "free", "good", "food", "book", "look", "all", "add", "off", "too", "less",
                "will", "well", "sell", "sells", "bill", "bills", "staff", "call", "calls", "tell", "need", "week",
                "keep", "pass", "class", "happy", "apple", "shopping", "dinner", "summer", "per", "pan", "pen",
                "man", "men", "can", "ten", "then", "thin", "than", "that", "this", "the", "and", "ena", "ana"}


def fix_spelling(text: str) -> str:
    """'shop adress send pannu' -> 'shop address send pannu'. Tamil / Tanglish words are left alone."""
    import difflib

    # two-word slips: "to day" -> "today", "online la" -> "online"
    text = re.sub(r"\bto\s+day\b", "today", text, flags=re.I)
    text = re.sub(r"\blist\s+(kammi|kaami|kami|kaamii?)\b(?=\W*$)", "list kaattu", text, flags=re.I)   # "show the list"
    text = re.sub(r"\bon\s*line\s+(la|le|il)\b", "online", text, flags=re.I)

    def rep(m):
        w = m.group(0)
        lw = w.lower()
        if lw in TYPOS:
            return TYPOS[lw]
        if lw in KEY_WORDS or lw in TANGLISH_WORDS:
            return w
        if re.fullmatch(r"in+[ae]?i*k+[iu]+", lw):     # innikuu, innikku, inikkuu ... = inniku (today)
            return "inniku"
        if len(lw) >= 3 and _norm(lw) in _CANON and lw not in ENGLISH_KEEP:
            return _CANON[_norm(lw)]                   # "sollluu" -> "sollu", "avngaa" -> "avanga"
        if len(lw) < 5 or _norm(lw) in _NORM_WORDS:      # never fuzzy-correct short words: "rice" is not "price"
            return w
        # fuzzy: "pendinggs" -> "pending", "salaryy" -> "salary" (stricter for short words)
        close = difflib.get_close_matches(lw, KEY_WORDS, n=1, cutoff=0.85 if len(lw) >= 6 else 0.88)
        return close[0] if close else w
    return re.sub(r"[A-Za-z]+", rep, text)


def gloss(text: str) -> str:
    """'enakku evlo reviews irukku?' -> 'enakku[I have / my] evlo[how many / how much] reviews irukku[are there]?'"""
    def rep(m):
        w = m.group(0)
        g = GLOSSARY.get(w.lower())
        return f"{w}[{g}]" if g else w
    return re.sub(r"[\w஀-௿]+", rep, text)


def instruction(lang: str) -> str:
    if lang == TA:
        return ("Write the reply ONLY in Tamil, using Tamil script (தமிழ்). Keep names of dishes, "
                "businesses and numbers as they are.")
    if lang == TANGLISH:
        return ("Write the reply ONLY in Tanglish: Tamil language written in English letters, as people "
                "type on WhatsApp. Example: 'Ungalukku 60 menu items irukku.' Do not use Tamil script.")
    return "Write the reply in English."


# --------------------------------------------------------------------------
# Hand-written fixed messages
# --------------------------------------------------------------------------
MSG = {
    # role-neutral fallbacks (each role has its own greeting_<role> / refusal_<role>, built further below)
    "greeting": {
        EN: "Good day. I am your business assistant. How may I assist you?",
        TA: "வணக்கம். நான் உங்கள் வணிக உதவியாளர். நான் எப்படி உதவலாம்?",
        TANGLISH: "Vanakkam. Naan unga business assistant. Enna help venum?",
    },
    "refusal": {
        EN: "I can only assist with matters related to your business. How may I help?",
        TA: "உங்கள் வணிகம் தொடர்பான விஷயங்களில் மட்டுமே உதவ முடியும். நான் எப்படி உதவலாம்?",
        TANGLISH: "Unga business related vishayangalukku mattum dhaan help panna mudiyum. Enna help venum?",
    },
    "no_access": {
        EN: "My apologies, I am unable to access your records at the moment. Please try again shortly.",
        TA: "மன்னிக்கவும், இப்போது உங்கள் பதிவுகளை அணுக முடியவில்லை. சிறிது நேரம் கழித்து முயற்சிக்கவும்.",
        TANGLISH: "Mannikkavum, ippo unga records ah access panna mudiyala. Konjam neram kazhichu try pannunga.",
    },
    "rephrase": {
        EN: "My apologies, I was unable to retrieve that information. Could you please rephrase the request?",
        TA: "மன்னிக்கவும், அந்தத் தகவலைப் பெற முடியவில்லை. தயவுசெய்து கேள்வியை வேறு விதமாகக் கேளுங்கள்.",
        TANGLISH: "Mannikkavum, antha information edukka mudiyala. Konjam vera maathiri kelunga.",
    },
    "no_previous": {
        EN: "There is no previous answer to repeat yet. Please ask your question.",
        TA: "மீண்டும் சொல்ல முந்தைய பதில் எதுவும் இல்லை. உங்கள் கேள்வியைக் கேளுங்கள்.",
        TANGLISH: "Thirumba solla previous answer edhuvum illa. Unga question ah kelunga.",
    },
    "read_only": {        # the other tabs: they only show data
        EN: "I can show your {topic} details, but I cannot change anything. To add, change or remove, please use the Ziddu app.",
        TA: "உங்கள் {topic} விவரங்களைக் காட்ட முடியும், ஆனால் எதையும் மாற்ற முடியாது. சேர்க்க, மாற்ற, நீக்க Ziddu ஆப்பைப் பயன்படுத்துங்கள்.",
        TANGLISH: "Naan unga {topic} details ah kaatta mudiyum, aana edhuvum maaththa mudiyaadhu. Add / change / remove panna Ziddu app ah use pannunga.",
    },
    "howto_hr": {
        EN: "To hire staff, post a job in the Ziddu app. When people apply, ask me \"applicants list\", \"shortlisted who\" or \"interview when\". "
            "Adding or removing staff is also done in the Ziddu app.",
        TA: "ஊழியர்களை பணியமர்த்த Ziddu ஆப்பில் வேலைப் பதிவு போடுங்கள். விண்ணப்பங்கள் வந்ததும் \"விண்ணப்பதாரர்கள் யார்\" என்று என்னிடம் கேளுங்கள். "
            "ஊழியர்களைச் சேர்ப்பதும் நீக்குவதும் Ziddu ஆப்பில்தான்.",
        TANGLISH: "Staff hire panna Ziddu app la oru job post podunga. Apply pannavanga vandha, enkitta \"applicants yaaru\", \"shortlisted yaaru\", "
                  "\"interview eppo\" nu kelunga. Staff add / remove um Ziddu app la dhaan.",
    },
    "hire_request": {
        EN: "I cannot hire people myself. To hire {n}, post a job in the Ziddu app. When people apply, ask me \"applicants list\" and I will show them.",
        TA: "நானே பணியமர்த்த முடியாது. {n} பணியமர்த்த Ziddu ஆப்பில் வேலைப் பதிவு போடுங்கள். விண்ணப்பங்கள் வந்ததும் \"விண்ணப்பதாரர்கள் யார்\" என்று கேளுங்கள்.",
        TANGLISH: "Naane hire panna mudiyaadhu. {n} hire panna Ziddu app la job post podunga. Apply pannavanga vandha, enkitta \"applicants yaaru\" nu kelunga, naan kaattuven.",
    },
    "layoff_request": {
        EN: "I cannot lay off or remove staff. Please do that in the Ziddu app. To see who resigned or was laid off, ask \"resign list\".",
        TA: "என்னால் ஊழியர்களை நீக்க முடியாது. அதை Ziddu ஆப்பில் செய்யுங்கள். ராஜினாமா / நீக்கம் பட்டியலுக்கு \"resign list\" என்று கேளுங்கள்.",
        TANGLISH: "Ennala staff ah layoff / remove panna mudiyaadhu. Adha Ziddu app la pannunga. Yaaru resign / layoff aanaanga nu paakka \"resign list\" nu kelunga.",
    },
    "only_menu_changes": {
        EN: "I can make changes only to your menu (add, edit or remove dishes). For offers, posts, staff, hiring or "
            "subscriptions, please use the Ziddu app. I can still show you information about them.",
        TA: "உங்கள் மெனுவில் மட்டுமே மாற்றங்கள் செய்ய முடியும் (உணவு சேர்க்க, மாற்ற, நீக்க). ஆஃபர்கள், போஸ்ட்கள், "
            "ஊழியர்கள், பணியமர்த்தல், சந்தா ஆகியவற்றுக்கு Ziddu ஆப்பைப் பயன்படுத்துங்கள். அவற்றின் விவரங்களைக் "
            "காட்ட முடியும்.",
        TANGLISH: "Naan unga menu la mattum dhaan changes panna mudiyum (dish add, edit, remove). Offers, posts, "
                  "staff, hiring, subscription ku Ziddu app ah use pannunga. Avanga details ah kaatta mudiyum.",
    },
    "thanks": {
        EN: "You're welcome! Anytime you need something about your business, I'm right here.",
        TA: "நன்றிங்க! உங்கள் வணிகம் பற்றி எப்போது என்ன வேண்டுமானாலும் கேளுங்கள், நான் இருக்கேன்.",
        TANGLISH: "Nandri nga! Unga business pathi eppo enna venumnaalum kelunga, naan irukken.",
    },
    "anything_else": {
        EN: "Sure! Is there anything else I can help you with?",
        TA: "சரிங்க! வேறு ஏதாவது உதவி வேண்டுமா?",
        TANGLISH: "Sari nga! Vera edhavathu help venuma?",
    },
    "bye": {
        EN: "Thank you! Have a great business day - see you soon!",
        TA: "நன்றிங்க! இன்றைய வியாபாரம் நல்லா போகட்டும் - மீண்டும் சந்திப்போம்!",
        TANGLISH: "Nandri nga! Inniku vyabaram nalla pogattum - apram paakalam!",
    },
    # ---- menu editing ----
    "need_vendor": {
        EN: "Menu changes are available only when you are logged in as a vendor.",
        TA: "மெனு மாற்றங்கள் வெண்டராக லாகின் செய்திருந்தால் மட்டுமே முடியும்.",
        TANGLISH: "Menu changes vendor ah login pannirundha mattum dhaan panna mudiyum.",
    },
    "ask_name": {
        EN: "Which dish would you like to add? Please tell me the name.",
        TA: "என்ன உணவு சேர்க்க வேண்டும்? பெயர் சொல்லுங்கள்.",
        TANGLISH: "Enna dish add pannanum? Peyar sollunga.",
    },
    "ask_price": {
        EN: "What is the price of {name} (in rupees)?",
        TA: "{name} விலை என்ன (ரூபாயில்)?",
        TANGLISH: "{name} oda vilai evlo (rupees la)?",
    },
    "ask_category": {
        EN: "Which category should {name} go in? Your categories: {cats}. You may also give a new category name.",
        TA: "{name} எந்த வகையில் (category) சேர்க்க வேண்டும்? உங்கள் வகைகள்: {cats}. புதிய வகையின் பெயரையும் சொல்லலாம்.",
        TANGLISH: "{name} ah entha category la add pannanum? Unga categories: {cats}. Puthu category peyar kooda "
                  "sollalam.",
    },
    "ask_which_item": {
        EN: "Which dish would you like to {verb}?",
        TA: "எந்த உணவை {verb} வேண்டும்?",
        TANGLISH: "Entha dish ah {verb} pannanum?",
    },
    "ask_change": {
        EN: "What would you like to change for {name}? For example the price, name, description, category or "
            "availability.",
        TA: "{name}-இல் என்ன மாற்ற வேண்டும்? உதாரணமாக விலை, பெயர், விவரம், வகை அல்லது கிடைக்கும் நிலை.",
        TANGLISH: "{name} la enna maathanum? Udharanama price, peyar, description, category illa availability.",
    },
    "ask_new_price": {
        EN: "What should the new price be for {name}?",
        TA: "{name}-க்கு புதிய விலை என்ன வைக்க வேண்டும்?",
        TANGLISH: "{name}-ku pudhu price evlo vaikkanum?",
    },
    "ask_new_name": {
        EN: "What should the new name be for {name}?",
        TA: "{name}-க்கு புதிய பெயர் என்ன?",
        TANGLISH: "{name}-ku pudhu peyar enna vaikkanum?",
    },
    "ask_new_category": {
        EN: "Which category should {name} move to? ({cats})",
        TA: "{name} எந்த வகைக்கு மாற வேண்டும்? ({cats})",
        TANGLISH: "{name} ah entha category ku maathanum? ({cats})",
    },
    "ask_new_description": {
        EN: "What should the new description be for {name}?",
        TA: "{name}-க்கு புதிய விவரம் என்ன?",
        TANGLISH: "{name}-ku pudhu description enna podanum?",
    },
    "ask_new_available": {
        EN: "Should {name} be available or out of stock?",
        TA: "{name} கிடைக்குமா அல்லது கிடைக்காதா?",
        TANGLISH: "{name} available ah illa out of stock ah?",
    },
    "not_found": {
        EN: "I could not find a dish named '{name}' in your menu.{similar}",
        TA: "உங்கள் மெனுவில் '{name}' என்ற உணவு இல்லை.{similar}",
        TANGLISH: "Unga menu la '{name}' nu oru dish illa.{similar}",
    },
    "similar": {
        EN: " Did you mean: {items}?",
        TA: " நீங்கள் குறிப்பிட்டது இவற்றில் ஒன்றா: {items}?",
        TANGLISH: " Ithula ethavathu ah: {items}?",
    },
    "pick": {
        EN: "I found several matching dishes. Please reply with the number:\n{items}",
        TA: "பல உணவுகள் பொருந்துகின்றன. எண்ணைச் சொல்லுங்கள்:\n{items}",
        TANGLISH: "Niraiya dishes match aagudhu. Number ah sollunga:\n{items}",
    },
    "bad_price": {
        EN: "Please give a valid price in rupees, for example 120.",
        TA: "சரியான விலையை ரூபாயில் சொல்லுங்கள், உதாரணமாக 120.",
        TANGLISH: "Correct ah price ah rupees la sollunga, udharanama 120.",
    },
    "confirm_add": {
        EN: "Please confirm: add '{name}' at Rs.{price} in the category '{category}'{newcat}{extra}. Shall I proceed? (Yes / No)",
        TA: "உறுதிப்படுத்தவும்: '{name}' உணவை ரூ.{price} விலையில் '{category}' வகையில் சேர்க்கவா{newcat}{extra}? (ஆம் / இல்லை)",
        TANGLISH: "Confirm pannunga: '{name}' ah Rs.{price} ku '{category}' category la add pannava{newcat}{extra}? (Yes / No)",
    },
    "newcat": {
        EN: " (a new category will be created)",
        TA: " (புதிய வகை உருவாக்கப்படும்)",
        TANGLISH: " (puthu category create aagum)",
    },
    "confirm_edit": {
        EN: "Please confirm the change to '{name}': {changes}. Shall I proceed? (Yes / No)",
        TA: "'{name}' மாற்றத்தை உறுதிப்படுத்தவும்: {changes}. தொடரவா? (ஆம் / இல்லை)",
        TANGLISH: "'{name}' change ah confirm pannunga: {changes}. Pannava? (Yes / No)",
    },
    "confirm_remove": {
        EN: "Please confirm: remove '{name}' (Rs.{price}) from your menu permanently. Shall I proceed? (Yes / No)",
        TA: "உறுதிப்படுத்தவும்: '{name}' (ரூ.{price}) உணவை மெனுவிலிருந்து நிரந்தரமாக நீக்கவா? (ஆம் / இல்லை)",
        TANGLISH: "Confirm pannunga: '{name}' (Rs.{price}) ah menu la irundhu permanent ah remove pannava? (Yes / No)",
    },
    "done_add": {
        EN: "Done. '{name}' has been added to your menu at Rs.{price}.",
        TA: "முடிந்தது. '{name}' ரூ.{price} விலையில் உங்கள் மெனுவில் சேர்க்கப்பட்டது.",
        TANGLISH: "Mudinjathu. '{name}' Rs.{price} ku unga menu la add aagiduchu.",
    },
    "done_edit": {
        EN: "Done. '{name}' has been updated: {changes}.",
        TA: "முடிந்தது. '{name}' புதுப்பிக்கப்பட்டது: {changes}.",
        TANGLISH: "Mudinjathu. '{name}' update aagiduchu: {changes}.",
    },
    "done_remove": {
        EN: "Done. '{name}' has been removed from your menu.",
        TA: "முடிந்தது. '{name}' உங்கள் மெனுவிலிருந்து நீக்கப்பட்டது.",
        TANGLISH: "Mudinjathu. '{name}' unga menu la irundhu remove aagiduchu.",
    },
    "cancelled": {
        EN: "Understood. No changes have been made.",
        TA: "சரி. எந்த மாற்றமும் செய்யப்படவில்லை.",
        TANGLISH: "Sari. Entha change um pannala.",
    },
    "yes_no": {
        EN: "Please reply Yes to confirm or No to cancel.",
        TA: "உறுதிப்படுத்த 'ஆம்' அல்லது ரத்து செய்ய 'இல்லை' என்று சொல்லுங்கள்.",
        TANGLISH: "Confirm panna 'Yes', cancel panna 'No' nu sollunga.",
    },
    "write_failed": {
        EN: "My apologies, the change could not be saved. No changes have been made.",
        TA: "மன்னிக்கவும், மாற்றத்தைச் சேமிக்க முடியவில்லை. எந்த மாற்றமும் செய்யப்படவில்லை.",
        TANGLISH: "Mannikkavum, change ah save panna mudiyala. Entha change um aagala.",
    },
    "nothing_to_change": {
        EN: "I did not catch what to change. Please tell me the new price, name, description, category or availability.",
        TA: "என்ன மாற்ற வேண்டும் என்று புரியவில்லை. புதிய விலை, பெயர், விவரம், வகை அல்லது கிடைக்கும் நிலையைச் சொல்லுங்கள்.",
        TANGLISH: "Enna maathanum nu puriyala. Puthu price, peyar, description, category illa availability sollunga.",
    },
}

VERBS = {"edit": {EN: "edit", TA: "மாற்ற", TANGLISH: "edit"},
         "remove": {EN: "remove", TA: "நீக்க", TANGLISH: "remove"}}

FIELD_LABELS = {
    "price": {EN: "price Rs.{old} -> Rs.{new}", TA: "விலை ரூ.{old} -> ரூ.{new}", TANGLISH: "price Rs.{old} -> Rs.{new}"},
    "product_name": {EN: "name '{old}' -> '{new}'", TA: "பெயர் '{old}' -> '{new}'", TANGLISH: "peyar '{old}' -> '{new}'"},
    "description": {EN: "description -> '{new}'", TA: "விவரம் -> '{new}'", TANGLISH: "description -> '{new}'"},
    "category": {EN: "category '{old}' -> '{new}'", TA: "வகை '{old}' -> '{new}'", TANGLISH: "category '{old}' -> '{new}'"},
    "is_available": {EN: "availability -> {new}", TA: "கிடைக்கும் நிலை -> {new}", TANGLISH: "availability -> {new}"},
    "is_bestseller": {EN: "bestseller -> {new}", TA: "பெஸ்ட்செல்லர் -> {new}", TANGLISH: "bestseller -> {new}"},
}
YES_NO_WORD = {True: {EN: "Yes", TA: "ஆம்", TANGLISH: "Yes"}, False: {EN: "No", TA: "இல்லை", TANGLISH: "No"}}
AVAIL_WORD = {True: {EN: "available", TA: "கிடைக்கும்", TANGLISH: "available"},
              False: {EN: "not available", TA: "கிடைக்காது", TANGLISH: "not available"}}

# Note: \b does not work after Tamil letters ending in a vowel sign (ம், லை), so Tamil words are matched
# with an explicit "end of word" lookahead instead.
_END = r"(?=$|[\s.,!?;:])"
# spoken forms too: "நோ வேணா", "வேணாம் சொன்னேன்", "ஓகே பண்ணு", "okey", "panniru", "podu"
YES_RE = re.compile(r"^\s*(?:(?:yes|y|yeah|yep|yup|ok|okay|okey|okk?|k|confirm|sure|proceed|go ahead|do it|sari|seri|seri|"
                    r"aama|aamaa|aamam|aam|pannu|pannunga|panniru|panniduu?|pannidu|podu|podunga|pottudu|create\s+pannu|"
                    r"kandippa|done|correct)\b|"
                    r"(?:ஆம்|சரி|ஆமா|செய்|செய்யவும்|சேர்|ஓகே|ஓக்கே|எஸ்|யெஸ்|பண்ணு|பண்ணுங்க|பண்ணிடு|பண்ணிரு|போடு|போடுங்க|"
                    r"கண்டிப்பா|ஓகே\s*பண்ணு)[஀-௿]*" + _END + ")", re.I)
NO_RE = re.compile(r"^\s*(?:(?:no|n|nope|nah|cancel|stop|don'?t|illa|illai|ila|vendam|venam|vendaam|vendaa|venaa|"
                   r"venaam|vena|later|apram\s+paakalaam|apparam\s+paakalaam|no\s+thanks?|not\s+now)\b|"
                   r"(?:வேண்டாம்|இல்லை|இல்ல|ரத்து|நோ|வேணா|வேணாம்|வேண்டா|கேன்சல்|ஸ்டாப்|அப்புறம்\s*பாக்கலாம்)[஀-௿]*" + _END + ")",
                   re.I)   # இல்லைங்க, ஆமாங்க


import threading

_last = threading.local()   # the fixed message most recently produced on this request thread


# ---------------- the 5 manager roles ----------------
ROLE_NAMES = {
    "secretary": {EN: "Personal Secretary", TA: "பர்சனல் செகரட்டரி", TANGLISH: "Personal Secretary"},
    "hr": {EN: "HR Manager", TA: "HR மேனேஜர்", TANGLISH: "HR Manager"},
    "admin": {EN: "Admin Manager", TA: "அட்மின் மேனேஜர்", TANGLISH: "Admin Manager"},
    "marketing": {EN: "Marketing Manager", TA: "மார்க்கெட்டிங் மேனேஜர்", TANGLISH: "Marketing Manager"},
    "accounting": {EN: "Accounts Manager", TA: "அக்கவுண்ட்ஸ் மேனேஜர்", TANGLISH: "Accounts Manager"},
}
ROLE_TOPICS = {
    "secretary": {EN: "daily summary, shop details, menu, HR, marketing, accounts and admin",
                  TA: "டெய்லி சம்மரி, கடை டீடெயில்ஸ், மெனு, HR, மார்க்கெட்டிங், அக்கவுண்ட்ஸ், அட்மின்",
                  TANGLISH: "daily summary, kadai details, menu, HR, marketing, accounts, admin"},
    "hr": {EN: "job posts, recruitment, staff details, attendance and leave",
           TA: "ஜாப் போஸ்ட், ஆள் எடுக்குறது, ஸ்டாஃப் டீடெயில்ஸ், அட்டென்டன்ஸ், லீவ்",
           TANGLISH: "job posts, recruitment, staff details, attendance, leave"},
    "admin": {EN: "menu updates, store details, verification, plans and customer feedback",
              TA: "மெனு மாத்துறது, கடை டீடெயில்ஸ், வெரிஃபிகேஷன், பிளான், கஸ்டமர் ரிவ்யூஸ்",
              TANGLISH: "menu updates, store details, verification, plans, customer feedback"},
    "marketing": {EN: "AI posters, AI videos, offers, campaign analytics and sales",
                  TA: "AI போஸ்டர், AI வீடியோ, ஆஃபர், போஸ்ட் ரிசல்ட், சேல்ஸ்",
                  TANGLISH: "AI poster, AI video, offers, campaign analytics, sales"},
    "accounting": {EN: "billing, dine-in walk-ins, orders, pending payments and salaries",
                   TA: "பில், வாக்-இன், ஆர்டர்ஸ், பெண்டிங் பணம், சம்பளம்",
                   TANGLISH: "billing, dine-in walk-ins, orders, pending bills, salaries"},
}
TAB_NAMES = {"secretary": "Personal Secretary", "hr": "HR Manager", "admin": "Admin Manager",
             "marketing": "Marketing Manager", "accounting": "Accounts Manager"}     # labels on the test page tabs
MSG["wrong_role"] = {
    EN: "That is handled by the {there}; I'm assigning it to them now.",
    TA: "அது {there} பாக்குற வேலை பாஸ், அவங்ககிட்ட அனுப்பிடுறேன்!",
    TANGLISH: "Idhu {there}-oda task; naan avangalukku assign panren.",
}
for _role in ROLE_NAMES:
    MSG[f"greeting_{_role}"] = {
        EN: f"Hello! I'm your {ROLE_NAMES[_role][EN]}. How can I help you today?",
        TA: f"வணக்கம் பாஸ்! நான் உங்க {ROLE_NAMES[_role][TA]}. என்ன வேணும் சொல்லுங்க?",
        TANGLISH: f"Vanakkam! Naan unga {ROLE_NAMES[_role][TANGLISH]}. Enna help venum sollunga?",
    }
# the HR Manager talks like the app's warm spoken-Tamil voice assistant
HR_GREETING = {
    EN: "Hello sir! I'm your Ziddu HR Manager. Hiring and staff attendance are all with me. How is the team doing?",
    TA: "வணக்கம் பாஸ்! நான் உங்க ஜிட்டு HR மேனேஜர். ஆள் எடுக்குறது, ஸ்டாஃப் அட்டென்டன்ஸ் எல்லாம் என்கிட்ட. டீம் எப்படி இருக்கு?",
    TANGLISH: "Vanakkam boss! Naan unga Ziddu HR Manager. Aal edukkuradhu, staff attendance ellaam en kitta. Team eppadi irukku?",
}
MSG["greeting_hr"] = dict(HR_GREETING)
MSG["that_all"] = {
    EN: "Yes, that's everything I have on that. Anything else you'd like to know?",
    TA: "ஆமா பாஸ், அவ்ளோ தான். வேற ஏதாவது வேணுமா?",
    TANGLISH: "Aamaa nga, avlo dhaan. Vera edhavathu venuma?",
}
MSG["that_all_n"] = {
    EN: "Yes, that's all of them - {n} in total. Anything else you'd like to know?",
    TA: "ஆமா பாஸ், மொத்தம் {n} தான். வேற ஏதாவது வேணுமா?",
    TANGLISH: "Aamaa nga, motham {n} dhaan. Vera edhavathu venuma?",
}


ROLE_EXAMPLES = {   # two sample questions per role, used in refusals and clarifications
    "secretary": {EN: "\"daily summary\", \"inniku enna nadandhuchu?\"", TA: "\"இன்னைக்கு என்ன நடந்துச்சு?\", \"டெய்லி சம்மரி சொல்லு\"",
                  TANGLISH: "\"inniku enna nadandhuchu?\", \"daily summary sollu\""},
    "hr": {EN: "\"how many staff\", \"who is absent today\"", TA: "\"ஸ்டாஃப் எத்தனை பேர்\", \"இன்னைக்கு யாரு வரல\"",
           TANGLISH: "\"staff evlo peru\", \"inniku yaaru varala\""},
    "admin": {EN: "\"shop address\", \"inniku enna feedback vandhuchu?\"",
              TA: "\"கடை அட்ரஸ் சொல்லு\", \"இன்னைக்கு என்ன ஃபீட்பேக் வந்துச்சு?\"",
              TANGLISH: "\"shop address sollu\", \"inniku enna feedback vandhuchu?\""},
    "marketing": {EN: "\"today's sales\", \"Chicken Biryani ku 20% offer poster podu\"",
                  TA: "\"இன்னைக்கு சேல்ஸ் எவ்ளோ\", \"பிரியாணிக்கு 20% ஆஃபர் போஸ்டர் போடு\"",
                  TANGLISH: "\"inniku sales evlo\", \"Chicken Biryani ku 20% offer poster podu\""},
    "accounting": {EN: "\"pending bills\", \"ethana peru order pottirukkaanga?\"",
                   TA: "\"பெண்டிங் பில் எவ்ளோ\", \"எத்தனை பேர் ஆர்டர் போட்டிருக்காங்க?\"",
                   TANGLISH: "\"pending bills evlo\", \"ethana peru order pottirukkaanga?\""},
}
for _role in ROLE_NAMES:
    MSG[f"refusal_{_role}"] = {
        EN: f"Apologies, I can only help with {ROLE_TOPICS[_role][EN]} as your {ROLE_NAMES[_role][EN]}. "
            f"For example, you can ask {ROLE_EXAMPLES[_role][EN]}.",
        TA: f"சாரி பாஸ், நான் உங்க {ROLE_NAMES[_role][TA]}, {ROLE_TOPICS[_role][TA]} இதெல்லாம் தான் பாப்பேன். "
            f"இப்படி கேளுங்க: {ROLE_EXAMPLES[_role][TA]}.",
        TANGLISH: f"Sorry boss, naan unga {ROLE_NAMES[_role][TANGLISH]}, {ROLE_TOPICS[_role][TANGLISH]} idhellaam "
                  f"dhaan paappen. Ippadi kelunga: {ROLE_EXAMPLES[_role][TANGLISH]}.",
    }
    MSG[f"clarify_{_role}"] = {
        EN: f"Sorry, I didn't quite get that one. Could you ask it another way? "
            f"For example: {ROLE_EXAMPLES[_role][EN]}.",
        TA: f"அது சரியா புரியல பாஸ், கொஞ்சம் தெளிவா சொல்றீங்களா? "
            f"இப்படி கேக்கலாம்: {ROLE_EXAMPLES[_role][TA]}.",
        TANGLISH: f"Adhu sariya puriyala boss, konjam thelivaa solreengala? "
                  f"Udharanam: {ROLE_EXAMPLES[_role][TANGLISH]}.",
    }
    MSG[f"what_else_{_role}"] = {
        EN: f"Sure, there's plenty more! As your {ROLE_NAMES[_role][EN]} I can tell you about "
            f"{ROLE_TOPICS[_role][EN]}. Try {ROLE_EXAMPLES[_role][EN]}.",
        TA: f"இன்னும் நிறைய இருக்கு பாஸ்! {ROLE_TOPICS[_role][TA]} பத்தி கேளுங்க. இப்படி: {ROLE_EXAMPLES[_role][TA]}.",
        TANGLISH: f"Innum neraya kekkalam nga! {ROLE_TOPICS[_role][TANGLISH]} pathi kelunga. "
                  f"Udharanam: {ROLE_EXAMPLES[_role][TANGLISH]}.",
    }


# an app that still sends an old role name ("sales") gets the same refusal as the role it now means
import config as _C
for _old, _new in _C.ROLE_ALIASES.items():
    if f"refusal_{_new}" in MSG:
        MSG.setdefault(f"refusal_{_old}", MSG[f"refusal_{_new}"])
_READ_ONLY_WHERE = {    # where the change IS made, so the vendor is never left with only a "no"
    "accounting": {EN: " Salary is changed in the Ziddu app -> Staff -> Salary.",
                   TA: " சம்பளத்தை Ziddu ஆப் -> Staff -> Salary-ல மாத்தலாம்.",
                   TANGLISH: " Salary-a Ziddu app -> Staff -> Salary la maathalaam."},
    "marketing": {EN: " To change or remove a dish, ask the Admin Manager tab.",
                  TA: " டிஷ் மாத்த / நீக்க Admin Manager tab-ல சொல்லுங்க.",
                  TANGLISH: " Dish maatha / remove panna Admin Manager tab la sollunga."},
    "admin": {EN: " Plans and profile are changed in the Ziddu app -> Profile.",
              TA: " Plan, profile-ஐ Ziddu ஆப் -> Profile-ல மாத்தலாம்.",
              TANGLISH: " Plan, profile-a Ziddu app -> Profile la maathalaam."},
}


def read_only(role: str, lang: str) -> str:
    return msg("read_only", lang, topic=ROLE_TOPICS[role][lang]) + _READ_ONLY_WHERE.get(role, {}).get(lang, "")


ROLE_NAMES["sales"] = ROLE_NAMES["marketing"]


MSG["handoff"] = {
    EN: "That is handled by the {there}. I'm passing your question to them now.",
    TA: "அது {there} பாக்குற வேலை பாஸ், உங்க கேள்வியை அவங்ககிட்ட அனுப்பிடுறேன்!",
    TANGLISH: "Idhu {there} kitta dhaan irukku. Unga kelviya avanga kitta anuppuren.",
}
_HANDOFF = threading.local()                       # the last "ask the X tab" reply made in this thread


def take_switch() -> tuple[str, str] | None:
    """(reply text, target role) of the last wrong-role reply in this thread, and forget it."""
    v = getattr(_HANDOFF, "value", None)
    _HANDOFF.value = None
    return v


def wrong_role(here: str, there: str, lang: str) -> str:
    topic = ROLE_TOPICS[there][lang]
    if lang == EN:
        topic = topic[0].upper() + topic[1:]
    text = msg("wrong_role", lang, here=ROLE_NAMES[here][lang], there=ROLE_NAMES[there][lang], topic=topic)
    _HANDOFF.value = (text, there)
    return text


def msg(key: str, lang: str, **kw) -> str:
    _last.value = (key, kw)
    return MSG[key][lang].format(**kw)


def reset_last() -> None:
    _last.value = None


def last_fixed():
    """-> (key, kwargs) if the reply just produced was a hand-written message, else None."""
    return getattr(_last, "value", None)

# ---- "nee enna pannuva?" / "naa unkitta ennalam kekalam?": ONE warm spoken answer per tab (TTS ready, no symbols) ----
CAN_DO_RE = re.compile(
    r"\b(?:nee|ne|nii|neenga|you)\s+(?:\w+\s+){0,2}(?:enna|ena|what)\s+(?:pannuva\w*|panuva\w*|seyva\w*|can\s+you\s+do|do\s+you\s+do)\b|"
    # "ennalam pannuva da", "nee ennalm pannuvaa enkagaa", "nee enkagaa ennlam pannuvaa", "enna pannuva": with or
    # without nee / enakkaga / da, any spelling of "what all" + "you will do"
    r"\b(?:enna|ena|yenna|ennalam|ennalaam|ennalm|ennlam|enlam|ennellam|ennelam|enna\s*(?:ellam|lam|elam))\s+"
    r"(?:(?:enakk?aa?g?a+|enkagaa?|enkaga|enakku|ennakku|da|dei|boss)\s+)?(?:pannuva\w*|panuva\w*|pannuvee?nga\w*|seyva\w*)\b|"
    r"\b(?:enna|ena|ennalam|ennalaam|ennellam|enna\s*(?:ellam|lam|elam))\s+(?:\w+\s+){0,2}help\s+(?:pannuva\w*|panuva\w*|pannuvee?nga\w*|panna\s+mudiyum)\b|"
    r"\bhow\s+can\s+you\s+help\b|"
    r"\bwhat\s+(?:can|do)\s+you\s+do\b|\bwhat\s+can\s+i\s+ask\b|"
    r"\b(?:enna\s*(?:ellam|lam|elam)|ennalam|ennellam|ennaellam)\s+(?:\w+\s+){0,2}(?:kek\w*|kekk\w*|kaek\w*)\b|"
    r"\b(?:unkitta|ungakitta|unga\s+kitta|un\s+kitta)\s+(?:\w+\s+)?(?:enna\s*(?:ellam|lam)|ennalam|ennellam)\b|"
    r"(?:நீ\s*(?:\S+\s+){0,2})?(?:என்ன|என்னெல்லாம்|என்னவெல்லாம்|என்ன\s*எல்லாம்)\s*(?:எனக்காக\s*)?பண்ணுவ\S*|நீங்க\s*என்ன\s*பண்ணுவீங்க\S*|"
    r"(?:என்னெல்லாம்|என்னவெல்லாம்|என்ன\s*எல்லாம்)\s*கேட்க\S*", re.I)
CAN_DO = {
    "secretary": {
        TA: "நான் இதெல்லாம் பண்ணுவேன் பாஸ் — உங்க கடையோட எல்லா விஷயமும் நான் பாப்பேன். இன்னைக்கு சேல்ஸ், பெண்டிங் பில், ஸ்டாஃப் வந்தாங்களா, மெனு, ஆஃபர், போஸ்டர், வீடியோ எல்லாம் கேளுங்க. எது வேணும்னாலும் சொல்லுங்க, உடனே பாத்து சொல்றேன்!",
        TANGLISH: "Naan idhellaam pannuven boss — unga kadaiyoda ella vishayamum naan paappen. Inniku sales, pending bill, staff vandhaangala, menu, offer, poster, video ellaam kelunga. Edhu venumnaalum sollunga, udane paathu solren!",
        EN: "Here's what I do, boss — I look after your whole shop. Ask me about today's sales, pending bills, staff attendance, the menu, offers, posters and videos. Just say what you need and I'll check it right away!"},
    "hr": {
        TA: "நான் இதெல்லாம் பண்ணுவேன் பாஸ் — வேலைக்கு ஆள் எடுக்க ஜாப் போஸ்ட் போடுவேன், அப்ளை பண்ணவங்க ரெஸ்யூம் பாப்பேன், ஷார்ட்லிஸ்ட் ஆனவங்களுக்கு ட்ரையல் கால் பண்ணுவேன், ஸ்டாஃப் அட்டென்டன்ஸ், லீவ் எல்லாம் பாத்துக்குவேன். என்ன வேணும் சொல்லுங்க!",
        TANGLISH: "Naan idhellaam pannuven boss — velaikku aal edukka job post poduven, apply pannavanga resume paappen, shortlist aanavangalukku trial call pannuven, staff attendance, leave ellaam paathukkuven. Enna venum sollunga!",
        EN: "Here's what I do, boss — I put up job posts, check applicants' resumes, set up trial calls for shortlisted people, and look after staff attendance and leave. Tell me what you need!"},
    "admin": {
        TA: "நான் இதெல்லாம் பண்ணுவேன் பாஸ் — மெனு அப்டேட், கடை அட்ரஸ், டைமிங், வெரிஃபிகேஷன், பிளான், கஸ்டமர் ரிவ்யூஸ் எல்லாம் நான் பாத்துக்குவேன். என்ன மாத்தணும் சொல்லுங்க!",
        TANGLISH: "Naan idhellaam pannuven boss — menu update, kadai address, timing, verification, plan, customer reviews ellaam naan paathukkuven. Enna maathanum sollunga!",
        EN: "Here's what I do, boss — menu updates, your shop address and timings, verification, your plan and customer reviews. Tell me what to change!"},
    "marketing": {
        TA: "நான் இதெல்லாம் பண்ணுவேன் பாஸ் — ஆஃபர் போஸ்டர், ஆஃபர் வீடியோ, ஆப் ஆஃபர் போடுவேன், சேல்ஸ் எப்படி போகுது, எந்த டிஷ் நல்லா விக்குது, போஸ்ட் ஷேர் எல்லாம் சொல்லுவேன். எந்த டிஷ்க்கு ஆஃபர் போடலாம் சொல்லுங்க!",
        TANGLISH: "Naan idhellaam pannuven boss — offer poster, offer video, app offer poduven, sales eppadi pogudhu, endha dish nalla vikkudhu, post share ellaam solluven. Endha dish ku offer podalaam sollunga!",
        EN: "Here's what I do, boss — offer posters, offer videos and app offers, plus how sales are going, which dishes sell best and how your posts are shared. Tell me which dish to promote!"},
    "accounting": {
        TA: "நான் இதெல்லாம் பண்ணுவேன் பாஸ் — பில், பெண்டிங் பணம், கேஷ், UPI, ஆர்டர்ஸ், வாக்-இன், ஸ்டாஃப் சம்பளம் எல்லாம் கணக்கு பாத்து சொல்லுவேன். என்ன பாக்கணும் சொல்லுங்க!",
        TANGLISH: "Naan idhellaam pannuven boss — bill, pending panam, cash, UPI, orders, walk-in, staff salary ellaam kanakku paathu solluven. Enna paakkanum sollunga!",
        EN: "Here's what I do, boss — bills, pending money, cash and UPI, orders, walk-ins and staff salaries. Tell me what to check!"},
}
CAN_DO["sales"] = CAN_DO["marketing"]


# ---- spoken, colleague-style Tamil (TTS ready): replaces the bookish written forms above ----
_SPOKEN_TA = {
    "greeting": "வணக்கம் பாஸ்! நான் உங்க பிசினஸ் அசிஸ்டன்ட். என்ன வேணும் சொல்லுங்க?",
    "refusal": "சாரி பாஸ், உங்க கடை விஷயம் மட்டும் தான் நான் பாப்பேன். என்ன வேணும் சொல்லுங்க?",
    "no_access": "சாரி பாஸ், இப்போ உங்க டேட்டா எடுக்க முடியல. கொஞ்ச நேரம் கழிச்சு கேளுங்க.",
    "rephrase": "அது சரியா புரியல பாஸ், கொஞ்சம் தெளிவா சொல்றீங்களா?",
    "no_previous": "திரும்ப சொல்ல இன்னும் எதுவும் பேசல பாஸ். என்ன வேணும் கேளுங்க.",
    "read_only": "உங்க {topic} டீடெயில்ஸ் காட்ட முடியும் பாஸ், ஆனா இங்க மாத்த முடியாது. சேர்க்க, மாத்த, நீக்க Ziddu ஆப் யூஸ் பண்ணுங்க.",
    "thanks": "தேங்க்ஸ் பாஸ்! எப்போ என்ன வேணும்னாலும் கேளுங்க, நான் இருக்கேன்.",
    "anything_else": "சரி பாஸ்! வேற ஏதாவது வேணுமா?",
    "bye": "தேங்க்ஸ் பாஸ்! இன்னைக்கு வியாபாரம் சூப்பரா போகட்டும், அப்புறம் பேசலாம்!",
    "need_vendor": "மெனு மாத்த வெண்டரா லாகின் பண்ணிருக்கணும் பாஸ்.",
    "ask_name": "என்ன டிஷ் சேர்க்கணும் பாஸ்? பேர் சொல்லுங்க.",
    "ask_price": "{name} விலை எவ்ளோ பாஸ் (ரூபாய்ல)?",
    "ask_category": "{name} எந்த கேட்டகரில சேர்க்கணும் பாஸ்? உங்க கேட்டகரி: {cats}. புது கேட்டகரி பேரும் சொல்லலாம்.",
    "ask_which_item": "எந்த டிஷ் {verb} பாஸ்?",
    "ask_change": "{name}-ல என்ன மாத்தணும் பாஸ்? விலை, பேர், டிஸ்க்ரிப்ஷன், கேட்டகரி, இல்ல ஸ்டாக் இருக்கா இல்லையா?",
    "ask_new_price": "{name}-க்கு புது விலை எவ்ளோ வைக்கலாம் பாஸ்?",
    "ask_new_name": "{name}-க்கு புது பேர் என்ன பாஸ்?",
    "ask_new_category": "{name} எந்த கேட்டகரிக்கு மாத்தணும் பாஸ்? ({cats})",
    "ask_new_description": "{name}-க்கு புது டிஸ்க்ரிப்ஷன் என்ன பாஸ்?",
    "ask_new_available": "{name} ஸ்டாக் இருக்கா, இல்லையா பாஸ்?",
    "not_found": "உங்க மெனுல '{name}' இல்ல பாஸ்.{similar}",
    "similar": " இதுல ஏதாவதா: {items}?",
    "pick": "நிறைய டிஷ் மேட்ச் ஆகுது பாஸ். நம்பர் சொல்லுங்க:\n{items}",
    "bad_price": "சரியான விலை ரூபாய்ல சொல்லுங்க பாஸ், உதாரணமா 120.",
    "confirm_add": "'{name}'-ஐ {price} ரூபாய்க்கு '{category}' கேட்டகரில சேர்க்கவா பாஸ்{newcat}{extra}? (ஆமா / வேண்டாம்)",
    "newcat": " (புது கேட்டகரி உருவாகும்)",
    "confirm_edit": "'{name}'-ல இப்படி மாத்தவா பாஸ்: {changes}? (ஆமா / வேண்டாம்)",
    "confirm_remove": "'{name}' ({price} ரூபாய்) மெனுல இருந்து முழுசா எடுத்துடவா பாஸ்? (ஆமா / வேண்டாம்)",
    "done_add": "சூப்பர் பாஸ், பண்ணிட்டேன்! '{name}' {price} ரூபாய்க்கு மெனுல சேர்ந்துடுச்சு.",
    "done_edit": "சூப்பர் பாஸ், பண்ணிட்டேன்! '{name}' மாத்தியாச்சு: {changes}.",
    "done_remove": "சூப்பர் பாஸ், பண்ணிட்டேன்! '{name}' மெனுல இருந்து எடுத்தாச்சு.",
    "cancelled": "சரி பாஸ், எதுவும் மாத்தல.",
    "yes_no": "பண்ணணும்னா 'ஆமா', வேண்டாம்னா 'வேண்டாம்' னு சொல்லுங்க பாஸ்.",
    "write_failed": "சாரி பாஸ், சேவ் பண்ண முடியல. எதுவும் மாறல.",
    "nothing_to_change": "என்ன மாத்தணும்னு புரியல பாஸ். புது விலை, பேர், டிஸ்க்ரிப்ஷன், கேட்டகரி, இல்ல ஸ்டாக் சொல்லுங்க.",
}
for _k, _v in _SPOKEN_TA.items():
    if _k in MSG:
        MSG[_k][TA] = _v
_SPOKEN_TG = {
    "rephrase": "Adhu sariya puriyala boss, konjam thelivaa solreengala?",
    "no_access": "Sorry boss, ippo unga data edukka mudiyala. Konja neram kazhichu kelunga.",
    "cancelled": "Sari boss, edhuvum maathala.",
    "write_failed": "Sorry boss, save panna mudiyala. Edhuvum maaralai.",
}
for _k, _v in _SPOKEN_TG.items():
    if _k in MSG:
        MSG[_k][TANGLISH] = _v


# ---- every Tamil answer goes out in spoken form: bookish written endings -> how a colleague says them ----
_SPOKEN_WORDS = [
    (r"கீழே\s*கொடுக்கப்பட்டுள்ளது", "கீழ இருக்கு"), (r"கொடுக்கப்பட்டுள்ளது", "இருக்கு"),
    (r"தற்போது\s*எந்த\s*பதிவும்\s*இல்லை\.?", "இன்னைக்கு இன்னும் எதுவும் ஆகல பாஸ்!"),
    (r"நிறைவேற்றப்பட்டது", "சூப்பர் பாஸ், பண்ணிட்டேன்!"),
    (r"மன்னிக்கவும்,\s*எனக்கு\s*சரியாகப்\s*புரியவில்லை\.?", "அது சரியா புரியல பாஸ், கொஞ்சம் தெளிவா சொல்றீங்களா?"),
    (r"மன்னிக்கவும்,\s*", "சாரி பாஸ், "), (r"மன்னிக்கவும்", "சாரி பாஸ்"), (r"தயவுசெய்து\s*", ""),
    (r"செய்யப்பட்டது", "பண்ணியாச்சு"), (r"செய்யப்படவில்லை", "பண்ணல"), (r"மாற்றப்படவில்லை", "மாத்தல"),
    (r"முடியவில்லை", "முடியல"), (r"புரியவில்லை", "புரியல"), (r"தெரியவில்லை", "தெரியல"), (r"வரவில்லை", "வரல"),
    (r"இருக்கின்றனர்|உள்ளனர்", "இருக்காங்க"), (r"வந்திருந்தனர்", "வந்திருந்தாங்க"), (r"வந்தனர்", "வந்தாங்க"),
    (r"பதிவாகவில்லை", "போடல"), (r"உங்களிடம்", "உங்ககிட்ட"), (r"ஆனால்(?=[\s,])", "ஆனா"), (r"இன்றைய", "இன்னைக்கு"),
    (r"நிலுவை", "பெண்டிங்"), (r"நேரில்\s*வந்தவர்கள்", "வாக்-இன்"), (r"ஊழியர்கள்", "ஸ்டாஃப்"), (r"ஊழியர்", "ஸ்டாஃப்"),
    (r"(\d)\s*விற்பனை(?=\s*[.,!)]|$)", r"\1 வித்துருக்கு"), (r"விற்பனையை", "சேல்ஸை"), (r"விற்பனை", "சேல்ஸ்"),
    (r"இருக்கிறார்களா", "இருக்காங்களா"), (r"பதிவு\s*செய்யட்டுமா", "போடட்டுமா"), (r"பதிவு\s*செய்துவிட்டு", "போட்டுட்டு"),
    (r"மீண்டும்", "திரும்ப"), (r"அதனால்(?=\s)", "அதனால"), (r"\s*என்று(?=\s)", "னு"), (r"பக்கத்தில்", "பேஜ்ல"),
    (r"ஆப்பில்", "ஆப்ல"), (r"இல்லை(?=\s*[(.,!]|$)", "இல்ல"), (r"அதிகம்\s*விற்ற\s*உணவு", "அதிகம் வித்த டிஷ்"), (r"பட்டியலைக்|பட்டியலை", "லிஸ்ட்"), (r"பட்டியல்", "லிஸ்ட்"), (r"விடுப்பில்", "லீவ்ல"),
    (r"விடுப்பு", "லீவ்"), (r"வருகை", "அட்டென்டன்ஸ்"), (r"கடைசியாக", "கடைசியா"), (r"இதுவரை", "இதுவரைக்கும்"),
    (r"உள்ளன", "இருக்கு"), (r"உள்ளது", "இருக்கு"), (r"தற்போது", "இப்போ"),
    (r"அனுப்புகிறேன்", "அனுப்பிடுறேன்"), (r"சொல்லுங்கள்", "சொல்லுங்க"), (r"கேளுங்கள்", "கேளுங்க"),
    (r"பாருங்கள்", "பாருங்க"), (r"வேண்டுமா", "வேணுமா"), (r"வேண்டும்", "வேணும்"), (r"வேறு\s", "வேற "),
    (r"உங்கள்\s", "உங்க "), (r"(?<!\S)இன்று(?=[\s:,.?!]|$)", "இன்னைக்கு"), (r"(?<!\S)நேற்று(?=[\s:,.?!]|$)", "நேத்து"),
    (r"எவ்வளவு", "எவ்ளோ"), (r"மேலாளர்", "மேனேஜர்"),
]
_SPOKEN_RX = [(re.compile(a), b) for a, b in _SPOKEN_WORDS]


def spoken_tamil(text: str) -> str:
    """Tamil-script answer -> natural spoken Tamil (TTS reads it like a person, not a textbook)."""
    if not text or not TAMIL_SCRIPT_RE.search(text):
        return text
    for rx, to in _SPOKEN_RX:
        text = rx.sub(to, text)
    return text
