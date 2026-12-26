"""Learn the vendor's recurring speech-to-text mishearings from the logged voice transcripts.

    python speech_learn.py            # learn and save data/learned_speech_fixes.json
    python speech_learn.py --dry-run  # only show what would be learned

Every voice message is logged as text only (never audio) in data/logs/voice_clips/transcripts.jsonl:
    {"heard": what the speech engine wrote, "cleaned": after fix_speech, "sent": what the vendor finally sent, ...}
When the vendor corrects the words before sending, "cleaned" -> "sent" shows a mishearing. A correction is learned
only when it is VERIFIED:
  - the same misheard word/phrase was corrected the same way at least MIN_SEEN times (and in >= MIN_SHARE of all
    the corrections of that word), and
  - the misheard form is not an ordinary word: it is never a word the assistant understands (the normalizer's
    vocabulary), and it does not also appear, uncorrected, in other messages the vendor sent.
fix_speech (voice_stt) then applies the learned whole-word fixes; nothing else in a sentence is touched.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG_DIR = Path(os.getenv("SLM_VOICE_LOG_DIR") or ROOT / "data" / "logs" / "voice_clips")
FIXES_FILE = Path(os.getenv("SLM_SPEECH_FIXES") or ROOT / "data" / "learned_speech_fixes.json")
MIN_SEEN, MIN_SHARE, MAX_WORDS = 3, 0.8, 3
_TOKEN = re.compile(r"[\w\u0B80-\u0BFF%]+", re.UNICODE)


def log_path() -> Path:
    return LOG_DIR / "transcripts.jsonl"


def log_transcript(entry: dict) -> None:
    """Append one voice message (text only). Never raises: logging must not break the chat."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        keep = {k: str(entry.get(k) or "")[:500] for k in ("heard", "cleaned", "sent", "engine", "lang", "role")}
        keep["time"] = entry.get("time") or __import__("datetime").datetime.now().isoformat(timespec="seconds")
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(keep, ensure_ascii=False) + "\n")
    except Exception:
        pass


def read_log(path: Path | None = None) -> list[dict]:
    p = path or log_path()
    out = []
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text or "")]


def _protected() -> set[str]:
    """Words the assistant already understands: never treated as a mishearing."""
    words: set[str] = set()
    try:
        import tanglish_normalizer as T
        words |= set(getattr(T, "VOCAB", ()))
        words |= set(getattr(T, "_KEEP", ()))
        for canon, forms in T.GROUPS.items():
            words |= set(canon.split()) | {w for f in forms for w in f.split()}
    except Exception:
        pass
    try:
        import voice_stt
        words |= set(voice_stt._SPELLING.values())
    except Exception:
        pass
    return {w.lower() for w in words}


def corrections(entries: list[dict]) -> Counter:
    """(misheard, corrected) -> times, from the word-level difference of "cleaned" and "sent"."""
    seen: Counter = Counter()
    for e in entries:
        a, b = _tokens(e.get("cleaned") or e.get("heard")), _tokens(e.get("sent"))
        if not a or not b or a == b:
            continue
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        if sm.ratio() < 0.5:                          # a different question, not a correction of the same words
            continue
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "replace" and 1 <= i2 - i1 <= MAX_WORDS and 1 <= j2 - j1 <= MAX_WORDS:
                seen[(" ".join(a[i1:i2]), " ".join(b[j1:j2]))] += 1
    return seen


def learn(entries: list[dict], protected: set[str] | None = None) -> dict[str, str]:
    """The verified fixes {misheard: corrected}."""
    protected = _protected() if protected is None else protected
    pairs = corrections(entries)
    by_wrong: dict[str, Counter] = defaultdict(Counter)
    for (wrong, right), n in pairs.items():
        by_wrong[wrong][right] += n
    # how often each word was SENT as it is (a word the vendor keeps sending is a real word, not a mishearing)
    sent_words: Counter = Counter()
    for e in entries:
        sent_words.update(set(_tokens(e.get("sent"))))
    out = {}
    for wrong, rights in by_wrong.items():
        right, n = rights.most_common(1)[0]
        total = sum(rights.values())
        if n < MIN_SEEN or n / total < MIN_SHARE:
            continue
        ws = wrong.split()
        if any(w in protected for w in ws) or any(sent_words[w] >= 2 for w in ws) or wrong == right:
            continue
        if re.fullmatch(r"[\d%]+", wrong):           # numbers are never "fixed"
            continue
        out[wrong] = right
    return out


def load_fixes(path: Path | None = None) -> dict[str, str]:
    p = path or FIXES_FILE
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {str(k).lower(): str(v) for k, v in (data.get("fixes") or {}).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def save_fixes(new: dict[str, str], path: Path | None = None) -> dict[str, str]:
    """Adds the new fixes to the file (earlier ones are kept)."""
    p = path or FIXES_FILE
    fixes = load_fixes(p)
    fixes.update(new)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"note": "learned by speech_learn.py from corrected voice transcripts; edit or delete freely",
                             "fixes": dict(sorted(fixes.items()))}, ensure_ascii=False, indent=2), encoding="utf-8")
    return fixes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    entries = read_log()
    new = learn(entries)
    old = load_fixes()
    added = {k: v for k, v in new.items() if old.get(k) != v}
    print(f"{len(entries)} voice messages read from {log_path()}")
    for k, v in sorted(added.items()):
        print(f"  learned: {k!r} -> {v!r}")
    if not added:
        print("  nothing new to learn")
    if added and not args.dry_run:
        save_fixes(added)
        print(f"saved to {FIXES_FILE}")


if __name__ == "__main__":
    main()
