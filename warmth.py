"""A warm, business-partner voice on top of the exact answers.

The fixed answers (qa_handlers / intents) state the facts. This module adds what a trusted partner would say next:
the one insight that matters (a comparison, the overall total, the best dish, what is missing) and ONE helpful
next step. Every figure here is read from ziddu_db through the agent's own scoped cursor (only that manager's
tables), so nothing is invented and no data crosses roles.

Each builder returns a Warm (or None): `extra(lang)` is the text added after the answer, and `next` is the action a
plain "yes" will run: {"role": <manager that does it>, "do": {lang: command}}. Builders never raise into the
chat: secretary.py wraps them.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

EN, TA, TG = "en", "ta", "tanglish"


def _t(lang: str, en: str, ta: str, tg: str) -> str:
    return {EN: en, TA: ta, TG: tg}.get(lang, en)


def _money(v) -> str:
    v = float(v or 0)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def _rows(cur, sql: str, args=None):
    cur.execute(sql, args) if args else cur.execute(sql)
    return cur.fetchall()


@dataclass
class Warm:
    extra: Callable[[str], str]
    next: dict | None = field(default=None)


PAID = "payment_status IN ('paid', 'success')"

# the commands a "yes" runs (each one starts an existing, tested flow; nothing is saved without its own Yes / No)
OFFER_POSTER = {"role": "secretary", "do": {EN: "create an offer poster", TG: "offer poster create pannu",
                                            TA: "offer poster create pannu"}}
MARK_LEAVE = {"role": "hr", "do": {EN: "mark leave", TG: "leave mark pannu", TA: "leave mark pannu"}}
PENDING_LIST = {"role": "accounting", "do": {EN: "show pending bills list", TG: "pending bills enna enna",
                                             TA: "pending bills enna enna"}}
PROFILE_CHECK = {"role": "admin", "do": {EN: "profile status", TG: "profile status", TA: "profile status"}}


# ------------------------------------------------------------------ sales
def _top_menu_dish(cur, cond: str = "") -> tuple[str, float] | None:
    """The best-selling dish that is still on the menu (paid bills), or None."""
    qty: dict[int, float] = {}
    for (products,) in _rows(cur, f"SELECT products FROM bills WHERE {PAID}{' AND ' + cond if cond else ''}"):
        try:
            for p in json.loads(products or "[]"):
                i = int(p.get("item_id"))
                qty[i] = qty.get(i, 0) + float(p.get("quantity") or 0)
        except (ValueError, TypeError, AttributeError):
            continue
    names = {i: n for i, n in _rows(cur, "SELECT id, product_name FROM menu_items")}
    ranked = [(names[i], q) for i, q in sorted(qty.items(), key=lambda kv: kv[1], reverse=True) if i in names]
    return ranked[0] if ranked else None


def _totals(cur, cond: str = "") -> tuple[int, float]:
    (n, s), = _rows(cur, f"SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE {PAID}"
                         f"{' AND ' + cond if cond else ''}")
    return int(n or 0), float(s or 0)


_OTHER_FILTER = re.compile(r"order_source|payment_method|total_price\s*[<>=]|guests|item_id|products|payment_status\s*=",
                           re.I)
_TODAY = re.compile(r"DATE\(created_at\)\s*=\s*CURDATE\(\)(?!\s*-)", re.I)


def sales_total(cur, sql: str, bills, total) -> Warm | None:
    """After 'inniku sales evlo' / 'total sales': overall picture, best dish, comparison, and an offer-poster idea."""
    where = (re.search(r"\bWHERE\b(.*)", sql or "", re.I | re.S) or [None, ""])[1]
    if _OTHER_FILTER.search(where):              # "1000 ku mela bills", "UPI la evlo": a narrow question, answer only
        return None
    b, t = int(float(bills or 0)), float(total or 0)
    all_time = "created_at" not in where
    today = bool(_TODAY.search(where))
    an, at = _totals(cur)
    top = _top_menu_dish(cur)
    dish = (lambda lg: _t(lg, f" Your top-selling dish is {top[0]}: {top[1]:g} sold.",
                          f" அதிகம் விற்ற உணவு {top[0]}: {top[1]:g} விற்பனை.",
                          f" Top-selling dish {top[0]}: {top[1]:g} vithurukku.")) if top else (lambda lg: "")
    boost = lambda lg: _t(lg, " Shall we put up an offer poster to boost sales?",
                          " விற்பனையை அதிகரிக்க ஒரு ஆஃபர் போஸ்டர் போடலாமா?",
                          " Sales-ah boost panna oru offer poster podalama?")
    if b == 0:
        if an == 0:
            return Warm(lambda lg: _t(lg, " No worries, the first bill will come soon!", " கவலை வேண்டாம், முதல் பில் விரைவில் வரும்!",
                                      " Kavalai vendaam boss, first bill seekiram varum!") + boost(lg), OFFER_POSTER)
        if all_time:
            return None
        return Warm(lambda lg: _t(lg, f" But overall you have made Rs.{_money(at)} from {an} bills so far!",
                                  f" ஆனால் இதுவரை மொத்தம் {an} பில்கள் மூலம் ரூ.{_money(at)} விற்பனை ஆகியிருக்கு!",
                                  f" Aana idhuvaraikkum motham {an} bills moolam Rs.{_money(at)} sales aagirukku!")
                    + dish(lg) + boost(lg), OFFER_POSTER)
    avg = t / b if b else 0
    avg_line = lambda lg: _t(lg, f" That is about Rs.{_money(round(avg))} per bill.",
                             f" ஒரு பில்லுக்கு சராசரி ரூ.{_money(round(avg))}.",
                             f" Oru bill-ku average Rs.{_money(round(avg))}.")
    if today:
        yn, yt = _totals(cur, "DATE(created_at) = CURDATE() - INTERVAL 1 DAY")
        if yt > 0:
            pct = round(abs(t - yt) * 100 / yt)
            up = t >= yt
            cmp_ = lambda lg: _t(lg, f" Yesterday was Rs.{_money(yt)}, so today is {pct}% {'higher' if up else 'lower'} so far"
                                     f"{' - great going!' if up else '.'}",
                                 f" நேற்று ரூ.{_money(yt)}; இன்று இதுவரை {pct}% {'அதிகம் - சூப்பர்!' if up else 'குறைவு.'}",
                                 f" Nethu Rs.{_money(yt)}; inniku idhuvaraikkum {pct}% {'adhigam - super boss!' if up else 'kammi.'}")
        else:
            cmp_ = lambda lg: _t(lg, " Yesterday had no sales, so today is a good start!",
                                 " நேற்று விற்பனை இல்லை, இன்று நல்ல தொடக்கம்!",
                                 " Nethu sales edhuvum illa, inniku nalla start boss!")
        return Warm(lambda lg: cmp_(lg) + avg_line(lg) + boost(lg), OFFER_POSTER)
    if all_time:
        return Warm(lambda lg: avg_line(lg) + dish(lg) + boost(lg), OFFER_POSTER)
    return Warm(lambda lg: avg_line(lg) + boost(lg), OFFER_POSTER)


# ------------------------------------------------------------------ HR
def _attendance_today(cur) -> tuple[int, int, int, str | None, int]:
    """(came today, on leave today, marked today, last marked day 'dd Mon', came that day)."""
    (came, leave, marked), = _rows(cur, "SELECT COALESCE(SUM(is_leave = 0), 0), COALESCE(SUM(is_leave = 1), 0), COUNT(*) "
                                        "FROM attendance WHERE attendance_date = CURDATE()")
    last = _rows(cur, "SELECT attendance_date, COALESCE(SUM(is_leave = 0), 0) FROM attendance "
                      "WHERE attendance_date < CURDATE() GROUP BY attendance_date ORDER BY attendance_date DESC LIMIT 1")
    day, came_then = (last[0][0].strftime("%d %b"), int(last[0][1])) if last else (None, 0)
    return int(came or 0), int(leave or 0), int(marked or 0), day, came_then


def staff_overview(cur, n_staff: int | None = None, with_today: bool = True) -> Warm | None:
    """After 'ethana staff' / 'staff list': today's attendance in one line, and a leave offer."""
    if n_staff is None:
        n_staff = int(_rows(cur, "SELECT COUNT(*) FROM staff")[0][0] or 0)
    if not n_staff:
        return None
    ask = lambda lg: _t(lg, " Is anyone on leave today? I can mark it for you.",
                        " இன்று யாராவது விடுப்பில் இருக்கிறார்களா? நான் பதிவு செய்யட்டுமா?",
                        " Yaarukavadhu inniku leave mark pannava?")
    if not with_today:
        return Warm(ask, MARK_LEAVE)
    came, leave, marked, day, came_then = _attendance_today(cur)
    if marked:
        line = lambda lg: _t(lg, f" Today {came} came in and {leave} are on leave.",
                             f" இன்று {came} பேர் வந்துள்ளனர், {leave} பேர் விடுப்பு.",
                             f" Inniku {came} peru vandhirukkanga, {leave} peru leave.")
    elif day:
        line = lambda lg: _t(lg, f" Today's attendance is not marked yet - on {day}, the last marked day, {came_then} came in.",
                             f" இன்றைய வருகை இன்னும் பதிவாகவில்லை - கடைசியாக {day} அன்று {came_then} பேர் வந்திருந்தனர்.",
                             f" Inniku attendance innum mark aagala - kadaisiya {day} la {came_then} peru vandhirundhanga.")
    else:
        line = lambda lg: _t(lg, " Attendance has not been marked yet.", " வருகை இன்னும் பதிவாகவில்லை.",
                             " Attendance innum mark aagala.")
    return Warm(lambda lg: line(lg) + ask(lg), MARK_LEAVE)


# ------------------------------------------------------------------ accounting
def pending(cur, n_pending, amount) -> Warm | None:
    """After 'pending amount evlo': what was collected, and the pending list on a 'yes'."""
    pn, ps = _totals(cur)
    if int(float(n_pending or 0)) == 0:
        return Warm(lambda lg: _t(lg, f" Every bill is collected - {pn} bills, Rs.{_money(ps)} in total. Well done!",
                                  f" எல்லா பில்களும் வசூல் ஆகிவிட்டது - மொத்தம் {pn} பில்கள், ரூ.{_money(ps)}. சூப்பர்!",
                                  f" Ella bills-um collect aagiduchu - motham {pn} bills, Rs.{_money(ps)}. Super boss!"))
    return Warm(lambda lg: _t(lg, f" So far {pn} bills have brought in Rs.{_money(ps)}. Shall I show the pending bills list?",
                              f" இதுவரை {pn} பில்கள் மூலம் ரூ.{_money(ps)} வசூல் ஆகியிருக்கு! நிலுவை பில்கள் பட்டியலைக் காட்டட்டுமா?",
                              f" Idhuvaraikkum {pn} bills moolam Rs.{_money(ps)} collection aagirukku! Pending bills list kaattava?"),
                PENDING_LIST)


def accounts(cur) -> Warm | None:
    """After the accounts summary: how much of the billed money has come in."""
    pn, ps = _totals(cur)
    (un, us), = _rows(cur, "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM bills WHERE payment_status = 'pending'")
    billed = ps + float(us or 0)
    if not billed:
        return None
    pct = round(ps * 100 / billed)
    if not un:
        return Warm(lambda lg: _t(lg, "\nEvery bill is collected. Well done!", "\nஎல்லா பில்களும் வசூல் ஆகிவிட்டது. சூப்பர்!",
                                  "\nElla bills-um collect aagiduchu. Super boss!"))
    return Warm(lambda lg: _t(lg, f"\n{pct}% of your billed amount has come in; Rs.{_money(us)} is still to be collected. "
                                  "Shall I show the pending bills list?",
                              f"\nபில் தொகையில் {pct}% வசூல் ஆகிவிட்டது; இன்னும் ரூ.{_money(us)} வர வேண்டியுள்ளது. "
                              "நிலுவை பில்கள் பட்டியலைக் காட்டட்டுமா?",
                              f"\nBill amount la {pct}% vasool aagiduchu; innum Rs.{_money(us)} vara vendiyadhu irukku. "
                              "Pending bills list kaattava?"), PENDING_LIST)


# ------------------------------------------------------------------ admin
_FIELD = {"E-mail": ("E-mail ID", "மின்னஞ்சல்", "E-mail ID"), "Logo": ("logo", "லோகோ", "logo"),
          "Address": ("address", "முகவரி", "address"), "Shop name": ("shop name", "கடை பெயர்", "kadai peyar")}


def profile(prof: dict, verified: bool, missing_en: list[str]) -> Warm:
    """After the profile status: the shop by name, its verification, and what makes it 100%."""
    name = (prof.get("business_name") or "").strip()
    li = {EN: 0, TA: 1, TG: 2}
    miss = [m for m in missing_en if m != "Verification"]

    def extra(lg: str) -> str:
        who = _t(lg, f"Your shop{f' ({name})' if name else ''}", f"உங்கள் கடை{f' ({name})' if name else ''}",
                 f"Unga kadai{f' ({name})' if name else ''}")
        out = _t(lg, f"\n{who} is verified ✅." if verified else f"\n{who} is not verified yet.",
                 f"\n{who} சரிபார்க்கப்பட்டது ✅." if verified else f"\n{who} இன்னும் சரிபார்க்கப்படவில்லை.",
                 f"\n{who} Verified aagirukku ✅." if verified else f"\n{who} innum verify aagala.")
        if not miss:
            return out + _t(lg, " Your profile is 100% complete - customers see everything!",
                            " உங்கள் சுயவிவரம் 100% முழுமை!", " Profile 100% complete - super boss!")
        items = ", ".join(_FIELD.get(m, (m, m, m))[li[lg]] for m in miss)
        return out + _t(lg, f" Only {items} is still missing - add it and your profile will be 100% complete!",
                        f" {items} மட்டும் இன்னும் சேர்க்கவில்லை - அதைச் சேர்த்தால் சுயவிவரம் 100% முழுமையாகிவிடும்!",
                        f" {items} mattum innum add pannala - adha update pannitta profile 100% complete aagidum!")
    return Warm(extra)


def verified_status(ok: bool) -> Warm:
    """After 'shop verified ah': what it means, and a profile check on a 'yes'."""
    if ok:
        return Warm(lambda lg: _t(lg, " ✅ Customers can trust your shop. Shall I check how complete your profile is?",
                                  " ✅ வாடிக்கையாளர்கள் உங்கள் கடையை நம்பலாம். சுயவிவரம் எவ்வளவு முழுமை என்று பார்க்கட்டுமா?",
                                  " ✅ Customers unga kadai-ah nambi varuvaanga. Profile evlo complete nu check pannava?"),
                    PROFILE_CHECK)
    return Warm(lambda lg: _t(lg, " Shall I check what is still missing in your profile?",
                              " சுயவிவரத்தில் என்ன இல்லை என்று பார்க்கட்டுமா?", " Profile la enna missing nu check pannava?"),
                PROFILE_CHECK)


# ------------------------------------------------------------------ secretary
def shop_card() -> Warm:
    return Warm(lambda lg: _t(lg, "\nShall I make an offer poster for your shop?",
                              "\nஉங்கள் கடைக்கு ஒரு ஆஃபர் போஸ்டர் உருவாக்கட்டுமா?",
                              "\nUnga kadai-ku oru offer poster ready pannava?"), OFFER_POSTER)


def offers(active_count: int | None) -> Warm:
    if active_count:
        return Warm(lambda lg: _t(lg, "\nShall I make a poster for an offer so more customers see it?",
                                  "\nஇன்னும் அதிக வாடிக்கையாளர்கள் பார்க்க ஒரு ஆஃபர் போஸ்டர் உருவாக்கட்டுமா?",
                                  "\nInnum neraya customers paakka oru offer poster ready pannava?"), OFFER_POSTER)
    return Warm(lambda lg: _t(lg, " A fresh offer brings customers in - shall I create an offer poster?",
                              " புதிய ஆஃபர் வாடிக்கையாளர்களைக் கொண்டு வரும் - ஒரு ஆஃபர் போஸ்டர் உருவாக்கட்டுமா?",
                              " Puthu offer customers-ah kootittu varum - oru offer poster podalama?"), OFFER_POSTER)


# ------------------------------------------------------------------ the answer to the suggestion
def yes_reply(lang: str, there: str | None = None) -> str:
    if there:                                    # done by another manager: the page hands it over with this note
        return _t(lang, f"Sure! Passing this to your {there} now.", f"சரி! இதை {there} இடம் அனுப்புகிறேன்.",
                  f"Sari boss! {there} kitta anuppuren.")
    return _t(lang, "Sure!", "சரி!", "Sari boss!")


def no_reply(lang: str) -> str:
    return _t(lang, "No problem! Ask me anything else whenever you like.",
              "சரி, பரவாயில்லை! வேறு ஏதாவது வேண்டுமானால் கேளுங்கள்.",
              "Sari boss, no problem! Vera edhaavadhu venumna kelunga.")
