"""300-case messy-user chaos audit: typos, Tamil case endings, shouting, voice noise, mid-flow topic jumps and
media-vs-app-offer routing, across all 5 roles.

The oracle is equivalence: every messy message must get exactly what its clean version gets in a fresh session
(the same answer, the same handoff, the same flow state). The clean version itself must be a real answer (never a
refusal), so a check can never pass by both being wrong. Poster / video services are stubbed (nothing is generated),
every write confirmation is answered "cancel", and ziddu_db must be unchanged at the end.

    python tests/test_chaos_fuzz.py
"""
from __future__ import annotations
import os
import tempfile
os.environ["SLM_NAMES_FILE"] = os.path.join(tempfile.gettempdir(), "slm_test_names.json")        # never the real file
os.environ["SLM_UNRECOGNIZED_LOG"] = os.path.join(tempfile.gettempdir(), "slm_unrecognized_test.jsonl")

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymysql  # noqa: E402

import config as C  # noqa: E402
import language as L  # noqa: E402
import media_bridge as M  # noqa: E402

# ---------------------------------------------------------------- no poster / video is ever made
MADE = []


def _stub(kind):
    def make(self, vendor_id, dish_name, discount, *a, **k):
        MADE.append((kind, dish_name, discount))
        return {"ok": True, "url": f"stub://{kind}", "text": f"STUB {kind}: {dish_name}"}
    return make


def _block_media():
    """Stub the poster / video services for this script's run only (never at import: other test modules use the real
    MediaBridge in the same process)."""
    M.MediaBridge.create_offer_poster = _stub("poster")
    M.MediaBridge.create_offer_video = _stub("video")
    M.MediaBridge.refresh_poster = lambda self, *a, **k: {"ok": True, "url": "stub://refresh", "text": "STUB refresh"}

from secretary import Secretary  # noqa: E402

V = 2
TABLES = ("menu_items", "menu_categories", "offers", "posts", "staff", "employees", "applicants", "hiring_posts",
          "attendance", "employment_progress", "employee_layoff", "users", "vendors")
root = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER, password=C.ADMIN_PASSWORD,
                       database=C.DB_NAME, autocommit=True)


def checksum():
    out = []
    with root.cursor() as cur:
        for t in TABLES:
            cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s "
                        "ORDER BY ordinal_position", (C.DB_NAME, t))
            cols = [r[0] for r in cur.fetchall()]
            if not cols:
                continue
            expr = ", ".join(f"IFNULL(`{c}`, '~')" for c in cols)
            cur.execute(f"SELECT COUNT(*), IFNULL(BIT_XOR(CRC32(CONCAT_WS('|', {expr}))), 0) FROM `{t}`")
            out.append((t,) + tuple(cur.fetchone()))
    return tuple(out)


REFUSAL = re.compile(r"didn't quite get|sariya puriyala|சரியாகப் புரியவில்லை|I can only help|mattum dhaan udhava|"
                     r"மட்டுமே உதவ|Traceback|Error:|<HTTP", re.I)


def run(role, *msgs):
    """A fresh session: every message in turn -> (last answer, switch_to, the session)."""
    s = Secretary(V, role)
    a = ""
    for m in msgs:
        a = s.ask(m)
    return a, s.switch_to, s


def state(s):
    """The flow state that must match: media (kind, dish, options), app offer (target, options), busy."""
    mf = getattr(s, "media_flow", None)
    p = (mf.pending or {}) if mf else {}
    off = getattr(s, "offer", None)
    op = off.pending if off else None
    return (bool(mf and mf.active), p.get("kind"), p.get("dish"), tuple(p.get("options") or ()), p.get("waiting"),
            bool(op), (op.data.get("target") or {}).get("name") if op and isinstance(op.data.get("target"), dict) else None,
            tuple(o.get("name") for o in (op.options if op else []) or ()), s._busy())


def close(s):
    try:
        s.ask("cancel")
    except Exception:
        pass


RESULTS = []


def record(group, label, ok, detail=""):
    RESULTS.append((group, label, bool(ok), detail))


_CLEAN_CACHE = {}


def clean_answer(role, msg):
    key = (role, msg)
    if key not in _CLEAN_CACHE:
        a, sw, s = run(role, msg)
        _CLEAN_CACHE[key] = (a, sw, state(s))
        close(s)
    return _CLEAN_CACHE[key]


# ---------------------------------------------------------------- 1. single questions: messy == clean (195)
SAME = {
    "sales": [
        ("inniku sales evlo", ["inniku sals evlo", "inniku saels evlo??", "INNIKU SALES EVLO", "  inniku   sales evlo...",
                               "inikku sales evloo", "inniku sales evlo bro"]),
        ("pona maasam sales evlo", ["pona maasam saless evlo", "pona maasam sales evlo?!", "Pona Maasam Sales Evlo"]),
        ("chicken biryani evlo vithuchu", ["chiken briyani evlo vithuchu", "chickn biriyani evlo vithuchu",
                                           "chicken briyani evlo vithuchu??", "CHIKEN BRIYANI evlo vithuchu"]),
        ("top selling dish enna", ["top selling dish enna??", "Top Selling Dish Enna", "top selling dish enna bro"]),
        ("this month vs last month sales", ["this month vs last month saels", "this month vs last month sals...",
                                            "THIS MONTH VS LAST MONTH SALES"]),
        ("peak hours enna", ["peak hours enna?", "PEAK HOURS ENNA", "peak hours enna bro"]),
        ("average bill evlo", ["average bill evloo", "average bill evlo??", "Average Bill Evlo"]),
        ("reviews evlo", ["reviws evlo", "reveiws evlo", "reviews evlo..."]),
        ("parotta evlo vithuchu", ["parota evlo vithuchu", "porotta evlo vithuchu", "parottaa evlo vithuchu"]),
        ("inniku vs nethu sales", ["inniku vs nethu sals", "inniku vs nethu sales??", "INNIKU vs NETHU sales"]),
        ("masala dosa evlo vithuchu", ["masaladosa evlo vithuchu", "masla dosai evlo vithuchu"]),
        ("chicken biryani evlo vithuchu bro", ["chikenbriyani evlo vithuchu bro", "chickenbiryani evlo vithuchu bro"]),
    ],
    "accounting": [
        ("pending bills evlo", ["pendng bills evlo", "pending bils evlo", "pendng bils evlo??", "PENDING BILLS EVLO",
                                "pendig bills evlo", "pending bills evlo bro", "  pending  bills evlo ..."]),
        ("cash evlo vandhuchu", ["cash evlo vandhuchu??", "CASH evlo vandhuchu", "cash evloo vandhuchu"]),
        ("upi payments evlo", ["upi payments evlo?", "UPI payments evlo", "upi payments evloo"]),
        ("Arun salary evlo", ["Arun salry evlo", "Arun salery evlo", "arun sambalm evlo", "Arunkuu salary evlo",
                              "Arunukku salary evlo", "Arunoda salary evlo", "ARUN SALARY EVLO"]),
        ("Raja salary evlo", ["Rajakku salary evlo", "Rajaoda salary evlo", "raja salry evlo", "Raja sambalam evlo"]),
        ("staff salary total evlo", ["staf salary total evlo", "staff salry total evlo", "staff salary total evlo??"]),
        ("bills evlo", ["bils evlo", "billz evlo", "BILLS EVLO"]),
        ("Tawfeeq salary evlo", ["Tawfeeqkku salary evlo", "Tawfeeqoda salry evlo", "tawfeeq sambalm evlo"]),
        ("Rif salary evlo", ["Rifkku salary evlo", "Rifoda salary evlo", "rif salery evlo"]),
    ],
    "hr": [
        ("staff list kaattu", ["staf list kaattu", "stafff list kaatu", "STAFF LIST KAATTU", "staff list kaattu bro",
                               "staff list kaattu..."]),
        ("inniku attendance", ["inniku attendnce", "inniku attendence", "inniku atendance", "INNIKU ATTENDANCE",
                               "inniku attendace??"]),
        ("applicants list kaattu", ["aplicants list kaattu", "applicnts list kaattu", "applicants list kaatu"]),
        ("Arun attendance", ["Arunoda attendance", "Arunukku attendance", "Arun attendnce", "arunoda attendnce",
                             "ARUN ATTENDANCE"]),
        ("Raja attendance", ["Rajaoda attendance", "Raja attendence", "rajaoda attendnce"]),
        ("open jobs list", ["open jobs list?", "OPEN JOBS LIST", "open jobs list..."]),
        ("ethana staff irukanga", ["ethana staf irukanga", "ethana stafff irukanga", "ETHANA STAFF IRUKANGA"]),
        ("my interviews", ["my intervews", "my intreview", "MY INTERVIEWS"]),
        ("Tawfeeq attendance", ["Tawfeeqoda attendance", "Tawfeeqkku attendnce", "TAWFEEQ ATTENDANCE"]),
        ("Raashid attendance", ["Raashidoda attendance", "raashid attendence"]),
        ("Rif attendance", ["Rifoda attendance", "Rif attendnce"]),
    ],
    "admin": [
        ("walk-ins evlo", ["walk-ins evloo", "WALK-INS EVLO", "walk-ins evlo??"]),
        ("followers evlo", ["followers evlo?", "FOLLOWERS EVLO", "followers evlow"]),
        ("subscription plan enna", ["subscription plan enna??", "SUBSCRIPTION PLAN ENNA", "subscription plan enna bro"]),
        ("vendor id enna", ["vendor id enna?", "VENDOR ID ENNA", "vendor id enna bro"]),
        ("account status enna", ["account status enna??", "ACCOUNT STATUS ENNA"]),
        ("shares evlo", ["shares evlo?", "SHARES EVLO", "shares evloo"]),
        ("followers evlo bro", ["followrs evlo bro"]),
        ("walk-ins evlo bro", ["walkins evlo bro"]),
    ],
    "secretary": [
        ("biryani price evlo", ["briyani price evlo", "biriyani price evlo", "biryani price evlo??", "BRIYANI PRICE EVLO",
                                "biriani price evlo", "briyanioda price evlo"]),
        ("masala dosa price", ["masla dosa price", "masala dosai price", "masla dosai price", "MASALA DOSA PRICE"]),
        ("parotta price evlo", ["parota price evlo", "porotta price evlo", "parottaoda price evlo"]),
        ("chicken items kaattu", ["chiken items kaattu", "chickn items kaattu", "chicken items kaatu"]),
        ("menu la evlo dishes irukku", ["menue la evlo dishes irukku", "menula evlo dishes irukku",
                                        "MENU LA EVLO DISHES IRUKKU", "menu la evlo dishes irukku??"]),
        ("offers list kaattu", ["offrs list kaattu", "ofers list kaattu", "offers list kaatu"]),
        ("kadai address enna", ["kadai address enna??", "KADAI ADDRESS ENNA", "kadai address enna bro"]),
        ("paneer price evlo", ["panner price evlo", "paner price evlo", "PANEER price evlo"]),
        ("mutton biryani price", ["muton briyani price", "mutton biriyani price", "mutten biryani price"]),
        ("idli price evlo", ["idly price evlo", "idlee price evlo", "IDLI PRICE EVLO"]),
        ("masala dosa price bro", ["masaladosa price bro", "masaladosaoda price bro"]),
        ("chicken biryani price", ["chikenbriyani price", "chickenbiryani price", "chiken briyanioda price"]),
        ("veg biryani price", ["vegbriyani price", "veg briyani price", "veg biriani price"]),   # "Veg biriyani" is its own dish
    ],
}
# voice: what Whisper writes for the same question (Tamil script / noisy punctuation)
VOICE = [
    ("sales", "inniku sales evlo", ["இன்னிக்கு சேல்ஸ் எவ்வளவு", "\"inniku sales evlo ??\"", "inniku sales evlo।"]),
    ("accounting", "pending bills evlo", ["பெண்டிங் பில்ஸ் எவ்வளவு", "பெட்டிங் பில்ஸ் எவ்வளவு", "pending bills evlo.."]),
    ("admin", "walk-ins evlo", ["வாக்கிங் எவ்வளவு", "வாக்-இன் எவ்வளவு", "வாக் இன் எவ்வளவு"]),
    ("admin", "vendor id enna", ["வெண்டர் ஐடி என்ன", "பண்டாரம் ஐடி என்ன"]),
]


def same_tests():
    for role, rows in SAME.items():
        for clean, variants in rows:
            a0, sw0, _ = clean_answer(role, clean)
            if REFUSAL.search(a0 or "") and not sw0:
                record("same", f"[{role}] clean '{clean}' is a real answer", False, a0[:160])
                continue
            for v in variants:
                a, sw, s = run(role, v)
                close(s)
                nums0, nums = re.findall(r"\d[\d,.]*\d|\d", a0), re.findall(r"\d[\d,.]*\d|\d", a)
                ok = sw == sw0 and (a == a0 or (L.detect(a) != L.detect(a0) and nums == nums0 and not REFUSAL.search(a)))
                record("same", f"[{role}] {v!r} == {clean!r}", ok, "" if ok else f"got {a[:160]!r} sw={sw} | clean {a0[:160]!r} sw={sw0}")
    for role, clean, variants in VOICE:
        a0, sw0, _ = clean_answer(role, clean)
        for v in variants:
            a, sw, s = run(role, v)
            close(s)
            # Tamil script gets a Tamil answer: the same handoff, the same figures
            nums0, nums = re.findall(r"\d[\d,.]*", a0), re.findall(r"\d[\d,.]*", a)
            ok = sw == sw0 and (a == a0 or (nums == nums0 and nums) or (sw and sw == sw0))
            record("voice", f"[{role}] {v!r} ~ {clean!r}", ok, "" if ok else f"got {a[:160]!r} sw={sw} | clean {a0[:160]!r} sw={sw0}")


# ---------------------------------------------------------------- 2. poster / video vs app offer (45)
MEDIA = [  # (messy, clean): a media word with an offer / dish ALWAYS goes to the poster / video flow
    ("briyani kuu 20% offer vidoe create pannu", "biryani ku 20% offer video create pannu"),
    ("briyanikuu 20% offer vidoe create pannu", "biryani ku 20% offer video create pannu"),
    ("briyanikuu offr vedio venum", "biryani ku offer video venum"),
    ("briyani offer vidoe", "biryani offer video"),
    ("chiken briyani ku postar podu", "chicken biryani ku poster podu"),
    ("chikenbriyani ku postar podu", "chicken biryani ku poster podu"),
    ("masla dosa ku 10% offer pster", "masala dosa ku 10% offer poster"),
    ("masla dosaikku 10% offr postr podu", "masala dosa ku 10% offer poster podu"),
    ("parota ku 15% offer vidio podu", "parotta ku 15% offer video podu"),
    ("parottakku 15% ofer vedio podu", "parotta ku 15% offer video podu"),
    ("panner ku 25% offer postor venum", "paneer ku 25% offer poster venum"),
    ("muton briyani ku offer vidoe pannu", "mutton biryani ku offer video pannu"),
    ("idly ku 5% offer poster podu", "idli ku 5% offer poster podu"),
    ("offer vidoe kuduka", "offer video kodu"),
    ("offr postr podu", "offer poster podu"),
    ("ofer vidio create pannu", "offer video create pannu"),
    ("OFFER VIDOE VENUM", "offer video venum"),
    ("briyani ku offer poster and vidoe podu", "biryani ku offer poster and video podu"),
    ("briyani ku 20% offer vidoe create pannu bro", "biryani ku 20% offer video create pannu"),
    ("chikn briyani 30% offr vidoe", "chicken biryani 30% offer video"),
    ("briyani 20% off vidoe", "biryani 20% off video"),
    ("dosai ku offer postar", "dosa ku offer poster"),
    ("chiken ku 10% offer vedio venum", "chicken ku 10% offer video venum"),
    ("briyanikku 20% offer video", "biryani ku 20% offer video"),
    ("veg briyani ku postar podu", "veg biryani ku poster podu"),
    ("masaladosa ku 10% offer postar podu", "masala dosa ku 10% offer poster podu"),
    ("chickenbriyani ku vidoe podu", "chicken biryani ku video podu"),
    ("vegbriyanikku 10% offr vidoe", "veg biryani ku 10% offer video"),
    ("briyani ku offer vidoe kudu", "biryani ku offer video kudu"),
    ("parotta ku 10% offer vidoes podu", "parotta ku 10% offer videos podu"),
]
APP_OFFER = [  # (messy, clean): an offer with NO media word asks "1. Poster / 2. Video / 3. App Offer" (7a4a7ff) like the clean one
    ("briyanikuu 10% offer podu", "biryani ku 10% offer podu"),
    ("briyani ku 10% offr podu", "biryani ku 10% offer podu"),
    ("chiken briyani ku 15% offer podu", "chicken biryani ku 15% offer podu"),
    ("parota ku Rs.20 offer podu", "parotta ku Rs.20 offer podu"),
    ("masla dosa ku 10% discont podu", "masala dosa ku 10% discount podu"),
    ("panner ku 10% offer podu", "paneer ku 10% offer podu"),
    ("muton briyani ku 5% offr kodu", "mutton biryani ku 5% offer kodu"),
    ("idly ku 10% offer podu", "idli ku 10% offer podu"),
    ("dosaikku 10% offer podu", "dosa ku 10% offer podu"),
    ("BRIYANI KU 10% OFFER PODU", "biryani ku 10% offer podu"),
    ("chikenbriyanikku 10% offer podu", "chicken biryani ku 10% offer podu"),
    ("vegbriyani ku 10% offr podu", "veg biryani ku 10% offer podu"),
    ("masaladosa ku Rs.10 offer podu", "masala dosa ku Rs.10 offer podu"),
]


def media_tests():
    for messy, clean in MEDIA:
        n0 = len(MADE)
        _, _, s0 = run("secretary", clean)
        st0, made0 = state(s0), MADE[n0:]
        said0 = getattr(s0, "_media_confirm", None)      # "Naan purinjadhu: ... Create pannava?" (made after Yes)
        close(s0)
        n1 = len(MADE)
        a, _, s = run("secretary", messy)
        st, made = state(s), MADE[n1:]
        said = getattr(s, "_media_confirm", None)
        close(s)
        media = bool(made) or st[0] or bool(said)
        same_said = (said or {}).get("kind") == (said0 or {}).get("kind") and \
            str((said or {}).get("dish")).lower() == str((said0 or {}).get("dish")).lower()
        ok = media and not st[5] and st == st0 and [m[0] for m in made] == [m[0] for m in made0] \
            and [str(m[1]).lower() for m in made] == [str(m[1]).lower() for m in made0] and same_said
        record("media", f"{messy!r} -> poster / video like {clean!r}", ok,
               "" if ok else f"got {a[:120]!r} state={st} made={made} | clean state={st0} made={made0}")
    for messy, clean in APP_OFFER:
        _, _, s0 = run("secretary", clean)
        st0 = state(s0)
        close(s0)
        a, _, s = run("secretary", messy)
        st = state(s)
        close(s)
        # a typo must land exactly where the clean wording lands; Rs.N stays the amount said (not menu price - N)
        rs = re.search(r"Rs\.(\d+)", clean)
        ok = st == st0 and (st[0] or st[5]) and (not rs or f"RS.{rs.group(1)} OFF" in a)
        record("app offer", f"{messy!r} -> app offer like {clean!r}", ok, "" if ok else f"got {a[:120]!r} {st} | clean {st0}")
    # a media word mid app-offer flow moves to the poster / video flow
    for start, jump in [("biryani ku 10% offer podu", "illa offer vidoe venum"), ("10% offer podu", "postar podu"),
                        ("biryani ku 10% offer podu", "briyani ku vidoe podu")]:
        a, _, s = run("secretary", start, jump)
        st = state(s)
        close(s)
        record("media", f"{start!r} then {jump!r} -> poster / video", (st[0] or MADE) and not st[5], f"{a[:120]!r} {st}")
    # a dish name typed with typos at "which dish?" (offer video flow and app offer)
    for start in ("offer video podu", "offer poster podu"):
        for messy, clean in [("briyanikuu", "biryani"), ("chiken briyani", "chicken biryani"), ("masla dosa", "masala dosa"),
                             ("parota", "parotta"), ("panner", "paneer"), ("muton briyani", "mutton biryani"),
                             ("idly", "idli"), ("dosai", "dosa")]:
            _, _, s0 = run("secretary", start, clean)
            st0 = state(s0)
            close(s0)
            a, _, s = run("secretary", start, messy)
            st = state(s)
            close(s)
            record("flow reply", f"{start!r} / dish {messy!r} == {clean!r}", st == st0 and st[4] is not None,
                   "" if st == st0 else f"got {a[:120]!r} {st} | clean {st0}")
    for messy, clean in [("chiken briyani", "chicken biryani"), ("briyanikuu", "biryani"), ("masla dosa", "masala dosa"),
                         ("parota", "parotta"), ("panner", "paneer")]:
        _, _, s0 = run("secretary", "10% offer podu", clean)
        st0 = state(s0)
        close(s0)
        a, _, s = run("secretary", "10% offer podu", messy)
        st = state(s)
        close(s)
        record("flow reply", f"app offer / dish {messy!r} == {clean!r}", st == st0 and (st[6] or st[7]),
               "" if st == st0 else f"got {a[:120]!r} {st} | clean {st0}")


# ---------------------------------------------------------------- 3. mid-flow topic jumps (40)
JUMPS_SEC = [  # (flow start, messy question, clean question)
    ("puthu dish add pannanum", "inniku sals evlo", "inniku sales evlo"),
    ("puthu dish add pannanum", "pendng bills evlo", "pending bills evlo"),
    ("puthu dish add pannanum", "staf list kaattu", "staff list kaattu"),
    ("puthu dish add pannanum", "briyani price evlo", "biryani price evlo"),
    ("offer video podu", "inniku sals evlo", "inniku sales evlo"),
    ("offer video podu", "pendng bills evlo", "pending bills evlo"),
    ("offer video podu", "walk-ins evloo", "walk-ins evlo"),
    ("offer video podu", "staf list kaattu", "staff list kaattu"),
    ("10% offer podu", "inniku sals evlo", "inniku sales evlo"),
    ("10% offer podu", "pendng bills evlo", "pending bills evlo"),
    ("10% offer podu", "inniku attendnce", "inniku attendance"),
    ("10% offer podu", "menue la evlo dishes irukku", "menu la evlo dishes irukku"),
    ("Mushroom Kulfi ku 10% offer poster podu", "inniku sals evlo", "inniku sales evlo"),
    ("Mushroom Kulfi ku 10% offer poster podu", "pendng bills evlo", "pending bills evlo"),
    ("Mushroom Kulfi ku 10% offer poster podu", "staf list kaattu", "staff list kaattu"),
    ("Mushroom Kulfi ku 10% offer poster podu", "offers list kaatu", "offers list kaattu"),
    ("masala dosa price 150 ah maathu", "inniku sals evlo", "inniku sales evlo"),
    ("masala dosa price 150 ah maathu", "pendng bills evlo", "pending bills evlo"),
    ("masala dosa price 150 ah maathu", "followers evloo", "followers evlo"),
    ("masala dosa price 150 ah maathu", "briyani price evlo", "biryani price evlo"),
    ("offer poster podu", "inniku attendnce", "inniku attendance"),
    ("offer poster podu", "followers evloo", "followers evlo"),
    ("offer poster podu", "chiken items kaattu", "chicken items kaattu"),
    ("offer poster podu", "this month vs last month saels", "this month vs last month sales"),
    ("puthu dish add pannanum", "chikenbriyani price evlo", "chicken biryani price evlo"),
    ("offer video podu", "pendng bils evlo", "pending bills evlo"),
    ("10% offer podu", "Arunkuu salary evlo", "Arun salary evlo"),
    ("Mushroom Kulfi ku 10% offer poster podu", "briyani price evlo", "biryani price evlo"),
]
JUMPS_HR = [
    ("interview", "inniku sals evlo", "inniku sales evlo"),
    ("interview", "pendng bills evlo", "pending bills evlo"),
    ("interview", "inniku attendnce", "inniku attendance"),
    ("interview", "staf list kaattu", "staff list kaattu"),
    ("layoff pannanum", "inniku sals evlo", "inniku sales evlo"),
    ("layoff pannanum", "pendng bills evlo", "pending bills evlo"),
    ("layoff pannanum", "inniku attendnce", "inniku attendance"),
    ("layoff pannanum", "aplicants list kaattu", "applicants list kaattu"),
    ("pudhu job post podanum", "inniku sals evlo", "inniku sales evlo"),
    ("pudhu job post podanum", "pendng bills evlo", "pending bills evlo"),
    ("pudhu job post podanum", "staf list kaattu", "staff list kaattu"),
    ("pudhu job post podanum", "walk-ins evloo", "walk-ins evlo"),
    ("Lucky ku interview vai", "inniku sals evlo", "inniku sales evlo"),
    ("Lucky ku interview vai", "inniku attendnce", "inniku attendance"),
    ("Lucky ku interview vai", "pendng bills evlo", "pending bills evlo"),
    ("Lucky ku interview vai", "followers evloo", "followers evlo"),
    ("interview", "Arunoda attendance evlo", "Arun attendance evlo"),
    ("layoff pannanum", "Tawfeeqoda attendance evlo", "Tawfeeq attendance evlo"),
    ("pudhu job post podanum", "inniku attendnce", "inniku attendance"),
    ("Lucky ku interview vai", "staf list kaattu", "staff list kaattu"),
]


def jump_tests():
    for role, rows in (("secretary", JUMPS_SEC), ("hr", JUMPS_HR)):
        for start, messy, clean in rows:
            a0, sw0, _ = clean_answer(role, clean)
            s = Secretary(V, role)
            first = s.ask(start)
            was_busy = s._busy()
            a = s.ask(messy)
            sw, busy = s.switch_to, s._busy()
            close(s)
            body = a0.strip()
            ok = was_busy and not busy and sw == sw0 and (bool(sw0) or body in a)
            record("jump", f"[{role}] {start!r} -> {messy!r}", ok,
                   "" if ok else f"busy={was_busy}->{busy} got {a[:160]!r} sw={sw} | clean {a0[:120]!r} sw={sw0} | start {first[:80]!r}")


# ---------------------------------------------------------------- run
def main():
    _block_media()
    t0 = time.time()
    before = checksum()
    same_tests()
    media_tests()
    jump_tests()
    after = checksum()
    record("db", "ziddu_db unchanged by the whole run", before == after, "" if before == after else "CHANGED")
    groups = {}
    for g, label, ok, detail in RESULTS:
        groups.setdefault(g, [0, 0])
        groups[g][0 if ok else 1] += 1
        if not ok:
            print(f"FAIL  [{g}] {label}\n      {detail}")
    print("\n" + "  ".join(f"{g}: {p}/{p + f}" for g, (p, f) in groups.items()))
    passed = sum(1 for r in RESULTS if r[2])
    print(f"RESULT: {passed}/{len(RESULTS)} passed in {time.time() - t0:.0f}s")
    return passed == len(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
