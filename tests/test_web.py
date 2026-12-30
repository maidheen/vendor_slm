"""Web tests: the /api/ask endpoint for the Vendor App, the 5 isolated roles, and the local test page.

Needs the test server running:   python web.py --dev        (port 8000)
Also starts its own API-only server (no --dev) on port 8010, and stops it at the end.

    python tests\\test_web.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pymysql  # noqa: E402

import config as C  # noqa: E402

DEV = os.getenv("SLM_TEST_URL", "http://127.0.0.1:8000")
API_PORT = 8010
API = f"http://127.0.0.1:{API_PORT}"
KEY = C.SLM_API_KEY

db = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER, password=C.ADMIN_PASSWORD,
                     database=C.DB_NAME, autocommit=True)


def one(sql, *a):
    with db.cursor() as cur:
        cur.execute(sql, a) if a else cur.execute(sql)   # no args: '%' in DATE_FORMAT is not a placeholder
        r = cur.fetchone()
        return r[0] if r else None


def call(base, path, body=None, headers=None, method=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    h = {"Content-Type": "application/json"} if data is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(base + path, data=data, headers=h, method=method or ("POST" if data else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            txt = r.read().decode("utf-8")
            return r.status, (json.loads(txt) if txt.startswith("{") else txt)
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8")
        return e.code, (json.loads(txt) if txt.startswith("{") else txt)


def ask(base, vendor_id, role, question, key=KEY):
    return call(base, "/api/ask", {"vendor_id": vendor_id, "role": role, "question": question},
                {"X-API-Key": key} if key is not None else {})


results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"   !! {str(detail)[:300]}"), flush=True)


def has(text, n):
    return bool(re.search(rf"(?<![\d.,]){n}(?![\d])", str(text)))


def api_tests():
    print(f"\n===== API-only server (port {API_PORT}, no --dev) =====")
    # SLM_FREE_PORTS=0: this second server must never stop the running dev server's Poster / Video services
    # SLM_ALLOW_INSECURE=1: this local test server uses the built-in DB passwords (web.py refuses them otherwise)
    env = dict(os.environ, SLM_PORT=str(API_PORT), PYTHONUNBUFFERED="1", SLM_FREE_PORTS="0", SLM_ALLOW_INSECURE="1")
    proc = subprocess.Popen([sys.executable, "-u", "web.py"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:
                urllib.request.urlopen(API + "/health", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        staff2, staff13 = (one("SELECT COUNT(*) FROM staff WHERE vendor_id=%s", v) for v in (2, 13))
        lm2 = one("SELECT COUNT(*) FROM bills WHERE vendor_id=2 AND payment_status IN ('paid','success') AND "
                  "created_at >= DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m-01') AND "
                  "created_at < DATE_FORMAT(CURDATE(), '%Y-%m-01')")

        # --- security ---
        st, r = ask(API, 2, "hr", "How many staff do I have?", key=None)
        check("no X-API-Key -> 401", st == 401, (st, r))
        st, r = ask(API, 2, "hr", "How many staff do I have?", key="wrong-key")
        check("wrong X-API-Key -> 401", st == 401, (st, r))
        st, r = call(API, "/", method="GET")
        check("test page is switched off without --dev (404)", st == 404, st)
        st, r = call(API, "/dev/ask", {"vendor_id": 2, "role": "hr", "question": "hi"})
        check("/dev/ask is switched off without --dev (404)", st == 404, (st, r))
        st, r = ask(API, 2, "boss", "hi")
        check("unknown role -> 400", st == 400 and "role" in r.get("error", ""), (st, r))
        st, r = ask(API, 999999, "hr", "hi")
        check("unknown vendor -> 404", st == 404, (st, r))
        st, r = call(API, "/api/ask", raw=b"{not json", headers={"X-API-Key": KEY})
        check("broken JSON -> 400", st == 400, (st, r))
        st, r = ask(API, "abc", "hr", "hi")
        check("vendor_id not a number -> 400", st == 400, (st, r))
        st, r = ask(API, 2, "hr", "   ")
        check("empty question -> 400", st == 400, (st, r))

        # --- answers and reply shape ---
        st, r = ask(API, 2, "hr", "How many staff do I have?")
        check("HR answers staff count, reply has answer / role / confirm",
              st == 200 and has(r.get("answer"), staff2) and r.get("role") == "hr" and r.get("confirm") is False, r)
        st, r = ask(API, 2, "marketing", "How many staff do I have?")
        check("Marketing refuses staff and points to HR Manager",
              st == 200 and "HR Manager" in r["answer"] and not has(r["answer"], staff2), r)
        st, r = ask(API, 2, "accounting", "inniku sales evlo")
        check("Accounting answers daily sales/billing directly", st == 200 and re.search(r"Inniku|Today|bills", r.get("answer", ""), re.I) and "switch_to" not in r, r)
        st, r = ask(API, 2, "accounting", "arun inniku leave pottirukkaana?")
        check("Accounting refuses HR leave and points to HR Manager", st == 200 and "HR Manager" in r["answer"], r)

        # --- conversations never mingle between roles ---
        ask(API, 2, "marketing", "pona maasam sales evlo")
        st, r = ask(API, 2, "hr", "indha maasam?")
        check("a follow-up in HR does not continue the Marketing conversation",
              st == 200 and "bills" not in r["answer"].lower() and "sales" not in r["answer"].lower()[:40], r)
        st, r = ask(API, 2, "marketing", "indha maasam?")
        check("the same follow-up in Marketing continues the Marketing conversation",
              st == 200 and re.search(r"indha maasam|this month", r["answer"], re.I), r)
        st, r = ask(API, 2, "marketing", "pona maasam sales evlo")
        check("Marketing: last month's bill count is right", has(r.get("answer"), lm2), r)

        # --- two vendors, two roles, at the same time ---
        answers = {}

        def worker(v, role, n):
            answers[(v, role)] = [ask(API, v, role, "How many staff do I have?")[1].get("answer", "") for _ in range(n)]
        ts = [threading.Thread(target=worker, args=a) for a in ((2, "hr", 3), (13, "hr", 3), (2, "admin", 2))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        check(f"parallel: vendor 2 HR always gets its own count ({staff2})",
              all(has(a, staff2) for a in answers[(2, "hr")]), answers[(2, "hr")])
        check(f"parallel: vendor 13 HR always gets its own count ({staff13})",
              all(has(a, staff13) for a in answers[(13, "hr")]), answers[(13, "hr")])
        check("parallel: vendor 2 Admin refuses staff questions every time",
              all("HR Manager" in a for a in answers[(2, "admin")]), answers[(2, "admin")])

        # --- menu changes: confirm flag, Personal Secretary only ---
        st, r = ask(API, 2, "secretary", "add Ztest Api for 77")
        if not r.get("confirm"):                       # it may ask for the category first
            st, r = ask(API, 2, "secretary", one("SELECT category_name FROM menu_categories WHERE vendor_id=2 LIMIT 1"))
        check("secretary: adding a dish returns confirm = true", st == 200 and r.get("confirm") is True, r)
        st, r = ask(API, 2, "secretary", "no")
        check("secretary: answering No cancels it (nothing saved)",
              st == 200 and r.get("confirm") is False and
              not one("SELECT COUNT(*) FROM menu_items WHERE product_name='Ztest Api'"), r)
        st, r = ask(API, 2, "hr", "add Ztest Api2 for 88")
        check("HR cannot change the menu (points to Personal Secretary)",
              st == 200 and "Personal Secretary" in r["answer"] and r.get("confirm") is False, r)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        with db.cursor() as cur:
            cur.execute("DELETE FROM menu_items WHERE product_name LIKE 'Ztest Api%' AND vendor_id=2")


def dev_tests():
    print("\n===== test-page server (port 8000, --dev) =====")
    st, page = call(DEV, "/", method="GET")
    tabs = ["Personal Secretary", "HR Manager", "Marketing Manager", "Accounts Manager", "Admin Manager"]
    check("test page loads and has the 5 tabs", st == 200 and all(t in page for t in tabs), st)
    st, r = call(DEV, "/dev/vendor?id=2", method="GET")
    check("vendor ID 2 opens (Tawfeeq food Stall)", st == 200 and r.get("vendor_id") == 2, r)
    st, r = call(DEV, "/dev/vendor?id=999999", method="GET")
    check("unknown vendor ID is refused", st == 404, (st, r))
    st, r = call(DEV, "/dev/ask", {"vendor_id": 2, "role": "accounting", "question": "walk-ins evlo"})
    walk = one("SELECT COUNT(*) FROM walkin WHERE vendor_id=2")
    check("test page: Accounts tab answers walk-ins (walk-ins are Accounts' since c5e4970)", st == 200 and has(r.get("answer"), walk), r)
    st, r = ask(DEV, 2, "admin", "walk-ins evlo", key=None)
    check("the API still needs the key, also on the --dev server", st == 401, (st, r))
    # a question for another manager: answered there at once, and the page moves to that tab
    st, r = call(DEV, "/dev/ask", {"vendor_id": 2, "role": "hr", "question": "walk-ins evlo"})
    check("test page: HR hands walk-ins over to Accounts", st == 200 and r.get("switch_to") == "accounting"
          and has(r.get("handoff_answer"), walk) and r.get("handoff_greeting"), r)
    page_js = call(DEV, "/", method="GET")[1]
    check("test page switches tabs on switch_to", "res.switch_to" in page_js and "handoff_answer" in page_js, "")


def handoff_job_tests():
    print("\n===== handoff between managers / new job post (--dev server, /api/ask with key) =====")
    st, r = ask(DEV, 2, "hr", "is my business verified")
    check("API: HR passes 'verified' to Admin with Admin's answer", st == 200 and r.get("switch_to") == "admin"
          and "verified" in (r.get("handoff_answer") or "").lower() and "Admin" in r.get("answer", ""), r)
    st, r = ask(DEV, 2, "marketing", "biryani price enna")
    check("API: Marketing passes a dish price to Admin Manager", st == 200 and r.get("switch_to") == "admin"
          and re.search(r"Rs\.\d", r.get("handoff_answer") or ""), r)
    st, r = ask(DEV, 2, "hr", "staff names sollu")
    check("API: own question is not handed over", st == 200 and "switch_to" not in r, r)
    st, r = ask(DEV, 58, "accounting", "is my business verified")
    check("API: handoff stays with the same vendor (58)", st == 200 and r.get("switch_to") == "admin" and "handoff_answer" in r, r)
    before = one("SELECT COUNT(*) FROM hiring_posts WHERE vendor_id=2")
    last = None
    # every step of today's flow: role, salary, count, shift, its timing, experience, gender, age, benefits
    for q in ["job post podanum", "Cook", "15000 monthly", "2", "full time", "ok", "fresher", "any", "18 to 40",
              "food and stay"]:
        st, last = ask(DEV, 2, "hr", q)
    check("API: job post asks step by step, then Yes / No", st == 200 and last.get("confirm") is True
          and "Cook" in last.get("answer", "") and "15,000" in last.get("answer", ""), last)
    check("API: form_data for the job post at the Yes / No", (last.get("form_data") or {}).get("form_type") == "job_post"
          and last["form_data"]["completed"] is True and last["form_data"]["fields"]["vacancies"] == 2, last)
    st, r = ask(DEV, 2, "hr", "no")
    check("API: No -> no job post added (ziddu_db unchanged)", st == 200 and not r.get("confirm") and "form_data" not in r
          and one("SELECT COUNT(*) FROM hiring_posts WHERE vendor_id=2") == before, r)

    # a new offer (Personal Secretary), the live form in each step, then No
    before = one("SELECT COUNT(*) FROM offers WHERE vendor_id=2")
    st, r = ask(DEV, 2, "secretary", "oru offer podu")
    check("API: guided offer media starts with form_data", st == 200 and (r.get("form_data") or {}).get("form_type") == "offer_media"
          and r["form_data"]["step"] == "dish" and r["form_data"]["completed"] is False, r)
    st, r = ask(DEV, 2, "secretary", "Veg Biryani")
    check("API: guided offer media asks poster or video", (r.get("form_data") or {}).get("step") == "kind"
          and r["form_data"]["fields"]["dish"] == "Veg Biryani", r)
    st, r = ask(DEV, 2, "secretary", "3")                     # app offer only: the offer form, dish filled in
    check("API: app offer starts with form_data", (r.get("form_data") or {}).get("form_type") == "offer"
          and r["form_data"]["step"] == "otype" and r["form_data"]["completed"] is False, r)
    for q in ["percentage", "10", "7 naal"]:
        st, r = ask(DEV, 2, "secretary", q)
    f = r.get("form_data") or {}
    check("API: offer Yes / No with every field", r.get("confirm") is True and f.get("completed") is True
          and f["fields"]["offer_value"] == 10 and f["fields"]["offer_target_name"] == "Veg Biryani" and f["fields"]["validity_to"], r)
    st, r = ask(DEV, 2, "secretary", "no")
    check("API: No -> no offer added (ziddu_db unchanged)", st == 200 and "form_data" not in r
          and one("SELECT COUNT(*) FROM offers WHERE vendor_id=2") == before, r)
    st, r = ask(DEV, 2, "admin", "biryani ku 10% discount podu")
    check("API: offer asked in Admin goes to Marketing Manager with the form", r.get("switch_to") == "marketing"
          and (r.get("form_data") or {}).get("form_type") == "offer" and r["form_data"]["fields"]["offer_value"] == 10, r)
    ask(DEV, 2, "marketing", "no")

    # staff leave (HR), then No
    before = one("SELECT COUNT(*) FROM attendance WHERE vendor_id=2 AND is_leave=1")
    st, r = ask(DEV, 2, "hr", "Raashid inniku leave")
    check("API: leave asks the reason with form_data", (r.get("form_data") or {}).get("form_type") == "staff_leave"
          and r["form_data"]["step"] == "reason", r)
    st, r = ask(DEV, 2, "hr", "fever")
    check("API: leave Yes / No", r.get("confirm") is True and r["form_data"]["fields"]["leave_reason"] == "fever", r)
    st, r = ask(DEV, 2, "hr", "no")
    check("API: No -> no leave saved (ziddu_db unchanged)", "form_data" not in r
          and one("SELECT COUNT(*) FROM attendance WHERE vendor_id=2 AND is_leave=1") == before, r)
    st, r = ask(DEV, 2, "admin", "walk-ins evlo")
    check("API: a plain answer has no form_data", st == 200 and "form_data" not in r, r)


TOKEN_SECRET = "t" * 40          # test-only vendor token secret (never a real one)


def _spawn(port, extra, args=()):
    env = dict(os.environ, SLM_PORT=str(port), PYTHONUNBUFFERED="1", SLM_FREE_PORTS="0", **extra)
    return subprocess.Popen([sys.executable, "-u", "web.py", *args], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _wait_up(base, proc):
    for _ in range(80):
        if proc.poll() is not None:
            return False
        try:
            urllib.request.urlopen(base + "/health", timeout=1)
            return True
        except Exception:
            time.sleep(0.5)
    return False


def _stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def auth_tests():
    """S1 vendor token (legacy + required), S2 refusing default secrets, S3 dev mode only on localhost."""
    import vendor_auth
    print("\n===== vendor sign-in / default secrets / dev mode =====")
    tok = lambda v: vendor_auth.mint(v, 600, secret=TOKEN_SECRET)          # noqa: E731
    q = {"role": "hr", "question": "staff evlo peru"}
    for mode, port in (("legacy", 8011), ("required", 8012)):
        proc = _spawn(port, {"SLM_ALLOW_INSECURE": "1", "SLM_VENDOR_TOKEN_SECRET": TOKEN_SECRET, "SLM_VENDOR_AUTH": mode})
        base = f"http://127.0.0.1:{port}"
        try:
            check(f"{mode}: server starts", _wait_up(base, proc))
            st, r = call(base, "/api/ask", dict(q, vendor_id=2), {"X-API-Key": KEY})
            check(f"{mode}: no token -> {'200 (old Vendor App still works)' if mode == 'legacy' else '403'}",
                  st == (200 if mode == "legacy" else 403), (st, r))
            st, r = call(base, "/api/ask", dict(q, vendor_id=2), {"X-API-Key": KEY, "X-Vendor-Token": tok(2)})
            check(f"{mode}: token for vendor 2 -> 200", st == 200, (st, r))
            st, r = call(base, "/api/ask", dict(q, vendor_id=2), {"X-API-Key": KEY, "X-Vendor-Token": tok(13)})
            check(f"{mode}: vendor 13's token asking for vendor 2 -> 403", st == 403, (st, r))
            bad = tok(2)[:-1] + ("0" if tok(2)[-1] != "0" else "1")
            st, r = call(base, "/api/ask", dict(q, vendor_id=2), {"X-API-Key": KEY, "X-Vendor-Token": bad})
            check(f"{mode}: tampered token -> 403", st == 403, (st, r))
            st, r = call(base, "/api/ask", dict(q, vendor_id=2), {"X-Vendor-Token": tok(2)})
            check(f"{mode}: a token without the API key -> 401", st == 401, (st, r))
        finally:
            _stop(proc)
    # S2: no --dev + built-in DB passwords / key -> refuses to start
    env = {k: v for k, v in os.environ.items() if k != "SLM_ALLOW_INSECURE"}
    proc = subprocess.Popen([sys.executable, "-u", "web.py"], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=dict(env, SLM_PORT="8013", SLM_FREE_PORTS="0", SLM_API_KEY="", SLM_ALLOW_INSECURE="0"))
    try:
        code = proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        code = None
        _stop(proc)
    check("default secrets without --dev: the server refuses to start", code not in (None, 0), code)
    # S3: --dev (no login) refuses a non-localhost SLM_HOST
    proc = _spawn(8014, {"SLM_HOST": "0.0.0.0"}, ("--dev",))
    try:
        code = proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        code = None
        _stop(proc)
    check("--dev with SLM_HOST=0.0.0.0 refuses to start", code not in (None, 0), code)
    # S3: the dev page answers only a localhost Host / Origin (no DNS rebinding)
    st, r = call(DEV, "/dev/ask", {"vendor_id": 2, "role": "hr", "question": "hi"}, {"Host": "evil.example"})
    check("dev: a non-localhost Host header -> 403", st == 403, (st, r))
    st, r = call(DEV, "/dev/ask", {"vendor_id": 2, "role": "hr", "question": "hi"}, {"Origin": "http://evil.example"})
    check("dev: a non-localhost Origin -> 403", st == 403, (st, r))
    st, r = call(DEV, "/api/tts", {"text": "hi"}, {"Origin": "http://evil.example"})
    check("dev: key-less TTS from another site -> 401", st == 401, (st, r))


def main():
    try:
        urllib.request.urlopen(DEV + "/health", timeout=3)
    except Exception:
        print("Start the test server first:  python web.py --dev")
        sys.exit(1)
    dev_tests()
    api_tests()
    auth_tests()
    handoff_job_tests()
    passed = sum(ok for _, ok in results)
    print(f"\nRESULT: {passed}/{len(results)} passed")


if __name__ == "__main__":
    main()
