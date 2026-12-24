"""Vendor SLM web server: 5 isolated manager roles, an API for the Ziddu Vendor App, and a local test page.

    python web.py --dev      ->  test page at http://localhost:8000 (vendor ID + 5 tabs, no login)
    python web.py            ->  API only (the test page is switched off)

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

One conversation is kept per (vendor_id, role), so the 5 managers never mingle.
"""
import hmac
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import config as C
import language as L
from secretary import NAME, Secretary

HOST, PORT = "127.0.0.1", int(os.getenv("SLM_PORT", "8000"))
DEV = False   # set by `python web.py --dev`: enables the local test page and its /dev/ endpoints
PAGE = (Path(__file__).parent / "chat.html").read_text(encoding="utf-8")
LOG_FILE = Path(__file__).parent / "logs" / "chat.log"

# ---------------------------------------------------------------- conversations per (source, vendor, role)
_sessions: dict[tuple, dict] = {}       # key -> {"sec": Secretary, "lock": Lock, "last": time}
_sessions_lock = threading.Lock()
_log_lock = threading.Lock()


def get_secretary(source: str, vendor_id: int, role: str) -> dict:
    """source: 'api' (the Vendor App) or 'dev' (the local test page) - kept apart as well."""
    key = (source, vendor_id, role)
    now = time.time()
    with _sessions_lock:
        for k in [k for k, s in _sessions.items() if now - s["last"] > C.SESSION_IDLE_S]:
            del _sessions[k]                    # forget idle conversations
        s = _sessions.get(key)
        if s is None:
            s = {"sec": Secretary(vendor_id, role), "lock": threading.Lock(), "last": now}
            _sessions[key] = s
        s["last"] = now
        return s


def reset_conversations(source: str, vendor_id: int):
    with _sessions_lock:
        for k in [k for k in _sessions if k[0] == source and k[1] == vendor_id]:
            del _sessions[k]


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


def _whatsapp_fields(out: dict, whatsapp: list[dict]) -> None:
    if whatsapp:                                 # HR change: ready messages for the candidates
        items = [{"to": w["to"], "label": w["label"], "text": w["text"], "url": w["url"]} for w in whatsapp]
        out["whatsapp"] = items[0]               # the first one (one candidate: the only one)
        if len(items) > 1:
            out["whatsapp_list"] = items         # several candidates: one button each


def answer(source: str, vendor_id: int, role: str, question: str) -> dict:
    s = get_secretary(source, vendor_id, role)
    with s["lock"]:                              # one question at a time per conversation
        reply = s["sec"].ask(question)
        confirm = s["sec"].awaiting_confirm
        whatsapp = s["sec"].take_whatsapp_all()
        target = getattr(s["sec"], "switch_to", None)
        form = s["sec"].form_data
        lang = getattr(s["sec"], "last_lang", L.EN)
    log_chat(source, vendor_id, role, question, s["sec"], reply)
    out = {"answer": reply, "role": role, "confirm": confirm}
    if form:                                     # a step-by-step change is being filled in: the app can show it as a form
        out["form_data"] = form
    _whatsapp_fields(out, whatsapp)
    if target and target in C.ROLES and target != role:
        # the question belongs to another manager of the SAME vendor: ask it there, so the vendor need not repeat it
        t = get_secretary(source, vendor_id, target)
        with t["lock"]:
            b_reply = t["sec"].ask(question)
            b_confirm = t["sec"].awaiting_confirm
            b_whatsapp = t["sec"].take_whatsapp_all()
            b_form = t["sec"].form_data
        log_chat(source, vendor_id, target, question, t["sec"], b_reply)
        lang = lang if lang in (L.EN, L.TA, L.TANGLISH) else L.EN
        out["answer"] = L.msg("handoff", lang, there=L.ROLE_NAMES[target][lang])
        out.update(switch_to=target, handoff_greeting=L.msg(f"greeting_{target}", lang),
                   handoff_answer=b_reply, handoff_confirm=b_confirm)
        _whatsapp_fields(out, b_whatsapp)
        if b_form:
            out["form_data"] = b_form
    return out


class Handler(BaseHTTPRequestHandler):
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
        if n > 10000:
            raise ValueError("Request too large.")
        return json.loads(self.rfile.read(n) or b"{}")

    # ---------------------------------------------------------- GET
    def do_GET(self):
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
                return self._send(200, {"vendor_id": vid, "vendor_name": sec.vendor_name})
            except (ValueError, TypeError):
                return self._send(404, {"error": "No vendor found with that ID."})
        if self.path == "/health":
            return self._send(200, {"ok": True})
        self._send(404, {"error": "Not found"})

    # ---------------------------------------------------------- POST
    def do_POST(self):
        try:
            if self.path == "/api/ask":
                key = self.headers.get("X-API-Key", "")
                if not hmac.compare_digest(key.encode(), C.SLM_API_KEY.encode()):
                    return self._send(401, {"error": "Invalid or missing X-API-Key."})
                vendor_id, role, question = parse_request(self._json())
                return self._send(200, answer("api", vendor_id, role, question))

            if self.path in ("/dev/ask", "/dev/reset"):
                if not DEV:
                    return self._send(404, {"error": "Not found"})
                req = self._json()
                if self.path == "/dev/reset":
                    reset_conversations("dev", int(req.get("vendor_id")))
                    return self._send(200, {"ok": True})
                vendor_id, role, question = parse_request(req)
                return self._send(200, answer("dev", vendor_id, role, question))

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
    if C.SLM_API_KEY == "ziddu_slm_secret_key":
        print("WARNING: SLM_API_KEY is the default value. Set your own before going live.")
    if DEV:
        print("*** DEV MODE: test page with vendor ID + 5 manager tabs, no login. For local testing only. ***")
    print(f"{NAME} API: POST http://localhost:{PORT}/api/ask  (X-API-Key header)")
    if DEV:
        print(f"Test page: http://localhost:{PORT}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
