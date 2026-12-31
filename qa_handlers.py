"""Answers that need a little Python on top of SQL (JSON in bills/offers, name matching,
comparisons). Every function gets a cursor on the vendor's scoped connection (temporary
tables that hold only that vendor's rows), the question text and the reply language
('en' | 'ta' | 'tanglish'). Each returns the answer text, or None to let other rules try.
"""
from __future__ import annotations

import difflib
import json
import re

EN, TA, TG = "en", "ta", "tanglish"


def _t(lang: str, en: str, ta: str, tg: str) -> str:
    return {EN: en, TA: ta, TG: tg}[lang]


def _money(v) -> str:
    v = float(v or 0)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def _rows(cur, sql, args=None):
    if args:
        cur.execute(sql, args)
    else:
        cur.execute(sql)          # no args: '%' in DATE_FORMAT must not be treated as a placeholder
    return cur.fetchall()


def _numbered(lines: list[str]) -> str:
    return "\n".join(f"{i}. {l}" for i, l in enumerate(lines, 1))


# ---------------------------------------------------------------- name matching
def _best_name(text: str, names: list[str], min_len: int = 3) -> str | None:
    """Longest name that appears in the text (exact words first, then close spelling)."""
    t = " " + re.sub(r"[^\w஀-௿]+", " ", text.lower()) + " "
    found = [n for n in names if n and len(n) >= min_len
             and (f" {n.lower().strip()} " in t or f" {re.sub(r'[^a-z0-9஀-௿]+', ' ', n.lower()).strip() or '?'} " in t)]
    if found:
        return max(found, key=len)
    words = [w for w in t.split() if w not in _NOT_DISH_WORDS]   # "price" must not match "Rice"
    for n in sorted(names, key=len, reverse=True):
        nl = n.lower().strip()
        if len(nl) < 4:
            continue
        # every word of the name close to some word of the text ("biriyani" ~ "biryani")
        if all(difflib.get_close_matches(p, words, n=1, cutoff=0.8) for p in nl.split()):
            return n
    return None


# ---------------------------------------------------------------- sales
def top_dishes(cur, text: str, lang: str, time_cond: str | None, label: str, limit: int = 5, least=False,
               ctx: dict | None = None) -> str:
    where = "payment_status IN ('paid', 'success')" + (f" AND {time_cond}" if time_cond else "")
    bills = _rows(cur, f"SELECT products FROM bills WHERE {where}")
    qty: dict[int, float] = {}
    for (products,) in bills:
        try:
            for p in json.loads(products or "[]"):
                qty[int(p.get("item_id"))] = qty.get(int(p.get("item_id")), 0) + float(p.get("quantity") or 0)
        except (ValueError, TypeError, AttributeError):
            continue
    if not qty:
        return _t(lang, f"{label}: no dishes sold yet.", f"{label}: இதுவரை உணவுகள் எதுவும் விற்கப்படவில்லை.",
                  f"{label}: innum dishes edhuvum vikkala.")
    names = {i: n for i, n in _rows(cur, "SELECT id, product_name FROM menu_items")}
    ranked = sorted(qty.items(), key=lambda kv: kv[1], reverse=not least)[:limit]
    if ctx is not None:   # for follow-ups ("athula biryani evlo vithadhu?")
        ctx["cols"], ctx["rows"] = ["product_name", "sold"], [
            (names.get(i, f"Item #{i}"), f"{q:g}") for i, q in sorted(qty.items(), key=lambda kv: kv[1], reverse=True)]
    lines = [f"{names.get(i, _t(lang, f'Item #{i} (not in your current menu)', f'பொருள் #{i} (தற்போதைய மெனுவில் இல்லை)', f'Item #{i} (ippo menu la illa)'))} - {q:g} " +
             _t(lang, "sold", "விற்பனை", "vithathu") for i, q in ranked]
    head = _t(lang, f"{label}: {'least' if least else 'top'} selling dishes (from {len(bills)} paid bills):",
              f"{label}: {'குறைவாக' if least else 'அதிகம்'} விற்ற உணவுகள் ({len(bills)} பில்களில் இருந்து):",
              f"{label}: {'kammiya' if least else 'adhigam'} vithadhu ({len(bills)} bills la irundhu):")
    return head + "\n" + _numbered(lines)


def online_orders(cur, lang: str, time_cond: str | None, label: str, extra: str = "") -> str:
    """Orders not taken at the counter (order_source <> 'counter', today that means QR orders)."""
    where = "payment_status IN ('paid', 'success') AND order_source <> 'counter'" + extra
    if time_cond:
        where += f" AND {time_cond}"
    (n, total), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {where}")
    if not n:
        return _t(lang, f"{label}: no online (QR) orders yet (0 orders, Rs.0).",
                  f"{label}: ஆன்லைன் (QR) ஆர்டர்கள் இல்லை (0 ஆர்டர்கள், ரூ.0).",
                  f"{label}: online (QR) orders edhuvum illa (0 orders, Rs.0).")
    return _t(lang, f"{label}: {n} online (QR) order{'s' if n != 1 else ''}, total Rs.{_money(total)}.",
              f"{label}: {n} ஆன்லைன் (QR) ஆர்டர்கள், மொத்தம் ரூ.{_money(total)}.",
              f"{label}: {n} online (QR) orders vandhurukku, motham Rs.{_money(total)}.")


_PAID = "payment_status IN ('paid', 'success')"


def _change_line(lang: str, new_label: str, new_n: int, new_s: float, old_label: str, old_n: int, old_s: float) -> str:
    """The difference between two periods: exact rupees, percentage up / down, and the bill counts."""
    diff, bills = new_s - old_s, new_n - old_n
    b = f"{bills:+d}"
    if not diff:
        return _t(lang, f"No difference: both Rs.{_money(new_s)} (bills {new_n} vs {old_n}).",
                  f"வித்தியாசம் இல்லை: இரண்டும் ரூ.{_money(new_s)} (பில்கள் {new_n} / {old_n}).",
                  f"Difference illa: rendum Rs.{_money(new_s)} (bills {new_n} vs {old_n}).")
    up = diff > 0
    if old_s:
        pct = f"{abs(diff) / old_s * 100:.1f}%"
        return _t(lang,
                  f"Difference: {new_label} is {'up' if up else 'down'} Rs.{_money(abs(diff))} ({pct} {'more' if up else 'less'}) "
                  f"than {old_label}; bills {new_n} vs {old_n} ({b}).",
                  f"வித்தியாசம்: {old_label}-ஐ விட {new_label} ரூ.{_money(abs(diff))} {'அதிகம்' if up else 'குறைவு'} "
                  f"({pct} {'உயர்வு' if up else 'சரிவு'}); பில்கள் {new_n} / {old_n} ({b}).",
                  f"Difference: {old_label} vida {new_label} Rs.{_money(abs(diff))} {'adhigam' if up else 'kammi'} "
                  f"({pct} {'up' if up else 'down'}); bills {new_n} vs {old_n} ({b}).")
    return _t(lang, f"Difference: {new_label} is up Rs.{_money(abs(diff))} ({old_label} had no sales); bills {new_n} vs {old_n} ({b}).",
              f"வித்தியாசம்: {new_label} ரூ.{_money(abs(diff))} அதிகம் ({old_label} விற்பனை இல்லை); பில்கள் {new_n} / {old_n} ({b}).",
              f"Difference: {new_label} Rs.{_money(abs(diff))} adhigam ({old_label} la sales illa); bills {new_n} vs {old_n} ({b}).")


def _latest_day(cur, cond: str):
    """The latest calendar day a period covers (works for a period without bills), to tell which one is newer."""
    try:
        (d,), = _rows(cur, "WITH RECURSIVE d(n) AS (SELECT 0 UNION ALL SELECT n + 1 FROM d WHERE n < 1500) "
                           "SELECT MAX(created_at) FROM (SELECT CURDATE() - INTERVAL n DAY + INTERVAL 12 HOUR AS created_at "
                           f"FROM d) x WHERE {cond}")
        return d
    except Exception:
        return None


def compare_periods(cur, lang: str, periods: list[tuple[str, str]]) -> str:
    """'october vs november sales', 'inniku vs nethu': both totals, then the newer period against the older one
    (exact rupee difference, percentage up / down, bill counts)."""
    out, vals = [], []
    for cond, label in periods:
        (n, total), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {_PAID} AND {cond}")
        vals.append((label, int(n or 0), float(total or 0), _latest_day(cur, cond)))
        out.append(_t(lang, f"{label}: {n} bills, Rs.{_money(total)}", f"{label}: {n} பில்கள், ரூ.{_money(total)}",
                      f"{label}: {n} bills, Rs.{_money(total)}"))
    a, b = vals
    if a[3] is not None and b[3] is not None and a[3] != b[3]:
        new, old = (a, b) if a[3] > b[3] else (b, a)
    else:
        new, old = b, a                                     # unknown order: the second compared with the first
    out.append(_change_line(lang, new[0], new[1], new[2], old[0], old[1], old[2]))
    return "\n".join(out)


def top_revenue(cur, lang: str, cond: str | None, label: str) -> str:
    """Dishes by money earned (not by quantity)."""
    amt: dict[int, float] = {}
    for (products,) in _rows(cur, f"SELECT products FROM bills WHERE {_PAID} AND {cond or '1=1'}"):
        try:
            for p in json.loads(products or "[]"):
                k = int(p.get("item_id") or 0)
                amt[k] = amt.get(k, 0) + float(p.get("total_price") or float(p.get("quantity") or 0) * float(p.get("price") or 0))
        except (ValueError, TypeError, AttributeError):
            continue
    if not amt:
        return _t(lang, f"{label}: no dishes sold yet.", f"{label}: விற்பனை இல்லை.", f"{label}: innum dishes edhuvum vikkala.")
    names = {i: n for i, n in _rows(cur, "SELECT id, product_name FROM menu_items")}
    top = sorted(amt.items(), key=lambda kv: -kv[1])[:5]
    return _t(lang, f"{label} - dishes that earned the most:", f"{label} - அதிக வருமானம் தந்த உணவுகள்:", f"{label} - adhigam kaasu kudutha dishes:") \
        + "\n" + _numbered([names.get(k, _t(lang, f"Item #{k} (not in your current menu)", f"பொருள் #{k} (தற்போதைய மெனுவில் இல்லை)",
                                            f"Item #{k} (ippo menu la illa)")) + f" - Rs.{_money(v)}" for k, v in top])


def bill_detail(cur, lang: str, bill: int) -> str:
    rows = _rows(cur, "SELECT products, total_price, payment_status, payment_method, order_source, created_at FROM bills WHERE id = %s", (bill,))
    if not rows:
        return _t(lang, f"Bill {bill} was not found in your shop.", f"பில் {bill} உங்கள் கடையில் இல்லை.", f"Bill {bill} unga kadai la illa.")
    products, total, status, method, source, at = rows[0]
    names = {i: n for i, n in _rows(cur, "SELECT id, product_name FROM menu_items")}
    lines = []
    try:
        for p in json.loads(products or "[]"):
            k = int(p.get("item_id") or 0)
            lines.append(f"{names.get(k, f'Item #{k}')} x {float(p.get('quantity') or 0):g}: Rs.{_money(p.get('total_price') or 0)}")
    except (ValueError, TypeError, AttributeError):
        lines = []
    head = f"Bill {bill} - Rs.{_money(total)} - {status}" + (f" ({method})" if method else "") + f" - {source} - {at:%d %b %Y %I:%M %p}"
    return head + ("\n" + _numbered(lines) if lines else "")


def cancelled_orders(cur, lang: str, cond: str | None) -> str:
    rows = _rows(cur, "SELECT payment_status, COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status NOT IN "
                      f"('paid', 'success', 'pending') AND {cond or '1=1'} GROUP BY payment_status")
    if not rows:
        return _t(lang, "No cancelled or refunded bills are recorded.", "ரத்து செய்யப்பட்ட பில்கள் பதிவில் இல்லை.",
                  "Cancel / refund aana bills edhuvum record la illa.")
    return _numbered([f"{st}: {n} bills, Rs.{_money(t)}" for st, n, t in rows])


def guest_count(cur, lang: str, cond: str | None, label: str) -> str:
    (n, have, guests), = _rows(cur, f"SELECT COUNT(*), COUNT(guests), COALESCE(SUM(guests), 0) FROM bills WHERE {_PAID} AND {cond or '1=1'}")
    if not have:
        return _t(lang, f"{label}: the number of guests is not recorded on the bills. There are {n} paid bills.",
                  f"{label}: பில்களில் விருந்தினர் எண்ணிக்கை பதிவாகவில்லை. {n} பில்கள் உள்ளன.",
                  f"{label}: bills la guest count record aagala. {n} paid bills irukku.")
    return _t(lang, f"{label}: {int(guests)} guests (recorded on {have} of {n} bills).", f"{label}: {int(guests)} விருந்தினர்கள் ({n} பில்களில் {have}).",
              f"{label}: {int(guests)} guests ({n} bills la {have} la record aagirukku).")


def peak_hours(cur, lang: str, cond: str | None, label: str) -> str:
    rows = _rows(cur, f"SELECT HOUR(created_at), COUNT(*), SUM(total_price) FROM bills WHERE {_PAID} AND {cond or '1=1'} "
                      "GROUP BY HOUR(created_at) ORDER BY 2 DESC, 3 DESC LIMIT 5")
    if not rows:
        return _t(lang, f"{label}: no sales yet.", f"{label}: விற்பனை இல்லை.", f"{label}: sales edhuvum illa.")

    def hr(h):
        return f"{(h % 12) or 12} {'AM' if h < 12 else 'PM'}"
    return _t(lang, f"{label} - busiest times:", f"{label} - அதிக ஆர்டர் வரும் நேரம்:", f"{label} - adhigam orders vandha neram:") + "\n" + _numbered(
        [f"{hr(int(h))} - {hr((int(h) + 1) % 24)}: {n} bills, Rs.{_money(s)}" for h, n, s in rows])


def day_average(cur, lang: str, cond: str | None, label: str) -> str:
    """Average per day that had sales (days without any bill are not counted, and it says so)."""
    (days, n, total), = _rows(cur, f"SELECT COUNT(DISTINCT DATE(created_at)), COUNT(*), COALESCE(SUM(total_price), 0) FROM bills "
                                   f"WHERE {_PAID} AND {cond or '1=1'}")
    if not days:
        return _t(lang, f"{label}: no sales yet.", f"{label}: விற்பனை இல்லை.", f"{label}: sales edhuvum illa.")
    a, b = _money(round(float(total) / days, 2)), f"{n / days:.1f}"
    return _t(lang, f"{label}: on average Rs.{a} and {b} bills per day (over the {days} days that had sales).",
              f"{label}: ஒரு நாளுக்கு சராசரி ரூ.{a}, {b} பில்கள் (விற்பனை நடந்த {days} நாட்கள்).",
              f"{label}: oru naalaiku average Rs.{a}, {b} bills (sales nadandha {days} naal vechu).")


def source_orders(cur, lang: str, cond: str | None, counter: bool, label: str) -> str:
    (n, total), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {_PAID} "
                             f"AND order_source {'=' if counter else '<>'} 'counter' AND {cond or '1=1'}")
    what = "counter" if counter else "QR"
    return _t(lang, f"{label}: {n} {what} orders, total Rs.{_money(total)}.", f"{label}: {n} {what} ஆர்டர்கள், மொத்தம் ரூ.{_money(total)}.",
              f"{label}: {n} {what} orders, motham Rs.{_money(total)}.")


_SOLD_NOISE = {"sold", "sell", "selling", "sale", "sales", "order", "orders", "ordered", "did", "have", "has", "been", "was", "were", "i",
               "we", "in", "on", "this", "last", "month", "week", "year", "yesterday", "nethu", "indha", "intha", "pona", "maasam", "masam",
               "vaaram", "varusam", "aachu", "aagirukku", "irukka", "namma", "unga", "enga", "motham", "total", "count", "quantity", "ah",
               "nu", "um", "bill", "bills", "naal", "days", "day", "came", "epdi", "eppadi", "do", "our", "from"}


def dish_sold(cur, text: str, lang: str, cond: str | None, label: str, ctx: dict | None = None) -> str | None:
    """'chicken gravy evlo vithurukku' -> quantity sold of that dish. None when no dish of the menu is named."""
    import intents
    import language as L
    typed = intents.strip_time(text.split("||")[0])
    if L.TAMIL_SCRIPT_RE.search(typed):
        typed = L.tamil_to_english(typed)
    words = [w for w in re.findall(r"[a-z0-9]+", typed.lower()) if w not in _NOT_DISH_WORDS and w not in _SOLD_NOISE
             and not re.match(r"(vith|vikk|poch|poyi|vandh|vanth)", w)]
    if not words or all(w.isdigit() for w in words):
        return None
    items = _rows(cur, "SELECT id, product_name, price FROM menu_items")

    def parts(n):
        return re.findall(r"[a-z0-9]+", (n or "").lower())
    hit = [i for i in items if all(w in parts(i[1]) or (len(w) > 3 and difflib.get_close_matches(w, parts(i[1]), n=1, cutoff=0.8)) for w in words)]
    hit = [i for i in hit if len(parts(i[1])) == len(words)] or hit
    if not hit:
        if len(words) <= 3 and re.search(r"\b(vithuruk\w*|vithuch\w*|vithath\w*|vithadh\w*|sold)\b", text.split("||")[0], re.I) \
                and not set(words) & {"nalla", "edhavathu", "ethavathu", "konjam", "innum", "ippo", "anything", "adhigam", "romba", "kammi"}:
            asked = " ".join(words)
            return _t(lang, f"There is no dish named '{asked}' in your menu.", f"உங்கள் மெனுவில் '{asked}' என்ற உணவு இல்லை.",
                      f"Unga menu la '{asked}' nu oru dish illa.")
        return None
    sold = {i[0]: [0.0, 0.0] for i in hit}
    for (products,) in _rows(cur, f"SELECT products FROM bills WHERE {_PAID} AND {cond or '1=1'}"):
        try:
            for p in json.loads(products or "[]"):
                k = int(p.get("item_id") or 0)
                if k in sold:
                    q = float(p.get("quantity") or 0)
                    sold[k][0] += q
                    sold[k][1] += float(p.get("total_price") or q * float(p.get("price") or 0))
        except (ValueError, TypeError, AttributeError):
            continue
    rows = sorted(((n, *sold[i]) for i, n, _ in hit), key=lambda r: -r[1])
    if ctx is not None:
        ctx["cols"], ctx["rows"] = ["product_name", "sold"], [(n, f"{q:g}") for n, q, _ in rows]

    def say(n, q, amt):
        return _t(lang, f"{n}: {q:g} sold, Rs.{_money(amt)}", f"{n}: {q:g} விற்பனை, ரூ.{_money(amt)}", f"{n}: {q:g} vithurukku, Rs.{_money(amt)}")
    if len(rows) == 1:
        return f"{label} - {say(*rows[0])}."
    total = _t(lang, "Total", "மொத்தம்", "Motham")
    return f"{label}:\n" + _numbered([say(*r) for r in rows]) + "\n" + say(total, sum(r[1] for r in rows), sum(r[2] for r in rows))


def compare_months(cur, lang: str, back: int = 0) -> str:
    """back=0: this month against last month. back=1: last month against the month before it
    ("pona maasathukkum adhukku mundhina maasathukkum evlo difference")."""
    start = lambda n: f"DATE_FORMAT(CURDATE() - INTERVAL {n} MONTH, '%Y-%m-01')"
    new_from, new_to, old_from = start(back), (start(back - 1) if back else None), start(back + 1)
    in_new = f"created_at >= {new_from}" + (f" AND created_at < {new_to}" if new_to else "")
    in_old = f"created_at >= {old_from} AND created_at < {new_from}"
    (tb, ts, lb, ls), = _rows(cur, (
        f"SELECT SUM({in_new}), COALESCE(SUM(CASE WHEN {in_new} THEN total_price END), 0), "
        f"SUM({in_old}), COALESCE(SUM(CASE WHEN {in_old} THEN total_price END), 0) "
        "FROM bills WHERE payment_status IN ('paid', 'success')"))
    tb, lb, ts, ls = int(tb or 0), int(lb or 0), float(ts or 0), float(ls or 0)
    if back:
        n_en, n_ta, n_tg = "Last month", "கடந்த மாதம்", "Pona maasam"
        o_en, o_ta, o_tg = "The month before", "அதற்கு முந்தைய மாதம்", "Adhukku mundhina maasam"
    else:
        n_en, n_ta, n_tg = "This month", "இந்த மாதம்", "Indha maasam"
        o_en, o_ta, o_tg = "Last month", "கடந்த மாதம்", "Pona maasam"
    return _t(lang, f"{n_en}: {tb} bills, Rs.{_money(ts)}\n{o_en}: {lb} bills, Rs.{_money(ls)}\n",
              f"{n_ta}: {tb} பில்கள், ரூ.{_money(ts)}\n{o_ta}: {lb} பில்கள், ரூ.{_money(ls)}\n",
              f"{n_tg}: {tb} bills, Rs.{_money(ts)}\n{o_tg}: {lb} bills, Rs.{_money(ls)}\n") + _change_line(
        lang, _t(lang, n_en.lower(), n_ta, n_tg.lower()), tb, ts, _t(lang, o_en.lower(), o_ta, o_tg.lower()), lb, ls)


# ---------------------------------------------------------------- menu
_NOT_DISH_WORDS = {"price", "prices", "vilai", "rate", "cost", "evlo", "evalo", "enna", "what", "how", "much", "is",
                   "the", "of", "a", "for", "sollu", "solunga", "tell", "me", "my", "en", "ennoda", "dish", "dishes",
                   "item", "items", "menu", "la", "ku", "oda", "irukku", "iruku", "and", "show", "kaattu", "give",
                   "today", "inniku", "food", "please", "pls", "hotel", "shop", "kadai", "vilaiyum", "per", "one",
                   "peru", "out", "stock", "how", "many", "much", "ethana", "enthana", "staff", "sollunga", "kudu",
                   "tha", "panni", "list", "all", "ella", "ellam", "eppo", "yaaru", "who", "irukkanga", "irukanga", "are", "there"}


def _active_offer_map(cur) -> tuple[dict[int, tuple[str, dict]], dict[int, tuple[str, dict]]]:
    """-> ({item_id: (offer_type, parsed_val)}, {cat_id: (offer_type, parsed_val)}) for currently live offers."""
    item_offers, cat_offers = {}, {}
    try:
        rows = _rows(cur, f"SELECT offer_type, offer_value, offer_target_type, offer_target_id FROM offers "
                          f"WHERE {OFFER_LIVE} ORDER BY id DESC")
    except Exception:
        return item_offers, cat_offers
    for otype, val, tt, tid in rows:
        if not tid or otype not in ("percentage", "fixed"):
            continue
        try:
            v = json.loads(val or "{}")
        except ValueError:
            v = {}
        if tt == "item" and int(tid) not in item_offers:
            item_offers[int(tid)] = (otype, v)
        elif tt == "category" and int(tid) not in cat_offers:
            cat_offers[int(tid)] = (otype, v)
    return item_offers, cat_offers


def _discounted_price(price: float, offer: tuple[str, dict] | None) -> float | None:
    if not offer or price is None:
        return None
    otype, v = offer
    p = float(price)
    if otype == "percentage":
        pct = float(v.get("percentage") or 0)
        new_p = round(p * (1.0 - pct / 100.0), 2)
    elif otype == "fixed":
        amt = float(v.get("amount") or 0)
        new_p = round(max(0.0, p - amt), 2)
    else:
        return None
    return new_p if 0 < new_p < p else None


def _fmt_menu_price(price: float, item_id: int | None, cat_id: int | None,
                    item_offers: dict, cat_offers: dict) -> str:
    off = item_offers.get(int(item_id or 0)) or cat_offers.get(int(cat_id or 0))
    new_p = _discounted_price(price, off)
    if new_p is not None:
        return f"~~Rs.{_money(price)}~~ -> Rs.{_money(new_p)} (Offer Active)"
    return f"Rs.{_money(price)}"


def apply_active_offers_to_rows(cur, cols: list[str], rows: list[tuple]) -> list[tuple]:
    """Enrich menu_items SQL result rows with strikethrough original + active offer price."""
    if "product_name" not in cols or "price" not in cols or not rows:
        return rows
    item_offers, cat_offers = _active_offer_map(cur)
    if not item_offers and not cat_offers:
        return rows
    meta = {str(n).strip().lower(): (int(i), int(c or 0))
            for i, n, c in _rows(cur, "SELECT id, product_name, menu_category_id FROM menu_items")}
    ni, pi = cols.index("product_name"), cols.index("price")
    out = []
    for r in rows:
        r_list = list(r)
        key = str(r_list[ni] or "").strip().lower()
        did, cid = meta.get(key, (0, 0))
        off = item_offers.get(did) or cat_offers.get(cid)
        try:
            p_val = float(str(r_list[pi]).replace(",", ""))
        except (ValueError, TypeError):
            p_val = None
        new_p = _discounted_price(p_val, off) if p_val is not None else None
        if new_p is not None:
            r_list[pi] = f"~~Rs.{_money(p_val)}~~ -> Rs.{_money(new_p)} (Offer Active)"
        out.append(tuple(r_list))
    return out


def dish_price(cur, text: str, lang: str, strict: bool = False, ctx: dict | None = None) -> str | None:
    """'biryani price enna' -> every dish whose name has 'biryani' (spelling-tolerant), with prices.
    strict: the question is clearly about a price (price / vilai word, no other topic), so an unknown dish
    gets a clear 'not found' instead of letting other rules guess."""
    items = _rows(cur, "SELECT product_name, price, is_available, id, menu_category_id FROM menu_items ORDER BY id")
    original = text.split("||")[0]
    import language as L
    if L.TAMIL_SCRIPT_RE.search(original):   # "மட்டன் பிரியாணி விலை" -> also "mutton biryani price"
        original += " " + L.tamil_to_english(original)
    name = _best_name(original, [i[0] for i in items])
    if name:
        rows = [i for i in items if i[0] == name]
    else:
        words = [w for w in re.findall(r"[a-z0-9]+", original.lower())
                 if (len(w) >= 3 or w.isdigit()) and w not in _NOT_DISH_WORDS]
        if not words:
            return None
        scored = []
        for it in items:
            parts = re.findall(r"[a-z0-9]+", (it[0] or "").lower())
            hits = sum(1 for w in words if (w in parts if w.isdigit()
                                            else difflib.get_close_matches(w, parts, n=1, cutoff=0.8)))
            if hits:
                scored.append((hits, it))
        if not scored or not any(not w.isdigit() for w in words):
            if strict:
                asked = " ".join(w for w in words if not w.isdigit()) or " ".join(words)
                return _t(lang, f"I could not find a dish named '{asked}' in your menu.",
                          f"உங்கள் மெனுவில் '{asked}' என்ற உணவு இல்லை.",
                          f"Unga menu la '{asked}' nu oru dish illa.")
            return None
        best = max(h for h, _ in scored)
        rows = [it for h, it in scored if h == best]
    if ctx is not None:   # for follow-ups ("athula costliest edhu?", "athu stock la irukka?")
        ctx["cols"], ctx["rows"] = ["product_name", "price", "is_available"], [
            (n, f"{float(p):g}", "1" if a else "0") for n, p, a, *_ in rows]
        ctx["dish"] = rows[0][0] if len(rows) == 1 else None
    item_offers, cat_offers = _active_offer_map(cur)
    lines = []
    for n, p, avail, did, cid in rows:
        stock = "" if avail else _t(lang, " (out of stock)", " (ஸ்டாக் இல்லை)", " (stock illa)")
        lines.append(f"{n}: {_fmt_menu_price(p, did, cid, item_offers, cat_offers)}{stock}")
    head = _t(lang, "Price:", "விலை:", "Vilai:") if len(lines) == 1 else \
        _t(lang, f"Prices ({len(lines)} dishes):", f"விலைகள் ({len(lines)} உணவுகள்):", f"Vilai ({len(lines)} dishes):")
    return head + "\n" + ("\n".join(lines) if len(lines) == 1 else _numbered(lines[:30]))


def avg_price(cur, text: str, lang: str) -> str:
    """Average dish price, for the whole menu or for the category that was named."""
    cats = _rows(cur, "SELECT id, category_name FROM menu_categories")
    name = _best_name(text.split("||")[0], [c[1] for c in cats])
    ids = ",".join(str(int(c[0])) for c in cats if c[1] == name)
    n, avg = _rows(cur, "SELECT COUNT(*), ROUND(AVG(price), 2) FROM menu_items"
                   + (f" WHERE menu_category_id IN ({ids})" if ids else ""))[0]
    if not n:
        return _t(lang, "There are no dishes to calculate this from.", "கணக்கிட உணவுகள் இல்லை.", "Dishes edhuvum illa.")
    w = f"{name} " if ids else ""
    return _t(lang, f"The average {w}dish price is Rs.{_money(avg)} ({n} dishes).",
              f"{w}உணவுகளின் சராசரி விலை ரூ.{_money(avg)} ({n} உணவுகள்).",
              f"{w}dishes oda average vilai Rs.{_money(avg)} ({n} dishes vechu).")


_HAVE_NOISE = _NOT_DISH_WORDS | {"irukka", "iruka", "irukkaa", "is", "there", "do", "we", "i", "have", "got", "available", "ah",
                                 "namma", "unga", "enga", "any", "ethavathu", "edhavathu", "in", "our", "on", "kitta", "nu", "um",
                                 "kidaikkuma", "ippo", "now", "still", "thaane", "thaan"}


def dish_description(cur, text: str, lang: str) -> str | None:
    items = _rows(cur, "SELECT product_name, description FROM menu_items ORDER BY id")
    name = _best_name(text.split("||")[0], [i[0] for i in items])
    if not name:
        return None
    desc = next((d for n, d in items if n == name and d and d.strip()), None)
    if desc:
        return f"{name}: {desc.strip()}"
    return _t(lang, f"{name} has no description yet.", f"{name} உணவுக்கு இன்னும் விளக்கம் இல்லை.", f"{name} ku innum description podala.")


_PRICE_NOISE = {"rs", "rupees", "rupee", "ruba", "kulla", "kullae", "ulla", "ulle", "within", "under", "below", "keela", "keezha",
                "kila", "mela", "melae", "meela", "above", "over", "more", "less", "than", "greater", "kammi", "kammiya",
                "adhigam", "athigam", "adhigama", "iruka", "irukura", "irukkura", "irukra", "ethu", "edhu", "which", "kku", "kum",
                "dishs", "foods", "saapadu", "sapadu", "products", "with", "find", "get", "to"}


def dish_exists(cur, text: str, lang: str, strict: bool, ctx: dict | None = None,
                price: tuple | None = None, every: bool = False) -> str | None:
    """'masala dosa irukka namma menu la' -> yes with price and stock, or a clear no. Every word must match."""
    import language as L
    original = text.split("||")[0]
    if L.TAMIL_SCRIPT_RE.search(original):
        original = L.tamil_to_english(original)
    words = [w for w in re.findall(r"[a-z0-9]+", original.lower()) if w not in _HAVE_NOISE]
    if price:
        words = [w for w in words if not w.isdigit() and w not in _PRICE_NOISE]
    if not words:
        return None
    items = _rows(cur, "SELECT product_name, price, is_available, id, menu_category_id FROM menu_items ORDER BY id")

    def fits(name):
        parts = re.findall(r"[a-z0-9]+", (name or "").lower())
        return all(w in parts or w + "s" in parts or (w.endswith("s") and w[:-1] in parts) or (len(w) > 3 and difflib.get_close_matches(w, parts, n=1, cutoff=0.8)) for w in words)
    rows = [i for i in items if fits(i[0])]
    rows = [i for i in rows if len(re.findall(r"[a-z0-9]+", i[0].lower())) == len(words)] or rows if not (every or price) else rows   # the exact dish first
    asked = " ".join(words)
    if price and not rows:                   # "starters la 100 rs kulla": the word is a category
        cats = _rows(cur, "SELECT id, category_name FROM menu_categories")
        cat = _best_name(original, [c[1] for c in cats])
        if cat:
            asked, ids = cat, ",".join(str(int(c[0])) for c in cats if c[1] == cat)
            rows = _rows(cur, f"SELECT product_name, price, is_available, id, menu_category_id FROM menu_items WHERE menu_category_id IN ({ids}) ORDER BY id")
            if not rows:
                return _t(lang, f"There are no dishes in the {cat} category.", f"{cat} வகையில் உணவுகள் இல்லை.",
                          f"{cat} category la dishes edhuvum illa.")
    if price and rows:                       # the price limit always applies as well
        op, limit = price
        rows = [i for i in rows if {"<": i[1] < limit, "<=": i[1] <= limit, ">": i[1] > limit}[op]]
        if not rows:
            return _t(lang, f"No '{asked}' dish in that price range.", f"அந்த விலையில் '{asked}' உணவு இல்லை.",
                      f"Antha vilai la '{asked}' dish edhuvum illa.")
    if not rows:
        return _t(lang, f"No, there is no dish named '{asked}' in your menu.", f"இல்லை, உங்கள் மெனுவில் '{asked}' என்ற உணவு இல்லை.",
                  f"Illa, unga menu la '{asked}' nu oru dish illa.") if strict else None
    if ctx is not None:
        ctx["cols"], ctx["rows"] = ["product_name", "price", "is_available"], [
            (n, f"{float(p):g}", "1" if a else "0") for n, p, a, *_ in rows]
        ctx["dish"] = rows[0][0] if len(rows) == 1 else None
    item_offers, cat_offers = _active_offer_map(cur)
    out = _t(lang, " (out of stock)", " (ஸ்டாக்கில் இல்லை)", " (stock la illa)")
    inn = _t(lang, " (in stock)", " (ஸ்டாக்கில் உள்ளது)", " (stock la irukku)") \
        if re.search(r"stock|available", original, re.I) else ""
    lines = [f"{n}: {_fmt_menu_price(p, did, cid, item_offers, cat_offers)}" + (inn if a else out) for n, p, a, did, cid in rows]
    yes = _t(lang, "Yes, it is in your menu", "ஆம், மெனுவில் உள்ளது", "Aama, menu la irukku")
    return f"{yes}: {lines[0]}" if len(rows) == 1 else f"{yes} ({len(rows)}):\n" + _numbered(lines)


def category_dishes(cur, text: str, lang: str, ctx: dict | None = None) -> str | None:
    cats = _rows(cur, "SELECT id, category_name FROM menu_categories")
    typed = re.sub(r"\b(categor\w*|catgor\w*|catego\w*|katagir\w*)\b", "category", text.split("||")[0], flags=re.I)    # "drinks catgories"
    name = _best_name(typed, [c[1] for c in cats]) or _best_name(text, [c[1] for c in cats])
    if not name:
        return None
    ids = [c[0] for c in cats if c[1] == name]
    rows = _rows(cur, "SELECT product_name, price, id, menu_category_id FROM menu_items WHERE menu_category_id IN (" +
                 ",".join(str(int(i)) for i in ids) + ") ORDER BY sort_order, id")
    if not rows:
        return _t(lang, f"There are no dishes in the {name} category.", f"{name} வகையில் உணவுகள் இல்லை.",
                  f"{name} category la dishes edhuvum illa.")
    if ctx is not None:
        ctx["cols"], ctx["rows"] = ["product_name", "price"], [(n, f"{float(p):g}") for n, p, *_ in rows]
    item_offers, cat_offers = _active_offer_map(cur)
    head = _t(lang, f"Dishes in {name} ({len(rows)}):", f"{name} வகை உணவுகள் ({len(rows)}):",
              f"{name} category dishes ({len(rows)}):")
    return head + "\n" + _numbered([f"{n} - {_fmt_menu_price(p, did, cid, item_offers, cat_offers)}" for n, p, did, cid in rows])


# ---------------------------------------------------------------- staff / HR
def _staff(cur):
    return _rows(cur, "SELECT s.id, COALESCE(e.name, s.role) AS name, s.role, s.staff_type, s.salary_type, "
                      "s.salary_amount FROM staff s LEFT JOIN employees e ON e.id = s.employee_id ORDER BY s.id")


_TA_CONS = dict(zip("கஙசஜஞடணதநனபமயரறலளழவஷஸஹஃ", ["k", "n", "s", "s", "n", "t", "n", "t", "n", "n", "p", "m", "", "r", "r", "l", "l", "l", "v", "s", "s", "", ""]))
_LA_CONS = {**{c: c for c in "klmnprstv"}, "g": "k", "q": "k", "c": "k", "j": "s", "z": "s", "x": "s", "d": "t", "b": "p", "f": "p", "w": "v"}


def _sound(word: str) -> str:
    """Consonant sounds only, the same for Tamil and English letters: 'ராஜா' = 'Raja' = 'rs'."""
    w = word.lower().replace("ch", "s").replace("sh", "s").replace("th", "t")
    out = "a" if w[:1] in "aeiouஅஆஇஈஉஊஎஏஐஒஓஔ" else ""
    for ch in w:
        c = _TA_CONS.get(ch, _LA_CONS.get(ch, ""))
        if c and out[-1:] != c:
            out += c
    return out


def _tamil_name(typed: str, names: list[str]) -> str | None:
    """A staff name written in Tamil letters. Only words that are not in the Tamil word list are tried."""
    import language as L
    if not L.TAMIL_SCRIPT_RE.search(typed):
        return None
    left = [w for w in L.tamil_to_english(typed).split() if L.TAMIL_SCRIPT_RE.search(w)]
    for w in left:
        w = re.sub(r"(வுக்கு|வுடைய|வின்|ுக்கு|க்கு|ுடைய|ோட|ஓட|கிட்ட|ின்|வை|ை)[?.!,]*$", "", w.strip("?.!,"))
        for n in names:
            s = _sound(n.split()[0])
            if len(s) >= 2 and _sound(w) == s:
                return n
    for w in left:
        w = re.sub(r"(வுக்கு|வுடைய|வின்|ுக்கு|க்கு|ுடைய|ோட|ஓட|கிட்ட|ின்|வை|ை)[?.!,]*$", "", w.strip("?.!,"))
        sw = _sound(w)
        best = max(names, key=lambda n: difflib.SequenceMatcher(None, sw, _sound(n.split()[0])).ratio(), default=None)
        if best and len(_sound(best.split()[0])) >= 2 and difflib.SequenceMatcher(None, sw, _sound(best.split()[0])).ratio() >= 0.8:
            return best
    return None


def staff_person(cur, text: str, lang: str, time_cond: str | None, label: str, ctx: dict | None = None,
                 show_salary: bool = True) -> str | None:
    staff = _staff(cur)
    name = _best_name(text.split("||")[0], [s[1] for s in staff if s[1]])   # only what the vendor typed
    name = name or _tamil_name(text.split("||")[0], [s[1] for s in staff if s[1] and s[1] != s[2]])
    if not name:
        return None
    if ctx is not None:
        ctx["person"] = name   # for follow-ups ("avaroda attendance?")
    people = [s for s in staff if s[1] == name]
    rm = re.search(r"\b(manager|cashier|cook|chef|waiter|cleaner|supervisor|helper|biryani\s*master|parotta\s*master|tea\s*master)\b", text, re.I)
    if rm and len(people) > 1:
        rword = re.sub(r"\s+", " ", rm.group(1).lower())
        rfiltered = [s for s in people if rword in (s[2] or "").lower()]
        if rfiltered:
            people = rfiltered
    is_history = bool(re.search(r"\bhistory\b|ஹிஸ்டரி|வரலாறு", text, re.I))
    wants_att = is_history or re.search(r"attendance|present|came|vandh|vanth|days|naal|leave|absent|வருகை|நாள்|விடுப்பு", text, re.I)
    out = []
    for sid, n, role, stype, saltype, amount in people:
        sal = f"Rs.{_money(amount)} {saltype or ''}".strip() if amount is not None else "-"
        li = {EN: 0, TA: 1, TG: 2}[lang]
        kind = STAFF_TYPE.get(stype, (stype,) * 3)[li]
        if is_history and not show_salary:
            cond = (time_cond or "a.attendance_date >= DATE_FORMAT(CURDATE(), '%Y-%m-01')").replace("%", "%%")
            (present, leave, _unpaid), = _rows(
                cur,
                f"SELECT COALESCE(SUM(a.is_leave = 0), 0), COALESCE(SUM(a.is_leave = 1), 0), "
                f"COALESCE(SUM(a.is_leave = 0 AND a.is_vendor_paid = 0), 0) "
                f"FROM attendance a WHERE a.staff_id = %s AND {cond}",
                (int(sid),),
            )
            out.append(_t(
                lang,
                f"{n} is your {role or 'staff'} ({kind}). This month: {int(present)} days present and {int(leave)} days leave.",
                f"{n} உங்க {role or 'ஸ்டாப்'} ({kind}). இந்த மாசம் {int(present)} நாள் வந்திருக்காரு, {int(leave)} நாள் லீவ் எடுத்திருக்காரு.",
                f"{n} unga {role or 'staff'} ({kind}). Indha maasam {int(present)} naal vandhirukkaaru, {int(leave)} naal leave eduthirukkaaru.",
            ))
            continue
        if show_salary:
            sal = (f"Rs.{_money(amount)} " + PAY.get(saltype, (saltype or "",) * 3)[li]).strip() \
                if amount is not None else _t(lang, "salary not set", "சம்பளம் குறிக்கவில்லை", "salary set pannala")
            line = _t(lang, f"{n} - {role or '-'} ({kind}), salary: {sal}",
                      f"{n} - {role or '-'} ({kind}), சம்பளம்: {sal}",
                      f"{n} - {role or '-'} ({kind}), salary: {sal}")
        else:        # HR tab: no salary (that is Accounting's data)
            line = f"{n} - {role or '-'} ({STAFF_TYPE.get(stype, (stype,) * 3)[{EN: 0, TA: 1, TG: 2}[lang]]})"
            wants_att = True if not re.search(r"role|velai|job|details?|விவர", text, re.I) else wants_att
        if wants_att:
            cond = (time_cond or "a.attendance_date >= DATE_FORMAT(CURDATE(), '%Y-%m-01')").replace("%", "%%")
            (present, leave, unpaid), = _rows(cur, f"SELECT COALESCE(SUM(a.is_leave = 0), 0), COALESCE(SUM(a.is_leave = 1), 0), "
                                                   f"COALESCE(SUM(a.is_leave = 0 AND a.is_vendor_paid = 0), 0) "
                                                   f"FROM attendance a WHERE a.staff_id = %s AND {cond}", (int(sid),))
            line += "\n   " + _t(lang, f"{label}: present {int(present)} days, leave {int(leave)} days",
                               f"{label}: வருகை {int(present)} நாட்கள், விடுப்பு {int(leave)} நாட்கள்",
                               f"{label}: vandhadhu {int(present)} naal, leave {int(leave)} naal")
            if show_salary:      # money owed is Accounting's data - not shown on the HR tab
                line += _t(lang, f", not yet paid {int(unpaid)} days", f", சம்பளம் கொடுக்காதது {int(unpaid)} நாட்கள்",
                           f", salary kudukkadhadhu {int(unpaid)} naal")
        out.append(line)
    note = checkin_note(cur, lang, f"a.staff_id IN ({','.join(str(int(p[0])) for p in people)}) AND "
                        + (time_cond or "a.attendance_date >= DATE_FORMAT(CURDATE(), '%Y-%m-01')")) if wants_att else ""
    if len(people) > 1:
        head = _t(lang, f"There are {len(people)} staff named {name}:", f"{name} என்ற பெயரில் {len(people)} ஊழியர்கள்:",
                  f"{name} nu {len(people)} staff irukkanga:")
        return head + "\n" + _numbered(out) + note
    return out[0] + note


PAY = {"daily": ("per day", "நாளுக்கு", "naal ku"), "weekly": ("per week", "வாரத்துக்கு", "vaaram ku"),
       "monthly": ("per month", "மாதத்துக்கு", "maasam ku")}
STAFF_TYPE = {"own_staff": ("Own staff", "சொந்த ஊழியர்", "Own staff"), "ziddu": ("Ziddu staff", "Ziddu ஊழியர்", "Ziddu staff")}


def staff_salary_list(cur, lang: str, ctx: dict | None = None) -> str:
    """'staff name sollu and evlo salary tharom' -> one readable line per person + totals per pay type."""
    staff = _staff(cur)
    if not staff:
        return _t(lang, "You have no staff.", "உங்களிடம் ஊழியர்கள் இல்லை.", "Unga kitta staff yaarum illa.")
    li = {EN: 0, TA: 1, TG: 2}[lang]
    lines = []
    for sid, n, role, stype, saltype, amount in staff:
        kind = STAFF_TYPE.get(stype, (stype,) * 3)[li]
        if amount is None:
            pay = _t(lang, "salary not set", "சம்பளம் குறிக்கவில்லை", "salary set pannala")
        else:
            pay = f"Rs.{_money(amount)} " + PAY.get(saltype, (saltype or "",) * 3)[li]
        lines.append(f"{n} - {role or '-'} ({kind}) - {pay}")
    if ctx is not None:   # follow-ups like "athula manager yaaru?"
        ctx["cols"] = ["name", "role", "staff_type", "salary_type", "salary_amount"]
        ctx["rows"] = [(n, role or "-", stype, saltype or "-", f"{float(a):g}" if a is not None else "-")
                       for _, n, role, stype, saltype, a in staff]
    head = _t(lang, f"Your staff and salaries ({len(staff)}):", f"உங்கள் ஊழியர்கள் மற்றும் சம்பளம் ({len(staff)}):",
              f"Unga staff um salary um ({len(staff)}):")
    return head + "\n" + _numbered(lines) + "\n\n" + salary_summary(cur, lang)


def staff_list(cur, lang: str, ctx: dict | None = None) -> str:
    """HR view: names, roles and staff type only. Salaries belong to the Accounting tab."""
    staff = _staff(cur)
    if not staff:
        return _t(lang, "You have no staff.", "உங்களிடம் ஊழியர்கள் இல்லை.", "Unga kitta staff yaarum illa.")
    li = {EN: 0, TA: 1, TG: 2}[lang]
    lines = [f"{n} - {role or '-'} ({STAFF_TYPE.get(stype, (stype,) * 3)[li]})" for _, n, role, stype, _, _ in staff]
    if ctx is not None:
        ctx["cols"] = ["name", "role", "staff_type"]
        ctx["rows"] = [(n, role or "-", stype) for _, n, role, stype, _, _ in staff]
    head = _t(lang, f"Your staff ({len(staff)}):", f"உங்கள் ஊழியர்கள் ({len(staff)}):", f"Unga staff ({len(staff)}):")
    return head + "\n" + _numbered(lines)


_NAME = "COALESCE(e.name, s.role) AS name, COALESCE(s.role, '-') AS role"
_FROM = "FROM staff s LEFT JOIN employees e ON e.id = s.employee_id"


def _days(lang, n):
    return _t(lang, f"{n} day" + ("" if n == 1 else "s"), f"{n} நாட்கள்", f"{n} naal")


def staff_by(cur, lang: str, role: str = "", kind: str = "", ctx: dict | None = None) -> str:
    """Staff of one role ("cook evlo per") or one type ("own staff yaaru")."""
    rows = [(n, r or "-", st) for _, n, r, st, _, _ in _staff(cur)
            if (not role or role in (r or "").lower()) and (not kind or st == kind)]
    what = role.title() if role else STAFF_TYPE[kind][{EN: 0, TA: 1, TG: 2}[lang]]
    if not rows:
        return _t(lang, f"You have no staff in '{what}'.", f"'{what}' பிரிவில் ஊழியர்கள் இல்லை.", f"'{what}' la staff yaarum illa.")
    if ctx is not None:
        ctx["cols"], ctx["rows"] = ["name", "role", "staff_type"], rows
    return f"{what} ({len(rows)}):\n" + _numbered([f"{n} - {r}" for n, r, _ in rows])


def checkin_note(cur, lang: str, cond: str) -> str:
    """The app stores a row per working day, often without a check-in time. Such a day counts as 'present' only because
    no leave was marked, so the vendor is told. '' when every day has a check-in."""
    (days, no_time), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(a.check_in IS NULL), 0) FROM attendance a WHERE a.is_leave = 0 AND {cond}")
    if not int(no_time):
        return ""
    return "\n\n" + _t(lang, f"Note: {int(no_time)} of these {int(days)} days have no check-in time. They are counted as present because no leave was marked.",
                       f"குறிப்பு: இந்த {int(days)} நாட்களில் {int(no_time)} நாட்களுக்கு check-in நேரம் இல்லை. விடுப்பு போடாததால் வந்ததாக எண்ணப்பட்டது.",
                       f"Note: indha {int(days)} naal la {int(no_time)} naal ku check-in time illa. Leave podaadhadhaala vandhadhu nu count panniruken.")


def attendance_rank(cur, lang: str, cond: str | None, leave: bool, least: bool, label: str, kind: str = "") -> str:
    """Who came / took leave most (or least), everyone in order."""
    flag = 1 if leave else 0
    rows = _rows(cur, f"SELECT {_NAME}, COALESCE(SUM(a.is_leave = {flag}), 0) AS d {_FROM} LEFT JOIN attendance a ON a.staff_id = s.id "
                      f"AND {cond or '1=1'} " + (f"WHERE s.staff_type = '{kind}' " if kind in STAFF_TYPE else "")
                      + f"GROUP BY s.id, e.name, s.role ORDER BY d {'ASC' if least else 'DESC'}, s.id")
    if not rows:
        return _t(lang, "You have no staff.", "உங்களிடம் ஊழியர்கள் இல்லை.", "Unga kitta staff yaarum illa.")
    if not any(int(r[2]) for r in rows):
        if leave:
            return _t(lang, f"{label}: nobody took leave.", f"{label}: யாரும் விடுப்பு எடுக்கவில்லை.", f"{label}: yaarum leave edukkala.")
        return _t(lang, f"{label}: no attendance recorded.", f"{label}: வருகை பதிவு இல்லை.", f"{label}: attendance edhuvum illa.")
    if leave and not least:
        rows = [r for r in rows if int(r[2])]
    head = _t(lang, "leave days" if leave else "days present", "விடுப்பு" if leave else "வருகை", "leave" if leave else "vandhadhu")
    return f"{label} - {head}:\n" + _numbered([f"{n} - {r}: {_days(lang, int(d))}" for n, r, d in rows]) \
        + ("" if leave else checkin_note(cur, lang, cond or "1=1"))


def never_came(cur, lang: str, cond: str, label: str) -> str:
    """'indha maasam yaaru varala': nobody at all in that period, plus the days of the others."""
    rows = _rows(cur, f"SELECT {_NAME}, COALESCE(SUM(a.is_leave = 0), 0) AS d {_FROM} LEFT JOIN attendance a ON a.staff_id = s.id "
                      f"AND {cond} GROUP BY s.id, e.name, s.role ORDER BY d, s.id")
    if not rows:
        return _t(lang, "You have no staff.", "உங்களிடம் ஊழியர்கள் இல்லை.", "Unga kitta staff yaarum illa.")
    none = [r for r in rows if not int(r[2])]
    if not _rows(cur, f"SELECT COUNT(*) FROM attendance a WHERE {cond}")[0][0]:      # nothing marked: nobody can be called absent
        return f"{label}: " + _t(lang, "no attendance is recorded for any of your staff, so I cannot say who was absent.",
                                 "எந்த ஊழியருக்கும் வருகை பதிவு இல்லை, அதனால் யார் வரவில்லை என்று சொல்ல முடியாது.",
                                 "endha staff kum attendance record illa, adhanaala yaaru varala nu solla mudiyala.")
    if none:
        return _t(lang, f"{label}, these staff did not come at all ({len(none)}):", f"{label}: ஒரு நாளும் வராதவர்கள் ({len(none)}):",
                  f"{label}: oru naal kooda varaadhavanga ({len(none)}):") + "\n" + _numbered([f"{n} - {r}" for n, r, _ in none])
    return _t(lang, f"{label}, everyone came at least one day. Days present, lowest first:",
              f"{label}: எல்லோரும் ஒரு நாளாவது வந்தார்கள். வந்த நாட்கள்:",
              f"{label}: ellarum oru naal aavadhu vandhurukkanga. Vandha naal (kammi mudhal):") + "\n" + _numbered(
        [f"{n} - {r}: {_days(lang, int(d))}" for n, r, d in rows]) + checkin_note(cur, lang, cond)


def late_staff(cur, lang: str, cond: str | None, label: str) -> str:
    """'Late' itself is not stored; the check-in times are shown when there are any."""
    rows = _rows(cur, f"SELECT COALESCE(e.name, s.role), a.attendance_date, a.check_in FROM attendance a JOIN staff s ON s.id = a.staff_id "
                      f"LEFT JOIN employees e ON e.id = s.employee_id WHERE a.check_in IS NOT NULL AND {cond or '1=1'} "
                      "ORDER BY a.attendance_date DESC, TIME(a.check_in) DESC LIMIT 30")
    if not rows:
        return _t(lang, f"{label}: no check-in times are recorded, so I cannot tell who was late.",
                  f"{label}: வருகை நேரம் பதிவாகவில்லை, அதனால் யார் தாமதம் என்று சொல்ல முடியாது.",
                  f"{label}: check-in time record aagala, adhanaala yaaru late nu solla mudiyadhu.")
    return _t(lang, "Late arrivals are not marked separately. Latest check-in times:", "தாமதம் தனியாகப் பதிவாகவில்லை. வருகை நேரங்கள்:",
              "Late nu thaniya record illa. Check-in times:") + "\n" + _numbered(
        [f"{n} - {d:%d %b %Y} - {c:%I:%M %p}" for n, d, c in rows])


def job_posts(cur, lang: str, role: str = "", shift: str = "", kind: str = "") -> str:
    """'waiter vacancy evlo', 'night shift job irukka': only the matching job posts."""
    rows = [r for r in _rows(cur, "SELECT job_role, vacancies, is_jobavailable, shift_timing, job_type, DATE(created_at) "
                                  "FROM hiring_posts ORDER BY is_jobavailable DESC, created_at DESC")
            if role in (r[0] or "").lower() and (not shift or r[3] == shift) and (not kind or r[4] == kind)]
    what = " ".join(x for x in (role.title(), f"{shift} shift" if shift else "", kind.replace("_", " ")) if x)
    if not rows:
        return _t(lang, f"There are no {what} job posts.", f"{what} வேலைப் பதிவுகள் இல்லை.", f"{what} job post edhuvum illa.")
    vac = sum(int(r[1] or 0) for r in rows if r[2])
    lines = [f"{r[0]} - " + (_t(lang, f"open, {r[1]} vacancies", f"திறந்துள்ளது, {r[1]} காலியிடம்", f"open, {r[1]} vacancy")
                             if r[2] else _t(lang, "closed", "மூடப்பட்டது", "closed")) + f" - {r[5]}" for r in rows]
    return _t(lang, f"{what}: {vac} open vacancies. Job posts ({len(rows)}):", f"{what}: {vac} காலியிடங்கள். வேலைப் பதிவுகள் ({len(rows)}):",
              f"{what}: ippo {vac} vacancy open. Job posts ({len(rows)}):") + "\n" + _numbered(lines)


def job_applicants(cur, text: str, lang: str, cond: str | None = None, ctx: dict | None = None) -> str | None:
    """'biryani master job ku evlo per apply pannanga' -> only that job role."""
    import language as L
    typed = text.split("||")[0]
    typed += " " + L.tamil_to_english(typed) if L.TAMIL_SCRIPT_RE.search(typed) else ""
    roles = [r[0] for r in _rows(cur, "SELECT DISTINCT job_role FROM hiring_posts")]
    role = _best_name(typed, roles)
    if not role:
        return None
    rows = _rows(cur, "SELECT COALESCE(e.name, '-'), h.job_role, a.selection_status, DATE(a.created_at) FROM applicants a "
                      "JOIN hiring_posts h ON h.id = a.hiring_post_id LEFT JOIN employees e ON e.id = a.employee_id "
                      "WHERE LOWER(TRIM(h.job_role)) = %s " + (f"AND {cond} ".replace("%", "%%") if cond else "")
                      + "ORDER BY a.created_at DESC", (role.strip().lower(),))
    if not rows:
        return _t(lang, f"Nobody has applied for {role} yet (0).", f"{role} வேலைக்கு யாரும் விண்ணப்பிக்கவில்லை (0).",
                  f"{role} job ku innum yaarum apply pannala (0).")
    if ctx is not None:
        ctx["cols"], ctx["rows"] = ["name", "job_role", "selection_status"], [(a, b, c) for a, b, c, _ in rows]
    return _t(lang, f"Applications for {role} ({len(rows)}):", f"{role} விண்ணப்பங்கள் ({len(rows)}):",
              f"{role} job ku vandha applications ({len(rows)}):") + "\n" + _numbered([f"{n} - {st} - {d}" for n, _, st, d in rows])


def joined(cur, text: str, lang: str, latest: bool, ctx: dict | None = None) -> str | None:
    """'Arun eppo join pannan' / 'latest ah join panna staff yaaru'."""
    rows = _rows(cur, "SELECT COALESCE(e.name, s.role), COALESCE(s.role, '-'), p.joining_date, DATE(s.created_at) "
                      f"{_FROM} LEFT JOIN applicants p ON p.id = s.applicant_id ORDER BY s.created_at DESC, s.id DESC")
    name = _best_name(text.split("||")[0], [r[0] for r in rows if r[0]])
    if name:
        rows = [r for r in rows if r[0] == name]
        if ctx is not None:
            ctx["person"] = name
    elif latest:
        rows = rows[:5]
    else:
        return None
    if not rows:
        return None
    lines = [f"{n} - {r}: " + (_t(lang, f"joined on {j}", f"சேர்ந்த தேதி {j}", f"join aana date {j}") if j else
                               _t(lang, f"added to your staff on {c}", f"ஊழியராகச் சேர்த்த தேதி {c}", f"staff ah add panna date {c}"))
             for n, r, j, c in rows]
    return lines[0] if len(lines) == 1 else _numbered(lines)


def _rate(lang, amount, saltype) -> str:
    if amount is None:
        return _t(lang, "salary not set", "சம்பளம் குறிக்கவில்லை", "salary set pannala")
    return f"Rs.{_money(amount)} " + PAY.get(saltype, (saltype or "",) * 3)[{EN: 0, TA: 1, TG: 2}[lang]]


def _named_staff(text: str, staff: list) -> str | None:
    typed = text.split("||")[0]
    names = [s[1] for s in staff if s[1] and s[1] != s[2]]
    return _best_name(typed, names) or _tamil_name(typed, names)


def salary_due(cur, text: str, lang: str, label: str, cond: str | None, days: bool, strong: bool, ctx: dict | None = None) -> str | None:
    """Unpaid days per person. The amount is worked out only for daily pay (rate x days); for monthly / weekly pay the
    deduction rule is not stored, so the rate is shown and no amount is invented."""
    staff = _staff(cur)
    name = _named_staff(text, staff)
    if not name and (days or not strong):
        return None                                        # the plain list of unpaid days / salaries answers this
    if name:
        staff = [s for s in staff if s[1] == name]
        if ctx is not None:
            ctx["person"] = name
    if not cond and not name:                            # all time: say what the list is, not just "Total"
        label = _t(lang, "Salary to pay", "சம்பளம் கொடுக்க வேண்டியவங்க", "Salary kudukka vendiyavanga")
    lines, total, other = [], 0.0, False
    for sid, n, role, stype, saltype, amount in staff:
        c = (cond or "1=1").replace("%", "%%")
        unpaid = int(_rows(cur, f"SELECT COUNT(*) FROM attendance a WHERE a.staff_id = %s AND a.is_leave = 0 AND a.is_vendor_paid = 0 AND {c}",
                           (int(sid),))[0][0])
        line = f"{n} - {role or '-'}: " + _t(lang, f"{unpaid} unpaid days", f"சம்பளம் கொடுக்காதது {unpaid} நாட்கள்", f"{unpaid} naal baaki")
        if saltype == "daily" and amount is not None:
            due = float(amount) * unpaid
            total += due
            line += f" x Rs.{_money(amount)} = Rs.{_money(due)}"
        else:
            other = other or unpaid > 0
            line += f" ({_rate(lang, amount, saltype)})"
        lines.append(line)
    if not lines:
        return _t(lang, "You have no staff.", "உங்களிடம் ஊழியர்கள் இல்லை.", "Unga kitta staff yaarum illa.")
    out = f"{label}:\n" + _numbered(lines) if len(lines) > 1 else f"{label} - {lines[0]}"
    if len(lines) > 1 and any(s[4] == "daily" for s in staff):
        out += "\n" + _t(lang, f"Daily-pay staff total: Rs.{_money(total)}", f"நாள் சம்பள ஊழியர்கள் மொத்தம்: ரூ.{_money(total)}",
                         f"Daily salary staff motham: Rs.{_money(total)}")
    if other:
        out += "\n" + _t(lang, "(For monthly / weekly pay only the days are recorded; the amount due is not stored.)",
                         "(மாத / வார சம்பளத்துக்கு நாட்கள் மட்டுமே பதிவாகிறது; கொடுக்க வேண்டிய தொகை பதிவில் இல்லை.)",
                         "(Maasa / vaara salary ku naal mattum dhaan record aagudhu; baaki amount record la illa.)")
    ids = ",".join(str(int(s[0])) for s in staff)
    return out + checkin_note(cur, lang, f"a.staff_id IN ({ids}) AND a.is_vendor_paid = 0 AND {cond or '1=1'}")


def salary_paid(cur, text: str, lang: str, label: str, cond: str | None, ctx: dict | None = None) -> str:
    """'pona maasam salary kuduthacha': the payments made through Ziddu in that period."""
    staff = _staff(cur)
    name = _named_staff(text, staff)
    ids = [int(s[0]) for s in staff if not name or s[1] == name]
    who = {int(s[0]): s[1] for s in staff}
    rows = _rows(cur, "SELECT p.staff_id, p.amount_paise / 100, p.period, DATE(COALESCE(p.paid_at + INTERVAL 330 MINUTE, p.created_at)) FROM vendor_payments p "
                      f"WHERE p.status = 'paid' AND p.purpose IN ('salary', 'attendance') AND {cond or '1=1'} "
                      + (f"AND p.staff_id IN ({','.join(map(str, ids)) or '0'}) " if name else "") + "ORDER BY 4 DESC LIMIT 50")
    of = f" ({name})" if name else ""
    if not rows:
        return _t(lang, f"{label}{of}: no salary payment is recorded. Payments made outside the app are not seen here.",
                  f"{label}{of}: சம்பளம் கொடுத்த பதிவு இல்லை. App-க்கு வெளியே கொடுத்தது இங்கே தெரியாது.",
                  f"{label}{of}: salary kudutha record illa. App ku veliya kuduthadhu inga theriyadhu.")
    total = sum(float(r[1]) for r in rows)
    return _t(lang, f"{label}{of}: paid Rs.{_money(total)}", f"{label}{of}: கொடுத்தது ரூ.{_money(total)}", f"{label}{of}: kuduthadhu Rs.{_money(total)}") \
        + "\n" + _numbered([f"{who.get(int(s or 0), '-')} - Rs.{_money(a)} - {p or '-'} - {d}" for s, a, p, d in rows])


def salary_filter(cur, text: str, lang: str, kind: str, role: str, rank: str, own: str, ctx: dict | None = None) -> str | None:
    """'cook salary evlo', 'daily salary staff yaaru', 'adhigam salary yaaru'."""
    staff = _staff(cur)
    if _named_staff(text, staff):
        return None                                        # "Raja salary": the person answers it
    rows = [s for s in staff if (not role or role in (s[2] or "").lower()) and (not kind or s[4] == kind) and (not own or s[3] == own)]
    if not rows:
        return _t(lang, "No staff match that.", "அப்படி ஊழியர்கள் இல்லை.", "Appadi staff yaarum illa.")
    if rank:      # daily / weekly pay is turned into a rough monthly figure for the ORDER only
        rough = {"daily": 30, "weekly": 4.3}
        rows = sorted((r for r in rows if r[5] is not None), key=lambda r: float(r[5]) * rough.get(r[4], 1), reverse=rank == "most")
    if ctx is not None:
        ctx["cols"] = ["name", "role", "staff_type", "salary_type", "salary_amount"]
        ctx["rows"] = [(n, r or "-", st, ty or "-", f"{float(a):g}" if a is not None else "-") for _, n, r, st, ty, a in rows]
    head = {"most": _t(lang, "Highest salary first", "அதிக சம்பளம் முதலில்", "Adhigam salary mudhal"),
            "least": _t(lang, "Lowest salary first", "குறைந்த சம்பளம் முதலில்", "Kammi salary mudhal"),
            "": _t(lang, "Salary", "சம்பளம்", "Salary")}[rank]
    return f"{head} ({len(rows)}):\n" + _numbered([f"{n} - {r or '-'} - {_rate(lang, a, ty)}" for _, n, r, _, ty, a in rows])


def method_total(cur, lang: str, method: str, cond: str | None, label: str) -> str:
    """Money received by one method; bills without a recorded method are mentioned, never silently left out."""
    where = f"payment_status IN ('paid', 'success') AND {cond or '1=1'}"
    (n, total), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {where} AND LOWER(payment_method) LIKE '%{method}%'")
    (k, rest), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {where} AND payment_method IS NULL")
    nm = {"cash": "Cash", "upi": "UPI", "card": "Card"}[method]
    out = _t(lang, f"{label}: {nm} - {n} bills, Rs.{_money(total)}.", f"{label}: {nm} - {n} பில்கள், ரூ.{_money(total)}.",
             f"{label}: {nm} la {n} bills, Rs.{_money(total)} vandhurukku.")
    if k:
        out += "\n" + _t(lang, f"({k} more paid bills, Rs.{_money(rest)}, have no payment method recorded.)",
                         f"(மேலும் {k} பில்களில், ரூ.{_money(rest)}, கட்டண முறை பதிவாகவில்லை.)",
                         f"(Innum {k} bills la, Rs.{_money(rest)}, cash ah UPI ah nu record aagala.)")
    return out


def paid_to_ziddu(cur, lang: str) -> str:
    (a,), = _rows(cur, "SELECT COALESCE(SUM(amount_paise), 0) / 100 FROM vendor_payments WHERE status = 'paid'")
    (b,), = _rows(cur, "SELECT COALESCE(SUM(amount_paise), 0) / 100 FROM vendor_subscription_payment_history WHERE status = 'paid'")
    (n,), = _rows(cur, "SELECT COUNT(*) FROM vendor_subscription_payment_history WHERE status = 'paid'")
    if not n:
        return _t(lang, f"No subscription payments to Ziddu are recorded: 0 payments, total paid Rs.0. (Staff payments through Ziddu: Rs.{_money(a)}.)",
                  f"Ziddu-க்கு சந்தா கட்டணம் எதுவும் பதிவில் இல்லை: 0 கட்டணங்கள், மொத்தம் ரூ.0. (Ziddu மூலம் ஊழியர்களுக்கு: ரூ.{_money(a)}.)",
                  f"Ziddu ku subscription payment edhuvum record la illa: 0 payments, motham Rs.0. (Ziddu moolama staff ku: Rs.{_money(a)}.)")
    return _t(lang, f"Paid through Ziddu so far - staff payments: Rs.{_money(a)}, subscription: Rs.{_money(b)}.",
              f"Ziddu மூலம் இதுவரை கொடுத்தது - ஊழியர்களுக்கு: ரூ.{_money(a)}, சந்தா: ரூ.{_money(b)}.",
              f"Ziddu moolama idhuvara kuduthadhu - staff ku: Rs.{_money(a)}, subscription ku: Rs.{_money(b)}.")


def bank_balance(lang: str) -> str:
    """No bank account is connected to Ziddu: say so (never another figure in its place)."""
    return _t(lang, "Your live bank balance is not connected to Ziddu, so I cannot see it. Please check your bank app. "
                    "From Ziddu I can tell you paid and pending bills, cash / UPI collections and salary dues.",
              "உங்கள் வங்கி இருப்பு Ziddu-வுடன் இணைக்கப்படவில்லை, அதனால் பார்க்க முடியாது. உங்கள் வங்கி app-ல் பாருங்கள். "
              "Ziddu-வில் இருந்து கட்டிய / நிலுவை பில்கள், ரொக்கம் / UPI வசூல், சம்பள பாக்கி சொல்ல முடியும்.",
              "Unga bank balance Ziddu oda connect aagala, adhanaala enakku theriyadhu. Unga bank app la paarunga. "
              "Ziddu la irundhu paid / pending bills, cash / UPI vasool, salary baaki solla mudiyum.")


def accounts_summary(cur, lang: str) -> str:
    """Paid bills, pending bills and payments to Ziddu (subscription), in a few lines."""
    (pn, ps), = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status IN ('paid', 'success')")
    (un, us), = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status = 'pending'")
    (sn, ss), = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(amount_paise), 0) / 100 FROM vendor_subscription_payment_history "
                           "WHERE status = 'paid'")
    sub = _t(lang, f"{sn} payments, Rs.{_money(ss)}" if sn else "no payments yet",
             f"{sn} கட்டணங்கள், ரூ.{_money(ss)}" if sn else "இன்னும் கட்டணம் இல்லை",
             f"{sn} payments, Rs.{_money(ss)}" if sn else "innum payment edhuvum illa")
    return _t(lang, f"Accounts summary:\n- Paid bills: {pn}, Rs.{_money(ps)}\n- Pending bills: {un}, Rs.{_money(us)}\n"
                    f"- Subscription paid to Ziddu: {sub}",
              f"கணக்கு சுருக்கம்:\n- கட்டிய பில்கள்: {pn}, ரூ.{_money(ps)}\n- நிலுவை பில்கள்: {un}, ரூ.{_money(us)}\n"
              f"- Ziddu சந்தா கட்டியது: {sub}",
              f"Accounts summary:\n- Paid bills: {pn}, Rs.{_money(ps)}\n- Pending bills: {un}, Rs.{_money(us)}\n"
              f"- Ziddu subscription ku kattinadhu: {sub}")


def profit_info(cur, lang: str, cond: str | None, label: str) -> str:
    """Net profit needs expenses, which Ziddu does not record: say so, and show what was collected."""
    where = "payment_status IN ('paid', 'success')" + (f" AND {cond}" if cond else "")
    (n, s), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {where}")
    return _t(lang, f"Net profit needs your expenses (rent, groceries, gas ...), and Ziddu does not record expenses, so I "
                    f"cannot work out profit. What I can show - {label}: {n} paid bills, Rs.{_money(s)} collected.",
              f"நிகர லாபம் கணக்கிட செலவுகள் (வாடகை, மளிகை, கேஸ் ...) தேவை; Ziddu செலவுகளைப் பதிவு செய்வதில்லை, அதனால் லாபம் "
              f"சொல்ல முடியாது. சொல்ல முடிந்தது - {label}: {n} கட்டிய பில்கள், ரூ.{_money(s)} வசூல்.",
              f"Net laabam kanakka selavu (vaadagai, maligai, gas ...) venum, aana Ziddu selavu record pannala, adhanaala "
              f"laabam solla mudiyadhu. Solla mudinjadhu - {label}: {n} paid bills, Rs.{_money(s)} vasool.")


def account_status(cur, lang: str) -> str:
    """'account status' / 'status enna': verification + the subscription plan."""
    rows = _rows(cur, "SELECT status FROM vendors LIMIT 1")
    st = (rows[0][0] if rows else None) or "-"
    verified = str(st).lower() == "verified"
    head = _t(lang, f"Account status: {'verified' if verified else st}.",
              f"கணக்கு நிலை: {'சரிபார்க்கப்பட்டது' if verified else st}.",
              f"Account status: {'verified aagiduchu' if verified else st}.")
    return head + "\n" + _t(lang, "Plan: ", "திட்டம்: ", "Plan: ") + my_plan(cur, lang)


def profile_status(lang: str, profile: dict | None) -> str:
    """What is set / missing in the shop profile (values themselves are not shown: no logo or e-mail data here)."""
    p = profile or {}
    addr = p.get("address")
    try:
        addr = (json.loads(addr) or {}).get("text") if isinstance(addr, str) and addr.strip().startswith("{") else addr
    except ValueError:
        pass
    fields = [("Shop name", "கடை பெயர்", "Kadai peyar", bool((p.get("business_name") or "").strip())),
              ("E-mail", "மின்னஞ்சல்", "E-mail", bool((p.get("email") or "").strip())),
              ("Logo", "லோகோ", "Logo", bool((p.get("logo_url") or "").strip())),
              ("Address", "முகவரி", "Address", bool(str(addr or "").strip())),
              ("Verification", "சரிபார்ப்பு", "Verification", str(p.get("status") or "").lower() == "verified")]
    li = {"en": 0, "ta": 1, "tanglish": 2}.get(lang, 0)
    ok = _t(lang, "set", "உள்ளது", "irukku")
    no = _t(lang, "missing", "இல்லை", "illa")
    lines = [f"- {f[li]}: {ok if f[3] else no}" for f in fields]
    missing = [f[li] for f in fields if not f[3]]
    done = sum(1 for f in fields if f[3])
    head = _t(lang, f"Profile: {done} of {len(fields)} details complete.", f"சுயவிவரம்: {len(fields)}-இல் {done} விவரங்கள் முழுமை.",
              f"Profile: {len(fields)} la {done} details complete.")
    tail = (_t(lang, "\nTo update: " + ", ".join(missing) + " (in the Ziddu Vendor App > Profile).",
               "\nபுதுப்பிக்க: " + ", ".join(missing) + " (Ziddu Vendor App > Profile).",
               "\nUpdate pannunga: " + ", ".join(missing) + " (Ziddu Vendor App > Profile la).") if missing else
            _t(lang, "\nEverything is filled in.", "\nஎல்லாம் நிரப்பப்பட்டுள்ளது.", "\nEllam fill pannirukku."))
    return head + "\n" + "\n".join(lines) + tail


def salary_summary(cur, lang: str) -> str:
    rows = _rows(cur, "SELECT COALESCE(salary_type, '-'), COUNT(*), COALESCE(SUM(salary_amount), 0) FROM staff "
                      "GROUP BY salary_type ORDER BY salary_type")
    if not rows:
        return _t(lang, "You have no staff.", "உங்களிடம் ஊழியர்கள் இல்லை.", "Unga kitta staff yaarum illa.")
    names = {"daily": _t(lang, "per day", "நாளுக்கு", "naal ku"), "weekly": _t(lang, "per week", "வாரத்துக்கு", "vaaram ku"),
             "monthly": _t(lang, "per month", "மாதத்துக்கு", "maasam ku"), "-": _t(lang, "not set", "குறிக்கவில்லை", "set pannala")}
    lines = [f"{t}: {n} " + _t(lang, "staff", "ஊழியர்கள்", "staff") + f", Rs.{_money(s)} {names.get(t, t)}" for t, n, s in rows]
    head = _t(lang, "Salary by pay type (total of all staff):", "சம்பள முறை வாரியாக (மொத்த ஊழியர்கள்):",
              "Salary type wise (ella staff um serthu):")
    note = _t(lang, "\n(Daily and weekly pay depend on days worked, so they are shown as rates.)",
              "\n(நாள் மற்றும் வார சம்பளம் வேலை நாட்களைப் பொறுத்தது, அதனால் விகிதமாகக் காட்டப்படுகிறது.)",
              "\n(Daily / weekly salary vela panna naal poruthu, adhanaala rate ah kaatren.)")
    return head + "\n" + "\n".join(lines) + (note if any(t in ("daily", "weekly") for t, _, _ in rows) else "")


def attendance_day(cur, lang: str, cond: str, label: str, mode: str = "present") -> str:
    """One day's attendance from the attendance table, for this vendor's staff only:
    who came (marked, not on leave), who is on leave, who is not marked yet - with the counts.
    mode "present" ("who came today", "how many staff came") leads with who came; "summary" ("today attendance")
    gives the whole picture. When nothing is marked that day, says so, and when attendance was last marked."""
    rows = _rows(cur, "SELECT s.id, COALESCE(e.name, s.role, CONCAT('Staff #', s.id)), s.role FROM staff s "
                      "LEFT JOIN employees e ON e.id = s.employee_id ORDER BY 2, 3, 1")
    if not rows:
        return _t(lang, "You have no staff yet.", "உங்களிடம் இன்னும் ஊழியர்கள் இல்லை.", "Unga kitta innum staff yaarum illa.")
    from collections import Counter
    same = Counter(r[1] for r in rows)                  # two "Arun"s: "Arun (Manager)", "Arun (Biryani master)"
    staff = [(sid, f"{n} ({role})" if same[n] > 1 and role and role != n else n) for sid, n, role in rows]
    marks = {sid: (leave, reason, check_in) for sid, leave, reason, check_in in _rows(
        cur, f"SELECT x.staff_id, MAX(x.is_leave), MAX(x.leave_reason), MIN(x.check_in) FROM attendance x WHERE {cond} "
             f"GROUP BY x.staff_id")}
    names = dict(staff)
    came = [names[s] for s in names if s in marks and not marks[s][0]]
    leave = [(names[s], marks[s][1]) for s in names if s in marks and marks[s][0]]
    unmarked = [names[s] for s in names if s not in marks]
    total = len(names)
    if not came and not leave:                      # nothing marked that day
        last = _rows(cur, "SELECT MAX(x.attendance_date) FROM attendance x WHERE x.attendance_date <= CURDATE()")[0][0]
        tail = ""
        if last:
            n_last = _rows(cur, f"SELECT COUNT(DISTINCT x.staff_id) FROM attendance x WHERE x.attendance_date = '{last}' "
                                f"AND x.is_leave = 0")[0][0]
            d = last.strftime("%d %b %Y")
            tail = _t(lang, f" It was last marked on {d}: {n_last} of {total} came that day.",
                      f" கடைசியாக {d} அன்று பதிவு செய்யப்பட்டது: அன்று {total}-இல் {n_last} பேர் வந்தனர்.",
                      f" Kadaisiya {d} la podappattadhu: andha naal {total} la {n_last} per vandhanga.")
        return f"{label}: " + _t(lang, f"attendance is not marked yet for any of your {total} staff, so I cannot say who came.",
                                 f"உங்கள் {total} ஊழியர்களுக்கும் வருகை இன்னும் பதிவு செய்யப்படவில்லை, அதனால் யார் வந்தார்கள் என்று சொல்ல முடியாது.",
                                 f"unga {total} staff kum attendance innum podala, adhanaala yaaru vandhanga nu solla mudiyala.") + tail \
            + " " + _t(lang, *_MARK_HINT)
    lines = [f"{label}: " + _t(lang, f"{len(came)} of {total} staff came", f"{total} ஊழியர்களில் {len(came)} பேர் வந்துள்ளனர்",
                               f"{total} staff la {len(came)} per vandhirukkanga") +
             (": " + ", ".join(came) if came else "") + "."]
    if leave:
        lines.append(_t(lang, f"On leave ({len(leave)}): ", f"விடுப்பில் ({len(leave)}): ", f"Leave la ({len(leave)}): ") +
                     ", ".join(n + (f" ({r})" if r else "") for n, r in leave) + ".")
    if unmarked:
        lines.append(_t(lang, f"Not marked yet ({len(unmarked)}): ", f"இன்னும் பதிவு இல்லை ({len(unmarked)}): ",
                        f"Innum podala ({len(unmarked)}): ") + ", ".join(unmarked) + ".")
    if came and not any(marks[s][2] for s in names if s in marks and not marks[s][0]):
        lines.append(_t(lang, "(Marked present without a check-in time.)", "(நுழைவு நேரம் இல்லாமல் வருகை பதிவு.)",
                        "(Check-in time illama present nu podappattadhu.)"))
    return "\n".join(lines)


_MARK_HINT = ("Mark it in the app's Attendance page and ask me again.", "ஆப்பில் Attendance பக்கத்தில் பதிவு செய்துவிட்டு மீண்டும் கேளுங்கள்.",
              "App la Attendance page la mark pannitu thirumba kelunga.")


def no_attendance(cur, lang: str, cond: str, label: str) -> str | None:
    """Attendance was not marked at all on that day. None = it was marked: the normal absent list answers."""
    staff = _rows(cur, "SELECT COUNT(*) FROM staff")[0][0]
    if not staff or _rows(cur, f"SELECT COUNT(*) FROM attendance x WHERE {cond}")[0][0]:
        return None
    return f"{label}: " + _t(lang, f"attendance is not marked yet for any of your {staff} staff, so I cannot say who is absent.",
                             f"உங்கள் {staff} ஊழியர்களுக்கும் வருகை பதிவு செய்யப்படவில்லை, அதனால் யார் வரவில்லை என்று சொல்ல முடியாது.",
                             f"attendance innum podala ({staff} staff), adhanaala yaaru varala nu solla mudiyala.") + " " + _t(lang, *_MARK_HINT)


# ---------------------------------------------------------------- admin
_ACT = {"walkin": ("walk-ins", "நேரில் வந்தவர்கள்", "walk-ins"), "follows": ("followers", "பின்தொடர்பவர்கள்", "followers"),
        "shares": ("shares", "பகிர்வுகள்", "shares"), "get_direction": ("direction requests", "வழி கேட்டவர்கள்", "direction paathavanga"),
        "shop_shares": ("shop shares", "கடை பகிர்வுகள்", "kadai shares"),
        "vendor_profile_visits": ("profile visits", "சுயவிவர பார்வைகள்", "profile visits")}


def activity(cur, lang: str, kind: str, mode: str, cond: str | None, label: str, periods: list) -> str:
    """Counts and dates of walk-ins / followers / shares / directions / profile visits. Customer names are never shown."""
    what = _ACT[kind][{EN: 0, TA: 1, TG: 2}[lang]]
    src = "(SELECT * FROM shares WHERE post_id IS NULL AND offer_id IS NULL) x" if kind == "shop_shares" else kind
    where = f"FROM {src} WHERE {cond or '1=1'}"
    n = int(_rows(cur, f"SELECT COUNT(*) {where}")[0][0])
    if mode == "compare":
        return "\n".join(f"{lb}: {_rows(cur, f'SELECT COUNT(*) FROM {src} WHERE {c}')[0][0]} {what}" for c, lb in periods)
    head = f"{label}: {n} {what}"
    if mode == "both":
        w = _rows(cur, f"SELECT COUNT(*) FROM walkin WHERE {cond or '1=1'}")[0][0]
        return head + f", {w} {_ACT['walkin'][1 if lang == TA else 0]}."
    if mode == "names":
        return head + ". " + _t(lang, "Customer names cannot be shown (privacy).", "வாடிக்கையாளர் பெயர்களை காட்ட முடியாது (privacy).",
                                "Customer peyar kaatta mudiyadhu (privacy).")
    if not n or mode == "count":
        if kind == "walkin" and not cond:
            cb, ct = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status IN ('paid','success') AND order_source = 'counter'")[0]
            if int(cb):
                return head + _t(lang, f" (dine-in/counter bills: {int(cb)}, Rs.{_money(ct)}).",
                                 f" (கவுண்டர் பில்கள்: {int(cb)}, ரூ.{_money(ct)}).",
                                 f" (dine-in/counter bills: {int(cb)}, Rs.{_money(ct)}).")
        return head + "."
    if mode == "last":
        at = _rows(cur, f"SELECT MAX(created_at) {where}")[0][0]
        return _t(lang, f"Last one ({what}): {at:%d %b %Y %I:%M %p}.", f"கடைசி ({what}): {at:%d %b %Y %I:%M %p}.",
                  f"Kadaisi ({what}): {at:%d %b %Y %I:%M %p}.")
    if mode == "peak":
        rows = _rows(cur, f"SELECT HOUR(created_at), COUNT(*) {where} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 5")
        lines = [f"{(int(h) % 12) or 12} {'AM' if h < 12 else 'PM'}: {c}" for h, c in rows]
    elif mode == "months":
        lines = [f"{m}: {c}" for m, c in _rows(cur, f"SELECT CONCAT(MONTHNAME(created_at), ' ', YEAR(created_at)), COUNT(*) {where} "
                                                    "GROUP BY YEAR(created_at), MONTH(created_at), 1 ORDER BY MIN(created_at)")]
    else:
        order = "2 DESC, 1 DESC LIMIT 5" if mode == "best" else "1 DESC LIMIT 50"
        lines = [f"{d:%d %b %Y}: {c}" for d, c in _rows(cur, f"SELECT DATE(created_at), COUNT(*) {where} GROUP BY 1 ORDER BY {order}")]
    return head + "\n" + _numbered(lines)


def post_shares(cur, lang: str, cond: str | None, post: int | None, per_post: bool, kind: str, label: str) -> str:
    """Shares of posts only (the shares table also holds shop and offer shares)."""
    where = "FROM shares WHERE post_id IS NOT NULL" + (f" AND {cond}" if cond else "") + (f" AND post_id = {int(post)}" if post else "")
    if kind in ("video", "poster") and not post:
        where += f" AND post_type = '{kind}'"
    n = int(_rows(cur, f"SELECT COUNT(*) {where}")[0][0])
    name = _t(lang, "Post", "போஸ்ட்", "Post")
    if post:
        return f"{label}: {name} {post} - {n} " + _t(lang, "shares.", "பகிர்வுகள்.", "shares.")
    names = {"video": ("video shares", "வீடியோ பகிர்வுகள்"), "poster": ("poster shares", "போஸ்டர் பகிர்வுகள்")}
    if kind == "both" and not per_post:
        by = dict(_rows(cur, f"SELECT post_type, COUNT(*) {where} GROUP BY post_type"))
        return f"{label}: " + ", ".join(f"{by.get(k, 0)} {names[k][lang == TA]}" for k in names) + "."
    head = f"{label}: {n} " + names.get(kind, ("post shares", "போஸ்ட் பகிர்வுகள்"))[lang == TA]
    if not (per_post and n):
        return head + "."
    rows = _rows(cur, f"SELECT post_id, COUNT(*) {where} GROUP BY post_id ORDER BY 2 DESC, 1 DESC LIMIT 10")
    return head + "\n" + _numbered([f"{name} {p}: {c}" for p, c in rows])


def share_split(cur, lang: str, cond: str | None, label: str) -> str:
    """All shares, split into the shop itself, its posts and its offers."""
    total, posts, offers_ = (int(x or 0) for x in _rows(cur, "SELECT COUNT(*), SUM(post_id IS NOT NULL), SUM(post_id IS NULL AND offer_id IS NOT NULL) "
                                                             f"FROM shares WHERE {cond or '1=1'}")[0])
    return f"{label}: {total} " + _t(lang, "shares", "பகிர்வுகள்", "shares") + "\n" + _numbered([
        _t(lang, "Shop", "கடை", "Kadai") + f": {total - posts - offers_}", _t(lang, "Posts", "போஸ்ட்கள்", "Posts") + f": {posts}",
        _t(lang, "Offers", "ஆஃபர்கள்", "Offers") + f": {offers_}"])


def offer_shares(cur, lang: str, cond: str | None, offer: int | None, per_offer: bool, with_posts: bool, label: str) -> str:
    """Shares of offers only."""
    when = f" AND {cond}" if cond else ""
    where = "FROM shares WHERE offer_id IS NOT NULL" + when + (f" AND offer_id = {int(offer)}" if offer else "")
    n = int(_rows(cur, f"SELECT COUNT(*) {where}")[0][0])
    name, what = _t(lang, "Offer", "ஆஃபர்", "Offer"), _t(lang, "offer shares", "ஆஃபர் பகிர்வுகள்", "offer shares")
    if offer:
        return f"{label}: {name} {offer} - {n} " + _t(lang, "shares.", "பகிர்வுகள்.", "shares.")
    if with_posts:
        p = _rows(cur, f"SELECT COUNT(*) FROM shares WHERE post_id IS NOT NULL{when}")[0][0]
        return f"{label}: {p} " + _t(lang, "post shares", "போஸ்ட் பகிர்வுகள்", "post shares") + f", {n} {what}."
    if not (per_offer and n):
        return f"{label}: {n} {what}."
    rows = _rows(cur, f"SELECT offer_id, MAX(offer_label), COUNT(*) {where} GROUP BY offer_id ORDER BY 3 DESC, 1 DESC LIMIT 10")
    return f"{label}: {n} {what}\n" + _numbered([f"{name} {i}" + (f" ({lb})" if lb else "") + f": {c}" for i, lb, c in rows])


def plan_list(cur, lang: str, days: int, tier: str, rank: str) -> str:
    """Plans that can be bought, only those for this vendor's kind of business when that is known."""
    cat = ((_rows(cur, "SELECT business_category FROM vendors LIMIT 1") or [("",)])[0][0] or "").lower()
    vc = "restaurant_vendors" if re.search(r"food|restaurant", cat) else "spa_vendors" if re.search(r"spa|salon", cat) else ""
    rows = _rows(cur, "SELECT plan_name, amount, validity_days, poster_posts_limit, job_post_limit, video_post_limit, plan_type FROM payment_plans "
                      "WHERE is_active = 1" + (f" AND vendor_category = '{vc}'" if vc else "") + " ORDER BY sort_order, id")
    rows = [r for r in rows if not tier or tier in r[0].lower() or tier == r[6]]
    fit = [r for r in rows if not days or (r[2] >= 300 if days == 365 else abs(r[2] - days) <= 1)]
    note = ""
    if days and not fit:
        note = _t(lang, "There is no such plan. The available ones:", "அப்படி ஒரு plan இல்லை. இருப்பவை:", "Appadi plan illa. Irukkura plans:") + "\n"
    rows = fit or rows
    if not rows:
        return _t(lang, "No plans found.", "Plan எதுவும் இல்லை.", "Plan edhuvum illa.")
    if rank:
        subs = [r for r in rows if r[6] == "subscription"] or rows
        pick = (min if rank == "least" else max)(float(r[1]) for r in subs)
        rows = [r for r in subs if float(r[1]) == pick]
    d, j = _t(lang, "days", "நாட்கள்", "naal"), _t(lang, "posters {}, jobs {}, videos {}", "போஸ்டர் {}, வேலை {}, வீடியோ {}", "posters {}, jobs {}, videos {}")
    return note + _t(lang, "Plans", "Plans", "Plans") + f" ({len(rows)}):\n" + _numbered(
        [f"{r[0]} - Rs.{_money(r[1])} - {r[2]} {d} - {j.format(r[3], r[4], r[5])}" + (" (add-on)" if r[6] == "add_on" else "") for r in rows])


def my_plan(cur, lang: str) -> str:
    """The plan this vendor bought: running, ended or not paid, with dates and what is used. The app stores the times in UTC."""
    rows = _rows(cur, "SELECT p.plan_name, s.plan_type, s.payment_status, s.started_at + INTERVAL 330 MINUTE, s.expired_at + INTERVAL 330 MINUTE, "
                      "s.expired_at IS NULL OR s.expired_at >= UTC_TIMESTAMP(), DATEDIFF(s.expired_at + INTERVAL 330 MINUTE, UTC_TIMESTAMP() + INTERVAL 330 MINUTE), "
                      "s.poster_posts_used, s.poster_posts_limit, s.job_posts_used, s.job_post_limit, s.video_posts_used, s.video_post_limit "
                      "FROM vendor_onboarding_payment_status s JOIN payment_plans p ON p.id = s.plan_id ORDER BY s.id DESC")
    if not rows:
        return _t(lang, "No subscription plan found.", "சந்தா திட்டம் எதுவும் இல்லை.", "Subscription plan edhuvum illa.")
    running = [r for r in rows if r[2] == "yes" and r[5]]
    paid = [r for r in rows if r[2] == "yes"]
    out = []
    for name, ptype, _, start, end, _, left, pu, pl, ju, jl, vu, vl in running or paid[:1] or rows[:1]:
        lines = [name + (" (add-on)" if ptype == "add_on" else "")]
        if not paid:
            lines[0] += _t(lang, ": the payment was not completed, so it is not active.", ": கட்டணம் முடியவில்லை, அதனால் நடப்பில் இல்லை.",
                           ": payment mudiyala, adhanaala active illa.")
        elif not running:
            lines[0] += _t(lang, f": ended on {end:%d %b %Y}.", f": {end:%d %b %Y} அன்று முடிந்தது.", f": {end:%d %b %Y} la mudinjuduchu.")
        else:
            lines[0] += _t(lang, ": active", ": நடப்பில் உள்ளது", ": active ah irukku")
            if end:
                lines.append(_t(lang, f"- Ends: {end:%d %b %Y} ({left} days left)", f"- முடிவு: {end:%d %b %Y} (இன்னும் {left} நாட்கள்)",
                                f"- Mudiyum: {end:%d %b %Y} (innum {left} naal)"))
            if start:
                lines.append(_t(lang, "- Started: ", "- தொடக்கம்: ", "- Start aanadhu: ") + f"{start:%d %b %Y}")
            for (en, ta, tg), used, limit in ((("Posters", "போஸ்டர்", "Posters"), pu, pl), (("Job posts", "வேலைப் பதிவுகள்", "Job posts"), ju, jl),
                                              (("Videos", "வீடியோ", "Videos"), vu, vl)):
                lines.append(_t(lang, f"- {en}: {used} of {limit} used, {limit - used} left", f"- {ta}: {limit}-இல் {used} பயன்பாடு, மீதி {limit - used}",
                                f"- {tg}: {limit} la {used} use aachu, baaki {limit - used}"))
        out.append("\n".join(lines))
    return "\n\n".join(out)


def plan_left(cur, lang: str) -> str:
    """What is left of the vendor's own running plan."""
    rows = _rows(cur, "SELECT p.plan_name, s.poster_posts_limit - s.poster_posts_used, s.job_post_limit - s.job_posts_used, "
                      "s.video_post_limit - s.video_posts_used, s.expired_at + INTERVAL 330 MINUTE FROM vendor_onboarding_payment_status s JOIN payment_plans p "
                      "ON p.id = s.plan_id WHERE s.payment_status = 'yes' AND (s.expired_at IS NULL OR s.expired_at >= UTC_TIMESTAMP()) ORDER BY s.id DESC")
    if not rows:
        return _t(lang, "You have no active plan, so there is no post limit to show.", "உங்களுக்கு நடப்பு plan இல்லை.",
                  "Ungalukku ippo active plan illa, adhanaala baaki posts nu edhuvum illa.")
    return "\n".join(f"{n}: " + _t(lang, f"left - posters {a}, jobs {b}, videos {c}", f"மீதி - போஸ்டர் {a}, வேலை {b}, வீடியோ {c}",
                                   f"baaki - posters {a}, jobs {b}, videos {c}") + (f" ({e:%d %b %Y})" if e else "") for n, a, b, c, e in rows)


def registered(cur, lang: str) -> str:
    rows = _rows(cur, "SELECT created_at FROM vendors LIMIT 1")
    if not rows or not rows[0][0]:
        return _t(lang, "The registration date is not recorded.", "பதிவு தேதி இல்லை.", "Register panna date record la illa.")
    d = f"{rows[0][0]:%d %b %Y}"
    return _t(lang, f"Your shop was registered on Ziddu on {d}.", f"உங்கள் கடை Ziddu-வில் பதிவான தேதி: {d}.", f"Unga kadai Ziddu la register aana date: {d}.")


# ---------------------------------------------------------------- offers
def _offer_text(cur, otype, value, target_type, target_id, lang) -> str:
    try:
        v = json.loads(value or "{}")
    except ValueError:
        v = {}

    def target(tt, tid):
        if tt == "category":
            r = _rows(cur, "SELECT category_name FROM menu_categories WHERE id = %s", (tid,))
        else:
            r = _rows(cur, "SELECT product_name FROM menu_items WHERE id = %s", (tid,))
        return r[0][0] if r else _t(lang, "selected items", "தேர்ந்த பொருட்கள்", "select panna items")

    if otype == "percentage":
        what = f"{v.get('percentage', '?')}% " + _t(lang, "off", "தள்ளுபடி", "off")
    elif otype == "fixed":
        what = f"Rs.{_money(v.get('amount', 0))} " + _t(lang, "off", "தள்ளுபடி", "off")
    elif otype == "buy_get":
        b, g = v.get("buy", {}), v.get("get", {})
        what = _t(lang, f"Buy {b.get('quantity', 1)} {target(b.get('target_type'), b.get('target_id'))}, "
                        f"get {g.get('quantity', 1)} {target(g.get('target_type'), g.get('target_id'))} free",
                  f"{b.get('quantity', 1)} {target(b.get('target_type'), b.get('target_id'))} வாங்கினால் "
                  f"{g.get('quantity', 1)} {target(g.get('target_type'), g.get('target_id'))} இலவசம்",
                  f"{b.get('quantity', 1)} {target(b.get('target_type'), b.get('target_id'))} vaangina "
                  f"{g.get('quantity', 1)} {target(g.get('target_type'), g.get('target_id'))} free")
        return what
    else:
        what = otype
    on = target(target_type, target_id) if target_id else _t(lang, "all items", "அனைத்து பொருட்கள்", "ella items")
    return f"{what} - {on}"


# The app stores validity_from / validity_to in UTC (created_at is Indian time): compare with UTC, show Indian time.
OFFER_LIVE = "(validity_to >= UTC_TIMESTAMP() OR validity_to IS NULL)"
IST = "INTERVAL 330 MINUTE"


def offers(cur, lang: str, which: str, count_only: bool, text: str = "", start: int = 0, limit: int | None = None):
    """-> (answer, number of offers in the list). which: 'all' (running ones first, then ended), 'active' or 'ended'.
    start / limit: one part of a long list."""
    cond, dish = "1=1", None
    if text:
        menu = _rows(cur, "SELECT id, product_name, menu_category_id FROM menu_items")
        dish = _best_name(text.split("||")[0], [m[1] for m in menu])
    if dish:                                 # "chicken biriyani ku offer irukka": only this dish
        same = [m for m in menu if m[1].strip().lower() == dish.strip().lower()]
        ids, cat_ids = (",".join(str(int(m[i] or 0)) for m in same) for i in (0, 2))      # an offer on its category counts too
        cond = (f"((offer_target_type = 'item' AND offer_target_id IN ({ids})) OR "
                f"(offer_target_type = 'category' AND offer_target_id IN ({cat_ids})))")
    live = int(_rows(cur, f"SELECT COUNT(*) FROM offers WHERE {cond} AND {OFFER_LIVE}")[0][0])
    ended, last = _rows(cur, f"SELECT COUNT(*), MAX(validity_to + {IST}) FROM offers WHERE {cond} AND NOT {OFFER_LIVE}")[0]
    if dish and which != "ended":
        which = "active"
        if not live:
            last = f"{last:%d %b %Y}" if last else None
            return _t(lang, f"No offer is running for {dish} now." + (f" The last one ended on {last}." if last else ""),
                      f"{dish} உணவுக்கு இப்போது ஆஃபர் இல்லை." + (f" கடைசி ஆஃபர் {last} அன்று முடிந்தது." if last else ""),
                      f"{dish} ku ippo offer illa." + (f" Kadaisi offer {last} la mudinjuduchu." if last else "")), 0
    none_live = _t(lang, "You have no active offers.", "உங்களுக்கு நடப்பு ஆஃபர்கள் இல்லை.", "Ungalukku ippo active offer edhuvum illa.")
    if count_only:   # a count question always gets the number, also when it is 0
        if which == "active":
            return _t(lang, f"You have {live} active offers.", f"உங்களுக்கு {live} நடப்பு ஆஃபர்கள் உள்ளன.", f"Ungalukku {live} active offers irukku."), 0
        if which == "ended":
            return _t(lang, f"{ended} offers have ended.", f"{ended} ஆஃபர்கள் முடிந்துவிட்டன.", f"{ended} offers mudinjuduchu."), 0
        return _t(lang, f"You have {live + ended} offers: {live} active, {ended} ended.",
                  f"உங்களுக்கு {live + ended} ஆஃபர்கள் உள்ளன: நடப்பு {live}, முடிந்தவை {ended}.",
                  f"Ungalukku {live + ended} offers irukku: active {live}, mudinjadhu {ended}."), 0
    if not live + ended:
        if which == "active":
            return none_live, 0
        return _t(lang, "You have no offers.", "உங்களுக்கு ஆஃபர்கள் இல்லை.", "Ungalukku offers edhuvum illa."), 0
    if which == "active" and not live:
        return none_live + _t(lang, f" {ended} offers have ended - ask \"ended offers list\" to see them.",
                              f" {ended} ஆஃபர்கள் முடிந்துவிட்டன - பார்க்க \"முடிந்த ஆஃபர் பட்டியல்\" என்று கேளுங்கள்.",
                              f" Mudinja offers {ended} irukku - paakka \"mudinja offers list\" nu kelunga."), 0
    if which == "ended" and not ended:
        return _t(lang, "No offer has ended.", "முடிந்த ஆஃபர்கள் எதுவும் இல்லை.", "Mudinja offers edhuvum illa."), 0
    live, ended = live if which != "ended" else 0, ended if which != "active" else 0
    total = live + ended
    stop = total if limit is None else min(total, start + limit)
    out = [none_live] if which == "all" and not live and start == 0 else []
    parts = ((OFFER_LIVE, "validity_to IS NULL, validity_to", live, 0, ("Active offers", "நடப்பு ஆஃபர்கள்", "Active offers"), ("till", "வரை", "varai")),
             (f"NOT {OFFER_LIVE}", "validity_to DESC", ended, live, ("Ended offers", "முடிந்த ஆஃபர்கள்", "Mudinja offers"),
              ("ended", "முடிந்தது", "mudinjadhu")))
    for state, order, n, before, title, word in parts:
        a, b = max(start - before, 0), min(stop - before, n)          # the rows of this group inside the part to show
        if b <= a:
            continue
        rows = _rows(cur, f"SELECT offer_type, offer_value, offer_target_type, offer_target_id, validity_to + {IST} FROM offers "
                          f"WHERE {cond} AND {state} ORDER BY {order}, id DESC LIMIT {b - a} OFFSET {a}")
        lines = []
        for k, (otype, value, tt, tid, vt) in enumerate(rows, a + 1):
            when = f"{vt.day} {vt:%b %Y}, {vt.hour % 12 or 12}:{vt:%M %p}" if vt else None
            lines.append(f"{k}. {_offer_text(cur, otype, value, tt, tid, lang)}" + (f" ({_t(lang, *word)} {when})" if when else ""))
        out.append(f"{_t(lang, *title)} ({n}):\n" + "\n".join(lines))
    if stop < total:
        left = total - stop
        out[-1] += "\n" + _t(lang, f"({left} more - say \"show more\" or \"full list\")",
                             f"(இன்னும் {left} உள்ளன - \"மேலும் காட்டு\" அல்லது \"முழு பட்டியல்\" என்று சொல்லுங்கள்)",
                             f"(Innum {left} irukku - \"innum kaattu\" illa \"full list\" nu sollunga)")
    return "\n\n".join(out), total


# ---------------------------------------------------------------- help / not available
ROLE_HELP = {
    "secretary": (
        "- Daily executive summary (sales, staff, hiring, pending bills, campaigns)\n"
        "- Full cross-department access across HR, Admin, Marketing & Accounts\n"
        "- Shop, menu, offers, AI posters & AI videos",
        "- தினசரி சுருக்கம் (விற்பனை, ஊழியர்கள், பணியமர்த்தல், நிலுவை பில்கள், பிரச்சாரம்)\n"
        "- HR, Admin, Marketing, Accounts அனைத்திலும் முழு அணுகல்\n"
        "- கடை, மெனு, ஆஃபர்கள், AI போஸ்டர் & வீடியோ",
        "- Daily summary (inniku enna nadandhuchu?)\n"
        "- HR, Admin, Marketing, Accounts ellaam inga irundhe kekkalam\n"
        "- Kadai, menu, offers, AI poster & video"),
    "hr": (
        "- Job posts (with role, vacancies, salary, shift & timings)\n- Staff recruitment & interviews\n"
        "- Staff list, attendance, absent & leave requests",
        "- வேலைப் பதிவுகள் (பதவி, காலிப்பணியிடம், சம்பளம், ஷிப்ட், நேரம்)\n- பணியமர்த்தல் & நேர்காணல்\n"
        "- ஊழியர் பட்டியல், வருகை, விடுப்பு",
        "- Job posts (role, salary, shift & timings)\n- Staff recruitment & interviews\n"
        "- Staff list, attendance & leave requests"),
    "admin": (
        "- Menu updates: add, edit or remove dishes, check prices & stock\n"
        "- Store details: shop name, address, timings, category, language & verification\n"
        "- Customer feedback & reviews",
        "- மெனு மாற்றங்கள்: உணவு சேர்க்க, மாற்ற, நீக்க, விலை & ஸ்டாக்\n"
        "- கடை விவரம்: பெயர், முகவரி, நேரம், வகை, சரிபார்ப்பு & சந்தா\n"
        "- வாடிக்கையாளர் கருத்துகள் & ரிவ்யூக்கள்",
        "- Menu updates: dish add, edit, remove, price & stock\n"
        "- Store details: shop name, address, timings, category, verification\n"
        "- Customer feedback & reviews"),
    "marketing": (
        "- AI Poster & AI Video generation\n- Offers & menu discount sync\n"
        "- Campaign analytics: post views, likes, offer walk-ins\n- Sales: today, this month, top-selling dishes",
        "- AI போஸ்டர் & AI வீடியோ உருவாக்கம்\n- ஆஃபர்கள் & மெனு தள்ளுபடி\n"
        "- பிரச்சார பகுப்பாய்வு: views, likes, ஆஃபர் வருகைகள்\n- விற்பனை: இன்று, இந்த மாதம், அதிகம் விற்ற உணவுகள்",
        "- AI Poster & AI Video generation\n- Offers & menu discount sync\n"
        "- Campaign analytics: views, likes, offer walk-ins\n- Sales: inniku, indha maasam, adhigam vithadhu"),
    "accounting": (
        "- Billing & pending (unpaid) payments/bills\n- Dine-in walk-ins & orders placed\n"
        "- Salaries, staff payment history, cash vs UPI & subscription payments",
        "- பில்லிங் & நிலுவை கட்டணங்கள்\n- நேரில் வந்தவர்கள் & ஆர்டர்கள்\n"
        "- சம்பளம், ஊழியர் கட்டண வரலாறு, ரொக்கம் vs UPI",
        "- Billing & pending bills\n- Dine-in walk-ins & orders placed\n"
        "- Salary, staff payment history, cash vs UPI & subscription payments"),
}


def daily_summary(cur, lang: str) -> str:
    """Personal Secretary: crisp executive daily summary & reminder digest across all 4 departments."""
    b_cnt, b_tot = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE DATE(created_at) = CURDATE() AND payment_status IN ('paid','success')")[0]
    pend_cnt, pend_tot = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status = 'pending'")[0]
    staff_cnt = _rows(cur, "SELECT COUNT(*) FROM staff")[0][0]
    att_pres, att_leave = _rows(cur, "SELECT COALESCE(SUM(is_leave=0),0), COALESCE(SUM(is_leave=1),0) FROM attendance WHERE attendance_date = CURDATE()")[0]
    open_jobs = _rows(cur, "SELECT COUNT(*) FROM hiring_posts WHERE is_jobavailable = 1")[0][0]
    app_today = _rows(cur, "SELECT COUNT(*) FROM applicants WHERE DATE(created_at) = CURDATE()")[0][0]
    iv_today = _rows(cur, "SELECT COUNT(*) FROM applicants WHERE selection_status='interview' AND DATE(interview_at) = CURDATE()")[0][0]
    act_offers = _rows(cur, "SELECT COUNT(*) FROM offers WHERE validity_to >= NOW()")[0][0]
    p_views, p_likes = _rows(cur, "SELECT COALESCE(SUM(views),0), COALESCE(SUM(likes),0) FROM feed_post_metrics")[0]
    menu_cnt = _rows(cur, "SELECT COUNT(*) FROM menu_items")[0][0]
    rev_cnt, avg_rat = _rows(cur, "SELECT COUNT(*), ROUND(COALESCE(AVG(rating), 0), 2) FROM vendor_reviews WHERE is_hidden = 0")[0]
    tip_en = "Tip: Run an offer poster to boost today's orders." if int(b_cnt) == 0 or int(act_offers) == 0 else "Tip: Keep sharing your active offers!"
    tip_ta = "பரிந்துரை: இன்றைய விற்பனையை அதிகரிக்க ஒரு ஆஃபர் போஸ்டர் போடலாம்." if int(b_cnt) == 0 or int(act_offers) == 0 else "பரிந்துரை: உங்கள் ஆஃபர்களைத் தொடர்ந்து பகிருங்கள்!"
    tip_tg = "Suggestion: Inniku sales boost panna oru offer poster podalaam." if int(b_cnt) == 0 or int(act_offers) == 0 else "Suggestion: Active offers ah share pannite irunga!"
    return _t(lang,
              f"Today's summary & reminders:\n"
              f"- Sales & Marketing: {int(b_cnt)} bills (Rs.{_money(b_tot)}), {int(act_offers)} active offers, {int(p_views)} post views, {int(p_likes)} likes\n"
              f"- HR & Trials: {int(staff_cnt)} staff ({int(att_pres)} present, {int(att_leave)} leave), {int(open_jobs)} open jobs, {int(app_today)} applicants today, {int(iv_today)} interviews\n"
              f"- Accounts & Pending bills: {int(pend_cnt)} pending bills (Rs.{_money(pend_tot)})\n"
              f"- Menu & Feedback: {int(menu_cnt)} dishes, {int(rev_cnt)} reviews (avg {avg_rat}/5)\n"
              f"{tip_en}",
              f"இன்றைய சுருக்கம் & நினைவூட்டல்கள்:\n"
              f"- விற்பனை & மார்க்கெட்டிங்: {int(b_cnt)} பில்கள் (ரூ.{_money(b_tot)}), {int(act_offers)} ஆஃபர்கள், {int(p_views)} பார்வைகள், {int(p_likes)} விருப்பங்கள்\n"
              f"- HR & நேர்காணல்: {int(staff_cnt)} ஊழியர்கள் ({int(att_pres)} வருகை, {int(att_leave)} விடுப்பு), {int(open_jobs)} காலிப் பணியிடங்கள், இன்று {int(app_today)} விண்ணப்பங்கள், {int(iv_today)} நேர்காணல்கள்\n"
              f"- கணக்கு & நிலுவை பில்கள்: {int(pend_cnt)} நிலுவை பில்கள் (ரூ.{_money(pend_tot)})\n"
              f"- மெனு & கருத்துகள்: {int(menu_cnt)} உணவுகள், {int(rev_cnt)} ரிவ்யூக்கள் (சராசரி {avg_rat}/5)\n"
              f"{tip_ta}",
              f"Inniku daily summary & reminders boss:\n"
              f"- Sales & Marketing: {int(b_cnt)} bills (Rs.{_money(b_tot)}), {int(act_offers)} active offers, {int(p_views)} post views, {int(p_likes)} likes\n"
              f"- HR & Trials: {int(staff_cnt)} staff ({int(att_pres)} present, {int(att_leave)} leave), {int(open_jobs)} open jobs, {int(app_today)} applicants today, {int(iv_today)} interviews\n"
              f"- Accounts & Pending bills: {int(pend_cnt)} pending bills (Rs.{_money(pend_tot)})\n"
              f"- Menu & Feedback: {int(menu_cnt)} dishes, {int(rev_cnt)} reviews (avg {avg_rat}/5)\n"
              f"{tip_tg}")


def campaign_analytics(cur, lang: str) -> str:
    """Marketing Manager: campaign analytics (views, likes, offer walk-ins, active offers)."""
    posts_cnt = _rows(cur, "SELECT COUNT(*) FROM posts")[0][0]
    p_views, p_likes = _rows(cur, "SELECT COALESCE(SUM(views),0), COALESCE(SUM(likes),0) FROM feed_post_metrics")[0]
    act_offers = _rows(cur, "SELECT COUNT(*) FROM offers WHERE validity_to >= NOW()")[0][0]
    walkins = _rows(cur, "SELECT COUNT(*) FROM walkin")[0][0]
    return _t(lang,
              f"Campaign analytics: {int(posts_cnt)} posts with {int(p_views)} views and {int(p_likes)} likes. "
              f"Active offers: {int(act_offers)}, offer walk-ins: {int(walkins)}.",
              f"பிரச்சார பகுப்பாய்வு: {int(posts_cnt)} போஸ்ட்கள், {int(p_views)} பார்வைகள், {int(p_likes)} விருப்பங்கள். "
              f"செயலில் உள்ள ஆஃபர்கள்: {int(act_offers)}, நேரில் வந்தவர்கள்: {int(walkins)}.",
              f"Campaign analytics: {int(posts_cnt)} posts, {int(p_views)} views, {int(p_likes)} likes. "
              f"Active offers: {int(act_offers)}, walk-ins: {int(walkins)}.")


def help_text(lang: str, role: str | None = None) -> str:
    """The one warm, TTS-ready "Naan idhellaam pannuven boss - ..." reply (no bullet lists)."""
    import language as _L
    can = _L.CAN_DO.get(role or "secretary", _L.CAN_DO["secretary"])
    return can.get(lang) or can.get(_L.TA)


def _old_help_text(lang: str, role: str | None = None) -> str:
    if role in ROLE_HELP:
        en, ta, tg = ROLE_HELP[role]
        note = "" if role == "secretary" else _t(
            lang, "\n(Out-of-domain questions are automatically routed to the right manager.)",
            "\n(மற்ற பிரிவு கேள்விகள் தானாகவே சரியான மேலாளரிடம் அனுப்பப்படும்.)",
            "\n(Maththa department questions automatic ah right manager kitta poyidum.)")
        return _t(lang, "You can ask me things like:\n" + en, "நீங்கள் இவற்றைக் கேட்கலாம்:\n" + ta,
                  "Ivlo ellam kekkalam:\n" + tg) + note
    return _t(lang,
              "You can ask me things like:\n"
              "- Sales: today's sales, this month vs last month, average bill, cash vs UPI, top selling dishes\n"
              "- Menu: list dishes, price of a dish, dishes in a category, out of stock dishes\n"
              "- Staff: staff list, a person's salary, total salary, attendance, who is on leave\n"
              "- Hiring: jobs posted, applicants per job, shortlisted / hired, interviews, calls\n"
              "- Customers: rating, bad reviews, active offers, top posts, followers, walk-ins\n"
              "- Shop: address, timings\n"
              "- Changes: add, edit or remove a dish",
              "நீங்கள் இவற்றைக் கேட்கலாம்:\n"
              "- விற்பனை: இன்றைய விற்பனை, இந்த மாதம் vs கடந்த மாதம், சராசரி பில், ரொக்கம் vs UPI, அதிகம் விற்ற உணவுகள்\n"
              "- மெனு: உணவுப் பட்டியல், ஒரு உணவின் விலை, வகை வாரியான உணவுகள், ஸ்டாக் இல்லாதவை\n"
              "- ஊழியர்கள்: பட்டியல், ஒருவரின் சம்பளம், மொத்த சம்பளம், வருகை, விடுப்பில் இருப்பவர்கள்\n"
              "- பணியமர்த்தல்: வேலைகள், விண்ணப்பதாரர்கள், தேர்வானவர்கள், நேர்காணல், அழைப்புகள்\n"
              "- வாடிக்கையாளர்கள்: மதிப்பீடு, மோசமான ரிவ்யூக்கள், ஆஃபர்கள், போஸ்ட்கள், பின்தொடர்பவர்கள்\n"
              "- கடை: முகவரி, நேரம்\n"
              "- மாற்றங்கள்: உணவு சேர்க்க, மாற்ற, நீக்க",
              "Ivlo ellam kekkalam:\n"
              "- Sales: inniku sales, indha maasam vs pona maasam, average bill, cash vs UPI, adhigam vithadhu\n"
              "- Menu: dish list, oru dish oda vilai, category la enna dishes, stock illatha dishes\n"
              "- Staff: staff list, oruthar salary, motham salary, attendance, leave la yaaru\n"
              "- Hiring: jobs, job wise applicants, shortlisted / hired, interview, calls\n"
              "- Customers: rating, bad reviews, active offers, top posts, followers, walk-ins\n"
              "- Kadai: address, timing\n"
              "- Changes: dish add, edit, remove")


def not_available(lang: str, what: str) -> str:
    if what == "sales advice":
        return _t(lang, "I can only report your own figures. Useful ones to look at: top selling dishes, least selling dishes, busiest times, bad reviews.",
                  "உங்கள் கணக்கு விவரங்களை மட்டுமே சொல்ல முடியும். பார்க்க: அதிகம் விற்ற உணவு, குறைவாக விற்ற உணவு, அதிக ஆர்டர் நேரம், மோசமான ரிவ்யூ.",
                  "Naan unga kanakku mattum dhaan solla mudiyum. Idha paarunga: \"adhigam vithadhu enna\", \"kammiya vitha dish enna\", "
                  "\"peak hours enna\", \"bad reviews kaattu\".")
    if what == "future sales":
        return _t(lang, "I cannot predict future sales. I can show past sales: today, this month, last month or any date.",
                  "வரப்போகும் விற்பனையை கணிக்க முடியாது. நடந்த விற்பனையை மட்டும் சொல்ல முடியும்.",
                  "Varappora sales ah solla mudiyadhu. Nadandha sales mattum solla mudiyum: inniku, pona maasam, illa oru date.")
    if what == "customer name":
        return _t(lang, "I cannot show customer names or details (privacy). I can tell you the number of bills, totals and top dishes.",
                  "வாடிக்கையாளர் பெயர், விவரங்களை காட்ட முடியாது (privacy). பில் எண்ணிக்கை, மொத்தம், அதிகம் விற்ற உணவு சொல்ல முடியும்.",
                  "Customer peyar / details kaatta mudiyadhu (privacy). Bill count, motham, adhigam vitha dish solla mudiyum.")
    if what in ("shop phone number", "phone number"):          # it exists, but is deliberately hidden from the assistant
        return _t(lang, "For privacy, I cannot show phone numbers here. Please check them in the Ziddu app.",
                  "பாதுகாப்புக்காக தொலைபேசி எண்ணை இங்கே காட்ட முடியாது. Ziddu app-ல் பாருங்கள்.",
                  "Privacy kaaga phone number inga kaatta mudiyadhu. Ziddu app la paarunga.")
    return _t(lang,
              f"I'm sorry, {what} information is not stored in your Ziddu account, so I cannot answer that.",
              f"மன்னிக்கவும், {what} விவரம் உங்கள் Ziddu கணக்கில் சேமிக்கப்படவில்லை, அதனால் பதில் சொல்ல முடியாது.",
              f"Mannikkavum, {what} details unga Ziddu account la save aagala, adhanaala solla mudiyadhu.")


# ---------------------------------------------------------------- menu gaps, saves, ideas, repeat customers, staff payments
def missing_dishes(cur, lang: str, kind: str, count: bool) -> str:
    """Dishes not in stock. Photos: the assistant's database account may not read them, so it says that."""
    if kind == "photo":
        return _t(lang, "I cannot see dish photos, so I cannot tell which dishes have none. Please check the menu in the Ziddu app.",
                  "உணவுப் படங்களை என்னால் பார்க்க முடியாது, அதனால் எதற்கு படம் இல்லை என்று சொல்ல முடியாது. Ziddu app-ல் மெனுவைப் பாருங்கள்.",
                  "Dish photos ah ennala paakka mudiyadhu, adhanaala edhukku photo illa nu solla mudiyala. Ziddu app la menu va paarunga.")
    rows = _rows(cur, "SELECT product_name, price FROM menu_items WHERE is_available = 0 ORDER BY id")
    if not rows:
        return _t(lang, "All your dishes are in stock.", "எல்லா உணவுகளும் ஸ்டாக்கில் உள்ளன.", "Unga ella dishes um stock la irukku.")
    n = len(rows)
    head = _t(lang, f"Dishes out of stock: {n}", f"ஸ்டாக்கில் இல்லாத உணவுகள்: {n}", f"Stock illadha dishes: {n}")
    if count:
        return head
    out = head + "\n" + _numbered([f"{p} - Rs.{_money(r)}" for p, r in rows[:50]])
    return out + (_t(lang, f"\n... and {n - 50} more", f"\n... மேலும் {n - 50}", f"\n... innum {n - 50} irukku") if n > 50 else "")


def post_saves(cur, lang: str, post: int | None = None) -> str:
    if post is not None:
        rows = _rows(cur, "SELECT COALESCE(m.saves, 0) FROM posts p LEFT JOIN feed_post_metrics m ON m.post_id = p.id WHERE p.id = %s", (post,))
        if not rows:
            return _t(lang, f"You have no post {post}.", f"உங்களிடம் போஸ்ட் {post} இல்லை.", f"Unga kitta post {post} illa.")
        k = int(rows[0][0])
        return _t(lang, f"Post {post} was saved {k} times.", f"போஸ்ட் {post} {k} முறை சேமிக்கப்பட்டது.", f"Post {post}: {k} thadava save aagirukku.")
    (n,), = _rows(cur, "SELECT COALESCE(SUM(m.saves), 0) FROM posts p JOIN feed_post_metrics m ON m.post_id = p.id")
    return _t(lang, f"Your posts were saved {int(n)} times in total.", f"உங்கள் போஸ்ட்கள் மொத்தம் {int(n)} முறை சேமிக்கப்பட்டன.",
              f"Unga posts motham {int(n)} thadava save aagirukku.")


def tips(cur, lang: str) -> str:
    """'business improve panna idea': only gaps that are really in the vendor's own data, never general advice."""
    (total, desc, zero, stock), = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(description IS NULL OR description = ''), 0), "
                                                    "COALESCE(SUM(price IS NULL OR price <= 0), 0), COALESCE(SUM(is_available = 0), 0) FROM menu_items")
    (live,), = _rows(cur, f"SELECT COUNT(*) FROM offers WHERE {OFFER_LIVE}")
    (posts,), = _rows(cur, "SELECT COUNT(*) FROM posts WHERE created_at >= NOW() - INTERVAL 30 DAY")
    out = []
    if not total:
        out.append(_t(lang, "Your menu is empty: add your dishes", "மெனு காலியாக உள்ளது: உணவுகளைச் சேருங்கள்", "Menu la dish edhuvum illa: dishes add pannunga"))
    if zero:
        out.append(_t(lang, f"{int(zero)} dishes have no price: set the price", f"{int(zero)} உணவுகளுக்கு விலை இல்லை: விலை போடுங்கள்", f"{int(zero)} dish ku vilai Rs.0: vilai podunga"))
    if desc:
        out.append(_t(lang, f"{int(desc)} dishes have no description: add a short one", f"{int(desc)} உணவுகளுக்கு விவரம் இல்லை: சிறு விவரம் சேருங்கள்", f"{int(desc)} dishes ku description illa: chinna description podunga"))
    if stock:
        out.append(_t(lang, f"{int(stock)} dishes are out of stock", f"{int(stock)} உணவுகள் ஸ்டாக்கில் இல்லை", f"{int(stock)} dishes stock la illa"))
    if not live:
        out.append(_t(lang, "No offer is running now: start one in the Ziddu app", "இப்போது ஆஃபர் எதுவும் இல்லை: Ziddu app-ல் தொடங்குங்கள்", "Ippo active offer illa: Ziddu app la onnu podunga"))
    if not posts:
        out.append(_t(lang, "No post in the last 30 days: put up a new one", "கடந்த 30 நாட்களில் போஸ்ட் இல்லை: புதியது போடுங்கள்", "Kadandha 30 naal la post edhuvum podala: pudhusa onnu podunga"))
    if not out:
        return _t(lang, "I found nothing missing in your menu, offers or posts.", "உங்கள் மெனு, ஆஃபர், போஸ்ட் எதிலும் குறை இல்லை.", "Unga menu, offers, posts la edhuvum missing illa.")
    return _t(lang, "From your own data, these can be improved:", "உங்கள் விவரங்களின்படி இவற்றை மேம்படுத்தலாம்:", "Unga data va paathu, idha ellam sari pannalaam:") + "\n" + _numbered(out)


def repeat_customers(cur, lang: str, cond: str | None, names: bool, label: str) -> str:
    """Customers with two or more paid bills. Names are never shown (privacy)."""
    where = f"payment_status IN ('paid', 'success') AND {cond or '1=1'}"
    (n,), = _rows(cur, f"SELECT COUNT(*) FROM (SELECT end_user_id FROM bills WHERE {where} AND end_user_id IS NOT NULL GROUP BY end_user_id HAVING COUNT(*) > 1) x")
    (k,), = _rows(cur, f"SELECT COUNT(*) FROM bills WHERE {where} AND end_user_id IS NULL")
    out = _t(lang, f"{label}: {n} customers bought more than once.", f"{label}: {n} வாடிக்கையாளர்கள் ஒன்றுக்கு மேற்பட்ட முறை வாங்கினார்கள்.",
             f"{label}: {n} customers onnu ku mela thadava vaangirukkanga.")
    if k:
        out += "\n" + _t(lang, f"({k} paid bills have no customer recorded.)", f"({k} பில்களில் வாடிக்கையாளர் பதிவாகவில்லை.)", f"({k} bills la customer yaaru nu record aagala.)")
    if names:
        out += "\n" + not_available(lang, "customer name")
    return out


def staff_paid_total(cur, lang: str, cond: str | None, label: str) -> str:
    (n, total), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(p.amount_paise), 0) / 100 FROM vendor_payments p WHERE p.status = 'paid' AND {cond or '1=1'}")
    if not n:
        return _t(lang, f"{label}: no staff payment is recorded. Payments made outside the app are not seen here.",
                  f"{label}: ஊழியர்களுக்கு பணம் கொடுத்த பதிவு இல்லை. App-க்கு வெளியே கொடுத்தது இங்கே தெரியாது.",
                  f"{label}: staff ku kaasu kudutha record illa. App ku veliya kuduthadhu inga theriyadhu.")
    return _t(lang, f"{label}: Rs.{_money(total)} paid to staff through Ziddu ({n} payments). Payments made outside the app are not seen here.",
              f"{label}: Ziddu மூலம் ஊழியர்களுக்கு ரூ.{_money(total)} கொடுக்கப்பட்டது ({n} முறை). App-க்கு வெளியே கொடுத்தது இங்கே தெரியாது.",
              f"{label}: staff ku Ziddu moolama Rs.{_money(total)} kuduthurukkeenga ({n} payments). App ku veliya kuduthadhu inga theriyadhu.")


# ---------------------------------------------------------------- business advice ("offer pottaa eppadi irukkum?")
_ADVICE_SKIP = {"offer", "offers", "discount", "potta", "pottaa", "pottal", "eppadi", "irukkum", "irukum", "podalama",
                "podalaama", "pannalam", "pannalaam", "sales", "kammiya", "increase", "should", "promote", "which", "dish",
                "item", "items", "enna", "ithai", "idhai", "this", "combo", "would", "about", "good", "idea", "better",
                "the", "for", "and", "you", "our", "how", "put", "run", "off", "kku", "ukku", "naa", "nan", "ena", "yen",
                "what", "kudutha", "kuduthaa", "kodutha", "panna", "pannaa", "irukku", "iruku", "boss", "bro", "namma"}


def _sold_per_item(cur, cond: str | None = None) -> dict[int, float]:
    where = "payment_status IN ('paid', 'success')" + (f" AND {cond}" if cond else "")
    qty: dict[int, float] = {}
    for (products,) in _rows(cur, f"SELECT products FROM bills WHERE {where}"):
        try:
            for p in json.loads(products or "[]"):
                qty[int(p.get("item_id"))] = qty.get(int(p.get("item_id")), 0) + float(p.get("quantity") or 0)
        except (ValueError, TypeError, AttributeError):
            continue
    return qty


def _by_name(menu: list[tuple[int, str]], qty: dict[int, float]) -> dict[str, list]:
    """dish name (lower case) -> [name as written, sold]: two menu rows with the same name are one dish."""
    out: dict[str, list] = {}
    for i, n in menu:
        k = n.strip().lower()
        row = out.setdefault(k, [n.strip(), 0.0])
        row[1] += qty.get(i, 0)
    return out


def _advice_dish(text: str, dishes: dict[str, list]) -> tuple[str, float] | None:
    """The dish the question names ("veg biryani ku offer ..."): the name matching the most asked words, then the
    best seller among those. None when no dish is named."""
    words = [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) >= 3 and w not in _ADVICE_SKIP]
    if not words:
        return None
    best, best_key = None, None
    for k, (name, q) in dishes.items():
        parts = re.findall(r"[a-z0-9]+", k)
        score = sum(1 for w in words if difflib.get_close_matches(w, parts, n=1, cutoff=0.8))
        if score and (best_key is None or (score, q) > best_key):
            best, best_key = (name, q), (score, q)
    return best


_CLEAN_NAME = re.compile(r"[A-Za-z][A-Za-z0-9 &'()-]{2,28}")


def business_advice(cur, text: str, lang: str, ctx_dish: str | None = None) -> tuple[str, str | None]:
    """A data-backed idea for 'what if I put an offer', 'sales kammiya enna pannalam', 'which dish should I promote':
    the best seller, the dishes that do not move, this month against last month - every figure from the bills - then
    the offer poster it suggests. -> (reply, dish the poster would be for)."""
    menu = [(int(i), n) for i, n in _rows(cur, "SELECT id, product_name FROM menu_items")]
    qty = _sold_per_item(cur)
    dishes = _by_name(menu, qty)
    ranked = sorted((v for v in dishes.values() if v[1] > 0), key=lambda v: v[1], reverse=True)
    if not menu:
        return _t(lang, "Your menu is empty, so there is nothing to suggest yet - add your dishes first.",
                  "உங்கள் மெனு காலியாக உள்ளது - முதலில் உணவுகளைச் சேர்க்கவும்.",
                  "Unga menu la innum dishes illa - mudhalla dishes add pannunga."), None
    if not ranked:
        dish = menu[0][1]
        return _t(lang, f"There are no paid bills yet, so I cannot see what sells. A launch offer is a good start - "
                        f"shall I make an offer poster for {dish}?",
                  f"இன்னும் பில்கள் இல்லை, எது விற்கிறது என்று தெரியவில்லை. ஒரு தொடக்க ஆஃபர் நல்ல ஆரம்பம் - {dish} க்கு ஆஃபர் போஸ்டர் போடலாமா?",
                  f"Innum bills edhuvum illa, edhu vikkudhu nu theriyala. Oru launch offer nalla start - {dish} ku offer poster podalama?"), dish
    top, top_q = ranked[0]
    unsold = [v[0] for v in dishes.values() if v[1] == 0]
    (tm,), = _rows(cur, "SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status IN ('paid', 'success') "
                        "AND created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')")
    (lm,), = _rows(cur, "SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status IN ('paid', 'success') "
                        "AND created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') "
                        "AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')")
    tm, lm = float(tm or 0), float(lm or 0)
    if lm > 0 and tm < lm:
        trend = _t(lang, f" This month so far: Rs.{_money(tm)}, against Rs.{_money(lm)} last month - a push will help.",
                   f" இந்த மாதம் இதுவரை ரூ.{_money(tm)}, கடந்த மாதம் ரூ.{_money(lm)} - கொஞ்சம் ஊக்கம் தேவை.",
                   f" Indha maasam ippo varaikkum Rs.{_money(tm)}, pona maasam Rs.{_money(lm)} - konjam boost thevai.")
    elif tm > 0 and tm >= lm:
        trend = _t(lang, f" This month is going well: Rs.{_money(tm)} so far (last month Rs.{_money(lm)}).",
                   f" இந்த மாதம் நன்றாகப் போகிறது: இதுவரை ரூ.{_money(tm)} (கடந்த மாதம் ரூ.{_money(lm)}).",
                   f" Indha maasam nalla pogudhu: ippo varaikkum Rs.{_money(tm)} (pona maasam Rs.{_money(lm)}).")
    else:
        trend = ""
    found = _advice_dish(text, dishes)
    if not found and ctx_dish:
        found = _advice_dish(ctx_dish, dishes)
    ask = lambda d: _t(lang, f" Shall I make an offer poster for {d} right now?", f" {d} க்கு இப்போதே ஆஃபர் போஸ்டர் போடலாமா?",
                       f" {d} ku ippove offer poster ready pannava?")
    if found:
        dish, q = found
        rank = 1 + sum(1 for n, x in ranked if x > q)
        if q and rank <= 3:
            body = _t(lang, f"Good idea! {dish} is already one of your top {rank if rank > 1 else ''} dishes - {q:g} sold. "
                            f"A small 10% offer on a popular dish brings even more orders.",
                      f"நல்ல யோசனை! {dish} ஏற்கனவே உங்கள் சிறந்த உணவுகளில் ஒன்று - {q:g} விற்பனை. பிரபலமான உணவுக்கு 10% போன்ற சிறிய ஆஃபர் இன்னும் அதிக ஆர்டர்கள் கொண்டு வரும்.",
                      f"Nalla idea boss! {dish} already unga top dishes la onnu - {q:g} vithurukku. Popular dish-ku 10% maadhiri chinna offer pottaa innum adhigam orders varum.").replace("top  dishes", "top dishes")
        elif q:
            body = _t(lang, f"{dish} has sold {q:g} so far (your best seller {top}: {top_q:g}). A 15-20% offer can lift it.",
                      f"{dish} இதுவரை {q:g} விற்பனை (உங்கள் சிறந்த உணவு {top}: {top_q:g}). 15-20% ஆஃபர் அதை உயர்த்தும்.",
                      f"{dish} ippo varaikkum {q:g} vithurukku (unga top dish {top}: {top_q:g}). 15-20% offer pottaa sales koodum.")
        else:
            body = _t(lang, f"{dish} has not sold yet. An offer, or a combo with your best seller {top}, gets customers to try it.",
                      f"{dish} இன்னும் விற்கவில்லை. ஒரு ஆஃபர், அல்லது உங்கள் சிறந்த உணவு {top} உடன் காம்போ போட்டால் வாடிக்கையாளர்கள் முயற்சி செய்வார்கள்.",
                      f"{dish} innum vikkala. Oru offer, illa unga top dish {top} oda combo pottaa customers try pannuvaanga.")
        return body + trend + ask(dish), dish
    slow = ""
    if unsold:
        few = ", ".join([n for n in unsold if _CLEAN_NAME.fullmatch(n)][:2])
        few = f" ({few}...)" if few else ""
        slow = _t(lang, f" {len(unsold)} dishes have not sold yet{few}.",
                  f" {len(unsold)} உணவுகள் இன்னும் விற்கவில்லை{few}.",
                  f" {len(unsold)} dishes innum vikkala{few}.")
    idea = _t(lang, f" Idea: a 10-15% offer on {top} brings regulars back more often"
                    + (", and a combo of " + top + " with a slow dish moves that one too." if unsold else "."),
              f" யோசனை: {top} க்கு 10-15% ஆஃபர் போட்டால் வாடிக்கையாளர்கள் அடிக்கடி வருவார்கள்"
              + (", மெதுவாக விற்கும் உணவுடன் காம்போ போட்டால் அதுவும் விற்கும்." if unsold else "."),
              f" Idea: {top} ku 10-15% offer pottaa regular customers innum adhigama varuvaanga"
              + ("; slow dish oda combo pottaa adhuvum move aagum." if unsold else "."))
    head = _t(lang, f"From your data: {top} is your star dish - {top_q:g} sold.",
              f"உங்கள் தரவின்படி: {top} தான் உங்கள் சிறந்த உணவு - {top_q:g} விற்பனை.",
              f"Unga data paatha: {top} dhaan unga star dish - {top_q:g} vithurukku.")
    return head + slow + trend + idea + ask(top), top


def business_facts(cur) -> tuple[str, set[float]]:
    """The Sales Manager's real figures for a 'how do I grow my business' answer the model words freely:
    -> (facts as plain lines, every number in them). Only bills / menu_items / vendor_reviews (the sales tables)."""
    menu = [(int(i), n) for i, n in _rows(cur, "SELECT id, product_name FROM menu_items")]
    dishes = _by_name(menu, _sold_per_item(cur))
    clean = [v for v in dishes.values() if _CLEAN_NAME.fullmatch(v[0].strip())]   # "3. Greek Burger" / "$" rows out
    ranked = sorted((v for v in clean if v[1] > 0), key=lambda v: v[1], reverse=True)
    unsold = [v[0] for v in clean if v[1] == 0]
    money = lambda sql: float(_rows(cur, sql)[0][0] or 0)
    paid = "payment_status IN ('paid', 'success')"
    tm = money(f"SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE {paid} "
               "AND created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')")
    lm = money(f"SELECT COALESCE(SUM(total_price), 0) FROM bills WHERE {paid} "
               "AND created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') "
               "AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')")
    (bills, avg), = _rows(cur, f"SELECT COUNT(*), COALESCE(AVG(total_price), 0) FROM bills WHERE {paid}")
    pending = int(_rows(cur, "SELECT COUNT(*) FROM bills WHERE payment_status = 'pending'")[0][0] or 0)
    hours = _rows(cur, f"SELECT HOUR(created_at), COUNT(*) FROM bills WHERE {paid} GROUP BY 1 ORDER BY 2 DESC LIMIT 1")
    days = _rows(cur, f"SELECT DAYNAME(created_at), COUNT(*) FROM bills WHERE {paid} GROUP BY 1 ORDER BY 2 DESC LIMIT 1")
    (rc, ra, bad), = _rows(cur, "SELECT COUNT(*), COALESCE(AVG(rating), 0), COALESCE(SUM(rating <= 2), 0) "
                                "FROM vendor_reviews WHERE is_hidden = 0")
    lines = [f"Dishes on the menu: {len(dishes)}"]
    if ranked:
        lines.append("Best sellers (quantity sold): " + ", ".join(f"{n} {q:g}" for n, q in ranked[:3]))
        if len(ranked) > 3:
            lines.append("Slow sellers, sold only a little (quantity sold): "
                         + ", ".join(f"{n} {q:g}" for n, q in ranked[3:][-4:]))
    if unsold:
        lines.append(f"Dishes never sold: {len(unsold)} (" + ", ".join(unsold[:4]) + ")")
    lines.append(f"Paid bills: {int(bills)}, average bill Rs.{_money(float(avg))}, pending bills: {pending}")
    lines.append(f"Sales this month so far Rs.{_money(tm)}, last month Rs.{_money(lm)}")
    if hours:
        lines.append(f"Busiest hour: {int(hours[0][0])}:00 ({int(hours[0][1])} bills)")
    if days:
        lines.append(f"Busiest day: {days[0][0]} ({int(days[0][1])} bills)")
    if rc:
        lines.append(f"Reviews: {int(rc)}, average rating {float(ra):.1f}, bad reviews (1-2 stars): {int(bad or 0)}")
    text = "\n".join(lines)
    nums = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    return text, nums


# ---------------------------------------------------------------- offer ideas (Personal Secretary)
def _clean_dish(name: str) -> str | None:
    """A menu name fit to say back ("Biryani. It's not accurate vi. But..." is test junk: skipped)."""
    n = re.sub(r"\s*[$₹]\s*$", "", (name or "").strip())
    if not n or len(n) > 40 or len(n.split()) > 4 or re.search(r"[.?!:,;]|#|\$", n) or n[0].islower():
        return None
    return n


def offer_ideas(cur) -> list[dict]:
    """Offer ideas from the Personal Secretary's own data (menu + offers), best first, one dish each:
    a dish whose offer just ended, a bestseller with no offer, the costliest dish, a dish never on offer.
    -> [{"dish", "pct", "why": (en, ta, tg)}]"""
    menu = _rows(cur, "SELECT id, product_name, price, COALESCE(is_bestseller, 0) FROM menu_items "
                      "WHERE COALESCE(is_available, 1) = 1 ORDER BY id")
    menu = [(int(i), _clean_dish(n), float(p or 0), int(b or 0)) for i, n, p, b in menu]
    menu = [m for m in menu if m[1]]
    if not menu:
        return []
    if not menu:
        return []
    live = {int(r[0] or 0) for r in _rows(cur, f"SELECT offer_target_id FROM offers WHERE offer_target_type = 'item' AND {OFFER_LIVE}")}
    live_cats = {int(r[0] or 0) for r in _rows(cur, f"SELECT offer_target_id FROM offers WHERE offer_target_type = 'category' AND {OFFER_LIVE}")}
    cat_of = {int(i): int(c or 0) for i, c in _rows(cur, "SELECT id, menu_category_id FROM menu_items")}
    live_names = {(n or "").strip().lower() for i, n, *_ in menu if i in live or cat_of.get(i) in live_cats}
    ever = {}
    for tid, val, otype, end in _rows(cur, f"SELECT offer_target_id, offer_value, offer_type, validity_to + {IST} FROM offers "
                                           f"WHERE offer_target_type = 'item' AND NOT {OFFER_LIVE} ORDER BY validity_to DESC"):
        try:
            v = json.loads(val or "{}")
            num = float(v.get("percentage") or v.get("value") or 0) if isinstance(v, dict) else float(v or 0)
        except (ValueError, TypeError):
            num = 0.0
        ever.setdefault(int(tid or 0), (num, otype, end))
    out, seen = [], set()

    def add(m, pct, why):
        if m[1].lower() in seen or m[1].strip().lower() in live_names:
            return
        seen.add(m[1].lower())
        out.append({"dish": m[1], "pct": int(pct), "why": why})

    for m in menu:                                     # an offer that just ended: run it again
        if m[0] in ever:
            val, otype, end = ever[m[0]]
            pct = val if otype == "percentage" and 5 <= val <= 30 else 15
            d = f"{end:%d %b}" if end else ""
            add(m, pct, (f"Your last offer on {m[1]} ended on {d}.", f"{m[1]} க்கு போட்ட ஆஃபர் {d} அன்று முடிஞ்சுது.",
                         f"{m[1]} ku potta offer {d} la mudinjuduchu."))
            break
    for m in menu:                                     # a bestseller with nothing running
        if m[3]:
            add(m, 10, (f"{m[1]} is marked as your bestseller.", f"{m[1]} உங்க பெஸ்ட்செல்லர்.", f"{m[1]} unga bestseller."))
            break
    for m in sorted(menu, key=lambda m: -m[2])[:1]:   # the costliest dish: an offer makes people try it
        add(m, 15, (f"{m[1]} is your costliest dish (Rs.{_money(m[2])}) - an offer gets people to try it.",
                    f"{m[1]} உங்க விலை அதிகமான டிஷ் (ரூ.{_money(m[2])}) - ஆஃபர் போட்டா நிறைய பேர் ட்ரை பண்ணுவாங்க.",
                    f"{m[1]} unga costly dish (Rs.{_money(m[2])}) - offer pottaa neraya per try pannuvaanga."))
    for m in menu:                                     # never on offer yet
        if m[0] not in ever:
            add(m, 10, (f"{m[1]} has never had an offer.", f"{m[1]} க்கு இதுவரை ஆஃபர் போட்டதில்லை.",
                        f"{m[1]} ku idhuvaraikkum offer pottadhe illa."))
            if len(out) >= 4:
                break
    return out[:4]


def salary_breakdown(cur, text: str, lang: str, cond: str | None, label: str, ctx: dict | None = None) -> str | None:
    """Detailed transparent salary & leave deduction breakdown for a staff member (or all monthly staff)."""
    staff = _staff(cur)
    if not staff:
        return _t(lang, "You have no staff.", "உங்களிடம் ஊழியர்கள் இல்லை.", "Unga kitta staff yaarum illa.")
    name = _named_staff(text, staff)
    if not name and ctx and ctx.get("person"):
        if any(s[1] == ctx["person"] for s in staff):
            name = ctx["person"]
    if name:
        people = [s for s in staff if s[1] == name]
        if ctx is not None:
            ctx["person"] = name
    else:
        people = [s for s in staff if s[5] is not None] or staff
    acond = (cond or "a.attendance_date >= DATE_FORMAT(CURDATE(), '%Y-%m-01')").replace("%", "%%")
    blocks = []
    for sid, n, role, stype, saltype, amount in people:
        leave_rows = _rows(cur, f"SELECT a.attendance_date, a.leave_reason FROM attendance a "
                                f"WHERE a.staff_id = %s AND a.is_leave = 1 AND {acond} ORDER BY a.attendance_date", (int(sid),))
        n_leave = len(leave_rows)
        dates = []
        for d, rsn in leave_rows:
            ds = f"{d:%d %b}" if hasattr(d, "strftime") else str(d)
            dates.append(f"{ds} ({rsn})" if rsn else ds)
        date_note = f" ({', '.join(dates)})" if dates else ""
        if amount is None:
            blocks.append(_t(lang,
                             f"Salary Breakdown - {n} ({role or '-'}) [{label}]: salary is not set.",
                             f"சம்பள விவரம் - {n} ({role or '-'}) [{label}]: சம்பளம் குறிக்கவில்லை.",
                             f"Salary Breakdown - {n} ({role or '-'}) [{label}]: salary set pannala."))
            continue
        base = float(amount)
        if saltype == "daily":
            pres = int(_rows(cur, f"SELECT COUNT(*) FROM attendance a WHERE a.staff_id = %s AND a.is_leave = 0 AND {acond}", (int(sid),))[0][0])
            net = round(base * pres, 2)
            blocks.append(_t(lang,
                             f"Salary Breakdown - {n} ({role or '-'}, Daily) [{label}]:\n"
                             f"1. Daily Rate: Rs.{_money(base)} / day\n"
                             f"2. Present / Leave Days: {pres} present, {n_leave} leave{date_note}\n"
                             f"3. Leave Deduction (Minus): - Rs.0 (paid per day worked)\n"
                             f"4. Net Payable Salary: Rs.{_money(net)}",
                             f"சம்பள விவரம் - {n} ({role or '-'}, தினசரி) [{label}]:\n"
                             f"1. நாள் சம்பளம்: ரூ.{_money(base)} / நாள்\n"
                             f"2. வருகை / விடுப்பு நாட்கள்: {pres} வருகை, {n_leave} விடுப்பு{date_note}\n"
                             f"3. விடுப்பு கழிவு (Minus): - ரூ.0 (வேலை செய்த நாட்களுக்கு மட்டுமே)\n"
                             f"4. நிகர சம்பளம் (Net Payable): ரூ.{_money(net)}",
                             f"Salary Breakdown - {n} ({role or '-'}, Daily) [{label}]:\n"
                             f"1. Daily Salary: Rs.{_money(base)} / naal\n"
                             f"2. Vandha / Leave Naal: {pres} vandha naal, {n_leave} leave{date_note}\n"
                             f"3. Leave Deduction (Minus): - Rs.0 (vela panna naal ku mattum)\n"
                             f"4. Net Payable Salary: Rs.{_money(net)}"))
            continue
        deduction = round((base / 30.0) * n_leave, 2)
        net = round(max(0.0, base - deduction), 2)
        blocks.append(_t(lang,
                         f"Salary Breakdown - {n} ({role or '-'}) [{label}]:\n"
                         f"1. Base Monthly Salary: Rs.{_money(base)}\n"
                         f"2. Leave / Absent Days: {n_leave} days{date_note}\n"
                         f"3. Leave Deduction (Minus): - Rs.{_money(deduction)} (Rs.{_money(base)} / 30 x {n_leave})\n"
                         f"4. Net Payable Salary: Rs.{_money(net)}",
                         f"சம்பள விவரம் - {n} ({role or '-'}) [{label}]:\n"
                         f"1. அடிப்படை மாத சம்பளம்: ரூ.{_money(base)}\n"
                         f"2. விடுப்பு / வராத நாட்கள்: {n_leave} நாட்கள்{date_note}\n"
                         f"3. விடுப்பு கழிவு (Minus): - ரூ.{_money(deduction)} (ரூ.{_money(base)} / 30 x {n_leave})\n"
                         f"4. நிகர சம்பளம் (Net Payable): ரூ.{_money(net)}",
                         f"Salary Breakdown - {n} ({role or '-'}) [{label}]:\n"
                         f"1. Base Monthly Salary: Rs.{_money(base)}\n"
                         f"2. Leave / Absent Days: {n_leave} naal{date_note}\n"
                         f"3. Leave Deduction (Minus): - Rs.{_money(deduction)} (Rs.{_money(base)} / 30 x {n_leave})\n"
                         f"4. Net Payable Salary: Rs.{_money(net)}"))
    return "\n\n".join(blocks)


def feedback_reply(cur, lang: str, cond: str | None = None) -> str:
    """Admin Manager: fetch recent customer reviews and draft polite Tanglish & Tamil reply suggestions."""
    where = "is_hidden = 0" + (f" AND {cond}" if cond else "")
    rows = _rows(cur, f"SELECT rating, comment, created_at FROM vendor_reviews WHERE {where} ORDER BY created_at DESC LIMIT 5")
    note = ""
    if not rows and cond:
        rows = _rows(cur, "SELECT rating, comment, created_at FROM vendor_reviews WHERE is_hidden = 0 ORDER BY created_at DESC LIMIT 5")
        if rows:
            note = _t(lang,
                      "No reviews were posted in that period; here are reply drafts for your latest reviews:\n\n",
                      "அந்தக் காலத்தில் புதிய ரிவ்யூ இல்லை; சமீபத்திய ரிவ்யூக்களுக்கான பதில் பரிந்துரைகள்:\n\n",
                      "Andha time la puthu review illa; kadaisi reviews ku reply suggestions:\n\n")
    if not rows:
        return _t(lang,
                  "No customer reviews found yet. Ready-to-use reply templates:\n"
                  "1. Positive Review (4-5 stars):\n"
                  "   - Tanglish: \"Romba nandri! Unga positive feedback engalukku romba sandhosham. Seekiram thirumba vaanga!\"\n"
                  "   - Tamil: \"மிக்க நன்றி! உங்கள் நல்ல கருத்துக்கு மனமார்ந்த நன்றி. மீண்டும் எங்கள் கடைக்கு வாருங்கள்!\"\n"
                  "2. Low Rating (1-3 stars):\n"
                  "   - Tanglish: \"Mannikkavum, unga experience nalla illadhadhukku varundhurom. Idha udane sari pannurom — adutha thadavai best service tharom!\"\n"
                  "   - Tamil: \"மன்னிக்கவும்! உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு வருந்துகிறோம். இதை உடனே சரிசெய்கிறோம் — அடுத்த முறை சிறந்த சேவை தருவோம்!\"",
                  "இதுவரை வாடிக்கையாளர் ரிவ்யூ எதுவும் இல்லை. தயார் பதில் மாதிரிகள்:\n"
                  "1. நல்ல ரிவ்யூ (4-5 ஸ்டார்):\n"
                  "   - தமிழ்: \"மிக்க நன்றி! உங்கள் நல்ல கருத்துக்கு மனமார்ந்த நன்றி. மீண்டும் எங்கள் கடைக்கு வாருங்கள்!\"\n"
                  "   - Tanglish: \"Romba nandri! Unga positive feedback engalukku romba sandhosham. Seekiram thirumba vaanga!\"\n"
                  "2. குறைந்த ரிவ்யூ (1-3 ஸ்டார்):\n"
                  "   - தமிழ்: \"மன்னிக்கவும்! உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு வருந்துகிறோம். இதை உடனே சரிசெய்கிறோம் — அடுத்த முறை சிறந்த சேவை தருவோம்!\"\n"
                  "   - Tanglish: \"Mannikkavum, unga experience nalla illadhadhukku varundhurom. Idha udane sari pannurom — adutha thadavai best service tharom!\"",
                  "Innum customer reviews edhuvum illa. Ready-to-use reply templates:\n"
                  "1. Positive Review (4-5 star):\n"
                  "   - Tanglish: \"Romba nandri! Unga positive feedback engalukku romba sandhosham. Seekiram thirumba vaanga!\"\n"
                  "   - Tamil: \"மிக்க நன்றி! உங்கள் நல்ல கருத்துக்கு மனமார்ந்த நன்றி. மீண்டும் எங்கள் கடைக்கு வாருங்கள்!\"\n"
                  "2. Low Rating (1-3 star):\n"
                  "   - Tanglish: \"Mannikkavum, unga experience nalla illadhadhukku varundhurom. Idha udane sari pannurom — adutha thadavai best service tharom!\"\n"
                  "   - Tamil: \"மன்னிக்கவும்! உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு வருந்துகிறோம். இதை உடனே சரிசெய்கிறோம் — அடுத்த முறை சிறந்த சேவை தருவோம்!\"")
    items = []
    for idx, (rating, comment, created) in enumerate(rows, 1):
        r = int(rating or 0)
        c_txt = (comment or "").strip() or "-"
        d_str = f"{created:%d %b %Y}" if hasattr(created, "strftime") else str(created or "")
        if r >= 4:
            tg_reply = "Romba nandri! Unga positive feedback engalukku romba sandhosham. Seekiram thirumba vaanga!"
            ta_reply = "மிக்க நன்றி! உங்கள் நல்ல கருத்துக்கு எங்கள் மனமார்ந்த நன்றி. மீண்டும் எங்கள் கடைக்கு வாருங்கள்!"
        else:
            tg_reply = "Mannikkavum, unga experience nalla illadhadhukku varundhurom. Idha udane sari pannurom — adutha thadavai kandippa best service tharom!"
            ta_reply = "மன்னிக்கவும்! உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு வருந்துகிறோம். இதை உடனே சரிசெய்கிறோம் — அடுத்த முறை கண்டிப்பாக சிறந்த சேவை தருவோம்!"
        items.append(
            f"{idx}. {r}/5 star ({d_str}): \"{c_txt}\"\n"
            f"   - Tanglish Reply: \"{tg_reply}\"\n"
            f"   - Tamil Reply: \"{ta_reply}\""
        )
    head = _t(lang,
              f"Suggested replies for recent customer reviews ({len(rows)}):",
              f"சமீபத்திய வாடிக்கையாளர் ரிவ்யூக்களுக்கான பதில் பரிந்துரைகள் ({len(rows)}):",
              f"Customer reviews ku reply suggestions ({len(rows)}):")
    return note + head + "\n" + "\n".join(items)


def reviews_summary(cur, lang: str, cond: str | None = None) -> str:
    """Admin Manager: analyze customer reviews and summarize positives and actual complaints mildly."""
    where = "is_hidden = 0" + (f" AND {cond}" if cond else "")
    rows = _rows(cur, f"SELECT rating, comment, created_at FROM vendor_reviews WHERE {where} ORDER BY created_at DESC")
    total = len(rows)
    if total == 0:
        return _t(lang,
                  "No customer reviews have been received yet (0 reviews).",
                  "இதுவரை வாடிக்கையாளர் ஃபீட்பேக் எதுவும் பதிவாகவில்லை (0 ரிவ்யூஸ்).",
                  "Idhuvaraikkum customer feedback edhuvum varala boss (0 reviews).")
    pos = [r for r in rows if int(r[0] or 0) >= 4]
    low = [r for r in rows if int(r[0] or 0) <= 3]
    pos_notes = [str(r[1]).strip() for r in pos if (r[1] or "").strip()][:2]
    low_notes = [str(r[1]).strip() for r in low if (r[1] or "").strip()][:2]
    if not low:
        pos_str = f" ({'; '.join(pos_notes)})" if pos_notes else ""
        return _t(lang,
                  f"Total {total} customer reviews received — all {len(pos)} are positive (4-5 stars){pos_str}. Keep up the great work!",
                  f"மொத்தம் {total} கஸ்டமர் ஃபீட்பேக் கொடுத்திருக்காங்க பாஸ். எல்லாமே நல்ல ரிவ்யூஸ் தான்{pos_str}. இதே மாதிரி தொடரலாம்!",
                  f"Motham {total} customer feedback kuduthurukkaanga boss. Ellame nalla reviews dhaan{pos_str}. Idhe maadhiri continue pannalam!")
    comp_txt = "; ".join(low_notes) if low_notes else _t(
        lang, f"{len(low)} rating(s) of 3 stars or below", f"{len(low)} பேர் 3 ஸ்டார் அல்லது குறைவாக கொடுத்திருக்காங்க",
        f"{len(low)} per 3 star illa adhu kulla kuduthurukkaanga")
    return _t(lang,
              f"Total {total} customer reviews received ({len(pos)} positive, {len(low)} need attention). "
              f"Most feedback is good, while {len(low)} review(s) noted: {comp_txt}. "
              f"Let's gently check with the kitchen/team and fine-tune that!",
              f"மொத்தம் {total} கஸ்டமர் ஃபீட்பேக் கொடுத்திருக்காங்க பாஸ் ({len(pos)} நல்ல ரிவ்யூஸ், {len(low)} கவனிக்க வேண்டியவை). "
              f"பெரும்பாலான ரிவ்யூஸ் நல்லாதான் இருக்கு. ஆனா {comp_txt} பற்றி சொல்லிருக்காங்க. "
              f"குக்-கிட்ட / டீம்-கிட்ட பேசி அதை மட்டும் கொஞ்சம் செக் பண்ணிக்கலாம் பாஸ்!",
              f"Motham {total} customer feedback kuduthurukkaanga boss ({len(pos)} positive, {len(low)} check pannanum). "
              f"Perumbaalaana reviews nalladhaan irukku. Aana {comp_txt} nu sollirukkaanga. "
              f"Cook-kitta / team-kitta pesi adha mattum konjam check pannikkalam boss!")


def shop_ratings(cur, lang: str) -> str:
    """Admin Manager: separate Overall Rating (all-time) and Today's Average Rating (with today's count)."""
    o_cnt, o_avg = _rows(cur, "SELECT COUNT(*), ROUND(COALESCE(AVG(rating), 0), 2) FROM vendor_reviews WHERE is_hidden = 0")[0]
    t_cnt, t_avg = _rows(cur, "SELECT COUNT(*), ROUND(COALESCE(AVG(rating), 0), 2) FROM vendor_reviews WHERE is_hidden = 0 AND DATE(created_at) = CURDATE()")[0]
    o_cnt, t_cnt = int(o_cnt or 0), int(t_cnt or 0)
    o_avg_str = f"{float(o_avg):.2f}/5" if o_cnt else _t(lang, "No ratings yet", "இன்னும் ரேட்டிங் இல்லை", "Innum rating illa")
    t_avg_str = f"{float(t_avg):.2f}/5" if t_cnt else _t(lang, "No ratings today", "இன்று ரேட்டிங் இல்லை", "Inniku rating illa")
    return _t(lang,
              f"Overall Rating: {o_avg_str} ({o_cnt} total ratings)\nToday's Average Rating: {t_avg_str} ({t_cnt} ratings today)",
              f"ஒட்டுமொத்த ரேட்டிங் (Overall): {o_avg_str} (மொத்தம் {o_cnt} ரேட்டிங்ஸ்)\nஇன்றைய சராசரி ரேட்டிங் (Today): {t_avg_str} (இன்று {t_cnt} ரேட்டிங்ஸ்)",
              f"Overall Rating: {o_avg_str} (motham {o_cnt} ratings)\nToday's Average Rating: {t_avg_str} (inniku {t_cnt} ratings)")


def bill_priority(cur, lang: str) -> str:
    """Accounts Manager: rank pending bills from highest amount / oldest date to lowest, highlighting top priority."""
    cnt, total_amt = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status = 'pending'")[0]
    cnt = int(cnt or 0)
    total_amt = float(total_amt or 0)
    if cnt == 0:
        return _t(lang,
                  "No pending bills right now (0 pending bills, Rs.0). All payments are clear!",
                  "நிலுவை பில்கள் எதுவும் இல்லை (0 பில்கள், ரூ.0). அனைத்தும் செலுத்தப்பட்டுவிட்டன!",
                  "Pending bills edhuvum illa (0 pending bills, Rs.0). Ellam clear ah irukku!")
    rows = _rows(cur, "SELECT id, total_price, COALESCE(order_source, '-'), created_at FROM bills "
                      "WHERE payment_status = 'pending' ORDER BY total_price DESC, created_at ASC LIMIT 20")
    top_id, top_amt, top_src, top_dt = rows[0]
    top_d = f"{top_dt:%d %b %Y}" if hasattr(top_dt, "strftime") else str(top_dt or "")
    lines = []
    for idx, (bid, amt, src, dt_val) in enumerate(rows, 1):
        ds = f"{dt_val:%d %b %Y}" if hasattr(dt_val, "strftime") else str(dt_val or "")
        tag = " [TOP PRIORITY]" if idx == 1 else ""
        lines.append(f"{idx}. Bill #{bid} - Rs.{_money(amt)} ({src}, {ds}){tag}")
    return _t(lang,
              f"Pending Bills Priority & Expense Alert:\n"
              f"- Top Priority (Pay First): Bill #{top_id} - Rs.{_money(top_amt)} ({top_src}, {top_d})\n"
              f"- Total Pending: {cnt} bills, Rs.{_money(total_amt)}\n\n"
              f"Priority Order (Highest Amount & Oldest First):\n" + "\n".join(lines),
              f"நிலுவை பில்கள் முன்னுரிமை & செலவு எச்சரிக்கை:\n"
              f"- முதலில் கட்ட வேண்டியது (Top Priority): பில் #{top_id} - ரூ.{_money(top_amt)} ({top_src}, {top_d})\n"
              f"- மொத்த நிலுவை: {cnt} பில்கள், ரூ.{_money(total_amt)}\n\n"
              f"முன்னுரிமை வரிசை (அதிக தொகை & பழைய தேதி முதலில்):\n" + "\n".join(lines),
              f"Pending Bills Priority & Expense Alert:\n"
              f"- Top Priority (First kattanum): Bill #{top_id} - Rs.{_money(top_amt)} ({top_src}, {top_d})\n"
              f"- Total Pending: {cnt} bills, Rs.{_money(total_amt)}\n\n"
              f"Priority List (Adhiga amount & pazhaya date mudhal):\n" + "\n".join(lines))


def priority_plan(cur, lang: str) -> tuple[str, str]:
    """Personal Secretary: analyze all 4 departments and return a Top-3 Priority Action Plan + top dish for 'sari pannu'."""
    b_cnt, b_tot = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE DATE(created_at) = CURDATE() AND payment_status IN ('paid','success')")[0]
    pend_cnt, pend_tot = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status = 'pending'")[0]
    att_leave = _rows(cur, "SELECT COALESCE(SUM(is_leave = 1), 0) FROM attendance WHERE attendance_date = CURDATE()")[0][0]
    open_jobs = _rows(cur, "SELECT COUNT(*) FROM hiring_posts WHERE is_jobavailable = 1")[0][0]
    act_offers = _rows(cur, "SELECT COUNT(*) FROM offers WHERE validity_to >= NOW()")[0][0]
    rev_cnt, avg_rat = _rows(cur, "SELECT COUNT(*), ROUND(COALESCE(AVG(rating), 0), 2) FROM vendor_reviews WHERE is_hidden = 0")[0]
    top_row = _rows(cur, "SELECT product_name FROM menu_items WHERE is_available = 1 ORDER BY is_bestseller DESC, id ASC LIMIT 1")
    top_dish = top_row[0][0] if top_row else "Chicken biriyani"
    out = _t(lang,
             f"Top 3 Priority Action Plan:\n"
             f"1. Marketing & Sales: Today {int(b_cnt)} bills (Rs.{_money(b_tot)}), {int(act_offers)} active offers — promote {top_dish} with a 15% Off offer poster.\n"
             f"2. HR & Staffing: {int(att_leave)} staff on leave today, {int(open_jobs)} open job posts — review applicants or update shift coverage.\n"
             f"3. Accounts & Reviews: Collect {int(pend_cnt)} pending bills (Rs.{_money(pend_tot)}) and reply to {int(rev_cnt)} customer reviews (avg {avg_rat}/5).\n"
             f"Next Step: Shall I create a 15% Off offer poster for {top_dish} now? (Say 'sari pannu' or 'Yes')",
             f"முதன்மை 3 செயல் திட்டம் (Top 3 Priority Action Plan):\n"
             f"1. மார்க்கெட்டிங் & விற்பனை: இன்று {int(b_cnt)} பில்கள் (ரூ.{_money(b_tot)}), {int(act_offers)} செயலில் உள்ள ஆஃபர்கள் — {top_dish}-க்கு 15% ஆஃபர் போஸ்டர் போடுங்கள்.\n"
             f"2. HR & பணியாளர்கள்: இன்று {int(att_leave)} பேர் விடுப்பு, {int(open_jobs)} காலிப் பணியிடங்கள் — விண்ணப்பதாரர்களைப் பாருங்கள்.\n"
             f"3. கணக்கு & ரிவ்யூ: {int(pend_cnt)} நிலுவை பில்கள் (ரூ.{_money(pend_tot)}) வசூலித்து, {int(rev_cnt)} ரிவ்யூக்களுக்கு (சராசரி {avg_rat}/5) பதில் அளியுங்கள்.\n"
             f"அடுத்த படி: {top_dish}-க்கு 15% ஆஃபர் போஸ்டர் இப்போதே உருவாக்கவா? ('sari pannu' அல்லது 'ஆம்' சொல்லுங்கள்)",
             f"Top 3 Priority Action Plan boss:\n"
             f"1. Marketing & Sales: Inniku {int(b_cnt)} bills (Rs.{_money(b_tot)}), {int(act_offers)} active offers — {top_dish} ku 15% Off offer poster podunga.\n"
             f"2. HR & Staffing: Inniku {int(att_leave)} per leave, {int(open_jobs)} open jobs — applicants ah paarunga.\n"
             f"3. Accounts & Reviews: {int(pend_cnt)} pending bills (Rs.{_money(pend_tot)}) follow-up pannunga, {int(rev_cnt)} reviews (avg {avg_rat}/5) ku reply podunga.\n"
             f"Next Step: {top_dish} ku 15% Off offer poster ippo create pannava? ('sari pannu' illa 'Yes' sollunga)")
    return out, top_dish


def risk_radar(cur, lang: str) -> str:
    """Personal Secretary: scan ziddu_db across all departments for operational risks and pair each with a fix."""
    risks_en, risks_ta, risks_tg = [], [], []
    b_cnt, b_tot = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE DATE(created_at) = CURDATE() AND payment_status IN ('paid','success')")[0]
    avg_day = float(_rows(cur, "SELECT COALESCE(AVG(d_tot), 0) FROM (SELECT DATE(created_at) d, SUM(total_price) d_tot FROM bills WHERE payment_status IN ('paid','success') AND created_at >= CURDATE() - INTERVAL 7 DAY GROUP BY DATE(created_at)) t")[0][0] or 0)
    if int(b_cnt) == 0 or (avg_day > 0 and float(b_tot) < avg_day * 0.5):
        risks_en.append(f"Low Sales Alert: Today's sales are Rs.{_money(b_tot)} (7-day avg Rs.{_money(avg_day)}/day). Fix: Launch a 15% Off offer poster on your top dish.")
        risks_ta.append(f"குறைந்த விற்பனை எச்சரிக்கை: இன்று ரூ.{_money(b_tot)} (7-நாள் சராசரி ரூ.{_money(avg_day)}). தீர்வு: முக்கிய உணவுக்கு 15% ஆஃபர் போஸ்டர் போடுங்கள்.")
        risks_tg.append(f"Low Sales Alert: Inniku sales Rs.{_money(b_tot)} (7-day avg Rs.{_money(avg_day)}). Fix: Top dish ku 15% Off offer poster podunga.")

    abs_rows = _rows(cur, "SELECT COALESCE(e.name, s.role), COUNT(*) AS c FROM attendance a JOIN staff s ON s.id = a.staff_id "
                          "LEFT JOIN employees e ON e.id = s.employee_id WHERE a.is_leave = 1 AND a.attendance_date >= CURDATE() - INTERVAL 30 DAY "
                          "GROUP BY a.staff_id, e.name, s.role HAVING COUNT(*) >= 2 ORDER BY c DESC LIMIT 3")
    if abs_rows:
        who = ", ".join(f"{n} ({int(c)}d)" for n, c in abs_rows)
        risks_en.append(f"Frequent Staff Absences (30d): {who}. Fix: Check backup shift coverage in HR.")
        risks_ta.append(f"அடிக்கடி விடுப்பு எடுப்பவர்கள் (30 நாட்கள்): {who}. தீர்வு: HR-ல் மாற்று ஷிப்ட் ஏற்பாடு செய்யுங்கள்.")
        risks_tg.append(f"Frequent Staff Leaves (30d): {who}. Fix: HR la backup shift arrange pannunga.")

    exp_cnt = int(_rows(cur, "SELECT COUNT(*) FROM offers WHERE validity_to BETWEEN NOW() AND NOW() + INTERVAL 3 DAY")[0][0] or 0)
    act_cnt = int(_rows(cur, "SELECT COUNT(*) FROM offers WHERE validity_to >= NOW()")[0][0] or 0)
    if exp_cnt > 0 or act_cnt == 0:
        risks_en.append(f"Offer Gap: {exp_cnt} offers expiring within 3 days, {act_cnt} active offers. Fix: Create or renew an offer campaign.")
        risks_ta.append(f"ஆஃபர் எச்சரிக்கை: {exp_cnt} ஆஃபர்கள் 3 நாட்களில் முடிகின்றன (செயலில்: {act_cnt}). தீர்வு: புதிய ஆஃபர் உருவாக்குங்கள்.")
        risks_tg.append(f"Offer Alert: {exp_cnt} offers 3 naal la expire aagudhu (active: {act_cnt}). Fix: Puthu offer renew/create pannunga.")

    pend_cnt, pend_tot = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status = 'pending'")[0]
    if int(pend_cnt) > 0:
        risks_en.append(f"Pending Bills Risk: {int(pend_cnt)} unpaid bills totaling Rs.{_money(pend_tot)}. Fix: Prioritize collecting the largest pending bill first.")
        risks_ta.append(f"நிலுவை பில் எச்சரிக்கை: {int(pend_cnt)} பில்கள் (ரூ.{_money(pend_tot)}) நிலுவையில் உள்ளன. தீர்வு: பெரிய தொகை பில்லை முதலில் வசூலிக்கவும்.")
        risks_tg.append(f"Pending Bills Risk: {int(pend_cnt)} pending bills (Rs.{_money(pend_tot)}). Fix: Periya pending bill ah first collect pannunga.")

    bad_cnt = int(_rows(cur, "SELECT COUNT(*) FROM vendor_reviews WHERE is_hidden = 0 AND rating <= 2")[0][0] or 0)
    if bad_cnt > 0:
        risks_en.append(f"Negative Reviews Alert: {bad_cnt} low-rated reviews (<=2 stars). Fix: Send an empathetic apology reply in Admin Manager.")
        risks_ta.append(f"குறைந்த மதிப்பீடு எச்சரிக்கை: {bad_cnt} மோசமான ரிவ்யூக்கள் (<=2 ஸ்டார்). தீர்வு: Admin Manager-ல் உடனே மன்னிப்புப் பதில் அனுப்புங்கள்.")
        risks_tg.append(f"Negative Reviews Alert: {bad_cnt} low reviews (<=2 stars). Fix: Admin Manager la udane polite apology reply anuppunga.")

    if not risks_en:
        return _t(lang, "Risk Radar: All clear! No operational risks detected right now.",
                  "ரிஸ்க் ரேடார்: எல்லாம் நன்றாக உள்ளது! எந்தப் பிரச்சனையும் இல்லை.",
                  "Risk Radar: Ellam clear boss! Ippo endha problem-um illa.")
    en_txt = "Risk & Anomaly Radar:\n" + _numbered(risks_en)
    ta_txt = "ரிஸ்க் & பிரச்சனை எச்சரிக்கைகள்:\n" + _numbered(risks_ta)
    tg_txt = "Risk & Anomaly Radar:\n" + _numbered(risks_tg)
    return _t(lang, en_txt, ta_txt, tg_txt)


def expenses_summary(cur, lang: str) -> str:
    """Accounts Manager: pending bills, supplier/Ziddu payouts, and staff salary expenses summary."""
    pend_cnt, pend_tot = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status = 'pending'")[0]
    (staff_paid,) = _rows(cur, "SELECT COALESCE(SUM(amount_paise), 0) / 100 FROM vendor_payments WHERE status = 'paid'")[0]
    (sub_paid,) = _rows(cur, "SELECT COALESCE(SUM(amount_paise), 0) / 100 FROM vendor_subscription_payment_history WHERE status = 'paid'")[0]
    sal_rows = _rows(cur, "SELECT COALESCE(salary_type, '-'), COUNT(*), COALESCE(SUM(salary_amount), 0) FROM staff GROUP BY salary_type ORDER BY salary_type")
    sal_txt = ", ".join(f"{t}: {int(n)} staff (Rs.{_money(s)})" for t, n, s in sal_rows) if sal_rows else "0 staff"
    return _t(lang,
              f"Expenses & Outgoing Summary:\n"
              f"1. Pending Bills: {int(pend_cnt)} unpaid bills (Rs.{_money(pend_tot)})\n"
              f"2. Staff & Supplier Payouts (via Ziddu): Rs.{_money(staff_paid)}\n"
              f"3. Subscription Payments: Rs.{_money(sub_paid)}\n"
              f"4. Staff Salary Payroll: {sal_txt}",
              f"செலவுகள் & நிலுவை சுருக்கம்:\n"
              f"1. நிலுவை பில்கள்: {int(pend_cnt)} பில்கள் (ரூ.{_money(pend_tot)})\n"
              f"2. ஊழியர் & சப்ளையர் கட்டணங்கள் (Ziddu): ரூ.{_money(staff_paid)}\n"
              f"3. சந்தா கட்டணங்கள்: ரூ.{_money(sub_paid)}\n"
              f"4. ஊழியர் சம்பள அமைப்பு: {sal_txt}",
              f"Expenses & Outgoing Summary:\n"
              f"1. Pending Bills: {int(pend_cnt)} unpaid bills (Rs.{_money(pend_tot)})\n"
              f"2. Staff & Payouts (Ziddu moolama): Rs.{_money(staff_paid)}\n"
              f"3. Subscription Payments: Rs.{_money(sub_paid)}\n"
              f"4. Staff Salary Payroll: {sal_txt}")


def how_to_check(lang: str, role: str) -> str:
    """Explain how to query this tab with 3 concrete examples."""
    if role == "accounting":
        return _t(lang,
                  "You can check bills, walk-ins, orders, and payouts like this:\n"
                  "1. \"pending bills-la edhu first kattanum?\" (pending bill priority)\n"
                  "2. \"inniku sales evlo?\" or \"cash vs upi evlo?\" (daily billing & collections)\n"
                  "3. \"walk-ins evlo?\" or \"staff salary due evlo?\" (walk-ins & payouts)",
                  "பில்கள், நேரில் வந்தவர்கள், ஆர்டர்கள் மற்றும் கட்டணங்களை இப்படிப் பார்க்கலாம்:\n"
                  "1. \"நிலுவை பில்கள் எவ்வளவு?\" (pending bills)\n"
                  "2. \"இன்னைக்கு சேல்ஸ் எவ்வளவு?\" அல்லது \"cash vs upi எவ்வளவு?\"\n"
                  "3. \"நேரில் வந்தவர்கள் எத்தனை பேர்?\" அல்லது \"சம்பள பாக்கி எவ்வளவு?\"",
                  "Bills, walk-ins, orders, payouts ellam ipdi kekkalam:\n"
                  "1. \"pending bills-la edhu first kattanum?\" (pending bills priority)\n"
                  "2. \"inniku sales evlo?\" illa \"cash vs upi evlo?\" (billing & collections)\n"
                  "3. \"walk-ins evlo?\" illa \"staff salary due evlo?\" (walk-ins & payouts)")
    return help_text(lang, role)



