"""Speech to text for the chat page's mic: faster-whisper, on this computer (free, works offline once the model is here).

    lang "ta" (default) -> Tamil / Tanglish: Whisper writes it in Tamil script, which it recognises far better than
                           Tanglish in Latin letters; English words in it ("ஆஃபர் போஸ்ட்") are turned into Tanglish
                           ("offer poster") by tanglish_normalizer.from_tamil_script
    lang "en"           -> pure English      None -> detected

The model (SLM_STT_MODEL, default "base", multilingual) is downloaded once from Hugging Face on first use, then cached.
Recorded audio is decoded in memory and never written to disk or sent anywhere.
"""
from __future__ import annotations

import io
import os
import re
import unicodedata
import dataclasses
import threading
import time

# "medium" (multilingual, int8 on CPU, ~1.5 GB download once, ~1-1.5 GB RAM): much better on Tamil / Tanglish.
# "small" is used instead when there is not enough free memory or medium cannot be loaded; "base" = fastest, weakest.
# large-v3-turbo: large-v3 accuracy (Tamil / Tanglish) with 4 decoder layers, so it is about as quick as medium on CPU
MODEL_NAME = os.getenv("SLM_STT_MODEL", "large-v3-turbo")
FALLBACK_MODEL = os.getenv("SLM_STT_FALLBACK", "small")
MEDIUM_MIN_FREE_GB = 2.5              # free RAM needed before medium is tried
TURBO_MIN_FREE_GB = float(os.getenv("SLM_STT_TURBO_MIN_GB", "1.5"))   # large-v3-turbo int8 uses about 1 GB
# Measured on Tamil clips: repetition_penalty 1.25 garbles Tamil ("சேல்ஸ்" -> "சேலஸ்", "offer poster podu" ->
# "avarposdar poolu") and no_repeat_ngram_size 3 deleted a whole sentence, because one Tamil letter is several byte
# tokens that legitimately repeat. Off by default; loops are stopped by the compression-ratio / log-prob retries
# and the _looping filter instead. (Set SLM_STT_REP_PENALTY=1.25 SLM_STT_NO_REPEAT=3 to try them again.)
REPETITION_PENALTY = float(os.getenv("SLM_STT_REP_PENALTY", "1.0"))
NO_REPEAT_NGRAM = int(os.getenv("SLM_STT_NO_REPEAT", "0"))
MAX_BYTES = 15 * 1024 * 1024          # ~ several minutes of webm / ogg
# Tanglish words to listen for (English / Tanglish setting). A word list, not a sentence, so there is nothing for the
# model to read back on a quiet mic (an initial_prompt was echoed: "Welcome to Tanglish chat with a restaurant assistant").
HOTWORDS = "Tanglish inniku evlo enna ethu yaaru kaattu sollu pannu podu maasam pona staff list sales biryani dosa"
# the shop's own words, so Whisper hears "offer poster" and "chicken biriyani", not look-alike Tamil words. Also used for
# Tamil (SLM_STT_TA_HINTS=0 turns that off); an answer that is only these words read back is thrown away.
DOMAIN_HINTS = os.getenv("SLM_STT_HINTS", "Ziddu vendor, chicken biriyani, sales, staff, attendance, offer poster, pending bills")
TA_HINTS = os.getenv("SLM_STT_TA_HINTS", "1") == "1"
_HINT_WORDS = {w.lower() for w in re.findall(r"[A-Za-z]+", HOTWORDS + " " + DOMAIN_HINTS)}


# ---- the logged-in vendor's own dish names, as Whisper's initial_prompt (read from ziddu_db, cached 60 s per vendor)
MENU_TTL_S = 60
PROMPT_MAX_CHARS = 420
MENU_MAX = 40                           # Whisper's prompt is cut at ~224 tokens: the first dishes only
ACTIONS = "sales evlo, offer poster podu, staff attendance, pending bills, dish remove pannu, price maathu"
# Tamil speech: a prompt in Tamil script, so Whisper writes Tamil letters (a Latin prompt made it spell Tamil speech in
# English letters: "Enneke sales evlover"). SLM_STT_TA_PROMPT=0 goes back to the Latin prompt.
TA_PROMPT = os.getenv("SLM_STT_TA_PROMPT", "1") == "1"
PAD_S = float(os.getenv("SLM_STT_PAD_S", "1.0"))
TA_HEAD = ("இன்னைக்கு சேல்ஸ் எவ்வளவு? ஸ்டாஃப் எத்தனை பேர்? யார் வரல? லீவு, சம்பளம், பெண்டிங் பில், ஆஃபர் போஸ்டர் "
           "போடு, மெனு காட்டு, கடை அட்ரஸ், ரிவ்யூ, ரேட்டிங்.")
_menu_cache: dict[int, tuple[float, list[str]]] = {}
_menu_lock = threading.Lock()


def _clean_dish(name: str) -> str | None:
    """A menu row as a dish name, or None for an OCR scrap ("5:50 ＊◎5G 1", "toast, and your choice of meat.")."""
    n = re.sub(r"\s+", " ", (name or "")).strip(" .-$")
    n = re.sub(r"^\d+\.\s*", "", n)                                    # "3. Greek Burger"
    if not (2 < len(n) <= 40) or not re.fullmatch(r"[A-Z\u0B80-\u0BFF][A-Za-z0-9\u0B80-\u0BFF &'()/-]*", n):
        return None
    if not re.fullmatch(r"[A-Za-z\u0B80-\u0BFF][A-Za-z0-9\u0B80-\u0BFF &'()/-]*", n):
        return None
    return n if len(n.split()) <= 5 else None


def menu_names(vendor_id: int | None) -> list[str]:
    """This vendor's dish names (never another vendor's). [] when unknown / the database is down. Never raises."""
    if vendor_id is None:
        return []
    now = time.time()
    with _menu_lock:
        hit = _menu_cache.get(vendor_id)
        if hit and now - hit[0] < MENU_TTL_S:
            return hit[1]
    names: list[str] = []
    try:
        import pymysql
        import config as C
        conn = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.DB_USER, password=C.DB_PASSWORD,
                               database=C.DB_NAME, charset="utf8mb4", connect_timeout=3, read_timeout=3)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT product_name FROM menu_items WHERE vendor_id = %s ORDER BY id", (int(vendor_id),))
                seen = set()
                for (raw,) in cur.fetchall():
                    n = _clean_dish(raw)
                    if n and n.lower() not in seen:
                        seen.add(n.lower())
                        names.append(n)
        finally:
            conn.close()
    except Exception:
        names = []
    names = names[:MENU_MAX]
    with _menu_lock:
        _menu_cache[vendor_id] = (now, names)
    return names


def prompt_for(vendor_id: int | None, lang: str | None = None) -> str | None:
    """Whisper's initial_prompt: the shop words, common actions and this vendor's dishes (None = no vendor known).
    lang 'ta': the shop words in Tamil script, then the dishes (as the menu writes them)."""
    dishes = menu_names(vendor_id)
    if not dishes:
        return TA_HEAD if (lang == "ta" and TA_PROMPT) else None
    head = f"{TA_HEAD} " if (lang == "ta" and TA_PROMPT) else f"{DOMAIN_HINTS}. {ACTIONS}. Menu: "
    keep = []
    for d in dishes:                                  # Whisper keeps only ~224 prompt tokens: stop at ~420 chars
        if len(head) + len(", ".join(keep + [d])) > PROMPT_MAX_CHARS:
            break
        keep.append(d)
    return head + ", ".join(keep) + "."


def _prompt_echo(text: str, prompt: str | None) -> bool:
    """Whisper reading the prompt back (a quiet mic): almost every word of the answer is a prompt word, and there
    is no action / question word of its own."""
    if not prompt:
        return False
    if re.search(r"[\u0B80-\u0BFF]", text or ""):
        # the Tamil prompt read back: a long run of its own words (a real question is short: "இன்னைக்கு சேல்ஸ் எவ்வளவு")
        tw = re.findall(r"[\u0B80-\u0BFF]+", text)
        pt = set(re.findall(r"[\u0B80-\u0BFF]+", prompt))
        return len(tw) >= 8 and sum(w in pt for w in tw) / len(tw) > 0.85
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", text or "")]
    pw = {w.lower() for w in re.findall(r"[A-Za-z]+", prompt)}
    if len(words) < 3:
        return False
    return sum(w in pw for w in words) / len(words) > 0.85 and ("menu" in words or len(words) >= 6
                                                                   and text.count(",") >= 2)


def hints(lang: str | None) -> str | None:
    """The hotwords for this language (None = none)."""
    if lang == "ta":
        return None if TA_PROMPT else (DOMAIN_HINTS if TA_HINTS else None)   # Latin hotwords pull Tamil into English letters
    return f"{DOMAIN_HINTS} {HOTWORDS}"


def _echo(text: str) -> bool:
    """Whisper reading the hint list back on a quiet mic ("Ziddu vendor chicken biriyani sales staff")."""
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", text or "")]
    return len(words) >= 3 and not re.search(r"[\u0B80-\u0BFF]", text or "") and sum(w in _HINT_WORDS for w in words) / len(words) > 0.8

_model = None
_state = {"status": "not loaded", "error": None, "load_s": None}
_load_lock = threading.Lock()
_run_lock = threading.Lock()          # one transcription at a time (CPU)


_loaded_name = None


def status() -> dict:
    return {"model": _loaded_name or MODEL_NAME, **_state}


def _free_gb() -> float | None:
    try:
        import psutil
        return psutil.virtual_memory().available / 1024 ** 3
    except Exception:
        return None


def _candidates() -> list[str]:
    """The models to try, best first: medium only when there is room for it."""
    names = [MODEL_NAME]
    need = TURBO_MIN_FREE_GB if MODEL_NAME in ("large-v3-turbo", "turbo") else MEDIUM_MIN_FREE_GB
    if MODEL_NAME in ("medium", "large-v2", "large-v3", "large", "large-v3-turbo", "turbo") and (_free_gb() or 99) < need:
        names = []                       # memory is constrained: go straight to the fallback
        _state["note"] = f"{MODEL_NAME} skipped: only {_free_gb():.1f} GB RAM free"
    if FALLBACK_MODEL and FALLBACK_MODEL not in names:
        names.append(FALLBACK_MODEL)
    return names


def _no_power_throttling() -> None:
    """Windows 11 runs a background console window (the web.py server) in "efficiency mode" (EcoQoS) on the slow
    cores: speech took 8 s there against 3.8 s in the foreground. Opt this process out (only this process; no admin
    rights needed). Elsewhere / on failure: nothing happens."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class STATE(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        st = STATE(1, 0x1 | 0x4, 0)     # EXECUTION_SPEED | IGNORE_TIMER_RESOLUTION controlled, both off = full speed
        k32.SetProcessInformation(k32.GetCurrentProcess(), 4, ctypes.byref(st), ctypes.sizeof(st))  # ProcessPowerThrottling
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x8000)                   # ABOVE_NORMAL: the mic waits on it
    except Exception:
        pass


def _thread_full_speed() -> None:
    """The same for the calling thread (Windows also throttles single threads: each web request has its own)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class STATE(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentThread.restype = wintypes.HANDLE
        st = STATE(1, 0x1, 0)                                         # THREAD_POWER_THROTTLING_EXECUTION_SPEED off
        k32.SetThreadInformation(k32.GetCurrentThread(), 3, ctypes.byref(st), ctypes.sizeof(st))   # ThreadPowerThrottling
    except Exception:
        pass


def load() -> bool:
    """Load the model (downloads it the first time; falls back to the small model). True when ready. Never raises."""
    global _model, _loaded_name
    with _load_lock:
        if _model is not None:
            return True
        _no_power_throttling()
        _state.update(status="loading", error=None)
        t0 = time.time()
        errors = []
        for name in _candidates():
            try:
                from faster_whisper import WhisperModel
                _model = WhisperModel(name, device="cpu", compute_type="int8",
                                      cpu_threads=max(4, (os.cpu_count() or 4) - 2))   # leave 2 cores for the server
                _loaded_name = name
                _state.update(status="ready", load_s=round(time.time() - t0, 1),
                              error=("; ".join(errors) or None))
                return True
            except Exception as e:        # no internet on the first run, out of memory, disk full, ...
                errors.append(f"{name}: {type(e).__name__}: {e}"[:200])
        _state.update(status="error", error="; ".join(errors)[:300])
        return False


def preload() -> None:
    """Load in the background at server start, so the first mic press is quick."""
    _worker().submit(load)                # on the speech thread: the model is created where it will run


def clean(text: str) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.sub(r"^[\s.,!?;:\-–—\"'…]+|[\s.,!;:\-–—\"'…]+$", "", t)     # stray punctuation at the ends ("?" is kept)
    # the small models sometimes echo the last word ("inniku sales evlo evlo"); a repeat inside ("yaaru yaaru leave") stays
    t = re.sub(r"\b(\w+)(?:[\s,]+\1\b)+(\W*)$", r"\1\2", t, flags=re.I)
    return t


def decode(audio: bytes):
    """webm / ogg / wav / mp3 / m4a bytes -> 16 kHz mono float32 samples (in memory). ValueError when it is not audio.
    (Done here: faster-whisper's own decoder passes an option that newer PyAV versions no longer accept.)"""
    import av
    import numpy as np
    try:
        container = av.open(io.BytesIO(audio), mode="r")
    except Exception as e:
        raise ValueError("That recording could not be read as audio.") from e
    chunks = []
    try:
        if not container.streams.audio:
            raise ValueError("That recording has no sound track.")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(audio=0):
            frame.pts = None
            for f in resampler.resample(frame):
                chunks.append(f.to_ndarray().reshape(-1))
        for f in resampler.resample(None):
            chunks.append(f.to_ndarray().reshape(-1))
    except ValueError:
        raise
    except Exception as e:
        if not chunks:
            raise ValueError("That recording could not be read as audio.") from e   # a cut-off end is fine, nothing is not
    finally:
        container.close()
    if not chunks:
        raise ValueError("The recording is empty.")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


_executor = None
_executor_lock = threading.Lock()


def _worker():
    """ONE long-lived thread runs every transcription. The speech engine keeps a pool of CPU workers per calling
    thread, and the web server answers each request on a new thread: the pools piled up and each request got slower
    (3.8 s -> 6.3 s -> 9.1 s). On one thread it stays at the first speed."""
    global _executor
    with _executor_lock:
        if _executor is None:
            from concurrent.futures import ThreadPoolExecutor
            _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt",
                                           initializer=_thread_full_speed)
        return _executor


def transcribe(audio: bytes, lang: str | None = None, vendor_id: int | None = None) -> dict:
    """{"text", "language", "seconds", "audio_s", "peak", "model"[, "reason": "silent" | "no_words" | "noise"]}.
    Raises RuntimeError when the model is not available, ValueError when the upload is not audio."""
    return _worker().submit(_transcribe_now, audio, lang, vendor_id).result()


def _transcribe_now(audio: bytes, lang: str | None = None, vendor_id: int | None = None) -> dict:
    if not audio:
        raise ValueError("No audio received.")
    if len(audio) > MAX_BYTES:
        raise ValueError("The recording is too long.")
    if not load():
        raise RuntimeError(_state.get("error") or "Speech model not available.")
    import numpy as np
    lang = lang if lang in ("ta", "en") else "ta" if lang is None else None
    samples = decode(audio)
    audio_s = round(len(samples) / 16000, 2)
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    out = {"text": "", "language": lang, "seconds": 0.0, "audio_s": audio_s, "peak": round(peak, 4)}
    if audio_s < 0.3 or peak < 0.002:
        out["reason"] = "silent"                                       # nothing reached the microphone
        return out
    # laptop mic arrays often record very quietly: bring the loudest part up to ~90% before recognising
    samples = samples * min(30.0, 0.9 / peak)
    # 1 s of silence on both sides: on a short clip (~2 s) Whisper often picked the wrong script (Hindi / Urdu letters
    # for Tamil speech); with the padding it writes Tamil (voice probe, 2026-12-27)
    pad = np.zeros(int(16000 * PAD_S), dtype=samples.dtype)
    samples = np.concatenate([pad, samples, pad])
    prompt = prompt_for(vendor_id, lang)             # this vendor's dish names (read before the model lock)
    t0 = time.time()
    rejected = False
    with _run_lock:
        # 1) with voice detection (skips silence and noise); 2) if that found nothing, the whole recording.
        # The prompt is this vendor's dishes + shop words. On a quiet mic Whisper can read a prompt back: such an
        # answer is thrown away (_prompt_echo / _echo) and the recording is read again WITHOUT the prompt.
        for vad, use_prompt in ((True, True), (False, True), (True, False)) if prompt else ((True, False), (False, False)):
            segments, info = _model.transcribe(
                samples, language=lang, task="transcribe", beam_size=1, best_of=1, vad_filter=vad,   # greedy: fast on CPU
                vad_parameters={"threshold": 0.3, "min_silence_duration_ms": 500, "speech_pad_ms": 300} if vad else None,
                # anti-hallucination: no syllable loops ("டிக்ஜின்னிவின்னி வின்னி..."), no text invented on noise.
                # A pass that loops (compression ratio) or is unsure (log prob) is decoded again a little warmer.
                repetition_penalty=REPETITION_PENALTY, no_repeat_ngram_size=NO_REPEAT_NGRAM,
                compression_ratio_threshold=1.8, log_prob_threshold=-0.8, no_speech_threshold=0.65,
                condition_on_previous_text=False, initial_prompt=prompt if use_prompt else None, without_timestamps=True,
                temperature=(0.0, 0.2, 0.4),
                hotwords=hints(lang))
            kept = []
            segments = list(segments)
            for s in segments:
                s_text = devanagari_to_tamil(s.text) if lang == "ta" else s.text
                if s_text != s.text:
                    s = dataclasses.replace(s, text=s_text)
                if s.no_speech_prob >= 0.65:
                    continue
                # still looping / still guessing after the retries: noise, not speech
                if s.compression_ratio > 2.4 or s.avg_logprob < -1.2 or _looping(s.text):
                    rejected = True
                    continue
                kept.append(s.text)
            text = clean(" ".join(kept))
            if text and not _hallucination(text, None) and not _looping(text) and not _echo(text) \
                    and not _prompt_echo(text, prompt if use_prompt else None):
                break
            rejected = rejected or bool(text)
            text = ""
    out.update(text=fix_speech(text, info.language), heard=text, language=info.language, seconds=round(time.time() - t0, 2),
               model=_loaded_name)
    if not text:
        out["reason"] = "noise" if rejected else "no_words"
    return out


# Devanagari letters Tamil has no letter of its own for -> the Tamil letter used for them
_DEVA_NEAR = {"ख": "க", "ग": "க", "घ": "க", "छ": "ச", "झ": "ஜ", "ठ": "ட", "ड": "ட", "ढ": "ட", "थ": "த", "द": "த",
              "ध": "த", "फ": "ப", "ब": "ப", "भ": "ப", "ऋ": "ரு", "ृ": "ு", "ं": "ம்", "ँ": "ம்", "़": "", "ॉ": "ொ", "ॅ": "ெ"}


def devanagari_to_tamil(text: str) -> str:
    """Whisper sometimes writes Tamil speech in Devanagari ("स्टाफ लिस्ट काट्टु"): the Indic blocks share one layout,
    so each letter moves to the Tamil block (+0x280); letters Tamil lacks take the nearest Tamil one. Other text stays."""
    if not re.search(r"[\u0900-\u097F]", text or ""):
        return text
    out = []
    for ch in text:
        if "\u0900" <= ch <= "\u097F":
            if ch in _DEVA_NEAR:
                out.append(_DEVA_NEAR[ch])
                continue
            t = chr(ord(ch) + 0x280)
            out.append(t if t.isprintable() and unicodedata.name(t, "") else "")
        else:
            out.append(ch)
    # Hindi drops the vowel of a word-final consonant; Tamil writes it with a pulli ("லிஸ்ட" -> "லிஸ்ட்")
    return re.sub(r"([\u0B95-\u0BB9])(?=[\s,.?!]|$)", "\\1\u0BCD", "".join(out))


def _looping(text: str) -> bool:
    """A syllable / word loop Whisper produces on noise: "டிக்ஜின்னிவின்னிவின்னிவின்னி", "na na na na na",
    "enna enna enna enna". Real questions repeat a word at most twice ("yaaru yaaru leave")."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t:
        return False
    if re.search(r"(.{2,8}?)(?:\s?\1){3,}", t):                 # the same 2-8 characters 4+ times in a row
        return True
    words = t.lower().split()
    if len(words) >= 6 and len(set(words)) <= len(words) / 3:   # mostly one or two words over and over
        return True
    letters = re.sub(r"\W", "", t)
    return len(letters) >= 20 and len(set(letters)) <= 4


# sentences Whisper invents on silence / noise from quiet laptop mics
_HALLUCINATED = re.compile(r"^(thank(s| you)( (so much|very much|for watching))?|you|bye|okay|subtitles? by .*|nandri|நன்றி|"
                           r"welcome to .*|this is the first time i'?ve ever been to .*|.*restaurant assistant.*|"
                           r"please subscribe.*|see you (next time|in the next video).*)\W*$", re.I)


# Whisper's subtitle-credit habit on hiss ("Altyazı M.K", "Sous-titres", "Untertitel", "字幕"), and letters of
# another language (ı, ş, ü, é ...): a Tamil / Tanglish / English shop question has none of them
_CREDIT = re.compile(r"altyaz|sous-?titr|untertit|sottotitol|legendas?\b|субтит|字幕|amara\.org", re.I)
_ALIEN = re.compile(r"[^\x00-\x7F\u0B80-\u0BFF\u20B9\u2018-\u201D\u2026\u00A0]")


def _hallucination(text: str, prompt: str) -> bool:
    return bool(_HALLUCINATED.match(text.lower().strip(" .?!")) or _CREDIT.search(text) or _ALIEN.search(text))


# Tanglish words as Whisper tends to spell them -> the spelling the assistant understands
_SPELLING = {
    # Tamil speech Whisper wrote in English letters (voice probe, edge-tts Tamil voices)
    "enneke": "inniku", "enneakkuu": "inniku", "enneakku": "inniku", "inaeku": "inniku", "innenki": "inniku",
    "inneke": "inniku", "enneku": "inniku", "innekku": "inniku", "yennaiku": "inniku",
    "evlover": "evlo", "yevlaava": "evlo", "yewanavu": "evlo", "yevlo": "evlo", "evlova": "evlo", "yevvalavu": "evlo",
    "liewu": "leave", "leevu": "leave", "leeve": "leave", "lievu": "leave",
    "yethanay": "ethana", "yathnay": "ethana", "ettenay": "ethana", "yattani": "ethana", "ethanay": "ethana",
    "yethana": "ethana", "ettanai": "ethana",
    "velay": "vela", "velae": "vela", "vele": "vela", "veli": "vela",
    "anavangu": "aanavanga", "vangge": "vanga", "vangay": "vanga", "seeravanker": "seiyuravanga",
    "atsu": "aachu", "aachu": "aachu", "viyabaram": "vyabaram", "kattu": "kaattu",
    "shard": "short", "yari": "yaaru", "yara": "yaaru",
    "yare": "yaaru", "yaare": "yaaru", "yaru": "yaaru", "yaro": "yaaru", "yanna": "enna", "ena": "enna", "yenna": "enna",
    "evalo": "evlo", "evvalo": "evlo", "evalavu": "evlo", "evvalavu": "evlo", "yaarwalavu": "evlo", "yawalavu": "evlo", "yavalavu": "evlo", "yavvalavu": "evlo", "yavalahu": "evlo",
    "yabalabu": "evlo", "yabbalahue": "evlo", "yavvalahul": "evlo", "evvalavu?": "evlo", "innu": "enna",
    "ivlo": "evlo", "kattu": "kaattu", "katu": "kaattu", "kaatu": "kaattu", "inaiku": "inniku", "innaiku": "inniku",
    "inniki": "inniku", "inaikku": "inniku", "naalaikku": "naalaiku", "nalaiku": "naalaiku", "pannunga": "pannunga",
    "pannu": "pannu", "panu": "pannu", "podunga": "podunga", "sollunga": "sollunga", "solu": "sollu", "masam": "maasam",
    "bono": "pona", "ponna": "pona", "biriyani": "biryani", "briyani": "biryani", "dosai": "dosa", "dosi": "dosa",
    "irukku": "irukku", "iruku": "irukku", "irukka": "irukka", "iruka": "irukka", "leve": "leave", "lave": "leave",
    "praise": "price", "sails": "sales", "salry": "salary", "staffs": "staff",
}


_LEARNED: dict = {"mtime": None, "rx": None, "map": {}}


def _learned() -> tuple:
    """The fixes speech_learn.py verified (data/learned_speech_fixes.json), re-read when the file changes."""
    import speech_learn
    try:
        m = speech_learn.FIXES_FILE.stat().st_mtime
    except OSError:
        m = None
    if m != _LEARNED["mtime"]:
        fixes = speech_learn.load_fixes() if m else {}
        rx = re.compile(r"(?<![\w\u0B80-\u0BFF])(" + "|".join(sorted(map(re.escape, fixes), key=len, reverse=True))
                        + r")(?![\w\u0B80-\u0BFF])", re.I) if fixes else None
        _LEARNED.update(mtime=m, rx=rx, map=fixes)
    return _LEARNED["rx"], _LEARNED["map"]


def fix_speech(text: str, language: str | None = None) -> str:
    """Every cleanup for recognized speech (browser or faster-whisper): the learned mishearings of this shop's
    vendors (whole words only), then the known Tamil-script repairs and Whisper spellings (normalize)."""
    if not text:
        return text
    rx, fixes = _learned()
    if rx:
        text = rx.sub(lambda m: fixes.get(m.group(0).lower(), m.group(0)), text)
    return normalize(text, language)


def normalize(text: str, language: str | None) -> str:
    """Common Whisper spellings of Tanglish words -> the usual ones. Tamil script: Tanglish spoken with English words
    ("எனக்கு ஆஃபர் போஸ்ட் கிரியேட் பண்ணு") becomes Latin Tanglish ("enakku offer poster create pannu"); pure Tamil
    stays in Tamil script (the assistant reads and answers it natively)."""
    if not text:
        return text
    if re.search(r"[\u0B80-\u0BFF]", text):
        import tanglish_normalizer
        text = tanglish_normalizer.from_tamil_script(text)
        if re.search(r"[\u0B80-\u0BFF]", text):
            return text

    def fix(m: re.Match) -> str:
        w = m.group(0)
        new = _SPELLING.get(w.lower())
        if not new:
            return w
        return new.capitalize() if w[0].isupper() and m.start() == 0 else new
    t = re.sub(r"[A-Za-z]+", fix, text)
    t = re.sub(r"(?<=\w),\s+(?=\w)", " ", t)                     # "Staff, list, kattu" -> "Staff list kaattu"
    for rx, rep in _SPLIT_WORDS:                                  # Tamil words Whisper split in two ("in ekku")
        t = rx.sub(rep, t)
    return t


_SPLIT_WORDS = [(re.compile(p, re.I), r) for p, r in [
    (r"\bin\s+ekku\b|\binn?\s+aiku\b", "inniku"),
    (r"\bsay\s*ra\s*vanga\b|\bsei\s*ra\s*vanga\b", "seiyuravanga"),
    (r"\b(?:gittay|kittay|gitta|kittae)\b", "kitta"),
    (r"\b(ethana|evlo)\s+(?:peter|peer|per)\b", r"\1 peru"),
]]
