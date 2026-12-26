"""Conversation memory and natural follow-up answers, like a chat assistant, grounded in the vendor's own data.

Every manager tab keeps its last 4 turns (question + answer). They are used for two things:

1. Follow-ups that point back ("athukku 20% offer podu", "adhukku poster podu"): "athukku" becomes the dish the last
   answer was about, so the rest of the pipeline (offer / poster flows, rules) gets a complete sentence.
2. Open questions about what was just said ("yen kammi aachu?", "vera enna pannalam?", "why is it low?"): the local
   model (ziddu-tanglish) answers in 2-3 warm, spoken sentences, from a small block of facts read from ziddu_db for
   this vendor and this tab. The answer is CHECKED before it is used: every number in it must be one of the facts
   (or a common 10-20 % offer size), it must be in the asked language, and short. Anything else is thrown away and
   the usual rule-based answer is given instead, so the model can never invent a figure.

Nothing here writes to the database.
"""
from __future__ import annotations

import re

import language as L

TURNS = 4

# "athukku", "adhukku", "that one", "it": the dish of the last answer
PRONOUN = re.compile(r"\b(athukku|adhukku|athuku|adhuku|athukum|adhukkum|idhukku|ithukku|idhuku|ithuku|athu|adhu|"
                     r"that\s+(?:one|dish|item)|that|it)\b|அதுக்கு|அதற்கு|இதுக்கு", re.I)
OFFERISH = re.compile(r"\b(offers?|discount\w*|poster\w*|video\w*|combo\w*|price|vilai|promote|post)\b|ஆஃபர்|போஸ்டர்|\d+\s*%",
                      re.I)
# an open follow-up about what was just said (only answered by the model when there IS something before it)
FOLLOW_UP = re.compile(
    r"^\W*(?:(?:sari|ok\w*|hmm+|seri|appo|appadina|so)\s+)?(?:"
    r"(?:yen|yean|een|en|why)\b.{0,30}(?:kammi|korainj\w*|kuranj\w*|kurai\w*|low|less|down|drop\w*|aachu|achu|ipdi|ippadi)|"
    r"(?:yen|yean|why)\s*\W*$|how\s+come\b.*|reason\s+(?:enna|what)\W*$|enna\s+kaaranam\w*|kaaranam\s+enna|"
    r"(?:vera|veru|verae|innum|apram|aprm|aprom|vera\s+edhavadhu)\s+(?:enna|ethavadhu|edhavadhu|idea\w*)\s*"
    r"(?:pannalaam|pannalam|pannalama|panna\s+mudiyum|seyyalaam|seyyalam|pannanum|panrathu|panradhu)|"
    r"(?:vera|veru|verae|innum|apram)\s+(?:idea\w*)(?:\s+sollu|\s+irukka)?|"
    r"what\s+else(?:\s+can\s+i\s+do)?|anything\s+else\s+i\s+(?:can|should)\s+do|then\s+what|what\s+(?:should|can)\s+i\s+do\s+now|"
    r"ஏன்.{0,20}(?:குறைஞ்ச|குறைந்த|கம்மி)|ஏன்\s*$|வேற\s*என்ன\s*(?:பண்ணலாம்|செய்யலாம்)|காரணம்\s*என்ன"
    r")\W*$", re.I)


WHY = re.compile(r"^\W*(?:\w+\s+)?(?:yen|yean|een|en|why|how\s+come|reason|enna\s+kaaranam|kaaranam|ஏன்|காரணம்)", re.I)


def why_answer(fact_lines: list, lang: str) -> str | None:
    """"Why is it low?" from the facts alone, when the model's own words were not safe to show."""
    ins = [l.split(":", 1)[1].strip() for l in fact_lines if l.upper().startswith("INSIGHT")]
    if not ins:
        return None
    if lang == "ta":
        return "உங்க data படி: " + " ".join(ins)
    if lang == "en":
        return "From your data: " + " ".join(ins)
    return "Unga data paatha: " + " ".join(ins)


def remember(convo: list, question: str, answer: str) -> None:
    if question and answer:
        convo.append((question.strip()[:400], answer.strip()[:700]))
        del convo[:-TURNS]


# ---------------------------------------------------------------- "athukku" -> the dish just talked about
def dishes_in(text: str, names: list[str]) -> list[str]:
    """Menu dishes named in a text, longest names first, each once (case-insensitive)."""
    low, found = (text or "").lower(), []
    for n in sorted({x.strip() for x in names if x and len(x.strip()) >= 3}, key=len, reverse=True):
        k = n.lower()
        if re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", low) and not any(k in f.lower() for f in found):
            found.append(n)
    return found


def resolve_pronoun(question: str, convo: list, names: list[str], hint: str | None = None) -> str | None:
    """'athukku 20% offer podu' -> 'Chicken biriyani ku 20% offer podu' when the last answer was about one dish
    (or the 'star dish' of an idea). None when nothing points back or it is not clear which dish."""
    if not convo or not PRONOUN.search(question or "") or not OFFERISH.search(question or ""):
        return None
    if dishes_in(question, names):               # a dish is already named
        return None
    last_q, last_a = convo[-1]
    dish = hint
    if not dish:
        star = re.search(r"([A-Za-z][\w &'()-]{2,40}?)\s+(?:dhaan\s+unga\s+star\s+dish|is\s+your\s+star\s+dish)", last_a)
        named = dishes_in(star.group(1), names) if star else []
        named = named or dishes_in(last_q, names) or dishes_in(last_a, names)
        if len(named) != 1 and not (star and named):
            return None
        dish = named[0]
    m = PRONOUN.search(question)
    word = m.group(0)
    tamil = bool(re.search(r"[\u0B80-\u0BFF]", word))
    rep = dish + (" ku" if re.search(r"(?:kk?u|kum|ku)$", word, re.I) or tamil else "")
    return (question[:m.start()] + rep + question[m.end():]).strip()


# ---------------------------------------------------------------- facts for the model (this vendor, this tab)
def _one(cur, sql):
    cur.execute(sql)
    r = cur.fetchone()
    return r[0] if r else None


def _money(v) -> str:
    v = float(v or 0)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def facts(cur, role: str) -> list[str]:
    """Plain-English facts from this vendor's own rows (the cursor is already limited to the vendor). Each query that
    the tab may not read is skipped. [] = nothing to ground an answer on."""
    import qa_handlers as H
    out: list[str] = []

    def add(fn):
        try:
            line = fn()
            if line:
                out.append(line)
        except Exception:          # a table this tab cannot read, or no such column: just leave the fact out
            pass

    paid = "payment_status IN ('paid', 'success')"
    if role in ("sales", "secretary", "accounting"):
        add(lambda: f"Sales today: Rs.{_money(_one(cur, f'SELECT COALESCE(SUM(total_price),0) FROM bills WHERE {paid} AND DATE(created_at)=CURDATE()'))}")
        add(lambda: "Sales this month so far: Rs.{} from {} bills".format(
            _money(_one(cur, f"SELECT COALESCE(SUM(total_price),0) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')")),
            _one(cur, f"SELECT COUNT(*) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')")))
        add(lambda: "Sales last month: Rs.{} from {} bills".format(
            _money(_one(cur, f"SELECT COALESCE(SUM(total_price),0) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')")),
            _one(cur, f"SELECT COUNT(*) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')")))
        add(lambda: "Last paid bill: {}".format(_one(cur, f"SELECT DATE_FORMAT(MAX(created_at), '%d %b %Y') FROM bills WHERE {paid}") or "none yet"))

        def dishes():
            menu = [(int(i), n) for i, n in H._rows(cur, "SELECT id, product_name FROM menu_items")]
            d = H._by_name(menu, H._sold_per_item(cur))
            ranked = sorted((v for v in d.values() if v[1] > 0), key=lambda v: v[1], reverse=True)[:3]
            unsold = [v[0] for v in d.values() if v[1] == 0]
            parts = []
            if ranked:
                parts.append("Best sellers (all time): " + ", ".join(f"{n} ({q:g} sold)" for n, q in ranked))
            parts.append(f"Menu has {len(d)} dishes; {len(unsold)} have never sold"
                         + (f" (e.g. {', '.join(unsold[:2])})" if unsold else ""))
            return ". ".join(parts)
        add(dishes)
    if role in ("sales", "secretary", "accounting"):
        def trend():                               # the insight, worked out here (not left to the model's maths)
            tm = float(_one(cur, f"SELECT COALESCE(SUM(total_price),0) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE(), '%Y-%m-01')") or 0)
            lm = float(_one(cur, f"SELECT COALESCE(SUM(total_price),0) FROM bills WHERE {paid} AND created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') AND created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')") or 0)
            days = _one(cur, f"SELECT DATEDIFF(CURDATE(), MAX(DATE(created_at))) FROM bills WHERE {paid}")
            if lm > 0 and tm < lm:
                line = f"INSIGHT: this month is lower than last month (Rs.{_money(tm)} vs Rs.{_money(lm)})"
            elif tm > lm:
                line = f"INSIGHT: this month is already better than last month (Rs.{_money(tm)} vs Rs.{_money(lm)})"
            else:
                line = "INSIGHT: no sales recorded in the last two months"
            if days is not None and int(days) >= 3:
                line += f"; no paid bill has come in for {int(days)} days"
            return line
        add(trend)
    if role in ("hr", "accounting"):
        add(lambda: f"Staff: {_one(cur, 'SELECT COUNT(*) FROM staff')}")
        add(lambda: "Attendance today: {} marked, {} on leave".format(
            _one(cur, "SELECT COUNT(*) FROM attendance WHERE attendance_date = CURDATE()"),
            _one(cur, "SELECT COUNT(*) FROM attendance WHERE attendance_date = CURDATE() AND is_leave = 1")))
        add(lambda: "Last attendance marked on: {}".format(
            _one(cur, "SELECT DATE_FORMAT(MAX(attendance_date), '%d %b %Y') FROM attendance") or "never"))
        add(lambda: "INSIGHT: today's attendance is not marked yet, so who is absent is not known"
            if not _one(cur, "SELECT COUNT(*) FROM attendance WHERE attendance_date = CURDATE()") else None)
    if role == "hr":
        add(lambda: f"Open job posts: {_one(cur, 'SELECT COUNT(*) FROM hiring_posts WHERE is_jobavailable = 1')}")
    return out


# ---------------------------------------------------------------- the model's answer, and the check
_LANG_RULE = {
    L.EN: "Reply in simple English.",
    L.TANGLISH: "Reply in Tanglish: Tamil words written in English letters, mixed with English business words, the way "
                "a Chennai shop owner chats (words like 'konjam', 'dhaan', 'boss', 'pottaa', 'varuvaanga', 'pannalaam'). "
                "Never use Tamil script.",
    L.TA: "Reply in simple spoken Tamil, in Tamil script. Keep dish names and 'Rs.' as they are.",
}
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_ALIEN = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\u0400-\u04ff\u0600-\u06ff]")   # Chinese / Japanese / Cyrillic / Arabic


def _nums(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in _NUM.findall(text or "")}


def prompt(role_name: str, shop: str, lang: str, fact_lines: list[str]) -> str:
    return (f"You are the {role_name} assistant of the restaurant '{shop}' on the Ziddu app, talking to its owner.\n"
            f"{_LANG_RULE[lang]}\n"
            "Answer the owner's last message in 2 or 3 short, warm, natural spoken sentences, like a helpful business "
            "friend. No lists, no headings, no markdown.\n"
            "Start from the INSIGHT line when there is one. Use ONLY the facts below. Never invent a number, a dish, a date or a reason that the facts do not show. "
            "If the facts cannot fully explain something, say honestly what they do show, then suggest ONE practical "
            "next step (for example an offer of 10-20% on a best seller, a combo with a slow dish, or an offer poster).\n"
            "FACTS:\n- " + "\n- ".join(fact_lines))


def check(answer: str, lang: str, fact_lines: list[str], convo: list, question: str,
          dishes: list[str] = ()) -> str | None:
    """The model's answer if it is safe to show, else None. dishes: the vendor's menu - a dish the answer names must
    be one the facts or the conversation mention (no made-up best sellers)."""
    a = re.sub(r"<think>.*?</think>", "", answer or "", flags=re.S).strip().strip('"')
    a = re.sub(r"[*#`>]+", "", a)
    a = re.sub(r"\s*\n\s*", " ", a).strip()
    if not a or len(a) < 15 or _ALIEN.search(a):
        return None
    tamil = bool(re.search(r"[\u0B80-\u0BFF]", a))
    if (lang == L.TA) != tamil:
        return None
    sentences = re.split(r"(?<=[.!?])\s+", a)
    a = " ".join(sentences[:3])
    if len(a) > 420:
        return None
    allowed = _nums(" ".join(fact_lines)) | _nums(question) | _nums(" ".join(q + " " + x for q, x in convo))
    allowed |= {"10", "15", "20", "25", "1", "2", "3"}       # common offer sizes / "1 combo", "2 days"
    if _nums(a) - allowed:
        return None                                          # a figure that is not in the data: never shown
    known = " ".join(fact_lines) + " " + question + " " + " ".join(q + " " + x for q, x in convo)
    if set(dishes_in(a, list(dishes))) - set(dishes_in(known, list(dishes))):
        return None                                          # a dish the facts do not talk about
    for rx in (r"\b(yesterday|nethu|netru|nethikku)\b", r"\b(last\s+week|pona\s+vaaram|pona\s+varam)\b", r"\b(last\s+year|pona\s+varusham)\b",
               r"\b(tomorrow|naalaiku|naalaikku)\b", r"நேத்து|நேற்று"):
        if re.search(rx, a, re.I) and not re.search(rx, known, re.I):
            return None                                      # a day the facts do not talk about ("yesterday" for today)
    if re.search(r"\b(sales|business)\b", a, re.I) and not re.search(r"sales|bills?", " ".join(fact_lines), re.I):
        return None                                          # sales talk in a tab without sales facts
    return a
