"""Central configuration for the Vendor SLM (Personal Secretary)."""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_env_file(path: str) -> None:
    """vendor_slm/.env (copied from .env.example): KEY=VALUE lines. A value already set in the environment wins."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                key, sep, val = line.partition("=")
                key = key.strip()
                if sep and key and key not in os.environ:
                    os.environ[key] = val.strip().strip('"').strip("'")
    except OSError:
        pass


_load_env_file(os.path.join(HERE, ".env"))


def _service_dir(env: str, *candidates: str) -> str:
    """The first folder that exists: the env setting, then the deployment package's sibling folders
    (../poster_service, ../video_service), then this PC's original locations. None found: the first candidate."""
    if os.getenv(env):
        return os.getenv(env)
    for c in candidates:
        if os.path.isdir(c):
            return c
    return candidates[0]


_UP = os.path.dirname(HERE)
POSTER_SERVICE_DIR = _service_dir("POSTER_SERVICE_DIR", os.path.join(_UP, "poster_service"), r"D:\SLM")
VIDEO_SERVICE_DIR = _service_dir("VIDEO_SERVICE_DIR", os.path.join(_UP, "video_service"),
                                 os.path.join(_UP, "video_service", "restaurant_cinimatic_ads"),
                                 r"D:\agent\restaurant_cinimatic_ads_handover\restaurant_cinimatic_ads")
# the shared HD dish-photo pipeline (poster_service/app/hd_food_photos.py) is used by this server and by both
# services (they inherit this environment): point it at the folders found above, wherever they are installed
for _key, _path in (("HD_FOOD_CACHE_DIR", os.path.join(POSTER_SERVICE_DIR, "static", "food_images")),
                    ("HD_FOOD_MEDIA_DIR", os.path.join(VIDEO_SERVICE_DIR, "assets", "food_media")),
                    ("SHARED_HD_PHOTOS_PY", os.path.join(POSTER_SERVICE_DIR, "app", "hd_food_photos.py"))):
    if _key not in os.environ and os.path.exists(_path):
        os.environ[_key] = _path


def _load_shared_photo_keys(path: str) -> None:
    """The offer-video bridge makes the HD dish photo itself (shared pipeline, D:\\SLM\\app\\hd_food_photos.py), so it
    needs the same Cloudflare keys as the Poster service. Only CLOUDFLARE_* / HD_* / AI_* keys are taken from the
    Poster service's .env (never its database settings), and a value already set in the environment wins."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                key, sep, val = line.strip().partition("=")
                key = key.strip()
                if sep and key.startswith(("CLOUDFLARE_", "HD_", "AI_FOOD_", "POLLINATIONS_")) and key not in os.environ:
                    os.environ[key] = val.strip().strip('"').strip("'")
    except OSError:
        pass


_load_shared_photo_keys(os.path.join(POSTER_SERVICE_DIR, ".env"))

# --- Database -------------------------------------------------------------
DB_HOST = os.getenv("SLM_DB_HOST", "localhost")
DB_PORT = int(os.getenv("SLM_DB_PORT", "3306"))
DB_NAME = os.getenv("SLM_DB_NAME", "ziddu_db")

# Read-only account the assistant uses (created by setup_db_user.py)
DB_USER = os.getenv("SLM_DB_USER", "vendor_slm")
DB_PASSWORD = os.getenv("SLM_DB_PASSWORD", "vendor_slm_readonly")

# Admin account, only used once by setup_db_user.py to create the user above
ADMIN_USER = os.getenv("SLM_ADMIN_USER", "root")
ADMIN_PASSWORD = os.getenv("SLM_ADMIN_PASSWORD", "")

# Account used ONLY for menu changes (menu_items / menu_categories). Created by setup_db_user.py
WRITER_DB_USER = os.getenv("SLM_WRITER_DB_USER", "vendor_slm_writer")
WRITER_DB_PASSWORD = os.getenv("SLM_WRITER_DB_PASSWORD", "vendor_slm_writer_pw")

# HR changes by chat (hire, interview, layoff, job post ...): the HR conversation runs when the server's database is
# HR_EDIT_DB. The final write ("Yes") is saved only on the test copy (TEST_DB), or on any other database (the live
# ziddu_db) when SLM_HR_LIVE_WRITES=1. Default 0: on live data the HR tab talks the whole flow but saves nothing.
HR_EDIT_DB = os.getenv("SLM_HR_EDIT_DB", "ziddu_db")       # the database the HR conversation runs on
HR_LIVE_WRITES = os.getenv("SLM_HR_LIVE_WRITES", "0").strip() == "1"
TEST_DB = os.getenv("SLM_TEST_DB", "ziddu_test")            # the test copy (reset_test_db.py / setup_test_db.py / tests)
HR_DB_USER = os.getenv("SLM_HR_DB_USER", "vendor_slm_hr")
HR_DB_PASSWORD = os.getenv("SLM_HR_DB_PASSWORD", "vendor_slm_hr_pw")

# --- API for the Ziddu Vendor App -------------------------------------------
# The Vendor App already logs the vendor in; it calls POST /api/ask with this key in the X-API-Key header.
# CHANGE THIS before going live (set the SLM_API_KEY environment variable).
SLM_API_KEY = os.getenv("SLM_API_KEY", "ziddu_slm_secret_key")
# Per-vendor sign-in (vendor_auth.py): the Vendor App's BACKEND signs "this request is vendor N" with this secret and
# sends it as X-Vendor-Token. Never put the secret in the mobile app.
#   required = /api/ask etc. need a token whose vendor matches the body's vendor_id (403 otherwise)
#   legacy   = TEMPORARY: the old X-API-Key + vendor_id requests still work (a warning is logged); a token sent is checked
VENDOR_AUTH = os.getenv("SLM_VENDOR_AUTH", "legacy").strip().lower()
VENDOR_TOKEN_SECRET = os.getenv("SLM_VENDOR_TOKEN_SECRET", "")
VENDOR_TOKEN_TTL_S = int(os.getenv("SLM_VENDOR_TOKEN_TTL_S", "3600"))
SESSION_IDLE_S = 2 * 3600     # a (vendor, role) conversation is forgotten after 2 hours without questions

# --- Media microservices (Personal Secretary only) ----------------------------
# Poster Generator SLM and Offer Video SLM run as separate services; media_bridge.py talks to them.
POSTER_SERVICE_URL = os.getenv("POSTER_SERVICE_URL", "http://127.0.0.1:5000")
VIDEO_SERVICE_URL = os.getenv("VIDEO_SERVICE_URL", "http://127.0.0.1:5050")
POSTER_SERVICE_API_KEY = os.getenv("POSTER_SERVICE_API_KEY", "")     # only if the poster service sets RESTAURANT_SLM_API_KEY
POSTER_TIMEOUT_S = 30
VIDEO_TIMEOUT_S = int(os.getenv("VIDEO_TIMEOUT_S", "600"))   # a cinematic render takes 2-6 minutes
# Each Ziddu vendor gets its own account in the Video Service. Its password is derived from this secret
# (HMAC), so it never has to be stored. CHANGE THIS before going live.
VIDEO_SERVICE_SECRET = os.getenv("VIDEO_SERVICE_SECRET", "ziddu_video_bridge_secret")
VIDEO_VENDOR_EMAIL = os.getenv("VIDEO_VENDOR_EMAIL", "ziddu_vendor_{vendor_id}@ziddu.app")
# Videos are streamed to the chat / Vendor App through this server (/media/video/...), signed with
# VIDEO_SERVICE_SECRET. Set this to the address the app reaches this server on.
SLM_PUBLIC_URL = os.getenv("SLM_PUBLIC_URL", f"http://127.0.0.1:{os.getenv('SLM_PORT', '8000')}")
# web.py starts these two services itself (as child processes) when their port is not already in use,
# and stops them when it exits. Set SLM_MANAGE_SERVICES=0 to switch that off.
MANAGE_SERVICES = os.getenv("SLM_MANAGE_SERVICES", "1").lower() not in ("0", "false", "no", "off")
# POSTER_SERVICE_DIR / VIDEO_SERVICE_DIR: found at the top of this file (env, ../poster_service, D:\SLM ...)
POSTER_SERVICE_CMD = ["run_server.py"]
VIDEO_SERVICE_CMD = ["app.py"]
SERVICE_START_TIMEOUT_S = int(os.getenv("SLM_SERVICE_START_TIMEOUT_S", "90"))
MEDIA_ROLES = {"secretary", "marketing"}     # Personal Secretary (master) and Marketing Manager (campaign)

# --- Model (Ollama) -------------------------------------------------------
OLLAMA_URL = os.getenv("SLM_OLLAMA_URL", "http://localhost:11434")
# ziddu-tanglish = the LoRA fine-tune (training/Modelfile.gguf -> ziddu-vendor-3b-q4_k_m.gguf, Qwen2.5-3B), the primary
# model for Tanglish understanding, SQL and worded replies. web.py builds it from Modelfile.gguf (the glossary-only
# training/Modelfile only when the fine-tune is not there); if it still cannot be used, BASE_MODEL answers instead.
MODEL = os.getenv("SLM_MODEL", "ziddu-tanglish")            # understands the owner's Tamil / Tanglish
BASE_MODEL = os.getenv("SLM_BASE_MODEL", "qwen3:1.7b")
# SQL, the relevance check and the worded answers: the fine-tune too (SLM_SQL_MODEL=qwen3:1.7b to go back)
SQL_MODEL = os.getenv("SLM_SQL_MODEL", MODEL)
# a 7B (ziddu-tanglish-7b) runs on the CPU here: 2-3x slower than the 3B, so it gets more time per answer
IS_7B = bool(re.search(r"7b", MODEL, re.I))
OLLAMA_TIMEOUT_S = int(os.getenv("SLM_OLLAMA_TIMEOUT_S", "300" if IS_7B else "120"))
OLLAMA_NUM_CTX = int(os.getenv("SLM_OLLAMA_NUM_CTX", "4096" if IS_7B else "8192"))   # smaller context: less RAM on CPU

# --- Limits ---------------------------------------------------------------
MAX_ROWS = 200           # max rows fetched / listed
MAX_CELL_CHARS = 120     # long text / base64 images are truncated
QUERY_TIMEOUT_S = 15

# --- Per-vendor scoping ---------------------------------------------------
# When a vendor id is set, each table is filtered with this condition ({v} = vendor id).
# Tables not listed here (and without a vendor_id column) are shared reference data.
SCOPE_FILTERS = {
    "vendors": "id = {v}",
    "employees": ("id IN (SELECT employee_id FROM staff WHERE vendor_id = {v} AND employee_id IS NOT NULL "
                  "UNION SELECT employee_id FROM applicants WHERE vendor_id = {v})"),
}
SHARED_TABLES = {"payment_plans", "business_categories"}

# --- Vendor tables the assistant may read --------------------------------
# table -> columns to HIDE (secrets, base64 blobs, personal phone numbers)
VENDOR_TABLES = {
    "vendors": ["logo_url", "payment_QR", "verification_document", "store_front_image", "payment"],
    "business_categories": [],
    "payment_plans": [],
    "vendor_onboarding_payment_status": [],
    "vendor_subscription_payment_history": [],
    "vendor_payments": [],
    "vendor_employee_payment_history": [],
    "vendor_profile_visits": [],
    "vendor_reviews": [],
    "hiring_posts": [],
    "applicants": ["call_recordings"],
    "calls": ["recording_url", "recording_metadata", "transcript_segments", "webhook_resource_id", "webhook_sid", "channel"],
    "ve_call_context": ["file_path", "recording_url"],
    "employment_progress": [],
    "employee_layoff": [],
    "employee_resignation": [],
    "employees": ["phone_number", "profile_image", "user_id"],
    "staff": ["phone_number"],
    "staff_link_requests": ["otp_code"],
    "staff_salary_payments": [],
    "attendance": [],
    "bills": [],
    "menu_categories": ["category_image"],
    "menu_sub_categories": [],
    "menu_items": ["image"],
    "offers": [],
    "posts": [],
    "feed_post_metrics": [],
    "follows": [],
    "shares": [],
    "get_direction": [],
    "walkin": [],
}

# --- 5 isolated manager roles (strict no-mingling) --------------------------
# Each role can read ONLY these tables. Its temporary per-vendor copies are built only for these,
# and every query (rule-based or model-written) is rejected if it names any other table.
ROLES = {
    "secretary": list(VENDOR_TABLES.keys()),
    "hr": ["staff", "employees", "attendance", "hiring_posts", "applicants", "employment_progress", "calls",
           "employee_layoff", "employee_resignation"],
    "admin": ["vendors", "vendor_onboarding_payment_status", "payment_plans", "vendor_profile_visits",
              "get_direction", "walkin", "follows", "shares", "menu_items", "menu_categories",
              "menu_sub_categories", "vendor_reviews"],
    "marketing": ["bills", "menu_items", "offers", "posts", "feed_post_metrics", "walkin", "vendor_reviews"],
    "accounting": ["bills", "walkin", "staff", "employees", "attendance", "staff_salary_payments", "vendor_payments",
                   "vendor_employee_payment_history", "vendor_subscription_payment_history"],
}
ROLE_ALIASES = {"sales": "marketing", "accounts": "accounting"}
DEFAULT_ROLE = "secretary"
MENU_EDIT_ROLES = {"secretary", "admin"}          # Admin Manager and Personal Secretary may add / edit / remove dishes


# --- Built-in defaults that must not be used in production (web.py checks them at start) --------------------------
_DEFAULT_SECRETS = {
    "SLM_API_KEY": ("ziddu_slm_secret_key", ""),
    "SLM_DB_PASSWORD": ("vendor_slm_readonly", ""),
    "SLM_WRITER_DB_PASSWORD": ("vendor_slm_writer_pw", ""),
    "SLM_HR_DB_PASSWORD": ("vendor_slm_hr_pw", ""),
}


def insecure_settings() -> list[str]:
    """Settings still on a built-in default / empty. Blocking: the server refuses to start with these (not --dev)."""
    now = {"SLM_API_KEY": SLM_API_KEY, "SLM_DB_PASSWORD": DB_PASSWORD, "SLM_WRITER_DB_PASSWORD": WRITER_DB_PASSWORD,
           "SLM_HR_DB_PASSWORD": HR_DB_PASSWORD}
    bad = [k for k, v in now.items() if v in _DEFAULT_SECRETS[k]]
    if VENDOR_AUTH == "required" and len(VENDOR_TOKEN_SECRET) < 32:
        bad.append("SLM_VENDOR_TOKEN_SECRET (32+ characters, needed for SLM_VENDOR_AUTH=required)")
    return bad


def insecure_warnings() -> list[str]:
    """Defaults that only warn: changing them has side effects that need a decision first."""
    out = []
    if VIDEO_SERVICE_SECRET == "ziddu_video_bridge_secret":
        out.append("VIDEO_SERVICE_SECRET is the default (changing it re-keys vendor video accounts and old video links; "
                   "set the same value in the Video Service)")
    if VENDOR_AUTH != "required":
        out.append("SLM_VENDOR_AUTH=legacy is TEMPORARY: any caller with the API key can name any vendor_id. "
                   "Switch to required once the Vendor App backend sends X-Vendor-Token")
    return out
