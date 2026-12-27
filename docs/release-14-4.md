# Phase 14.4 operator handoff

## Deployment checklist

1. In Render, open the existing web service for [scam-bait-ai-api.onrender.com](https://scam-bait-ai-api.onrender.com). Verify the linked repository is `diyaavirmani/scam-bait-ai`, branch `main`. Record the current revision and settings. Drain active conversations. Export any records that must survive a restart before changing settings.
2. Compare the [service commands](DEPLOY_RENDER.md#service-settings) and the settings below. Keep one Python web service, one Uvicorn worker and the existing manual deployment policy. Select **Manual Deploy > Deploy a specific commit** and choose the merged SHA shown on the release pull request. Verify the deployed SHA in Render. The blueprint builds the website and dashboard on this same service.
3. Require HTTP 200 from [/health/live](https://scam-bait-ai-api.onrender.com/health/live), [/health/ready](https://scam-bait-ai-api.onrender.com/health/ready), [/health](https://scam-bait-ai-api.onrender.com/health) and [/health/voice](https://scam-bait-ai-api.onrender.com/health/voice). Check live mode, authentication, database, both channel configurations and Gather. Open [System](https://scam-bait-ai-api.onrender.com/system) after sign-in. Check publication, practice eligibility, bot identity, webhook registration and inference individually. Resolve failures before sending traffic. See [state meanings](operations.md#health-and-troubleshooting).
4. In the [Twilio trial](https://www.twilio.com/docs/usage/trials/try-out-voice), verify the specific caller, country, service number and support for external custom callbacks. If supported, set incoming voice to POST `https://scam-bait-ai-api.onrender.com/voice/incoming` and call status to POST `https://scam-bait-ai-api.onrender.com/voice/status`. The returned TwiML sets the consent and `/voice/gather` actions. Keep the signed URL, query and form intact. Do not configure forwarding. A trial that offers only static instructions cannot run this workflow.
5. Check Telegram registration with `python scripts/set_telegram_webhook.py` in the trusted live environment. Expected destination is POST `https://scam-bait-ai-api.onrender.com/telegram/webhook` with a matching webhook secret and message updates. Only for an approved, unregistered bot, append `--apply`. Stop on a mismatch. Follow [channel setup](CHANNEL_SETUP.md) for replacement approval and rollback.
6. After approval, warm the service and test with consenting participants using fictional data. Voice keys 1 and 3 are standard English and Hindi. Eligible callers alone may choose 2 or 4 for fictional English or Hindi practice. On Telegram, an eligible private sender uses `/practice`, reads the disclosure, replies `/agree`, sends the scenario and finishes with `/stop`. Verify a neutral opening, supported engagement, linked evidence, closure, one current report and its CSV. Exercise a separate help request and check no fictional persona intervenes. Confirm webhook events and operator diagnostics for the same test window.
7. Publish only approved working destinations. Set `PUBLISH_VOICE=1` for the service line and/or `PUBLIC_TELEGRAM_USERNAME=auto` or the exact approved username. Restart, then check the handset link, copy action and Telegram destination on the landing page. Publication is a separate decision from consent and channel health. Recheck observations after a restart.

## Operational boundaries

- The [blueprint](../render.yaml) specifies Free with no mounted disk. Treat the service as disposable unless a mount is independently confirmed. A spin-down, restart or deploy can lose SQLite, receipts, reports and exports. Recovery runs against surviving files only. With an existing approved mount at `/var/data`, set the paths to `/var/data/scambait.db`, `/var/data/reports` and `/var/data/exports`. Protect and restore-test backups separately. See [storage](storage.md) and [Render Free limits](https://render.com/docs/free).
- Gather keeps eight actions under the ten-hop limit, allowing one consent, six recognised caller turns and one recognition retry. Its 3.6-second processing deadline leaves headroom under the five-second fetch timeout. Cold starts may still miss it. Trial restrictions exclude ordinary human forwarding and Media Streams. Legitimate conversations close politely. The optional streaming transport is retained for eligible accounts.
- A consented Gather hang-up with no caller text records an empty deterministic summary. Exhausted recognition without accepted speech closes with `speech_unavailable` and no evidence or report job. No consent means no case. A lack of usable speech never verifies a call. Successful Telegram sending indicates API acceptance only.
- Both practice channels reuse the shared orchestrator. Identity and disclosure authorise a fictional exercise only. The detector and policy still control persona engagement. Synthetic cases remain reviewable and excluded from live totals. Keep raw IDs, caller numbers, credentials, screenshots of genuine conversations and callback bodies private.
- Startup checks the [OpenAI](https://developers.openai.com/api/docs/models) and [Cerebras](https://inference-docs.cerebras.ai/models/overview) model catalogues. Gather requires the text roles only. Use `python -m evals.provider_probe --include-persona` to preview the synthetic plan. Only after separate spending approval and a current price check, run `python -m evals.provider_probe --include-persona --live --max-requests 3 --max-usd 0.49` outside CI and demo modes. That is a reservation, not a quoted price. Inspect each model, latency, structured validation and failure category. This test cannot verify live audio or webhook routing.

## Live service settings

The table covers the [live template](../.env.example) and Render startup. Required means required for this two-channel profile. Operator input means a value to supply or approve outside the blueprint. Preserve existing private settings. The only new names are `TELEGRAM_DEMO_USER_IDS` and `PUBLIC_CONTACT_EMAIL`.

| Variable | Need | Expected format | Purpose | Template | Operator input | Sensitive |
|---|---|---|---|---|---|---|
| `APP_MODE` | Required | live | Runtime policy | Yes | No | No |
| `OFFLINE_DEMO` | Required | 0 | Disable provider-free mode | Yes | No | No |
| `DEMO_MODE` | Required | 0 | Normal external service | Yes | No | No |
| `PUBLIC_BASE_URL` | Required origin | HTTPS origin, no path | Signed callbacks | Yes | Only for override or outside Render | No |
| `DASHBOARD_TOKEN` | Required | Independent random ASCII secret, 32+ chars | Operator access | Yes | Yes | Yes |
| `API_KEY` | Required | Independent random ASCII secret, 32+ chars | Protected ingestion | Yes | Yes | Yes |
| `TELEGRAM_WEBHOOK_SECRET` | Required | Independent 32 to 256 letters, digits, underscores or hyphens | Authenticate updates and derive conversation references | Yes | Yes | Yes |
| `OPENAI_API_KEY` | Required | Provider key | Decisions and fallback | Yes | Yes | Yes |
| `CEREBRAS_API_KEY` | Required | Provider key | Detection, persona and reports | Yes | Yes | Yes |
| `PERSONA_MODEL` | Required | gpt-oss-120b | Persona and report model | Yes | No | No |
| `FLAG_MODEL` | Required | qwen-3.8-27b | Detection model | Yes | No | No |
| `DECISIONS_MODEL` | Required | gpt-6-luna | Conditional decision check | Yes | No | No |
| `LIVE_MODEL` | Stream only | gpt-live-1 | Streaming audio | Yes | No | No |
| `CEREBRAS_RPM_OSS` | Required | Positive integer, 5 | Persona request budget | Yes | No | No |
| `CEREBRAS_RPM_QWEN` | Required | Positive integer, 5 | Detection request budget | Yes | No | No |
| `VOICE_ENABLED` | Required | 1 | Enable inbound voice | Yes | No | No |
| `VOICE_TRANSPORT` | Required | gather for trial, stream only if supported | Choose transport at startup | Yes | No | No |
| `VOICE_DEMO_CALLER` | Optional | One verified E.164 caller distinct from service | Allow fictional practice consent | Yes | If enabling | Yes |
| `TWILIO_ACCOUNT_SID` | Required | AC and 32 hexadecimal digits | Validate account | Yes | Yes | Yes |
| `TWILIO_AUTH_TOKEN` | Required | Provider token | Validate signatures | Yes | Yes | Yes |
| `TWILIO_PHONE_NUMBER` | Required | E.164 service number | Validate inbound destination | Yes | Yes | Private until published |
| `CALL_BATCH_SECONDS` | Required | Positive integer, 20 | Streaming analysis interval | Yes | No | No |
| `PUBLISH_VOICE` | Optional | 0 or 1 | Explicit public number release | Yes | If publishing | No |
| `TELEGRAM_BOT_TOKEN` | Required | BotFather token | Telegram API access | Yes | Yes | Yes |
| `TELEGRAM_DEMO_USER_IDS` | Optional | Comma-separated positive numeric IDs | Practice eligibility | New | If enabling | Yes |
| `PUBLIC_TELEGRAM_USERNAME` | Optional | auto or bot username without @ | Confirm and publish bot link | Yes | If publishing | No |
| `PUBLIC_CONTACT_EMAIL` | Optional | Approved project email | Published contact link | New | If publishing | Public |
| `DB_PATH` | Required | ./data/scambait.db | SQLite file | Yes | Only for mount | Internal path |
| `REPORT_DIR` | Required | ./data/reports | Saved report versions | Yes | Only for mount | Internal path |
| `EXPORT_DIR` | Required | ./data/exports | Export packages | Yes | Only for mount | Internal path |
| `PDF_FONT_PATH` | Optional | Readable font path | PDF font override | Yes | If overriding | Internal path |
| `MAX_TURNS` | Required | Positive integer, 20 | Investigation limit | Yes | No | No |
| `GOODBYE_CLOSE_MINUTES` | Required | Positive integer, 60 | Recovery and practice timeout | Yes | No | No |
| `IDLE_CLOSE_HOURS` | Required | Positive integer, 24 | Ordinary inactivity | Yes | No | No |
| `HEALTH_FRESHNESS_SECONDS` | Required | Positive integer, 300 | Observation expiry | Yes | No | No |
| `RETENTION_DAYS` | Required | Positive integer, 7 | Retention policy for cleanup | Yes | Review | No |
| `RECORDING_ENABLED` | Required | 0 | No audio recording | Yes | No | No |
| `TRAINING_REUSE_ENABLED` | Required | 0 | No reuse | Yes | No | No |
| `CONSENT_REQUIRED` | Required | 1 | Gate investigation | Yes | No | No |
| `CONSENT_NOTICE_VERSION` | Required | Nonempty version, v1 | Bind agreement to disclosure | Yes | Review | No |
| `CONSENT_NOTICE_URL` | Optional | HTTPS URL | Defaults to backend /privacy | Yes | If overriding | No |
| `PYTHON_DOTENV_DISABLED` | Render | 1 | Use service configuration | Blueprint | No | No |
| `PYTHON_VERSION` | Render | 3.12.14 | Python runtime | Blueprint | No | No |
| `NODE_VERSION` | Render | 22.24.0 | Frontend build runtime | Blueprint | No | No |
| `RENDER` | Render | true | Trusted platform marker | Platform | No | No |
| `RENDER_EXTERNAL_URL` | Render | HTTPS onrender.com origin | Fallback backend origin | Platform | No | No |
| `PORT` | Render | Assigned TCP port | Uvicorn bind port | Platform | No | No |
