"""Resume details sent by the Vendor App backend (ziddu_db has no resume text, age, years of experience or applicant phone).

Contract: POST /api/ask may carry an optional "resume_data" field - one object or a list (max 50):
    {"applicant_id": 23, "name": "Anifa", "age": 27, "gender": "female", "experience_years": 2.5,
     "skills": ["biryani", "tandoor"], "phone": "9876543210", "resume_url": "https://.../anifa.pdf"}
Only applicant_id is required; every other field is optional and is NEVER guessed when missing. The values are kept
for that vendor's HR session (they belong to the logged-in vendor's own applicants) and used for screening and the
trial-call phone number.
"""
from __future__ import annotations

import re

FIELDS = ("name", "age", "gender", "experience_years", "skills", "phone", "resume_url")
MAX_ITEMS = 50


def _num(v, lo, hi):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if lo <= x <= hi else None


def clean(raw) -> dict[int, dict]:
    """The request's resume_data -> {applicant_id: {field: value}} with types checked; anything else is dropped."""
    items = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
    out: dict[int, dict] = {}
    for it in items[:MAX_ITEMS]:
        if not isinstance(it, dict):
            continue
        try:
            aid = int(it.get("applicant_id"))
        except (TypeError, ValueError):
            continue
        r: dict = {}
        if isinstance(it.get("name"), str) and it["name"].strip():
            r["name"] = it["name"].strip()[:100]
        age = _num(it.get("age"), 14, 80)
        if age is not None:
            r["age"] = int(age)
        g = str(it.get("gender") or "").strip().lower()
        if g in ("male", "female"):
            r["gender"] = g
        exp = _num(it.get("experience_years"), 0, 60)
        if exp is not None:
            r["experience_years"] = exp
        sk = it.get("skills")
        if isinstance(sk, str):
            sk = [s for s in re.split(r"[,;/]", sk)]
        if isinstance(sk, list):
            sk = [str(s).strip()[:40] for s in sk if str(s).strip()][:20]
            if sk:
                r["skills"] = sk
        ph = re.sub(r"[^\d+]", "", str(it.get("phone") or ""))
        if 10 <= len(ph.lstrip("+")) <= 13:
            r["phone"] = ph
        url = str(it.get("resume_url") or "").strip()
        if re.match(r"^https?://\S{3,500}$", url):
            r["resume_url"] = url
        out[aid] = r
    return out


def _range(text: str | None):
    m = re.match(r"\s*(\d+)\s*-\s*(\d+)", text or "")
    return (int(m[1]), int(m[2])) if m else None


def assess(requirement: dict, resume: dict | None) -> dict:
    """Compare a resume with the job post's requirements.
    -> {"verdict": "suitable" | "not_suitable" | "needs_details", "reasons": [(field, ok | None, detail)]}
    ok None = the detail is not available (never counted as a pass or a fail)."""
    resume = resume or {}
    reasons = []
    exp_req = (requirement.get("experience") or "").strip()
    years = resume.get("experience_years")
    if exp_req and exp_req not in ("Any", "Fresher", "Fresher / Any"):
        m = re.match(r"(\d+)\s*-\s*(\d+)", exp_req) or re.match(r"(\d+)\+", exp_req)
        need = int(m[1]) if m else None
        if need is None:
            reasons.append(("experience", None, f"needs {exp_req}"))
        elif years is None:
            reasons.append(("experience", None, f"needs {exp_req}, not given"))
        else:
            reasons.append(("experience", years >= need, f"has {years:g} years, needs {exp_req}"))
    elif exp_req:
        reasons.append(("experience", True, "freshers allowed" + (f", has {years:g} years" if years is not None else "")))
    rng = _range(requirement.get("age_range"))
    if rng:
        age = resume.get("age")
        reasons.append(("age", None if age is None else rng[0] <= age <= rng[1],
                        f"age {age}, needs {rng[0]}-{rng[1]}" if age is not None else f"needs age {rng[0]}-{rng[1]}, not given"))
    g = (requirement.get("gender") or "any").lower()
    if g in ("male", "female"):
        have = resume.get("gender")
        reasons.append(("gender", None if not have else have == g, f"{have or 'not given'}, post is for {g}"))
    oks = [r[1] for r in reasons]
    verdict = "not_suitable" if False in oks else "needs_details" if None in oks or not resume else "suitable"
    return {"verdict": verdict, "reasons": reasons}
