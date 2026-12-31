"""Central agent routing: who owns a task, explicit switch / stay / go-back commands, and per-vendor routing state.

The five agents (config.ROLES): secretary, hr, admin, marketing, accounting.
"sales" is NOT a sixth agent: it is an alias of the Marketing Manager (config.ROLE_ALIASES), which owns sales figures.

Priority (Secretary._talk_route, then web.answer):
  1. explicit switch command   "Marketing Manager-க்கு மாறு", "HR manager kitta pesanum", "switch to accounts manager"
  2. explicit stay command     "HR Manager-லேயே இரு", "stay with HR manager"
  3. task ownership            Personal Secretary: "offer poster and video create pannu" -> Marketing Manager
                               any agent: "job post podanum" -> HR Manager (talk_route.NEW_JOB_RE)
  4. the current agent's own task handling
  5. general conversation
A field edit inside a running HR job post ("Manager வேண்டாம், Cook-ஆ மாற்று") is never a switch: no agent name + manager.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

import config as C
import language as L

AGENTS = ("secretary", "hr", "admin", "marketing", "accounting")

# what each agent really does in this code base (see README / secretary.py / config.ROLES tables)
RESPONSIBILITIES = {
    "secretary": "general help, shop info, reminders, coordination, hand-over to the right manager (master agent)",
    "hr": "job posts, applicants, resume screening, shortlist / reject, interviews, staff, attendance, leave",
    "admin": "menu dishes, shop profile and verification, plan, reviews, profile visits / follows / shares",
    "marketing": "offer posters, promo videos, offers, posts, sales figures and best / least selling dishes",
    "accounting": "bills, orders, walk-ins, salaries and payments",
}

# agent name words (Latin + Tamil script); the manager word is required for every agent except the secretary
_NAME = {
    "hr": r"hr|h\.\s?r\.?|எச்\s?ஆர்|ஹெச்\s?ஆர்|ஹச்\s?ஆர்",
    "marketing": r"marketing|market|sales|மார்க்கெட்டிங்|மார்கெட்டிங்|சேல்ஸ்",
    "admin": r"admin|அட்மின்",
    "accounting": r"accounts?|accounting|அக்கவுண்ட்ஸ்|அக்கவுண்ட்|அக்கவுண்டிங்|கணக்கு",
    "secretary": r"(?:personal\s+)?secretary|secretery|(?:பர்சனல்\s*)?செகரட்டரி|(?:பர்சனல்\s*)?செக்ரட்டரி",
}
_MGR = r"(?:manager\w*|maneger\w*|manejar\w*|mgr|மேனேஜர்|மேனேஜ)"
# the case ending stuck to the name: "-ஐ", "-க்கு", "-கிட்ட", "ku", "kitta", "ah"
_CASE = r"(?:\s*-?\s*(?:ஐ|ஐயே|க்கு|கிட்ட|கிட்டே|ட்ட|ரை|ரைக்|கு|வை|kku|ku|kitta|kitte|kita|ta|ah|aa|a|ai|kooda|oda))?"
_SWITCH = (r"(?:கூப்பிடு\S*|கூப்டு\S*|மாறு\S*|மாறிக்க\S*|மாத்து\S*|மாற்று\S*|மாத்திடு\S*|வரச்?\s*சொல்லு\S*|வர\s*சொல்\S*|"
           r"போ(?!ஸ்)\S*|பேசணும்|பேசனும்|பேச\s*வேண்டும்|பேசு\S*|அனுப்பு\S*|"
           r"koop\w*|kupd\w*|koopd\w*|maaru\w*|maru\b|maarunga|maathu\w*|maatthu\w*|maatru\w*|vara\s*soll?\w*|varach\w*|"
           r"vara\s+venum|pes\w*|po\b|ponga\b|poo\b|connect\w*|transfer\w*|anupp\w*|switch\w*)")
_SWITCH_EN = r"(?:switch|go|move|change|connect\s+me|take\s+me|transfer\s+me|talk|speak)\s+(?:back\s+)?(?:to|with)\s+(?:the\s+|my\s+)?"
_STAY = (r"(?:\s*-?\s*(?:லேயே|லயே|லே|ல)\s*(?:இரு\S*|நில்லு\S*|நில்\S*|இருக்கட்டும்)|"
         r"\s*-?\s*(?:laye|la\s*ye|lae|leye|layae|le|la)\s+(?:iru\w*|nillu\w*|nil\b|irukkattum))")
_STAY_EN = r"(?:stay|remain|keep\s+me)\s+(?:with|in|on)\s+(?:the\s+|my\s+)?"
_BACK = re.compile(r"\b(?:previous|last|old|munnadi|munnaadi|munna|pazhaya|palaya)\s+(?:irundha\s+|iruntha\s+|irunda\s+)?(?:agent|manager|tab)\w*|"
                   r"^\W*go\s+back\W*$|\bback\s+(?:to\s+(?:the\s+)?(?:previous|last)|po\b|ponga)|\bthirumba\s+(?:po|ponga|maaru\w*)\b|"
                   r"முன்னாடி\s*இருந்த\s*(?:agent|மேனேஜர்|ஏஜெண்ட்)|பழைய\s*(?:agent|மேனேஜர்|ஏஜெண்ட்)|திரும்ப\s*(?:போ|மாறு)\S*", re.I)
# a word that makes "HR Manager ku maathu" a job-post field ("role ah HR manager ku maathu"), not a switch
_JOB_FIELD = re.compile(r"\b(?:role|velai|vela|job|post|designation|position)\b|ரோல்|வேலை|பதவி", re.I)


def _name(role: str) -> str:
    n = _NAME[role]
    return rf"(?:{n})" if role == "secretary" else rf"(?:{n})\s*-?\s*{_MGR}"


def command(text: str) -> tuple[str, str | None] | None:
    """("switch", role) / ("stay", role) / ("back", None) / None for anything else."""
    t = (text or "").strip()
    if not t:
        return None
    for role in AGENTS:
        nm = _name(role)
        if re.search(r"(?<![\w])" + nm + _STAY, t, re.I) or re.search(_STAY_EN + nm, t, re.I):
            return "stay", role
    for role in AGENTS:
        nm = _name(role)
        if re.search(r"(?<![\w])" + nm + _CASE + r"\s*(?:ippo\s+|இப்போ\s+|உடனே\s+)?" + _SWITCH, t, re.I) \
                or re.search(_SWITCH_EN + nm, t, re.I):
            return "switch", role
    if _BACK.search(t):
        return "back", None
    return None


def asked_sales(text: str) -> bool:
    """The vendor said "Sales Manager": the Marketing Manager answers (no separate Sales agent exists)."""
    return bool(re.search(r"sales|சேல்ஸ்", text or "", re.I))


def is_job_field_edit(text: str) -> bool:
    return bool(_JOB_FIELD.search(text or ""))


# ---- task ownership: work the Personal Secretary passes on to its owner
_MEDIA = re.compile(r"\b(?:poster\w*|video\w*|reel\w*|promo\w*|banner\w*)\b|போஸ்டர்\S*|வீடியோ\S*|ரீல்\S*", re.I)
_MAKE = re.compile(r"\b(?:create\w*|make|design\w*|ready|redi|podu\w*|poda\w*|pottu\w*|pannu\w*|panna\w*|panni\w*|"
                   r"venum|vennum|generate\w*|edit\w*|seiyy?\w*|sei\b|thayar\w*)\b|"
                   r"பண்ணு\S*|பண்ண\S*|போடு\S*|போட\S*|உருவாக்கு\S*|ரெடி|வேணும்|வேண்டும்|செய்\S*|தயார்\S*", re.I)
# reading what exists ("posters evlo", "enna offer odudhu") stays with the agent asked
_READ = re.compile(r"\b(?:evlo|ethana|enthana|how\s+many|list|show|kaattu|enna\s+offer|odudhu|status|count)\b|"
                   r"எவ்வளவு|எத்தனை|காட்டு|லிஸ்ட்", re.I)


def task_owner(role: str, text: str) -> str | None:
    """The agent a NEW task belongs to when it is not the agent asked, else None (job posts: talk_route)."""
    t = text or ""
    if role == "secretary" and _MEDIA.search(t) and _MAKE.search(t) and not _READ.search(t):
        return "marketing"                       # offer poster / promo video: the Marketing Manager's work
    if role != "hr":
        import hr_editor                         # lazy: HR's own role reader
        if hr_editor.hire_need(t):
            return "hr"                          # "oru cook venum": a new job post, with that role
    return None


# ---- replies (only said after the switch really happened: web.answer)
def switched(target: str, lang: str, auto: bool, sales: bool = False) -> str:
    n = L.ROLE_NAMES[target]
    note = {L.EN: " (Sales is with the Marketing Manager too.)", L.TA: " (Sales-um Marketing Manager தான் பார்ப்பாரு.)",
            L.TANGLISH: " (Sales-um Marketing Manager dhaan paappaaru.)"} if sales and target == "marketing" else {}
    if auto:
        txt = {L.EN: f"Sure boss! The {n[L.EN]} handles this. I've moved you to them.",
               L.TA: f"சரி பாஸ்! இந்த வேலை {n[L.TA]} பார்த்துப்பாரு. அவர்கிட்ட உங்களை மாற்றிட்டேன்.",
               L.TANGLISH: f"Sari boss! Indha velai {n[L.TANGLISH]} paathuppaaru. Avar kitta ungala maathitten."}
    else:
        txt = {L.EN: f"Sure boss, you're now with the {n[L.EN]}.",
               L.TA: f"சரி பாஸ், {n[L.TA]}-க்கு மாற்றிட்டேன்.",
               L.TANGLISH: f"Sari boss, {n[L.TANGLISH]} ku maathitten."}
    lang = lang if lang in txt else L.EN
    return txt[lang] + note.get(lang, "")


def staying(role: str, lang: str) -> str:
    n = L.ROLE_NAMES[role]
    return {L.EN: f"Sure boss, I'm staying right here as your {n[L.EN]}. What's next?",
            L.TA: f"சரி பாஸ், நான் {n[L.TA]}-லேயே இருக்கேன். சொல்லுங்க, அடுத்து என்ன செய்யணும்?"}.get(
        lang, f"Sari boss, naan {n[L.TANGLISH]} laye irukken. Sollunga, adutha enna pannanum?")


def no_previous(role: str, lang: str) -> str:
    n = L.ROLE_NAMES[role]
    return {L.EN: f"There's no earlier manager to go back to, boss - you're with the {n[L.EN]}.",
            L.TA: f"முன்னாடி வேற மேனேஜர் இல்ல பாஸ், நீங்க {n[L.TA]} கிட்ட தான் இருக்கீங்க."}.get(
        lang, f"Munnadi vera manager illa boss, neenga {n[L.TANGLISH]} kitta dhaan irukkeenga.")


def failed(target: str, lang: str) -> str:
    n = L.ROLE_NAMES.get(target, L.ROLE_NAMES["secretary"])
    return {L.EN: f"Sorry boss, I couldn't reach the {n[L.EN]} right now. You're still with me - please try again.",
            L.TA: f"சாரி பாஸ், இப்போ {n[L.TA]}-க்கு மாற்ற முடியல. நான் இங்கயே இருக்கேன், மறுபடி சொல்லுங்க."}.get(
        lang, f"Sorry boss, ippo {n[L.TANGLISH]} ku maatha mudiyala. Naan inga dhaan irukken, marubadi sollunga.")


# ---- routing state per conversation (source, vendor)
@dataclass
class RouteState:
    active: str = C.DEFAULT_ROLE
    previous: str | None = None
    original_request: str | None = None      # the request that caused the last switch
    pending_task: str | None = None          # what the new agent was asked to carry on with
    params: dict = field(default_factory=dict)   # dish / offer only: never phone numbers or staff data
    history: list = field(default_factory=list)  # [{"from", "to", "kind", "request", "at"}]

    def moved(self, frm: str, to: str, kind: str, request: str | None, task: str | None, params: dict | None = None):
        if frm == to:
            return
        self.previous, self.active = frm, to
        self.original_request, self.pending_task, self.params = request, task, dict(params or {})
        self.history.append({"from": frm, "to": to, "kind": kind, "request": request, "at": time.time()})
        del self.history[:-50]                   # bounded


_states: dict[tuple, RouteState] = {}
_lock = threading.Lock()


def state(source: str, vendor_id) -> RouteState:
    with _lock:
        return _states.setdefault((source, vendor_id), RouteState())


def reset(source: str, vendor_id) -> None:
    with _lock:
        _states.pop((source, vendor_id), None)


def task_params(sec) -> dict:
    """The task details worth carrying to the next agent: the dish and the offer, nothing personal."""
    out = {}
    dish = getattr(sec, "last_dish", None) or (getattr(sec, "ctx", None) or {}).get("dish")
    if isinstance(dish, str) and dish:
        out["dish"] = dish
    mf = getattr(sec, "media_flow", None)
    offer = getattr(mf, "last_offer", None) if mf else None
    if isinstance(offer, dict) and (offer.get("discount") or offer.get("offer_text")):
        out["offer"] = {k: offer.get(k) for k in ("discount", "offer_text")}
    return out


def carry(params: dict, sec) -> None:
    """Hand the dish / offer to the agent taking over, unless it already has its own."""
    dish = params.get("dish")
    if dish and not getattr(sec, "last_dish", None):
        try:
            sec.last_dish = dish
        except Exception:
            pass
