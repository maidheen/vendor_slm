# HR Manager – backend contract for the mobile app

All HR traffic goes through the existing endpoint. Nothing here removes or renames an existing field.

```
POST /api/ask
X-API-Key: <SLM_API_KEY>
X-Vendor-Token: <vendor token>          (optional while SLM_VENDOR_AUTH=legacy; required with =required)
Content-Type: application/json          (body up to 64 KB)

{"vendor_id": 2, "role": "hr", "question": "...",
 "page_context": "home" | "job_post" | "applicants" | "shortlist" | "staff" | "attendance_pay" | "reports",   (optional)
 "resume_data": {...} | [{...}, ...]}                                                                       (optional, new)
```

Response fields, unchanged: `answer` (text to speak), `display_answer` (text to show), `confirm`, and when relevant
`screen`, `action`, `applicants`, `applicant_id`, `form_data`, `whatsapp` / `whatsapp_list`, `switch_to`.
New fields (only added, never required): `job_post_id`, `screening`, and in `call_candidate`: `phone_source`, `needs_phone`.

## 1. Same-screen conversation (job post questions)
- Each of the 10 questions (`jrole → vacancies → jkind → jsalary → jshift → jtiming → jexp → jgender → jage → jbenefits`)
  returns `screen: null` = **stay on the current (Home / mic) screen**, plus `form_data`:
  `{"form_type": "job_post", "fields": {job_role, salary, salary_type, vacancies, shift, start_time, end_time,
  experience, gender, age_range, benefits, job_city}, "step": "<step>", "completed": false}`.
- After the last answer: `confirm: true`, `form_data.completed: true`. Show Yes / No; send `"yes"` or `"no"` as the next question.

## 2. Job post completion and navigation
- Saved: `screen: "job_post_list"` and `job_post_id: <hiring_posts.id>` → navigate to the Job Post List and highlight it.
- Cancelled ("no"), save failed, or read-only: **no `screen`, no `job_post_id`** → do not navigate.
- Live data is read-only unless the server sets `SLM_HR_LIVE_WRITES=1` (answer then says "read-only – nothing was saved").

## 3. Resume opening
- "Anifa resume open pannu" → `action: "open_resume"`, `applicant_id: <that applicant>`, `screen: "applicants"`,
  `applicants: [<one applicant>]` → open that applicant's resume screen.
- Same name on several applications → `applicant_id: null`, `applicants: [<each application>]` and a "which job?"
  question. The next message ("1", "2" or the job role) opens the chosen one. The app may also send the applicant's
  role in the text ("Anifa cook resume").

## 4. Candidate screening and resume data
ziddu_db has no resume text, age, years of experience or applicant phone. The app backend sends what it has:

```
"resume_data": [{"applicant_id": 23, "name": "Anifa", "age": 27, "gender": "female", "experience_years": 2.5,
                 "skills": ["biryani", "tandoor"], "phone": "9876543210", "resume_url": "https://.../anifa.pdf"}]
```
- Only `applicant_id` is required. Bad values (age outside 14–80, phone not 10–13 digits, non-http URL) are dropped,
  never guessed. Kept for that vendor's HR session (max 50 per request).
- "Anifa suit aaguvaangalaa" → `screening: {"verdict": "suitable" | "not_suitable" | "needs_details",
  "reasons": [{"field": "experience" | "age" | "gender", "ok": true | false | null, "detail": "..."}]}` compared with the
  job post's `experience`, `age_range`, `gender`. `ok: null` = detail not provided (never a pass or a fail).
- "Anifa age enna" / "experience evlo" / "phone" → the value from resume_data, or "not provided" (the app must send it).
- `applicants[]` items: `applicant_id, name, applied_role, status, applied_on, requirement{experience, age_range, gender},
  age, years_experience, phone, skills, resume_url` (the last five are null unless resume_data supplied them).

## 5. Shortlisting
- "Mani shortlist pannu" / "reject pannu" → `confirm: true`, `applicant_id`, and
  `form_data: {"form_type": "shortlist" | "reject", "fields": {"applicant_id", "name", "job_role", "current_status", "options"}}`.
- Several applications → `form_data.step: "pick"`, `fields.options: [{applicant_id, job_role, status}]`; answer with the number.
- Saving follows the same live-write rule as job posts. A saved change may return `whatsapp {to, label, text, url}`.

## 6. Trial-call dialer
- "Anifa ku call pannu" → `action: "call_candidate"`, `screen: "call_dialer"`, `candidate_name`, `applicant_id`,
  `phone`, `phone_source`, `needs_phone`.
- `phone` comes only from resume_data (`phone_source: "resume_data"`, `needs_phone: false`). Without it:
  `phone: null`, `needs_phone: true` → **the app must get the number** (from its own applicant record) before dialing.

## 7. Role-wise staff count
- "Role wise staff count sollu" → "Motham 7 staff boss - Biryani Master 3, Manager 2, ...".
- "Manager evlo peru?" / "Biryani master ethana peru?" → that role's count (from `staff.role`, this vendor only).
- "staff evlo peru" keeps the existing total + today's attendance answer.

## 8. Attendance
- "inniku attendance eppadi" (today) and "indha maasam attendance report" (employee-wise present / leave days) →
  `screen: "attendance_pay"`. Only rows in `attendance`; unmarked days are reported as not marked, never invented.

## 9. Salary alerts (HR Home briefing)
- The HR briefing adds one line only when reliable data exists: **Ziddu staff** (`staff_type = 'ziddu'`, paid through
  Ziddu → `attendance.is_vendor_paid`) with a `salary_type`, and only days from a **finished pay cycle**
  (daily: before today; weekly: before this Monday; monthly: before the 1st). Amount only for daily pay (rate × days).
- Own staff, staff without a salary type, and the running cycle are never called overdue.
- Salary questions in the HR tab ("salary baaki yaarukku") still hand over to the Accounts Manager (`switch_to: "accounting"`).
