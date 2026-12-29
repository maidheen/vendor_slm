"""Tanglish / voice-to-text normalizer: everyday shop-talk words -> the canonical words the rules understand.

    "inniku galla evlo aachu"          -> "inniku sales how much aachu"
    "kadai la ethana aalu irukanga"    -> "kadai la ethana staff irukanga"
    "sambalam evlo pending"            -> "salary how much pending"
    "biriyani ku thallupadi poster podu" -> "biryani ku discount poster podu"

It only ever works on a COPY of the question: the original text stays as typed for language detection and for
dish names (a vendor's menu spelling, e.g. "Chicken biriyani", is never rewritten).

normalize(text)                  every mapping (the canonical form, for anything that wants it)
normalize(text, for_routing=True) only the mappings the rest of the pipeline does not already understand
                                 ("evlo", "thooku", "puthu" ... are matched natively, and dish spellings are left
                                 to the menu's own spelling-tolerant matcher)
"""
from __future__ import annotations

import re

# canonical term -> colloquial / voice-to-text forms (whole words, case-insensitive)
GROUPS: dict[str, tuple[str, ...]] = {
    # money / sales
    "sales": ("kalla", "kallaa", "galla", "gallaa", "galaa", "gala", "kaasu", "kasu", "vasool", "vasul", "vasoolu",
              "varumanam", "varumaanam", "vyabaram", "viyabaram", "yavaaram", "yavaram"),
    "sold": ("vikka", "vikkudhu", "vikkuthu", "vithathu", "vithadhu", "vithudhu", "vithuchu", "vitthathu"),
    # staff / HR
    "staff": ("aalu", "aalunga", "aal", "aatkal", "aatkalu", "paiyan", "paiyanga", "pasanga", "velaikkaranga",
              "velaikaaranga", "velaiaalu", "workeru", "workerunga", "stafu", "staffu"),
    "salary": ("sambalam", "sambhalam", "sambalamu", "kooli", "kuli", "koolee", "salaryu", "salari", "sallary"),
    "leave": ("leaveu", "leevu", "leev", "leavu"),
    "absent": ("varala", "varalai", "varalaye"),
    # menu / offers
    "food": ("saapadu", "sapadu", "saappadu", "saapaadu"),
    "tiffin": ("tifin", "tiffen", "tifan"),
    "discount": ("thallupadi", "thalupadi", "thallubadi", "tallupadi", "dhallupadi", "kazhivu"),
    "remove": ("thooku", "thookku", "thookidu", "etthu", "eduthudu", "eduthudunga"),
    "new": ("pudu", "puthu", "pudhu", "puthusa", "pudhusa"),
    # voice-to-text dish spellings
    "biryani": ("briyani", "biriyani", "biriani", "byriani", "biryaani", "beriyani", "briani"),
    "pani poori": ("panipuri", "paanipuri", "panipoori", "paani poori", "pani puri", "paanipoori"),
    "masala dosa": ("masal dosa", "masaal dosa", "masala dose", "masal dose", "masaladosa"),
    # questions
    "how much": ("evlo", "evvalavu", "yevlo", "evalavu", "evvalo", "evalo", "yevalavu", "evlov"),
}

# "velaikku irukanga" / "velaikku vandhanga": the people at work (velaikku alone also means "for work")
_STAFF_PHRASE = re.compile(r"\bvelaik?ku\s+(irukk?anga|irukkaanga|irukaanga|vandhanga|vanthanga|varanga|varaanga)\b", re.I)
# "10% kurai" / "50 rs kurai": kurai is a discount only after an amount ("kurainjathu" / "kammi" stay)
_KURAI = re.compile(r"(\d+\s*(?:%|percent|rs\.?|rupees?|roopa\w*)?)\s*kurai(?:chi|chu|ppu|pu)?\b", re.I)

# understood natively by intents / language / menu_editor / media_bridge: not rewritten on the routing copy
_NATIVE = {"how much", "remove", "new", "tiffin", "absent", "biryani", "pani poori", "masala dosa", "food", "sold"}

_FORMS = sorted(((form, canon) for canon, forms in GROUPS.items() for form in forms), key=lambda fc: -len(fc[0]))


def _compile(pairs):
    alt = "|".join(re.escape(f).replace(r"\ ", r"\s+") for f, _ in pairs)
    return re.compile(rf"(?<![\w-])({alt})(?![\w-])", re.I), {f.lower(): c for f, c in pairs}


# "kaasu" is money in general ("evlo kaasu tharanum" = salary owed, "adhigam kaasu kudutha dish" = earnings by dish):
# the rules already read it by context, so the routing copy keeps it
_ROUTE_SKIP = {"kaasu", "kasu"}

_ALL_RX, _ALL_MAP = _compile(_FORMS)
_ROUTE_RX, _ROUTE_MAP = _compile([fc for fc in _FORMS if fc[1] not in _NATIVE and fc[0] not in _ROUTE_SKIP])


def normalize(text: str, for_routing: bool = False) -> str:
    """The question with colloquial / misheard words replaced by canonical ones. Tamil script is left alone."""
    t = text or ""
    if not t.strip() or re.search(r"[\u0B80-\u0BFF]", t):
        return t
    t = _STAFF_PHRASE.sub(lambda m: "staff " + m.group(1), t)
    t = _KURAI.sub(lambda m: m.group(1) + " discount", t)
    rx, table = (_ROUTE_RX, _ROUTE_MAP) if for_routing else (_ALL_RX, _ALL_MAP)
    t = rx.sub(lambda m: table.get(re.sub(r"\s+", " ", m.group(1).lower()), m.group(1)), t)
    return re.sub(r"\s{2,}", " ", t).strip()


# ---------------------------------------------------------------- spoken Tanglish / Tamil: sound-alike recovery
# Whisper hears the same question with small vowel / consonant shifts ("yattana pedu birukavu" for "ethana peru
# irukanga"). phonetic() brings them back to the form the rules know, BEFORE anything else reads the question.
# Only fixed phrases and the assistant's own keywords are touched: dish names and people's names are left alone.
_W = r"(?<![\w-])"          # word start (Latin)
_E = r"(?![\w-])"           # word end
_PHONETIC_LATIN: list[tuple[re.Pattern, str]] = [(re.compile(p, re.I), r) for p, r in [
    # "how many": yattana / ethna / eththana -> ethana
    (_W + r"(?:yattana|yaththana|yathana|yatthana|yettana|ettana|ethna|ethtana|eththana|ethanai|eththanai|enthana)" + _E, "ethana"),
    # "people" after a count word: pedu / peyru / beru -> peru
    (r"(?<=\bethana\s)(?:pedu|peyru|pearu|beru|peeru|peru|per)" + _E, "peru"),
    (r"(?<=\bevlo\s)(?:pedu|peyru|pearu|beru|peeru)" + _E, "peru"),
    # "are there (people)": birukavu / irukagaa / irukaanga -> irukanga
    (_W + r"(?:birukavu|birukanga|irukagaa|irukaga|irukagha|irukkaga|irukkanga|irukaanga|irukkaanga|irukangaa|"
          r"irukangal|irukkangal|irukangala|iruganga|irukkangale)" + _E, "irukanga"),
    # ... and "irukku" when it is about people ("ethana peru irukku", "ethana staff irukku")
    (r"(?<=\bethana\s)((?:peru|per|staff|aalu|members?|people)\s+)irukk?u" + _E, r"\1irukanga"),
    # "how many people are there" with no other subject = the staff ("ethana peru irukanga" -> "ethana staff irukanga")
    (r"^(?!.*\b(?:applicants?|candidates?|customers?|followers?|visitors?|members?|reviews?|walk-?ins?|apply|"
     r"vandhanga|vanthanga|varala|leave|absent)\b)(.*?)\b(ethana|evlo)\s+(?:peru|per)\s+(irukanga)\b", r"\1\2 staff \3"),
    # "give": kuduka / koduka / kudukka (alone) -> kodu ("offer video kuduka" = make the offer video)
    (_W + r"(?:kuduka|koduka|kudukka|kodukka|kuduga|koduga)" + _E, "kodu"),
    # "today": inikkum / inikku / innikum / ennaiku -> inniku
    (_W + r"(?:inikkum|inikku|inikum|iniku|innikum|innikkum|innikku|innaikum|ennaiku|ennaikku|inaikum)" + _E, "inniku"),
    # "who are you": ni yari / nee yru / nii yaaru -> nee yaaru
    (r"^\s*(?:ni|nee|nii|nie)\s+(?:yari|yru|yaru|yaari|yaaru|yaar|yarru|yaru\s+nee)\s*([?.!]*)\s*$", r"nee yaaru\1"),
    # "with us": namagite / namma kitta / enga kitte -> enga kitta
    (_W + r"(?:namagite|namakitte|namakitta|namagitta|nammakitta|namma\s+kitta|namma\s+kitte|namakku\s+kitta|"
          r"enga\s+kitte|engakitta|engakitte|enkitta)" + _E, "enga kitta"),
    # "who is absent today": innu yarum vanthu varugira / innu yaaru varala -> inniku yaaru varala
    (_W + r"(?:innu|inu|ennu|enna|inniku|innaiku|inaiku|inniki|innaikku|today)\s+(?:yaaru|yarum|yaarum|yaru|yaar|yaare|who)\s+"
          r"(?:vanthu\s+|vandhu\s+)?(?:varala|varalai|varale|varla|varalaya|varugira|varugirathu|varuga|varalla|varalae|vara\s+illa)" + _E,
     "inniku yaaru varala"),
    # Chrome voice mishearings: "revanyoo" -> "revenue", "sek panna" -> "check panna", "shop oda nem" -> "shop oda name"
    (_W + r"(?:revanyoo|revenyu|revanyu|revenyoo|revanue|revenu|revnew)" + _E, "revenue"),
    (_W + r"sek\s+(panna|pannu|pannunga|pannalam|pannanum)" + _E, r"check \1"),
    (r"(\b(?:shop|kadai|store|business|hotel|restaurant)(?:\s+oda|\s+yoda)?\s+)nem" + _E, r"\1name"),
]]
_PHONETIC_TAMIL: list[tuple[re.Pattern, str]] = [(re.compile(p), r) for p, r in [
    # "how many people are there": எத்தனை பேரு இருக்காங்க / எத்தனை பேர்யிருக்காங்க -> எத்தனை ஊழியர்கள்
    (r"(?:எத்தனை|எத்தினை|யத்தனை|எத்தன)\s*(?:பேரு|பேரி|பேர்|பேர)\s*(?:(?:ய்)?\s*இருக்காங்க\S*|யிருக்காங்க\S*|இருக்கிறார்கள்|இருக்காங்கள்|உள்ளனர்)",   # "are there" is required
     "எத்தனை ஊழியர்கள்"),
    # "who are you": நீ யாரு / நியாரு / மியாரு (the whole question) -> நீ யார்
    (r"^\s*(?:(?:நீ|நி|நீங்க|மி)\s*யாரு|நியாரு|மியாரு|நீயாரு|நியார்)\s*([?.!]*)\s*$", r"நீ யார்\1"),
    # "who is absent today": இன்றுக்கு யார் வரலை / இன்று யாரும் வரலேன் / எனக்கு யார வரவல்லை -> இன்று யார் வரவில்லை
    (r"(?:இன்றுக்கு|இன்னிக்கு|இன்னைக்கு|இனிக்கு|இன்று|எனக்கு)\s*(?:யாரும்|யாரை|யாரு|யார்|யார)\s*"
     r"(?:வந்து\s*)?(?:வரவில்லை|வரவல்லை|வரவில்ல|வரலேன்|வரல்ல|வரலை|வரலே|வரல)\S*", "இன்று யார் வரவில்லை"),
    (r"(?<![\u0B80-\u0BFF])(?:மிக|இன்னிக்கு|இன்னைக்கு)\s*யாரால(?![\u0B80-\u0BFF])", "இன்று யார் வரவில்லை"),
    # "with us": நம்ம கிட்ட / நமக்கிட்ட / எங்க கிட்ட -> எங்களிடம்
    (r"(?:நம்ம|நமக்|நம|எங்க)\s*கிட்ட(?:யே)?", "எங்களிடம்"),
    # speech-to-text mishearings of the shop words (whole Tamil words only: "மசாலா" keeps its சாலா)
    (r"(?<![\u0B80-\u0BFF])(?:சேலை|சேலே|சாலா|சாலஸ்|சேலஸ்|சேல்ஸு|ஷேல்ஸ்|செல்ஸ்)(?![\u0B80-\u0BFF])", "சேல்ஸ்"),
    (r"(?<![\u0B80-\u0BFF])(?:ஆஃப்டர்|ஆப்டர்|ஆஃப்ட்டர்|ஆப்ட்டர்|ஆஃபீர்|ஹாஃபர்)(?![\u0B80-\u0BFF])", "ஆஃபர்"),
    (r"(?<![\u0B80-\u0BFF])(?:பண்டாரம்|வெண்டர்|வென்டர்|வெண்டார்|வெண்டரு|வென்டார்)(?![\u0B80-\u0BFF])", "வெண்டர்"),
    # "pending bills" heard as பெட்டிங் / வெண்டிங் (betting / vending) - only right before பில், never alone
    (r"(?<![\u0B80-\u0BFF])(?:பெண்டிங்|பென்டிங்|பெண்டிங்க்|பெண்டிங்கு|பெட்டிங்|பெட்டிங்க்|வெண்டிங்|வென்டிங்)\s*(?=பில்)", "பெண்டிங் "),
    (r"(?<![\u0B80-\u0BFF])(?:பென்டிங்|பெண்டிங்க்|பெண்டிங்கு)(?![\u0B80-\u0BFF])", "பெண்டிங்"),
    # "walk-in" heard as வாக்கிங் / வாக்கின் / வாக் இன் -> வாக்-இன் (the admin walk-in count)
    (r"(?<![\u0B80-\u0BFF])(?:வாக்கிங்|வாக்கிங்க்|வாக்கின்|வாக்இன்|வாக்[\s-]+இன்)(?![\u0B80-\u0BFF])", "வாக்-இன்"),
    # "interview" heard as சந்திப்பு (meeting) -> நேர்காணல்
    (r"(?<![\u0B80-\u0BFF])சந்திப்புகள்(?![\u0B80-\u0BFF])", "நேர்காணல்கள்"),
    (r"(?<![\u0B80-\u0BFF])சந்திப்பு(?![\u0B80-\u0BFF])", "நேர்காணல்"),
    (_W + r"டிஃபரெண்ட்" + r"(?![\u0B80-\u0BFF])", "வித்தியாசம்") if False else (r"(?<![\u0B80-\u0BFF])(?:டிஃபரெண்ட்|டிஃபரன்ட்|டிஃபரன்ஸ்|டிபரன்ஸ்|டிஃபேரன்ஸ்|டிஃப்ரன்ஸ்|டிபரண்ட்)(?![\u0B80-\u0BFF])", "வித்தியாசம்"),
]]
# the assistant's keywords: a spoken word one sound away from one of these is read as it ("attendence" ->
# "attendance", "sambalm" -> "sambalam"). Short words, names and dishes never change (length / first letter / ratio).
VOCAB = sorted({
    "irukanga", "irukku", "kaattu", "kaatunga", "sollunga", "sollu", "ethana", "yaaru", "varala", "varalai",
    "attendance", "salary", "sambalam", "applicants", "applicant", "interview", "leave", "staff", "sales", "maasam",
    "inniku", "naalaiku", "nethu", "pending", "bills", "expenses", "expense", "profit", "balance", "reviews", "rating",
    "customers", "orders", "payment", "payments", "subscription", "address", "timing", "offers", "offer", "poster",
    "video", "dishes", "menu", "price", "vilai", "category", "available", "kadai", "vikka", "vithathu", "vyabaram",
    "evlo", "enna", "eppo", "engae", "yenga", "vandhanga", "vanthanga", "pannunga", "podunga", "hiring", "vacancy",
    "vacancies", "candidates", "candidate", "shortlist", "employees", "account", "accounts", "bank", "summary",
    "walk-ins", "visits", "shares", "views", "followers", "profile", "logo", "today", "yesterday", "month", "week",
})
# everyday words that sit one sound away from a keyword above and mean something else: never changed
# ("vaikka" = to keep / name, not "vikka" = sold; "review" = one review, not "reviews")
_KEEP = {
    "review", "rating", "ratings", "order", "bill", "dish", "share", "view", "visit", "follower", "applicant", "offer",
    "vaikka", "vaika", "vaikkalaam", "vaikalaam", "vaikanum", "vaikkanum", "vachu", "vechu", "irukka", "irukkum",
    "irunthu", "irundhu", "irukkaanga", "pannu", "panna", "pannanum", "pannala", "podala", "kudukala", "sollala",
    "pona", "ponga", "poren", "pora", "poranga", "vandhu", "vanthu", "vara", "varum", "varuvanga", "vandha", "vantha",
    "enakku", "unakku", "ungalukku", "ennoda", "unnoda", "kadaisi", "first", "latest", "last", "total", "motham",
    "sollu", "kelu", "theriyum", "theriyala", "mudiyum", "mudiyala", "venum", "venaam", "seri", "sariya", "romba",
    "konjam", "naalu", "anju", "ellam", "ellaa", "ellarum", "yaarum", "yaaru", "edhu", "ethu", "enga", "inga",
    "angae", "ingae", "staffs", "sale", "price", "prices", "salaries", "leaves", "expense", "hire", "hired",
}
_VOCAB_SET = set(VOCAB)
_LATIN_WORD = re.compile(r"(?<![\w-])[A-Za-z]{5,}(?![\w-])")


def _fuzzy_word(m: re.Match) -> str:
    w = m.group(0)
    low = w.lower()
    if low in _VOCAB_SET or low in _KEEP or low in _ALL_MAP or w[0].isupper() and m.start() > 0:   # known / a Name
        return w
    import difflib
    close = [c for c in difflib.get_close_matches(low, VOCAB, n=2, cutoff=0.84) if c[0] == low[0]]
    if not close:     # two letters swapped ("salray", "vidoe"): difflib scores these low, so test it directly
        swaps = [c for c in VOCAB if len(c) == len(low) and c[0] == low[0] and _swapped(low, c)]
        return swaps[0] if len(swaps) == 1 else w
    return close[0] if len(close) == 1 or (close and difflib.SequenceMatcher(None, low, close[0]).ratio() >= 0.9) else w


def _swapped(a: str, b: str) -> bool:
    """a is b with two neighbouring letters swapped."""
    d = [i for i in range(len(a)) if a[i] != b[i]]
    return len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]]


def phonetic(text: str, fuzzy: bool = True) -> str:
    """Spoken-question sound-alikes -> the words the rules understand:
        "yattana pedu irukanga" -> "ethana peru irukanga"     "ni yari" -> "nee yaaru"
        "innu yarum vanthu varugira" -> "inniku yaaru varala"  "namagite" -> "enga kitta"
        "எத்தனை பேரு இருக்காங்க" -> "எத்தனை ஊழியர்கள்"           "நியாரு" -> "நீ யார்"
    fuzzy: also fix a keyword one sound away ("attendence" -> "attendance"). Never changes the language of a
    question, and leaves anything it does not recognise as it was."""
    t = text or ""
    if not t.strip():
        return t
    # voice-typing punctuation: "evlo...", "evlo ??", "evlo।" -> one mark; quotes / dots around the whole text go
    t = re.sub(r"[।॥]+", ".", t)
    t = re.sub(r"\s*([?!.])[?!.\s]*$", r"\1", t.strip().strip("\"'“”‘’"))
    t = re.sub(r"^[\s.,!?]+", "", t)
    for rx, rep in _PHONETIC_TAMIL:
        t = rx.sub(rep, t)
    for rx, rep in _PHONETIC_LATIN:
        t = rx.sub(rep, t)
    if fuzzy:
        t = _LATIN_WORD.sub(_fuzzy_word, t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


# ---------------------------------------------------------------- Tamil-script speech -> Tanglish
# Whisper (language="ta") writes spoken Tanglish in Tamil script, English words included:
#   "எனக்கு ஆஃபர் போஸ்ட் கிரியேட் பண்ணு"  ->  "enakku offer poster create pannu"
# English words written in Tamil script -> the English word (these decide that a sentence is Tanglish)
TA_LOANWORDS: dict[str, str] = {
    "பெண்டிங்": "pending", "வாக்-இன்": "walk-in", "வெண்டர்": "vendor", "ஐடி": "id", "கேஷ்": "cash", "கலெக்ஷன்": "collection", "டிஃபரெண்ட்": "difference",
    "ஆஃபர்": "offer", "ஆபர்": "offer", "ஆஃப்பர்": "offer", "ஆப்பர்": "offer", "ஆஃபர்ஸ்": "offers", "ஆப்ஃபர்": "offer",
    "போஸ்டர்": "poster", "போஸ்டர்ஸ்": "posters", "போஸ்ட்": "post", "போஸ்டு": "post", "போஸ்ட்ஸ்": "posts",
    "பேனர்": "banner", "வீடியோ": "video", "விடியோ": "video", "வீடியோஸ்": "videos", "ரீல்ஸ்": "reels", "ரீல்": "reel",
    "கிரியேட்": "create", "க்ரியேட்": "create", "கிரியேட்டு": "create", "மேக்": "make", "ஜெனரேட்": "generate",
    "சேல்ஸ்": "sales", "சேல்": "sale", "சேல்சு": "sales", "ரெவென்யூ": "revenue", "ரெவன்யூ": "revenue", "ரெவின்யூ": "revenue", "நெம்": "name", "நேம்": "name", "ஸ்டாஃப்": "staff", "ஸ்டாப்": "staff", "ஸ்டாஃப்ஸ்": "staff",
    "ஸ்டாஃபு": "staff", "லிஸ்ட்": "list", "லிஸ்டு": "list", "டிஷ்": "dish", "டிஷ்ஷு": "dish", "மெனு": "menu",
    "ப்ரைஸ்": "price", "பிரைஸ்": "price", "ரேட்": "rate", "ரேட்டு": "rate", "சேலரி": "salary", "சாலரி": "salary",
    "லீவ்": "leave", "லீவு": "leave", "டிஸ்கவுண்ட்": "discount", "டிஸ்கவுன்ட்": "discount",
    "ஆர்டர்": "order", "ஆர்டர்ஸ்": "orders", "ஆர்டரு": "order", "பேமெண்ட்": "payment", "பேமென்ட்": "payment",
    "ஜாப்": "job", "ஜாபு": "job", "டோட்டல்": "total", "ரிப்போர்ட்": "report", "அக்கவுண்ட்": "account",
    "அக்கவுன்ட்": "account", "பேங்க்": "bank", "பேலன்ஸ்": "balance", "ப்ராஃபிட்": "profit", "ப்ராபிட்": "profit",
    "டுடே": "today", "ஷோ": "show", "கேண்டிடேட்": "candidate", "கேண்டிடேட்ஸ்": "candidates",
    "இன்டர்வியூ": "interview", "இண்டர்வியூ": "interview", "அட்டெண்டன்ஸ்": "attendance", "அட்டென்டன்ஸ்": "attendance", "டீடெயில்ஸ்": "details", "டீடைல்ஸ்": "details",
    "ஆட்": "add", "டெலீட்": "delete", "டிலீட்": "delete", "ரிமூவ்": "remove", "ரெமோ": "remove", "ரிமோ": "remove", "ரெமூவ்": "remove", "நீக்கு": "remove",
    "நீக்கிடு": "remove", "எடுத்துடு": "remove", "எடுத்திடு": "remove", "தூக்கிடு": "remove", "தூக்கு": "remove",
    "சப்பாத்தி": "chapathi", "சப்பாத்தியை": "chapathi", "சபாத்தி": "chapathi", "சபாத்தியை": "chapathi",
    "சப்பாத்திய": "chapathi", "சபாத்திய": "chapathi", "கிரேவி": "gravy", "க்ரேவி": "gravy", "அப்டேட்": "update",
    "ஸ்டாக்": "stock", "ப்ரொஃபைல்": "profile", "ப்ரொபைல்": "profile", "லோகோ": "logo", "ப்ளீஸ்": "please",
    "ஓகே": "ok", "பர்சென்ட்": "percent", "பெர்சென்ட்": "percent", "பர்சண்ட்": "percent",
    "எக்ஸ்பென்ஸ்": "expense", "எக்ஸ்பென்சஸ்": "expenses", "கஸ்டமர்": "customer",
    "கஸ்டமர்ஸ்": "customers", "ரிவ்யூ": "review", "ரிவ்யூஸ்": "reviews", "ரேட்டிங்": "rating", "டாப்": "top",
    "பெஸ்ட்": "best", "செல்லிங்": "selling", "வீக்": "week", "மந்த்": "month", "இயர்": "year", "நியூ": "new",
    "ஷாப்": "shop", "அட்ரஸ்": "address", "டைம்": "time", "ஹெல்ப்": "help", "இங்கிலீஷ்": "english",
    # dishes
    "பிரியாணி": "biryani", "பிரியாணிக்கு": "biryani ku", "பிரியானி": "biryani", "பிரியானை": "biryani",
    "பிரியாணை": "biryani", "பிரியானைக்கு": "biryani ku", "பிரியாணைக்கு": "biryani ku", "பிரியானிக்கு": "biryani ku", "சிக்கன்": "chicken", "மட்டன்": "mutton", "தோசை": "dosa",
    "தோசா": "dosa", "மசாலா": "masala", "இட்லி": "idli", "பரோட்டா": "parotta", "புரோட்டா": "parotta", "வடை": "vada",
    "பூரி": "poori", "பானிபூரி": "pani poori", "ஃப்ரைட்": "fried", "ரைஸ்": "rice", "நூடுல்ஸ்": "noodles", "ஜூஸ்": "juice",
    "டீ": "tea", "காபி": "coffee", "பிஷ்": "fish", "ஃபிஷ்": "fish", "எக்": "egg", "பனீர்": "paneer",
    # the vendor's 50 Secretary questions (2026-12-27)
    "பன்னீர்": "paneer", "பட்டர்": "butter", "ஜீரா": "jeera", "தம்": "dum", "சுக்கா": "sukka", "ஃபேமிலி": "family",
    "ஸ்பெஷல்": "special", "ஸ்பெஷலா": "special", "வீக்கெண்ட்": "weekend", "டிபன்": "tiffin", "லஞ்ச்": "lunch",
    "காம்போ": "combo", "ரெடி": "ready", "அவுட்": "out", "ஆஃப்": "of", "இன்": "in", "ஓபன்": "open", "ஓப்பன்": "open",
    "ஓபன்ல": "open", "க்ளோஸ்": "close", "குளோஸ்": "close", "டைமிங்": "timing", "டைமிங்கை": "timing",
    "லேண்ட்மார்க்": "landmark", "ஏரியா": "area", "ஏரியால": "area la", "கேட்டகிரி": "category", "கேட்டகிரில": "category la",
    "கேட்டகிரியை": "category", "கேட்டகரி": "category", "ஸ்டார்ட்டர்ஸ்": "starters", "ஸ்டார்ட்டர்": "starter",
    "ட்ரிங்க்ஸ்": "drinks", "டிரிங்க்ஸ்": "drinks", "ஐட்டம்": "item", "ஐட்டத்தை": "item", "ஐட்டங்கள்": "items",
    "வியூஸ்": "views", "லைக்ஸ்": "likes", "போஸ்ட்ஸ்க்கு": "posts ku", "போன்": "phone", "நம்பர்": "number",
    "கால்": "call", "மேப்": "map", "லொகேஷன்": "location", "லோகேஷன்": "location", "ரெஸ்டாரண்டா": "restaurant ah",
    "ஃபுட்": "food", "ஸ்டாலா": "stall ah", "ஆக்டிவா": "active", "லைசென்ஸ்": "license", "ஸ்டாக்ல": "stock la",
    "லீவா": "leevaa", "லீவ்": "leave", "யுபிஐ": "upi", "வித்துச்சு": "vithathu", "வித்தது": "vithathu", "பிளான்": "plan", "பிளான்ல": "plan la",
    "சப்ஸ்க்ரிப்ஷன்": "subscription", "வெஜ்": "veg", "கம்மியான": "cheap", "மெனுவிலயே": "menu la", "விலையில": "price la", "உணவுக்": "food",
    "கேட்டகிரியைப்": "category", "கேட்டகிரியை": "category", "நான்-வெஜ்": "non veg", "கிரேவியை": "gravy", "ஆஃபரை": "offer", "ஆஃபர்ல": "offer la", "டைமிங்-ஐ": "timing", "நைட்": "night",
}
# everyday Tamil words -> the usual Tanglish spelling (only used once a sentence is known to be Tanglish)
TA_COMMON: dict[str, str] = {
    "பண்ணு": "pannu", "பண்ணுங்க": "pannunga", "பண்ணனும்": "pannanum", "பண்ணி": "panni", "பண்ண": "panna",
    "போடு": "podu", "போடுங்க": "podunga", "போடணும்": "podanum", "போட": "poda", "எனக்கு": "enakku", "எனக்": "enakku",
    "இன்னிக்கு": "inniku", "இன்னைக்கு": "inniku", "இனிக்கு": "inniku", "இனைக்கு": "inniku", "இன்று": "inniku", "இன்னிக்": "inniku", "நாளைக்கு": "naalaiku",
    "எவ்வளவு": "evlo", "எவ்ளோ": "evlo", "எவ்ளவு": "evlo", "என்ன": "enna", "எத்தனை": "ethana", "எது": "ethu",
    "யாரு": "yaaru", "யார்": "yaaru", "காட்டு": "kaattu", "காட்டுங்க": "kaattunga", "காமி": "kaami", "சொல்லு": "sollu", "சொல்": "sollu", "பற்றி": "pathi", "பத்தி": "pathi",
    "சொல்லுங்க": "sollunga", "ஒரு": "oru", "வேணும்": "venum", "வேண்டும்": "venum", "வேணாம்": "venaam",
    "வேண்டாம்": "venaam", "மாசம்": "maasam", "போன": "pona", "பொன": "pona", "இருக்கு": "irukku", "இருக்கா": "irukka",
    "ஆச்சு": "aachu", "கொடு": "kudu", "குடு": "kudu", "குடுங்க": "kudunga", "தா": "tha", "நான்": "naan", "நா": "naa",
    "இப்போ": "ippo", "இப்ப": "ippo", "அதுக்கு": "adhukku", "இதுக்கு": "idhukku", "அது": "adhu", "இது": "idhu",
    "மட்டும்": "mattum", "எல்லாம்": "ellam", "எல்லா": "ella", "சரி": "seri", "ஆமா": "aama", "இல்ல": "illa",
    "இல்லை": "illa", "பத்து": "10", "இருபது": "20", "ஐம்பது": "50", "நூறு": "100", "ரெண்டு": "rendu", "ரெண்டும்": "rendum",
    "சம்பளம்": "salary", "லாபம்": "profit", "தமிழ்": "tamil", "சதவீதம்": "percent", "ரூபாய்": "rupees",
    "ரூபா": "rupees", "க்கு": "ku", "கு": "ku", "ல": "la", "பேரு": "peru", "பெயர்": "peyar", "புது": "pudhu", "புதுசா": "pudhusa",
    # menu changes said in Tamil: "விலையை ₹260-ஆ மாத்து", "சேர்த்துடு", "ஏத்தி வை", "தீர்ந்துடுச்சு"
    "விலை": "price", "விலையை": "price", "மாத்து": "change", "மாத்த": "change", "மாற்று": "change", "சேர்த்துடு": "add pannu",
    "சேர்த்திடு": "add pannu", "சேர்க்கணும்": "add pannanum", "சேர்": "add", "ஏத்தி": "increase", "ஏத்து": "increase",
    "குறைச்சு": "reduce", "குறை": "reduce", "தீர்ந்துடுச்சு": "out of stock", "தீர்ந்துபோச்சு": "out of stock",
    "ஆக்கிடு": "pannu", "வை": "vai", "மொத்தம்": "motham", "ஞாயிற்றுக்கிழமை": "sunday", "வித்தியாசம்": "difference",
    "என்னென்ன": "ennenna", "திரும்பவும்": "again", "பழைய": "old", "மெனுவிலிருந்து": "menu la irundhu",
    "மெனுல": "menu la", "மெனுவில": "menu la", "மெனுவில்": "menu la",
}
_TA_SUFFIXES = (("க்கு", " ku"), ("ுக்கு", "u ku"), ("கு", " ku"), ("ல", " la"), ("லே", " la"), ("ோட", " oda"),
                ("ஓட", " oda"), ("ஸ", ""))
_TA_WORD = re.compile(r"[\u0B80-\u0BFF]+")

_TA_CONS = {"க": "k", "ங": "ng", "ச": "s", "ஞ": "nj", "ட": "d", "ண": "n", "த": "th", "ந": "n", "ப": "p", "ம": "m",
            "ய": "y", "ர": "r", "ல": "l", "வ": "v", "ழ": "zh", "ள": "l", "ற": "r", "ன": "n", "ஜ": "j", "ஷ": "sh",
            "ஸ": "s", "ஹ": "h"}
_TA_SIGN = {"ா": "aa", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo", "ெ": "e", "ே": "e", "ை": "ai", "ொ": "o", "ோ": "o",
            "ௌ": "au", "்": ""}
_TA_VOWEL = {"அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo", "எ": "e", "ஏ": "e", "ஐ": "ai", "ஒ": "o",
             "ஓ": "o", "ஔ": "au"}


def _romanize(word: str) -> str:
    """A Tamil-script word in Latin letters, the way it is usually typed in Tanglish ("பார்த்து" -> "paarthu")."""
    out, i = [], 0
    while i < len(word):
        ch = word[i]
        nxt = word[i + 1] if i + 1 < len(word) else ""
        if ch == "ஃ":                                   # ஃப = f, ஃ alone ~ h
            out.append("f" if nxt == "ப" else "h")
            i += 2 if nxt == "ப" else 1
            if nxt == "ப" and i < len(word) and word[i] in _TA_SIGN:
                out.append(_TA_SIGN[word[i]]); i += 1
            elif nxt == "ப":
                out.append("a")
            continue
        if ch in _TA_CONS:
            out.append(_TA_CONS[ch])
            if nxt in _TA_SIGN:
                out.append(_TA_SIGN[nxt]); i += 2
            else:
                out.append("a"); i += 1
            continue
        out.append(_TA_VOWEL.get(ch, ch if ch not in "\u0BCD" else ""))
        i += 1
    s = "".join(out)
    return s.replace("dd", "tt").replace("rr", "tr")


def _ta_word(word: str) -> str | None:
    """A dictionary word, or a dictionary word + a case ending ("பிரியாணிக்கு" -> "biryani ku"); None if unknown."""
    hit = TA_LOANWORDS.get(word) or TA_COMMON.get(word)
    if hit:
        return hit
    for suf, latin in _TA_SUFFIXES:
        if word.endswith(suf) and len(word) > len(suf) + 1:
            stem = word[: -len(suf)]
            base = TA_LOANWORDS.get(stem) or TA_LOANWORDS.get(stem + "்") or TA_COMMON.get(stem)
            if base:
                return base + latin
    return None


# Whisper often mishears the media words themselves on Tamil speech: known mishearings, then sound shapes
TA_MISHEARD: dict[str, str] = {
    "காப்பிற்கு": "offer", "காப்பிற்குப்": "offer", "ஆப்பிற்கு": "offer", "ஆப்பிற்குப்": "offer",
    "ஆஃபிற்கு": "offer", "ஆஃபருக்கு": "offer", "ஆஃபருக்குப்": "offer",
    "அவ்வார்": "offer", "அவ்வர்": "offer", "ஆவர்": "offer", "ஆத்திற்கு": "offer", "ஆப்ருக்கு": "offer",
    "ஒப்பர்": "offer", "ஓவர்": "offer", "ஆப்பரு": "offer",
    "கோஷ்ட்டு": "poster", "போஷ்ட்டு": "poster", "கோஸ்ட்": "poster", "போஷ்டர்": "poster", "கோஸ்டர்": "poster",
    "போஸ்ட்டர்": "poster", "போஷ்ட்": "poster", "போஷ்ட்ர": "poster", "போஸ்ட்ர": "poster", "போஷ்டர": "poster", "போஸ்ட்டு": "poster", "பாஸ்டர்": "poster",
    "விடியோ": "video", "வீடியோவ": "video", "பீடியோ": "video", "வீரியோ": "video",
    "கிரியேட்டு": "create", "கிரியே": "create", "க்ரியேட்டு": "create", "கிரியேடு": "create", "கிரியா": "create",
}
# the sound of a romanized word ("avvaar", "koshttu", "viidiyo", "kiriyet") -> the English media word
_PHONETIC = (
    (re.compile(r"(?:a|aa|o|oo)(?:v{1,2}|f{1,2}|p{1,2}|hp|fp)(?:a|aa|e)?r(?:u)?"), "offer"),
    (re.compile(r"(?:p|k|b|g)(?:o|oo|aa)(?:s|sh)(?:t|d){1,2}(?:a|e|u)?(?:r|ar|er|ra)?u?"), "poster"),
    (re.compile(r"(?:v|b|w|p)(?:i|ee)(?:d|t|r){1,2}(?:i)?y?o{1,2}(?:v?a)?"), "video"),
    (re.compile(r"k(?:i|u)?r(?:i|ee)?y(?:e|ae|a)(?:t|d){0,2}(?:u)?"), "create"),
)
# words that make a sound-alike believable: a media request has an action, a second media word or a number
_MEDIA_CONTEXT = {"offer", "poster", "video", "create", "discount", "pannu", "pannunga", "podu", "podunga", "venum",
                  "reels", "banner", "make", "generate", "post", "percent", "biryani ku"}


def _phonetic(word: str) -> str | None:
    word = re.sub(r"(?<=கு)ப்$", "", word)                 # "காப்பிற்குப் போடு": the joining ப் of the next word
    hit = TA_MISHEARD.get(word)
    if hit:
        return hit
    for suf in ("க்கு", "கு"):                              # "அவ்வாருக்கு" -> offer
        if word.endswith(suf) and TA_MISHEARD.get(word[: -len(suf)]):
            return TA_MISHEARD[word[: -len(suf)]]
    rom = _romanize(word)
    for rx, eng in _PHONETIC:
        if rx.fullmatch(rom) or rx.fullmatch(re.sub(r"(?:u?kku|ku)$", "", rom)):
            return eng
    return None


def _media_guesses(text: str) -> dict[str, str]:
    """Misheard media words in a sentence {tamil word: english}, but only when the sentence reads as a media request:
    at least two media / action words in all (a sound-alike alone could be an ordinary Tamil word)."""
    words = _TA_WORD.findall(text or "")
    known = [(_ta_word(w) or "") for w in words]
    guesses = {w: g for w, k in zip(words, known) if not k for g in [_phonetic(w)] if g}
    context = sum(1 for k in known if k in _MEDIA_CONTEXT) + len(guesses) + bool(re.search(r"\d", text or ""))
    return guesses if guesses and context >= 2 else {}


def has_ta_loanword(text: str) -> bool:
    """True when Tamil-script text contains English words written in Tamil script ("ஆஃபர்", "சேல்ஸ்" ...)."""
    for w in _TA_WORD.findall(text or ""):
        if w in TA_LOANWORDS or any(w.endswith(s) and (w[: -len(s)] in TA_LOANWORDS or w[: -len(s)] + "்" in TA_LOANWORDS)
                                    for s, _ in _TA_SUFFIXES if len(w) > len(s) + 1):
            return True
    return bool(_media_guesses(text))


# ---------------------------------------------------------------- browser / Whisper voice mishearings (Tamil script)
# Spoken Tanglish that speech-to-text writes as different, real Tamil words. Each rule needs the words AROUND the
# misheard one ("செய்து" alone is the ordinary word "did"; only "செய்து ஆயிருக்கு" is "sales aayirukku"), so plain
# Tamil sentences are never rewritten.
_VC = lambda pairs: tuple((re.compile(rx), out) for rx, out in pairs)
# a sure sign of a mishearing (the words around it make it one)
VOICE_TRIGGERS = _VC((
    # "sales aayirukku sollu" -> "செய்து ஆயிருக்கும்னு சொல்லுவாஸ்டு"
    (r"(?:செய்து|சேல்ஸ்|சேல்)\s*(?=ஆயிருக்கு|ஆகிருக்கு|ஆச்சு)", "sales evlo "),
    (r"(?:செய்து|சேல்ஸ்|சேல்)\s*(?=எவ்வளவு|எவ்ளோ|எவ்வளோ)", "sales "),
    (r"சொல்லுவாஸ்டு|சொல்லுவாஸ்ட்|சொல்லுவாஸ்|சொல்லுவாஸா|சொல்லுபாஸ்", "sollu"),
    # "offer podalam entha maathiri" -> "ஆமாம் போடலாம் எந்த மாதிரியை"; "offer post" -> "ஆஃப் போஸ்ட்" / "ஆப் போஸ்ட்"
    (r"ஆமாம்\s*(?=போடலாம்\S*\s*எந்த\s*மாதிரி|போடலாமா\S*\s*எந்த\s*மாதிரி)", "offer "),
    (r"(?:ஆஃப்|ஆப்|ஆப்ப்|ஆஃபு|ஆபு)\s*(?=போஸ்ட்|போஸ்டர்|போஸ்ட)", "offer "),
    # "idea sollalam" -> "பாய் சொல்லலாம்" (a whole short sentence only: "பாய்" is also "mat" / "bye")
    (r"^\s*(?:ஐடியா|பாய்|ஐடியால்)\s*சொல்லலாம்\S*\s*$", "idea sollalam"),
    # "yaar yaar ellaam irukkaanga" -> "யார் யாரெல்லாம் அப்படியே காண் சொல்ல முடியுமா"
    (r"(?<=யாரெல்லாம்)\s*அப்படியே\s*காண்\S*", " irukkaanga list"),
))
# the rest of such a sentence (only after a trigger: alone these are ordinary Tamil words)
VOICE_FOLLOW = _VC((
    (r"ஆயிருக்கும்னு|ஆயிருக்குன்னு|ஆயிருக்கும்|ஆயிருக்கு", "aayirukku"),
    (r"போஸ்டர்\S*", "poster"), (r"போஸ்ட்\S*|போஸ்ட", "post"),
    (r"போடலாமா", "podalama"), (r"போடலாம்", "podalam"),
    (r"எந்த\s*மாதிரி\S*", "entha maathiri"),
    (r"ஐடியா\S*", "idea"),
    (r"யார்\s*யாரெல்லாம்", "yaar yaar ellaam"),
    (r"சொல்ல\s*முடியுமா\S*", "sollu"),
))


def repair_voice(text: str) -> str:
    """Known speech-to-text mishearings in Tamil script -> the Tanglish that was said:
        "செய்து ஆயிருக்கும்னு சொல்லுவாஸ்டு"            -> "sales aayirukku sollu"
        "ஆமாம் போடலாம் எந்த மாதிரியை"                  -> "offer podalam entha maathiri"
        "யார் யாரெல்லாம் அப்படியே காண் சொல்ல முடியுமா" -> "yaar yaar ellaam irukkaanga list sollu"
    Text with no such phrase comes back unchanged. When something was repaired, the rest of the sentence is written
    in Latin too, so it reads as one Tanglish sentence."""
    t = text or ""
    if not _TA_WORD.search(t):
        return t
    out = t
    for rx, rep in VOICE_TRIGGERS:
        out = rx.sub(rep, out)
    if out == t:
        return t
    for rx, rep in VOICE_FOLLOW:
        out = rx.sub(rep, out)
    out = _TA_WORD.sub(lambda m: _ta_word(m.group(0)) or _romanize(m.group(0)), out)
    return re.sub(r"\s{2,}", " ", out).strip()


# spoken verbs / fillers that are never part of a dish name ("Chicken Biryani Solren" -> "Chicken Biryani")
_SPOKEN_VERB = re.compile(
    r"\b(?:create|make|ready)\s+(?:panna|pannu|pannunga|pannidu|pannitu)\b|"
    r"\b(?:solren|solran|solluren|sollren|sollu|sollunga|solunga|pannu|pannunga|pannidu|panna|podu|podunga|"
    r"venum|vendum|kudu|kudunga|please|pls|plz)\b", re.I)
_SPOKEN_TAIL = re.compile(r"(?:\s+\b(?:da|di|bro|boss|sir|anna|ji|ok|okay)\b)+\s*$", re.I)


def clean_dish_name(name: str) -> str:
    """A dish name with trailing / stray spoken verbs and fillers taken out, before it is matched against the menu."""
    out = _SPOKEN_VERB.sub(" ", name or "")
    out = re.sub(r"\s+", " ", out).strip(" -,.")
    out = _SPOKEN_TAIL.sub("", " " + out).strip(" -,.")
    return out or (name or "").strip()


def from_tamil_script(text: str) -> str:
    """Tanglish spoken / written in Tamil script -> Latin Tanglish:
        "எனக்கு ஆஃபர் போஸ்ட் கிரியேட் பண்ணு" -> "enakku offer poster create pannu"
        "இன்னிக்கு சேல்ஸ் எவ்வளவு"           -> "inniku sales evlo"
    Only when the sentence has an English word in Tamil script: plain Tamil ("இன்று விற்பனை எவ்வளவு") is returned as
    it is, because the assistant reads (and answers) pure Tamil natively."""
    # Whisper sometimes writes the "f" sound with the Arabic letter ف inside a Tamil word ("ஆفர்" = ஆஃபர்)
    t = re.sub(r"ف", "ஃப", text or "")
    fixed = repair_voice(t)                  # known voice mishearings first ("செய்து ஆயிருக்கு" -> "sales evlo aayirukku")
    if fixed != t:
        out = fixed                          # already all Latin
    elif not _TA_WORD.search(t) or not has_ta_loanword(t):
        return text or ""
    else:
        guesses = _media_guesses(t)
        out = _TA_WORD.sub(lambda m: ("yen" if m.group(0) == "ஏன்" else (_ta_word(m.group(0)) or guesses.get(m.group(0)) or _romanize(m.group(0)))), t)
    # "offer post" / "post create pannu" spoken for a poster -> "poster"; a job post stays "job post"
    if not re.search(r"\b(job|jobs|vela|velai|hiring|vacancy)\b", out, re.I):
        out = re.sub(r"\b(offer|discount|dish|biryani|dosa|video)(\s+)post\b", r"\1\2poster", out, flags=re.I)
        out = re.sub(r"\bpost(\s+(?:create|make|podu|pannu|venum|ready))", r"poster\1", out, flags=re.I)
    else:
        out = re.sub(r"\bposter\b(?=\s+(?:podu|pannu|create|venum))", "post", out, flags=re.I) \
            if re.search(r"\b(job|jobs)\s+poster\b", out, re.I) else out
    out = re.sub(r"(\d)\s*percent\b", r"\1%", out)
    return re.sub(r"\s{2,}", " ", out).strip()


def terms(text: str) -> set[str]:
    """The canonical terms a question mentions: {"sales", "how much"} for "inniku galla evlo aachu"."""
    t = text or ""
    found = {_ALL_MAP[re.sub(r"\s+", " ", m.group(1).lower())] for m in _ALL_RX.finditer(t)}
    if _STAFF_PHRASE.search(t):
        found.add("staff")
    if _KURAI.search(t):
        found.add("discount")
    return found


# ---------------------------------------------------------------- typing typos + Tamil case suffixes
# Applied to EVERY message, inside a flow too (except while a new name / free text is being typed), before the
# intents, the flows and any menu / staff lookup:  "briyanikuu 20% offr vidoe" -> "biryani kuu 20% offer video".
_TYPO_GROUPS = {
    "video": "vidoe vedio vidio viedo vidieo videoo vidyo veedio vdeo vidoe vidao vedeo",
    "videos": "vidoes vedios vidios viedos",
    "poster": "postar postr pster postor posteer postre posetr poastr posterr poster postter postur",
    "posters": "postars postrs psters",
    "offer": "offr ofer offfer ofeer offere offar ofr offeer oofer ofeer offor",
    "offers": "offrs ofers offfers",
    "biryani": "briyani biriyani biriani byriani briani biryanni biriyaani briyaani brinji beriyani birani biryaani biriyni brayani",
    "chicken": "chiken chickn chikn chikken chicen chickan chiccken chikan chickem chikcen chiken",
    "masala": "masla masaala massala msala",
    "dosa": "dosai dosaa dhosa thosai dosha",
    "parotta": "parota porotta barotta purotta paratta parotaa parrota",
    "paneer": "panner panir paner",
    "mutton": "muton mutten muttan",
    "idli": "idly idlee iddli",
    "sambalam": "sambalm sambalum sambalaam sambhalam",
    "salary": "salry salery slary sallary salari selary",
    "attendance": "attendnce attendence attendace atendance attandance attendanse attendanc atendence attnedance",
    "pending": "pendng pendig pening pendin pendinng pemding pnding pendding",
    "bills": "bils billz bilss",
    "sales": "saels salse slaes saless",
    "staff": "staf stafff satff",
    "menu": "menue mneu meun",
    "interview": "intervew intreview interveiw intervieww intrview",
    "applicants": "aplicants applicnts applicats aplicants",
    "reviews": "reviws reveiws reivews reveiw",
    "create": "creat craete cerate crete creatte",
    "discount": "discont dicount discoutn",
    "today": "tody todya",
    "evlo": "evloo evlow evlu",
    "kaattu": "kaatu kaatt",
}
_TYPO: dict[str, str] = {bad: good for good, bads in _TYPO_GROUPS.items() for bad in bads.split() if bad != good}
_TYPO_RX = re.compile(r"(?<![\w-])(" + "|".join(sorted(map(re.escape, _TYPO), key=len, reverse=True)) + r")(?![\w-])", re.I)
# the words a suffix may be cut from: dishes / shop words everyone has (plus each vendor's own menu and staff names)
DISH_WORDS = {
    "biryani", "chicken", "mutton", "dosa", "idli", "parotta", "masala", "paneer", "fish", "prawn", "prawns", "egg",
    "veg", "gravy", "curry", "rice", "meals", "poori", "puri", "vada", "pongal", "tea", "coffee", "juice", "shawarma",
    "noodles", "fried", "kothu", "grill", "tandoori", "kebab", "chapati", "naan", "roti", "dum", "lassi", "halwa",
    "kurma", "korma", "omelette", "upma", "uttapam", "burger", "pizza", "sandwich", "momos", "soup", "falooda",
}
_SHOP_WORDS = {"video", "poster", "offer", "menu", "staff", "salary", "sales", "dish", "item", "bill", "bills"}
_SUFFIXES = ("ukkuu", "ukku", "kkuu", "kuu", "kku", "uku", "oda", "odu", "ku", "la", "le", "um", "ah", "aa")
_SUFFIX_WORD = re.compile(r"(?<![\w-])[A-Za-z]{5,}(?![\w-])")


def _cased(src: str, word: str) -> str:
    return word.capitalize() if src[:1].isupper() else word


def fix_typos(text: str, keep=()) -> str:
    """"vidoe" -> "video", "postar" -> "poster", "briyani" -> "biryani", "attendnce" -> "attendance" (whole words).
    keep: the vendor's own words (lower case) - a menu spelled "Chicken biriyani" keeps "biriyani"."""
    keep = set(keep or ())
    return _TYPO_RX.sub(lambda m: m.group(0) if m.group(0).lower() in keep else _cased(m.group(0), _TYPO[m.group(0).lower()]),
                        text or "")


def split_suffixes(text: str, vocab=()) -> str:
    """"briyanikuu" -> "biryani kuu", "Arunukku" -> "Arun ukku", "menula" -> "menu la": a Tamil case ending is cut
    only when what is left is a known dish / shop word or one of the vendor's own words (vocab: menu words, staff
    names, lower case) and the whole word is not itself known ("masala", "pannum", "Chandrakala" stay)."""
    known = DISH_WORDS | _SHOP_WORDS | set(vocab or ())

    def word(x: str) -> str | None:               # a known word, typos fixed (the vendor's own spelling kept)
        f = x if x in known else _TYPO.get(x, x)
        return f if f in known else None

    def parse(low: str, depth: int = 0) -> list[str] | None:
        """low as known words + one case ending: "briyanikuu" -> [biryani, kuu], "chikenbriyani" -> [chicken,
        biryani], "masaladosaikku" -> [masala, dosa, kku], "parottaa" -> [parotta] (a long vowel, not an ending)."""
        if word(low):
            return [word(low)]
        if depth > 2:
            return None
        for suf in _SUFFIXES:
            if low.endswith(suf) and len(low) - len(suf) >= 3:
                stem = low[: -len(suf)]
                if suf == "aa" and word(stem + "a"):
                    return [word(stem + "a")]                   # "parottaa", "dosaa": a stretched last vowel
                head = parse(stem, depth + 1)
                if head:
                    return head + [suf]
        for i in range(3, len(low) - 2):                         # two words typed together
            head = word(low[:i])
            if head:
                tail = parse(low[i:], depth + 1)
                if tail:
                    return [head] + tail
        return None

    def one(m: re.Match) -> str:
        w = m.group(0)
        low = w.lower()
        if low in known or low in _TYPO or low in _VOCAB_SET or low in _KEEP or low in _NEVER_SPLIT:
            return w
        parts = parse(low)
        if not parts or parts == [low]:
            return w
        return " ".join([_cased(w, parts[0])] + parts[1:])
    return _SUFFIX_WORD.sub(one, text or "")


# everyday words that start with a dish word: never cut ("naanum" = me too, not "naan um")
_NEVER_SPLIT = {"naanum", "naanga", "naange", "naane", "naanthan", "naandhan", "teacher", "teaching", "riceum"}


def clean_typing(text: str, vocab=()) -> str:
    """Typos first, then case endings, then typos again on what the endings left ("briyanikuu" -> "biryani kuu")."""
    return fix_typos(split_suffixes(fix_typos(text, vocab), vocab), vocab)


# a Tamil case ending standing alone after split_suffixes: never part of a dish or a person's name
SUFFIX_TOKEN = re.compile(r"^(?:ukkuu|ukku|kkuu|kuu|kku|uku|oda|odu|ku|la|le|um|ah|aa)$", re.I)


# ---------------------------------------------------------------- words the mic mishears, fixed for every message
# Latin (Tanglish typed or heard): (pattern, replacement). Only shapes that are never meant as written.
_VOICE_WORDS = [
    (r"\b(?:sels|sells|seles|saels|salse)\b", "sales"),                  # Chrome ta-IN: "sels evalo inniki"
    (r"\bsal[ae]r[ey]+\b|\bsalari\b", "salary"),
    (r"\bcook+u+\b", "cook"),
    (r"\b(?:aathigama|aadhigama|athigama|aathigam|aadhigam)\b", "adhigama"),       # "yaarlam aathigama leave"
    (r"\b(?:revanyoo|revenyu|revanyu|revenyoo|revanue|revenu|revnew)\b", "revenue"),
    (r"\bmerge(?=\s*(?:ku|kku|post|job|applicants?|vacancy|openings?|yaaru|yaru)\b)", "manager"),
    (r"\bsek\s+(panna|pannu|pannunga|pannalam|pannanum)\b", r"check \1"),
    (r"(\b(?:shop|kadai|store|business|hotel|restaurant)(?:\s+oda|\s+yoda)?\s+)nem\b", r"\1name"),
    (r"\b(?:redi|readi|reddy|readyaa|readya|ready\s*aa)\b", "ready"),
    # "veediyokkal", "vidiyo", "vediyo", "veedio" = video; "postar", "bostar", "posttar" = poster
    (r"\b(?!videos?\b)v[ie]{1,2}d[iey]{1,2}y?o\w*", "video"),
    (r"\b(?!posters?\b)[pb]ost+[ae]r\w*", "poster"),
    (r"^\s*ran\b(?=\s+(?:offer|poster|video|dish|item|discount))|\bran\b(?=\s+(?:offer|poster|video|discount)\b)", "oru"),
    (r"\bful\s+list\b", "full list"),
    (r"\bshow\s+aal\s+list\b", "show all list"),
    (r"\b(?:onkitta|unkiita|un\s+kitta)\b", "unkitta"),
    (r"\b(?:kekealm|kekalm|kekkalam|kekkanum|kekanum)\b", "kekalam"),
    (r"\bnera\s+van[td]hu\s+(?:saaptavanga|saptivgaa|saapduvaanga|saapdavanga|saptavanga)\b", "walkin"),
    (r"\bdine[\s-]?in\b", "walkin"),
    (r"\bethunai\b", "ethanai"),
    (r"\blisd\w*laam\b|\blist\w*laam\b|\blistellaam\b", "list ellaam"),
    (r"\blisd\w*|\blistt\w*|\blistai\w*|\blistu\b|\blistum\b", "list"),
    (r"\bkaami(?:nga|ngo|ga)?\b(?=\s*(?:enakku|enaku|ennaku|da|di|pa|pls|please|boss|bro)?\s*[.!?]*\s*$)", "kaattu"),
    (r"\bvaang?kitta\b|\bvaanga\s+kitta\b", ""),
    # "20 pasttej" / "20 parsandejnu" / "20 persent" -> "20%" ("20 pieces" stays)
    (r"\b(\d{1,2})\s*(?:percent\w*|per\s*cent|p[aeiou]?r?s?[a-z]{0,3}?(?:cent|sent|sant|sand|tej|tage)\w*)", r"\1%"),
    # "20 pasttej enna offer ready pannu": a filler "enna" between the value and "offer", not a question
    (r"(\d{1,2}\s*%)\s+enna\s+(?=offer)", r"\1 "),
]
_VOICE_WORDS_RX = [(re.compile(p, re.I), r) for p, r in _VOICE_WORDS]
# Tamil script heard from the mic
_VOICE_TA = [
    (r"(?<![\u0B80-\u0BFF])(?:மிக|இன்னிக்கு|இன்னைக்கு)\s*யாரால(?![\u0B80-\u0BFF])", "இன்று யார் வரவில்லை"),
    (r"(?<![\u0B80-\u0BFF])(?:செல்|சேல்)(?![\u0B80-\u0BFF])", "சேல்ஸ்"),
    (r"((?:எவ்வளவு|இன்னைக்கு|இன்று)\s*)சேலை", r"\1சேல்ஸ்"),
    (r"சேலை(?=\s*(?:இருக்கு|எவ்வளவு|ஆச்சு|ஆகி))", "சேல்ஸ்"),
    (r"((?:போன|இந்த|அந்த|முந்தின)\s*)மாஸ்(?!\S)", r"\1மாசம்"),
    (r"ஆஃபோர்ட்\S*|ஆபோர்ட்\S*|ஆஃப்போர்ட்\S*", "ஆஃபர்"),
    (r"சடாஃப்|ஸ்டாப்ஃ|சுடாஃப்", "ஸ்டாஃப்"),
    (r"சேன்ஸ்|சேல்ஸ\b|சேல்ச்", "சேல்ஸ்"),
    (r"அதைகமா|அதிகமாக", "அதிகமா"),
    (r"(?:ஷார்|சார்)\s*(?:லிஸ்ட்|லீஸ்|லிஸ்)\S*", "ஷார்ட்லிஸ்ட்"),
    (r"அப்பிலை|அப்பளை", "அப்ளை"),
    (r"செய்ற\s+வங்\S*", "செய்றவங்க"),
    (r"ஆனவங்கு", "ஆனவங்க"),
    (r"அட்ரஸ்ட்|அட்ரெஸ்\S*", "அட்ரஸ்"),
    (r"(?:என்னைக்கு|இனைக்கு)(?=\s*(?:எவ்வளவு|யார்|யாரு|சேல்ஸ்|எத்தனை|லீவு))", "இன்னைக்கு"),
    (r"எந்த\s+மாசம்(?=\s*எவ்வளவு)", "இந்த மாசம்"),
    (r"சஜெஷன்\S*|சஜஷன்\S*|சஜேஷன்\S*", "suggestion"),
    # "வந்தவங்க லிஸ்ட்ட காமி" heard as "வந்த உங்க லிஸ்ட்ட கம்மி"
    (r"^\s*(?:நீங்க|நீ)\s+(?=வந்தவங்க|வந்த\s+உங்க)", ""),
    (r"வந்த\s+உங்க(?=\s+லிஸ்ட்)", "வந்தவங்க"),
    (r"(லிஸ்ட்\S*\s+)கம்மி(?![^\s.?!])", r"\1காமி"),
    (r"டிஃப்ரெண்ட்\S*|டிஃபரன்ஸ்\S*|டிஃப்ரன்ஸ்\S*|டிபரன்ஸ்\S*|வித்தியாசம்", "வித்தியாசம்"),
    (r"(?:நான்\s+)?மணி\s*லிஸ்ட்\S*\s*கம்பி", "மெனு லிஸ்ட் காமி"),
    (r"மணி\s*லிஸ்ட்\S*", "மெனு லிஸ்ட்"),
    (r"(?<=\s)கம்பி(?![^\s.?!])", "காமி"),
    (r"கேட்கணும்|கேக்கலாம்|கேக்கணும்", "கேட்கலாம்"),
    (r"உன்\s+கிட்ட", "உன்கிட்ட"),
    (r"ஏன்\s*இச்செயலாள\s*கடவி\s*வா\??", "ஏன் இன்னைக்கு சேல்ஸ் இல்ல?"),
    (r"கொய்ஸ்ட்டின்ஸ்|கொயஸ்டின்ஸ்|கொஸ்டின்ஸ்", "கேள்விகள்"),
    (r"என்னென்னு", "என்னென்ன"),
    (r"(?:நான்\s+)?உங்?க\s*கிட்ட\s*என்னென்ன\??", "நான் உன்கிட்ட என்னென்ன கேட்கலாம்?"),
    (r"உன்\s*கிட்ட\s*நான்\s*கேட்கவும்", "நான் உன்கிட்ட என்னென்ன கேட்கலாம்?"),
    (r"எக்ஸ்பென்ஸ்\S*", "expenses"),
    (r"வியூஸ்", "views"),
    (r"ரேட்(?![\u0B80-\u0BFF])", "rate"),
    (r"லீவ்(?![\u0B80-\u0BFF])", "லீவ்"),
    (r"வீடியோ\s*எப்படி\s*கிரியேட்\s*பண்ணலாம்\??", "offer video create pannu"),
    (r"வீடியோவும்\s*கிரியேட்\s*பண்ணு", "offer video create pannu"),
    (r"சாப்பிடுவாங்க", "சாப்பிட்டவங்க"),
    (r"எத்தனை\s*பேருக்கா", "எத்தனை பேரு"),
    (r"(?:நீங்க\s+)?நேரா\s*வந்து\s*சாப்பிட்டவங்க\S*", "நேரில்"),
    (r"ஆன்லைன்ல\s*ஆர்டர்\s*பண்ணவங்க\S*", "ஆன்லைன் ஆர்டர்"),
]
_VOICE_TA_RX = [(re.compile(p), r) for p, r in _VOICE_TA]


# Tamil shop words: a heard word that SOUNDS like one of these (ர/ற, ல/ள/ழ, ந/ன/ண, ச/ஸ/ஷ, short/long vowels mixed
# up by the recogniser) is written the way the assistant knows it. "கடை எப்போ திரக்கும்" -> "திறக்கும்".
TA_SHOP_WORDS = """இன்னைக்கு நேத்து எவ்வளவு எத்தனை சேல்ஸ் விற்பனை வியாபாரம் ஸ்டாஃப் ஊழியர்கள் வேலை செய்றவங்க லிஸ்ட்
காட்டு சொல்லு யார் யாரு வரல வந்திருக்காங்க லீவு போஸ்ட் ஆஃபர் மெனு விலை என்ன கடை திறக்கும் அட்ரஸ் பிளான் முடியும்
வெரிஃபை ஆயிடுச்சா ஃபாலோவர்ஸ் சம்பளம் பாக்கி பெண்டிங் பில் பில்ஸ் கேஷ் யுபிஐ ரிவ்யூ மோசமான ரேட்டிங் அதிகமா கம்மியா
விக்குது மாசம் இந்த போன இப்போ இருக்கு இருக்காங்க பிரியாணி சிக்கன் எப்போ அப்ளை பண்ணவங்க ஷார்ட்லிஸ்ட் ஆனவங்க பேர்
வாக் டிஷ் உணவு அட்டெண்டன்ஸ் ரிப்போர்ட் கம்பேர் பண்ணு வருகை நிலுவை முகவரி நேரம் பெயர் ரிவ்யூக்கள்
முடியுதா புரியுதா புரிஞ்சுதா புரிஞ்சுக்க தப்பு தப்பா காமி வந்தவங்க""".split()


def _ta_key(w: str) -> str:
    k = w
    for a, b in (("ஆ", "அ"), ("ஈ", "இ"), ("ஊ", "உ"), ("ஏ", "எ"), ("ஓ", "ஒ"), ("ஃப", "ப"), ("ற", "ர"), ("ள", "ல"), ("ழ", "ல"), ("ண", "ந"), ("ன", "ந"), ("ஸ", "ச"), ("ஷ", "ச"),
                 ("ஜ", "ச"), ("ா", ""), ("ீ", "ி"), ("ூ", "ு"), ("ே", "ெ"), ("ோ", "ொ"), ("ை", "ெ"), ("ௌ", "ொ"),
                 ("்", "")):
        k = k.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", k)                 # "கம்மியா" / "கமியா"


_TA_KEYS = {}
for _w in TA_SHOP_WORDS:
    _TA_KEYS.setdefault(_ta_key(_w), _w)


def _one_off(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1 or a == b:
        return a == b
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    s, l = (a, b) if len(a) < len(b) else (b, a)
    return any(l[:i] + l[i + 1:] == s for i in range(len(l)))


def tamil_sound_fix(text: str) -> str:
    """Each Tamil word not already a shop word, but sounding like one, becomes that shop word."""
    known = set(TA_SHOP_WORDS)

    def fix(m: re.Match) -> str:
        w = m.group(0)
        if w in known or len(w) < 4:                     # "என்" (my) is never "என்ன" (what)
            return w
        k = _ta_key(w)
        if k in _TA_KEYS:
            return _TA_KEYS[k]
        if len(k) >= 6:                                  # short words only exactly: "சாம்பார்" is never "சம்பள"
            near = [v for kk, v in _TA_KEYS.items() if len(kk) >= 6 and kk[0] == k[0] and _one_off(k, kk)]
            if len(near) == 1:
                return near[0]
        return w
    return re.sub(r"[\u0B80-\u0BFF]+", fix, text or "")


def fix_voice_words(text: str) -> str:
    """'chicken biryani poster redi pannu' -> '... ready pannu', 'ran offer podalaam' -> 'oru offer podalaam',
    'staff lisdlaam kaami' -> 'staff list ellaam kaattu', 'இன்னைக்கு எவ்வளவு சேலை' -> '... சேல்ஸ்'."""
    t = text or ""
    for rx, rep in _VOICE_WORDS_RX:
        t = rx.sub(rep, t)
    for rx, rep in _VOICE_TA_RX:
        t = rx.sub(rep, t)
    t = tamil_sound_fix(t)
    return re.sub(r"\s{2,}", " ", t).strip()


# ---------------------------------------------------------------- spoken offers
# The mic writes English offer words in Tamil script or by sound: "டுவெண்ட்டி பர்சன்ட்", "duventti parsand of",
# "பை ஒன் கெட் ஒன்", "அம்பது ரூபாய் ஆஃப்". spoken_offer() turns them into "20 percent off", "buy 1 get 1", "50 rupees off".
_NUM_WORDS = [
    (r"(?:twenty|tw?wenty|duvent+i|tuvent+i|டுவெண்ட்டி|டுவெண்டி|ட்வெண்டி|ட்வென்டி|டுவென்டி)\s*(?:five|faiv|ஃபைவ்|பைவ்)", "25"),
    (r"(?:fifteen|fiftee?n|ஃபிஃப்டீன்|பிப்டீன்|ஃபிப்டீன்)", "15"),
    (r"(?:twenty|tw?wenty|duvent+i|tuvent+i|டுவெண்ட்டி|டுவெண்டி|ட்வெண்டி|ட்வென்டி|டுவென்டி)", "20"),
    (r"(?:thirty|therti|thert+i|தேர்ட்டி|தர்ட்டி|தேர்டி)", "30"),
    (r"(?:forty|fourty|ஃபோர்ட்டி|போர்ட்டி)", "40"),
    (r"(?:fifty|fifti|ஃபிஃப்டி|பிஃப்டி|பிப்டி|ஃபிப்டி|ambathu|ambadhu|அம்பது|ஐம்பது)", "50"),
    (r"(?:ten|டென்|pathu|paththu|பத்து)", "10"),
    (r"(?:irubathu|irupathu|இருபது)", "20"),
    (r"(?:muppathu|முப்பது)", "30"),
    (r"(?:five|ஃபைவ்|அஞ்சு)", "5"),
    (r"(?:one|ஒன்|ஒண்ணு|onnu)", "1"),
    (r"(?:two|டூ|ரெண்டு)", "2"),
]
_UNIT = r"(?=\s*(?:%|percent\w*|per\s*cent|sath[ae]v\w*|sadh[ae]v\w*|pa?r?s[ae]n\w*|பர்ச\S*|பெர்ச\S*|சதவீத\S*|rs\b|rupees?|roobai|rubai|rupa\w*|ரூபாய்\S*|ரூ|off|of\b|ஆஃப்|ஆப்|get|கெட்|free|ஃப்ரீ|\d))"
_NUM_RX = [(re.compile(rf"(?<![\w\u0B80-\u0BFF]){p}(?![\w\u0B80-\u0BFF]){_UNIT}", re.I), n) for p, n in _NUM_WORDS]
_SPOKEN_OFFER = [(re.compile(a, re.I), b) for a, b in [
    (r"(?:பை|buy|bai)\s*(?:one|ஒன்|ஒண்ணு|1)\s*(?:கெட்|get|ket)\s*(?:one|ஒன்|ஒண்ணு|1)(?:\s*(?:ஃப்ரீ|ப்ரீ|free))?", "buy 1 get 1"),
    (r"(?:பை|buy|bai)\s*(\d+)\s*(?:கெட்|get|ket)\s*(\d+)(?:\s*(?:ஃப்ரீ|ப்ரீ|free))?", r"buy \1 get \2"),
    (r"(?:ஒண்ணு|ஒன்னு|onnu|1)\s*(?:வாங்கினா|வாங்குனா|vaanginaa?|vaangunaa?)\s*(?:ஒண்ணு|ஒன்னு|onnu|1)\s*(?:ஃப்ரீ|ப்ரீ|இலவசம்|free)", "buy 1 get 1"),
    (r"பர்சன்டேஜ்|பர்சன்ட்|பர்சென்ட்|பெர்சன்ட்|p[ae]rs[ae]nd\w*|p[ae]rs[ae]nt\w*", "percent"),
    (r"\b(?:sath[ae]v\w*|sadh[ae]v\w*)", "percent"),
    (r"\bmunnoorup(?:aa?|aykku|ayku)\b", "300 rupees"),
    (r"\b(?:munnooru|munnoru)\b|முன்னூறு", "300"),
    (r"\b(?:iranoonrup|iranoorup|irunoorup)(?:aa?|aykku|ayku)\b", "200 rupees"),
    (r"\b(?:iranoonru|iranooru|irunooru)\b|இருநூறு", "200"),
    (r"\b(?:naanoorup|naanurup)(?:aa?|aykku|ayku)\b", "400 rupees"),
    (r"\bnaanooru\b|நானூறு", "400"),
    (r"\b(?:ainoorup|ayinoorup)(?:aa?|aykku|ayku)\b", "500 rupees"),
    (r"\b(?:ainooru|ayinooru)\b|ஐநூறு", "500"),
    (r"\bnoorup(?:aa?|aykku|ayku)\b", "100 rupees"),
    (r"\bnooru\b|நூறு", "100"),
    (r"ரூபாய்|roobai|rubai|rupaykku|rupayku|rupaa|roopaa|roopa", "rupees"),
    (r"ஆஃப்|ஆப்(?![\u0B80-\u0BFF])", "off"),
]]


def spoken_offer(text: str) -> str:
    """Spoken offer words -> plain ones the offer parsers read ("duventti parsand of" -> "20 percent off")."""
    t = text or ""
    for _ in range(2):                       # "buy one get one": both numbers, then the buy/get rule
        for rx, n in _NUM_RX:
            t = rx.sub(n, t)
    for rx, rep in _SPOKEN_OFFER:
        t = rx.sub(rep, t)
    return re.sub(r"\b(\d+)\s+percent\s+of\b\.?", r"\1 percent off", t, flags=re.I)
