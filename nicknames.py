"""Names the vendor gives an assistant ("your name is Lov"). Kept in a small JSON file, never in the database.
One name per vendor and tab. SLM_NAMES_FILE can point somewhere else (the tests use their own file)."""
from __future__ import annotations
import json
import os
import re
import threading

_LOCK = threading.Lock()
_STOP = {"a", "an", "the", "for", "you", "your", "u", "not", "is", "if", "my", "me", "name", "to", "and", "so", "nu", "peru", "peyar",
         "it", "this", "that", "be", "now", "please", "pls", "ok", "okay", "secretary", "manager", "business", "shop", "kadai",
         "enna", "yenna", "what", "who", "yaaru", "என்ன", "யார்", "ena", "inna", "edhu", "ethu", "pora", "vendum", "venum", "yaar", "sollu", "theriyuma", "illa", "vendaam", "venam"}


def _path() -> str:
    return os.environ.get("SLM_NAMES_FILE") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "assistant_names.json")


def _load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(vendor_id, role: str) -> str | None:
    if vendor_id is None:
        return None
    return _load().get(f"{vendor_id}:{role}")


def set_name(vendor_id, role: str, name: str | None) -> None:
    with _LOCK:
        data = _load()
        key = f"{vendor_id}:{role}"
        if name:
            data[key] = name
        else:
            data.pop(key, None)
        path = _path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)


# Tanglish spellings of "your" / "to you": onudya, onnudya, undya, unoda, unnoda, ungaloda / unakku, onukuu, unaku ...
POSS = r"(?:[ou]n+[uao]?d(?:ai|a|ay|ey|y)?y?a|[ou]n+oda|ungal\w*|unga)"
YOUK = r"(?:[ou]n+[aui]?k*u+|ungalukk?u+)"
_W = r"([A-Za-z\u0B80-\u0BFF][\w\u0B80-\u0BFF'-]{1,19})"
# the latest, most explicit wording wins: "say my name is Love" > "your name is Lov" > "give you a name Lov" / "Lov nu peru"
_PATTERNS = [
    re.compile(rf"\bsay\s+(?:that\s+)?(?:my\s+name\s+is|i\s+am|i'?m)\s+{_W}", re.I),
    re.compile(rf"\byour\s+name\s+(?:is|will\s+be|should\s+be|=|:)\s+{_W}", re.I),
    re.compile(rf"\b(?:call\s+you|name\s+you|rename\s+you(?:\s+to)?|give\s+you\s+(?:a\s+|the\s+)?name|give\s+(?:a\s+)?name\s+(?:to|for)\s+you|"
               rf"change\s+your\s+name\s+to|set\s+your\s+name\s+(?:to|as))\s+(?:as\s+|is\s+)?{_W}", re.I),
    re.compile(rf"\b(?:{YOUK}|{POSS}|un|ini)\s+(?:peru|peyar|per|name)\s+(?:(?:is|=|:|dhaan|than|thaan|ini|inime)\s+)?{_W}", re.I),
    # "naa onukuu lov name vaikurura": the name comes before "name vai..."
    re.compile(rf"\b{_W}\s+(?:(?:nu|nnu|apdinu|endru|enra|nra)\s+)?(?:oru\s+)?(?:name|peru|peyar|per)\s+(?:vai|vaik|vaikk|vek|vekk|vach|vacch|podu|kudu|set|keep|give)\w*", re.I),
    re.compile(rf"\b{_W}\s+(?:nu|apdinu|endru|enru|nnu)\s+(?:dhaan\s+|than\s+)?(?:peru|peyar|per|name)\b", re.I),
    re.compile(rf"(?:உன்|உனக்கு|உங்கள்|உங்களுக்கு|உன்னுடைய|உங்களுடைய)\s*(?:பெயர்|பேரு|பேர்)\s+{_W}", re.I),
    re.compile(rf"{_W}\s*(?:என்று|என|னு|ன்னு)\s*(?:பெயர்|பேரு|பேர்)", re.I),
]
_VERB = re.compile(r"(vekk|vaikk|vaik|veik|vek|vacch|vach|vai|maath|maatt|kudu|kodu|podu|sollu|change|fix|set|give|pora|poren|poga|"
                   r"வை|வைக்|மாற்|கொடு|சொல்)\w*", re.I)    # "peru vekkalaama" asks, it is not a name    # "peru vekkalaama" asks, it is not a name
_VERBS = r"(fix|give|change|set|keep|put|call|rename|vekk\w*|vaikk\w*|vaik\w*|veik\w*|vacch\w*|vach\w*|maath\w*|maatt\w*)"
_ASKS_NAME = re.compile(rf"\b{_VERBS}\b.*\b(name|peru|peyar|per)\b|\b(name|peru|peyar)\b.*\b{_VERBS}\b|(பெயர்|பேர்|பேரு)\s*(வை|மாற்)|"
                        r"(வை|மாற்)\w*.*(பெயர்|பேர்)", re.I)
_YOU = re.compile(rf"\b(you|your|u|{YOUK}|{POSS}|un|nee|neenga|ni|ini|inimel|inime)\b|உனக்கு|உங்களுக்கு|உன்|உங்கள்|உங்களுடைய|உன்னுடைய", re.I)
TANGLISH_YOU = re.compile(rf"\b({YOUK}|{POSS}|nee|neenga|peru|peyar|vaik\w*|vaikk\w*|vekk\w*|pora|poren|naa|naan|dhaan|thaan|nu)\b", re.I)
_FORGET = re.compile(r"\b(forget|remove|delete|reset|clear|vendaam|venam)\b.*\b(your\s+)?(name|peru|peyar|nickname)\b|"
                     r"\b(name|peru|peyar)\b.*\b(forget|remove|reset|vendaam|venam)\b", re.I)


def parse(text: str):
    """-> ("set", name) | ("forget", None) | ("ask", None) | None. Only for messages about the assistant's own name."""
    if not _YOU.search(text) and not re.search(r"\bsay\s+my\s+name\b", text, re.I):
        return None
    if _FORGET.search(text) and not any(p.search(text) for p in _PATTERNS[:2]):
        return ("forget", None)
    best = None
    for p in _PATTERNS:
        for m in p.finditer(text):
            w = m.group(1).strip("'-")
            if w.lower() not in _STOP and not w.isdigit() and not _VERB.fullmatch(w) and not re.fullmatch(rf"{YOUK}|{POSS}|naa|naan|nan|oru|pudhu|new|nalla", w, re.I) and (best is None or m.start() > best[0] or p is _PATTERNS[0]):
                if best is None or best[2] != 0 or p is _PATTERNS[0]:
                    best = (m.start(), w, _PATTERNS.index(p))
        if best is not None and best[2] == 0:
            break
    if best:
        name = best[1]
        return ("set", name[0].upper() + name[1:] if name.isascii() else name)
    if _ASKS_NAME.search(text):
        return ("ask", None)
    return None


# "onudya name enna", "unakku enna peru", "un peru sollu": the assistant's own name is asked
ASKS_MY_NAME = re.compile(rf"\s*(?:(?:{POSS}|{YOUK}|un|unga)\s+(?:peru|peyar|per|name)\s*(?:enna|ena|yenna|sollu|enna\s+sollu)?|"
                          rf"(?:{YOUK})\s+(?:enna|ena|yenna)\s+(?:peru|peyar|per|name)|(?:peru|name)\s+enna\s+(?:{POSS}|{YOUK}))\s*[?.!]*\s*", re.I)
_NOT_A_NAME = re.compile(r"\s*(no|nope|illa|vendaam|venam|venda|cancel|skip|ok|okay|sari|hi|hello|thanks?|thank you|nandri|enna|what|\?)\s*[.!?]*\s*", re.I)


_CALL_PRE = r"(?:hey|hi|hello|hai|oi|oye|dei|dey|da|di|yo|ey|ae)"
_CALL_POST = (r"(?:irukiya|irrukiya|irukkiya|irukiyaa|irukkiyaa|irrukkiya|iruka|irukka|irukkaa|irukeengala|irukkingala|"
              r"irukinga|irukkinga|irukingala|there|you\s+there|are\s+you\s+there|r\s+u\s+there|u\s+there|online|available|"
              r"free\s*ah|free\s*a|kekkudha|kekudha|da|di|dei|bro|machan|pa|ma|ji|sir|please|pls|"
              r"இருக்கியா|இருக்கீங்களா|இருக்கிறாயா)")


def is_check_in(text: str, nick: str | None) -> bool:
    """The vendor calls the assistant by its saved name: "bro", "hey bro", "bro irrukiya", "Lov are you there?"."""
    if not nick or not text:
        return False
    t = re.sub(r"[?!.,~]+", " ", text).strip()
    name = re.escape(nick.strip())
    return bool(re.fullmatch(rf"(?:{_CALL_PRE}\s+)?{name}(?:\s+{_CALL_POST})*", t, re.I)
                or re.fullmatch(rf"(?:{_CALL_POST}\s+)+{name}", t, re.I))      # "irukiya bro"


# "are you there", "டேய் இருக்கிறாயா", "உயிருடன் இருக்கிறாயா", "dei irukkiya": a check-in without the nickname
# ("irukka?" alone is left out: after a dish it means "is it available?")
_HEY = r"(?:hey|hi|hello|hai|oi|oye|dei|dey|da|di|yo|bro|machan|anna|akka|sir|madam|ji)"
_THERE = (r"(?:are\s+you\s+there|r\s+u\s+there|are\s+u\s+there|you\s+there|u\s+there|still\s+there|are\s+you\s+(?:still\s+)?"
          r"(?:alive|awake|online|available|listening|working)|you\s+alive|anybody\s+there|anyone\s+there|hello\s+there|"
          r"irukiya|irukkiya|irrukiya|irrukkiya|irukiyaa|irukkiyaa|irukeengala|irukkingala|irukingala|irukeenga|"
          r"uyiroda\s+irukk?iya|uyirodu\s+irukk?iya|uyiroda\s+irukeengala|kekkudha|kekudha|online\s*(?:ah|a)?)")
_TA_HEY = r"(?:டேய்|டே|ஏய்|ஹலோ|ஹாய்|அண்ணா|அக்கா|சார்)"
_TA_THERE = r"(?:(?:உயிருடன்|உயிரோட|உயிரோடு|அங்க|அங்கே)\s*)?(?:இருக்கிறாயா|இருக்கியா|இருக்கீங்களா|இருக்கிறீர்களா|இருக்கீங்களா|இருக்கேளா)"
CHECK_IN = re.compile(rf"\s*(?:(?:{_HEY}|{_TA_HEY})[\s,!]*)*(?:{_THERE}|{_TA_THERE})(?:[\s,]+(?:{_HEY}|{_TA_HEY}|da|di|pa|ma))*"
                      r"\s*[?!.]*\s*", re.I)

# "what is your name, HR name, sales manager name ...", "ella agent name sollu", "all 5 managers names":
# the names of all five assistants (never a sales / HR figure because a role word is in it)
_ROLE_WORDS = {
    "secretary": r"\b(?:personal\s+)?secretary\b|செயலாளர்",
    "hr": r"\bhr\b|\bhuman\s+resources?\b|மனிதவள|எச்\s*ஆர்",
    "sales": r"\bsales?\s*(?:manager|agent|assistant)?\b|விற்பனை\s*மேலாளர்",
    "accounting": r"\baccount(?:s|ing|ant)?\s*(?:manager|agent)?\b|கணக்கு",
    "admin": r"\badmin(?:istrator)?\s*(?:manager|agent)?\b|நிர்வாக",
}
_NAME_WORD = re.compile(r"\b(names?|nick\s*names?|nicknames?|peru|peyar|per|perunga)\b|பெயர்|பேர்|பேரு", re.I)
_ALL_AGENTS = re.compile(r"\b(all|ella|ellaa|ellam|ellaam|every|each|5|five|anju|other|mathavanga|mattha)\b.{0,25}"
                         r"\b(agents?|managers?|assistants?|tabs?|bots?|helpers?)\b|"
                         r"\b(agents?|managers?|assistants?)\s+(ellar\w*|ella|ellaa|all)\b|"
                         r"(எல்லா|ஐந்து|5)\s*(ஏஜென்ட்|மேலாளர்|உதவியாளர்)", re.I)


def asks_all_names(text: str) -> bool:
    """True when the names of all the assistants are asked (all agents, or two or more roles by name)."""
    t = text or ""
    if not _NAME_WORD.search(t):
        return False
    if _ALL_AGENTS.search(t):
        return True
    roles = {r for r, rx in _ROLE_WORDS.items() if re.search(rx, t, re.I)}
    if re.search(r"\b(your|un|unga|onoda|unnoda|ungaloda)\b|உன்|உங்க", t, re.I):
        roles.add("_you")
    return len(roles) >= 2 and len(re.findall(r"\b(names?|peru|peyar)\b|பெயர்", t, re.I)) >= 2


def all_names(vendor_id) -> dict:
    """{role: saved name or None} for the five assistants."""
    return {r: get(vendor_id, r) for r in ("secretary", "hr", "sales", "accounting", "admin")}


def bare_name(text: str) -> str | None:
    """The reply to "what name would you like?": just the name ("lov", "mr.x")."""
    t = text.strip().strip(".!\"'")
    if not t or len(t) > 25 or len(t.split()) > 3 or _NOT_A_NAME.fullmatch(t) or not re.fullmatch(r"[\w\u0B80-\u0BFF][\w\u0B80-\u0BFF .'-]*", t):
        return None
    import language as L
    words = re.findall(r"[\w\u0B80-\u0BFF]+", t.lower())
    if _YOU.search(t) or ASKS_MY_NAME.fullmatch(t) or any(w in L.TANGLISH_WORDS for w in words) or re.search(
            r"\b(who|what|how|why|when|where|which|yaar\w*|enna|evlo|ethana|eppo|enga|price|vilai|list|show|menu|dish\w*|sales?|staff)\b|\?", t, re.I):
        return None                                    # a question or a sentence, not a name
    return t[0].upper() + t[1:] if t.isascii() else t
