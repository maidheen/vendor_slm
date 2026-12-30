"""Natural vendor chat: 100 phrases the way owners really talk to the 5 managers.

Tamil voice-typing script, Tanglish slang, small talk in every tab, data-backed business advice ("biryani ku
offer pottaa eppadi irukkum?"), conversational filler around dish / person names ("ippo namma offer
podalaamaa?"), mid-flow restarts and corrections, and questions asked in the wrong tab. Advice figures are
checked against ziddu_db. Every write is answered no / cancel, and poster / video generation is switched off.

    python tests\\test_natural_vendor_chat.py
"""
from __future__ import annotations
import os, tempfile
os.environ["SLM_NAMES_FILE"] = os.path.join(tempfile.gettempdir(), "slm_test_names.json")   # never the real names file
os.environ["SLM_UNRECOGNIZED_LOG"] = os.path.join(tempfile.gettempdir(), "slm_unrecognized_test.jsonl")   # never the real log

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymysql  # noqa: E402

import config as C  # noqa: E402
import media_bridge  # noqa: E402
from secretary import Secretary  # noqa: E402

VENDOR = 2


def _no_media(*a, **k):
    raise AssertionError("poster / video generation must not run in this test")


def _block_media():
    """Only when this script runs: never at import, so unittest discover's other modules keep the real class."""
    for _name in ("create_offer_poster", "create_offer_video", "refresh_poster"):
        if hasattr(media_bridge.MediaBridge, _name):
            setattr(media_bridge.MediaBridge, _name, _no_media)

root = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER, password=C.ADMIN_PASSWORD,
                       database=C.DB_NAME, autocommit=True)


def rows(sql, *a):
    with root.cursor() as cur:
        cur.execute(sql, a)
        return cur.fetchall()


def star_dish():
    """The best-selling dish of the vendor (rows with the same name are one dish), from paid bills."""
    qty: dict[int, float] = {}
    for (products,) in rows("SELECT products FROM bills WHERE vendor_id=%s AND payment_status IN ('paid', 'success')",
                            VENDOR):
        try:
            for p in json.loads(products or "[]"):
                qty[int(p.get("item_id"))] = qty.get(int(p.get("item_id")), 0) + float(p.get("quantity") or 0)
        except (ValueError, TypeError, AttributeError):
            continue
    by_name: dict[str, list] = {}
    for i, n in rows("SELECT id, product_name FROM menu_items WHERE vendor_id=%s", VENDOR):
        r = by_name.setdefault(n.strip().lower(), [n.strip(), 0.0])
        r[1] += qty.get(int(i), 0)
    if not by_name or not any(v[1] for v in by_name.values()):
        return None, 0
    name, sold = max(by_name.values(), key=lambda v: v[1])
    return name, sold


STAR, STAR_SOLD = star_dish()
SOLD_TXT = f"{STAR_SOLD:g}"

ERROR_TEXT = re.compile(r"traceback|exception|error|\[debug|pymysql|sql syntax|file \"", re.I)
REFUSAL = re.compile(r"mudiyadhu|mudiyathu|cannot help|can't help|i can only|only answer|puriyala|"
                     r"don't understand|didn't understand|not sure what|புரியவில்லை|முடியாது", re.I)
TAMIL = re.compile(r"[\u0B80-\u0BFF]")


# ------------------------------------------------------------------ checks: (answer, secretary) -> (ok, why)
def warm(a, s):
    """A friendly reply in this tab: no refusal, no handoff."""
    if s.switch_to:
        return False, f"handed to {s.switch_to}"
    return not REFUSAL.search(a), "stiff refusal"


def warm_ta(a, s):
    ok, why = warm(a, s)
    return (ok and bool(TAMIL.search(a))), (why if not ok else "not in Tamil")


def has(*texts):
    def c(a, s):
        return any(t.lower() in a.lower() for t in texts), f"expected one of {texts}"
    return c


def lacks(*texts):
    def c(a, s):
        bad = [t for t in texts if t.lower() in a.lower()]
        return not bad, f"must not contain {bad}"
    return c


def both(*checks):
    def c(a, s):
        for ch in checks:
            ok, why = ch(a, s)
            if not ok:
                return ok, why
        return True, ""
    return c


def either(*checks):
    def c(a, s):
        res = [ch(a, s) for ch in checks]
        return any(ok for ok, _ in res), " / ".join(why for _, why in res)
    return c


def goes_to(role):
    """New structure (c5e4970): Sales became the Marketing Manager; the Personal Secretary is the master and answers
    sales herself; Accounts owns the bills; a media ask from a non-media tab goes to Marketing (a media role)."""
    import config as C
    want = C.ROLE_ALIASES.get(role, role)
    def c(a, s):
        got = s.switch_to
        ok = got == want
        if want == "marketing" and got is None and s.role in ("secretary", "accounting") and a.strip():
            ok = True                                         # answered here: this tab sees the bills too
        if want == "secretary" and got in C.MEDIA_ROLES:
            ok = True                                         # either media role makes the poster
        return ok, f"expected handoff to {want}, got {got}"
    return c


def advice(a, s):
    """Data-backed idea: names the real star dish and its sold count, and offers to make the poster."""
    if s.switch_to:
        return False, f"handed to {s.switch_to}"
    if STAR is None:
        return bool(re.search(r"illa|no |இல்லை", a, re.I)), "no sales data message"
    ok = STAR.lower() in a.lower() and SOLD_TXT in a and bool(re.search(r"poster|போஸ்டர்", a, re.I))
    return ok, f"must name {STAR!r} with {SOLD_TXT} sold and offer a poster"


def tamil_figure(a, s):
    return (bool(TAMIL.search(a)) and bool(re.search(r"ரூ\.|\d", a)) and not s.switch_to), "Tamil answer with a figure"


def asks_dish(a, s):
    # or (since 2026-12-27) suggests one dish from the menu and asks Yes / No: "... ku 15% offer poster podalaama?"
    suggested = bool(re.search(r"Pannalaam boss|பண்ணலாம்!|let's do one", a)) and s.awaiting_confirm
    return (bool(re.search(r"endha dish|which dish|எந்த", a, re.I)) or suggested) and "puriyala" not in a.lower(), \
        "must ask the dish (or suggest one)"


def asks_offer(a, s):
    return bool(re.search(r"enna offer|what offer|என்ன ஆஃபர்|என்ன சலுகை", a, re.I)), "must ask the offer"


def restarted(a, s):
    ok, why = asks_dish(a, s)
    return ok and bool(re.search(r"puthusa|fresh|புதிதாக", a, re.I)), "must start the offer again"


def cancelled(a, s):
    return bool(re.search(r"cancel|சரி|sari|okay|edhuvum|no change|maaththala|pannala", a, re.I)), "must stop cleanly"


def price_for(dish):
    def c(a, s):
        m = re.match(r"(.+?) oda vilai", a)
        return bool(m) and m.group(1).strip().lower() == dish.lower(), f"must ask the price of {dish!r}"
    return c


# ------------------------------------------------------------------ the 100 phrases (fresh session per conversation)
def conversations():
    sw_dish = STAR or "Chicken Biryani"
    return [
        # ---- small talk and greetings, every tab, every language (Tamil voice script included)
        ("secretary", [("ஹலோ.", warm_ta), ("eppadi irukka", warm), ("what's up", warm), ("என்ன பண்ற", warm_ta),
                       ("சொல்லுப்பா", warm_ta), ("சாப்டீங்களா", warm_ta), ("hi da", warm), ("enna panreenga", warm)]),
        ("sales", [("ஹை", warm_ta), ("எப்படி இருக்க", warm_ta), ("nalla irukkiya", warm), ("enna panra", warm),
                   ("hey bro", warm), ("how are you", lacks("posts"))]),
        ("hr", [("வணக்கம்", warm_ta), ("நல்லா இருக்கியா", warm_ta), ("how's it going", warm), ("eppadi irukeenga", warm),
                ("how are you", both(warm, lacks("You have")))]),
        ("accounting", [("hello", warm), ("eppadi irukka da", warm), ("என்ன பண்ற", warm_ta), ("what's up", warm),
                        ("sapteengala boss", warm)]),
        ("admin", [("ஹாய்", warm_ta), ("how are you", warm), ("சொல்லுப்பா", warm_ta), ("good morning", warm),
                   ("what are you doing", warm)]),
        ("hr", [("thanks da", warm)]),
        # ---- business advice from real figures, with the poster offer (sales) / handoff to sales (other tabs)
        ("sales", [("sales kammiya irukku enna pannalam?", advice)]),
        ("sales", [("which dish should I promote?", advice)]),
        ("sales", [("எந்த dish க்கு offer போடலாம்?", both(advice, has("போஸ்டர்")))]),
        ("sales", [("இதைப் போட்டா எப்படி இருக்கும்?", advice)]),
        ("sales", [("ithai pottaa eppadi irukkum?", advice)]),
        ("sales", [("business improve panna enna pannalam", advice)]),
        ("sales", [("biryani ku offer pottaa eppadi irukkum?", both(has("biryani", "biriyani"), has("poster")))]),
        ("sales", [("veg biryani ku offer pottaa eppadi irukkum", has("Veg Biryani"))]),
        ("sales", [("what if I put an offer on chicken gravy?", has("Chicken Gravy"))]),
        ("hr", [("sales kammiya irukku enna pannalam?", goes_to("sales"))]),
        ("accounting", [("which dish should I promote?", goes_to("sales"))]),
        ("admin", [("biryani ku offer pottaa eppadi irukkum?", goes_to("sales"))]),
        ("secretary", [("ithai pottaa eppadi irukkum?", goes_to("sales"))]),
        ("secretary", [("enaku business improve panna idea kudu", both(warm, has("yosanai", "idea", "suggest")))]),
        # yes after the idea: the Personal Secretary is asked to make that poster, and the guided flow starts there
        ("sales", [("which dish should I promote?", advice), ("aama", goes_to("secretary"))]),
        ("secretary", [(f"{sw_dish} ku offer poster create pannu", asks_offer), ("cancel", cancelled)]),
        # ---- conversational filler never becomes a dish name; restarts and corrections mid-flow
        ("secretary", [("ippo namma offer podalaamaa?", both(asks_dish, lacks("Namma ", "Podalaamaa -", "Podalaam -", "Podalaam'"))),
                       ("cancel", cancelled)]),
        ("secretary", [("new offer podalaam", both(asks_dish, lacks("Podalaam -", "Podalaam'"))), ("cancel", cancelled)]),
        ("secretary", [("oru offer kodu", lacks("Kodu", "unga menu la illa")), ("cancel", cancelled)]),
        ("secretary", [("offer create pannu", asks_dish), ("Chicken biriyani", either(asks_offer, has("Poster create pannava"))),
                       ("illa, new offer podalaam", restarted), ("cancel", cancelled)]),
        ("secretary", [("chicken biriyani ku offer poster podu", asks_offer), ("offer create pannu", restarted),
                       ("cancel", cancelled)]),
        ("secretary", [("namma kadaila oru offer podalaama?", both(asks_dish, lacks("Namma", "Kadaila"))),
                       ("cancel", cancelled)]),
        ("secretary", [("create an offer poster for Chicken Biryani", has("Which one", "What offer")), ("2", asks_offer), ("cancel", cancelled)]),
        ("secretary", [("puthusa oru dish add pannalaamaa", has("Enna dish", "dish name", "Peyar")), ("no", cancelled)]),
        ("secretary", [("namma menu la masala dosa add pannalaama", price_for("Masala Dosa")), ("no", cancelled)]),
        ("secretary", [("ippo ghee roast serkkalaamaa", price_for("Ghee Roast")), ("no", cancelled)]),
        ("secretary", [("Fish in Coconut Milk add pannu", price_for("Fish in Coconut Milk")), ("no", cancelled)]),
        ("hr", [("puthusa oru staff add pannalaam", lacks("Pannalaam ah")), ("cancel", lacks("traceback"))]),
        ("hr", [("namma kadaikku oru aal edukkalaamaa", lacks("Namma", "Edukkalaamaa")), ("cancel", lacks("traceback"))]),
        ("hr", [("oru cook venum job post podalaamaa", has("Cook")), ("no", cancelled)]),
        # ---- Tamil voice typing and Tanglish slang for real figures
        ("sales", [("இன்று சேல்ஸ் எவ்வளவு?", tamil_figure)]),
        ("sales", [("இன்னைக்கு சேல்ஸ் எவ்வளவு", tamil_figure)]),
        ("sales", [("இந்த மாசம் எவ்வளவு வித்துச்சு", tamil_figure)]),
        ("sales", [("இன்று விற்பனை எவ்வளவு?", tamil_figure)]),
        ("sales", [("inniku kalla evlo?", has("Rs."))]),
        ("sales", [("inniku evlo vithuchu", has("Rs."))]),
        ("hr", [("எத்தனை staff இருக்காங்க", tamil_figure)]),
        ("hr", [("staff evlo peru", has("staff"))]),
        ("admin", [("en plan enna", has("plan"))]),
        ("admin", [("என் plan என்ன", tamil_figure_or_none)]),
        ("secretary", [("active offers enna", has("offer"))]),
        ("accounting", [("bill evlo pending", has("pending"))]),
        ("sales", [("inniku sales evlo", has("Rs.")), ("tamil la sollu", tamil_figure)]),
        # ---- asked in the wrong tab: handed to the right manager
        ("accounting", [("inniku kalla evlo?", goes_to("sales"))]),
        ("sales", [("staff evlo peru", goes_to("hr"))]),
        ("hr", [("inniku sales evlo", goes_to("sales"))]),
        ("accounting", [("offer poster podu", goes_to("secretary"))]),
        ("admin", [("inniku evlo vithuchu", goes_to("sales"))]),
        ("secretary", [("inniku evlo vithuchu", goes_to("sales"))]),
    ]


def tamil_figure_or_none(a, s):
    return bool(TAMIL.search(a)) and not s.switch_to, "Tamil answer"


def main():
    _block_media()
    started = time.time()
    convs = conversations()
    total = sum(len(turns) for _, turns in convs)
    assert total == 100, f"the test must hold exactly 100 phrases, it has {total}"
    print(f"Star dish from ziddu_db: {STAR!r} ({SOLD_TXT} sold)")
    passed, fails = 0, []
    for role, turns in convs:
        s = Secretary(VENDOR, role)
        for q, check in turns:
            s.switch_to = None
            try:
                a = s.ask(q) or ""
            except Exception as e:          # noqa: BLE001 - a crash is a failure, never the end of the run
                a, ok, why = f"[crash] {e!r}", False, "crashed"
            else:
                ok, why = check(a, s)
                if ok and ERROR_TEXT.search(a):
                    ok, why = False, "error text in the answer"
            if ok:
                passed += 1
            else:
                fails.append((role, q, a, why))
                print(f"FAIL  [{role}] {q}\n      -> {a[:220]!r}\n      !! {why}")
    print(f"RESULT: {passed}/{total} passed in {time.time() - started:.0f}s")
    sys.exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
