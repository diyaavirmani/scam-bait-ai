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

The [live template](../.env.example) belongs in a separate private environment. Existing process variables override local `.env` values. Empty assignments can override application defaults, so keep the model names populated. On Render, `PYTHON_DOTENV_DISABLED=1` disables file loading. A local edit never updates a deployed service.

## Choose a mode

| Settings | Behavior |
|---|---|
| `APP_MODE=synthetic_demo`, `OFFLINE_DEMO=1` | Explicit opt-in. Local rules, guarded canned replies, deterministic reports and an in-memory database. All new cases are synthetic. |
| `APP_MODE=synthetic_demo`, `OFFLINE_DEMO=0` | Synthetic cases with provider calls. Telegram and voice ingress stay disabled. |
| `APP_MODE=local_dev` | Default without a mode. Provider calls are enabled and channel credentials can activate real integrations. Keep it isolated on loopback. |
| `APP_MODE=live` | Requires both access secrets, valid retention and applicable channel safeguards. Use separate persistent storage and a dedicated service. |

Outside the offline demo, the legacy `DEMO_MODE=1` selects synthetic mode only when `APP_MODE` is empty. It does not disable provider calls. The offline flag defaults to off in [Settings](../app/config.py). The live template explicitly disables offline mode.

Offline startup refuses a disk `DB_PATH`, provider keys, Telegram credentials, Twilio credentials or sender settings, enabled external channels, recording and training reuse. Leave `DB_PATH` unset or use `:memory:`. An existing database always stays separate.

## Access and limits

* `DASHBOARD_TOKEN` protects operator pages, case data, exports, the operator event stream and API docs. The internal simulation API requires the same operator credentials. `API_KEY` protects the separate honeypot endpoint. Offline startup generates a fresh secret for each blank value. To exercise operator routes locally, supply separate random secrets to the isolated process.
* Outside offline mode, blank access settings can leave operator routes open in development and synthetic mode. Use private credentials before exposing a service. Internal test sessions require operator authentication and use their own session cookie. Provider-backed tests can incur charges.
* `PLAYGROUND_MAX_SESSIONS=80` caps active sessions. `PLAYGROUND_SESSION_SECONDS=3600` sets expiry from creation. Per-session limits default to 12 cases and 90 processing attempts via `PLAYGROUND_MAX_CASES` and `PLAYGROUND_MAX_ATTEMPTS`. Each case uses the smaller of `PLAYGROUND_MAX_MESSAGES=30` and `MAX_TURNS=20`.
* `IDLE_CLOSE_HOURS=24` controls inactivity closure. `GOODBYE_CLOSE_MINUTES=60` handles missed goodbye closures. Recognized stop and goodbye commands can close a case immediately.

## Provider and channel settings

Set `OFFLINE_DEMO=0` only on a separately prepared service. The [startup checks](../app/main.py) require both `OPENAI_API_KEY` and `CEREBRAS_API_KEY` and check Cerebras model access. In live mode they also check OpenAI model access. See [model contracts and costs](evaluation/models142.md). The sample lists model names and default limits. `CEREBRAS_RPM_OSS` and `CEREBRAS_RPM_QWEN` set the per-model request budgets. `HEALTH_FRESHNESS_SECONDS` defaults to 300.

| Channel | Configuration |
|---|---|
| Telegram | Set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` and the public HTTPS origin in `PUBLIC_BASE_URL`. Registration is a separate owner action. Application startup never registers a webhook. |
| Twilio Voice | Set `VOICE_ENABLED=1`, `TWILIO_AUTH_TOKEN`, `TWILIO_ACCOUNT_SID`, the E.164 service number in `TWILIO_PHONE_NUMBER` and a trusted HTTPS backend origin. Set `VOICE_ENABLED=0` explicitly for text-only use because Twilio settings can enable voice automatically. |
| `VOICE_TRANSPORT=gather` | Selected by the live template and Render blueprint. Requires consent and a notice version. Twilio supplies speech recognition and synthesis over HTTPS. Startup still checks the text models on both providers and skips the realtime model check. |
| `VOICE_TRANSPORT=stream` | Default when the variable is absent. Requires Media Streams, WSS and access to `LIVE_MODEL`. `CALL_BATCH_SECONDS=20` sets the streaming transcript batch interval. |
| `VOICE_DEMO_CALLER` | Optional, blank by default. Only for live Gather with one private verified E.164 participant number, distinct from the service number. Fictional role-play also requires separate keypad consent and a supported suspicious decision. Keep this number out of public configuration. |

Follow [channel setup](CHANNEL_SETUP.md) for trial eligibility, consent keys and signed callback checks. Drain active calls before switching transport. Remove the practice setting when restoring streaming, then restart and verify the transport in `/health/voice`. There is no mid-call switch.

The [bridge](../app/voice/bridge.py), [call state](../app/voice/state.py) and [optional local voice activity detector](../app/voice/vad.py) define advanced timing and speech thresholds. Keep their defaults unless testing a specific transport change.

## Publishing channel links

`PUBLIC_BASE_URL` is the public **backend** HTTPS origin. Never substitute a static website URL for it. `PUBLIC_SITE_URL` is an optional separate HTTPS website origin for canonical URLs, indexing and social previews. The production HTML comes from FastAPI. If the hosts differ, route public pages and metadata to FastAPI through the web proxy. Assets can be served separately. Keep the operator interface, session requests and SSE on one origin.

The [Render guide](DEPLOY_RENDER.md) explains how the origin is selected and how to run preflight checks. Only publish public destinations after verifying the service. Set `PUBLISH_VOICE=1` for the E.164 voice service number. Use `PUBLIC_TELEGRAM_USERNAME=auto` to publish the bot returned by getMe or enter its expected username without @ to require a match. Blank hides the link. Restart for changes to take effect. Do not provide provider tokens to Vite.

The [live environment table](release-14-4.md#live-service-settings) lists the operator inputs. The two additional optional settings default to empty. `TELEGRAM_DEMO_USER_IDS` is a private comma-separated list of eligible numeric sender IDs. A malformed list blocks live startup. Practice still requires consent on each new exercise. `PUBLIC_CONTACT_EMAIL` publishes an approved project mailbox. Leave it empty to retain the existing maintainer link.

## Storage and consent

The live template uses `DB_PATH=./data/scambait.db`, `REPORT_DIR=./data/reports` and `EXPORT_DIR=./data/exports`. Existing installations without these settings still default to `scambait.db`, `out/reports` and `out/exports`. Preserve existing paths before upgrading. `PDF_FONT_PATH` can point to a readable local font. Check multilingual exports against the UTF-8 transcript. See [backup and retention](storage.md).

The live profile requires `CONSENT_REQUIRED=1` and a `CONSENT_NOTICE_VERSION`. A blank `CONSENT_NOTICE_URL` resolves to the trusted service origin plus `/privacy`. Telegram uses `/agree` and voice uses a keypress. These gates do not authorize operator imports or API submissions. The application stores transcripts and has no audio recorder. Leave `RECORDING_ENABLED` and `TRAINING_REUSE_ENABLED` off. Retention is seven days in the template. The purge command must actually be run to enforce it.
