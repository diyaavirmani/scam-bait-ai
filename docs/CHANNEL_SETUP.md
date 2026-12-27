# Voice and Telegram setup

The single Render web service serves the site, protected dashboard, Twilio Voice and Telegram private text. Both channels send observations into the existing investigation orchestrator and its closure and reporting policy. The public communication options are voice and Telegram only.

## Before changing provider routing

1. Confirm permission to change each destination. Record existing provider routing and rollback settings privately. Use only consenting test participants and fictional scenarios. Leave recording and training reuse disabled.
2. Deploy the intended private branch with one worker. Use `APP_MODE=live`, `OFFLINE_DEMO=0`, `DEMO_MODE=0`, distinct `DASHBOARD_TOKEN` and `API_KEY`, provider credentials, and file-backed SQLite. See [configuration](configuration.md) and [operations](operations.md). Enable `CONSENT_REQUIRED=1`, set a version and review the linked privacy notice before opening traffic.
3. Use the backend HTTPS origin for every webhook, even if the public website moves. Supply `PUBLIC_BASE_URL` for a custom domain. Otherwise the Render process can use its trusted `RENDER_EXTERNAL_URL`. Local registration requires the same verified origin. Preserve paths, query strings, POST form data and signature headers without redirects.
4. Check the deployed host immediately before testing. Expect HTTP 200 and JSON from `/health/live`, `/health/ready` and `/health`. Require `ready`, database connectivity, live mode, dashboard authentication, no missing settings and `configured` for each intended channel in `channel_status`. Resolve degraded observations. Voice also needs `/health/voice` to return 200 with `voice_enabled` and `configured` true. A browser loading page does not count. Configuration alone leaves `verified` false. Model listings cannot establish inference or delivery.
5. [Render Free](https://render.com/docs/free) can sleep after 15 idle minutes, lose local files and take about a minute to start. This exceeds the [Twilio call webhook timeout](https://www.twilio.com/docs/usage/webhooks/webhooks-connection-overrides) of 15 seconds. A first call can fail. Wait for readiness before a demonstration. Avoid automated keep-alive traffic. Free storage is suitable only for disposable tests. Durable use needs persistent storage and tested backups.

## Twilio Voice

Supply `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, a voice-capable `TWILIO_PHONE_NUMBER` in E.164 format, `VOICE_ENABLED=1` and OpenAI access to `LIVE_MODEL`. Confirm the account, number and regional permissions in Twilio. Only set `PUBLISH_VOICE=1` when that service number is approved for the public call link. Redeploy after changing settings. Opening a telephone handler never proves a connection.

Replace `<host>` below with the verified backend host. Configure the first two rows in Twilio's number settings. The application supplies the remaining two in [TwiML](https://www.twilio.com/docs/voice/twiml/stream).

| Purpose | Method | Destination |
|---|---|---|
| Incoming call | POST | `https://<host>/voice/incoming` |
| Call status | POST | `https://<host>/voice/status` |
| Stream lifecycle | POST | `https://<host>/voice/stream-status` |
| Bidirectional audio | WSS | `wss://<host>/voice/stream` |

The Twilio SDK [validates signatures](https://www.twilio.com/docs/usage/webhooks/webhooks-security) using the configured origin for both POST and WebSocket upgrade requests. With consent enabled, the first POST returns a [DTMF disclosure](https://www.twilio.com/docs/voice/twiml/gather). A signed callback carrying the matching notice version and digit 1 allows case creation. No input or rejection ends the call. The stream uses a single-use token bound to the call and checks the case and account. The app saves a transcript and discards audio.

[Twilio Media Streams](https://www.twilio.com/docs/voice/media-streams/websocket-messages) and the [OpenAI GPT-Live WebSocket](https://developers.openai.com/api/docs/guides/voice-websockets) use mono 8 kHz G.711 mu-law in base64. The relay passes audio through without transcoding. It sends `session.start` to `wss://api.openai.com/v1/live/sessions` with the configured model, neutral instructions, Marin voice and explicit `store=false` for session recordings. It waits for `session.started` before sending caller audio, rejects conflicting formats and suppresses malformed output. [GPT-Live-1](https://developers.openai.com/api/docs/models/gpt-live-1) remains the configured default. OpenAI lists shutdown on June 1, 2027. Verify a successor with the same protocol and account before migration.

The bridge groups [transcript fragments](https://developers.openai.com/api/docs/guides/live-conversations) by speaker, passes final lines to the orchestrator and updates session instructions on committed mode changes. Caller transcript fragments can clear queued Twilio playback. Optional local voice activity detection is off by default. Clearing does not erase the model's history. Eligible pauses can receive one check-in after 25 seconds. After 60 seconds without observed caller activity the bridge ends the call. Noise and delayed transcription can affect timing. The bridge drains late transcript fragments during bounded shutdown. It never reconnects by replaying audio. Startup closes interrupted cases in surviving storage. A repeated terminal callback may appear in event history, while closure and report scheduling remain idempotent. A callback arriving before any case exists relies on a bounded in-memory cache that clears on restart.

## Telegram private text

Set `TELEGRAM_BOT_TOKEN` and an independent `TELEGRAM_WEBHOOK_SECRET` in the server and registration environment. For `PUBLIC_TELEGRAM_USERNAME`, blank hides the public link, `auto` requests the current bot identity at startup and an explicit username without `@` must match [getMe](https://core.telegram.org/bots/api#getme) before publication. Leave the link hidden until the bot is approved. Restart after changing these settings. Keep the webhook secret stable across deployments because it also derives opaque conversation identifiers. Rotation changes future conversation and consent references.

The backend receives `POST https://<host>/telegram/webhook`. Registration is manual. From the repository root with the intended live settings, first run this **read-only** [getWebhookInfo](https://core.telegram.org/bots/api#getwebhookinfo) check. It compares the destination without printing the previous URL, secret or provider error text.

```sh
.venv/bin/python scripts/set_telegram_webhook.py
```

After authorization, for an unset destination run the following command once.

```sh
.venv/bin/python scripts/set_telegram_webhook.py --apply
```

An existing webhook, even on the same URL, blocks changes by default. If replacement or secret rotation is explicitly approved and rollback details are available, use `--apply --replace-existing`. The script checks backend readiness and Telegram configuration before [setWebhook](https://core.telegram.org/bots/api#setwebhook), preserves pending updates, requests only message updates with one HTTPS connection, then checks the destination and settings again. If registration is uncertain, inspect before retrying. Confirm the secret on the backend matches the registration secret. Telegram sends it in `X-Telegram-Bot-Api-Secret-Token` and does not return it during inspection.

- Only private text reaches the orchestrator. Groups, bots and edits are ignored. Attachments receive a rate-limited text-only notice. No media is downloaded.
- Send `/start` for a fresh check, `/help` for instructions or `/privacy` for handling information. With consent enabled, use `/agree` after receiving the notice and send the text again. `/reset` ends the current case. `/stop` ends it silently and withdraws consent. Earlier records remain subject to retention.
- SQLite update receipts protect against duplicate processing while storage survives. An accepted send gives no read receipt. Rate limits pause sending, and uncertain replies are never automatically resent.

## Verification

Run the following offline with a clean process environment and installed development dependencies. Tests use local WebSocket servers, mock HTTP transports, scripted models and temporary SQLite storage.

```sh
export PYTHON_DOTENV_DISABLED=1
.venv/bin/python -m pytest -q tests/test_d_bridge.py tests/test_d_webhook.py tests/test_call_pipeline.py \
  tests/test_v3_voice_*.py tests/test_voice_session_protocol.py tests/test_b_telegram.py \
  tests/test_telegram_lifecycle.py tests/test_telegram_registration.py tests/test_channel_reliability.py \
  tests/test_phase5_integrated.py
.venv/bin/python scripts/sim_calls.py --sessions 1 5 10 25
```

The simulator checks isolation, interruptions, closure, report generation and cleanup. It cannot establish telephone capacity. No provider delivery is verified by these tests. A real test requires separate approval for the call, messaging and any provider costs. Confirm one investigation per session, the correct transcript, suppression after stop and eventual `report_state.status=available` at authenticated `GET /api/v1/cases/{case_id}`. Recheck Telegram routing, pending count and error status. Stop on duplicate replies, failed consent or uncertain delivery. Restore the previous routing if necessary. Record only redacted outcomes.
