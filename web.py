"""Vendor SLM web server: 5 isolated manager roles, an API for the Ziddu Vendor App, and a local test page.

    python web.py --dev      ->  test page at http://localhost:8000 (vendor ID + 5 tabs, no login)
    python web.py            ->  API only (the test page is switched off)
    Both also start the Poster (port 5000) and Video (port 5050) services if they are not running yet, wait
    until they are healthy, and stop them again on exit (services.py; SLM_MANAGE_SERVICES=0 switches it off).

API for the Vendor App (the app has already logged the vendor in):

    POST /api/ask
    Headers: X-API-Key: <SLM_API_KEY>      Content-Type: application/json
    Body:    {"vendor_id": 2, "role": "secretary" | "hr" | "sales" | "accounting" | "admin", "question": "..."}
    Reply:   {"answer": "...", "role": "...", "confirm": false}
         After an HR interview / hire / reject (test copy) also
         "whatsapp": {"to": "<name>", "label": "...", "text": "<message>", "url": "https://wa.me/91...?text=..."}
         and, for several candidates at once, "whatsapp_list": [ {...}, {...} ]
         When the question belongs to another manager, that manager answers it at once:
         "switch_to": "<role>", "handoff_greeting": "...", "handoff_answer": "...", "handoff_confirm": false
         ("answer" is then the short "passing your question to ..." message of the first manager)
         While a step-by-step change is being filled in (dish, offer, job post, candidate, hire, leave, ...):
         "form_data": {"form_type": "job_post", "fields": {...}, "step": "salary", "completed": false}
         ("completed" is true when every field is filled and the Yes / No is asked)
         After an offer poster / video was made (Personal Secretary, also after a hand-over to it):
         "media": {"type": "poster" | "video", "url": "<full url>"}
         (a poster url is on the Poster service; a video url is GET /media/video/<vendor_id>/<file>?sig=... on THIS
          server, which streams it from the Video service - playable in a plain <video> tag, no login needed;
          "source_url" is the Video service's own link)

One conversation is kept per (vendor_id, role), so the 5 managers never mingle.
"""
import hmac
import logging
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agent_router
import config as C
import language as L
import voice_stt
import voice_tts
from secretary import NAME, Secretary

# SLM_HOST=0.0.0.0 on a server so the Vendor App can reach the API (default: this machine only)
HOST, PORT = os.getenv("SLM_HOST", "127.0.0.1"), int(os.getenv("SLM_PORT", "8000"))
DEV = False   # set by `python web.py --dev`: enables the local test page and its /dev/ endpoints
PAGE = (Path(__file__).parent / "chat.html").read_text(encoding="utf-8")
LOG_FILE = Path(__file__).parent / "logs" / "chat.log"

# ---------------------------------------------------------------- conversations per (source, vendor, role)
_sessions: dict[tuple, dict] = {}       # key -> {"sec": Secretary, "lock": Lock, "last": time}
_sessions_lock = threading.Lock()
_log_lock = threading.Lock()
log = logging.getLogger("web")


def get_secretary(source: str, vendor_id: int, role: str) -> dict:
    """source: 'api' (the Vendor App) or 'dev' (the local test page) - kept apart as well."""
    role = C.ROLE_ALIASES.get(role, role)
    key = (source, vendor_id, role)
    now = time.time()
    with _sessions_lock:
        for k in [k for k, s in _sessions.items() if now - s["last"] > C.SESSION_IDLE_S]:
            del _sessions[k]                    # forget idle conversations
        s = _sessions.get(key)
        if s is None:
            s = {"sec": Secretary(vendor_id, role), "lock": threading.Lock(), "last": now}
            s["sec"].delegate_tasks = True      # behind the API a task goes to its owner agent (agent_router.py)
            _sessions[key] = s
        s["last"] = now
        return s


def reset_conversations(source: str, vendor_id: int):
    with _sessions_lock:
        for k in [k for k in _sessions if k[0] == source and k[1] == vendor_id]:
            del _sessions[k]
    agent_router.reset(source, vendor_id)


def log_chat(source, vendor_id, role, question, sec, answer):
    """Local log of every question (to find and fix wrong answers). Stays on this PC."""
    import datetime as _dt
    one_line = lambda s: (s or "-").replace("\n", " | ")[:400]
    entry = (f"{_dt.datetime.now():%Y-%m-%d %H:%M:%S}  {source} vendor={vendor_id} role={role}\n"
             f"  Q: {question}\n  EN: {one_line(getattr(sec, 'last_english', None))}\n"
             f"  SQL: {one_line(getattr(sec, 'last_sql', None))}\n  A: {one_line(answer)}\n")
    with _log_lock:
        LOG_FILE.parent.mkdir(exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(entry)


def parse_request(req: dict):
    """-> (vendor_id, role, question) or raises ValueError with a safe message."""
    try:
        vendor_id = int(req.get("vendor_id"))
    except (TypeError, ValueError):
        raise ValueError("vendor_id must be a number.")
    role = str(req.get("role") or C.DEFAULT_ROLE).lower().strip()
    if role not in C.ROLES:
        raise ValueError(f"role must be one of: {', '.join(C.ROLES)}.")
    question = str(req.get("question", "")).strip()[:1000]
    if not question:
        raise ValueError("question is empty.")
    return vendor_id, role, question


def resume_data_of(req: dict) -> dict | None:
    """Optional "resume_data" (one object or a list) -> {applicant_id: fields}, types checked (resume_data.clean)."""
    if not req.get("resume_data"):
        return None
    import resume_data
    return resume_data.clean(req.get("resume_data")) or None


def page_context_of(req: dict) -> str | None:
    """Optional page_context: the screen the app has open ("home", "job_post", "applicants", "shortlist", "staff",
    "attendance_pay", "reports"). Missing = keep the last one; anything else = no page."""
    if "page_context" not in req:
        return None
    p = str(req.get("page_context") or "").strip().lower()
    import page_reader
    return p if p in page_reader.PAGES else ""


def _whatsapp_fields(out: dict, whatsapp: list[dict]) -> None:
    if whatsapp:                                 # HR change: ready messages for the candidates
        items = [{"to": w["to"], "label": w["label"], "text": w["text"], "url": w["url"]} for w in whatsapp]
        out["whatsapp"] = items[0]               # the first one (one candidate: the only one)
        if len(items) > 1:
            out["whatsapp_list"] = items         # several candidates: one button each


_health = {"at": 0.0, "report": None}
_health_lock = threading.Lock()


def health_report(max_age_s: float = 5.0) -> dict:
    """GET /api/health: the 5 manager agents + Poster Engine + Video Engine behind this one URL (cached 5 s).
    The agents answer from ziddu_db, so they are ready when the database is reachable; the local model (Ollama)
    is only a fallback for unusual questions and is reported, but does not make anything "down"."""
    import requests
    import services
    with _health_lock:
        if _health["report"] and time.time() - _health["at"] < max_age_s:
            return _health["report"]
        try:
            from secretary import connect
            conn = connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                db_ok = True
            finally:
                conn.close()
        except Exception:
            db_ok = False
        try:
            model_ok = requests.get(f"{C.OLLAMA_URL}/api/tags", timeout=2).status_code == 200
        except requests.RequestException:
            model_ok = False
        svc = services.status()
        agents = [{"id": r, "name": L.TAB_NAMES[r], "online": db_ok} for r in C.ROLES]
        engines = {"poster": {"name": "Poster Engine", **svc["poster"]}, "video": {"name": "Video Engine", **svc["video"]}}
        report = {
            "ok": db_ok and all(e["online"] for e in engines.values()),
            "agents": agents,
            "agents_online": sum(a["online"] for a in agents),
            "engines": engines,
            "database": db_ok,
            "model": {"name": "Ollama (fallback)", "online": model_ok},
            "speech": {"name": "Speech to text (faster-whisper)", **voice_stt.status()},
            "url": C.SLM_PUBLIC_URL,
            "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        _health.update(at=time.time(), report=report)
        return report


def refresh_poster(req: dict) -> dict:
    """POST /api/poster/refresh {vendor_id, dish, offer_text?, discount?, language?, format?, lang?}
    -> {ok, text, media{type, url, refresh}} : the same poster in a new colour / layout."""
    import media_bridge as MB
    try:
        vendor_id = int(req.get("vendor_id"))
    except (TypeError, ValueError):
        raise ValueError("vendor_id must be a number.")
    if not str(req.get("dish") or "").strip():
        raise ValueError("dish is required.")
    lang = req.get("lang") if req.get("lang") in (MB.EN, MB.TA, MB.TANGLISH) else None
    res = MB.bridge().refresh_poster(vendor_id, req, lang)
    return {"ok": res["ok"], "text": res["text"], "media": res.get("media"), "reason": res.get("reason")}


def answer(source: str, vendor_id: int, role: str, question: str, page_context: str | None = None,
           resume_data: dict | None = None) -> dict:
    role = C.ROLE_ALIASES.get(role, role)
    s = get_secretary(source, vendor_id, role)
    route = agent_router.state(source, vendor_id)
    if route.active != role:                     # the vendor opened another tab themselves
        route.moved(route.active, role, "tab", question, None)
    with s["lock"]:                              # one question at a time per conversation
        s["sec"].previous_role = route.previous  # "munnadi irundha manager ku po"
        if resume_data:                          # the app's resume details for this vendor's applicants (resume_data.py)
            s["sec"].resume_data = {**(getattr(s["sec"], "resume_data", None) or {}), **resume_data}
        reply = s["sec"].ask(question, page_context=page_context)
        confirm = s["sec"].awaiting_confirm
        whatsapp = s["sec"].take_whatsapp_all()
        target = getattr(s["sec"], "switch_to", None)
        form = s["sec"].form_data
        media = s["sec"].take_media()
        media_items = s["sec"].take_media_items() if hasattr(s["sec"], "take_media_items") else []
        lang = getattr(s["sec"], "last_lang", L.EN)
        ui = dict(getattr(s["sec"], "ui", None) or {})
        kind = getattr(s["sec"], "switch_kind", None)
        said_sales = getattr(s["sec"], "switch_sales", None)
        params = agent_router.task_params(s["sec"]) if target else {}
    log_chat(source, vendor_id, role, question, s["sec"], reply)
    out = {"answer": reply, "role": role, "confirm": confirm}
    out.update(ui)                               # screen / action / applicants ... for the mobile app
    if media:                                    # an offer poster / video made by the Personal Secretary
        out["media"] = media
    if len(media_items) > 1:                     # "poster and video": every item (out["media"] stays the first)
        out["media_items"] = media_items
    if form:                                     # a step-by-step change is being filled in: the app can show it as a form
        out["form_data"] = form
    _whatsapp_fields(out, whatsapp)
    if target and target in C.ROLES and target != role:
        # the question belongs to another manager of the SAME vendor: ask it there, so the vendor need not repeat it
        visited = {role}
        asked = getattr(s["sec"], "switch_question", None)
        ask_q = asked or question
        ask_lang = getattr(s["sec"], "switch_lang", None) if asked else None
        try:
          while target and target in C.ROLES and target not in visited:
            visited.add(target)
            t = get_secretary(source, vendor_id, target)
            with t["lock"]:
                agent_router.carry(params, t["sec"])   # the dish / offer already given: never asked again
                b_reply = t["sec"].ask(ask_q, lang=ask_lang)
                b_confirm = t["sec"].awaiting_confirm
                b_whatsapp = t["sec"].take_whatsapp_all()
                b_form = t["sec"].form_data
                b_media = t["sec"].take_media()
                b_items = t["sec"].take_media_items() if hasattr(t["sec"], "take_media_items") else []
                next_target = getattr(t["sec"], "switch_to", None)
                next_asked = getattr(t["sec"], "switch_question", None)
                next_lang = getattr(t["sec"], "switch_lang", None)
                b_ui = dict(getattr(t["sec"], "ui", None) or {})
            log_chat(source, vendor_id, target, ask_q, t["sec"], b_reply)
            if next_target and next_target in C.ROLES and next_target not in visited:
                target = next_target
                if next_asked:
                    ask_q = next_asked
                    ask_lang = next_lang
                continue
            break
        except Exception as e:                   # the switch did not happen: never say it did
            log.warning("handoff %s -> %s failed: %s", role, target, e)
            lang = lang if lang in (L.EN, L.TA, L.TANGLISH) else L.EN
            out["answer"] = agent_router.failed(target, lang)
            out["routing"] = {"active_agent": role, "previous_agent": route.previous, "switched": False}
            _speakable(out)
            return out
        lang = lang if lang in (L.EN, L.TA, L.TANGLISH) else L.EN
        out["answer"] = reply if asked else L.msg("handoff", lang, there=L.ROLE_NAMES[target][lang])
        if kind:                                 # agent_router switch: confirmed only now that it worked
            out["answer"] = agent_router.switched(target, lang, auto=kind == "auto", sales=bool(said_sales))
        route.moved(role, target, kind or "handoff", question, ask_q, params)
        out.update(switch_to=target, handoff_greeting=L.msg(f"greeting_{target}", lang),
                   handoff_answer=b_reply, handoff_confirm=b_confirm)
        _whatsapp_fields(out, b_whatsapp)
        if b_form:
            out["form_data"] = b_form
        if b_media:
            out["media"] = b_media
        out.update(b_ui)                         # the other tab's screen / action
        if len(b_items) > 1:
            out["media_items"] = b_items
    out["routing"] = {"active_agent": route.active, "previous_agent": route.previous, "switched": bool(out.get("switch_to"))}
    _speakable(out)
    return out


def _speakable(out: dict) -> None:
    """Every answer leaves TTS ready (no markdown / strikethrough); the formatted text stays as display_answer."""
    from secretary import clean_tts_text
    for key, shown in (("answer", "display_answer"), ("handoff_answer", "handoff_display_answer")):
        raw = out.get(key)
        if isinstance(raw, str) and raw:
            clean = clean_tts_text(raw)
            if clean != raw:
                out[shown] = raw
                out[key] = clean


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}
_legacy_warned = set()


def _host_only(value: str) -> str:
    v = (value or "").strip().lower()
    if v.startswith("["):                                  # [::1]:8000
        return v[: v.find("]") + 1] if "]" in v else v
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


class Handler(BaseHTTPRequestHandler):
    def _key_ok(self) -> bool:
        return hmac.compare_digest(self.headers.get("X-API-Key", "").encode(), C.SLM_API_KEY.encode())

    def _dev_local(self) -> bool:
        """--dev's key-less pages: only this computer (loopback client) and a localhost Host / Origin (no DNS rebinding)."""
        client = (self.client_address[0] if self.client_address else "") or ""
        if not (client.startswith("127.") or client in ("::1", "::ffff:127.0.0.1")):
            return False
        if _host_only(self.headers.get("Host", "")) not in _LOCAL_HOSTS:
            return False
        origin = self.headers.get("Origin")
        if origin and origin != "null":
            from urllib.parse import urlparse
            if (urlparse(origin).hostname or "").lower() not in {"localhost", "127.0.0.1", "::1"}:
                return False
        return True

    def _dev_open(self) -> bool:
        """A key-less dev request is allowed: --dev and from this computer."""
        return DEV and self._dev_local()

    def _vendor_denied(self, vendor_id) -> str | None:
        """S1: the X-Vendor-Token must be for this vendor_id (SLM_VENDOR_AUTH=required); legacy = temporary, logged."""
        import vendor_auth
        token = self.headers.get("X-Vendor-Token")
        why = vendor_auth.check(token, vendor_id)
        if why is None and not token and vendor_id not in _legacy_warned:
            _legacy_warned.add(vendor_id)
            print(f"WARNING: legacy auth (TEMPORARY) - vendor {vendor_id} asked without X-Vendor-Token. "
                  "Set SLM_VENDOR_AUTH=required once the Vendor App backend sends tokens.")
        return why

    def _send(self, code, body, ctype="application/json"):
        data = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if "charset" not in ctype else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def _json(self):
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise ValueError("Content-Type must be application/json.")
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n > 65536:                            # resume_data for a page of applicants fits; anything bigger is refused
            raise ValueError("Request too large.")
        return json.loads(self.rfile.read(n) or b"{}")

    def _audio_body(self) -> tuple[bytes, str | None]:
        """The audio of a /api/stt request and the language hint (?lang=ta|en, a 'lang' form field or X-Lang)."""
        from urllib.parse import parse_qs, urlparse
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n <= 0:
            raise ValueError("No audio received.")
        if n > voice_stt.MAX_BYTES:
            raise ValueError("The recording is too long.")
        body = self.rfile.read(n)
        lang = (parse_qs(urlparse(self.path).query).get("lang") or [self.headers.get("X-Lang", "")])[0].lower()[:2] or None
        ctype = self.headers.get("Content-Type", "")
        if ctype.lower().startswith("multipart/form-data"):
            from email.parser import BytesParser
            from email.policy import HTTP
            msg = BytesParser(policy=HTTP).parsebytes(f"Content-Type: {ctype}\r\n\r\n".encode() + body)
            audio = None
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if name == "lang":
                    lang = (part.get_content() or "").strip().lower()[:2] or lang
                elif name == "audio" or (audio is None and part.get_filename()):
                    audio = part.get_payload(decode=True)
            body = audio or b""
        return body, (lang if lang in ("ta", "en") else None)

    # ---------------------------------------------------------- GET
    def do_GET(self):
        if DEV and (self.path == "/" or self.path.startswith("/dev/")) and not self._dev_local():
            return self._send(403, {"error": "The test page is only for this computer (localhost)."})
        if self.path == "/":
            if not DEV:
                return self._send(404, "The test page is only available with: python web.py --dev",
                                  "text/plain")
            roles = [{"id": r, "name": L.TAB_NAMES[r], "greeting": L.MSG[f"greeting_{r}"][L.EN]}
                     for r in C.ROLES]
            return self._send(200, PAGE.replace("{{NAME}}", NAME).replace("{{ROLES_JSON}}", json.dumps(roles)),
                              "text/html")
        if self.path.startswith("/dev/vendor"):
            if not DEV:
                return self._send(404, {"error": "Not found"})
            from urllib.parse import parse_qs, urlparse
            try:
                vid = int(parse_qs(urlparse(self.path).query).get("id", [""])[0])
                sec = get_secretary("dev", vid, C.DEFAULT_ROLE)["sec"]
                return self._send(200, {"vendor_id": vid, "vendor_name": sec.vendor_name,
                                        "briefing": sec.briefing()})
            except (ValueError, TypeError):
                return self._send(404, {"error": "No vendor found with that ID."})
        if self.path.startswith("/media/video/"):
            return self._video()
        if self.path.startswith("/media/menu/"):
            return self._menu_photo()
        if self.path.startswith("/media/poster?"):
            return self._poster_download()
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if self.path == "/api/health":
            return self._send(200, health_report())
        self._send(404, {"error": "Not found"})

    def _menu_photo(self):
        """GET /media/menu/<vendor_id>/<filename> -> serve uploaded menu item photo safely."""
        import menu_editor as ME
        from urllib.parse import urlparse
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        if len(parts) != 4 or not parts[2].isdigit():
            return self._send(404, {"error": "Photo not found."})
        vid, fname = parts[2], parts[3]
        if ".." in fname or "/" in fname or "\\" in fname:
            return self._send(403, {"error": "Invalid path."})
        fpath = ME.PHOTO_DIR / vid / fname
        if not fpath.is_file():
            return self._send(404, {"error": "Photo not found."})
        ext = fpath.suffix.lower()
        ctype = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(ext, "application/octet-stream")
        data = fpath.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    # ---------------------------------------------------------- offer videos (signed link, works with and without --dev)
    def _video(self):
        """GET /media/video/<vendor_id>/<file>?sig=...  -> the video, streamed from the Video Service (Range supported)."""
        import requests
        from urllib.parse import parse_qs, urlparse
        import media_bridge as MB
        u = urlparse(self.path)
        parts = u.path.split("/")                     # ['', 'media', 'video', vid, file]
        sig = parse_qs(u.query).get("sig", [""])[0]
        if len(parts) != 5 or not parts[3].isdigit() or not MB.check_video_sig(int(parts[3]), parts[4], sig):
            return self._send(403, {"error": "Invalid or missing video link."})
        try:
            r = MB.bridge().open_video(int(parts[3]), parts[4], self.headers.get("Range"))
        except Exception:
            return self._send(503, {"error": "The Video generator service is offline right now."})
        try:
            if r.status_code not in (200, 206):
                return self._send(404 if r.status_code == 404 else 502, {"error": "Video not available."})
            self.send_response(r.status_code)
            for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified", "ETag"):
                if r.headers.get(h):
                    self.send_header(h, r.headers[h])
            if not r.headers.get("Accept-Ranges"):
                self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            try:
                for chunk in r.iter_content(64 * 1024):
                    if chunk:
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError, requests.RequestException):
                pass                                  # the player stopped / seeked: normal
        finally:
            r.close()

    def _poster_download(self):
        """GET /media/poster?url=<poster url>&name=<file name> -> the poster as a download. The poster lives on the
        Poster service (another origin), where a browser ignores the download attribute. Only that service's
        own static files are fetched: never any other address."""
        import requests
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(self.path).query)
        url = q.get("url", [""])[0]
        base, u = urlparse(C.POSTER_SERVICE_URL), urlparse(url)
        if (u.scheme, u.netloc) != (base.scheme, base.netloc) or not u.path.startswith(("/output/", "/static/")) \
                or ".." in u.path:
            return self._send(403, {"error": "Only posters from the Poster service can be downloaded here."})
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", q.get("name", ["offer_poster.jpg"])[0])[:80] or "offer_poster.jpg"
        try:
            r = requests.get(url, timeout=30)
        except requests.RequestException:
            return self._send(503, {"error": "The Poster generator service is offline right now."})
        ctype = r.headers.get("Content-Type", "")
        if r.status_code != 200 or not ctype.startswith("image/"):
            return self._send(404, {"error": "Poster not available."})
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(r.content)))
        self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(r.content)

    # ---------------------------------------------------------- POST
    def do_POST(self):
        try:
            if self.path == "/api/ask":
                key = self.headers.get("X-API-Key", "")
                if not hmac.compare_digest(key.encode(), C.SLM_API_KEY.encode()):
                    return self._send(401, {"error": "Invalid or missing X-API-Key."})
                req = self._json()
                vendor_id, role, question = parse_request(req)
                denied = self._vendor_denied(vendor_id)
                if denied:
                    return self._send(403, {"error": denied})
                return self._send(200, answer("api", vendor_id, role, question, page_context_of(req), resume_data_of(req)))

            if self.path in ("/dev/ask", "/dev/reset"):
                if not DEV:
                    return self._send(404, {"error": "Not found"})
                if not self._dev_local():
                    return self._send(403, {"error": "The test page is only for this computer (localhost)."})
                req = self._json()
                if self.path == "/dev/reset":
                    reset_conversations("dev", int(req.get("vendor_id")))
                    return self._send(200, {"ok": True})
                vendor_id, role, question = parse_request(req)
                return self._send(200, answer("dev", vendor_id, role, question, page_context_of(req), resume_data_of(req)))

            if self.path == "/api/poster/refresh":
                # same dish + offer, a fresh Studio design. The API key, or the local dev chat page.
                key = self.headers.get("X-API-Key", "")
                if not (self._dev_open() or self._key_ok()):
                    return self._send(401, {"error": "Invalid or missing X-API-Key."})
                req = self._json()
                if not self._dev_open():
                    try:
                        denied = self._vendor_denied(int(req.get("vendor_id")))
                    except (TypeError, ValueError):
                        denied = None                    # refresh_poster answers a bad vendor_id itself
                    if denied:
                        return self._send(403, {"error": denied})
                return self._send(200, refresh_poster(req))

            if self.path == "/api/stt/normalize":
                # text heard by the browser's own speech recognition -> the same cleanup as faster-whisper output
                key = self.headers.get("X-API-Key", "")
                if not (self._dev_open() or self._key_ok()):
                    return self._send(401, {"error": "Invalid or missing X-API-Key."})
                req = self._json()
                text = str(req.get("text") or "")[:2000].strip()
                lang = "ta" if str(req.get("lang") or "").startswith("ta") else "en"
                try:
                    import tanglish_normalizer
                    clean = voice_stt.fix_speech(text, lang)
                    # repaired: a known mishearing was fixed ("செய்து ஆயிருக்கு" -> "sales evlo aayirukku"), so the page
                    # shows what it understood
                    return self._send(200, {"text": clean, "repaired": tanglish_normalizer.repair_voice(text) != text})
                except Exception:
                    return self._send(200, {"text": text})

            if self.path == "/api/stt/log":
                # one voice message as text (never audio): heard -> cleaned -> what was finally sent. A vendor's
                # corrections teach speech_learn.py the shop's recurring mishearings.
                key = self.headers.get("X-API-Key", "")
                if not (self._dev_open() or self._key_ok()):
                    return self._send(401, {"error": "Invalid or missing X-API-Key."})
                req = self._json()
                if str(req.get("sent") or "").strip():
                    import speech_learn
                    speech_learn.log_transcript(req)
                return self._send(200, {"ok": True})

            if self.path.split("?")[0] == "/api/menu/photo":
                import menu_editor as ME
                from email.parser import BytesParser
                from email.policy import HTTP
                from urllib.parse import parse_qs, urlparse
                key = self.headers.get("X-API-Key", "")
                if not (self._dev_open() or self._key_ok()):
                    return self._send(401, {"ok": False, "error": "Invalid or missing X-API-Key."})
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return self._send(400, {"ok": False, "error": "Invalid Content-Length."})
                if n <= 0:
                    return self._send(400, {"ok": False, "error": "No photo received."})
                if n > ME.MAX_PHOTO_BYTES + 65536:
                    return self._send(413, {"ok": False, "error": "Photo is too large (max 5 MB)."})
                ctype = self.headers.get("Content-Type", "")
                if not ctype.lower().startswith("multipart/form-data"):
                    return self._send(400, {"ok": False, "error": "Content-Type must be multipart/form-data."})
                raw = self.rfile.read(n)
                msg = BytesParser(policy=HTTP).parsebytes(f"Content-Type: {ctype}\r\n\r\n".encode() + raw)
                qs = parse_qs(urlparse(self.path).query)
                vid_s = (qs.get("vendor_id") or [self.headers.get("X-Vendor-Id", "")])[0]
                item_s = (qs.get("menu_item_id") or [""])[0]
                src = (qs.get("source") or ["api"])[0]
                photo_bytes, fname, p_ctype = b"", "", ""
                for part in msg.iter_parts():
                    pname = part.get_param("name", header="content-disposition")
                    if pname == "vendor_id":
                        vid_s = (part.get_content() or "").strip()
                    elif pname == "menu_item_id":
                        item_s = (part.get_content() or "").strip()
                    elif pname == "source":
                        src = (part.get_content() or "").strip() or src
                    elif pname in ("photo", "image", "file") or (not photo_bytes and part.get_filename()):
                        photo_bytes = part.get_payload(decode=True) or b""
                        fname = part.get_filename() or ""
                        p_ctype = part.get_content_type() or ""
                if not str(vid_s).isdigit():
                    return self._send(400, {"ok": False, "error": "vendor_id is required."})
                vid = int(vid_s)
                if not self._dev_open():
                    denied = self._vendor_denied(vid)
                    if denied:
                        return self._send(403, {"ok": False, "error": denied})
                try:
                    saved = ME.save_menu_photo(vid, photo_bytes, fname, p_ctype)
                except ValueError as ve:
                    err = str(ve)
                    code = 413 if "too large" in err.lower() else 415 if "unsupported" in err.lower() else 400
                    return self._send(code, {"ok": False, "error": err})
                menu_item_id = int(item_s) if str(item_s).isdigit() else None
                if menu_item_id is not None:
                    if not ME.attach_menu_photo(vid, menu_item_id, saved["photo_url"]):
                        return self._send(404, {"ok": False, "error": "Menu item not found for this vendor."})
                with _sessions_lock:
                    conv = _sessions.get((src, vid, "admin"))
                if conv and getattr(conv["sec"], "menu", None) and conv["sec"].menu.pending:
                    p = conv["sec"].menu.pending
                    if p.action == "add":
                        p.data["photo"] = saved["photo_url"]
                        p.data["photo_checked"] = True
                return self._send(200, {
                    "ok": True,
                    "vendor_id": vid,
                    "menu_item_id": menu_item_id,
                    "filename": saved["filename"],
                    "photo_path": saved["photo_path"],
                    "photo_url": saved["photo_url"],
                })

            if self.path.split("?")[0] == "/api/stt":
                # recorded mic audio (webm / ogg / wav; raw body or multipart field "audio") -> {"text": ...}
                key = self.headers.get("X-API-Key", "")
                if not (self._dev_open() or self._key_ok()):
                    return self._send(401, {"error": "Invalid or missing X-API-Key."})
                audio, lang = self._audio_body()
                from urllib.parse import parse_qs, urlparse
                vid = (parse_qs(urlparse(self.path).query).get("vendor_id") or [self.headers.get("X-Vendor-Id", "")])[0]
                vid = int(vid) if str(vid).isdigit() else None     # only used for that vendor's dish names
                if vid is not None and not self._dev_open():
                    denied = self._vendor_denied(vid)
                    if denied:
                        return self._send(403, {"error": denied})
                try:
                    return self._send(200, voice_stt.transcribe(audio, lang, vid))
                except RuntimeError:
                    return self._send(503, {"error": "The speech model is not ready yet. Please try again in a moment.",
                                            "speech": voice_stt.status()})

            if self.path == "/api/tts":
                # a reply read aloud (MP3, neural voice). The API key, or the local dev chat page.
                key = self.headers.get("X-API-Key", "")
                if not (self._dev_open() or self._key_ok()):
                    return self._send(401, {"error": "Invalid or missing X-API-Key."})
                req = self._json()
                lang = req.get("lang") if req.get("lang") in (L.EN, L.TA, L.TANGLISH) else None
                voice, spoken, browser_lang = voice_tts.plan(str(req.get("text") or ""), lang)
                if not spoken:
                    return self._send(400, {"error": "Nothing to say."})
                try:
                    audio = voice_tts.synthesize(voice, spoken)
                except Exception:
                    # offline / service refused: the page speaks it with the browser voice instead
                    return self._send(503, {"error": "Voice service unavailable.", "text": spoken, "lang": browser_lang})
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Content-Length", str(len(audio)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Voice", voice)
                self.end_headers()
                self.wfile.write(audio)
                return

            return self._send(404, {"error": "Not found"})
        except ValueError as e:
            msg = str(e)
            if "not found" in msg.lower():
                return self._send(404, {"error": "No vendor found with that ID."})
            return self._send(400, {"error": msg})
        except json.JSONDecodeError:
            return self._send(400, {"error": "Body must be valid JSON."})
        except Exception as e:  # keep the server alive, answer politely
            print("error:", repr(e), flush=True)
            return self._send(500, {"error": "Sorry, I am unable to respond at the moment. "
                                             "Please make sure the database and Ollama are running."})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    DEV = "--dev" in sys.argv
    if DEV and _host_only(HOST) not in _LOCAL_HOSTS:
        sys.exit(f"Refusing to start: --dev (no login) needs SLM_HOST=127.0.0.1, not {HOST}.")
    if C.VENDOR_AUTH not in ("legacy", "required"):
        sys.exit("Refusing to start: SLM_VENDOR_AUTH must be legacy or required.")
    bad = C.insecure_settings()
    if bad and not DEV and os.getenv("SLM_ALLOW_INSECURE", "0") != "1":
        sys.exit("Refusing to start: these settings are still on a built-in default or empty - set them in .env:\n  - "
                 + "\n  - ".join(bad) + "\n(Only for a local test run: SLM_ALLOW_INSECURE=1)")
    for w in [f"{b} is a built-in default / empty" for b in bad] + C.insecure_warnings():
        print(f"WARNING: {w}")
    if DEV:
        print("*** DEV MODE: test page with vendor ID + 5 manager tabs, no login. For local testing only. ***")
    import signal

    import services
    # a clean start every time: stale servers on this port (and the Poster / Video ports, which are restarted
    # below) are stopped first, so an old copy can never keep answering. SLM_FREE_PORTS=0 switches it off.
    if os.getenv("SLM_FREE_PORTS", "1") != "0":
        # the Poster / Video ports only for the main server (8000): a second copy on another port (tests) shares them
        ports = [PORT] + (services.media_ports() if C.MANAGE_SERVICES and PORT == 8000 else [])
        print(f"Clearing ports {', '.join(map(str, ports))}...")
        stopped = services.free_ports(ports)
        print(f"  {len(stopped)} stale process(es) stopped." if stopped else "  All free.")
        left = services.listening(PORT)
        if left:                         # never start the media services for a server that cannot get its port
            print(f"ERROR: port {PORT} is still used by process {', '.join(map(str, left))} and could not be stopped.\n"
                  f"Close that window (or run: taskkill /F /PID {left[0]}) and start web.py again.")
            sys.exit(1)
    # the database first: the agents cannot answer without it (XAMPP's mysqld, started if port 3306 is closed)
    if os.getenv("SLM_START_MYSQL", "1") != "0":
        print("Database:")
        services.ensure_mysql()
    # the local SLM (Ollama) behind the agents' fallback for questions the rules do not know
    if os.getenv("SLM_START_OLLAMA", "1") != "0":
        print("Local model:")
        services.ensure_ollama()
    # the Poster / Video services: started here as child processes if they are not running yet,
    # and stopped again when this server stops (Ctrl+C, window closed, crash)
    if C.MANAGE_SERVICES:
        print("Media services:")
        services.start_all()
    for sig in ("SIGTERM", "SIGBREAK"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), lambda *a: sys.exit(0))      # -> atexit stops the children
    print(f"{NAME} API: POST http://localhost:{PORT}/api/ask  (X-API-Key header)")
    if DEV:
        print(f"Test page: http://localhost:{PORT}")
    voice_stt.preload()                  # the mic's speech model, loaded in the background (downloaded the first time)
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"     # Windows: SO_REUSEADDR lets a 2nd server share the port
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    # "localhost" is tried as IPv6 (::1) first on Windows: with only 127.0.0.1 listening, every request to
    # http://localhost:8000 waited ~2 s for that to fail. Also listen on ::1 - the IPv6 loopback, this computer only.
    if HOST == "127.0.0.1":
        try:
            import socket as _socket

            class _Loopback6(ThreadingHTTPServer):
                address_family = _socket.AF_INET6
            server6 = _Loopback6(("::1", PORT), Handler)
            threading.Thread(target=server6.serve_forever, name="http-ipv6", daemon=True).start()
        except OSError:
            pass                         # no IPv6 here: 127.0.0.1 still works
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        server.server_close()
        services.stop_all()
