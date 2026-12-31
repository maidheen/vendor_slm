"""Casual talk that must never reach the data intents (any of the 5 agents):

  "yaaru daa nee", "un peru enna"           -> who this agent is (never the shop name / attendance)
  "HR manager kitta pesnum", "... vara sollu" -> hand over to that AI manager (never phone privacy / posts / jobs)
  "HR manager vara sollu post podanum"     -> hand over to HR and start a new job post there
  "job post podanum" (outside HR)           -> HR starts a new job post (never the list of jobs)
  "post podanum" inside HR                  -> a new job post (not Marketing's posts)
"""
import re

import language as L

_FILL = r"(?:daa|da|di|dei|bro|boss|machan|macha|pa|ma|appo|sollu|nu)"
IDENTITY_RE = re.compile(
    r"\b(?:yaar\w*|yaru|yar)\s+(?:" + _FILL + r"\s+){0,2}(?:nee|ne|nii|neenga|ninga)\b|"
    r"\b(?:nee|ne|neenga)\s+(?:" + _FILL + r"\s+){0,2}(?:yaar\w*|yaru)\b|"
    r"\b(?:un|unn|unnoda|unga|ungaloda|your)\s+(?:peru|peyar|peyaru|name)\s*(?:enna\w*|ena|yenna|what|sollu\w*|\?|$)|"
    r"\bwho\s+are\s+you\b|\bwhat(?:'s|\s+is)\s+your\s+name\b|"
    r"நீ\s*யார்|நீங்க\s*யார்|யார்\s*நீ|உன்\s*பேர்|உங்க\s*பேர்|உன்னோட\s*பேர்", re.I)

_ROLE_WORDS = [("hr", r"hr|h\.?\s?r|எச்\s?ஆர்"), ("admin", r"admin|அட்மின்"),
               ("marketing", r"marketing|market|sales|மார்க்கெட்டிங்"),
               ("accounting", r"accounts?|accounting|account|அக்கவுண்ட்\S*"),
               ("secretary", r"secretary|secretery|pa|செகரட்டரி")]
_MGR = r"(?:manager\w*|maneger\w*|manejar\w*|mgr|மேனேஜர்\S*)"
_TALK = (r"(?:kitta|kooda|kitte|kita|ta|aa?|ah|ai|ku|kku)?\s*(?:ippo\s+)?"
         r"(?:pes\w*|pesa\w*|vara\s*soll?\w*|varach\w*|vara\s+sol\w*|vara\s+venum|koopd\w*|koopt\w*|kupd\w*|kooptu\w*|"
         r"connect\w*|maathu\w*|maatthu\w*|transfer\w*|anupp\w*|பேச\S*|வர\s*சொல்லு\S*|கூப்பிடு\S*)")
_TALK_EN = r"(?:talk|speak|connect\s+me)\s+(?:to|with)\s+(?:the\s+|my\s+)?"
JOB_RE = re.compile(r"\b(?:job|velai|vela|velaikku|jaa?k+|jaa?[pb]\w*)\s*pos[dt]\w*|\b(?:hire|hiring|aal\s+edukk?\w*|aal\s+venum)\b|ஜாப்\s*போஸ்ட்|வேலைக்கு\s*ஆள்", re.I)
# B3: inside HR, only a bare "post podanum" (no dish / offer words) means a job post
LOOSE_POST_RE = re.compile(r"^\W*(?:(?:oru|pudhu|puthu|new|ippo|boss|naan|naa|nan|enakku|seri|sari|ok|okay|நான்|சரி|ஒரு|புது|இப்ப)\s+){0,4}"
                           r"(?:pos[dt]\w*|போஸ்ட்\S*)\s*(?:pod\w*|pott\w*|போட\S*|போடு\S*)", re.I)   # nothing named before "post"
BARE_POST_RE = re.compile(r"^\W*(?:(?:oru|pudhu|puthu|new|ippo|boss|naan|naa|enakku)\s+){0,3}post\s+(?:podanum|podu\w*|poda\s+venum|"
                          r"podalaam\w*|pottu\w*|create\w*)(?:\s+(?:da|boss|please|pls|ippo))*\W*$|^\W*போஸ்ட்\s*போட\S*\W*$", re.I)
POST_RE = re.compile(r"\bpost\s+(?:podanum|podu\w*|poda\s+venum|podalaam\w*|pottu\w*|panna\w*|create\w*)|போஸ்ட்\s*போட\S*", re.I)
NEW_JOB_RE = re.compile(r"\b(?:job|velai)\s*post\s+(?:podanum|poda\s+venum|podalaam\w*|podu\w*|pottu\w*|create\w*|new|venum)\b|"
                        r"\b(?:pudhu|puthu|new)\s+job\s*post\b|ஜாப்\s*போஸ்ட்\s*போட\S*|"
                        r"\b(?:jaa?k+|jaa?[pb]\w*)\s*pos[dt]\w*\s+(?:pod\w*|pott\w*|venum)", re.I)   # STT: "jaakkposd podanum"
_OFFERISH = re.compile(r"\b(?:offer|poster|video|reel|insta\w*|facebook|discount|menu)\b|ஆஃபர்|போஸ்டர்|வீடியோ", re.I)


def wanted_manager(text: str) -> str | None:
    """The AI manager the vendor asks to talk to, or None."""
    t = text or ""
    for role, words in _ROLE_WORDS:
        w = r"(?:" + words + r")"
        if re.search(r"(?<![\w])" + w + r"\s+" + _MGR + r"\s*" + _TALK, t, re.I) \
                or re.search(r"(?<![\w])" + w + r"\s*-?\s*(?:kitta|kooda|ku|kku|a|aa|ah|ai)\s+(?:ippo\s+)?"
                             r"(?:pes\w*|vara\s*soll?\w*|koopd\w*|koopt\w*)", t, re.I) \
                or re.search(_TALK_EN + w + r"\s+" + _MGR, t, re.I):
            if role == "secretary" and not re.search(r"secretary|secretery|செகரட்டரி", t, re.I):
                continue
            return role
    return None


def identity(role: str, lang: str) -> str:
    name = L.ROLE_NAMES.get(role, L.ROLE_NAMES["secretary"])
    tail = {"secretary": ("I'm your shop's assistant - ask me anything!", "உங்க கடைக்கு உதவியாளரா இருக்கேன்!",
                          "unga kadaikku udhaviyaalaraa irukken!"),
            "hr": ("hiring and staff attendance are all with me!", "ஆள் எடுக்குறது, ஸ்டாஃப் அட்டென்டன்ஸ் எல்லாம் என்கிட்ட!",
                   "aal edukkuradhu, staff attendance ellaam en kitta!"),
            "admin": ("menu, shop details and reviews are all with me!", "மெனு, கடை டீடெயில்ஸ், ரிவ்யூஸ் எல்லாம் என்கிட்ட!",
                      "menu, kadai details, reviews ellaam en kitta!"),
            "marketing": ("offers, posters and videos are all with me!", "ஆஃபர், போஸ்டர், வீடியோ எல்லாம் என்கிட்ட!",
                          "offer, poster, video ellaam en kitta!"),
            "accounting": ("bills, orders and salaries are all with me!", "பில், ஆர்டர், சம்பளம் எல்லாம் என்கிட்ட!",
                           "bill, order, salary ellaam en kitta!")}.get(role if role in L.ROLE_NAMES else "secretary")
    if role == "sales":
        tail = ("offers, posters and videos are all with me!", "ஆஃபர், போஸ்டர், வீடியோ எல்லாம் என்கிட்ட!", "offer, poster, video ellaam en kitta!")
    en_name, tg_name = name[L.EN], name[L.TANGLISH]
    ta_name = "Personal Secretary" if role == "secretary" else name[L.TA]
    if lang == L.EN:
        return f"Hello boss! I'm your Ziddu {en_name} — {tail[0]}"
    if lang == L.TA:
        return f"வணக்கம் பாஸ்! நான் உங்க ஜிட்டு {ta_name} — {tail[1]}"
    return f"Vanakkam boss! Naan unga Ziddu {tg_name} — {tail[2]}"


def handoff(target: str, lang: str) -> str:
    name = L.ROLE_NAMES[target]
    return {L.EN: f"Sending you to the {name[L.EN]} now, boss!",
            L.TA: f"இதோ {name[L.TA]}கிட்ட அனுப்பிடுறேன் பாஸ்!"}.get(lang, f"Idho {name[L.TANGLISH]} kitta anuppidren boss!")


def here(role: str, lang: str) -> str:
    name = L.ROLE_NAMES.get(role, L.ROLE_NAMES["secretary"])
    return {L.EN: f"I'm right here, boss — your {name[L.EN]}. Tell me what you need!",
            L.TA: f"நான் இங்கயே இருக்கேன் பாஸ் — உங்க {name[L.TA]}. என்ன வேணும்னு சொல்லுங்க!"}.get(
        lang, f"Naan inga dhaan irukken boss — unga {name[L.TANGLISH]}. Enna venum nu sollunga!")


# "naalaikku reminder vei", "remind me at 10": there is no reminder store in this project - say so, never pretend
REMIND_SET_RE = re.compile(r"\b(?:reminder|remainder|remaindar|alarm)\s+(?:\w+\s+){0,2}(?:vei\w*|vai\w*|podu\w*|set\w*|pannu\w*|create\w*|add\w*)\b|"
                           r"\b(?:set|create|add)\s+(?:a\s+)?(?:reminder|alarm)\b|\bremind\s+me\b|"
                           r"(?:ரிமைண்டர்|நினைவூட்ட\S*)\s*(?:\S+\s+){0,2}(?:வை\S*|போடு\S*|செட்\S*)", re.I)


def no_reminders(lang: str) -> str:
    return {L.EN: "Sorry boss, I can't set reminders yet - there's no reminder feature in Ziddu so far. "
                  "Ask me for today's summary any time and I'll tell you what's pending.",
            L.TA: "சாரி பாஸ், ரிமைண்டர் வைக்கிற வசதி இன்னும் ஜிட்டுல இல்ல. "
                  "இன்னைக்கு என்ன பெண்டிங்னு எப்ப வேணாலும் கேளுங்க, சொல்றேன்."}.get(
        lang, "Sorry boss, reminder vekkura vasathi innum Ziddu la illa. Inniku enna pending nu eppo venaalum kelunga, solren.")


def route(role: str, text: str, lang: str, identity_ok: bool = True):
    """(answer, switch_to, switch_question) / ("REWRITE", None, new_question) / None."""
    t = text or ""
    role = "marketing" if role == "sales" else role
    if REMIND_SET_RE.search(t):
        return no_reminders(lang), None, None
    target = wanted_manager(t)
    if target:
        job = target == "hr" and (JOB_RE.search(t) or (POST_RE.search(t) and not _OFFERISH.search(t)))
        if target == role:
            return ("REWRITE", None, "job post podu") if job else (here(role, lang), None, None)
        return handoff(target, lang), target, ("job post podu" if job else "vanakkam")
    if identity_ok and IDENTITY_RE.search(t) and len(t.split()) <= 9 \
            and not re.search(r"\b(?:forget|change|remove|vendaam|vendam|venam|venaam|maathu\w*|vekk\w*|vaikk\w*|vachu\w*|call\s+you|give\s+you)\b|வேண்டாம்|வேணாம்|மாத்து", t, re.I):
        return identity(role, lang), None, None
    if NEW_JOB_RE.search(t) and not _OFFERISH.search(t):
        if role == "hr":                         # "ஜாப் போஸ்ட் போடணும்": HR's own job post, read as Tanglish
            if L.TAMIL_SCRIPT_RE.search(t):      # keep the Tamil words (the role "வெயிட்டர்" is read from them)
                return "REWRITE", None, "job post podu " + t
            if not re.search(r"\b(?:job|post|velai)\b", t, re.I):
                return "REWRITE", None, "job post podu"   # STT spelling ("jaakkposd podanum"): HR reads the plain words
            return None
        return handoff("hr", lang), "hr", t
    if role == "hr" and BARE_POST_RE.search(t):
        return "REWRITE", None, "job post podu"
    if role == "hr" and LOOSE_POST_RE.search(t) and not _OFFERISH.search(t) and not re.search(
            r"\b(?:views?|likes?|shares?|result\w*|evlo|ethana|insta\w*)\b|எத்தனை|எவ்வளவு|லைக்", t, re.I):
        return "REWRITE", None, "job post podu"      # HR tab: "போஸ்ட்டு போடலான்னு கேட்டேன்" is a job post, not a poster
    return None
