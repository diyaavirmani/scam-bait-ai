# Configuration

[HTTP API](api.md) · [Architecture](architecture.md) · [Operations](operations.md)

## Run the offline site

Use Python 3.12 from the repository root. The built dashboard is in `app/web/dist`. The following shell commands create a new environment and install the pinned dependencies. Installation needs package access. Running the offline server needs no provider credentials.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
env -i HOME="$HOME" PATH="$PATH" PYTHON_DOTENV_DISABLED=1 \
  APP_MODE=synthetic_demo OFFLINE_DEMO=1 DB_PATH=:memory: \
  .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Open [the homepage](http://127.0.0.1:8000/) without credentials. Check [readiness](http://127.0.0.1:8000/health/ready) for `offline_demo: true`. The model self-test stays false. Restarting clears the database. For local review, inject a private `DASHBOARD_TOKEN` into the server process before starting it. Use [the dashboard](http://127.0.0.1:8000/dashboard) with any username and the token as the password.

To use a file instead, copy [`.env.example`](../.env.example) to a new `.env` in an isolated checkout and run `bash scripts/run.sh` with the virtual environment installed. Existing process variables override the file. Keep secrets out of the repository. The clean command above deliberately skips dotenv files and inherited integration settings.

## Choose a mode

| Settings | Behavior |
|---|---|
| `APP_MODE=synthetic_demo`, `OFFLINE_DEMO=1` | Explicit opt-in. Local rules, guarded canned replies, deterministic reports and an in-memory database. All new cases are synthetic. |
| `APP_MODE=synthetic_demo`, `OFFLINE_DEMO=0` | Synthetic cases with provider calls. Telegram, SMS and voice ingress stay disabled. |
| `APP_MODE=local_dev` | Default without a mode. Provider calls are enabled and channel credentials can activate real integrations. Keep it isolated on loopback. |
| `APP_MODE=live` | Requires both access secrets, valid retention and applicable channel safeguards. Use separate persistent storage and a dedicated service. |

Outside the offline demo, the legacy `DEMO_MODE=1` selects synthetic mode only when `APP_MODE` is empty. It does not disable provider calls. The offline flag defaults to off in [Settings](../app/config.py). The example file opts in explicitly.

Offline startup refuses a disk `DB_PATH`, provider keys, Telegram credentials, Twilio credentials or sender settings, enabled SMS or voice, recording and training reuse. Leave `DB_PATH` unset or use `:memory:`. An existing database always stays separate.

## Access and limits

* `DASHBOARD_TOKEN` protects operator pages, case data, exports, the operator event stream and API docs. The internal simulation API requires the same operator credentials. `API_KEY` protects the separate honeypot endpoint. Offline startup generates a fresh secret for each blank value. To exercise operator routes locally, supply separate random secrets to the isolated process.
* Outside offline mode, blank access settings can leave operator routes open in development and synthetic mode. Use private credentials before exposing a service. Internal test sessions require operator authentication and use their own session cookie. Provider-backed tests can incur charges.
* `PLAYGROUND_MAX_SESSIONS=80` caps active sessions. `PLAYGROUND_SESSION_SECONDS=3600` sets expiry from creation. Per-session limits default to 12 cases and 90 processing attempts via `PLAYGROUND_MAX_CASES` and `PLAYGROUND_MAX_ATTEMPTS`. Each case uses the smaller of `PLAYGROUND_MAX_MESSAGES=30` and `MAX_TURNS=20`.
* `IDLE_CLOSE_HOURS=24` controls inactivity closure. `GOODBYE_CLOSE_MINUTES=60` handles missed goodbye closures. Recognized stop and goodbye commands can close a case immediately.

## Provider and channel settings

Set `OFFLINE_DEMO=0` only on a separately prepared service. The [startup checks](../app/main.py) require both `OPENAI_API_KEY` and `CEREBRAS_API_KEY` and check the pinned Cerebras models. The sample lists model names and default limits. `CEREBRAS_RPM_OSS` and `CEREBRAS_RPM_QWEN` set the per-model request budgets. `HEALTH_FRESHNESS_SECONDS` defaults to 300.

| Channel | Configuration |
|---|---|
| Telegram | Set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` and the public HTTPS origin in `PUBLIC_BASE_URL`. Registration is a separate owner action. Application startup never registers a webhook. |
| Twilio SMS | Set `TWILIO_SMS_ENABLED=1`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `PUBLIC_BASE_URL` and a Messaging Service SID in `TWILIO_MESSAGING_SERVICE_SID` or an E.164 number in `TWILIO_SMS_NUMBER`. The service takes priority. The number falls back to `TWILIO_PHONE_NUMBER`. Sending requires live mode. `SMS_MAX_SEGMENTS=3` caps ordinary replies. |
| Twilio Voice | Set `VOICE_ENABLED=1`, `TWILIO_AUTH_TOKEN` and HTTPS `PUBLIC_BASE_URL`. Supply `TWILIO_ACCOUNT_SID` and `TWILIO_PHONE_NUMBER` for account and destination checks. `LIVE_MODEL` selects the voice model and `CALL_BATCH_SECONDS=20` sets the transcript batch interval. Explicitly set `VOICE_ENABLED=0` for text-only use because Twilio settings can enable it automatically. |

The [bridge](../app/voice/bridge.py), [call state](../app/voice/state.py) and [optional local voice activity detector](../app/voice/vad.py) define advanced timing and speech thresholds. Keep their defaults unless testing a specific transport change.

## Publishing channel links

`PUBLIC_BASE_URL` is the public **backend** HTTPS origin. Never substitute a static website URL for it. `PUBLIC_SITE_URL` is an optional separate HTTPS website origin for canonical URLs, indexing and social previews. The production HTML comes from FastAPI. If the hosts differ, route public pages and metadata to FastAPI through the web proxy. Assets can be served separately. Keep the operator interface, session requests and SSE on one origin.

Channel publication requires `APP_MODE=live`, an HTTPS backend origin and the corresponding adapter credentials. After verifying the service, publish calls with `PUBLISH_VOICE=1` and `TWILIO_PHONE_NUMBER`, SMS with `PUBLISH_SMS=1` and an explicit `TWILIO_SMS_NUMBER`, and Telegram with `PUBLIC_TELEGRAM_USERNAME` without the @ symbol. Use E.164 phone numbers. Verify each capability independently, including membership in any configured Messaging Service. These settings are public disclosure decisions. A web link does not verify delivery. Restart the worker to apply changes.

## Storage and consent

Persistent deployments default to `DB_PATH=scambait.db`, `EXPORT_DIR=out/exports` and reports under `out/reports`, relative to the service working directory. `PDF_FONT_PATH` can point to a local font. Check multilingual exports against the UTF-8 transcript. See [backup and retention](operations.md#persistent-storage-and-backups).

`CONSENT_REQUIRED=1` needs a `CONSENT_NOTICE_VERSION` in live mode. Telegram and SMS notices can include `CONSENT_NOTICE_URL`. These channel gates use Telegram `/agree`, SMS `AGREE` and a voice keypress. They do not collect consent for operator imports or API clients. The app stores transcripts and has no audio recorder. Leave `RECORDING_ENABLED` and `TRAINING_REUSE_ENABLED` off. The reuse flag alone starts no training job and cannot authorize reuse of visitor or real cases.
