"""Media bridge: the Personal Secretary's link to the Poster Generator SLM and the Offer Video SLM.

Both generators are separate microservices (config.POSTER_SERVICE_URL, config.VIDEO_SERVICE_URL).
This module never crashes the chat: every network or database problem becomes a polite message in
the vendor's language. Every public method returns a MediaResult:

    {"ok": bool, "text": "<reply for the chat>", "media": {"type": "poster" | "video", "url": "<full url>"} | None}
"""
from __future__ import annotations

import base64
import difflib
import hashlib
import hmac
import json
import re
import threading
from pathlib import Path
from urllib.parse import urljoin

import requests

import config as C
import step_interpreter
import tanglish_normalizer

EN, TA, TANGLISH = "en", "ta", "tanglish"


def _t(lang: str, en: str, ta: str, tg: str) -> str:
    return {EN: en, TA: ta, TANGLISH: tg}.get(lang, en)


def _rs(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"Rs.{f:,.0f}" if f == int(f) else f"Rs.{f:,.2f}"


def _pct(d) -> str:
    f = float(d)
    return f"{f:g}%"


def _ta_label(label: str) -> str:
    """"20% OFF" -> "20% தள்ளுபடி"; custom offers ("BUY 1 GET 1") stay as written on the poster."""
    m = re.fullmatch(r"([\d.]+%) OFF", label or "")
    return f"{m.group(1)} தள்ளுபடி" if m else label


# ---------------------------------------------------------------- fixed messages
def offline(kind: str, lang: str) -> str:
    if kind == "poster":
        return _t(lang, "Sorry, the Poster generator service is offline right now. Please try again in a little while.",
                  "மன்னிக்கவும், போஸ்டர் உருவாக்கும் சேவை இப்போது இயங்கவில்லை. சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கவும்.",
                  "Sorry, Poster generator service ippo offline la irukku. Konjam neram kazhichu try pannunga.")
    return _t(lang, "Sorry, the Video generator service is offline right now. Please try again in a little while.",
              "மன்னிக்கவும், வீடியோ உருவாக்கும் சேவை இப்போது இயங்கவில்லை. சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கவும்.",
              "Sorry, Video generator service ippo offline la irukku. Konjam neram kazhichu try pannunga.")


def _failed(kind: str, lang: str, detail: str = "") -> str:
    what = {"poster": ("poster", "போஸ்டர்", "poster"), "video": ("video", "வீடியோ", "video")}[kind]
    extra = f" ({detail})" if detail else ""
    return _t(lang, f"Sorry, I could not make the {what[0]} this time{extra}. Please try again.",
              f"மன்னிக்கவும், இந்த முறை {what[1]} உருவாக்க முடியவில்லை{extra}. மீண்டும் முயற்சிக்கவும்.",
              f"Sorry, indha thadava {what[2]} ready panna mudiyala{extra}. Marupadi try pannunga.")


def _result(ok: bool, text: str, kind: str | None = None, url: str | None = None, reason: str | None = None) -> dict:
    """reason (failures): a short code kept for "enna problem" - offline, not_in_menu, no_photo, missing_details,
    service_error:<detail>, shop_unreadable."""
    return {"ok": ok, "text": text, "media": {"type": kind, "url": url} if ok and url else None,
            "reason": None if ok else (reason or "unknown")}


# ---------------------------------------------------------------- ziddu_db helpers
def _db_connect():
    import pymysql
    return pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.WRITER_DB_USER, password=C.WRITER_DB_PASSWORD,
                           database=C.DB_NAME, autocommit=True, read_timeout=15,
                           cursorclass=pymysql.cursors.DictCursor)


def _address_text(raw) -> str:
    """vendors.address is JSON ({"text": ...}), sometimes JSON inside JSON, sometimes plain text."""
    text = raw
    for _ in range(3):
        if not isinstance(text, str) or not text.strip().startswith("{"):
            break
        try:
            text = (json.loads(text) or {}).get("text")
        except (ValueError, AttributeError):
            break
    return (text or "").strip() if isinstance(text, str) else ""


def _image_bytes(src: str | None, timeout: int = 15) -> tuple[bytes, str] | None:
    """data: URI or http(s) URL -> (bytes, extension). Device paths (file:///data/...) cannot be read here."""
    if not src or not isinstance(src, str):
        return None
    src = src.strip()
    m = re.match(r"data:image/(\w+);base64,(.*)$", src, re.S)
    if m:
        try:
            return base64.b64decode(m.group(2)), ("jpg" if m.group(1) == "jpeg" else m.group(1))
        except ValueError:
            return None
    if re.match(r"https?://", src, re.I):
        try:
            r = requests.get(src, timeout=timeout)
            if r.status_code == 200 and r.content:
                ctype = (r.headers.get("Content-Type") or "").lower()
                ext = "png" if "png" in ctype else "webp" if "webp" in ctype else "jpg"
                return r.content, ext
        except requests.RequestException:
            return None
    return None


def text_badge_logo(business_name: str, size: int = 512) -> tuple[bytes, str] | None:
    """A clean round monogram badge PNG from the shop's own name ('Faruzi' -> 'F', 'Sri Krishna Bhavan' -> 'SK'),
    used as the logo when the vendor has not uploaded one: a missing logo never blocks an offer video."""
    name = re.sub(r"\s+", " ", str(business_name or "")).strip()
    if not name:
        return None
    try:
        from io import BytesIO
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    words = [w for w in re.findall(r"[^\W\d_]+", name) if w.lower() not in ("the", "and", "of", "&")] or [name]
    initials = "".join(w[0] for w in words[:2]).upper()
    h = int(hashlib.sha256(name.lower().encode()).hexdigest()[:6], 16)
    palette = [(176, 38, 46), (22, 101, 82), (32, 74, 135), (122, 56, 140), (186, 96, 18), (44, 62, 80)]
    bg = palette[h % len(palette)]
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([8, 8, size - 8, size - 8], fill=bg + (255,), outline=(255, 255, 255, 255), width=max(6, size // 40))
    d.ellipse([size * 0.09, size * 0.09, size * 0.91, size * 0.91], outline=(255, 255, 255, 140), width=max(2, size // 128))
    font = None
    for f in ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(f, int(size * (0.42 if len(initials) == 1 else 0.34)))
            break
        except OSError:
            continue
    font = font or ImageFont.load_default()
    box = d.textbbox((0, 0), initials, font=font)
    w, ht = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], (size - ht) / 2 - box[1]), initials, font=font, fill=(255, 255, 255, 255))
    out = BytesIO()
    img.save(out, "PNG")
    return out.getvalue(), "png"


_NOISE = {"spl", "special", "spcl", "bone", "boneless", "full", "half", "quarter", "plate", "pcs", "pc", "piece",
          "pieces", "regular", "large", "small", "medium", "combo", "new", "the", "with", "and", "of", "style", "hot",
          "fresh", "home", "homemade", "classic", "family", "pack", "mini", "jumbo"}
_ALIASES = {"biriyani": "biryani", "briyani": "biryani", "biriani": "biryani", "byriani": "biryani",
            "chiken": "chicken", "chikken": "chicken", "panner": "paneer", "dosai": "dosa", "idly": "idli",
            "parota": "parotta", "porotta": "parotta", "barotta": "parotta"}


def dish_tokens(name: str) -> list[str]:
    """'Spl. Chicken Biriyani (Bone)' -> ['chicken', 'biryani'] (same rule as the Poster service)."""
    t = re.sub(r"\s*[\(\[\{][^\)\]\}]*[\)\]\}]?", " ", str(name or "")).lower()
    words = [_ALIASES.get(w, w) for w in re.findall(r"[a-z0-9]+", t)]
    return [w for w in words if w not in _NOISE and not (w.isdigit() and w != "65")]


_PHONETIC = (("ee", "i"), ("oo", "u"), ("uu", "u"), ("aa", "a"), ("iy", "i"))


def phonetic_key(name: str) -> str:
    """'Paani Poori' / 'pani puri' / 'panipuri' -> 'panipuri': no spaces, common Tamil / Indian vowel spellings
    folded (ee~i, oo~u, aa~a, iy~i)."""
    k = "".join(dish_tokens(name))
    for a, b in _PHONETIC:
        k = k.replace(a, b)
    return k


def _one_edit(a: str, b: str) -> bool:
    """True when a and b differ by at most one inserted, deleted or changed letter."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = diff = 0
    while i < len(a) and j < len(b):
        if a[i] != b[j]:
            diff += 1
            if diff > 1:
                return False
            if len(a) == len(b):
                i += 1
        else:
            i += 1
        j += 1
    return diff + (len(b) - j) <= 1


def phonetic_same(query: str, menu_name: str) -> bool:
    """'panipuri' ~ 'Pani Poori'; one letter off is allowed once the name has 5+ letters ('panipori')."""
    q, m = phonetic_key(query), phonetic_key(menu_name)
    return bool(q and m) and (q == m or (min(len(q), len(m)) >= 5 and _one_edit(q, m)))


def same_dish(query: str, menu_name: str) -> bool:
    """'chicken biryani' ~ 'Spl. Chicken Biriyani (Bone)'; 'paneer butter masala' is NOT 'Paneer Pulav';
    'panipuri' / 'paani poori' ~ 'Pani Poori' (spaces and vowel spellings do not matter)."""
    if re.search(r"[\u0B80-\u0BFF]", str(query or "")):           # Tamil script: compare as typed
        return str(query).strip() in str(menu_name)
    want, have = dish_tokens(query), dish_tokens(menu_name)
    if bool(want and have) and all(w in have or difflib.get_close_matches(w, have, n=1, cutoff=0.8) for w in want):
        return True
    return phonetic_same(query, menu_name)


_HD = None


def _hd_module():
    """D:\\SLM\\app\\hd_food_photos.py, loaded by path (the same code and cache the poster service uses)."""
    global _HD
    if _HD is None:
        import importlib.util
        path = Path(C.POSTER_SERVICE_DIR) / "app" / "hd_food_photos.py"
        spec = importlib.util.spec_from_file_location("shared_hd_food_photos", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _HD = mod
    return _HD


def hd_dish_photo(dish_name: str, category: str = "") -> tuple[bytes, str] | None:
    """(jpeg bytes, "jpg") of the shared HD photo for this dish, or None (the video service then searches)."""
    try:
        # a video is an ad for THIS dish: no photo of another dish of the same category
        path, _source = _hd_module().resolve(dish_name, category, allow_category=False)
        if not path:
            return None
        return Path(path).read_bytes(), (Path(path).suffix.lower().lstrip(".").replace("jpeg", "jpg") or "jpg")
    except Exception:
        return None


class MediaBridge:
    def __init__(self, db_connect=None):
        self._db_connect = db_connect or _db_connect
        self._video_sessions: dict[int, dict] = {}       # ziddu vendor id -> {"http", "csrf", "vendor", "photos"}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ data from ziddu_db
    def vendor_profile(self, vendor_id: int) -> dict | None:
        conn = self._db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id, user_id, business_name, email, logo_url, address FROM vendors WHERE id = %s",
                            (int(vendor_id),))
                v = cur.fetchone()
                if v and v.get("user_id"):
                    try:
                        cur.execute("SELECT phone_number FROM users WHERE id = %s", (v["user_id"],))
                        u = cur.fetchone() or {}
                        v["phone"] = u.get("phone_number")
                    except Exception:
                        v["phone"] = None
            return v
        finally:
            conn.close()

    def menu_items(self, vendor_id: int) -> list[dict]:
        conn = self._db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id, product_name, price FROM menu_items WHERE vendor_id = %s",
                            (int(vendor_id),))
                return [r for r in (cur.fetchall() or []) if r.get("product_name")]
        finally:
            conn.close()

    def menu_matches(self, vendor_id: int, dish_name: str) -> list[dict]:
        """Every menu item that IS dish_name (exact name first, then token matches, plainest first).
        Typos and Tamil case endings never reach the lookup: "briyanikuu" / "chiken briyani" find the biryani."""
        rows = self.menu_items(vendor_id)
        own = {w for r in rows for w in re.findall(r"[a-z]+", r["product_name"].lower()) if len(w) >= 4}
        dish_name = " ".join(w for w in tanglish_normalizer.clean_typing(dish_name or "", own).split()
                             if not tanglish_normalizer.SUFFIX_TOKEN.match(w)) or dish_name
        want = dish_name.lower().strip()
        exact = [r for r in rows if r["product_name"].lower().strip() == want]
        if exact:
            return exact[:1]
        # every word asked for must be in the menu name (typos allowed): never a merely similar dish
        hit = [r for r in rows if same_dish(dish_name, r["product_name"])]
        return sorted(hit, key=lambda r: (len(dish_tokens(r["product_name"])), r["id"]))

    def find_dish(self, vendor_id: int, dish_name: str) -> dict | None:
        """The vendor's own menu item closest to dish_name ('chicken biryani' finds 'Chicken biriyani')."""
        hit = self.menu_matches(vendor_id, dish_name)
        return hit[0] if hit else None                    # the plainest variant

    # ------------------------------------------------------------ poster
    def create_offer_poster(self, vendor_id: int, dish_name: str, discount: float | None, language: str = EN,
                            poster_format: str | None = None, reply_lang: str | None = None,
                            offer_text: str | None = None) -> dict:
        """language: the poster's own language; reply_lang: the chat reply's (default: the same).
        Always the premium Studio design (studio_500, 4:5) in every language; 9:16 only when asked for.
        offer_text: a custom offer ("BUY 1 GET 1", "RS.50 OFF") instead of the percentage discount."""
        poster_lang = language if language in (EN, TA, TANGLISH) else EN
        lang = reply_lang if reply_lang in (EN, TA, TANGLISH) else poster_lang
        vertical = poster_format == "9:16"
        fmt = "9:16" if vertical else "4:5"
        food, logo = dish_name, None
        not_in_menu = _t(lang, f"'{dish_name}' is not in your menu, so I cannot make its poster. "
                               "Please check the dish name, or add it to your menu first.",
                         f"'{dish_name}' உங்கள் மெனுவில் இல்லை, அதனால் போஸ்டர் உருவாக்க முடியாது. "
                         "உணவின் பெயரைச் சரிபார்க்கவும், அல்லது முதலில் மெனுவில் சேர்க்கவும்.",
                         f"'{dish_name}' unga menu la illa, adhanaala poster panna mudiyala. "
                         "Dish peyar check pannunga, illa first menu la add pannunga.")
        try:                                     # the menu's own spelling; the service looks up the price itself
            dish = self.find_dish(vendor_id, dish_name)
        except Exception:
            dish = False                         # menu not readable here: the service checks it
        if dish is None:
            return _result(False, not_in_menu, reason="not_in_menu")   # never a poster for a "similar" dish
        if dish:
            food = dish["product_name"]
        try:                                     # the shop's own logo, so the Studio design takes its colours
            logo = _image_bytes((self.vendor_profile(vendor_id) or {}).get("logo_url"))
        except Exception:
            logo = None
        body = {"vendor_id": int(vendor_id), "food": food, "discount": discount if discount is not None else 0, "language": poster_lang,
                "poster_style": "studio", "poster_format": fmt,
                # the service picks 9:16 for Tamil / Tanglish unless the layout is named: name it
                "poster_layout": "auto" if vertical else "studio_500"}
        if offer_text:
            body["offer_text"] = offer_text            # no percentage: the poster shows this text in the badge
        if dish and dish.get("price") is not None and offer_text:
            m_rs = re.fullmatch(r"RS\.(\d+(?:\.\d+)?)\s+OFF", str(offer_text).strip(), re.I)
            if m_rs:
                orig_p = float(dish["price"])
                off_p = round(max(1.0, orig_p - float(m_rs.group(1))), 2)
                body["original_price"] = orig_p
                body["offer_price"] = off_p
        headers = {"X-API-Key": C.POSTER_SERVICE_API_KEY} if C.POSTER_SERVICE_API_KEY else {}
        url_api = f"{C.POSTER_SERVICE_URL.rstrip('/')}/api/v1/poster"
        try:
            if logo:                             # multipart: the decoded logo as a real image file
                data, ext = logo
                r = requests.post(url_api, data={k: str(v) for k, v in body.items()}, headers=headers,
                                  files={"logo": (f"logo.{ext}", data, f"image/{'jpeg' if ext == 'jpg' else ext}")},
                                  timeout=C.POSTER_TIMEOUT_S)
            else:                                # no usable logo here: the service reads ziddu_db itself
                r = requests.post(url_api, json=body, headers=headers, timeout=C.POSTER_TIMEOUT_S)
        except (requests.ConnectionError, requests.Timeout):
            return _result(False, offline("poster", lang), reason="offline")
        except requests.RequestException:
            return _result(False, offline("poster", lang), reason="offline")
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code == 404 and (data.get("status") == "dish_not_in_menu" or "not found in menu" in str(data.get("error", ""))):
            return _result(False, not_in_menu, reason="not_in_menu")
        if r.status_code >= 500 and r.status_code != 503:
            return _result(False, _failed("poster", lang))
        if r.status_code == 503:
            return _result(False, offline("poster", lang), reason="offline")
        url = data.get("poster_url") or data.get("image_url")
        if r.status_code != 200 or not url:
            return _result(False, _failed("poster", lang, str(data.get("error") or "")[:120]))
        full = urljoin(C.POSTER_SERVICE_URL.rstrip("/") + "/", str(url))
        name = data.get("food") or food
        old, new = data.get("original_price"), data.get("offer_price")
        price = f" {_rs(old)} → {_rs(new)}" if old is not None and new is not None else ""
        label = data.get("offer_text") or offer_text or f"{_pct(discount)} OFF"
        if old is not None and new is not None and float(new) >= float(old):
            price = f" {_rs(old)}"                    # Buy 1 Get 1 / combo: the price stays
        text = _t(lang, f"Your offer poster is ready: {name}, {label}.{price}",
                  f"உங்கள் ஆஃபர் போஸ்டர் தயார்: {name}, {_ta_label(label)}.{price}",
                  f"Unga offer poster ready: {name}, {label}.{price}")
        res = _result(True, text + "\n" + full, "poster", full)
        # what "Change Color / Refresh Design" needs to make the same poster again in a new design
        res["media"]["refresh"] = {"dish": food, "discount": discount, "offer_text": offer_text,
                                   "language": poster_lang, "format": fmt}
        return res

    def refresh_poster(self, vendor_id: int, refresh: dict, reply_lang: str | None = None) -> dict:
        """The same dish and offer, a fresh Studio design: the poster service picks a new random palette and
        layout (never the previous one) on every call."""
        r = refresh or {}
        dish = str(r.get("dish") or "").strip()
        if not dish:
            return _result(False, "Which poster should I refresh?", reason="missing_details:dish")
        disc = r.get("discount")
        try:
            disc = float(disc) if disc not in (None, "") else None
        except (TypeError, ValueError):
            disc = None
        fmt = r.get("format") if r.get("format") in ("4:5", "9:16") else None
        offer = str(r.get("offer_text") or "").strip()[:40] or None
        return self.create_offer_poster(vendor_id, dish, disc, r.get("language") or EN, fmt, reply_lang, offer)

    # ------------------------------------------------------------ video
    def _password(self, vendor_id: int) -> str:
        return hmac.new(C.VIDEO_SERVICE_SECRET.encode(), f"vendor:{int(vendor_id)}".encode(),
                        hashlib.sha256).hexdigest()[:32]

    def _video_login(self, vendor_id: int, profile: dict) -> dict:
        """Sign the vendor in to the Video Service (registering them the first time). Raises RequestException."""
        base = C.VIDEO_SERVICE_URL.rstrip("/")
        http = requests.Session()
        email = C.VIDEO_VENDOR_EMAIL.format(vendor_id=int(vendor_id))
        pw = self._password(vendor_id)
        r = http.post(f"{base}/api/saas/login", json={"email": email, "password": pw}, timeout=20)
        if r.status_code != 200:
            phone = re.sub(r"\D", "", str(profile.get("phone") or ""))[-10:] or "0000000000"
            r = http.post(f"{base}/api/saas/register", timeout=20, json={
                "hotel_name": profile["business_name"], "contact_name": profile["business_name"], "phone": phone,
                "email": email, "address": profile["address_text"], "password": pw, "has_logo": True})
        data = r.json() if r.content else {}
        if r.status_code not in (200, 201) or not data.get("success"):
            raise PermissionError(str(data.get("error") or f"HTTP {r.status_code}"))
        return {"http": http, "csrf": data.get("csrf_token", ""), "vendor": data.get("vendor") or {}, "photos": set()}

    def _sync_video_vendor(self, s: dict, profile: dict, dish: dict) -> None:
        """Keep name / address / logo / dish photo in the Video Service the same as in ziddu_db (best effort)."""
        base = C.VIDEO_SERVICE_URL.rstrip("/")
        vid = s["vendor"].get("id")
        if not vid:
            return
        h = {"X-CSRF-Token": s["csrf"]}
        v = s["vendor"]
        if v.get("hotel_name") != profile["business_name"] or v.get("address") != profile["address_text"]:
            r = s["http"].patch(f"{base}/api/saas/vendors/{vid}", headers=h, timeout=20,
                                json={"hotel_name": profile["business_name"], "address": profile["address_text"]})
            if r.status_code == 200:
                s["vendor"] = r.json().get("vendor") or v
        # the shop's own logo replaces an earlier text badge (once per session); a badge only fills an empty slot
        real = profile.get("logo") and not profile.get("logo_is_badge")
        if profile.get("logo") and (not s["vendor"].get("logo_url") or (real and not s.get("real_logo_synced"))):
            data, ext = profile["logo"]
            s["real_logo_synced"] = bool(real)
            r = s["http"].post(f"{base}/api/saas/vendors/{vid}/logo", headers=h, timeout=30,
                               files={"logo": (f"logo.{ext}", data, f"image/{'jpeg' if ext == 'jpg' else ext}")})
            if r.status_code == 200:
                s["vendor"] = r.json().get("vendor") or s["vendor"]
        # The dish photo is NEVER the ziddu_db menu_items.image (low-quality phone shot): it is the shared HD
        # studio photo (D:\SLM\static\food_images\ - the same file the poster uses, so Cloudflare is paid once).
        key = dish["product_name"].lower()
        if key not in s["photos"]:
            img = hd_dish_photo(dish["product_name"], dish.get("category") or "")
            if img:
                data, ext = img
                r = s["http"].post(f"{base}/api/saas/vendors/{vid}/food-images", headers=h, timeout=30,
                                   data={"dish_name": dish["product_name"], "angle": "close_up"},
                                   files={"image": (f"dish.{ext}", data, f"image/{'jpeg' if ext == 'jpg' else ext}")})
                if r.status_code in (200, 201):
                    s["photos"].add(key)

    def _missing_text(self, missing: list[str], lang: str) -> str:
        names = {"logo": ("shop logo", "கடை லோகோ", "shop logo"), "address": ("shop address", "கடை முகவரி", "shop address"),
                 "name": ("shop name", "கடை பெயர்", "shop name"), "price": ("dish price", "உணவு விலை", "dish price")}
        li = {EN: 0, TA: 1, TANGLISH: 2}.get(lang, 0)
        items = ", ".join(names.get(m, (m, m, m))[li] for m in missing)
        return _t(lang, f"To make an offer video I need your {items} in your Ziddu profile. "
                        "Please add it in the Ziddu Vendor App and ask me again.",
                  f"ஆஃபர் வீடியோ உருவாக்க உங்கள் Ziddu சுயவிவரத்தில் {items} தேவை. "
                  "Ziddu Vendor App-இல் சேர்த்துவிட்டு மீண்டும் கேளுங்கள்.",
                  f"Offer video panna unga Ziddu profile la {items} venum. "
                  "Ziddu Vendor App la add panni marupadi kelunga.")

    def create_offer_video(self, vendor_id: int, dish_name: str, discount: float | None, language: str = EN,
                           offer_text: str | None = None) -> dict:
        """offer_text: a custom offer ("BUY 1 GET 1", "RS.50 OFF"); the Video Service understands it as is."""
        lang = language if language in (EN, TA, TANGLISH) else EN
        try:
            profile = self.vendor_profile(vendor_id)
            dish = self.find_dish(vendor_id, dish_name)
        except Exception:
            return _result(False, _t(lang, "Sorry, I could not read your shop details right now. Please try again.",
                                     "மன்னிக்கவும், உங்கள் கடை விவரங்களை இப்போது படிக்க முடியவில்லை. மீண்டும் முயற்சிக்கவும்.",
                                     "Sorry, unga kadai details ippo padikka mudiyala. Marupadi try pannunga."))
        if not profile:
            return _result(False, _failed("video", lang))
        if not dish:
            return _result(False, _t(lang, f"'{dish_name}' is not in your menu, so I cannot make its video.",
                                     f"'{dish_name}' உங்கள் மெனுவில் இல்லை, அதனால் வீடியோ உருவாக்க முடியாது.",
                                     f"'{dish_name}' unga menu la illa, adhanaala video panna mudiyala."))
        profile["address_text"] = _address_text(profile.get("address"))
        profile["logo"] = _image_bytes(profile.get("logo_url"))
        if not profile["logo"]:                   # no logo uploaded: a text badge from the shop name, never a refusal
            profile["logo"] = text_badge_logo(profile.get("business_name"))
            profile["logo_is_badge"] = bool(profile["logo"])
        missing = [k for k, ok in (("name", (profile.get("business_name") or "").strip()), ("address", profile["address_text"]),
                                   ("price", dish.get("price"))) if not ok]
        if missing:
            return _result(False, self._missing_text(missing, lang), reason="missing_details:" + ",".join(missing))
        offer_text = offer_text or f"{_pct(discount)} OFF"
        base = C.VIDEO_SERVICE_URL.rstrip("/")
        orig_p = float(dish["price"])
        body = {"food_name": dish["product_name"], "offer_text": offer_text, "original_price": orig_p}
        m_rs = re.fullmatch(r"RS\.(\d+(?:\.\d+)?)\s+OFF", str(offer_text).strip(), re.I)
        if m_rs:
            body["offer_price"] = round(max(1.0, orig_p - float(m_rs.group(1))), 2)
        try:
            for attempt in range(2):
                s = self._session(vendor_id, profile)
                try:
                    self._sync_video_vendor(s, profile, dish)
                except requests.RequestException:
                    pass                                     # branding sync is best effort; the service checks it again
                r = s["http"].post(f"{base}/api/video-generate", json=body, headers={"X-CSRF-Token": s["csrf"]},
                                   timeout=C.VIDEO_TIMEOUT_S)
                if r.status_code in (401, 403) and attempt == 0:
                    with self._lock:
                        self._video_sessions.pop(int(vendor_id), None)    # session expired: sign in again
                    continue
                break
        except requests.Timeout:                   # running, but the render took longer than we waited
            return _result(False, _t(lang, "The video is taking longer than usual to render. Please ask again in a minute.",
                                     "வீடியோ உருவாக அதிக நேரம் ஆகிறது. ஒரு நிமிடம் கழித்து மீண்டும் கேளுங்கள்.",
                                     "Video render aaga romba neram aagudhu. Oru nimisham kazhichu marupadi kelunga."),
                           reason="timeout")
        except requests.ConnectionError:
            return _result(False, offline("video", lang), reason="offline")
        except PermissionError as e:
            return _result(False, _failed("video", lang, str(e)[:120]))
        except requests.RequestException:
            return _result(False, offline("video", lang), reason="offline")
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code == 422 and data.get("status") == "missing_vendor_data":
            fields = " ".join(map(str, data.get("missing_fields") or [])).lower()
            missing = [k for k in ("logo", "address", "name", "price") if k in fields] or ["logo"]
            return _result(False, self._missing_text(missing, lang), reason="missing_details:" + ",".join(missing))
        no_photo = (r.status_code in (404, 422) and (data.get("status") == "missing_assets"
                    or "visual assets" in str(data.get("error", "")).lower()))
        if no_photo:
            return _result(False, _t(lang, f"I could not find a photo of {dish['product_name']}. Please add a dish photo in your menu and try again.",
                                     f"{dish['product_name']} புகைப்படம் கிடைக்கவில்லை. மெனுவில் உணவுப் படம் சேர்த்து மீண்டும் முயற்சிக்கவும்.",
                                     f"{dish['product_name']} photo kidaikkala. Menu la dish photo add panni marupadi try pannunga."),
                           reason="no_photo")
        url = data.get("video_url")
        if r.status_code != 200 or not data.get("success", True) or not url:
            detail = str(data.get("error") or f"HTTP {r.status_code}")[:160]
            return _result(False, _failed("video", lang, detail[:120]), reason=f"service_error:{detail}")
        source = urljoin(base + "/", str(url).lstrip("/"))
        filename = str(url).rstrip("/").rsplit("/", 1)[-1]
        full = video_proxy_url(vendor_id, filename)           # playable without a Video Service login
        old, new = data.get("original_price", dish["price"]), data.get("offer_price")
        price = f" {_rs(old)} → {_rs(new)}" if new is not None and float(new) < float(old) else ""
        text = _t(lang, f"Your offer video is ready: {dish['product_name']}, {offer_text}.{price}",
                  f"உங்கள் ஆஃபர் வீடியோ தயார்: {dish['product_name']}, {_ta_label(offer_text)}.{price}",
                  f"Unga offer video ready: {dish['product_name']}, {offer_text}.{price}")
        res = _result(True, text + "\n" + full, "video", full)
        res["media"]["source_url"] = source
        return res

    def _session(self, vendor_id: int, profile: dict | None = None) -> dict:
        """The vendor's signed-in Video Service session (signs in, reading ziddu_db, if there is none)."""
        with self._lock:
            s = self._video_sessions.get(int(vendor_id))
            if s is None:
                if profile is None:
                    profile = self.vendor_profile(vendor_id) or {}
                    profile["address_text"] = _address_text(profile.get("address"))
                s = self._video_login(vendor_id, profile)
                self._video_sessions[int(vendor_id)] = s
            return s

    def open_video(self, vendor_id: int, filename: str, range_header: str | None = None):
        """Stream one of the vendor's videos from the Video Service -> requests.Response (stream=True).
        Raises requests.RequestException when the service is down."""
        headers = {"Range": range_header} if range_header else {}
        for attempt in range(2):
            s = self._session(vendor_id)
            vid = s["vendor"].get("id")
            r = s["http"].get(f"{C.VIDEO_SERVICE_URL.rstrip('/')}/api/saas/vendors/{vid}/videos/{filename}",
                              headers=headers, stream=True, timeout=(5, 60))
            if r.status_code in (401, 403) and attempt == 0:
                r.close()
                with self._lock:
                    self._video_sessions.pop(int(vendor_id), None)
                continue
            return r
        return r


# ---------------------------------------------------------------- chat command parsing
MEDIA_WORD = re.compile(r"\b(?P<video>videos?|reels?|promo\s+video|ad\s+video|v[ie]{1,2}d[iey]{1,2}y?o\w*)\b|"
                        r"(?P<poster>\bposters?\b|\bbanners?\b|\bpos[dt]h?ar\w*\b)|"
                        r"(?P<ta_video>வீடியோ)|(?P<ta_poster>போஸ்டர்)", re.I)
MAKE_WORD = re.compile(r"\b(create|make|generate|design|prepare|build|podu|podunga|pottu|pannu|pannunga|ready|"
                       r"podanum|podalam|podalaam|pannanum|podaanum|podunum|"
                       r"panriyaa?|pannriyaa?|pannuraa?|panra|pannra|pannuvingala|podriyaa?|poduraa?|poduvingala|"
                       r"thariyaa?|tharriyaa?|tharuvingala|kudriyaa?|"
                       r"venum|vendum|kudu|kudunga|kodu|kodunga|send)\b|உருவாக்கு|செய்|போடு|கொடு|வேண்டும்", re.I)
# "percent" as the mic writes it: "pasttej", "parsandejnu", "persent", "பர்சென்ட்"
PCT_WORD = (r"%|percent\w*|per\s*cent|p[aeiou]?r?s?[a-z]{0,3}?(?:cent|sent|sant|sand|tej|tage|tej)\w*|"
            r"சதவீத\S*|பர்ச\S*|பெர்ச\S*|பர்செ\S*")
PERCENT = re.compile(rf"(\d{{1,2}}(?:\.\d+)?)\s*(?:{PCT_WORD})", re.I)
FLAT = re.compile(r"(?:rs\.?|₹|inr)\s*(\d{1,5})|\b(\d{1,5})\s*(?:rs|rupees?|rupa\w*|ruba\w*|ரூபாய்|ரூ)\b", re.I)
BUY_GET = re.compile(r"\bbuy\s*(\d+)\s*(?:get|and\s+get)\s*(\d+)(?:\s*free)?\b", re.I)
BOGO = re.compile(r"\bbogo\b|\b1\s*\+\s*1\b|\bonnu\s+vaang\w*\s+onnu\s+free\b|\bone\s+plus\s+one\b", re.I)
COMBO = re.compile(r"\bcombo(?:\s+(?:offer|deal))?\b", re.I)
ASKING = re.compile(r"\b(how many|how much|evlo|evalo|ethana|list|kaattu|show|enna|which|what|count|total|eppadi|how to)\b|"
                    r"எத்தனை|எவ்வளவு|என்ன|எப்படி", re.I)
PRICE_CLAUSE = re.compile(
    r"\b(?:at|for|@|price|rate|vilai|vela|velai|only|just|mattum)\s*(?:of\s+)?(?:rs\.?|₹|inr)?\s*\d{1,6}(?:\.\d{1,2})?"
    r"\s*(?:rs|rupees?|rupa\w*|ruba\w*|/-|only|mattum)?(?!\s*%)|@\s*(?:rs\.?|₹)?\s*\d{1,6}|"
    r"(?:rs\.?|₹|inr)\s*\d{1,6}(?:\.\d{1,2})?(?![\d.])(?!\s*(?:off|discount|kurai\w*))|\b\d{2,6}(?![\d.])\s*(?:rs\b|rupees?\b|/-)(?!\s*(?:off|discount))",
    re.I)
_FILLER = re.compile(
    rf"(\d{{1,2}}(?:\.\d+)?)\s*(?:{PCT_WORD})|"
    r"\b(?:4:5|9:16|1:1)\b|"
    r"(?:rs\.?|₹|inr)\s*\d{1,5}|\b\d{1,5}\s*(?:rs|rupees?|rupa\w*|ruba\w*)\b|"
    r"\bbuy\s*\d+\s*(?:and\s+)?get\s*\d+(?:\s*free)?\b|\bbogo\b|\b1\s*\+\s*1\b|\bcombo\b|"
    r"\b(create|make|generate|design|prepare|build|podu|podunga|pottu|pannu|pannunga|pannanum|panna|ready|venum|vendum|"
    r"kudu|kudunga|send|podanum|poda|a|an|the|for|of|on|with|in|to|me|my|please|pls|oru|ku|kku|kum|ukku|la|le|"
    r"kuu|kkuu|ukkuu|uku|oda|odu|aa|"
    r"offer|offers|off|discount|thallupadi|thalupadi|thallubadi|tallupadi|kazhivu|deal|poster|posters|banner|banners|video|videos|reel|reels|promo|promotional|ad|advert|"
    r"v[ie]{1,2}d[iey]{1,2}y?o\w*|pos[dt]h?ar\w*|adhu|athu|"
    r"tamil|english|tanglish|format|portrait|square|story|stories|status|vertical|language|nga|da|ah|um|and|new|"
    r"free|flat|ah|dhaan|than|um|both|rendum|also|plus|"
    # talk around the request: "ippo ennukuu panipuri video create panni tha" -> "panipuri"
    r"mathiyam|madhiyam|lunch|dinner|breakfast|time|timeku|ethaavathu|edhavadhu|edhaavadhu|ethavathu|mudiyumaa|mudiyuma|mudiyum|"
    r"ippo|ipo|ippa|ippove|ippothu|ippodhu|ippoth|ippavum|ippodu|atha|adha|adhai|athai|create|kekkuren|kekuren|aidiyaa|aidiya|unkitta|onkitta|ungakitta|ungkitta|kitta|"
    r"innaiku|inniku|enaku|ennaku|enakku|ennakku|ennuku|ennukku|ennukuu|enukku|enakuu|"
    r"bro|boss|anna|naa|na|naan|nan|panni|pannitu|pannittu|pannithaa|panniththaa|pannitha|panniththa|tha|thaa|thaanga|thanga|tharu|tharuva|tharen|kodu|"
    r"idhukku|idhuku|ithukku|ithuku|adhukku|adhuku|athukku|athuku|indha|intha|andha|antha|konjam|seekiram|now|just|"
    # conversation, never a dish: "ippo namma offer podalaamaa?", "new offer podalaam", "oru offer kodu"
    r"namma|nama|naama|nammaku|nammakku|nammala|engaluku|unga|ungalukku|neenga|nee|"
    # "in our shop" ("kadai" alone stays: Kadai Paneer)
    r"kadaila|kadaiyila|kadaiyil|kadaile|kadaikku|kadaiku|kadaiyoda|shopla|shoppula|shop|hotella|hotelukku|"
    # "ஆஃபர் போடப் போறேன்" -> "offer podap poren", "offer add pannu": the verb, never a dish
    r"podap|podapporen|podaporen|poren|porom|poraen|pogiren|poganum|pora|poradhu|add|adding|serthu|sethu|"
    r"pannap|pannapporen|pannaporen|kudukka|kudukkap|kudukkalaam\w*|"
    r"podalaam\w*|podalam\w*|podala|pottaa|potta|pottal|pottaal|poduvom\w*|podava|podanuma|podunga|"
    r"pannalaam\w*|pannalam\w*|pannuvom\w*|pannava|pannanuma|seyyalaam\w*|seyyalam\w*|kodunga|kudukkalaam\w*|"
    r"start|again|innoru|another|vera|puthusa|puthu|pudhu|pudhusa|eppadi|irukkum|irukum|nalla|idea|"
    r"sari|seri|ok|okay|yes|aama|illa|ithai|idhai|ithu|idhu|let'?s|lets|shall|we|can|i|want|need|"
    r"un|sonnen|solren|thara|nakkuval|vanthu|vandhu|kurthu|kudutha|kuduthu|enna|ena|sollu|sollunga|sollura|solra|"
    r"panriyaa?|pannriyaa?|pannuraa?|panra|pannra|pannuvingala|pannalama|podriyaa?|poduraa?|poduvingala|podalama|"
    r"thariyaa?|tharriyaa?|tharuvingala|kudriyaa?|solriyaa?|machan|di|or|"
    r"podlam\w*|podlamanu|podlama|"
    r"munnoorup\w*|iranoonrup\w*|iranoorup\w*|naanoorup\w*|ainoorup\w*|noorup\w*)\b|"
    r"9\s*:\s*16|"
    r"வீடியோ|போஸ்டர்|ஆஃபர்|தமிழ்|உருவாக்கு\S*|போடு\S*|க்கு|[?.!,:;]", re.I)


def parse_offer(text: str) -> dict | None:
    """The offer in a message: {"discount": 20.0} for a percentage, {"offer_text": "BUY 1 GET 1"} for anything else
    ("Rs.50 off" -> "RS.50 OFF", "bogo" / "1+1" -> "BUY 1 GET 1", "combo" -> "COMBO OFFER"); None when there is none."""
    t = tanglish_normalizer.spoken_offer(text or "")
    m = BUY_GET.search(t)
    if m:
        return {"discount": None, "offer_text": f"BUY {m.group(1)} GET {m.group(2)}"}
    if BOGO.search(t):
        return {"discount": None, "offer_text": "BUY 1 GET 1"}
    m = PERCENT.search(t)
    if m and 0 < float(m.group(1)) <= 70:
        return {"discount": float(m.group(1)), "offer_text": None}
    # price-drop offer: "250 irukku adhu 200 ku offer" / "300 rupees adhu 200 rupees" / "300 to 200" -> RS.50 / RS.100 OFF
    drop = re.search(r"(?:rs\.?|rupees?|₹)?\s*(\d{2,5})\s*(?:rs\.?|rupees?|₹)?\s*(?:irukku|iruku|ah|a)?\s*,?\s*(?:adhu|athu|to|->|from|la\s*irundhu|irundhu|was)?\s*(?:rs\.?|rupees?|₹)?\s*(\d{2,5})\s*(?:rs\.?|rupees?|₹|ku|kku)\b", t, re.I)
    if drop:
        old_p, new_p = int(drop.group(1)), int(drop.group(2))
        if old_p > new_p > 0:
            return {"discount": None, "offer_text": f"RS.{old_p - new_p} OFF"}
    m = FLAT.search(t)
    if m:
        return {"discount": None, "offer_text": f"RS.{m.group(1) or m.group(2)} OFF"}
    m_op = re.search(r"(?<!%)\b(\d{2,5})\s*(?:ku|kku)?\s*offer\b", t, re.I)
    if m_op:
        return {"discount": None, "offer_text": f"RS.{m_op.group(1)} OFF"}
    if COMBO.search(t):
        return {"discount": None, "offer_text": "COMBO OFFER"}
    return None


def resolve_price_offer(dish_price: float | None, discount: float | None,
                        offer_text: str | None, raw_text: str = "") -> tuple[float | None, str | None, float | None]:
    """When the vendor gives an offer price ('veg biryani ku 200 offer poster podu') rather than a discount amount
    ('200 off'), convert it using the menu price (250 - 200 = RS.50 OFF, offer_price=200)."""
    if discount is not None or not offer_text or dish_price is None:
        return discount, offer_text, None
    m = re.fullmatch(r"RS\.(\d+(?:\.\d+)?)\s+OFF", str(offer_text).strip(), re.I)
    if not m:
        return discount, offer_text, None
    val = float(m.group(1))
    cur_p = float(dish_price)
    if val <= 0 or val >= cur_p:
        return discount, offer_text, None
    raw = tanglish_normalizer.spoken_offer(raw_text or "")
    # Only treat N as an offer price when phrased as a price ("<N> ku offer", "<N> offer", "offer price <N>"),
    # never when answering "50" to "What offer?"
    n_pat = str(int(val) if val == int(val) else val)
    if not re.search(rf"\b(?:{n_pat}\s*(?:rs\.?|rupees?|₹)?\s*(?:ku|kku)?\s*offer|offer\s+price\s*{n_pat})\b", raw, re.I):
        return discount, offer_text, None
    if re.search(rf"(?:\brs\.?|₹)\s*{n_pat}\s*(?:offer|off)\b", raw, re.I):
        return discount, offer_text, None        # "Rs.20 offer": Rs before the number = Rs.20 off, not a new price
    if re.search(rf"\b{n_pat}\s*(?:rs\.?|rupees?|₹)?\s*(?:off|discount|thallupadi|kurai\w*|kammi|minus)\b", raw, re.I):
        return discount, offer_text, None
    if re.search(r"(?:rs\.?|rupees?|₹)?\s*(\d{2,5})\s*(?:rs\.?|rupees?|₹)?\s*(?:irukku|iruku|ah|a)?\s*,?\s*"
                 r"(?:adhu|athu|to|->|from|la\s*irundhu|irundhu|was)?\s*(?:rs\.?|rupees?|₹)?\s*(\d{2,5})\s*(?:rs\.?|rupees?|₹|ku|kku)\b", raw, re.I):
        return discount, offer_text, None
    disc = round(cur_p - val, 2)
    disc_s = str(int(disc)) if disc == int(disc) else str(disc)
    return None, f"RS.{disc_s} OFF", val


def offer_label(cmd: dict) -> str | None:
    """'20% OFF' / 'BUY 1 GET 1' for the reply and the app's form; None when no offer was given yet."""
    if cmd.get("offer_text"):
        return cmd["offer_text"]
    return f"{_pct(cmd['discount'])} OFF" if cmd.get("discount") is not None else None


_CASUAL_VERB_END = re.compile(r"(?:riyaa?|uraa?|uvingala|alama|udiyuma|thaa|podu|pannu)$", re.I)


def _dish_from(text: str) -> str:
    """The dish name only: offer, price ("at 600", "for Rs.600", "₹600"), poster / video and filler words go."""
    t = PRICE_CLAUSE.sub(" ", text or "")
    dish = re.sub(r"\s+", " ", _FILLER.sub(" ", t))
    dish = re.sub(r"(?:\s+\d{3,6}(?:\.\d+)?)+$", "", dish).strip(" -")   # a stray price ("... 600"); "Chicken 65" stays
    dish = " ".join(w for w in dish.split() if not _CASUAL_VERB_END.search(w))
    dish = tanglish_normalizer.clean_dish_name(dish)
    return dish.title() if dish.islower() else dish


# Answers to "poster or video?" as the mic writes them: "rendume", "போத்தும்", "bo path", "posdarum", "farsd poster", "veediyo"
_SPOKEN_BOTH = re.compile(r"\b(?:rend[ua]m\w*|randum\w*|irandum\w*|both\w*|bo\s*th|bo\s*path|boath|pos[dt]ar(?:um|u?m)\b|"
                          r"posterum|videovum|1\s*(?:&|and|,|\+)\s*2)\b|ரெண்டும்|இரண்டும்|போத்|போ\s*பாத்|போஸ்டரும்|வீடியோவும்", re.I)
_SPOKEN_VIDEO = re.compile(r"\b(?:vee?di?y?o\w*|vidiyo\w*|2nd|second|rendavathu)\b|வீடியோ|விடியோ|இரண்டாவது|ரெண்டாவது", re.I)
_SPOKEN_POSTER = re.compile(r"\b(?:pos[dt]h?ar\w*|poostar|1st|first|farsd|farst|muthal\w*)\b|போஸ்டர்|முதல்", re.I)


def spoken_kind(text: str) -> str | None:
    """The answer to "poster or video?" only: plain words first, then the mic's spellings."""
    t = text or ""
    if _SPOKEN_BOTH.search(t) or (_SPOKEN_POSTER.search(t) and _SPOKEN_VIDEO.search(t)):
        return "both"
    k = _kind_in(t)
    if k:
        return k
    if _SPOKEN_VIDEO.search(t):
        return "video"
    return "poster" if _SPOKEN_POSTER.search(t) else None


def _kind_in(text: str) -> str | None:
    """"poster" / "video" / "both" ("poster and video", "rendum", "both") / None."""
    poster_word = re.search(r"\b(posters?|banners?|pos[dt]h?ar\w*)\b|போஸ்டர்", text or "", re.I)
    video_word = re.search(r"\b(videos?|promo\s+video|ad\s+video|v[ie]{1,2}d[iey]{1,2}y?o\w*)\b|வீடியோ", text or "", re.I)
    reel_word = re.search(r"\breels?\b", text or "", re.I)
    if (poster_word and video_word) or re.search(r"\b(both|rendum|rendu\s*m|randum|irandum)\b|இரண்டும்", text or "", re.I):
        return "both"
    if video_word or (reel_word and not poster_word):
        return "video"
    return "poster" if poster_word else None                        # "reels poster" = a 9:16 poster


# Tamil-script talk that survives the Tanglish filler list: never a dish name on its own
_TA_FILLER_ONLY = re.compile(
    r"(?:\s*(?:என|எனக்கு|எனக்கும்|நமக்கு|ஒரு|ஒன்னு|பண்ணு\S*|பண்ணி\S*|போடு\S*|போட\S*|உருவாக்கு\S*|ரெடி|வேணும்|வேண்டும்|"
    r"செய்\S*|இப்போ|இப்ப|சீக்கிரம்|கொஞ்சம்|தா|தாங்க|குடு\S*|கொடு\S*|பாஸ்|அண்ணா|நம்ம|ஒரு\S*)[\s.,!?]*)+")


def parse_media_command(text: str) -> dict | None:
    """'Chicken Biryani ku 20% offer poster podu' -> {"kind": "poster", "dish": "Chicken Biryani", "discount": 20.0,
    "offer_text": None, "language": None, "format": None}; 'Mutton Biryani ku Buy 1 Get 1 video podu' ->
    {"kind": "video", ..., "discount": None, "offer_text": "BUY 1 GET 1"}. None when it is not a poster / video request.
    Tanglish in Tamil script (voice input: "பிரியாணிக்கு 20 பர்சென்ட் ஆஃபர் போஸ்டர் போடு") is read as Tanglish."""
    text = tanglish_normalizer.from_tamil_script(text or "")
    if re.search(r"\bjob\s+poster\b", text, re.I) and not re.search(r"\b(offers?|off|discount|%)\b|ஆஃபர்|தள்ளுபடி", text, re.I):
        return None
    m = MEDIA_WORD.search(text or "")
    if not m:
        return None
    offer = parse_offer(text)
    offer_word = re.search(r"\b(offers?|off|discount|thallupadi|thalupadi)\b|ஆஃபர்|தள்ளுபடி", text, re.I)
    if not (MAKE_WORD.search(text) or offer or offer_word):
        return None
    if ASKING.search(text) and not MAKE_WORD.search(text):
        return None                               # "video posts evlo" is a question about old posts
    lang = TA if re.search(r"\btamil\b|தமிழ்", text, re.I) else TANGLISH if re.search(r"\btanglish\b", text, re.I) else \
        EN if re.search(r"\benglish\b", text, re.I) else None
    # 9:16 ONLY when asked for; everything else is the 4:5 Studio poster
    fmt = "9:16" if re.search(r"9\s*:\s*16|\b(vertical|reels?|story|stories|status)\b", text, re.I) else None
    dish = _dish_from(text)
    if dish and _TA_FILLER_ONLY.fullmatch(dish):
        dish = ""                                 # "எனக்கு ஒரு ... பண்ணு": Tamil talk words left over, no dish named
    return {"kind": _kind_in(text) or "poster", "dish": dish,
            "discount": (offer or {}).get("discount"), "offer_text": (offer or {}).get("offer_text"),
            "language": lang, "format": fmt}


def is_complete(cmd: dict | None) -> bool:
    return bool(cmd and cmd.get("dish") and cmd.get("kind") and offer_label(cmd))


def need_details_text(cmd: dict, lang: str) -> str:
    kind = cmd["kind"]
    ex_en = f"Chicken Biryani ku 20% offer {kind} podu" if lang != EN else f"Create a {kind} for Chicken Biryani 20% off"
    if not cmd.get("dish"):
        return _t(lang, f"Which dish should the {kind} be for? For example: \"{ex_en}\".",
                  f"எந்த உணவுக்கு {kind} வேண்டும்? உதாரணம்: \"{ex_en}\".",
                  f"Endha dish ku {kind} venum? Udharanam: \"{ex_en}\".")
    return _t(lang, f"How much discount should the {kind} for {cmd['dish']} show? For example: \"{ex_en}\".",
              f"{cmd['dish']} {kind}-இல் எவ்வளவு தள்ளுபடி? உதாரணம்: \"{ex_en}\".",
              f"{cmd['dish']} {kind} la evlo discount podanum? Udharanam: \"{ex_en}\".")


# ---------------------------------------------------------------- guided, step-by-step offer poster / video
CANCEL = re.compile(r"\s*(cancel|stop|exit|quit|venaam|vendaam|venam|vendam|vaenaam|leave\s+it|forget\s+it|"
                    r"vidu|vidunga|skip|ரத்து|வேண்டாம்)\s*[.!]*\s*", re.I)
APP_OFFER = re.compile(r"\s*(3|app\s+offer|app\s+la\s+offer|offer\s+(mattum|only)|only\s+offer|just\s+(the\s+)?offer|"
                       r"no\s+(poster|video)|poster\s+video\s+(venaam|vendaam|illa))\b.*", re.I)
OFFER_TYPE_ONLY = re.compile(r"\s*(fixed|fixed\s+amount|flat|flat\s+amount|amount|rupees?|percentage|percent|%|"
                             r"percentage\s+discount|fixed\s+discount)\s*[.!]*\s*", re.I)
WHOLE_MENU = re.compile(r"\s*(all|all\s+items|all\s+dishes|ellaa?|ella|ellathukkum|ellaa\s+items|full\s+menu|whole\s+menu|"
                        r"motham|every\s+(item|dish)|எல்லா\S*)\s*[.!]*\s*", re.I)
_VAGUE_OFFER = re.compile(r"\b(offers?|ofer\w*|discount\w*|deal|promo\w*|thallupadi|thalupadi|thallubadi|tallupadi|kazhivu)\b|ஆஃபர்|தள்ளுபடி|சலுகை", re.I)
_VAGUE_DO = re.compile(r"\b(podu\w*|poda\w*|pottu|create\w*|make|pann\w*|venum|vendum|kudu\w*|start|add|new|pudhu|"
                       r"set|run|launch|give)\b|போடு|உருவாக்கு", re.I)


# "Yes" to the dish just worked on: adhukey / adhuke / adhukke / athuke / same / yes pannu / ok / seri / pannu ...
_SAME_YES = r"yes|yeah|yep|ok|okay|k|sari|seri|sery|aama|aamaa|ama|haan|s|done|go\s+ahead"
_SAME_CORE = (r"(?:adh|ath|idh|ith)u?kk?e+y?|(?:adh|ath)u?kku|adhe|athe|adhey|athey|adhu\s+dhaan|athu\s+than|"
              r"same(?:\s+dish)?|the\s+same(?:\s+dish)?|that(?:\s+one|\s+dish)?|அதுக்கே|அதற்கே|அதே|ஆமா|சரி")
_SAME_DO = r"pannu|pannunga|panni\s+tha|podu|podunga|create\s+pannu|make\s+it|please|pls|venum|da|bro"
SAME_DISH = re.compile(rf"\s*(?:(?:{_SAME_YES})\s*,?\s*)?(?:(?:{_SAME_CORE})\s*)?(?:(?:{_SAME_DO})\s*)*[.!]*\s*", re.I)


def is_same_dish_reply(text: str) -> bool:
    t = (text or "").strip()
    return bool(t) and bool(SAME_DISH.fullmatch(t))


def starts_guided_offer(text: str) -> bool:
    """'oru offer podu', 'offer create pannanum', 'create an offer', 'biryani ku offer podu': an offer request with NO
    offer value yet. (With a value and no poster / video word it is an app offer: offer_editor.)"""
    t = tanglish_normalizer.from_tamil_script(text or "")      # "ஆஃபர் கிரியேட் பண்ணு" -> "offer create pannu"
    return bool(_VAGUE_OFFER.search(t) and _VAGUE_DO.search(t) and not parse_offer(t) and not ASKING.search(t))


def parse_ambiguous_offer(text: str) -> dict | None:
    """'<dish> ku <offer> offer podu' WITHOUT 'poster' or 'video' -> show the 3-option choice (1. Poster / 2. Video / 3. App Offer)."""
    if parse_media_command(text):
        return None
    t = tanglish_normalizer.from_tamil_script(text or "")
    if not re.search(r"\boffers?\b|ஆஃபர்", t, re.I):
        return None
    offer = parse_offer(t)
    if not offer or not _VAGUE_DO.search(t) or ASKING.search(t) or WHOLE_MENU.search(t):
        return None
    if re.search(r"\b(\d{1,3}\s*(?:days?|naal\w*|nal)|one\s+week|oru\s+vaaram|month\s+end)\b|\d{1,3}\s*நாள்", t, re.I):
        return None
    dish = _dish_from(t)
    if not dish:
        return None
    return {"dish": dish, "discount": offer.get("discount"), "offer_text": offer.get("offer_text"), "raw_text": text or ""}


_RESTART = re.compile(r"\b(new|puthu\w*|pudhu\w*|vera|veru|innoru|another|again|marubadi\w*|restart|start\s+over|"
                      r"first\s+(?:la\s+)?irundhu)\b|புது\S*|புதிய", re.I)


_ORDINAL = [
    (1, r"first|1st|muthal\w*|mudhal\w*|mudal\w*|modhal\w*|மொதல்\S*|முதல்\S*|onnu|ondru|one|ஃபர்ஸ்ட்|ஒண்ணு|ஒன்னு|ஒன்று|ஒன்"),
    (2, r"second|2nd|rendaa?va\w*|irandaa?va\w*|rendu|irandu|two|செகண்ட்|ரெண்டாவது|இரண்டாவது|ரெண்டு|இரண்டு|டூ"),
    (3, r"third|3rd|moonaa?va\w*|moonu|moondru|three|தேர்ட்|மூணாவது|மூன்றாவது|மூணு|மூன்று|த்ரீ"),
    (4, r"fourth|4th|naalaa?va\w*|naalu|four|நாலாவது|நான்காவது|நாலு|ஃபோர்"),
    (5, r"fifth|5th|anjaa?va\w*|anju|five|அஞ்சாவது|ஐந்தாவது|அஞ்சு|ஃபைவ்"),
    (6, r"sixth|6th|aaraa?va\w*|aaru|six|ஆறாவது|ஆறு|சிக்ஸ்"),
    (7, r"seventh|7th|ezhaa?va\w*|ezhu|seven|ஏழாவது|ஏழு|செவன்"),
    (8, r"eighth|8th|ettaa?va\w*|ettu|eight|எட்டாவது|எட்டு|எய்ட்"),
    (9, r"ninth|9th|onbathaa?va\w*|onbathu|nine|ஒன்பதாவது|ஒன்பது|நைன்"),
    (10, r"tenth|10th|pathaa?va\w*|pathu|paththu|ten|பத்தாவது|பத்து|டென்"),
    (-1, r"last|kadaisi\w*|கடைசி\S*"),
]
_ORDINAL_RX = [(n, re.compile(rf"(?:{p})", re.I)) for n, p in _ORDINAL]
# the words that may stand around an ordinal in a pick: "muthalla irukkira dish", "andha first one", "1st option podu"
_PICK_WORD = re.compile(
    r"(?:the|that|this|andha|antha|indha|intha|option|number|no|item|dish|one|adhu|athu|athe|adhe|thu|irukk\w*|"
    r"iruk\w*|ulla|venum|vendum|edu\w*|pick|select|choose|podu|pannu|ok|okay|sari|seri|please|pls|thaan|than|ah|a|"
    r"da|bro|boss|la|le|il|vathu|vadhu|aavathu|அந்த|இந்த|அது|அதே|நம்பர்|இருக்கிற\S*|இருக்கு\S*|இருக்கும்\S*|உள்ள|வேணும்|"
    r"வேண்டும்|போடு|எடு\S*|தான்|ல|டிஷ்|ஆப்ஷன்)", re.I)


def pick_option(text: str, count: int) -> int | None:
    """A reply to a numbered list -> the 0-based choice: "2", "option 2", "2nd", "first one", "muthalla irukkira",
    "முதல்ல இருக்கிற", "kadaisi" (the last). None when the reply is not a pick (e.g. a dish name)."""
    words = re.findall(r"[\w\u0B80-\u0BFF]+", (text or "").lower())
    if not words or len(words) > 7 or count < 1:
        return None
    if words == ["one"]:                         # "one" alone = 1; "that one" names no position
        return 0
    if words[-1] == "one" and len(words) == 2 and words[0] in ("that", "this", "adhu", "idhu", "antha", "intha", "andha"):
        return None                              # "that one": points at something, but names no position
    pos, hits = None, 0
    for w in words:
        m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th|vathu|vadhu|aavathu|வது)?", w)
        if m:
            n = int(m.group(1))
        else:
            n = next((k for k, rx in _ORDINAL_RX if rx.fullmatch(w)), None)
            if n is None:
                if _PICK_WORD.fullmatch(w):
                    continue
                return None                      # another word: a dish name or a new request, not a pick
        hits += 1
        pos = n if pos is None else pos
    if hits == 0 or pos is None:
        return None
    i = count - 1 if pos == -1 else pos - 1
    return i if 0 <= i < count else None


def is_restart(text: str) -> bool:
    """Inside a poster / video flow: "new offer podalaam", "vera offer podu", "offer create pannu" (no dish, no value)
    start over. A reply that answers the question ("20% offer", "poster", a dish name) is not a restart."""
    t = tanglish_normalizer.from_tamil_script(text or "")
    if not _VAGUE_OFFER.search(t) or parse_offer(t) or ASKING.search(t):
        return False
    if _RESTART.search(t):
        return True
    return starts_guided_offer(t) and not _dish_from(t) and not _kind_in(t)


def _menu_price(text: str) -> float | None:
    """"180", "Rs.180", "yes 180", "₹ 99.50" -> the price; None when there is no sensible number."""
    m = re.search(r"(\d{1,6}(?:\.\d{1,2})?)", (text or "").replace(",", ""))
    if not m:
        return None
    v = float(m.group(1))
    return v if 0 < v <= 100000 else None


class OfferMediaFlow:
    """Asks only what is missing - 1) the dish (checked on the vendor's menu; several matches -> numbered options),
    2) poster or video, 3) the offer (20% / Rs.50 / Buy 1 Get 1) - then hands back a complete command.

    step(text, lang) -> {"text": reply} while asking, {"generate": cmd} when complete, {"app_offer": dish} when the
    vendor wants only an app offer (no poster / video), {"cancelled": reply} on "cancel"."""

    def __init__(self, vendor_id: int, mb: "MediaBridge | None" = None, adder=None, categories=None):
        self.vendor_id = vendor_id
        self._mb = mb
        # a dish not on the menu can be added first: adder(name, price, category) -> new menu row (MenuEditor.add_dish),
        # categories() -> the vendor's category names. Default: menu_editor.MenuEditor (menu-writer account).
        self.adder, self.categories = adder, categories
        self.pending: dict | None = None           # {"dish", "kind", "discount", "offer_text", "waiting", "options", ...}
        self.last_offer: dict | None = None        # remembers last offer ("same offer" / "அதே ஆஃபர்")

    def _menu_editor(self):
        from menu_editor import MenuEditor          # lazy: menu_editor is only needed when a dish is added
        return MenuEditor(self.vendor_id, None)

    def _add(self, name: str, price: float, category: str) -> dict:
        return (self.adder or self._menu_editor().add_dish)(name, price, category)

    def _category_names(self) -> list[str]:
        try:
            return list((self.categories or self._menu_editor().categories)())
        except Exception:
            return []

    @property
    def awaiting_yes_no(self) -> bool:
        return bool(self.pending and self.pending.get("waiting") == "add_confirm")

    def answers_confirm(self, text: str) -> bool:
        """At the "add it to your menu? (Yes / No)" gate: yes, no, cancel, or a dish that IS on the menu ("Paneer
        Biryani"). Anything else is a new message - the gate is dropped, never asked again in a loop."""
        import language as L
        t = (text or "").strip()
        if L.YES_RE.match(t) or L.NO_RE.match(t) or CANCEL.match(t):
            return True
        other = _dish_from(t)
        if not other or len(t.split()) > 6:
            return False
        try:
            return bool(self.mb.menu_matches(self.vendor_id, other))
        except Exception:
            return False

    @property
    def mb(self) -> "MediaBridge":
        return self._mb or bridge()

    def cancel(self) -> None:
        self.pending = None

    @property
    def active(self) -> bool:
        return bool(self.pending and self.pending.get("waiting") not in (None, "done"))

    def form_data(self) -> dict | None:
        p = self.pending
        if not p:
            return None
        done = p.get("waiting") == "done"
        return {"form_type": "offer_media",
                "fields": {"dish": p.get("dish"), "media_type": p.get("kind"), "offer": offer_label(p),
                           "discount": p.get("discount"), "offer_text": p.get("offer_text"), "format": p.get("format"),
                           "new_dish": dict(p["add"]) if p.get("add") else None},
                "step": "generate" if done else p.get("waiting"), "completed": done}

    # -------------------------------------------------------- start / reply
    def start_choice(self, cmd: dict, lang: str) -> dict:
        """'<dish> ku <offer> offer podu' without poster/video -> ask 1. Poster / 2. Video / 3. App Offer."""
        dish_in = self._menu_dish_in(cmd["dish"], cmd["dish"]) or cmd["dish"]   # "Chicken Biryani Vassu" -> the menu dish
        cmd = dict(cmd, dish=dish_in)
        hits = []
        try:
            hits = self.mb.menu_matches(self.vendor_id, dish_in)
        except Exception:
            hits = []
        if not hits:
            return self.start_add({"dish": dish_in, "kind": "poster", "discount": cmd.get("discount"),
                                   "offer_text": cmd.get("offer_text")}, lang)
        if len(hits) > 1:
            dish_obj = next((h for h in hits if h["product_name"].strip().lower() == dish_in.strip().lower()), hits[0])
        else:
            dish_obj = hits[0]
        dish = dish_obj["product_name"]
        disc, otxt, _ = resolve_price_offer(dish_obj.get("price"), cmd.get("discount"), cmd.get("offer_text"), cmd.get("raw_text", ""))
        self.pending = {"dish": dish, "kind": None, "discount": disc, "offer_text": otxt,
                        "waiting": "kind", "lang": lang, "from_choice": True}
        lbl = offer_label(self.pending) or ""
        return {"text": _t(lang,
                           f"{dish} ({lbl}) — how should I create this? (say a number):\n1. Poster\n2. Video\n3. App Offer",
                           f"{dish} க்கு {lbl} — எப்படி உருவாக்க வேண்டும்? (எண் சொல்லுங்கள்):\n1. Poster\n2. Video\n3. App Offer",
                           f"{dish} ku {lbl} — eppdi create pannanum? (number sollunga):\n1. Poster\n2. Video\n3. App Offer")}

    def start(self, text: str, lang: str, cmd: dict | None = None, last_dish: str | None = None) -> dict:
        """last_dish: the dish the vendor just worked on (added, edited, or made a poster / video for). With no dish
        in the request, it is offered first: "Yes" / "adhukke" / "same" takes it, a dish name takes that dish."""
        cmd = dict(cmd or {})
        if not cmd:
            offer = parse_offer(text) or {}
            cmd = {"kind": _kind_in(text), "dish": _dish_from(text), "discount": offer.get("discount"),
                   "offer_text": offer.get("offer_text"), "language": None, "format": None}
        self.pending = {"kind": cmd.get("kind"), "dish": None, "discount": cmd.get("discount"),
                        "offer_text": cmd.get("offer_text"), "language": cmd.get("language"),
                        "format": cmd.get("format"), "lang": lang, "waiting": None, "options": [], "first": True}
        if cmd.get("dish"):
            cmd["dish"] = self._menu_dish_in(text, cmd["dish"])
        if cmd.get("dish"):
            out = self._take_dish(cmd["dish"], lang)
            if out:
                return self._heard(out, lang)
        elif last_dish:
            self.pending.update(suggest=last_dish, waiting="dish")
            return {"text": self._suggest_text(last_dish, lang)}
        return self._heard(self._next(lang), lang)

    def _heard(self, out: dict, lang: str) -> dict:
        """Say back what was understood from ONE sentence ("Naan purinjadhu: Mutton Biryani - 20% - video"), so a
        misheard voice request is caught at once. Only when two or more parts were heard, and only on a question."""
        p = self.pending or {}
        parts = [x for x in (p.get("dish"), offer_label(p) or None,
                             {"poster": "poster", "video": "video", "both": "poster + video"}.get(p.get("kind"))) if x]
        if len(parts) < 2 or not out or not out.get("text") or out.get("cancelled"):
            return out
        line = " - ".join(parts)
        head = _t(lang, f"I understood: {line}.", f"நான் புரிஞ்சுக்கிட்டது: {line}.", f"Naan purinjadhu: {line}.")
        tail = _t(lang, ' (Not right? Just say it again, or "cancel".)', ' (தப்புன்னா மறுபடி சொல்லுங்க, இல்ல "cancel".)',
                  ' (Thappunaa thirumba sollunga, illa "cancel".)')
        return dict(out, text=f"{head}{tail}\n{out['text']}")

    def _menu_dish_in(self, text: str, dish: str) -> str:
        """'Chicken Biryani 20 Parsandejnu Vassu Panniththaa' is not a dish: when the leftover words are not on the
        menu, the longest run of the vendor's words that IS a menu dish wins ("chicken biryani"); the rest is talk.
        Nothing on the menu in the sentence -> the leftover stays (the vendor may want to add it)."""
        try:
            # a short leftover not on the menu ("paneer tikka") is a new dish to offer to add - never a part of it
            if not dish or len(dish.split()) <= 2 or self.mb.menu_matches(self.vendor_id, dish):
                return dish
            words = re.findall(r"[A-Za-z]+", tanglish_normalizer.from_tamil_script(text or dish))
            for n in range(min(5, len(words)), 0, -1):
                for i in range(len(words) - n + 1):
                    window = " ".join(words[i:i + n])
                    if _FILLER.fullmatch(window) or len(window) < 3:
                        continue
                    if self.mb.menu_matches(self.vendor_id, window):
                        return window.title() if window.islower() else window
        except Exception:
            return dish
        # no menu dish in it and a long leftover ("Vassu Enakku Panniththaa Ithu"): talk, not a new dish to add -
        # ask which dish instead of offering to add the leftover to the menu
        return "" if len(dish.split()) > 3 else dish

    def _suggest_text(self, dish: str, lang: str) -> str:
        k = (self.pending or {}).get("kind")
        en = {"video": "a video", "both": "a poster and a video"}.get(k, "a poster" if k == "poster" else "an offer poster / video")
        ta = {"video": "வீடியோ", "poster": "போஸ்டர்", "both": "போஸ்டர் மற்றும் வீடியோ"}.get(k, "போஸ்டர் / வீடியோ")
        tg = {"video": "video", "poster": "poster", "both": "poster-um video-um"}.get(k, "poster / video")
        return _t(lang, f"You just worked on '{dish}' — would you like to create {en} for it, or tell me another dish name?",
                  f"நீங்கள் கடைசியாக '{dish}' செய்திருக்கிறீர்கள் — அதற்கே {ta} உருவாக்கவா, அல்லது வேறு உணவுப் பெயர் சொல்லுங்கள்?",
                  f"Neenga kadaisiya '{dish}' pannirukkinga — adhukku {tg} create pannava, illa vera dish name sollunga?")

    def start_add(self, cmd: dict, lang: str) -> dict:
        """A complete request ("Peking Duck ku 20% offer poster podu") for a dish NOT on the menu: offer to add it
        first; the poster / video is made right after, without asking anything again."""
        self.pending = {"kind": cmd.get("kind"), "dish": None, "discount": cmd.get("discount"),
                        "offer_text": cmd.get("offer_text"), "language": cmd.get("language"),
                        "format": cmd.get("format"), "lang": lang, "waiting": None, "options": [], "first": False}
        return self._offer_add(cmd["dish"], lang)

    def step(self, text: str, lang: str) -> dict:
        p = self.pending
        if not p or p.get("waiting") in (None, "done"):
            return self.start(text, lang)
        p["first"] = False
        if CANCEL.fullmatch(text or ""):
            self.pending = None
            return {"cancelled": _t(lang, "Okay, cancelled. No poster or video was made.",
                                    "சரி, ரத்து செய்யப்பட்டது. போஸ்டரோ வீடியோவோ உருவாக்கப்படவில்லை.",
                                    "Sari, cancel panniten. Poster / video edhuvum create pannala.")}
        waiting = p["waiting"]
        import language as L
        import menu_editor
        if not waiting.startswith("add_") and is_restart(text):
            # "new offer podalaam" / "offer create pannu" in the middle: start again from the beginning
            self.pending = None
            res = self.start(text, lang)
            if res.get("text"):
                rest = re.sub(r"^(?:Sari|Sure|Okay|சரி)\s*[!,.]\s*", "", res["text"])
                res["text"] = _t(lang, "Okay, starting fresh! ", "சரி, புதிதாகத் தொடங்கலாம்! ", "Sari, puthusa start pannalaam! ") + rest
            return res
        if waiting == "dish" and L.NO_RE.match(text or "") and not p.get("suggest"):
            self.pending = None              # "no" / "illa" to "which dish?" is not a dish: stop
            return {"cancelled": _t(lang, "Okay, cancelled. No poster or video was made.",
                                    "சரி, ரத்து செய்யப்பட்டது. போஸ்டரோ வீடியோவோ உருவாக்கப்படவில்லை.",
                                    "Sari, cancel panniten. Poster / video edhuvum create pannala.")}
        if waiting == "dish" and menu_editor.NOISE_NAME_RE.fullmatch(text or ""):
            return {"text": self._ask("dish", lang)}           # "stay", "wait", "hello": ask again
        fixed = menu_editor.correction(text) if p.get("dish") and not waiting.startswith("add_") else None
        if fixed:                            # "not chicken biryani it's mutton biryani": the dish, then the same step
            p["dish"] = None
            out = self._take_dish(fixed, lang)
            note = _t(lang, f"Got it, updated to {p.get('dish') or fixed}. ",
                      f"சரி, '{p.get('dish') or fixed}' என்று மாற்றப்பட்டது. ",
                      f"Seri, '{p.get('dish') or fixed}' nu maathitten. ")
            res = out or self._next(lang)
            if res.get("text"):
                res["text"] = note + res["text"]
            return res
        if waiting.startswith("add_"):
            return self._add_step(text, lang)
        # any reply may carry more than was asked ("Chicken Biryani video 20%"): take every part it has
        if not p.get("kind"):
            k = _kind_in(text)
            if waiting == "kind":
                k = spoken_kind(text) or {0: "poster", 1: "video"}.get(pick_option(text, 2))
                if not k and (APP_OFFER.fullmatch(text.strip()) or pick_option(text, 3) == 2):
                    dish, lbl = p.get("dish"), offer_label(p)
                    from_choice = p.get("from_choice")
                    self.pending = None
                    if from_choice and dish and lbl:
                        return {"app_offer": dish, "app_offer_cmd": f"{dish} ku {lbl} offer podu"}
                    return {"app_offer": dish}
                if k in ("poster", "video") and p.get("from_choice") and offer_label(p):
                    cmd = {"kind": k, "dish": p["dish"], "discount": p.get("discount"),
                           "offer_text": p.get("offer_text"), "language": None, "format": p.get("format"), "on_menu": True}
                    self.pending = None
                    return {"generate": cmd, "direct": True}
            p["kind"] = k or p.get("kind")
        if waiting == "offer" and not offer_label(p):
            if re.fullmatch(r"\W*(?:the\s+)?(?:same(?:\s+offer)?|adhe(?:\s+offer)?|athe(?:\s+offer)?|adhey(?:\s+offer)?|athey(?:\s+offer)?|அதே(?:\s*ஆஃபர்)?)\W*",
                            text or "", re.I):
                if self.last_offer:
                    p.update(self.last_offer)
                    return self._next(lang)
                return {"text": _t(lang, "I don't have a previous offer yet. ", "முந்தைய ஆஃபர் எதுவும் இல்லை. ",
                                   "Munnadi offer edhuvum illa. ") + self._ask("offer", lang)}
            n = re.fullmatch(r"\W*(\d{1,2})\s*(?:%|percent\w*|parsand\w*|ku)?\W*", text or "", re.I)
            if n and 1 <= int(n.group(1)) <= 90:
                text = f"{n.group(1)}% off"            # "15" to "what offer?" = 15% off
            again = re.match(r"\W*(?:illa|ille|no|not|vendaam|venam)\b[\s,]*(.+)$", text or "", re.I)
            if again and not parse_offer(again.group(1)):
                name = _dish_from(again.group(1))
                if name and self.mb.menu_matches(self.vendor_id, name):
                    p["dish"] = None
                    out = self._take_dish(name, lang)    # "illa chicken biryani": that dish, then the offer again
                    return out or self._next(lang)
        if not offer_label(p):
            offer = parse_offer(text)
            if offer:
                p.update(offer)
        if re.search(r"9\s*:\s*16|\b(vertical|reels?|story|stories|status)\b", text or "", re.I):
            p["format"] = "9:16"
        if waiting == "dish" and OFFER_TYPE_ONLY.fullmatch(text or ""):
            # "fixed" / "percentage" as the answer to "which dish?": an offer in the app, typed the old way
            self.pending = None
            return {"app_offer": None, "offer_type_reply": text.strip()}
        if waiting == "dish" and WHOLE_MENU.fullmatch(text or ""):
            self.pending = None              # a whole-menu offer has no single dish to show: an app offer
            return {"app_offer": None, "whole_menu": True}
        suggest = p.pop("suggest", None)
        if waiting == "dish" and suggest:
            import language as L
            if L.YES_RE.match(text or "") or is_same_dish_reply(text):
                out = self._take_dish(suggest, lang)      # "yes" / "adhukke" / "same": the dish just worked on
                return out or self._next(lang)
            if L.NO_RE.match(text or "") and len((text or "").split()) <= 4:
                return {"text": self._ask("dish", lang)}    # "no" / "illa vera dish": not that one - which one then?
        if waiting == "dish" and re.search(r"\b(theriyala|teriyala|nee\s+sollu|neenga\s+sollunga|nee\s+select|suggest\w*|"
                                           r"edhavadhu|ethavathu|unga\s+choice|any\s+dish)\b|தெரியல|நீ\s*சொல்லு", text or "", re.I):
            kind, self.pending = p.get("kind"), None
            return {"idea_please": kind or "poster"}      # "nee sollu": the Secretary suggests one from the data
        if waiting == "dish":
            pick = text.strip().rstrip(".")
            if p.get("options") and (pick.isdigit() or pick_option(text, len(p["options"])) is not None):
                i = int(pick) - 1 if pick.isdigit() else pick_option(text, len(p["options"]))
                if 0 <= i < len(p["options"]):
                    p["dish"], p["options"] = p["options"][i], []
                    return self._next(lang)
                return {"text": self._options_text(lang, again=True)}
            if not p.get("options") and pick_option(text, 5) is not None:
                return {"text": self._ask("dish", lang)}
            name = _dish_from(text)
            if name:
                out = self._take_dish(name, lang)
                if out:
                    return out
            elif not p.get("dish"):          # "poster" while choosing a number: keep the choice open
                return {"text": self._options_text(lang, again=True) if p.get("options") else self._ask("dish", lang)}
        elif waiting == "offer" and not offer_label(p) and self._llm_offer(text, lang):
            return self._next(lang)              # the rules missed it; the model read the offer by meaning
        elif waiting == "kind" and not p.get("kind") and self._llm_kind(text, lang):
            return self._next(lang)
        elif waiting == "offer" and not offer_label(p):
            return {"text": _t(lang, "Sorry, I did not get the offer. ", "மன்னிக்கவும், ஆஃபர் புரியவில்லை. ",
                               "Sorry, offer puriyala. ") + self._ask("offer", lang)}
        elif waiting == "kind" and not p.get("kind"):
            return {"text": self._ask("kind", lang)}
        return self._next(lang)

    # -------------------------------------------------------- meaning fallback (step_interpreter)
    def _llm_kind(self, text: str, lang: str) -> bool:
        k = step_interpreter.kind(self._ask("kind", lang), text)
        if k:
            self.pending["kind"] = k
        return bool(k)

    def _llm_offer(self, text: str, lang: str) -> bool:
        got = step_interpreter.offer(self._ask("offer", lang), text)
        if got:
            self.pending.update(got)
        return bool(got)

    # -------------------------------------------------------- helpers
    def _take_dish(self, name: str, lang: str) -> dict | None:
        """Checks the dish on the vendor's menu. Returns a reply while it still needs an answer, else None."""
        p = self.pending
        try:
            hits = self.mb.menu_matches(self.vendor_id, name)
        except Exception:
            p["dish"] = name                                # menu not readable here: the service checks it again
            return None
        names = list(dict.fromkeys(h["product_name"] for h in hits))
        if len(names) == 1 or (names and names[0].lower().strip() == name.lower().strip()):
            p["dish"], p["options"] = names[0], []
            return None
        if len(names) > 1:
            p["options"], p["waiting"] = names[:8], "dish"
            return {"text": self._options_text(lang)}
        if _CASUAL_VERB_END.search(name.strip()):
            return {"text": self._ask("dish", lang)}
        return self._offer_add(name, lang)

    # -------------------------------------------------------- not on the menu: add it, then make the media
    def _offer_add(self, name: str, lang: str) -> dict:
        p = self.pending
        p["add"], p["waiting"], p["options"] = {"name": name, "price": None, "category": None}, "add_confirm", []
        try:
            menu = [r["product_name"] for r in self.mb.menu_items(self.vendor_id)]
        except Exception:
            menu = []
        import difflib as _dl
        close = _dl.get_close_matches(name.lower(), [m.lower() for m in menu], n=3, cutoff=0.6)
        sugg = [m for m in menu if m.lower() in close][:3]
        hint = ("\n" + _t(lang, f"(Or did you mean {' / '.join(sugg)}? Just type that name.)",
                          f"(அல்லது {' / '.join(sugg)}? அந்த பெயரை அனுப்பவும்.)",
                          f"(Illa {' / '.join(sugg)} ah? Andha peyar type pannunga.)")) if sugg else ""
        what = self._what(lang)
        return {"text": _t(lang, f"'{name}' is not in your menu yet. If you like, I can add it to your menu and then "
                                 f"create the offer {what} right away! Shall I add it? (Yes / No)",
                           f"'{name}' உங்கள் மெனுவில் இல்லை. நீங்கள் விரும்பினால், இதை உங்கள் மெனுவில் சேர்த்து, உடனே "
                           f"ஆஃபர் {what} உருவாக்கித் தருகிறேன்! சேர்க்கவா? (Yes / No)",
                           f"'{name}' unga menu la illa. Neenga virumbinaal naan idhai unga menu la add pannittu, udane "
                           f"offer {what} create panni tharen! Add pannava? (Yes / No)") + hint}

    def _what(self, lang: str) -> str:
        k = (self.pending or {}).get("kind")
        if k == "both":
            return _t(lang, "poster and video", "போஸ்டர் மற்றும் வீடியோ", "poster-um video-um")
        if k == "video":
            return _t(lang, "video", "வீடியோ", "video")
        if k == "poster":
            return _t(lang, "poster", "போஸ்டர்", "poster")
        return _t(lang, "poster / video", "போஸ்டர் / வீடியோ", "poster / video")

    def _add_step(self, text: str, lang: str) -> dict:
        import language as L
        p, add = self.pending, self.pending["add"]
        waiting, t = p["waiting"], (text or "").strip()
        if waiting == "add_confirm":
            if L.NO_RE.match(t):
                self.pending = None
                return {"cancelled": _t(lang, f"Okay, I did not add '{add['name']}' and no poster or video was made.",
                                        f"சரி, '{add['name']}' சேர்க்கப்படவில்லை; போஸ்டரோ வீடியோவோ உருவாக்கப்படவில்லை.",
                                        f"Sari, '{add['name']}' add pannala, poster / video um create pannala.")}
            if not L.YES_RE.match(t):
                other = _dish_from(t)          # "Chicken Biryani": the vendor meant a dish that IS on the menu
                if other and len(t.split()) <= 6:
                    try:
                        hits = self.mb.menu_matches(self.vendor_id, other)
                    except Exception:
                        hits = []
                    if hits:
                        p.pop("add", None)
                        out = self._take_dish(other, lang)
                        return out or self._next(lang)
                return {"text": _t(lang, f"Shall I add '{add['name']}' to your menu? Please reply Yes or No.",
                                   f"'{add['name']}' மெனுவில் சேர்க்கவா? Yes அல்லது No என்று அனுப்பவும்.",
                                   f"'{add['name']}' menu la add pannava? Yes illa No sollunga.")}
            add["price"] = _menu_price(t)                    # "yes, 180" gives the price at once
            p["waiting"] = "add_price"
            if add["price"] is None:
                return {"text": self._ask_price(lang)}
            return {"text": self._ask_category(lang)} | self._set("add_category")
        if waiting == "add_price":
            add["price"] = _menu_price(t)
            if add["price"] is None:
                return {"text": _t(lang, "Please send just the price, for example 180.", "விலையை மட்டும் அனுப்பவும், உதாரணம் 180.",
                                   "Price mattum sollunga, udharanam 180.")}
            p["waiting"] = "add_category"
            return {"text": self._ask_category(lang)}
        # add_category: a number from the list, or a category name (an unknown name becomes a new category)
        cats = p.get("cats") or []
        pick = t.rstrip(".")
        if pick.isdigit():
            if not (1 <= int(pick) <= len(cats)):
                return {"text": self._ask_category(lang)}
            add["category"] = cats[int(pick) - 1]
        elif re.search(r"[A-Za-z\u0B80-\u0BFF]", pick):
            add["category"] = pick[:60]
        else:
            return {"text": self._ask_category(lang)}
        try:
            row = self._add(add["name"], add["price"], add["category"])
        except Exception as e:
            print("menu add (offer media) error:", repr(e), flush=True)
            self.pending = None
            return {"error": f"service_error:could not save the dish ({type(e).__name__})", "dish": add["name"],
                    "cancelled": _t(lang, "Sorry, I could not add the dish to your menu right now. Please try again, "
                                          "or add it in the Ziddu Vendor App.",
                                    "மன்னிக்கவும், இப்போது மெனுவில் சேர்க்க முடியவில்லை. மீண்டும் முயற்சிக்கவும் அல்லது Ziddu Vendor App-இல் சேர்க்கவும்.",
                                    "Sorry, ippo menu la add panna mudiyala. Marupadi try pannunga, illa Ziddu Vendor App la add pannunga.")}
        p["dish"] = (row or {}).get("product_name") or add["name"]
        p["added"] = True
        note = _t(lang, f"Done! '{p['dish']}' is now on your menu ({_rs(add['price'])}, {add['category']}).",
                  f"முடிந்தது! '{p['dish']}' இப்போது உங்கள் மெனுவில் ({_rs(add['price'])}, {add['category']}).",
                  f"Done! '{p['dish']}' ippo unga menu la irukku ({_rs(add['price'])}, {add['category']}).")
        out = self._next(lang)                            # straight on: poster / video (or the one detail still missing)
        out["note"] = note
        return out

    def _set(self, waiting: str) -> dict:
        self.pending["waiting"] = waiting
        return {}

    def _ask_price(self, lang: str) -> str:
        n = self.pending["add"]["name"]
        return _t(lang, f"What is the price of {n}? (Example: 180)", f"{n} விலை என்ன? (உதாரணம்: 180)",
                  f"{n} price evlo? (Udharanam: 180)")

    def _ask_category(self, lang: str) -> str:
        p = self.pending
        p["cats"] = cats = self._category_names()[:12]
        n = p["add"]["name"]
        lst = ("\n" + "\n".join(f"{i}. {c}" for i, c in enumerate(cats, 1))) if cats else ""
        return _t(lang, f"Which category should {n} go in? Reply with the number, or type a new category name.{lst}",
                  f"{n} எந்த வகையில் (category) சேர்க்க வேண்டும்? எண்ணை அனுப்பவும், அல்லது புதிய வகையின் பெயரை அனுப்பவும்.{lst}",
                  f"{n} endha category la add pannanum? Number sollunga, illa pudhu category peyar type pannunga.{lst}")

    def _options_text(self, lang: str, again: bool = False) -> str:
        opts = "\n".join(f"{i}. {n}" for i, n in enumerate(self.pending["options"], 1))
        head = _t(lang, "Your menu has more than one match. Which one? (reply with the number)",
                  "உங்கள் மெனுவில் ஒன்றுக்கு மேல் உள்ளது. எது? (எண்ணை அனுப்பவும்)",
                  "Unga menu la onnukku mela irukku. Edhu? (number sollunga)")
        if again:
            head = _t(lang, "Please reply with one of these numbers.", "இந்த எண்களில் ஒன்றை அனுப்பவும்.",
                      "Indha number la onnu sollunga.")
        return f"{head}\n{opts}"

    def _next(self, lang: str) -> dict:
        p = self.pending
        for need in ("dish", "kind", "offer"):
            have = p.get("dish") if need == "dish" else p.get("kind") if need == "kind" else offer_label(p)
            if not have:
                p["waiting"] = need
                return {"text": self._ask(need, lang)}
        p["waiting"] = "done"                              # form_data shows the completed form for this turn
        self.last_offer = {"discount": p.get("discount"), "offer_text": p.get("offer_text")}
        return {"generate": {"kind": p["kind"], "dish": p["dish"], "discount": p.get("discount"),
                             "offer_text": p.get("offer_text"), "language": p.get("language"), "format": p.get("format")}}

    def _ask(self, need: str, lang: str) -> str:
        p = self.pending
        dish = p.get("dish") or ""
        hint = ("\n" + _t(lang, "(Type \"cancel\" any time to stop.)", "(நிறுத்த \"cancel\" என்று அனுப்பவும்.)",
                          "(Stop panna \"cancel\" nu type pannunga.)")) if p.get("first") else ""
        if need == "dish":
            what = {"poster": ("poster", "போஸ்டர்", "poster"), "video": ("offer video", "ஆஃபர் வீடியோ", "offer video"),
                    "both": ("poster & video", "போஸ்டர் & வீடியோ", "poster & video")}.get(
                p.get("kind") or "", ("offer", "ஆஃபர்", "offer"))
            opts_text = ""
            if not p.get("options") and self.vendor_id is not None:
                try:
                    rows = self.mb.menu_items(self.vendor_id) or []
                    names = [r["product_name"] for r in rows if r.get("product_name")][:5]
                    if names:
                        p["options"] = names
                        opts_text = "\n" + "\n".join(f"{i}. {n}" for i, n in enumerate(names, 1))
                except Exception:
                    pass
            return _t(lang, f"Sure! Which dish from your menu do you want the {what[0]} for? (Example: Chicken Biryani)",
                      f"சரி! எந்த உணவுக்கு {what[1]} வேண்டும்? (உதாரணம்: Chicken Biryani)",
                      f"Sari! Endha dish ku {what[2]} podanum? (Example: Chicken Biryani)") + opts_text + hint
        if need == "kind":
            return _t(lang, f"Should I create a Poster or an Offer Video for {dish}?\n1. Poster\n2. Offer Video\n"
                            "(Both? Reply \"both\". Only an offer in the app, without poster / video? Reply 3.)",
                      f"{dish}-க்கு போஸ்டர் உருவாக்கவா அல்லது ஆஃபர் வீடியோ உருவாக்கவா?\n1. போஸ்டர்\n2. ஆஃபர் வீடியோ\n"
                      "(இரண்டும் வேண்டுமா? \"both\" என்று அனுப்பவும். போஸ்டர் / வீடியோ இல்லாமல் ஆப்பில் ஆஃபர் மட்டும் வேண்டுமா? 3 என்று அனுப்பவும்.)",
                      f"{dish} ku Poster create pannava illa Offer Video create pannava?\n1. Poster\n2. Offer Video\n"
                      "(Rendum venum na \"both\" nu sollunga. Poster / video illama app la offer mattum podanum na 3 nu sollunga.)") + hint
        return _t(lang, "What offer do you want to give? (Example: 20% Off, Rs.50 Off, Buy 1 Get 1)",
                  "என்ன ஆஃபர் போட வேண்டும்? (உதாரணம்: 20% Off, Rs.50 Off, Buy 1 Get 1)",
                  "Enna offer poda poringa? (Example: 20% Off, Rs.50 Off, Buy 1 Get 1)") + hint


def all_clear(lang: str) -> str:
    """'enna problem' when nothing has gone wrong."""
    return _t(lang, "There is no problem right now! Everything is working fine — how can I help you?",
              "இப்போது எந்தப் பிரச்சனையும் இல்லை! எல்லாம் சரியாக வேலை செய்கிறது — உங்களுக்கு என்ன உதவி வேண்டும்?",
              "Ippo entha problem-um illa! Ellam sariya work aagudhu — ungalukku enna help venum?")


def explain_error(err: dict, lang: str) -> str:
    """"enna problem" right after a poster / video failed: the actual reason, in the vendor's language."""
    kind = err.get("kind") or "video"
    dish = err.get("dish") or ""
    what = {"poster": ("poster", "போஸ்டர்", "poster"), "video": ("video", "வீடியோ", "video"),
            "menu": ("menu change", "மெனு மாற்றம்", "menu change")}.get(kind, (kind, kind, kind))
    reason = str(err.get("reason") or "")
    if reason == "offline":
        why = _t(lang, f"the {what[0]} engine was not running at that moment, so I could not reach it.",
                 f"அந்த நேரத்தில் {what[1]} சேவை இயங்கவில்லை, அதனால் அணுக முடியவில்லை.",
                 f"andha nerathula {what[2]} engine odala, adhanaala connect panna mudiyala.")
        fix = _t(lang, "It is usually back in a minute; please ask again.", "சிறிது நேரத்தில் சரியாகும்; மீண்டும் கேளுங்கள்.",
                 "Konja nerathula sari aagidum; marupadi kelunga.")
    elif reason == "timeout":
        why = _t(lang, "the video engine was still rendering when I stopped waiting (long renders can take a few minutes).",
                 "நான் காத்திருந்த நேரத்தில் வீடியோ இன்னும் உருவாகிக்கொண்டிருந்தது (சில நேரம் சில நிமிடங்கள் ஆகும்).",
                 "naan wait panna neram mudiyumbodhu video innum render aagittu irundhuchu (sila neram konja nimisham aagum).")
        fix = _t(lang, "Please ask again in a minute.", "ஒரு நிமிடம் கழித்து மீண்டும் கேளுங்கள்.", "Oru nimisham kazhichu marupadi kelunga.")
    elif reason == "not_in_menu":
        why = _t(lang, f"'{dish}' is not on your menu.", f"'{dish}' உங்கள் மெனுவில் இல்லை.", f"'{dish}' unga menu la illa.")
        fix = _t(lang, "Add it to the menu (I can do it for you) and ask again.",
                 "அதை மெனுவில் சேர்த்து (நான் சேர்த்துத் தருகிறேன்) மீண்டும் கேளுங்கள்.",
                 "Menu la add pannunga (naane add panni tharen), apram marupadi kelunga.")
    elif reason == "no_photo":
        why = _t(lang, f"I could not get an HD photo of '{dish}' in time, and a video cannot be made without the dish photo.",
                 f"'{dish}' உணவின் HD புகைப்படம் சரியான நேரத்தில் கிடைக்கவில்லை; புகைப்படம் இல்லாமல் வீடியோ உருவாக்க முடியாது.",
                 f"'{dish}' oda HD photo time ku kidaikkala; dish photo illama video panna mudiyadhu.")
        fix = _t(lang, "Please ask again (the photo is usually ready the second time), or add a dish photo in the Ziddu app.",
                 "மீண்டும் கேளுங்கள் (இரண்டாவது முறை புகைப்படம் தயாராக இருக்கும்), அல்லது Ziddu ஆப்பில் உணவுப் படம் சேர்க்கவும்.",
                 "Marupadi kelunga (rendavadhu thadava photo ready-a irukkum), illa Ziddu app la dish photo add pannunga.")
    elif reason.startswith("missing_details:"):
        missing = reason.split(":", 1)[1]
        why = _t(lang, f"some shop details are missing: {missing}.", f"கடை விவரங்கள் சில இல்லை: {missing}.",
                 f"konjam shop details illa: {missing}.")
        fix = _t(lang, "Add them in the Ziddu Vendor App and ask again.", "Ziddu Vendor App-இல் சேர்த்து மீண்டும் கேளுங்கள்.",
                 "Ziddu Vendor App la add panni marupadi kelunga.")
    else:
        detail = reason.split(":", 1)[1] if ":" in reason else ""
        why = _t(lang, f"the {what[0]} engine reported an error" + (f": {detail}" if detail else "."),
                 f"{what[1]} சேவை பிழை காட்டியது" + (f": {detail}" if detail else "."),
                 f"{what[2]} engine error kaatuchu" + (f": {detail}" if detail else "."))
        fix = _t(lang, "Please try again in a moment.", "சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கவும்.",
                 "Konja nerathula marupadi try pannunga.")
    head = _t(lang, f"Here is what happened with the {what[0]}" + (f" for {dish}" if dish else "") + ": ",
              (f"{dish} " if dish else "") + f"{what[1]}-இல் நடந்தது: ",
              (f"{dish} " if dish else "") + f"{what[2]} la nadandhadhu: ")
    return f"{head}{why}\n{fix}"


SAFE_FILENAME = re.compile(r"[\w.-]+\.(mp4|webm|mov)", re.I)


def video_sig(vendor_id: int, filename: str) -> str:
    return hmac.new(C.VIDEO_SERVICE_SECRET.encode(), f"video:{int(vendor_id)}/{filename}".encode(),
                    hashlib.sha256).hexdigest()[:32]


def video_proxy_url(vendor_id: int, filename: str) -> str:
    return f"{C.SLM_PUBLIC_URL.rstrip('/')}/media/video/{int(vendor_id)}/{filename}?sig={video_sig(vendor_id, filename)}"


def check_video_sig(vendor_id: int, filename: str, sig: str) -> bool:
    return bool(SAFE_FILENAME.fullmatch(filename or "")) and hmac.compare_digest(video_sig(vendor_id, filename), sig or "")


_default: MediaBridge | None = None


def bridge() -> MediaBridge:
    global _default
    if _default is None:
        _default = MediaBridge()
    return _default
