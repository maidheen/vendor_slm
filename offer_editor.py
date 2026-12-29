"""Create an offer by chat, step by step (Personal Secretary tab only).

    "oru offer podu" / "create an offer" / "biryani ku 10% discount podu"

Asks only what is missing: offer type (percentage / fixed), the value, the target (all items, one dish or one
category) and the last day. Shows a summary and inserts into `offers` only after Yes. Uses the menu-writer account
(SELECT on the menu, SELECT + INSERT on offers) and only ever for this vendor.

Times: like the app, validity_from / validity_to are stored in UTC; the vendor speaks in IST.
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
from dataclasses import dataclass, field

import pymysql

import config as C
import language as L
import step_interpreter
import tanglish_normalizer
from hr_editor import _money, _t, parse_date

EN, TA, TG = L.EN, L.TA, L.TANGLISH
IST = dt.timedelta(hours=5, minutes=30)
LOG_FILE = os.getenv("SLM_OFFER_LOG") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "offer_changes.log")

OFFER = re.compile(r"\b(offers?|ofer\w*|discount\w*|dicount\w*|thallupadi|deal)\b|தள்ளுபடி|சலுகை|ஆஃபர்", re.I)
DO = re.compile(r"\b(podu|poda\w*|podu\w*|potu\w*|podunga|create\w*|add|new|pudhu|puthu|set|venum|vendum|kudu|kudunga|"
                r"pann\w*|make|give|start|launch|run)\b|போடு|கொடு", re.I)
ASKING = re.compile(r"\b(maathiri\w*|mathiri\w*|madhiri\w*|maadhiri\w*|ideas?|suggest\w*|yosanai|tips?|kind|type|podalama\w*|eppadi|epdi|boost\w*|enna|evlo|ethana|list|show|kaat\w*|active|eppo|when|what|which|how\s+many|irukk?a|irukk?u|"
                    r"yaaru|ethu|edhu|status|expire\w*|mudi\w*)\b|\?|என்ன|எவ்வளவு", re.I)
HOWTO = re.compile(r"\b(eppadi|epadi|epdi|eppdi|epudi|how)\b|எப்படி", re.I)
PERCENT = re.compile(r"(\d{1,2}(?:\.\d)?)\s*(%|percent\w*|per\s*cent|sathaveetham|sadhaveedham)|சதவீத", re.I)
FIXED = re.compile(r"(?:rs\.?|₹|inr)\s*(\d{1,5})|\b(\d{1,5})\s*(?:rs|rupees?|rupa\w*|ruba\w*|ரூபாய்|ரூ|discount|off|thallupadi|kurai\w*)\b(?!\s*%)", re.I)
ALL = re.compile(r"\b(all|ellaa?|ella|ellathu\w*|ellathukkum|motham|full\s+menu|every\w*|whole)\b|எல்லா", re.I)
T_PERCENT = re.compile(r"\b(percent\w*|percentage|%)|%|சதவீத", re.I)
T_FIXED = re.compile(r"\b(fixed|flat|amount|rupees?|rs|rupa\w*|ruba\w*|kurai\w*)\b|ரூபாய்", re.I)
DAYS = re.compile(r"\b(\d{1,3})\s*(days?|naal\w*|nal)\b|(\d{1,3})\s*நாள்", re.I)
WEEK = re.compile(r"\b(one\s+week|a\s+week|oru\s+vaaram|week|vaaram|varam)\b|வாரம்", re.I)
MONTH_END = re.compile(r"\b(month\s+end|end\s+of\s+(the\s+)?month|maasa?\s+kadaisi\w*|masam\s+kadaisi\w*)\b", re.I)
STOP = {"oru", "a", "an", "the", "offer", "offers", "discount", "podu", "podanum", "create", "add", "new", "pudhu", "set",
        "ku", "kku", "ukku", "ah", "la", "kuu", "kkuu", "ukkuu", "uku", "oda", "odu", "le", "um", "aa", "for", "on", "to", "of", "venum", "pannu", "pannunga", "please", "pls", "item",
        "items", "dish", "dishes", "menu", "percent", "rs", "off", "kudu", "kudunga", "flat", "fixed", "today", "inniku",
        "naalaiku", "tomorrow", "till", "until", "varai", "varaikkum", "valid", "days", "day", "naal", "week", "vaaram",
        "panriya", "panriyaa", "pannriya", "pannriyaa", "pannuraa", "panra", "pannra", "podriya", "podriyaa", "poduraa",
        "thariya", "thariyaa", "tharriya", "tharriyaa", "machan", "da", "bro", "boss", "sari", "seri"}


@dataclass
class Pending:
    action: str
    data: dict = field(default_factory=dict)
    waiting: str | None = None
    options: list = field(default_factory=list)


class OfferEditor:
    def __init__(self, vendor_id: int):
        self.vendor_id = vendor_id
        self.pending: Pending | None = None

    # ------------------------------------------------------------ db
    def _conn(self):
        return pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.WRITER_DB_USER, password=C.WRITER_DB_PASSWORD,
                               database=C.DB_NAME, autocommit=False, charset="utf8mb4", read_timeout=C.QUERY_TIMEOUT_S,
                               cursorclass=pymysql.cursors.DictCursor)

    def _rows(self, sql: str, args=()) -> list[dict]:
        conn = self._conn()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, args)
                return list(cur.fetchall())
        finally:
            conn.close()

    def _items(self) -> list[dict]:
        return self._rows("SELECT id, product_name, price FROM menu_items WHERE vendor_id = %s ORDER BY id", (self.vendor_id,))

    def _categories(self) -> list[dict]:
        return self._rows("SELECT id, category_name FROM menu_categories WHERE vendor_id = %s ORDER BY id", (self.vendor_id,))

    # ------------------------------------------------------------ state
    @property
    def awaiting_confirm(self) -> bool:
        return bool(self.pending and self.pending.waiting == "confirm")

    def cancel(self):
        self.pending = None

    @staticmethod
    def is_offer_create(text: str) -> bool:
        # a poster / video word makes it an offer POSTER / VIDEO (media_bridge), never an in-app offer
        import tanglish_normalizer
        norm = tanglish_normalizer.spoken_offer(tanglish_normalizer.fix_voice_words(tanglish_normalizer.fix_typos(text)))
        if re.search(r"\b(videos?|posters?|banners?|reels?|v[ie]{1,2}d[iey]{1,2}y?o\w*|pos[dt]h?ar\w*)\b|வீடியோ|போஸ்டர்", norm, re.I):
            return False
        # "chicken biryani ku 20% offer ready pannithaa?": a value and a doing word make it a request, "?" or not
        valued = bool(re.search(r"\d{1,2}\s*%|\brs\.?\s*\d|\d+\s*(?:rs|rupees?)\b|\bbuy\s*\d", norm, re.I))
        return bool(OFFER.search(norm) and DO.search(norm) and (valued or not ASKING.search(norm))
                    and not HOWTO.search(norm))

    def is_new_command(self, text: str) -> bool:
        return bool(self.pending and self.pending.waiting != "confirm" and self.is_offer_create(text) and len(text.split()) >= 3)

    def form_data(self) -> dict | None:
        p = self.pending
        if not p:
            return None
        d = p.data
        t = d.get("target")
        fields = {"offer_type": d.get("otype"), "offer_value": d.get("value"),
                  "offer_target_type": None if not t else ("all" if t == "all" else t["type"]),
                  "offer_target_id": t["id"] if isinstance(t, dict) else None,
                  "offer_target_name": "all items" if t == "all" else (t or {}).get("name"),
                  "validity_to": d["until"].isoformat() if d.get("until") else None}
        return {"form_type": "offer", "fields": fields, "step": p.waiting, "completed": p.waiting == "confirm"}

    # ------------------------------------------------------------ parsing
    def _find_target(self, text: str) -> tuple[dict | str | None, list[dict]]:
        """-> (target, several matches to choose from)."""
        if ALL.search(text):
            return "all", []
        import tanglish_normalizer        # "briyanikuu" -> "biryani kuu": the case ending never reaches the lookup
        text = tanglish_normalizer.clean_typing(text, {w for w in self._all_words() if len(w) >= 4})
        words = [w for w in re.findall(r"[^\W\d_]+", text.lower()) if w not in STOP and len(w) > 2]
        if not words:
            return None, []
        def near(w, xs):
            return any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.8 for x in xs)
        menu_words = self._all_words()
        words = [w for w in words if near(w, menu_words)]      # only the words that are in this menu ("biryani")
        if not words:
            return None, []
        hits = []
        for i in self._items():
            name_words = re.findall(r"[^\W\d_]+", i["product_name"].lower())
            if all(near(w, name_words) for w in words):
                hits.append({"type": "item", "id": i["id"], "name": i["product_name"], "price": i["price"]})
        said = " ".join(words)
        exact = [h for h in hits if " ".join(re.findall(r"[^\W\d_]+", h["name"].lower())) == said]
        if len(exact) == 1:                        # "Veg Biryani": that dish, not "Veg. Family Biryani"
            return exact[0], []
        cats = [{"type": "category", "id": c["id"], "name": c["category_name"]} for c in self._categories()
                if any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.85 for w in words
                       for x in re.findall(r"[^\W\d_]+", c["category_name"].lower()))]
        if cats and not hits:
            hits = cats
        if len(hits) == 1:
            return hits[0], []
        return None, hits[:10]

    def _all_words(self) -> set[str]:
        if not hasattr(self, "_words"):
            self._words = {x for i in self._items() for x in re.findall(r"[^\W\d_]+", i["product_name"].lower())} | \
                          {x for c in self._categories() for x in re.findall(r"[^\W\d_]+", c["category_name"].lower())}
        return self._words

    @staticmethod
    def _until(text: str) -> dt.date | None:
        today = dt.date.today()
        m = DAYS.search(text)
        if m:
            n = int(m.group(1) or m.group(3))
            return today + dt.timedelta(days=max(n - 1, 0)) if 1 <= n <= 365 else None
        if MONTH_END.search(text):
            nxt = (today.replace(day=28) + dt.timedelta(days=4))
            return nxt - dt.timedelta(days=nxt.day)
        if WEEK.search(text):
            return today + dt.timedelta(days=6)
        d = parse_date(text)
        return d if d and d >= today else None

    _DROP_RE = re.compile(
        r"(?:rs\.?|rupees?|₹)?\s*(\d{2,5})\s*(?:rs\.?|rupees?|₹)?\s*(?:irukku|iruku|ah|a)?\s*,?\s*"
        r"(?:adhu|athu|to|->|from|la\s*irundhu|irundhu|was)?\s*(?:rs\.?|rupees?|₹)?\s*(\d{2,5})\s*(?:rs\.?|rupees?|₹|ku|kku)\b",
        re.I)

    def _value(self, text: str) -> tuple[str | None, float | None]:
        text = tanglish_normalizer.spoken_offer(text)       # "duventti parsand" -> "20 percent"
        m = PERCENT.search(text)
        if m and m.group(1):
            return "percentage", float(m.group(1))
        drop = self._DROP_RE.search(text)
        if drop:
            old_p, new_p = int(drop.group(1)), int(drop.group(2))
            if old_p > new_p > 0:
                return "fixed", float(old_p - new_p)
        m = FIXED.search(text)
        if m:
            return "fixed", float(m.group(1) or m.group(2))
        m_op = re.search(r"(?<!%)\b(\d{2,5})\s*(?:ku|kku)?\s*offer\b", text, re.I)
        if m_op:
            return "fixed", float(m_op.group(1))
        return None, None

    # ------------------------------------------------------------ flow
    def start(self, text: str, lang: str) -> str | None:
        if not self.is_offer_create(text):
            return None
        import tanglish_normalizer
        text = tanglish_normalizer.spoken_offer(tanglish_normalizer.fix_voice_words(text))
        otype, value = self._value(text)
        rest = PERCENT.sub(" ", self._DROP_RE.sub(" ", FIXED.sub(" ", text)))
        target, options = self._find_target(rest)
        if otype == "fixed" and value and isinstance(target, dict) and target.get("type") == "item" and target.get("price"):
            import media_bridge
            _, resolved_txt, _ = media_bridge.resolve_price_offer(
                target["price"], None, f"RS.{int(value) if value == int(value) else value} OFF", text)
            if resolved_txt:
                m_res = re.fullmatch(r"RS\.(\d+(?:\.\d+)?)\s+OFF", resolved_txt, re.I)
                if m_res:
                    value = float(m_res.group(1))
        self.pending = Pending(action="offer_create", data={"otype": otype, "value": value, "target": target,
                                                            "until": self._until(text), "lang": lang})
        if options:
            self.pending.options = options
        return self._advance(lang)

    def _advance(self, lang: str) -> str:
        p, d = self.pending, self.pending.data
        d["tries"] = 0
        if not d.get("otype"):
            p.waiting = "otype"
            return _t(lang, "Okay, a new offer. Is it a percentage discount (like 10%) or a fixed amount off (like Rs.50)?",
                      "சரி, புதிய சலுகை. சதவீத தள்ளுபடியா (10% போல) அல்லது குறிப்பிட்ட தொகையா (Rs.50 போல)?",
                      "Sari, pudhu offer. Percentage discount ah (10% maadhiri) illa fixed amount ah (Rs.50 maadhiri)?")
        if not d.get("value"):
            p.waiting = "value"
            if d["otype"] == "percentage":
                return _t(lang, "How many percent off?", "எத்தனை சதவீதம் தள்ளுபடி?", "Evlo percent discount?")
            return _t(lang, "How many rupees off?", "எத்தனை ரூபாய் குறைக்க வேண்டும்?", "Evlo rupees kuraikkanum?")
        if not d.get("target"):
            p.waiting = "target"
            if p.options:
                return _t(lang, "Which one? Reply with the number, or say \"all\":", "எது? எண்ணைச் சொல்லுங்கள், அல்லது \"எல்லாம்\":",
                          "Edhu? Number sollunga, illa \"ellaam\" nu sollunga:") + "\n" + self._options_text()
            return _t(lang, "For which dish or category? Or say \"all\" for the whole menu.",
                      "எந்த உணவு அல்லது வகைக்கு? முழு மெனுவுக்கு \"எல்லாம்\" என்று சொல்லுங்கள்.",
                      "Endha dish ku illa category ku? Full menu ku na \"ellaam\" nu sollunga.")
        if not d.get("until"):
            p.waiting = "until"
            return _t(lang, "Until which day? (for example \"7 days\", \"this week\", \"30 Dec\")",
                      "எந்த நாள் வரை? (உதாரணம்: \"7 நாள்\", \"30 Dec\")", "Endha naal varaikkum? (udharanam: \"7 naal\", \"oru vaaram\", \"30 Dec\")")
        p.waiting = "confirm"
        return self._summary(lang)

    def _options_text(self) -> str:
        return "\n".join(f"{i}. {o['name']}" + (f" - Rs.{_money(o['price'])}" if o.get("price") is not None else " (category)")
                         for i, o in enumerate(self.pending.options, 1))

    def _value_text(self, lang: str) -> str:
        d = self.pending.data
        if d["otype"] == "percentage":
            return f"{_money(d['value'])}%" + _t(lang, " off", " தள்ளுபடி", " discount")
        return f"Rs.{_money(d['value'])}" + _t(lang, " off", " குறைவு", " kammi")

    def _summary(self, lang: str) -> str:
        d = self.pending.data
        t = d["target"]
        on = _t(lang, "the whole menu", "முழு மெனு", "full menu") if t == "all" else (
            t["name"] + (_t(lang, " (category)", " (வகை)", " (category)") if t["type"] == "category" else ""))
        until = f"{d['until']:%d %b %Y}"
        warn = ""
        if t != "all" and t["type"] == "item" and d["otype"] == "fixed" and t.get("price") is not None and d["value"] >= float(t["price"]):
            warn = _t(lang, f"\n⚠️ That is not less than its price (Rs.{_money(t['price'])}).", f"\n⚠️ இது அதன் விலையை விட குறைவு அல்ல (Rs.{_money(t['price'])}).",
                      f"\n⚠️ Idhu adhoda vilai (Rs.{_money(t['price'])}) ah vida kammi illa.")
        return _t(lang, f"Please confirm the new offer: {self._value_text(lang)} on {on}, from now until {until}.",
                  f"புதிய சலுகையை உறுதி செய்யுங்கள்: {on} - {self._value_text(lang)}, இப்போது முதல் {until} வரை.",
                  f"Pudhu offer confirm pannunga: {on} ku {self._value_text(lang)}, ippo irundhu {until} varaikkum.") + warn

    def reply(self, text: str, lang: str) -> str:
        p = self.pending
        if p is None:
            return ""
        if self.is_new_command(text):
            self.pending = None
            return self.start(text, lang) or ""
        p.data["tries"] = p.data.get("tries", 0) + 1
        if p.data["tries"] > 4:
            self.pending = None
            return _t(lang, "I could not follow that, so no offer was added. Please say it again.",
                      "புரியவில்லை, சலுகை சேர்க்கப்படவில்லை. மீண்டும் சொல்லுங்கள்.", "Puriyala, offer add aagala. Marubadi sollunga.")
        if L.NO_RE.match(text):
            self.pending = None
            return _t(lang, "Okay, no offer was added.", "சரி, சலுகை சேர்க்கப்படவில்லை.", "Sari, offer edhuvum podala.")
        d = p.data
        if p.waiting == "confirm":
            if L.YES_RE.match(text):
                return self._execute(lang)
            said = step_interpreter.confirm("Add this offer? (Yes / No)", text)   # by meaning, when the rules missed it
            if said is True:
                return self._execute(lang)
            if said is False:
                self.pending = None
                return _t(lang, "Okay, no offer was added.", "சரி, சலுகை சேர்க்கப்படவில்லை.", "Sari, offer edhuvum podala.")
            return _t(lang, "Please answer Yes or No.", "ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", "Yes illa No nu sollunga.")
        if p.waiting == "otype":
            otype, value = self._value(text)
            if otype:
                d["otype"], d["value"] = otype, value
            elif T_PERCENT.search(text):
                d["otype"] = "percentage"
            elif T_FIXED.search(text):
                d["otype"] = "fixed"
            else:
                return _t(lang, "Please say percentage or fixed amount.", "சதவீதம் அல்லது தொகை என்று சொல்லுங்கள்.",
                          "Percentage illa fixed amount nu sollunga.")
        elif p.waiting == "value":
            m = re.search(r"(\d{1,5}(?:\.\d{1,2})?)", text)
            v = float(m.group(1)) if m else None
            if v is None or v <= 0 or (d["otype"] == "percentage" and v > 90):
                return _t(lang, "Please give a number" + (" between 1 and 90." if d["otype"] == "percentage" else ", for example 50."),
                          "ஒரு எண்ணைச் சொல்லுங்கள்" + (" (1 முதல் 90)." if d["otype"] == "percentage" else ", உதாரணம் 50."),
                          "Oru number sollunga" + (" (1 la irundhu 90 varaikkum)." if d["otype"] == "percentage" else ", udharanam 50."))
            d["value"] = v
        elif p.waiting == "target":
            from media_bridge import pick_option        # "2", "first one", "muthalla irukkira", "முதல்ல"
            i = pick_option(text, len(p.options)) if p.options else None
            if i is not None:
                d["target"] = p.options[i]
            else:
                target, options = self._find_target(text)
                if target:
                    d["target"] = target
                elif options:
                    p.options = options
                else:
                    return _t(lang, "I could not find that dish or category in your menu. Say the dish name, or \"all\".",
                              "அந்த உணவு / வகை உங்கள் மெனுவில் இல்லை. உணவின் பெயர் அல்லது \"எல்லாம்\" சொல்லுங்கள்.",
                              "Andha dish / category unga menu la illa. Dish peru sollunga, illa \"ellaam\".")
        elif p.waiting == "until":
            u = self._until(text)
            if not u:
                return _t(lang, "Please say a day from today on, for example \"7 days\" or \"30 Dec\".",
                          "இன்று முதல் ஒரு நாளைச் சொல்லுங்கள், உதாரணம் \"7 நாள்\".", "Inniku la irundhu oru naal sollunga, udharanam \"7 naal\" illa \"30 Dec\".")
            d["until"] = u
        return self._advance(lang)

    # ------------------------------------------------------------ write
    def _execute(self, lang: str) -> str:
        p, v = self.pending, self.vendor_id
        self.pending = None
        d = p.data
        t = d["target"]
        value = {"percentage": d["value"]} if d["otype"] == "percentage" else {"amount": d["value"]}
        value = {k: (int(x) if float(x) == int(x) else x) for k, x in value.items()}
        start = dt.datetime.utcnow().replace(microsecond=0)
        until = dt.datetime.combine(d["until"], dt.time(23, 59, 59)) - IST          # end of that day in India, in UTC
        conn = self._conn()
        try:
            with conn.cursor() as cur:
                if t != "all":                     # the dish / category must still be this vendor's
                    table = "menu_items" if t["type"] == "item" else "menu_categories"
                    if cur.execute(f"SELECT id FROM {table} WHERE id = %s AND vendor_id = %s", (t["id"], v)) != 1:
                        raise RuntimeError("target not found for this vendor")
                n = cur.execute("INSERT INTO offers (vendor_id, offer_target_type, offer_target_id, offer_type, offer_value, "
                                "validity_from, validity_to) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                                (v, None if t == "all" else t["type"], None if t == "all" else t["id"], d["otype"],
                                 json.dumps(value), start, until))
                if n != 1:
                    raise RuntimeError(f"expected 1 row, changed {n}")
            conn.commit()
        except Exception as e:
            conn.rollback()
            self._log(p, f"FAILED: {e!r}")
            return _t(lang, "Sorry, the offer could not be saved. Nothing was changed.", "மன்னிக்கவும், சலுகையைச் சேமிக்க முடியவில்லை.",
                      "Mannikkavum, offer save aagala. Edhuvum maaralai.")
        finally:
            conn.close()
        self._log(p, "done")
        self.pending = p                           # for the summary text only
        what = self._value_text(lang)
        self.pending = None
        on = _t(lang, "the whole menu", "முழு மெனு", "full menu") if t == "all" else t["name"]
        return _t(lang, f"Done. The offer is live: {what} on {on} until {d['until']:%d %b %Y}.",
                  f"முடிந்தது. சலுகை தொடங்கியது: {on} - {what}, {d['until']:%d %b %Y} வரை.",
                  f"Mudinjuduchu. Offer live aagiduchu: {on} ku {what}, {d['until']:%d %b %Y} varaikkum.")

    def _log(self, p: Pending, result: str) -> None:
        try:
            os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
            entry = {"time": dt.datetime.now().isoformat(timespec="seconds"), "db": C.DB_NAME, "vendor": self.vendor_id,
                     "action": p.action, "result": result, "data": {k: str(x) for k, x in p.data.items()}}
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:
            pass


def sync_offer_to_menu(vendor_id: int, dish_name: str, discount: float | None = None, offer_text: str | None = None) -> bool:
    """Syncs an AI poster/video offer into ziddu_db.offers so customers browsing the menu see the active discount."""
    if not vendor_id or not dish_name:
        return False
    otype, val = None, None
    if discount is not None and float(discount) > 0:
        otype, val = "percentage", str(int(float(discount)) if float(discount) == int(float(discount)) else float(discount))
    elif offer_text:
        m = re.search(r"(\d+(?:\.\d+)?)", str(offer_text))
        if m and ("RS" in str(offer_text).upper() or "OFF" in str(offer_text).upper()):
            otype, val = "fixed", m.group(1)
    if not otype or not val:
        return False
    try:
        conn = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.WRITER_DB_USER, password=C.WRITER_DB_PASSWORD,
                               database=C.DB_NAME, charset="utf8mb4")
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM menu_items WHERE vendor_id = %s AND LOWER(product_name) = LOWER(%s) LIMIT 1",
                            (int(vendor_id), dish_name.strip()))
                row = cur.fetchone()
                if not row:
                    return False
                item_id = row[0]
                now = dt.datetime.now(IST).replace(tzinfo=None, microsecond=0)
                end = (now + dt.timedelta(days=6)).replace(hour=23, minute=59, second=59)
                cur.execute("INSERT INTO offers (vendor_id, offer_target_type, offer_target_id, offer_type, offer_value, "
                            "validity_from, validity_to) VALUES (%s, 'item', %s, %s, %s, %s, %s)",
                            (int(vendor_id), int(item_id), otype, val, now, end))
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception:
        return False
