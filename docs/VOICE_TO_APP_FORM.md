# Voice → SLM → app form → vendor confirms

How the Ziddu Vendor App should use the Vendor SLM for spoken requests ("chicken biryani ku 20% offer podu").
The idea: **the SLM never saves on its own**. It turns speech into a filled form (`form_data`). The app shows that
form, and the vendor checks it and taps Confirm.

## 1. Flow

```
Mic ──► text ──► POST /api/ask ──► answer + form_data ──► app shows the form ──► vendor edits / confirms
         │                                │                                            │
         │ (a) phone speech recognition   │ every reply while a change is being         │ "Confirm" = send "yes"
         │     + POST /api/stt/normalize  │ filled in carries form_data                  │ "Cancel"  = send "no"
         │ (b) record audio → POST /api/stt
```

1. **Speech to text**
   - (a) **Preferred:** use the phone's speech recogniser (Android `SpeechRecognizer`, iOS `SFSpeechRecognizer`,
     locale `ta-IN` or `en-IN`). Send the text to `POST /api/stt/normalize` `{"text": "...", "lang": "ta"|"en"}`
     and get back `{"text": "<cleaned>", "repaired": bool}`. This step fixes common mishearings
     ("20 pasttej" → "20%", "redi" → "ready", Tamil sound-alikes).
   - (b) **Fallback:** if there is no recogniser, record webm/ogg/wav and send it to `POST /api/stt?lang=ta`
     (raw body or multipart field `audio`). The reply is `{"text": ...}`. faster-whisper runs on the SLM server.
     Audio is never stored.
2. **Show the text** in the input box before sending, so the vendor can correct it. If they edit it, also send
   `POST /api/stt/log` `{"heard","cleaned","sent"}` (text only). The SLM learns the shop's recurring mishearings from it.
3. **Ask:** `POST /api/ask`, with header `X-API-Key`, body `{"vendor_id", "role", "question"}`.
4. **Render** the reply, as described in section 2.
5. **Confirm:** when `form_data.completed` is `true`, the SLM has asked Yes / No.
   - The app shows **Confirm / Edit / Cancel**.
   - Confirm sends `"yes"` and Cancel sends `"no"` to `/api/ask` (same vendor and role).
   - Only after "yes" does the SLM write to the database.

## 2. Reply fields

| Field | When | App should |
|---|---|---|
| `answer` | always | show as the chat bubble (it may be a question: "Endha dish?") |
| `confirm` | the SLM asked Yes / No | show Yes / No buttons |
| `form_data` | a change is being filled in | open or refresh a live form from `fields`; highlight `step` (the field asked next) |
| `switch_to`, `handoff_answer`, `handoff_greeting` | the question belongs to another manager | move to that tab and show `handoff_answer` there |
| `media` / `media_items` | a poster or video was made | show image or `<video>`; offer download |
| `whatsapp` / `whatsapp_list` | HR interview / hire / reject | open the `url` (wa.me) on tap |

`form_data` = `{"form_type", "fields", "step", "completed"}`. Form types:

| form_type | Fields |
|---|---|
| `offer` | offer_type, offer_value, offer_target_type, offer_target_id, offer_target_name, validity_to |
| `offer_media` | dish, media_type (poster/video), offer, discount, offer_text, format, new_dish |
| `menu_add` / `menu_edit` / `menu_remove` | product_name, price, category, description, menu_item_id, current_price, changes |
| `job_post`, `candidate(s)`, `hire`, `staff_leave`, `interview(s)`, `staff_add`, `layoff`, `shortlist`, `reject`, `job_open`, `job_close`, `candidate_edit` | see `hr_editor.HREditor.form_data` |

## 3. Rules for the app

- **Never save from `form_data` directly.** It is a preview. The SLM writes after the vendor's "yes".
  If the vendor edits a field in the form, send the change as text (e.g. `"20% illa, 25%"`) or `"no"` and start again.
- **Prefill only from `fields` that are not null.** Leave a null field empty and let the SLM ask for it.
- **The dish always comes from the vendor's own menu.** `offer_target_id` / `menu_item_id` are real ids.
  A dish that is not on the menu comes back as a "menu la illa — add pannava?" question, not a guess.
- **When the SLM is unsure, it asks instead of guessing** ("Did you mean Chicken biriyani ku 15% offer poster? Say yes").
  Show this as a normal Yes / No.
- **Follow-ups use context.** Right after "offers list", "seri offer ready pannu" uses the dish just talked about.
  Keep one conversation per (vendor_id, role); do not reset it on every message.
- **Isolation:** each request carries the logged-in vendor's `vendor_id`. The SLM only reads and writes that vendor's rows,
  and each role only its own area.

## 4. Example

```
vendor (voice):  "chicken biryani ku 20 pasttej enna offer redi pannithaa"
normalize     →  "chicken biryani ku 20% offer ready pannithaa"
/api/ask      →  answer: "Endha naal varaikkum?"   form_data: {form_type: "offer_media",
                   fields: {dish: "Chicken biriyani", discount: 20, ...}, step: "until", completed: false}
vendor:          "nalaikku varaikkum"
/api/ask      →  answer: "... create pannava?"  confirm: true  form_data.completed: true
app:             [Confirm] → sends "yes" → poster made, media.url returned
```

## 5. Server switches

| Env | Default | Meaning |
|---|---|---|
| `SLM_API_KEY` | – | key for `X-API-Key` |
| `SLM_MODEL_CHOOSER` | `1` | if the rules miss an offer / poster / video request, ask the local model to pick the action + menu dish (checked against the menu, then a Yes / No). `0` turns it off (saves ~3–8 s on such messages) |
| `SLM_STT_TA_PROMPT` | on | Tamil-script prompt for Whisper |
