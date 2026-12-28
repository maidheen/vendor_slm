"""Starts and stops the Poster and Video microservices for web.py.

    start_all()  -> for each service whose port is free: start it as a child process, then wait until it is
                    healthy. A service that is already running (another window, start_all.bat) is left alone.
    stop_all()   -> stops the children this process started (never anything it did not start).

On Windows the children are put in a Job Object that kills them whenever this process ends - also when its
window is closed or it crashes - so no orphan servers are left behind. Output goes to logs/<name>_service.log.
"""
from __future__ import annotations

import atexit
import os
import socket
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

import config as C

LOG_DIR = Path(__file__).parent / "logs"
_children: list[dict] = []
_lock = threading.Lock()
_job = None


def _services() -> list[dict]:
    return [
        {"name": "poster", "label": "Poster service", "url": C.POSTER_SERVICE_URL, "health": "/api/v1/health",
         "dir": C.POSTER_SERVICE_DIR, "cmd": C.POSTER_SERVICE_CMD, "env": {}},
        {"name": "video", "label": "Video service", "url": C.VIDEO_SERVICE_URL, "health": "/health",
         "dir": C.VIDEO_SERVICE_DIR, "cmd": C.VIDEO_SERVICE_CMD,
         # one process (no auto-reloader, which leaves orphan children behind)
         "env": {"FLASK_DEBUG": "0"}},
    ]


def media_ports() -> list[int]:
    """The local ports of the Poster / Video services (5000 / 5050 by default)."""
    return [_host_port(s["url"])[1] for s in _services() if _is_local(s["url"])]


def free_ports(ports: list[int], wait_s: float = 10.0) -> list[int]:
    """Stop every process listening on these ports (and its child processes), so a fresh start never meets a stale
    server. This process and its parents are never touched. Returns the PIDs that were stopped."""
    import psutil
    ports = set(ports)
    keep = {os.getpid()}
    try:
        keep.update(p.pid for p in psutil.Process().parents())
    except psutil.Error:
        pass
    pids = set()
    try:
        conns = psutil.net_connections(kind="inet")
    except psutil.Error:
        conns = []
    for c in conns:
        if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port in ports and c.pid and c.pid not in keep:
            pids.add(c.pid)
    stopped = []
    for pid in sorted(pids):
        try:
            proc = psutil.Process(pid)
            family = [ch for ch in proc.children(recursive=True) if ch.pid not in keep] + [proc]
            port_list = sorted({c.laddr.port for c in conns if c.pid == pid and c.laddr and c.laddr.port in ports})
            print(f"  Stopping stale process {pid} ({proc.name()}) on port {', '.join(map(str, port_list))}", flush=True)
            for p in family:
                try:
                    p.kill()
                except psutil.Error:
                    pass
            gone, alive = psutil.wait_procs(family, timeout=5)
            if alive and os.name == "nt":            # psutil refused (another window / session): ask Windows itself
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                gone, alive = psutil.wait_procs(alive, timeout=5)
            if alive:
                print(f"  Could not stop process {pid} - please close it yourself.", flush=True)
            else:
                stopped.append(pid)
        except psutil.Error:
            continue
    deadline = time.time() + wait_s                  # the ports are free again before anything binds them
    while time.time() < deadline:
        try:
            busy = {c.laddr.port for c in psutil.net_connections(kind="inet")
                    if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port in ports and c.pid not in keep}
        except psutil.Error:
            busy = set()
        if not busy:
            break
        time.sleep(0.2)
    return stopped


def listening(port: int) -> list[int]:
    """PIDs (other than this process) still listening on the port."""
    import psutil
    try:
        return sorted({c.pid for c in psutil.net_connections(kind="inet")
                       if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid and c.pid != os.getpid()})
    except psutil.Error:
        return []


# ---------------------------------------------------------------- MySQL (XAMPP)
MYSQLD = Path(os.getenv("SLM_MYSQLD", r"C:\xampp\mysql\bin\mysqld.exe"))


def _db_port_open(timeout: float = 0.5) -> bool:
    host = C.DB_HOST if C.DB_HOST not in ("localhost", "") else "127.0.0.1"
    try:
        with socket.create_connection((host, C.DB_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def _db_ready() -> bool:
    """MySQL accepts a login and answers a query (not just an open port: it opens the port before it is ready)."""
    try:
        import pymysql
        conn = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.DB_USER, password=C.DB_PASSWORD,
                               connect_timeout=3)
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchall()
        finally:
            conn.close()
        return True
    except Exception:
        return False


def ensure_mysql(timeout: float = 60.0) -> bool:
    """If nothing listens on the MySQL port (3306), start XAMPP's mysqld in the background and wait until it answers.
    mysqld is started detached (no window, not tied to this process): closing web.py never stops the database in the
    middle of a write. Only a local database is started. Returns True when MySQL is ready. Never raises."""
    if C.DB_HOST not in ("localhost", "127.0.0.1", "::1", ""):
        return _db_port_open(3)
    if _db_port_open():
        print(f"  MySQL: already running on port {C.DB_PORT}.", flush=True)
        return True
    if not MYSQLD.is_file():
        print(f"  MySQL: not running on port {C.DB_PORT}, and {MYSQLD} was not found - start it yourself "
              f"(XAMPP Control Panel) or set SLM_MYSQLD.", flush=True)
        return False
    ini = MYSQLD.with_name("my.ini")
    cmd = [str(MYSQLD)] + ([f"--defaults-file={ini}"] if ini.is_file() else []) + ["--standalone"]
    LOG_DIR.mkdir(exist_ok=True)
    log = open(LOG_DIR / "mysql_service.log", "a", encoding="utf-8")
    log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} started by web.py =====\n")
    log.flush()
    print(f"  MySQL: not running - starting {MYSQLD} ...", flush=True)
    base = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    try:
        try:   # out of any job object of the terminal that started web.py, so it outlives it
            proc = subprocess.Popen(cmd, cwd=str(MYSQLD.parents[2]), stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=base | (0x01000000 if os.name == "nt" else 0))
        except OSError:
            proc = subprocess.Popen(cmd, cwd=str(MYSQLD.parents[2]), stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=base)
    except OSError as e:
        print(f"  MySQL: could not start ({e}).", flush=True)
        log.close()
        return False
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            print(f"  MySQL: FAILED to start (exit code {proc.returncode}) - see {LOG_DIR / 'mysql_service.log'} "
                  f"and C:\\xampp\\mysql\\data\\mysql_error.log", flush=True)
            log.close()
            return False
        if _db_port_open() and _db_ready():
            print(f"  MySQL: ready on port {C.DB_PORT} (pid {proc.pid}).", flush=True)
            log.close()
            return True
        time.sleep(0.5)
    print(f"  MySQL: still not ready after {int(timeout)}s - see C:\\xampp\\mysql\\data\\mysql_error.log", flush=True)
    log.close()
    return False


# ---------------------------------------------------------------- Ollama (the local SLM behind the agents' fallback)
def _ollama_exe() -> str | None:
    import shutil
    found = shutil.which("ollama")
    if found:
        return found
    for p in (Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
              Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "Ollama" / "ollama.exe"):
        if p.is_file():
            return str(p)
    return None


def ollama_ready(timeout: float = 2.0) -> bool:
    try:
        return requests.get(f"{C.OLLAMA_URL.rstrip('/')}/api/tags", timeout=timeout).status_code == 200
    except requests.RequestException:
        return False


TRAINING = Path(__file__).resolve().parent / "training"


def _modelfile(name: str | None = None) -> Path | None:
    """The Modelfile to build ziddu-tanglish from: ALWAYS the fine-tune (Modelfile.gguf) when it and its .gguf are
    there; the glossary-only Modelfile (qwen3 base) only when there is no fine-tune. A 7B name
    (ziddu-tanglish-7b) is built only from Modelfile.7b.gguf + its .gguf - never from the 3B or glossary files."""
    seven = bool(re.search(r"7b", name or C.MODEL, re.I))
    ft = TRAINING / ("Modelfile.7b.gguf" if seven else "Modelfile.gguf")
    if ft.is_file():
        m = re.search(r"^FROM\s+(.+?)\s*$", ft.read_text(encoding="utf-8", errors="replace"), re.M)
        src = m.group(1).strip().strip('"') if m else ""
        if src and (TRAINING / src).resolve().is_file() or Path(src).is_file():
            return ft
    if seven:
        return None                       # the 7B .gguf is not here yet: nothing to build it from
    base = TRAINING / "Modelfile"
    return base if base.is_file() else None


def _model_family(name: str) -> str | None:
    try:
        r = requests.post(f"{C.OLLAMA_URL.rstrip('/')}/api/show", json={"model": name}, timeout=5)
        return (r.json().get("details") or {}).get("family") if r.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return None


def ensure_model() -> str:
    """ziddu-tanglish exists in Ollama and is the fine-tune whenever the fine-tune is there: it is built from
    training/Modelfile.gguf if missing, and rebuilt from it if the installed one is the old glossary model (qwen3
    family). It is never rebuilt from the glossary Modelfile over a fine-tune. Returns the answering model; never raises."""
    want, base = C.MODEL, getattr(C, "BASE_MODEL", C.MODEL)
    try:
        names = {m.get("name", "") for m in requests.get(f"{C.OLLAMA_URL.rstrip('/')}/api/tags", timeout=3).json().get("models", [])}
    except (requests.RequestException, ValueError):
        return want
    modelfile = _modelfile()
    present = want in names or f"{want}:latest" in names
    if present and not (modelfile and modelfile.name.endswith(".gguf") and _model_family(want) == "qwen3"):
        return want                       # already there (and not the old glossary model over a waiting fine-tune)
    exe = _ollama_exe()
    if modelfile and exe and _is_local(C.OLLAMA_URL):
        print(f"  Ollama: creating {want} from {modelfile} ...", flush=True)
        try:
            done = subprocess.run([exe, "create", want, "-f", str(modelfile)], capture_output=True, timeout=600,
                                  cwd=str(modelfile.parent))
            if done.returncode == 0:
                return want
        except (OSError, subprocess.SubprocessError):
            pass
        if present:
            return want
    print(f"  Ollama: {want} is not available - using {base}.", flush=True)
    return base


def ensure_ollama(timeout: float = 30.0) -> bool:
    """If Ollama is installed but not running, start "ollama serve" in the background (detached, no window) and wait
    until it answers. Only a local Ollama is started. Returns True when it is ready; never raises."""
    if ollama_ready():
        print(f"  Ollama: already running ({ensure_model()}).", flush=True)
        return True
    if not _is_local(C.OLLAMA_URL):
        print(f"  Ollama: {C.OLLAMA_URL} not reachable (remote, not started here).", flush=True)
        return False
    exe = _ollama_exe()
    if not exe:
        print("  Ollama: not installed - the agents answer from their rules only (https://ollama.com to add it).", flush=True)
        return False
    LOG_DIR.mkdir(exist_ok=True)
    log = open(LOG_DIR / "ollama_service.log", "a", encoding="utf-8")
    log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} started by web.py =====\n")
    log.flush()
    host, port = _host_port(C.OLLAMA_URL)
    env = {**os.environ, "OLLAMA_HOST": f"{host}:{port}"}
    flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    print(f"  Ollama: not running - starting {exe} serve ...", flush=True)
    try:
        subprocess.Popen([exe, "serve"], env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=flags, start_new_session=os.name != "nt")
    except OSError as e:
        print(f"  Ollama: could not start ({e}).", flush=True)
        log.close()
        return False
    deadline = time.time() + timeout
    while time.time() < deadline:
        if ollama_ready(1.0):
            print(f"  Ollama: ready ({ensure_model()}).", flush=True)
            log.close()
            return True
        time.sleep(0.5)
    print(f"  Ollama: not ready after {int(timeout)}s - see {LOG_DIR / 'ollama_service.log'}", flush=True)
    log.close()
    return False


def _no_browser_cmd() -> str:
    """A BROWSER command that opens nothing: pythonw (no window) running an empty program. Forward slashes:
    webbrowser splits the command like a POSIX shell."""
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe") if os.name == "nt" and exe.with_name("pythonw.exe").is_file() else exe
    return f'"{quiet.as_posix()}" -c "" %s'


_NO_BROWSER = _no_browser_cmd()


def status(max_age_s: float = 5.0) -> dict:
    """{"poster": {...}, "video": {...}} - online / url / started_by_web (cached a few seconds)."""
    global _status_cache
    now = time.time()
    if _status_cache and now - _status_cache[0] < max_age_s:
        return _status_cache[1]
    with _lock:
        mine = {c["name"] for c in _children if c["proc"].poll() is None}
    out = {s["name"]: {"label": s["label"], "url": s["url"], "online": healthy(s), "managed": s["name"] in mine}
           for s in _services()}
    _status_cache = (now, out)
    return out


_status_cache: tuple[float, dict] | None = None


def _host_port(url: str) -> tuple[str, int]:
    u = urlparse(url)
    return u.hostname or "127.0.0.1", u.port or (443 if u.scheme == "https" else 80)


def _is_local(url: str) -> bool:
    return _host_port(url)[0] in ("127.0.0.1", "localhost", "::1")


def port_open(url: str) -> bool:
    host, port = _host_port(url)
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def healthy(svc: dict) -> bool:
    try:
        return requests.get(svc["url"].rstrip("/") + svc["health"], timeout=3).status_code == 200
    except requests.RequestException:
        return False


# ---------------------------------------------------------------- Windows: kill the children with this process
def _windows_job():
    """A Job Object with KILL_ON_JOB_CLOSE: when this process ends in any way, Windows ends the children."""
    global _job
    if _job is not None or os.name != "nt":
        return _job
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IOC(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("Read", "Write", "Other", "ReadT", "WriteT", "OtherT")]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IOC),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32.CreateJobObjectW.restype = wintypes.HANDLE
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = EXTENDED()
        info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):   # Extended info
            return None
        _job = (k32, job)
    except Exception:
        _job = None
    return _job


def _add_to_job(proc: subprocess.Popen) -> None:
    j = _windows_job()
    if not j:
        return
    k32, job = j
    try:
        import ctypes
        from ctypes import wintypes
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x0001 | 0x0100, False, proc.pid)  # PROCESS_TERMINATE | PROCESS_SET_QUOTA
        if h:
            k32.AssignProcessToJobObject(job, h)
            k32.CloseHandle(h)
    except Exception:
        pass


# ---------------------------------------------------------------- start / stop
def _start(svc: dict) -> dict | None:
    folder = Path(svc["dir"])
    script = folder / svc["cmd"][0]
    if not script.is_file():
        print(f"  {svc['label']}: not started - {script} not found", flush=True)
        return None
    host, port = _host_port(svc["url"])
    env = {**os.environ, **svc["env"], "PYTHONUNBUFFERED": "1",
           # the Video service opens a browser tab at start: point Python's webbrowser at a no-op (no window)
           "BROWSER": _NO_BROWSER}
    if svc["name"] == "poster":
        env.update(HOST=host, PORT=str(port))
    else:
        env.update(FLASK_HOST=host, FLASK_PORT=str(port))
    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / f"{svc['name']}_service.log"
    log = open(log_path, "a", encoding="utf-8")
    log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} started by web.py =====\n")
    log.flush()
    # silent: no console window of its own (output goes to logs/<name>_service.log), own group for taskkill /T
    flags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0
    proc = subprocess.Popen([sys.executable, *svc["cmd"]], cwd=str(folder), env=env, stdout=log,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags,
                            start_new_session=os.name != "nt")
    _add_to_job(proc)
    child = {**svc, "proc": proc, "log": log, "log_path": log_path}
    with _lock:
        _children.append(child)
    return child


def _stop(child: dict) -> None:
    proc = child["proc"]
    if proc.poll() is None:
        if os.name == "nt":                     # the whole tree (a service may start helper processes)
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        else:
            import signal
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    try:
        child["log"].close()
    except Exception:
        pass


def stop_all() -> None:
    with _lock:
        kids, _children[:] = list(_children), []
    for child in kids:
        _stop(child)
        print(f"  {child['label']} stopped.", flush=True)


def start_all(timeout: int | None = None) -> None:
    """Start the services that are not running yet and wait until all are healthy (never raises)."""
    if not C.MANAGE_SERVICES:
        return
    timeout = timeout or C.SERVICE_START_TIMEOUT_S
    atexit.register(stop_all)
    waiting = []
    for svc in _services():
        if not _is_local(svc["url"]):
            print(f"  {svc['label']}: remote ({svc['url']}), not managed here.", flush=True)
            continue
        if port_open(svc["url"]):
            print(f"  {svc['label']}: already running on {svc['url']} (left as it is).", flush=True)
            continue
        child = _start(svc)
        if child:
            print(f"  {svc['label']}: starting {Path(svc['dir']) / svc['cmd'][0]} ...", flush=True)
            waiting.append(child)
    deadline = time.time() + timeout
    while waiting and time.time() < deadline:
        for child in list(waiting):
            if child["proc"].poll() is not None:
                print(f"  {child['label']}: FAILED to start (exit code {child['proc'].returncode}) - see {child['log_path']}",
                      flush=True)
                waiting.remove(child)
            elif healthy(child):
                print(f"  {child['label']}: healthy on {child['url']}", flush=True)
                waiting.remove(child)
        time.sleep(0.5)
    for child in waiting:
        print(f"  {child['label']}: not healthy after {timeout}s - still starting? see {child['log_path']}", flush=True)
