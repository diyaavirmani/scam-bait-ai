# Data protection: what ScamBait AI collects, sends, stores and deletes

This describes the code in this repository as it is. It is an engineering description, not a legal assessment, and
it makes no claim of conformity with any law or standard. The list at the end names what needs formal legal review
before any real deployment.

## Operating modes (`APP_MODE`)

| Mode | Meant for | What the code does |
|---|---|---|
| `synthetic_demo` | Demos with made-up conversations only | Every case created in this mode is marked `cases.synthetic = 1` (`app.privacy.install_store_hooks`, installed at startup). Default when `DEMO_MODE=1`. |
| `local_dev` | A developer machine | Open defaults are allowed (no dashboard token, no API key). Default otherwise. |
| `live` | Real conversations | Startup refuses to run (`app.config.Settings.live_problems`) when `DASHBOARD_TOKEN` is empty, `API_KEY` is empty, voice is enabled without `TWILIO_AUTH_TOKEN` or with a non-https `PUBLIC_BASE_URL`, `TELEGRAM_BOT_TOKEN` is set without `TELEGRAM_WEBHOOK_SECRET`, `CONSENT_REQUIRED=1` without `CONSENT_NOTICE_VERSION`, or `RETENTION_DAYS` is below 1. |

An unknown `APP_MODE` refuses startup in every environment. The refusal message names settings, never their values.

Synthetic marking covers cases created through the store while the app runs in `synthetic_demo`. Cases created by
scripts that open the store directly (for example `scripts/fake_events.py`) are not marked unless the script installs
the same hook.

## Who sends what, and to whom

| Recipient | What it receives | When |
|---|---|---|
| Telegram (inbound) | The sender's chat messages, chat id, and for media only a placeholder such as `[sent a photo]`. A shared contact becomes text with its first name, last name and phone number. | Every message to the bot |
| Telegram (outbound) | Persona replies and the typing indicator | Every reply |
| Twilio | Call audio in both directions and call metadata (caller number, CallSid, call status) | Every call to the Twilio number. The TwiML this app returns (`<Connect><Stream>`) does not ask Twilio to record; any recording configured on the Twilio account itself is outside this code. |
| OpenAI GPT-Live (`LIVE_MODEL`) | The caller's audio as streamed by Twilio, persona instructions and nudges; it returns the persona's audio and live transcripts | Every call. Audio is sent as spoken: an OTP or PIN said aloud reaches GPT-Live before any masking. |
| OpenAI moderation (`omni-moderation-latest`) | Each inbound chat message after OTP/PIN masking | Every Telegram and API message (not call transcripts) |
| OpenAI Decisions (`DECISIONS_MODEL`) | The last 4 turns of the conversation, after OTP/PIN masking | Opening detection and re-checks on chat; after caller utterances on calls |
| OpenAI Responses (`DECISIONS_MODEL`) | The case report input (case messages and identifiers) | Only when the Cerebras report call fails with an outage |
| Cerebras (`PERSONA_MODEL`, `FLAG_MODEL`) | Chat and call transcript text after OTP/PIN masking: the detection window (flag), conversation history and key facts (persona), transcript batches (calls), and the full case for the report | Every turn, call batch and closed case |

Requests carry API keys in headers; logs never contain them (see Redaction). No case data goes to any other service.

## What is stored, and where

| Store | Content | Redaction |
|---|---|---|
| SQLite database (`DB_PATH`), table `cases` | Channel, external id (`tg:<chat_id>`, `api:<sessionId>`, `call:<CallSid>`), status, verdict, summary, state dimensions, `synthetic` flag | none |
| `messages` | Text of every inbound message and persona reply, up to 10,000 characters, with delivery state | OTP, PIN, CVV and password values masked before storage |
| `intel_items` | Identifiers extracted from sender messages: phone numbers, UPI IDs, bank accounts, IFSC codes, card numbers, links, APK names, emails, wallets, handles, names, amounts | none: these are the evidence and are stored as written |
| `events` | The event stream (messages, transcripts, detections, intel, call status, metrics, usage) | Transcripts are masked like messages; call status shows the caller number as `***` plus its last 4 digits |
| `reviews` | Human review decision, note and reviewer name | none |
| `evidence_reviews` | A person's decision on one identifier of a case: kind, value, decision, note, reviewer name | none: the value is the identifier as recorded; deleted with the case |
| `case_transitions`, `campaign_members`, `campaigns` | State changes and content-similarity groups | none |
| `usage_records` | Provider, model, operation, token counts, durations, retries, estimated cost | holds no text or identifiers |
| `audit_log` | Review, identifier review and deletion actions: action, case id, actor, decision or counts | holds no message text or identifier values |
| `seen_keys` | Telegram update ids used to drop duplicate deliveries | no content |
| `out/exports/<case_id>/` (`EXPORT_DIR`) | CSV and PDF evidence packages, hashed in `evidence` | as the case record |
| `out/reports/<case_id>/` | Case reports (JSON) | as the case record |
| Process memory | Per-case state and persona memory, rebuilt from the database after a restart | as the case record |
| stdout logs | Operational lines | redacted (below) |
| Backups (`scripts/backup_db.py`) | A full copy of the database and, optionally, the export and report folders | as the source |

The app stores no audio. `RECORDING_ENABLED` defaults to `0`; setting it to `1` has no effect because this build has no
recorder, and startup logs that.

## Redaction: where it applies and where it does not

- Before storage and before any model call (except GPT-Live audio): OTP, PIN, CVV and password values next to a word
  naming them are masked as `[redacted]` (`app.persona.safety.redact_secrets`, applied by the orchestrator to
  inbound chat text and by the voice bridge and the orchestrator to call transcript lines). A code counts when it
  is 4 to 8 digits written whole ("482913"), in groups joined by spaces, dashes or dots ("48 29 13", "482-913"), or
  read aloud as digit words in English (including "forty eight", "thirteen", "double", with "uh" or "um" between
  them), Hinglish or Hindi, and a word naming the secret is at most 60 characters before it or 40 characters after
  it: OTP (also spelled out, "O T P", "o.t.p.", "ओ.टी.पी."), PIN, CVV, password, a verification, one-time or similar
  code, or a bare "the code" or "Code:" just before the value. A code in groups counts only right after its name
  ("OTP: 48 29 13", within 15 characters), right before it ("48 29 13 is your OTP") or after "is" or ":" in a
  sentence about the secret. Any other "code" (pin code, reference code, promo code) is evidence and stays.
- A code said apart from its name is masked too. Chat: each inbound message is read with the sender's last message
  as context ("my OTP is", then "482913"). Calls: the voice bridge masks each closed line before it is stored or
  sent on, with the same speaker's previous line as context when the new line starts within 10 s of it ("my OTP
  is" ... pause ... "4 8 2 9 1 3"). The text is always masked on its own first; context only adds masks, and only
  to a code the next message or line starts with or is made of, with at most a few filler words around it ("it is
  482913", "482913 hai sir"). It reaches only the next message or line, and rolls on only past one that is filler
  or a masked code ("my OTP is" / "4 8 2" / "9 1 3"). It masks nothing when the previous text moved on to evidence
  ("OTP aayega, mera number note karo"), when evidence follows the code ("1800 1234 pe call karo") or when the
  code repeats a number the previous text kept. A caller line that ends in a bare code no word has named yet waits
  2 s (4 times the 0.5 s pause) before it closes, so "482913" ... "that is the OTP" becomes one line; the wait ends
  as soon as the persona starts a new response, so the caller line is stored before the reply to it. A line ending
  in an amount, a year or a number after an evidence word ("I lost 50000", "pay 5000", "order id 55821") does not
  wait. This context lives in memory only, for the call.
- Never masked, even next to a secret word: phone numbers (10 digits, whole or in groups), card and account numbers
  (more than 8 digits), amounts ("Rs 4,829", "4829 rupees", "15000 rupay", "15000 ka payment", "pay 5000"), dates,
  years and times ("2026-11-30", "Dec 2026", "10.30", "1030 hrs"), a number inside a link, UPI ID, email or APK
  name or joined to letters ("bit.ly/4829135", "refund-4829@okaxis", "kyc-4829.apk", "EMP-48291"), and a number
  right after a word that says what it is: account, a/c, IFSC, card ending, pay, transfer, amount, id, ticket,
  ref, reference, order, complaint, employee, badge, extension, helpline, landline, toll free, call, number,
  mobile, phone ("employee id is 482913", "helpline 1800 1234"). Not when that word is part of the secret's name
  ("OTP number 482913", "UPI PIN no 4829") or when "is" or ":" ties the number to a clause about the secret ("The
  OTP sent to your mobile is 482913"). Without a secret word, pincodes and reference or promo codes are not masked
  either.
- Known gaps: a code more than 60 characters after its name in one message (a long forwarded SMS), a name said more
  than 2 s after the code on a call (or after the persona starts answering), a code glued to a word ("otp482913"),
  a code that mixes digit groups and words ("48 twenty nine 13") or is split by "aur" ("48 aur 29 aur 13"), a code
  two messages after its name with something else said in between, and a 6-digit postal PIN after the word "PIN"
  ("PIN 110001", masked as if it were a PIN) are not handled.
- Live captions (`transcript.partial`, display only): every word with a digit, and every digit word in a run of two
  or more ("four eight", "char aath", also with fillers between them: "four uh eight", "four and eight", "char aur
  aath"), shows as `[number]`; a digit word at the end waits for the next word; from
  the first word naming a secret the rest of the utterance shows `[...]`. The record is the redacted
  `transcript.final`.
- Not redacted in the case record: phone numbers, UPI IDs, account and card numbers, links and the other identifiers
  in `intel_items` and in message text. They are the evidence a report to the authorities needs, so the case record
  keeps them as the sender wrote them. Access to the case record is controlled by `DASHBOARD_TOKEN`, not by redaction.
- Secondary text: `app.privacy.redact_text` masks credentials (Authorization headers, bearer tokens, API keys, Twilio
  auth tokens, Telegram bot tokens inside URLs), OTP/PIN/CVV/password values, emails and UPI IDs, and every run of 7 or
  more digits (phone, card, Aadhaar-like and account numbers keep only their last digits). Case ids and dates are
  kept. A caller number shown on its own is `***` plus its last 4 digits (`app.privacy.mask_phone`).
- Logs: every log line, exception message and traceback goes through the same helper and keeps only the last 2
  digits of a number (`app.logs`). Providers log no request or response payloads, and provider errors carry only the
  model, the HTTP status or the exception type.
- API errors: an unhandled exception returns `{"status": "error", "error": "internal error", "error_category": ...}`
  with no stack trace or detail; validation errors (422) do not echo the submitted values.
- Health routes (`/health`, `/health/live`, `/health/ready`, `/health/voice`) need no token. They return booleans,
  status words, the app mode, the names of missing settings, fixed problem descriptions, the pinned model names once
  the startup self-test has passed, and the Decisions availability reason (an error kind and HTTP status); never a
  key, token, phone number, URL, database path or case data. `/health/diagnostics` needs the dashboard token; besides
  which settings are present (booleans) it shows the mode, `RETENTION_DAYS`, the consent notice version and URL, rate
  limiter state and 24-hour usage counts, and still no key, token or phone number.

## Retention and deletion

- `RETENTION_DAYS` (default 90) is the age, from the last update of a case, after which its material is due for
  deletion. Nothing deletes on a timer inside the app: an operator runs `scripts/purge_cases.py` (for example from
  cron) with the app stopped.
- The purge (`app.privacy.purge_cases`) is a dry run unless `--apply` is given. It deletes, per case: messages, intel,
  the case's events, state transitions, usage rows, campaign memberships (and campaigns left with no member),
  reviews, evidence item reviews (`evidence_reviews`, which hold identifier values), evidence rows, the files those
  evidence rows point to, the folders `<EXPORT_DIR>/<case_id>` and `out/reports/<case_id>`, then the case row.
  `--kind synthetic|real|all` keeps demo and real cases apart; `--case <id>` deletes one case.
- Files are found where the app wrote them: the export folder is the app's (`EXPORT_DIR`, else `out/exports`), and
  a relative `DB_PATH`, `EXPORT_DIR`, report folder or stored evidence path is resolved against `--app-dir`, the
  directory the app runs in (default: the repository root), not the directory cron starts the script in.
- Files are deleted only inside the export and report folders. An evidence path elsewhere is left in place, its
  path is printed and the script exits with status 1 (also when a file could not be removed), because once its row
  is deleted no later purge can find it; a dry run prints the paths it would leave. Every real run writes one
  `audit_log` record with the case ids and counts (no paths).
- What a purge does not reach: backups made earlier, copies of exports already downloaded or sent, data held by the
  providers above under their own terms, `seen_keys`, the `audit_log` itself, and `network.updated` events of a
  remaining case, which can still name a deleted case id and the identifier values the two cases shared (those values
  are also part of the remaining case's own record).

## Training and reuse

`TRAINING_REUSE_ENABLED` defaults to `0`. There is no training pipeline in this repository. Code that builds datasets
from cases must call `app.privacy.training_reuse_allowed(case)`, which is true only when the flag is on and the case
is synthetic: no per-case consent is collected, so real cases are never eligible in this build.

## Consent

`CONSENT_REQUIRED`, `CONSENT_NOTICE_VERSION` and `CONSENT_NOTICE_URL` record which notice a deployment says applies
(`app.privacy.consent_metadata`, shown in diagnostics). This build presents no notice and collects no consent in any
channel. Scam senders are not asked for consent; people who report a loss and receive guidance are real people whose
messages are stored like any other case.

## Usage accounting

Every Cerebras and OpenAI request made by `app/providers` records one `usage_records` row: provider, model, operation,
token counts only when the provider returned them (missing stays NULL, never 0), duration, limiter queue time and
retries. A `usage.updated` event carries the same counts and no text. Costs are estimates from verified list prices in
`config/pricing.json`, never invoices. The GPT-Live voice session is not recorded through `app.usage` yet.

## Needs formal legal review before any real deployment

1. The lawful basis for processing scam senders' messages, voice and identifiers without their consent, and for
   engaging them with an automated persona, under the Digital Personal Data Protection Act, 2023 and its rules, the
   Information Technology Act, 2000, and telecom rules on call handling.
2. Processing of personal data of third parties who appear in conversations (account holders, impersonated people,
   victims who report a loss), including their names, numbers and accounts kept unredacted as evidence.
3. Sending call audio, transcripts and chat text to OpenAI, Cerebras, Twilio and Telegram, including transfer outside
   India and each provider's retention and training terms for API data.
4. Whether any notice or consent is required for callers on the voice line, and the wording and placement of
   `CONSENT_NOTICE_VERSION` if so.
5. The retention period (`RETENTION_DAYS`), retention of backups, exports and the audit log, and how deletion
   requests are handled.
6. Evidence handling: whether the export packages, hashes and reports meet what police or the National Cybercrime
   Reporting Portal accept, and the chain of custody for them.
7. Access control for the dashboard (a single shared token, no per-user accounts) and who may review or delete cases.
8. Any future audio recording or reuse of real conversations for training or evaluation.
9. Breach notification duties and the incident process.
