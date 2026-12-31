"""Add / edit / remove dishes in the logged-in vendor's menu, by chat.

Safety:
- A fixed parser (parse_change) reads what the vendor wants, so menu changes work even when the model
  (Ollama) is down. The model only helps with unusual wording, and never writes SQL for changes.
- Every change is shown to the vendor and needs an explicit Yes before it is saved.
- Writes use a separate DB account (vendor_slm_writer) that can only touch menu_items and
  menu_categories, and every statement is pinned to the session's vendor_id.
"""
from __future__ import annotations

import difflib
import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pymysql

PHOTO_DIR = Path(__file__).resolve().parent / "data" / "menu_photos"
MAX_PHOTO_BYTES = 5 * 1024 * 1024
ALLOWED_PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def _detect_image_ext(data: bytes) -> str | None:
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def save_menu_photo(vendor_id: int, data: bytes, filename: str = "", content_type: str = "") -> dict:
    """Validate and store a menu item photo with a unique filename under data/menu_photos/<vendor_id>/."""
    if not isinstance(vendor_id, int) or vendor_id <= 0:
        raise ValueError("Invalid vendor_id.")
    if not data:
        raise ValueError("No photo received.")
    if len(data) > MAX_PHOTO_BYTES:
        raise ValueError("Photo is too large (max 5 MB).")
    ext = _detect_image_ext(data)
    if not ext:
        raise ValueError("Unsupported image type. Allowed: JPG, PNG, WEBP.")
    raw_ext = Path(filename or "").suffix.lower()
    if raw_ext and raw_ext not in ALLOWED_PHOTO_EXTS:
        raise ValueError("Unsupported image file extension. Allowed: .jpg, .jpeg, .png, .webp.")
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", Path(filename or "dish").stem)[:40].strip("_") or "dish"
    unique_name = f"{uuid.uuid4().hex[:12]}_{stem}{ext}"
    vdir = PHOTO_DIR / str(vendor_id)
    vdir.mkdir(parents=True, exist_ok=True)
    target = vdir / unique_name
    target.write_bytes(data)
    return {
        "filename": unique_name,
        "photo_path": f"data/menu_photos/{vendor_id}/{unique_name}",
        "photo_url": f"/media/menu/{vendor_id}/{unique_name}",
    }


def attach_menu_photo(vendor_id: int, menu_item_id: int, photo_ref: str) -> bool:
    """Link an uploaded photo reference to a vendor's menu item; returns False if not owned/found."""
    ed = MenuEditor(vendor_id, None)
    with ed._conn() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE menu_items SET image=%s WHERE id=%s AND vendor_id=%s",
                        (photo_ref[:255], int(menu_item_id), int(vendor_id)))
            if cur.rowcount == 0:
                cur.execute("SELECT id FROM menu_items WHERE id=%s AND vendor_id=%s",
                            (int(menu_item_id), int(vendor_id)))
                if not cur.fetchone():
                    return False
        conn.commit()
    return True

import config as C
import step_interpreter
from language import AVAIL_WORD, FIELD_LABELS, NO_RE, VERBS, YES_NO_WORD, YES_RE, msg

ADD_RE = re.compile(r"\b(add|adding|new|insert|include|create|put)\b|serkk|serthu|sethu|சேர்|புதிய", re.I)
REMOVE_RE = re.compile(r"\b(remove|delete|drop|take\s+off|take\s+out|discontinue)\b|neekk|neeku|thookk|thooku|"
                       r"நீக்கு|நீக்க|எடு|டெலீட்|தூக்கு|ரிமூவ்", re.I)
EDIT_RE = re.compile(r"\b(edit|change|update|modify|rename|set|increase|decrease|reduce|raise|make|mark|"
                     r"eththu|eththi|yethu|yeththu|kurai|kuraichu|kuraiyi|kammi\s+pannu|koottu|kootti)\b|"
                     r"maath|maatr|மாற்று|மாத்து", re.I)
MENU_RE = re.compile(r"\b(dish|dishes|item|items|menu|food|product|price|rate|category|biryani|available|"
                     r"unavailable|stock|bestseller)\b|உணவு|மெனு|விலை", re.I)

EXTRACT_PROMPT = """You extract a restaurant owner's menu change request into JSON. Output ONLY JSON with these keys:
{"action": "add" | "edit" | "remove" | "none",
 "item": name of the EXISTING dish to edit/remove, or the NEW dish name when adding (null if not said),
 "new_name": new name when renaming (else null),
 "price": number in rupees (new price for edit, price for add) or null,
 "category": category name or null,
 "description": short description or null,
 "available": true/false/null (false = out of stock / unavailable),
 "bestseller": true/false/null}
Examples:
"add chicken biryani for 180 in main course" -> {"action":"add","item":"Chicken Biryani","new_name":null,"price":180,"category":"Main Course","description":null,"available":null,"bestseller":null}
"change price of masala dosa to 70" -> {"action":"edit","item":"Masala Dosa","new_name":null,"price":70,"category":null,"description":null,"available":null,"bestseller":null}
"remove paneer tikka" -> {"action":"remove","item":"Paneer Tikka","new_name":null,"price":null,"category":null,"description":null,"available":null,"bestseller":null}
"mark idli as out of stock" -> {"action":"edit","item":"Idli","new_name":null,"price":null,"category":null,"description":null,"available":false,"bestseller":null}
"i want to add a dish" -> {"action":"add","item":null,"new_name":null,"price":null,"category":null,"description":null,"available":null,"bestseller":null}"""


NOT_MENU_RE = re.compile(r"\b(offers?|posts?|staff|jobs?|employees?|hiring|plans?|subscriptions?|reviews?)\b", re.I)
PLAIN_ADD_RE = re.compile(r"\badd\b|serkk|serthu|சேர்", re.I)


# "mutton biryani available nu podu", "idli stock la illa nu vai": sets availability without a verb like "change"
SET_STOCK_RE = re.compile(r"\b(available|stock|unavailable|illa|irukku|kidaikkum|kidaikkathu)\s+(nu|nnu|ah|aa)?\s*"
                          r"(podu|podunga|pannu|pannunga|pannidu|vai|vainga|vachidu)\b", re.I)


# "last ah add panna dish enna", "which dishes were added recently": asks about earlier changes
ADDED_BEFORE_RE = re.compile(r"\b(recently|last\s+ah|kadaisiya\w*|added)\b|\badd\s+(panna|pannina|pannathu|pannadhu|panniruk\w*)\s+"
                             r"(dish|dishes|items?|enna|ethu|edhu)\b", re.I)
_RENAMES = [re.compile(p, re.I) for p in (
    r"\brename\s+(.+?)\s+(?:to|as)\s+(.+)$",
    r"\bchange\s+(?:the\s+)?name\s+of\s+(.+?)\s+(?:to|as)\s+(.+)$", r"\bchange\s+(.+?)(?:'s)?\s+name\s+(?:to|as)\s+(.+)$",
    r"^(.+?)\s+(?:oda\s+)?(?:perai|pera|peyarai|peyara|peru|peyar|name)\s+(?:ah\s+|a\s+)?(.+?)\s+(?:nu|nnu|aaga|ah)\s+"
    r"(?:maath\w*|mathu\w*|maatr\w*|change|edit|rename|vai\w*)\b",
    r"^(.+?)\s+(?:ah|a)\s+(.+?)\s+(?:nu|nnu)\s+rename\b")]


# "<dish> out of stock" / "<dish> illa" / "<dish> back in stock": a statement about one dish, no verb needed
_STOCK_STATEMENT = re.compile(
    r"\s*(.+?)\s+(?:is\s+|ah\s+|now\s+|ippo\s+|inniku\s+)?"
    r"((out\s+of\s+stock|stock\s+(?:la\s+)?illa|unavailable|not\s+available|sold\s+out|finished|illa|mudinjiduchu|"
    r"mudinjiruchu|mudinjidichu|theernthuduchu|theerndhuduchu|kaali|kaali\s+aagiduchu)|"
    r"(back\s+in\s+stock|available\s+now|now\s+available|marupadi\s+irukku|vandhuduchu|vandhuruchu|stock\s+vandhuduchu|"
    r"ready|ready\s+aagiduchu|stock\s+irukku|available|in\s+stock))\s*[.!]*\s*",
    re.I)


def looks_like_menu_change(text: str) -> bool:
    if re.search(r"\bback\s+in\s+stock\b|\bmark\s+.+\s+(?:as\s+)?(?:in\s+stock|available)\b", text, re.I) \
            and not NOT_MENU_RE.search(text):
        return True
    if SET_STOCK_RE.search(text) and not NOT_MENU_RE.search(text):
        return True
    if MENU_RE.search(text) and (ADD_RE.search(text) or REMOVE_RE.search(text) or EDIT_RE.search(text)):
        return True
    # "add masala dosa" - adding something that is not an offer/post/staff/... is a dish
    return bool(PLAIN_ADD_RE.search(text) and not NOT_MENU_RE.search(text))


def _price(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d{1,2})?)", text.replace(",", ""))
    if not m:
        return None
    v = float(m.group(1))
    return v if 0 < v <= 100000 else None


_FIELD_WORDS = [
    ("price", r"price|vilai|rate|vela|விலை"),
    ("new_name", r"name|peyar|peru|per|rename|பெயர்"),
    ("category", r"category|vagai|வகை"),
    ("description", r"description|desc|vivaram|விவரம்"),
    ("available", r"availability|stock|கிடைக்கும்\s*நிலை"),
]


def _field_only(text: str) -> str | None:
    """'price' / 'peyar maathanum' / 'category change' alone (no value) -> the field to ask a value for."""
    t = re.sub(r"[?.!,]", " ", (text or "").lower()).strip()
    t = re.sub(r"\b(change|maathu|maathanum|maatha|matha|update|edit|pannu|pannanum|venum|the|only|just|ah|a|to|it|"
               r"mattum|status)\b|மாற்ற\S*", " ", t)
    t = t.strip()
    for f, rx in _FIELD_WORDS:
        if re.fullmatch(rf"(?:{rx})", t):
            return f
    return None


def _money(v) -> str:
    v = float(v)
    return f"{v:.0f}" if v == int(v) else f"{v:.2f}"


_NOT_A_DISH = re.compile(r"^(a|an|the|one|new|dish|item|food|menu|it|this|that|something|null|none|"
                         r"oru|puthu|pudhu)$", re.I)


# a reply that corrects the dish name mid-flow: "not maasam biryani it's mashroom biryani", "no, I mean X",
# "illa maasam biryani illa mushroom biryani", "change name to X", "name X nu maathu"
CORRECTION_RE = re.compile(
    r"^\s*(?:no[,.!]?\s+|sorry[,.!]?\s+|sry[,.!]?\s+)*(?:"
    r"not\s+(?P<old1>.+?)\s*[,.]?\s*(?:it'?s|its|it\s+is|but|i\s+mean|instead)\s+(?P<new1>.+?)"
    r"|(?:i\s+mean|i\s+meant|actually|correction[:,]?)\s+(?:it'?s\s+|its\s+)?(?P<new2>.+?)"
    r"|(?:change|rename|update)\s+(?:the\s+)?(?:dish\s+)?name\s+(?:to|as)\s+(?P<new3>.+?)"
    r"|illa\s+(?P<old4>.+?)\s+illa\s+(?P<new4>.+?)"
    r"|(?P<old5>.+?)\s+illa[,.]?\s+(?P<new5>.+?)\s+(?:dhaan|than|thaan)"
    r"|(?:peyar|peru|name)\s+(?P<new6>.+?)\s+(?:nu|ah|a)\s+(?:maathu|mathu|maattu|change\s+pannu)"
    r")\s*[.!]*\s*$", re.I)
# replies that are not a dish name (the vendor talking to the screen / the mic hearing a stray word)
NOISE_NAME_RE = re.compile(r"\s*(stay|wait|wait\s+a\s+(?:minute|second|sec)|one\s+(?:minute|second|sec)|hold\s+on|"
                           r"hello|hi|hey|hmm+|umm*|uh+|ah+|hm|test(?:ing)?|mic\s+test|what|huh)\s*[.!?]*\s*",
                           re.I)
# voice-to-text spellings of dish words in a corrected / new dish name
_NAME_FIXES = {"mashroom": "mushroom", "mushrum": "mushroom", "mashrum": "mushroom", "musroom": "mushroom",
               "mushroon": "mushroom", "mashroon": "mushroom", "briyani": "biryani", "biriyani": "biryani",
               "panner": "paneer", "chiken": "chicken", "chikken": "chicken", "mutten": "mutton"}


def _fix_name(name: str | None) -> str | None:
    """'mashroom biryani' -> 'Mushroom Biryani' (common voice spellings fixed, title case when typed in lower case)."""
    if not name:
        return name
    n = re.sub(r"[A-Za-z]+", lambda m: _NAME_FIXES.get(m.group(0).lower(), m.group(0)), name)
    return n.title() if n.islower() else n


def correction(text: str) -> str | None:
    """The corrected dish name in a reply like "not maasam biryani it's mashroom biryani"; None if it is not one."""
    m = CORRECTION_RE.match(text or "")
    if not m:
        return None
    new = next((m.group(g) for g in ("new1", "new2", "new3", "new4", "new5", "new6") if m.group(g)), None)
    new = _clean_name(re.sub(r"^(?:the\s+|a\s+)", "", (new or "").strip(" ,.'\""), flags=re.I))
    if not new or re.fullmatch(r"[\d.\s₹rs]+", new, re.I) or len(new.split()) > 6:
        return None
    return _fix_name(new)


def _updated(lang: str, name: str) -> str:
    return {"ta": f"சரி, பெயர் '{name}' என்று மாற்றப்பட்டது. ",
            "tanglish": f"Seri, peyar '{name}' nu maathitten. "}.get(lang, f"Got it, updated to {name}. ")


# promotion words: never part of a dish added to the menu ("ஆஃபர் போடப் போறேன்", "offer add pannu")
PROMO_WORD = re.compile(r"\b(offers?|discounts?|promo|promotion|deal|combo\s+offer|thallupadi|kazhivu)\b|ஆஃபர்|தள்ளுபடி|சலுகை",
                        re.I)


def _clean_name(s: str | None) -> str | None:
    if not s:
        return None
    s = re.sub(r"\s+", " ", str(s)).strip(" .'\"")
    words = s.lower().split()
    if PROMO_WORD.search(s):
        return None              # "offer", "ஆஃபர்", "discount", "தள்ளுபடி" start the offer flow, never a dish
    # "pandrathu", "add pannu", "a new dish" etc. are not dish names
    from language import GLOSSARY, TANGLISH_SUFFIX_RE, TANGLISH_WORDS
    if not words or all(w in TANGLISH_WORDS or w in GLOSSARY or _NOT_A_DISH.match(w) or TANGLISH_SUFFIX_RE.match(w)
                        or w in ("add", "remove", "edit", "change", "delete") for w in words):
        return None
    # "ippo menula oru dish add panna poran" / "add new item": only command words, no dish named yet
    if all(w.strip(".,!?") in _COMMAND_WORDS or w.strip(".,!?") in _GENERIC_WORDS for w in words):
        return None
    return s[:255] or None


# words that are part of the command, not of the dish name (removed only from the two ENDS of the text, so
# "Fish in Coconut Milk" keeps its "in")
_COMMAND_WORDS = set("""add adding insert include create put new remove delete drop take off out discontinue edit change
update modify rename set increase decrease reduce raise make mark menu dish dishes item items food product products
price prices rate vilai cost of as a an the to in into on from for at by with is it i we you my our want wanna need like
would please pls can could do how today now also and stock available category name
la le il ah aa a oru oda ku kku nu um na naa naan enga en namma ennoda unga epadi epdi eppadi yepdi enna
vishayam visayam enakku enaku intha indha antha andha
pannu pannunga pannanum pannalam pannidu pannidunga panna pannura pannuren pannitu pannu pandrathu panrathu
pannikalam pannikiren seiyanum seiya venum vendum venumnu mudiyuma kooda puthu puthusa pudhu pudhusa
serthu sethu serkka serkkanum sethudu podu podunga neekku neeku neekkanum thookku thooku thookkidu maathu maathanum
maatru mathu irundhu irunthu sollu da nga""".split())
# talk around the request that is never part of a dish name ("na ippo menula oru dish add panna poran")
_GENERIC_WORDS = set("""pannalaamaa pannalamaa pannalaama podalaam podalam podalama podalaama podalaamaa podalamaa
seyyalaam seyyalam seyyalama seyyalaama serkalaam serkalaama serkkalaam serkkalaama sethudalaam sethudalaama
vaikkalaam vaikkalaama shall lets let's we nammaku nammakku nammala neenga
ippo ipo ippa ipa ippove inniku innaiku menula menu-la menuvil menuku menukku menu-ku list-la
listla dish-a disha dishu item-a itema oru-dish poran poren porom porathu pogiren poganum pannapporen pannaporen
pannapora pannuvom pannalaam pannalama pannuveen panniduven panniru pannirunga puthusaa pudhusaa puthiya pudhiya
another one some something thing things item new-item i'm im gonna going will shall let lets let's me us just
here there okay ok sir madam boss bro anna akka thambi""".split())
_NAME_NUMBER = re.compile(r"\b(?:chicken|gobi|paneer|mushroom|fish|egg|kaadai|prawn|mutton)\s+(?:65|85|95|99|555)\b", re.I)
_CUR = r"(?:rs\.?|₹|rupees?|rupaai|ruba|rooba|ரூ\.?|ரூபாய்)"
_NUM = r"(\d+(?:\.\d{1,2})?)"
_PRICE_PATTERNS = [re.compile(p, re.I) for p in (
    rf"\bto\s+{_CUR}?\s*{_NUM}\s*{_CUR}?", rf"\b(?:for|at|@)\s+{_CUR}?\s*{_NUM}\s*{_CUR}?",
    rf"{_CUR}\s*{_NUM}", rf"{_NUM}\s*{_CUR}(?:\s*(?:ku|kku)\b)?", rf"{_NUM}\s*(?:ku|kku)\b",
    rf"\b(?:price|vilai|rate)\s*(?:to|is|ah|a)?\s*{_NUM}",
    rf"விலை\s*{_NUM}")]
_OUT_OF_STOCK = re.compile(r"\b(out\s+of\s+stock|unavailable|not\s+available|no\s+stock|stock\s+(la\s+)?illa\w*|"
                           r"kidaikkathu)\b|stock\s+without|ஸ்டாக்\S*\s+இல்ல\S*|கிடைக்காது", re.I)
_IN_STOCK = re.compile(r"\b(back\s+in\s+stock|in\s+stock|available|kidaikkum|ready)\b|கிடைக்கும்", re.I)
_ASKING = re.compile(r"\b(how\s+many|how\s+much|evlo|ethana|count|which|what|list|show|kaattu|yaaru|when|eppo)\b|"
                     r"எத்தனை|எவ்வளவு|காட்டு", re.I)
# without a clear verb these make it a question: "new dishes enna irukku"
_SOFT_ASKING = re.compile(r"\b(enna|ethu|edhu|irukk?u|irukk?a|is\s+there|are\s+there)\b|என்ன|எது|இருக்", re.I)
_STRONG_VERB = re.compile(r"\b(add|adding|insert|remove|delete|edit|change|update|modify|rename|mark)\b|serkk|serthu|"
                          r"sethu|neekk|neeku|thookk|thooku|maath|maatr|சேர்|நீக்க|மாற்று|மாத்து", re.I)


# "add pannalaamaa", "podalaama", "serkkalaam": shall-we forms of a verb, never part of a dish name
_SHALL_WE = re.compile(r"(?:panna|poda|seyya|serka|serkka|sethuda|vaikka|maatha|maathala|neekka|edukka)l+aa?m+\w*")


def _strip_command(text: str) -> str:
    """'i want to add masala dosa in menu' -> 'masala dosa' (typed spelling of the name is kept)."""
    from language import fix_spelling
    words = re.findall(r"[^\s,.;:!?\"']+", text)

    def is_command(w):
        lw = w.lower()
        return (lw in _COMMAND_WORDS or fix_spelling(w).lower() in _COMMAND_WORDS or lw in _GENERIC_WORDS
                or bool(_SHALL_WE.fullmatch(lw)))
    while words and is_command(words[0]):
        words.pop(0)
    while words and is_command(words[-1]):
        words.pop()
    return " ".join(words)


@dataclass
class Pending:
    action: str                       # add | edit | remove
    data: dict = field(default_factory=dict)
    waiting: str | None = None        # name | price | category | which | pick | change | confirm
    choices: list = field(default_factory=list)


class MenuEditor:
    def __init__(self, vendor_id: int, chat_fn):
        self.vendor_id = vendor_id
        self.chat = chat_fn
        self.pending: Pending | None = None

    # ---- db --------------------------------------------------------------
    def _conn(self):
        return pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.WRITER_DB_USER,
                               password=C.WRITER_DB_PASSWORD, database=C.DB_NAME, autocommit=False,
                               init_command="SET SESSION innodb_lock_wait_timeout = 10",
                               read_timeout=30, write_timeout=30,
                               cursorclass=pymysql.cursors.DictCursor)

    def _categories(self) -> list[dict]:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT id, category_name FROM menu_categories WHERE vendor_id=%s ORDER BY sort_order, id",
                        (self.vendor_id,))
            return cur.fetchall()

    def _items(self) -> list[dict]:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT i.id, i.product_name, i.price, i.description, i.is_available, i.is_bestseller, "
                        "i.menu_category_id, c.category_name FROM menu_items i "
                        "LEFT JOIN menu_categories c ON c.id = i.menu_category_id AND c.vendor_id = i.vendor_id "
                        "WHERE i.vendor_id=%s ORDER BY i.id", (self.vendor_id,))
            return cur.fetchall()

    # ---- matching -------------------------------------------------------
    @staticmethod
    def _match_category(name: str, cats: list[dict]) -> dict | None:
        n = name.strip().lower()
        for c in cats:
            if c["category_name"].strip().lower() == n:
                return c
        close = difflib.get_close_matches(n, [c["category_name"].lower() for c in cats], n=1, cutoff=0.75)
        return next((c for c in cats if close and c["category_name"].lower() == close[0]), None)

    def _find_items(self, name: str) -> tuple[list[dict], list[str]]:
        """-> (matches, similar names). Typos and Tamil case endings never reach the lookup ("briyanikuu")."""
        items = self._items()
        import tanglish_normalizer
        own = {w for i in items for w in re.findall(r"[a-z]+", (i["product_name"] or "").lower()) if len(w) >= 4}
        name = " ".join(w for w in tanglish_normalizer.clean_typing(name or "", own).split()
                        if not tanglish_normalizer.SUFFIX_TOKEN.match(w)) or name
        n = name.strip().lower()
        exact = [i for i in items if i["product_name"].strip().lower() == n]
        if exact:
            return exact, []
        contains = [i for i in items if n in i["product_name"].lower() or i["product_name"].lower() in n]
        if contains:
            return contains, []
        similar = difflib.get_close_matches(n, [i["product_name"].lower() for i in items], n=3, cutoff=0.5)
        names = [i["product_name"] for i in items if i["product_name"].lower() in similar]
        return [], names

    def dish_in_text(self, text: str) -> str | None:
        """Name of an existing dish mentioned in the text (longest match), else None.
        Strict on purpose: every word of the dish name must be in the text (small spelling slips allowed).
        A loose match once picked a different dish ("change price of X" ~ "your choice of meat")."""
        import tanglish_normalizer
        own = {w for i in self._items() for w in re.findall(r"[a-z]+", (i["product_name"] or "").lower()) if len(w) >= 4}
        t_words = re.findall(r"[a-z0-9]+", tanglish_normalizer.clean_typing(text, own).lower())
        t_join = " " + " ".join(t_words) + " "
        exact_hits, close_hits = [], []
        for i in self._items():
            name_words = re.findall(r"[a-z0-9]+", (i["product_name"] or "").lower())
            if not name_words:
                continue
            exact = (" " + " ".join(name_words) + " ") in t_join
            close = all(w in t_words if (len(w) < 5 or w.isdigit())
                        else difflib.get_close_matches(w, t_words, n=1, cutoff=0.85) for w in name_words)
            if exact:
                exact_hits.append(i["product_name"])
            elif close:
                close_hits.append(i["product_name"])
        # the spelling the vendor typed always wins ("veg biryani" is 'Veg Biryani', never 'Veg biriyani');
        # with no exact spelling and several close dishes, the caller lets the vendor choose (self.dish_choices)
        longest = lambda names: max(names, key=len)                     # noqa: E731
        if exact_hits:
            best = longest(exact_hits)
            self.dish_choices = []
        elif close_hits:
            best = longest(close_hits)
            top = [n for n in close_hits if not any(n != o and n.lower() in o.lower() for o in close_hits)]
            self.dish_choices = list(dict.fromkeys(top)) if len(set(top)) > 1 else []
        else:
            best, self.dish_choices = None, []
        return best

    def mentions_change_to_existing_dish(self, text: str) -> bool:
        """'remove chicken parmesan' has no word like 'dish' - but it names one of the vendor's dishes."""
        return bool(((REMOVE_RE.search(text) or EDIT_RE.search(text)) and self.dish_in_text(text))
                    or self.stock_statement(text))

    def stock_statement(self, text: str) -> str | None:
        """'masala dosa out of stock' / 'masala dosa illa' / 'dosa mudinjiduchu' (a statement, no verb) ->
        'Masala Dosa out of stock' when it names a dish on the menu; 'masala dosa back in stock' -> '... back in stock'."""
        m = _STOCK_STATEMENT.fullmatch(text or "")
        if not m or "?" in text:
            return None
        dish = self.dish_in_text(m.group(1))
        if not dish:
            return None
        return f"{dish} {'back in stock' if m.group(4) else 'out of stock'}"

    # ---- extraction -------------------------------------------------------
    def _extract(self, english: str) -> dict:
        """Model extraction: only a helper for unusual wording. {} when the model is unavailable."""
        try:
            out = self.chat([{"role": "system", "content": EXTRACT_PROMPT},
                             {"role": "user", "content": english}], 0.0, fmt="json")
        except Exception as e:      # Ollama not running / timeout: the conversation simply asks for the details
            print("menu extraction without the model:", type(e).__name__, flush=True)
            return {}
        try:
            d = json.loads(out)
            return d if isinstance(d, dict) else {}
        except ValueError:
            m = re.search(r"\{.*\}", out, re.S)
            try:
                return json.loads(m.group(0)) if m else {}
            except ValueError:
                return {}

    def parse_change(self, text: str, typed: str = "") -> dict | None:
        """Fixed parser: {action, item, price, category, available, new_name}, or None if this is not a menu
        change. Anything it cannot read stays empty and the vendor is asked for it."""
        if NOT_MENU_RE.search(text) or ADDED_BEFORE_RE.search(text):
            return None
        set_stock = bool(SET_STOCK_RE.search(text))
        strong = bool(_STRONG_VERB.search(text)) or set_stock
        if _ASKING.search(text) and (not strong or re.search(r"\b(how\s+many|evlo|ethana|count)\b|எத்தனை", text, re.I)):
            return None                      # "show new dishes", "evlo dishes add panniruken" are questions
        if not strong and _SOFT_ASKING.search(typed or text):
            return None                      # "new dishes enna irukku"
        out = {"action": None, "item": None, "price": None, "category": None, "available": None, "new_name": None}
        if REMOVE_RE.search(text):
            out["action"] = "remove"
        elif set_stock or EDIT_RE.search(text) or _OUT_OF_STOCK.search(text) \
                or (re.search(r"\b(?:back\s+in\s+stock|in\s+stock\s+(?:pannu|aakk?u|aakkidu|podu|vai)|mark\s+.+\s+(?:as\s+)?"
                              r"(?:in\s+stock|available))\b", text, re.I) and not _ASKING.search(text)):
            out["action"] = "edit"
        elif ADD_RE.search(text):
            out["action"] = "add"
        else:
            return None

        if out["action"] == "edit":
            m = next((m for m in (rx.search((typed or text).strip()) for rx in _RENAMES) if m), None)
            if m:
                out["item"], out["new_name"] = m.group(1).strip(), m.group(2).strip()
                return out
            if _OUT_OF_STOCK.search(text):
                out["available"] = False
            elif _IN_STOCK.search(text):
                out["available"] = True

        # the name comes from the typed words, everything else is cut out of it
        rest = _OUT_OF_STOCK.sub(" ", _IN_STOCK.sub(" ", typed or text) if out["action"] == "edit" else (typed or text))
        found = self.dish_in_text(text) if out["action"] != "add" else None

        # numbers that belong to a dish name ("Chicken 65") are never a price
        keep = {}

        def hide(m):
            keep[f"\x00{len(keep)}\x00"] = m.group(0)
            return list(keep)[-1]
        if found:
            rest = re.sub(re.escape(found), hide, rest, flags=re.I)
        rest = _NAME_NUMBER.sub(hide, rest)
        plain = re.sub("\x00\\d+\x00", " # ", rest)          # text without the hidden names, for finding numbers

        relative = re.search(r"\bby\s+\d|\d\s*%|percent", plain, re.I)      # "by 10" / "10%": ask for the new price
        # "egg biryani price ₹20 increase vai" / "₹20 ethu" = 20 MORE, never "the price is now 20": ask the new price.
        # "₹150-aa reduce vai" / "to 150" names the new price itself.
        if not relative and re.search(r"\b(?:increase|raise|hike|eththi|eththu|yethu|koottu|kootti|kooti|more|reduce|"
                                      r"decrease|kurai\w*|kammi\s+pannu|less)\b|ஏத்தி|ஏத்து|கூட்டி|குறைச்சு", plain, re.I) \
                and not re.search(r"\d\s*(?:-?\s*(?:aa|ah|aaga|ku|kku)\b|\s*(?:rs|rupees?|₹)?\s*(?:aa|ah)\b)|\bto\s+(?:rs\.?\s*|₹\s*)?\d",
                                  plain, re.I):
            relative = True
        # "₹20 increase" on one dish with one price: the new price is worked out (189 + 20 = 209), then Yes / No
        step = re.search(r"(?:rs\.?|₹)?\s*(\d{1,5})", plain, re.I) if relative and found and not re.search(r"\d\s*%|percent", plain, re.I) else None
        if step and out["action"] == "edit":
            rows = [i for i in self._items() if (i["product_name"] or "").strip().lower() == found.strip().lower()]
            if len(rows) == 1 and rows[0].get("price") is not None:
                down = re.search(r"\b(?:reduce|decrease|kurai\w*|kammi|less)\b|குறைச்சு", plain, re.I)
                new_price = float(rows[0]["price"]) + (-1 if down else 1) * float(step.group(1))
                if new_price > 0:
                    out["price"] = _price(str(round(new_price, 2)))
        if out["action"] != "remove" and not relative:
            for rx in _PRICE_PATTERNS:
                m = rx.search(plain)
                if m:
                    out["price"] = _price(m.group(1))
                    rest = rx.sub(" ", rest, count=1)
                    break
            else:
                m = re.search(r"(?<![\x00\d])(\d+(?:\.\d{1,2})?)\s*$", plain) or (
                    re.search(r"(?<![\x00\d])(\d+(?:\.\d{1,2})?)(?![\x00\d])", plain) if out["action"] == "edit" else None)
                if m:                          # "add masala dosa 80", "dosa price 70 maathu"
                    out["price"] = _price(m.group(1))
                    rest = re.sub(rf"(?<![\x00\d]){re.escape(m.group(1))}(?![\x00\d])", " ", rest, count=1)

        if out["action"] == "add":
            for c in sorted(self._categories(), key=lambda c: -len(c["category_name"])):
                cn = re.escape(c["category_name"])
                rx = re.compile(rf"\b(?:in|to|under|into|for)\s+(?:the\s+)?{cn}(?:\s+category)?(?!\w)|"
                                rf"(?<!\w){cn}\s+(?:category\s*)?la\b|(?<!\w){cn}\s+category(?!\w)", re.I)
                if rx.search(rest):
                    out["category"], rest = c["category_name"], rx.sub(" ", rest, count=1)
                    break
            else:
                m = re.search(r"\b(?:in|to|under)\s+(?:the\s+)?([\w &]+?)\s+category\b", rest, re.I)
                if m:
                    out["category"], rest = m.group(1), rest.replace(m.group(0), " ")
                else:
                    out["category"], rest = self._trailing_category(rest)

        for k, v in keep.items():
            rest = rest.replace(k, v)
        name = found or _clean_name(_strip_command(rest))
        if name and name == name.lower():
            name = name.title()
        out["item"] = name
        return out

    def _trailing_category(self, rest: str) -> tuple[str | None, str]:
        """'Masala Dosa for Snacks' -> ('Snacks', 'Masala Dosa'). Known categories may be misspelt. An unknown one is
        taken after "for", or after "in" if it is one word: 'Fish in Coconut Milk' stays a dish name."""
        m = re.search(r"^(.*\S)\s+(for|in)\s+([^\d\x00]+)$", rest.strip(), re.I)
        if not m or not _strip_command(m.group(1)):
            return None, rest
        cat = _strip_command(m.group(3))
        if not cat or re.search(r"\b(shop|kadai|hotel|restaurant|list|me|us|customers?|sale|people|persons?)\b", cat, re.I):
            return None, rest
        known = self._match_category(cat, self._categories())
        if known:
            return known["category_name"], m.group(1)
        if len(cat.split()) > (3 if m.group(2).lower() == "for" else 1):
            return None, rest
        return (cat.title() if cat == cat.lower() else cat), m.group(1)

    # ---- public API -------------------------------------------------------
    @property
    def awaiting_confirm(self) -> bool:
        return bool(self.pending and self.pending.waiting == "confirm")

    def start(self, english: str, lang: str, original: str = "", typed: str = "") -> str | None:
        """Begin a menu change. Returns None if the message is not actually a menu change."""
        stock = self.stock_statement(typed or original or english) or self.stock_statement(english)
        if stock:                                    # "masala dosa illa" -> immediate 1-click toggle when unique
            is_avail = stock.endswith("back in stock")
            dish_nm = stock[: -len(" back in stock")] if is_avail else stock[: -len(" out of stock")]
            matches, _ = self._find_items(dish_nm)
            if len(matches) == 1:
                self.pending = Pending(action="edit", data={"item": matches[0]["product_name"],
                                                            "available": is_avail, "target": matches[0]})
                return self._execute(lang)
            english = typed = original = stock
        d = self.parse_change(english, typed)
        if d is None:
            return None
        action = d["action"]
        # details the parser does not read (description, bestseller, moving category): ask the model, if it is there
        if action == "edit" and d["price"] is None and d["available"] is None and not d["new_name"] \
                and re.search(r"\b(description|bestseller|category)\b", english, re.I):
            helper = self._extract(english)
            for k in ("description", "bestseller", "category"):
                if helper.get(k) not in (None, ""):
                    d[k] = helper[k]
        data = {
            "item": _clean_name(d.get("item")),
            "new_name": _clean_name(d.get("new_name")),
            "price": _price(str(d.get("price"))) if d.get("price") not in (None, "") else None,
            "category": _clean_name(d.get("category")),
            "description": (str(d["description"]).strip()[:255] if d.get("description") else None),
            "available": d.get("available") if isinstance(d.get("available"), bool) else None,
            "bestseller": d.get("bestseller") if isinstance(d.get("bestseller"), bool) else None,
        }
        if action == "add" and data["item"] and re.search(r"[\u0b80-\u0bff]", data["item"]):
            data["item"] = self._tamil_name(original) or data["item"]    # never a half-translated name
        if action in ("edit", "remove"):
            # prefer a dish name actually found in the vendor's menu over the model's guess
            found = (self.dish_in_text(d["item"] or "") if data["new_name"] else   # not a dish inside the new name
                     self.dish_in_text(original) or self.dish_in_text(english))
            if found:
                data["item"] = found
                if len(getattr(self, "dish_choices", [])) > 1:
                    data["choose_from"] = list(self.dish_choices)   # several close dishes, none typed exactly
        self.pending = Pending(action=action, data=data)
        return self._advance(lang)

    def is_correction(self, text: str) -> bool:
        """'not maasam biryani it's mashroom biryani' while a change is pending: a fix of the name, not a new topic."""
        return bool(self.pending and correction(text))

    def is_new_command(self, text: str) -> bool:
        """While a detail is awaited, 'remove biryani' is a new request, not a dish name / price / category."""
        if self.is_correction(text):
            return False
        if not self.pending or self.pending.waiting not in ("name", "which", "pick", "price", "category") \
                or not (_STRONG_VERB.search(text) or SET_STOCK_RE.search(text)):
            return False
        d = self.parse_change(text, text)
        if d is None:
            return False
        if d["action"] != self.pending.action:
            return bool(d["item"]) or not re.search(r"\d", text)      # "change it to 80" is still the price
        return bool(d["item"]) and self.pending.waiting in ("name", "which", "pick")

    @staticmethod
    def _tamil_name(original: str) -> str | None:
        """'மசாலா தோசை 80 ரூபாய்க்கு சேர்' -> 'மசாலா தோசை' (the name exactly as typed)."""
        words = [w for w in re.findall(r"[^\s,.;:!?\"']+", original)
                 if not re.match(r"^(\d[\d.]*|ரூ\S*|விலை\S*|சேர்\S*|சேர|புதிய|புதுசா\S*|ஒரு|மெனு\S*|உணவு\S*|"
                                 r"வேண்டும்|வேணும்|பண்ண\S*|செய்ய\S*|நான்|எனக்கு|என்|தயவுசெய்து|டிஷ்\S*)$", w)]
        return " ".join(words) or None

    def start_blank(self, action: str, lang: str) -> str:
        """'na epadi add pandrathu' / 'remove pannanum' - wants a menu change, details not given yet."""
        self.pending = Pending(action=action, data={})
        return self._advance(lang)

    def reply(self, text: str, english: str, lang: str) -> str:
        """Continue a pending menu change with the vendor's reply."""
        p = self.pending
        w = p.waiting
        if w == "change_value" and p.data.get("asked_field") == "available":
            low = f"{text} {english}".lower()      # "no" / "illa" here means out of stock, not cancel
            if re.search(r"out of stock|unavailable|not available|illa|no\b|kidaikkathu|கிடைக்காது", low):
                p.data["available"] = False
            elif re.search(r"available|in stock|yes|aam|kidaikkum|கிடைக்கும்", low):
                p.data["available"] = True
            else:
                return msg("ask_new_available", lang, name=p.data["target"]["product_name"])
            p.data.pop("asked_field", None)
            return self._advance(lang)
        # "not maasam biryani it's mashroom biryani" / "illa X illa Y": fix the name, then ask the same step again
        fixed = correction(text)
        if fixed:
            if p.action == "add":
                p.data["item"] = fixed
                shown = fixed
            elif p.data.get("asked_field") == "new_name" or p.data.get("new_name"):
                p.data["new_name"] = shown = fixed               # the new name of an edit
                p.data.pop("asked_field", None)
            else:                                                # edit / remove: which dish it is about
                p.data["item"] = shown = self.dish_in_text(fixed) or fixed
                p.data.pop("target", None)
                p.data.pop("choose_from", None)
            return _updated(lang, shown) + self._advance(lang)
        if NO_RE.match(text):
            self.pending = None
            return msg("cancelled", lang)
        if w == "confirm":
            if YES_RE.match(text):
                return self._execute(lang)
            said = step_interpreter.confirm("Make this menu change? (Yes / No)", text)
            if said is True:
                return self._execute(lang)
            if said is False:
                self.pending = None
                return msg("cancelled", lang)
            return msg("yes_no", lang)
        if p.action == "add" and w in ("name", "price") and not re.search(r"\d", text):
            again = self.parse_change(text, text)
            if again and again["action"] == "add" and not again["item"]:
                # "new dish add pannum" again: still no dish named - start over from the name
                p.data = {}
                return self._advance(lang)
        if w in ("name", "which") and (YES_RE.match(text) or NOISE_NAME_RE.fullmatch(text)):
            return self._advance(lang)            # "yes", "stay", "wait", "hello" are not a dish name: ask again
        if w == "which":
            p.data["item"] = self.dish_in_text(text) or _clean_name(text)
            if p.action == "edit" and re.search(r"\b(price|vilai|rate|available|stock)\b", text, re.I):
                said = self.parse_change("edit " + text, "edit " + text) or {}     # what is said now replaces the old
                if said.get("price") is not None or said.get("available") is not None:
                    p.data.update(price=said["price"], available=said["available"])
        elif w == "name":
            p.data["item"] = _fix_name(_clean_name(text))       # "mushroom biryani" -> "Mushroom Biryani"
            said = self.parse_change("add " + text, "add " + text) or {}
            if said.get("item") and said.get("category") and said.get("price") is None:   # "Masala Dosa for Tiffin"
                p.data.update(item=said["item"], category=said["category"])
        elif w == "description":
            low_d = (text or "").strip().lower()
            if re.fullmatch(r"\s*(?:skip|none|no|na|n/a|ill?a|illai|onnum\s+illa|venam|vendam|வேண்டாம்|இல்ல|இல்லை)\s*[.!?]*\s*", low_d, re.I):
                p.data["description"] = ""
                p.data["desc_asked"] = True
            elif p.data.get("price") is None and re.fullmatch(r"\s*(?:rs\.?|₹)?\s*\d+(?:\.\d{1,2})?\s*", low_d, re.I):
                v = _price(text)
                if v is not None:
                    p.data["price"] = v
            else:
                p.data["description"] = text.strip()[:255]
                p.data["desc_asked"] = True
        elif w == "photo":
            txt = (text or "").strip()
            if txt.startswith("/media/menu/") or txt.startswith("data/menu_photos/"):
                p.data["photo"] = txt[:255]
                p.data["photo_checked"] = True
            elif re.fullmatch(r"\s*(?:skip|continue|ok|okay|sari|seri|yes|no|illa|illai|none|venam|vendam|பரவால்ல|வேண்டாம்|இல்ல|இல்லை)\s*[.!?]*\s*", txt, re.I):
                p.data["photo"] = p.data.get("photo") or None
                p.data["photo_checked"] = True
            else:
                return {"en": f"Please upload a photo for {p.data['item']} via the app camera/gallery, or say 'skip' to continue without a photo.",
                        "ta": f"{p.data['item']}-க்கு ஆப் கேமரா/கேலரி வழியா போட்டோ அப்லோட் பண்ணுங்க, இல்ல 'skip' சொல்லுங்க.",
                        "tanglish": f"{p.data['item']}-ku app camera/gallery vazhiya photo upload pannunga, illa 'skip' sollunga."}.get(
                    lang, f"Please upload a photo for {p.data['item']}, or say 'skip'.")
        elif w == "price":
            v = _price(text)
            if v is None:
                return msg("bad_price", lang)
            p.data["price"] = v
        elif w == "category":
            # "add it to Snacks" / "Drinks la" -> "Snacks" / "Drinks"
            p.data["category"] = _clean_name(text) if self._match_category(text, self._categories()) \
                else _clean_name(_strip_command(text)) or _clean_name(text)
        elif w == "pick":
            m = re.search(r"\d+", text)
            if not m or not (1 <= int(m.group()) <= len(p.choices)):
                return msg("pick", lang, items=self._numbered(p.choices))
            p.data["target"] = p.choices[int(m.group()) - 1]
        elif w == "change_value":
            f = p.data.pop("asked_field", None)
            if f == "price":
                v = _price(text) or _price(english)
                if v is None:
                    p.data["asked_field"] = f
                    return msg("bad_price", lang)
                p.data["price"] = v
            elif f == "new_name":
                p.data["new_name"] = _clean_name(text)
            elif f == "category":
                known = self._match_category(text, self._categories())
                p.data["category"] = known["category_name"] if known else _clean_name(_strip_command(text)) or _clean_name(text)
            elif f == "description":
                p.data["description"] = text.strip()[:255]
        elif w == "change":
            low = f"{text} {english}".lower()
            field_only = _field_only(text) or _field_only(english)
            if field_only:                      # "price" alone: ask for the new value
                p.data["asked_field"] = field_only
                p.waiting = "change_value"
                name = p.data["target"]["product_name"]
                if field_only == "category":
                    return msg("ask_new_category", lang, name=name,
                               cats=", ".join(c["category_name"] for c in self._categories()) or "-")
                return msg(f"ask_new_{'name' if field_only == 'new_name' else field_only}", lang, name=name)
            direct = False
            if re.search(r"price|vilai|rate|rs|₹|rupee|விலை", low) or re.fullmatch(r"\s*\d+(\.\d+)?\s*", text):
                v = _price(text) or _price(english)
                if v:
                    p.data["price"], direct = v, True
            if re.search(r"out of stock|unavailable|not available|illa|kidaikkathu|stock la illa|கிடைக்காது", low):
                p.data["available"], direct = False, True
            elif re.search(r"\bavailable\b|in stock|kidaikkum|கிடைக்கும்", low):
                p.data["available"], direct = True, True
            m = re.search(r"(?:rename|name)\s+(?:it\s+)?(?:to|as)?\s*(.+)$", text, re.I)
            if m and _clean_name(m.group(1)):
                p.data["new_name"], direct = _clean_name(m.group(1)), True
            if direct:
                return self._advance(lang)
            d = self._extract(f"For the dish '{p.data['target']['product_name']}': {english}")
            for k in ("new_name", "category", "description", "available", "bestseller"):
                if d.get(k) not in (None, ""):
                    p.data[k] = d[k]
            if d.get("price") not in (None, ""):
                p.data["price"] = _price(str(d["price"]))
        return self._advance(lang)

    def cancel(self):
        self.pending = None

    def form_data(self) -> dict | None:
        """The dish change being filled in, for the app to show as a live form."""
        p = self.pending
        if not p:
            return None
        d, t = p.data, p.data.get("target") or {}
        f = {"product_name": d.get("item") or t.get("product_name"), "price": float(d["price"]) if d.get("price") else None,
             "category": d.get("category") or t.get("category_name"), "description": d.get("description"),
             "photo": d.get("photo") or t.get("image")}
        if t:
            f["menu_item_id"] = t.get("id")
            f["current_price"] = float(t["price"]) if t.get("price") is not None else None
        if p.action == "edit":
            try:
                f["changes"] = {c[0]: (float(c[1]) if isinstance(c[1], (int, float)) or hasattr(c[1], "as_tuple") else c[1])
                                for c in self._changes(__import__('language').EN)} if t else {}
            except Exception:
                f["changes"] = {}
        return {"form_type": f"menu_{p.action}", "fields": f, "step": p.waiting, "completed": p.waiting == "confirm"}

    # ---- state machine -------------------------------------------------------
    @staticmethod
    def _numbered(items: list[dict]) -> str:
        return "\n".join(f"{n}. {i['product_name']} - Rs.{_money(i['price'])}" for n, i in enumerate(items, 1))

    def _advance(self, lang: str) -> str:
        p = self.pending
        d = p.data
        if p.action == "add":
            if not d.get("item"):
                p.waiting = "name"
                return msg("ask_name", lang)
            if not d.get("desc_asked") and not d.get("description"):
                p.waiting = "description"
                return {"en": f"Please enter a short description for {d['item']} (or say 'skip').",
                        "ta": f"{d['item']}-க்கு ஒரு சின்ன விளக்கம் (description) சொல்லுங்க பாஸ் (இல்லைன்னா 'skip' சொல்லுங்க).",
                        "tanglish": f"{d['item']}-ku oru chinna description sollunga boss (illaina 'skip' sollunga)."}.get(
                    lang, f"Please enter a short description for {d['item']} (or say 'skip').")
            if not d.get("price"):
                p.waiting = "price"
                return msg("ask_price", lang, name=d["item"])
            cats = self._categories()
            if not d.get("category"):
                p.waiting = "category"
                names = ", ".join(c["category_name"] for c in cats) or "-"
                return msg("ask_category", lang, name=d["item"], cats=names)
            if not d.get("photo_checked"):
                p.waiting = "photo"
                return {"en": f"Please capture or upload a photo for {d['item']} (via camera/gallery), or say 'skip' to continue without a photo.",
                        "ta": f"{d['item']}-க்கு போட்டோ அப்லோட் பண்ணுங்க பாஸ் (கேமரா/கேலரி), இல்ல போட்டோ இல்லாமல் தொடர 'skip' சொல்லுங்க.",
                        "tanglish": f"{d['item']}-ku photo upload pannunga boss (camera/gallery), illa photo illama continue panna 'skip' sollunga."}.get(
                    lang, f"Please upload a photo for {d['item']}, or say 'skip' to continue.")
            cat = self._match_category(d["category"], cats)
            d["category_id"] = cat["id"] if cat else None
            if cat:
                d["category"] = cat["category_name"]
            extra = f" - {d['description']}" if d.get("description") else ""
            p.waiting = "confirm"
            return msg("confirm_add", lang, name=d["item"], price=_money(d["price"]), category=d["category"],
                       newcat="" if cat else msg("newcat", lang), extra=extra)

        # edit / remove: first resolve the target dish
        if "target" not in d:
            if not d.get("item"):
                p.waiting = "which"
                return msg("ask_which_item", lang, verb=VERBS[p.action][lang])
            matches, similar = self._find_items(d["item"])
            if d.get("choose_from"):                 # never pick one of several look-alike dishes blindly
                wanted = {n.lower() for n in d.pop("choose_from")}
                pick = [i for i in self._items() if i["product_name"].lower() in wanted]
                if len(pick) > 1:
                    matches = pick
            if not matches:
                name = d["item"]
                p.waiting = "which"
                d["item"] = None
                sim = msg("similar", lang, items=", ".join(similar)) if similar else ""
                return msg("not_found", lang, name=name, similar=sim)
            if len(matches) > 1:
                p.waiting, p.choices = "pick", matches[:10]
                return msg("pick", lang, items=self._numbered(p.choices))
            d["target"] = matches[0]

        t = d["target"]
        if p.action == "remove":
            p.waiting = "confirm"
            return {"en": f"Okay, delete {t['product_name']} from the menu? Yes / No",
                    "ta": f"ஓகே, {t['product_name']}-ஐ மெனுவிலிருந்து டெலீட் பண்ணிடவா? Yes / No",
                    "tanglish": f"Okay, {t['product_name']}-ah menu-la irundhu delete pannidava? Yes / No"}.get(
                lang, f"Okay, delete {t['product_name']} from the menu? Yes / No")

        changes = self._changes(lang)
        if not changes and d.get("available") is not None and d.get("price") is None and not d.get("new_name") \
                and bool(t.get("is_available")) == d["available"]:
            self.pending = None                  # "chicken gravy in stock" when it already is: nothing to change
            state = {"en": "already in stock", "ta": "ஏற்கனவே ஸ்டாக்கில் உள்ளது", "tg": "already stock la irukku"} \
                if d["available"] else {"en": "already out of stock", "ta": "ஏற்கனவே ஸ்டாக் இல்லை என்று உள்ளது",
                                        "tg": "already out of stock nu irukku"}
            key = "ta" if lang == "ta" else ("en" if lang == "en" else "tg")
            return f"{t['product_name']} {state[key]}." if key != "tg" else f"{t['product_name']} {state[key]} boss."
        if not changes:
            p.waiting = "change"
            return msg("ask_change", lang, name=t["product_name"])
        p.waiting = "confirm"
        return msg("confirm_edit", lang, name=t["product_name"], changes="; ".join(c[2] for c in changes))

    def _changes(self, lang: str) -> list[tuple[str, object, str]]:
        """-> [(column, new value, human label)] for an edit."""
        d, t = self.pending.data, self.pending.data["target"]
        out = []
        if d.get("price") and float(d["price"]) != float(t["price"]):
            out.append(("price", d["price"], FIELD_LABELS["price"][lang].format(old=_money(t["price"]),
                                                                                 new=_money(d["price"]))))
        if d.get("new_name") and d["new_name"] != t["product_name"]:
            out.append(("product_name", d["new_name"],
                        FIELD_LABELS["product_name"][lang].format(old=t["product_name"], new=d["new_name"])))
        if d.get("description"):
            out.append(("description", d["description"],
                        FIELD_LABELS["description"][lang].format(new=d["description"])))
        if d.get("category") and d["category"] != (t.get("category_name") or ""):
            out.append(("category", d["category"],
                        FIELD_LABELS["category"][lang].format(old=t.get("category_name") or "-", new=d["category"])))
        if isinstance(d.get("available"), bool) and bool(t["is_available"]) != d["available"]:
            out.append(("is_available", int(d["available"]),
                        FIELD_LABELS["is_available"][lang].format(new=AVAIL_WORD[d["available"]][lang])))
        if isinstance(d.get("bestseller"), bool) and bool(t["is_bestseller"]) != d["bestseller"]:
            out.append(("is_bestseller", int(d["bestseller"]),
                        FIELD_LABELS["is_bestseller"][lang].format(new=YES_NO_WORD[d["bestseller"]][lang])))
        return out

    def _category_id(self, cur, name: str) -> int:
        cur.execute("SELECT id, category_name FROM menu_categories WHERE vendor_id=%s", (self.vendor_id,))
        cat = self._match_category(name, cur.fetchall())
        if cat:
            return cat["id"]
        cur.execute("INSERT INTO menu_categories (vendor_id, category_name) VALUES (%s, %s)",
                    (self.vendor_id, name[:255]))
        return cur.lastrowid

    def categories(self) -> list[str]:
        """The vendor's menu category names (for "which category?")."""
        return [c["category_name"] for c in self._categories() if c.get("category_name")]

    def add_dish(self, name: str, price: float, category: str) -> dict:
        """Add one dish to THIS vendor's menu (used by the offer poster / video flow). Raises on a database error.
        The category is matched to an existing one (typos allowed) or created. Returns the new menu item."""
        if not name or PROMO_WORD.search(name):
            raise ValueError(f"not a dish name: {name!r}")       # "offer" / "ஆஃபர்" never goes into the menu
        v = self.vendor_id
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, product_name, price FROM menu_items WHERE vendor_id=%s AND LOWER(product_name)=LOWER(%s)",
                            (v, name.strip()))
                row = cur.fetchone()
                if row:                                   # added meanwhile (another tab): use it, never a duplicate
                    return row
                cat_id = self._category_id(cur, category)
                cur.execute("INSERT INTO menu_items (vendor_id, menu_category_id, product_name, price, "
                            "description, is_available, is_bestseller) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                            (v, cat_id, name.strip()[:255], float(price), None, 1, 0))
                new_id = cur.lastrowid
            conn.commit()
        return {"id": new_id, "product_name": name.strip()[:255], "price": float(price)}

    def _execute(self, lang: str) -> str:
        p, v = self.pending, self.vendor_id
        d = p.data
        self.pending = None
        try:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    if p.action != "add":   # the dish must still belong to this vendor
                        cur.execute("SELECT id FROM menu_items WHERE id=%s AND vendor_id=%s FOR UPDATE",
                                    (d["target"]["id"], v))
                        if not cur.fetchone():
                            raise RuntimeError("item not found for this vendor")
                    if p.action == "add":
                        cat_id = self._category_id(cur, d["category"])
                        if d.get("photo"):
                            try:
                                cur.execute("INSERT INTO menu_items (vendor_id, menu_category_id, product_name, image, price, "
                                            "description, is_available, is_bestseller) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                                            (v, cat_id, d["item"], d["photo"], d["price"], d.get("description"),
                                             1 if d.get("available") is not False else 0, 1 if d.get("bestseller") else 0))
                            except pymysql.err.OperationalError:
                                cur.execute("INSERT INTO menu_items (vendor_id, menu_category_id, product_name, price, "
                                            "description, is_available, is_bestseller) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                            (v, cat_id, d["item"], d["price"], d.get("description"),
                                             1 if d.get("available") is not False else 0, 1 if d.get("bestseller") else 0))
                        else:
                            cur.execute("INSERT INTO menu_items (vendor_id, menu_category_id, product_name, price, "
                                        "description, is_available, is_bestseller) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                        (v, cat_id, d["item"], d["price"], d.get("description"),
                                         1 if d.get("available") is not False else 0, 1 if d.get("bestseller") else 0))
                        done = msg("done_add", lang, name=d["item"], price=_money(d["price"]))
                    elif p.action == "remove":
                        cur.execute("DELETE FROM menu_items WHERE id=%s AND vendor_id=%s", (d["target"]["id"], v))
                        done = msg("done_remove", lang, name=d["target"]["product_name"])
                    else:
                        self.pending = p            # _changes reads self.pending
                        changes = self._changes(lang)
                        self.pending = None
                        sets, vals = [], []
                        for col, val, _ in changes:
                            if col == "category":
                                col, val = "menu_category_id", self._category_id(cur, val)
                            sets.append(f"`{col}`=%s")
                            vals.append(val)
                        if sets:
                            cur.execute(f"UPDATE menu_items SET {', '.join(sets)} WHERE id=%s AND vendor_id=%s",
                                        (*vals, d["target"]["id"], v))
                        done = msg("done_edit", lang, name=d["target"]["product_name"],
                                   changes="; ".join(c[2] for c in changes) if changes else "updated")
                conn.commit()
                if p.action == "edit":
                    with conn.cursor() as cur:
                        cur.execute("SELECT product_name, price, is_available FROM menu_items WHERE id=%s AND vendor_id=%s",
                                    (d["target"]["id"], v))
                        vrow = cur.fetchone()
                        if not vrow:
                            raise RuntimeError("updated item not found after commit")
                        if d.get("price") and float(vrow[1]) != float(d["price"]):
                            raise RuntimeError("price verification mismatch after commit")
                        if d.get("new_name") and vrow[0] != d["new_name"]:
                            raise RuntimeError("name verification mismatch after commit")
            # the dish just worked on, for a later "video create pannu" with no dish (a removed dish is not offered)
            self.last_dish = None if p.action == "remove" else (
                d["item"] if p.action == "add" else d.get("new_name") or d["target"]["product_name"])
            return done
        except Exception as e:
            print("menu write error:", repr(e), flush=True)
            return msg("write_failed", lang)
