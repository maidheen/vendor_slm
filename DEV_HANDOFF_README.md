# Ziddu Vendor SLM — Developer Handoff Guide

## 1. 5-Agent Architecture & Domain Boundaries

The assistant is organized into **5 specialist manager tabs**, backed by `ziddu_db` (MySQL) and `ziddu-tanglish-7b` (Ollama):

| Tab / Role Key | Manager Name | Domain & Responsibilities |
| :--- | :--- | :--- |
| `secretary` | **Personal Secretary** | **Master Agent ("Chief of Staff")** with full cross-department visibility across HR, Admin, Marketing & Accounts. Provides proactive live briefings on load, daily executive summaries, cross-department reminders, and one-word confirmation execution (e.g. `"sari pannu"`). |
| `hr` | **HR Manager** | Job posts (role, vacancies, salary, shift & timings), staff recruitment & interviews, staff list, attendance, leave requests, and **transparent monthly salary + leave deduction breakdowns**. |
| `admin` | **Admin Manager** | Menu management (add, edit, remove dishes, prices, stock), store details (shop name, address, timings, category, verification, subscription plan), and **customer feedback/reviews with auto-reply suggestions**. |
| `marketing` | **Marketing Manager** *(alias: `sales`)* | AI Poster & AI Video generation (`media_bridge`), offers & menu discount sync, campaign analytics (views, likes, offer walk-ins), and sales reporting (daily/monthly, top-selling dishes). |
| `accounting` | **Accounts Manager** *(alias: `accounts`)* | Billing & **pending bills priority / expense alerts**, dine-in walk-ins & orders, salaries & staff payment history, cash vs UPI totals, and Ziddu subscription payments. |

- **Strict Domain Boundaries & Auto-Routing:** Specialist managers (`hr`, `admin`, `marketing`, `accounting`) only access their own domain tables. Out-of-domain questions are automatically routed to the right manager in `web.py` / `secretary.py`.

---

## 2. Ollama Model Setup (`ziddu-tanglish-7b`)

1. Ensure [Ollama](https://ollama.com/) is installed and running (`127.0.0.1:11434`).
2. Create the fine-tuned 7B Tanglish/Tamil/English model from the GGUF Modelfile:
   ```powershell
   cd D:\vendor_slm
   ollama create ziddu-tanglish-7b -f training\Modelfile.7b.gguf
   ```
3. Verify the model is registered:
   ```powershell
   ollama list
   ```

---

## 3. Environment Configuration (`.env`)

Ensure `D:\vendor_slm\.env` contains:
```env
SLM_MODEL=ziddu-tanglish-7b
OLLAMA_URL=http://127.0.0.1:11434
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=ziddu_db
DB_USER=root
DB_PASS=
```

---

## 4. Single-Command Startup

Start the web server and the Poster/Video media microservices together with one command:
```powershell
cd D:\vendor_slm
python web.py --dev
```
This automatically starts:
- **Chat Web UI & API:** `http://127.0.0.1:8000`
- **Poster Service:** `http://127.0.0.1:5000`
- **Video Service:** `http://127.0.0.1:5050`

---

## 5. Verification & Test Suites

Run all unit & integration tests (uses `unittest`, no `pytest` required):
```powershell
python -m unittest tests/test_voice_bugs.py tests/test_spoken_offer.py tests/test_media_bridge.py tests/test_agent_brain.py tests/test_secretary_50q.py tests/test_web.py -v
python tests/test_hr_editor.py
```
