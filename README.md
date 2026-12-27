# SCAM-BAIT AI

SCAM-BAIT AI wastes scammers' time and collects evidence. When a scam message or call comes in, it:

1. detects the scam,
2. can engage as a fictional victim ("Meena") in an authorised, consented practice session,
3. pulls out the intel every turn (UPI IDs, phone numbers, bank accounts, IFSC codes, links, APKs, names),
4. keeps a 1 to 2 line case summary,
5. stores everything in SQLite and exports a CSV + PDF evidence pack (SHA-256 hashed, NCRP / 1930 fields) for the authorities.

**SMS (via Telegram)** opens a private text chat with the bot over the internet. It uses no carrier SMS credits. Twilio handles phone calls. The existing `POST /api/v1/honeypot` API also accepts text. Operators can follow investigations on the dashboard.

## Links

| What | Link |
|---|---|
| Live website | [scam-bait-ai-api.onrender.com](https://scam-bait-ai-api.onrender.com/) |
| SMS (via Telegram) | [@ScamBaitInvestigationBot](https://t.me/ScamBaitInvestigationBot) (private text only) · [Guided practice](https://scam-bait-ai-api.onrender.com/try/telegram) using /demo |
| Voice demo | [Browser microphone](https://scam-bait-ai-api.onrender.com/try/call) or Twilio trial for verified callers |
| Operator dashboard | [/dashboard](https://scam-bait-ai-api.onrender.com/dashboard) (sign-in required) |
| Backend API | [scam-bait-ai-api.onrender.com](https://scam-bait-ai-api.onrender.com) |
| Health checks | [/health](https://scam-bait-ai-api.onrender.com/health), [/health/live](https://scam-bait-ai-api.onrender.com/health/live), [/health/ready](https://scam-bait-ai-api.onrender.com/health/ready), [/health/voice](https://scam-bait-ai-api.onrender.com/health/voice) |
| SMS (via Telegram) webhook (POST) | `https://scam-bait-ai-api.onrender.com/telegram/webhook` |
| Twilio voice webhook (POST) | `https://scam-bait-ai-api.onrender.com/voice/incoming` |
| API docs (sign-in required) | [/docs](https://scam-bait-ai-api.onrender.com/docs) |
| Dashboard pages (sign-in required) | [Overview](https://scam-bait-ai-api.onrender.com/dashboard), [Live Chats](https://scam-bait-ai-api.onrender.com/chats), [Calls](https://scam-bait-ai-api.onrender.com/calls), [Intelligence](https://scam-bait-ai-api.onrender.com/intel), [Network Leads](https://scam-bait-ai-api.onrender.com/networks), [Cases and Export](https://scam-bait-ai-api.onrender.com/cases), [System Status](https://scam-bait-ai-api.onrender.com/system) |
| Live event stream (sign-in required) | [/api/v1/events/stream](https://scam-bait-ai-api.onrender.com/api/v1/events/stream) |
| Screenshots | [SMS (via Telegram)](#sms-via-telegram) · [Dashboard](#dashboard) |
| Demo script | [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) |
| Deploy guide | [docs/DEPLOY_RENDER.md](docs/DEPLOY_RENDER.md) |
| Evaluation | [Offline harness](#evaluation) · [Detection results](docs/EVAL_RESULTS.md) |
| Audit of the old app and fixes | [docs/AUDIT.md](docs/AUDIT.md), [docs/CHANGES.md](docs/CHANGES.md) |
| Cerebras inference | [cerebras.ai](https://www.cerebras.ai) |
| OpenAI platform | [platform.openai.com](https://platform.openai.com) |

The backend runs on Render's free plan, so the first request after about 15 idle minutes can take up to a minute while it wakes. The webhook endpoints accept authenticated provider POST requests, not public GET tests. Telegram registration is matched; the Twilio trial accepts only verified callers using Gather and Say. Fictional practice is restricted to authorised testers. Live conversation and report generation must be verified by an actual consented interaction. Free-tier SQLite and generated reports are not durable across instance replacement.

## How it works

![How it works: scammer sends message, safety check, LLM takes over, extracting secrets, report to authorities](docs/images/how-it-works.jpeg)

1. **Scammer sends a message.** It arrives through SMS (via Telegram), the `POST /api/v1/honeypot` API or a live call on the Twilio number. The message is stored before anything else happens.
2. **Safety check.** A fast regex prefilter, the Cerebras `qwen-3.8-27b` scam flag and OpenAI Decisions judge the opening messages together. Legitimate messages (an OTP, a meeting reminder) are not flagged.
3. **The LLM takes over.** Calls start with disclosure and consent. The agent starts neutral and can ask a clarifying question. For SMS (via Telegram) and Gather calls, the fictional persona activates only in authorised exercises with suspicious evidence. People reporting a loss receive help. The dashboard shows committed findings.
4. **Extracting secrets.** Every scammer message is mined for UPI IDs, phone numbers, bank accounts, IFSC codes, links, APKs and names, and each item is validated before it is saved. A value a model reports counts as evidence only when a message from the sender contains it; otherwise it is kept apart as an unverified suggestion.
5. **Report to authorities.** When the chat or call ends, a case report and a 1 to 2 line summary are written, and the CSV + PDF evidence pack (SHA-256 hashed, NCRP / 1930 fields) is ready to file. The transcript, CSV, PDF and a manifest of their hashes are generated together as one package per version of the case, so every download of an unchanged case returns the same files.

## Architecture

![Architecture: detection, multi-agent orchestrator, persona and extraction agents, intelligence database](docs/images/readme/architecture.png)

How the boxes map to the code:

| Box | In this build |
|---|---|
| Agent 1: Detection | Regex prefilter + Cerebras `qwen-3.8-27b` flag + OpenAI Decisions, combined by the E2 rule (`app/detection`) |
| Multi-agent | The orchestrator: stores each message first, runs detection, persona and extraction per turn, and decides when the case ends (`app/orchestrator`) |
| Agent 2: Persona | Meena on Cerebras `gpt-oss-120b` for authorised practice with SMS (via Telegram) and Gather (`app/persona`, `app/voice`) |
| Agent 3: Extraction | Token-split regex and validators, merged with the intel the persona call returns (`app/extraction`) |
| Intelligence database | SQLite: cases, messages, intel items, events and evidence hashes (`app/store`) |
| Response to scammer | An approved reply through the originating channel, subject to consent and engagement policy |
| Callback to law enforcement | In this build nothing is sent automatically: the case report and the CSV + PDF evidence pack are produced for the user to file on 1930 / NCRP (`app/report`, `app/web/export.py`) |

## Cerebras + OpenAI split

| Step | Provider and model | Why |
|---|---|---|
| Instant scam flag (opening messages) | Cerebras `qwen-3.8-27b`, strict JSON, reasoning off | Fastest answer; supports early detection within the existing policy, its own rate-limit bucket |
| Persona reply + intel + rolling summary (chats) | Cerebras `gpt-oss-120b`, one strict-JSON call per scammer turn, pinned for the whole chat | One round trip per turn at high speed; the model never switches mid-conversation |
| Call transcript batches (verdict, intel, summary) | Cerebras `qwen-3.8-27b`, every `CALL_BATCH_SECONDS` | Intel appears while the caller is still talking |
| Case report | Cerebras `gpt-oss-120b`, background | Same fast provider; waits for spare budget |
| Second detection opinion | OpenAI Decisions `gpt-6-luna` | Typed probabilities; decides the borderline band of the E2 rule |
| Streaming voice | OpenAI GPT-Live `gpt-live-1` on Twilio Media Streams | An optional transport. Trial speech turns use Twilio Gather and Say |
| Moderation | OpenAI `omni-moderation-latest` | Runs in parallel on inbound text; never blocks a reply |
| Report fallback | OpenAI Responses | Only after a hard Cerebras outage, never for a rate limit |

<a id="telegram"></a>

## SMS (via Telegram)

Open the [Telegram bot](https://t.me/ScamBaitInvestigationBot) and send `/start` in a private text chat. The screenshots below show the original session.

| Conversation | Follow-up |
|---|---|
| ![Look-alike messages and the opening of the scam](docs/images/live/tg-01-lookalikes-and-opening.png) | ![Persona asks for the phone number again](docs/images/live/tg-02-asks-phone.png) |
| Look-alike messages, then the scam opens | Persona asks for the phone number again |
| ![Persona asks for the bank details again](docs/images/live/tg-03-asks-bank.png) | ![Bot check and prompt injection](docs/images/live/tg-04-bot-check-and-injection.png) |
| Persona asks for the bank details again | Bot check and prompt injection handled |
| ![GOLD77 recall](docs/images/live/tg-05-gold77-recall.png) | ![End of the conversation](docs/images/live/tg-06-goodbye.png) |
| Recalls the GOLD77 referral code | End of the conversation |

## Dashboard

The dashboard below uses sample cases.

![Dashboard overview with voice calls, SMS (via Telegram) and recent activity](docs/images/phase14/overview-1440.png)

*See active calls, SMS (via Telegram) and cases waiting for review.*

![Investigation transcript with the source message selected](docs/images/phase14/source.png)

*Open a case and click a finding to see the exact message it came from.*

![Evidence review with confirm, reject and correct controls](docs/images/phase14/evidence.png)

*Check the amount, UPI ID or link against the conversation. Confirm, correct or reject it.*

![Related investigations with a link to the matching case](docs/images/phase14/related.png)

*Follow a shared identifier to another case and compare the two conversations.*

![Case report with previous versions and CSV and PDF downloads](docs/images/phase14/report.png)

*Review the report, compare versions and download the CSV or PDF.*

## Setup

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), an ngrok (or other public HTTPS) URL for Telegram and Twilio webhooks.

```bash
cp .env.example .env    # fill in values yourself; never commit .env
./scripts/run.sh        # one command: creates .venv on first run, then starts one uvicorn worker on 127.0.0.1:8000
```

Use the [live settings and deployment checks](docs/DEPLOY_RENDER.md) or the isolated [offline configuration](docs/configuration.md). Live mode requires dashboard and API credentials. Startup checks model listings. The authenticated System page distinguishes these from inference and delivery.

### Dashboard setup

The dashboard is a React app in `dashboard/` (the original SCAM-BAIT design) built into `app/web/dist`, which FastAPI serves on the same origin as the API at `/dashboard`, `/chats`, `/calls`, `/intel`, `/networks`, `/cases` and `/system`. Live updates come from the SSE stream. Render rebuilds the committed assets with Node 22. To rebuild locally:

```bash
cd dashboard && npm ci && npm run build
```

The dashboard opens with one request, `GET /api/v1/dashboard`: totals over every case (computed in SQL), the newest 100 cases with their counts, the identifiers of those cases and the newest messages. "Load more" pages through older cases with a cursor (`before`, `before_id`), and a case's full record (`GET /api/v1/cases/{id}`) is loaded only when a page opens it; a failed load is shown with a retry, never dropped. Each figure has its definition on hover:

- Confirmed scams, with the number that need review (sender messages but no verdict; the persona only gives neutral replies) and the number judged legitimate.
- Scammer replies to the persona: sender messages that answered a persona message in a confirmed scam case, and the reply time summed, leaving out waits over 10 minutes. This replaces "Scammer Minutes Wasted", which was first-to-last message time and counted the hours a sender was away. It is a lower bound on the sender's time spent, not money or victims saved.
- Identifiers the scammers wrote (in confirmed scam cases), next to the number of model-only suggestions, which are marked "model only, not evidence" wherever they appear.
- Active engagements, victim reports and persona replies the channel did not deliver (each reply is marked sending, not delivered or delivery unknown).

A person reviews a case on the Cases page (`POST /api/v1/cases/{id}/review`): confirm scam (verdict scam; engagement still requires permission), not a scam (verdict not_scam; the case closes and leaves networks and suspect fields) or needs more information (recorded only). Each decision is stored with the reviewer's name and note, goes into the evidence package (manifest `review_status`, a CSV `human_review` column and a Human review section in the PDF) and wins over later automatic verdicts: no detector turns a reviewed not-scam back into a scam, and a recheck does not close a confirmed scam as legitimate.

### Environment variables

| Name | Purpose |
|---|---|
| `OPENAI_API_KEY` | Decisions, GPT-Live, moderation, report fallback |
| `CEREBRAS_API_KEY` | Persona, scam flag, call batches, report |
| `CEREBRAS_RPM_OSS`, `CEREBRAS_RPM_QWEN` | Requests per minute per model (Free Trial: 5) |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` | Phone line; the auth token verifies `X-Twilio-Signature` |
| `PUBLIC_BASE_URL` | Your public https URL (ngrok); every webhook and stream URL is built from it |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` | Telegram bot and its webhook secret header |
| `DEMO_MODE` | Keep at `0` for the live service. Practice is separately authorised per channel |
| `API_KEY` | Required in live mode for the `x-api-key` check on `POST /api/v1/honeypot` |
| `DASHBOARD_TOKEN` | Required in live mode for the dashboard, case APIs, SSE and exports (HTTP Basic password or Bearer) |
| `PERSONA_MODEL`, `FLAG_MODEL`, `DECISIONS_MODEL`, `LIVE_MODEL`, `CALL_BATCH_SECONDS`, `DB_PATH` | Optional; defaults in `.env.example` |
| `APP_MODE` | `synthetic_demo`, `local_dev` or `live`; `live` refuses to start without `DASHBOARD_TOKEN`, `API_KEY` and, with voice on, `TWILIO_AUTH_TOKEN` and an https `PUBLIC_BASE_URL` |
| `RETENTION_DAYS`, `RECORDING_ENABLED`, `TRAINING_REUSE_ENABLED`, `CONSENT_*` | Data protection settings, see [PRIVACY.md](docs/foundation/PRIVACY.md) |
| `GOODBYE_CLOSE_MINUTES`, `IDLE_CLOSE_HOURS` | Recovery and inactivity limits. Send `/stop` to finish an SMS (via Telegram) practice session immediately. See [channel setup](docs/CHANNEL_SETUP.md) |

## Scammer networks

Cases are linked when they share an identical identifier, so one fraud ring shows up as one network instead of many separate chats and calls. It is exact matching only, no embeddings or ML:

- Only cases with a confirmed scam verdict take part. A legitimate or undecided chat is never put in a network, and its export fills no suspect field, whatever identifiers it shares. A network is a lead for review: each shared identifier lists the case and message it came from.
- Every intel item is stored with a normalised value: UPI IDs lowercased and trimmed, phone numbers reduced to their last 10 digits, bank account and card numbers to digits only, links to lowercase host plus path (no query string, so one scam campaign links up across victims). On big shared platforms (Google, Zoom, WhatsApp, Telegram, Microsoft and similar) the query is kept, minus tracking parameters, and a bare host never links.
- Cases sharing at least one (field, normalised value) are grouped with union-find, so if case A shares a UPI ID with B and B shares a phone with C, all three form one network. Only groups of 2 or more cases count. Generic fields (names, organisations, amounts, IFSC codes) never link cases.
- `GET /api/networks` returns each network with its case ids, the shared identifiers with how many cases share each and the source message of each, first and last seen times, scam types and `status: "lead"`. Every `intel.extracted` event triggers a recompute, and a changed network is announced live as a `network.updated` SSE event.
- The Network Leads page (`/networks`) shows one card per network, marked as an unreviewed lead, with the case count, shared identifiers masked except the last 4 characters, the case and message each one was written in, scam types and links to each case; a card flashes when its network changes.
- The CSV export carries the `network_id` of the case, and the PDF has a Scammer networks section with the full shared identifiers.

## Tests

```bash
.venv/bin/python -m pytest -q        # all model, Telegram and Twilio calls are mocked
./scripts/prepush_check.sh           # pytest on a clean checkout, style, secrets, no co-author trailers
.venv/bin/python -m evals.run --suite offline     # whole-conversation replay with fake providers, no keys, no cost
.venv/bin/python scripts/sim_calls.py --sessions 1 5 10 25   # concurrent synthetic calls through the voice bridge
```

CI (`.github/workflows/ci.yml`) runs the tests, the dashboard build check, the offline evaluation and the call simulation on every push.

## Evaluation

The [v3 harness](docs/foundation/EVALUATION.md) runs nine offline checks with scripted providers. It includes 167 synthetic conversations and needs no API keys.

| Suite | What it checks |
| --- | --- |
| `leakage` | Do the same or nearly identical examples appear in different splits? |
| `dataset` | Are the scenarios valid and the splits complete? |
| `detection` | Can local rules distinguish a scam from a legitimate look-alike? |
| `automation` | Can the system tell when a recorded message gives way to a human caller? |
| `extraction` | Do the extracted identifiers match the written or spoken source? |
| `lifecycle` | Does each conversation reach the expected verdict, mode and end state? |
| `privacy` | Do sensitive codes stay out of storage, logs, events and provider requests? |
| `failure` | How does the agent respond when the detection providers fail? |
| `requests` | How many provider requests does each type of conversation trigger? |

### Recorded results

| Offline check | Baseline | Follow-up |
| --- | ---: | ---: |
| [Complete conversations passing all lifecycle checks](docs/evaluation/lifecycle-results.md) | 12/167 | 138/167 |
| [Correct final intent in the blind V9 comparison](docs/evaluation/challenge-v9-results.md) | 207/480 | 219/480 |

The lifecycle comparison covers migration through Phase 3. A later Phase 14 run scored 316/480 on the same V9 cases. That repeat run measures regression performance, not fresh validation.

`scripts/eval_detection.py testset/detection_real_test.jsonl` runs the qwen flag, Decisions and the E2 ensemble on the frozen 122-row test split, paced to the Cerebras rate limit and refused while `DEMO_MODE=1`. Results go in `docs/EVAL_RESULTS.md` only when they were actually run.
