# Vendor SLM: 5 manager assistants

A local small language model (Ollama, `qwen3:1.7b`) that answers a vendor's questions about their own
business in `ziddu_db`, in English, Tamil or Tanglish. It works as 5 separate managers that never share
data or conversations.

## Run
```
python setup_db_user.py            # once: database users (read-only + menu writer)
python web.py --dev                # test page at http://localhost:8000 (vendor ID + 5 tabs, no login)
python web.py                      # API only, for the Ziddu Vendor App
python secretary.py --vendor-id 2 --role hr     # command-line chat with one manager
```

## The 5 managers (`config.ROLES`)
| Role | Tables it can read | Answers |
|---|---|---|
| `secretary` - Personal Secretary | vendors, menu_items, menu_categories, menu_sub_categories, offers, posts, feed_post_metrics | shop profile, menu, dish prices, offers, posts; **only role that can add / edit / remove dishes** |
| `hr` - HR Manager | staff, employees, attendance, hiring_posts, applicants, employment_progress, calls, employee_layoff, employee_resignation | staff list, attendance, leave, hiring, applicants, interviews, resignations (no salaries) |
| `sales` - Sales Manager | bills, menu_items, vendor_reviews | sales totals and periods, best day, top / least selling dishes, average / biggest bill, QR vs counter, reviews |
| `accounting` - Accounting | bills, staff, employees, attendance, staff_salary_payments, vendor_payments, vendor_employee_payment_history, vendor_subscription_payment_history | salaries, salary totals, staff payment history, unpaid attendance days, pending bills, cash vs UPI, subscription payments |
| `admin` - Admin Manager | vendors, vendor_onboarding_payment_status, payment_plans, vendor_profile_visits, get_direction, walkin, follows, shares | verification, subscription plan / expiry, walk-ins, profile visits, directions, followers, shares |

How the no-mingling rule is enforced:
1. Each role builds per-vendor temporary copies **only of its own tables** (`Secretary._apply_scope`).
2. Every query - rule-based or written by the model - is rejected if it names any table outside the role
   (`validate_sql(sql, allowed)`), including inside sub-queries.
3. Every matched question is tagged with the role that owns it (`intents.owner`). A question for another
   role is not answered; the reply says which tab to switch to, in the user's language.
4. One conversation per `(vendor_id, role)`: follow-ups ("indha maasam?") never cross tabs.

## API for the Ziddu Vendor App
The app logs the vendor in itself, then calls:
```
POST /api/ask
X-API-Key: <SLM_API_KEY>
Content-Type: application/json

{"vendor_id": 2, "role": "sales", "question": "inniku sales evlo"}
-> {"answer": "Inniku: innum sales edhuvum illa (0 bills, Rs.0).", "role": "sales", "confirm": false}
```
- `confirm: true` means the Personal Secretary is waiting for Yes / No before saving a menu change;
  the app should show Yes / No buttons and send "yes" or "no" as the next question.
- Errors: 401 (missing / wrong key), 403 (vendor token missing / wrong / for another vendor), 400 (bad role, empty
  question, bad JSON), 404 (unknown vendor).
- **Set your own key** with the `SLM_API_KEY` environment variable before going live. The key must stay on the app's
  server, never inside the mobile app. Without `--dev`, `web.py` refuses to start while `SLM_API_KEY` or the three DB
  passwords are still built-in defaults (local test run only: `SLM_ALLOW_INSECURE=1`).
- **Per-vendor sign-in (`X-Vendor-Token`).** The app's *backend* signs the logged-in vendor with
  `SLM_VENDOR_TOKEN_SECRET` (`vendor_auth.mint(vendor_id)`: `"<vendor_id>.<expiry>.<HMAC-SHA256>"`) and sends it with
  each request. The secret never goes into the mobile app.
  - `SLM_VENDOR_AUTH=legacy` (current, **temporary**): requests without a token still work and a warning is logged;
    a token that is sent must match `vendor_id`.
  - `SLM_VENDOR_AUTH=required`: every `/api/ask` (and poster refresh / STT with a vendor) needs a matching token.
- **HR changes:** the HR conversation always runs, but the final Yes is saved only on the test copy (`ziddu_test`),
  or on live data when `SLM_HR_LIVE_WRITES=1` (default `0`: "read-only, nothing was saved"). A person linked to another
  vendor is never renamed / re-numbered.
- A conversation is forgotten after 2 hours without questions (`SESSION_IDLE_S`).

## Test page (`--dev` only)
Enter a vendor ID, then use the 5 tabs; each tab keeps its own chat history. It talks to `/dev/ask`,
which exists only with `--dev`, so the API key never goes into the web page.

## Tests
```
python tests\eval_secretary.py     # ~1,000 answers checked against the database, 6 vendors, all roles
python tests\test_web.py           # API key, errors, role isolation, parallel vendors (needs web.py --dev running)
```

## Languages
English, Tamil script and Tanglish; the reply uses the language of the question (`language.py`).
"tamil la sollu" / "english la sollu" repeats the last answer in that language.

## Menu changes (`menu_editor.py`, Personal Secretary only)
"add masala dosa for 80", "change price of idli to 30", "paneer tikka ah remove pannu". The code asks for
missing details, shows a summary and saves only after Yes, using the DB user `vendor_slm_writer`
(menu_items / menu_categories only), always pinned to that vendor.

## Config
`config.py` or environment variables: `SLM_DB_*`, `SLM_API_KEY`, `SLM_MODEL`, `SLM_PORT`.
Every question is logged locally to `logs/chat.log` (with vendor and role) to find and fix wrong answers.
