"""Central configuration for the Vendor SLM (Personal Secretary)."""
import os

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

# HR changes by chat (hire, interview, layoff ...) are switched on ONLY when the server runs on this database:
# the test copy. With SLM_DB_NAME=ziddu_db (the default) the HR tab only reads. Created by setup_test_db.py
HR_EDIT_DB = os.getenv("SLM_HR_EDIT_DB", "ziddu_db")       # the database the HR tab may change
TEST_DB = os.getenv("SLM_TEST_DB", "ziddu_test")            # the test copy (reset_test_db.py / setup_test_db.py / tests)
HR_DB_USER = os.getenv("SLM_HR_DB_USER", "vendor_slm_hr")
HR_DB_PASSWORD = os.getenv("SLM_HR_DB_PASSWORD", "vendor_slm_hr_pw")

# --- API for the Ziddu Vendor App -------------------------------------------
# The Vendor App already logs the vendor in; it calls POST /api/ask with this key in the X-API-Key header.
# CHANGE THIS before going live (set the SLM_API_KEY environment variable).
SLM_API_KEY = os.getenv("SLM_API_KEY", "ziddu_slm_secret_key")
SESSION_IDLE_S = 2 * 3600     # a (vendor, role) conversation is forgotten after 2 hours without questions

# --- Model (Ollama) -------------------------------------------------------
OLLAMA_URL = os.getenv("SLM_OLLAMA_URL", "http://localhost:11434")
MODEL = os.getenv("SLM_MODEL", "qwen3:1.7b")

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
    "secretary": ["vendors", "menu_items", "menu_categories", "menu_sub_categories", "offers", "posts",
                  "feed_post_metrics"],
    "hr": ["staff", "employees", "attendance", "hiring_posts", "applicants", "employment_progress", "calls",
           "employee_layoff", "employee_resignation"],
    "sales": ["bills", "menu_items", "vendor_reviews"],
    "accounting": ["bills", "staff", "employees", "attendance", "staff_salary_payments", "vendor_payments",
                   "vendor_employee_payment_history", "vendor_subscription_payment_history"],
    "admin": ["vendors", "vendor_onboarding_payment_status", "payment_plans", "vendor_profile_visits",
              "get_direction", "walkin", "follows", "shares"],
}
DEFAULT_ROLE = "secretary"
MENU_EDIT_ROLES = {"secretary"}          # only the Personal Secretary may add / edit / remove dishes
