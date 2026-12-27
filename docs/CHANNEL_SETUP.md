# Channel setup and verification

Start with the offline checks. Telegram, Twilio SMS and Twilio Voice can be enabled independently. **Live verification is pending owner approval.** Configuration and fixture results cannot establish real delivery.

## Local checks without provider traffic

Run from the repository root in a clean shell without credentials. Use Python 3.12 with `requirements.txt` installed in `.venv`.

```sh
export PYTHON_DOTENV_DISABLED=1
.venv/bin/python -m pytest -q -s tests/test_phase5_integrated.py
.venv/bin/python -m pytest -q tests/test_phase5_sms.py tests/test_phase5_reports.py \
  tests/test_phase5_network.py tests/test_b_telegram.py tests/test_telegram_lifecycle.py \
  tests/test_v3_voice_channels.py tests/test_v3_ops_health.py tests/test_channel_reliability.py
.venv/bin/python scripts/sim_calls.py --sessions 1 5
.venv/bin/python scripts/fake_events.py --db "$(mktemp -d)/demo.db" --port 8011
```

- The integrated test uses in-process requests, fake clients and scripted models. Expect two cases per channel, six version 1 reports, isolated histories and no duplicate sends or reports after restart. The report tests inspect `out/reports/<case_id>/report_v1.json` inside a temporary directory and compare the export with later delivery callbacks.
- Check the loopback voice simulator for `ok`, handled interruptions and zero orphan tasks.
- The last command serves a dashboard preview at [local chats](http://127.0.0.1:8011/chats). It replaces the specified database, so use a fresh path. Keep this unauthenticated preview on loopback. It skips normal startup and webhooks.

## Owner configuration

Keep secrets out of version control. Use a test database and one worker. Set `PUBLIC_BASE_URL` to the backend's public HTTPS origin even when the website uses another host, for example `https://verify.example.org`. Append the paths below without redirects. Preserve query strings, signed form fields and signature headers through the proxy.

| Scope | Required for operation | Optional or conditional |
|---|---|---|
| Normal app startup | `OPENAI_API_KEY`, `CEREBRAS_API_KEY` | `DB_PATH`, `MAX_TURNS`, `RETENTION_DAYS` of at least 1 in live mode |
| Live channels | `APP_MODE=live`, distinct `DASHBOARD_TOKEN` and `API_KEY`, `PUBLIC_BASE_URL` | `CONSENT_REQUIRED=1` requires `CONSENT_NOTICE_VERSION`. Set `CONSENT_NOTICE_URL` for text notices. |
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` | Leave both unset to disable. |
| SMS | `TWILIO_SMS_ENABLED=1`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and either `TWILIO_SMS_NUMBER` in E.164 format or `TWILIO_MESSAGING_SERVICE_SID` | Service SID takes precedence. `TWILIO_PHONE_NUMBER` is the fallback number. `SMS_MAX_SEGMENTS` defaults to 3. |
| Voice | `VOICE_ENABLED=1`, `TWILIO_AUTH_TOKEN`, a voice-capable number and access to the configured live model | Set `TWILIO_ACCOUNT_SID` and `TWILIO_PHONE_NUMBER` to enforce matching account and destination. `LIVE_MODEL` and `CALL_BATCH_SECONDS` have defaults. |

Set `VOICE_ENABLED=0` explicitly for text-only operation because Twilio settings can auto-enable voice. Leave `TWILIO_SMS_ENABLED=0` for voice alone. `synthetic_demo` blocks all three ingress channels. `local_dev` can contact Telegram and voice providers. SMS submission requires live mode.

### Check the normal server before routing traffic

The provider-backed server checks Cerebras during startup, including in synthetic mode. The [offline demo](configuration.md#run-the-offline-playground) skips this check. Set `OFFLINE_DEMO=0` on the separate provider-backed service. After approval, use a fresh shell with the intended settings.

```sh
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

From another terminal, check [liveness](http://127.0.0.1:8000/health/live), [readiness](http://127.0.0.1:8000/health/ready) and [channel status](http://127.0.0.1:8000/health). Require readiness HTTP 200 and inspect `channel_status` for each intended channel. Resolve `not_configured` or `degraded` before proceeding. `verified` stays false. [Voice readiness](http://127.0.0.1:8000/health/voice) checks configuration only. Check `voice_enabled` separately. Use dashboard authentication for `/health/diagnostics` and case details.

## Connect one channel at a time

All URLs use the **backend** host. Replace the example host only after confirming the deployment has HTTPS, a durable database, long-lived WebSockets, provider access and a single running worker. Match the configured URL exactly for [signature validation](https://www.twilio.com/docs/usage/webhooks/webhooks-security).

| Integration | Method | Backend URL | Configuration |
|---|---|---|---|
| [Twilio Voice](https://www.twilio.com/docs/voice) | POST | `https://verify.example.org/voice/incoming` | Incoming call webhook |
| Call lifecycle | POST | `https://verify.example.org/voice/status` | Call status callback |
| Stream lifecycle | POST | `https://verify.example.org/voice/stream-status` | Generated in [TwiML](https://www.twilio.com/docs/voice/twiml) |
| Bidirectional audio | WSS | `wss://verify.example.org/voice/stream` | Generated per call, single-use token in stream parameters |
| [Twilio Messaging](https://www.twilio.com/docs/messaging) | POST | `https://verify.example.org/sms/incoming` | Incoming [message webhook](https://www.twilio.com/docs/messaging/guides/webhook-request) |
| [Delivery status](https://www.twilio.com/docs/messaging/guides/track-outbound-message-status) | POST | `https://verify.example.org/sms/status?ref=<receipt>` | Generated per submission |
| [Telegram Bot API](https://core.telegram.org/bots/api) | POST | `https://verify.example.org/telegram/webhook` | Manual registration only |

These are implemented routes tested with local fixtures. No public destination, provider configuration, audio quality, real call or live message delivery has been verified.

**Telegram.** Create a test bot through [BotFather](https://core.telegram.org/bots/tutorial#obtain-your-bot-token). Review the existing destination with [getWebhookInfo](https://core.telegram.org/bots/api#getwebhookinfo). Registration is manual. Startup ignores `TELEGRAM_AUTO_WEBHOOK`. With permission to change the bot, run `.venv/bin/python scripts/set_telegram_webhook.py` once. It sets [the webhook](https://core.telegram.org/bots/api#setwebhook) to `POST /telegram/webhook`, keeps pending updates and requests message updates only. The separate webhook secret must match `X-Telegram-Bot-Api-Secret-Token`.

Only private user text enters the investigation. Groups, bots and edited messages are ignored. Update IDs prevent duplicate processing. A provider rate limit pauses sending and uncertain sends are never retried automatically. Attachments receive a rate-limited text-only notice. Use `/start` or `/reset` to close the old case and start fresh on the next text, `/help` for instructions, `/privacy` for data handling even before consent and `/stop` to close silently and withdraw consent. When prompted, send `/agree` before the text. Telegram acceptance supplies no delivery or read receipt.

**Twilio SMS.** Configure the [number webhook](https://www.twilio.com/docs/usage/webhooks/messaging-webhooks) or [Messaging Service](https://www.twilio.com/docs/messaging/services) to send form data to `POST /sms/incoming`. Match the account and number or service SID. The app returns empty TwiML, processes the message asynchronously and supplies `POST /sms/status?ref=<receipt>` per outbound message. Preserve the generated reference. A queued message needs a delivery callback to count as delivered.

Only text up to 1,600 characters is processed. Media is never downloaded. Media-only messages receive empty TwiML. When text accompanies media only the text is processed. Guidance can exceed the normal segment cap. [Advanced Opt-Out](https://www.twilio.com/docs/messaging/tutorials/advanced-opt-out) takes precedence. `STOP` blocks replies and closes the case, `START` clears the block without reopening it, and `HELP` bypasses investigation. The app sends no keyword confirmation of its own. When consent is required, reply `AGREE` after the notice and resend the text.

Duplicate MessageSids are acknowledged without reprocessing. Fixed-number conversation keys remain unchanged. For a service pool each sender and receiving number has a separate history. Consent and opt-out still apply across that sender's service. Drain pending messages before upgrading. Legacy pooled text awaiting processing lacks a confirmed recipient number and is discarded on recovery. Earlier pooled cases remain available for review and expire under the ordinary inactivity policy. Outbound number selection remains with the Messaging Service.

**Twilio Voice.** Configure the number for `POST /voice/incoming` and call status for `POST /voice/status`. The returned [Stream instructions](https://www.twilio.com/docs/voice/twiml/stream) set `POST /voice/stream-status` and `wss://verify.example.org/voice/stream` using your host. Allow WebSocket upgrades. Keep [Twilio signature validation](https://www.twilio.com/docs/usage/webhooks/webhooks-security) on both channels. When consent is required, only a 1 keypress on the [DTMF prompt](https://www.twilio.com/docs/voice/twiml/gather) allows case creation and streaming. No input falls through to hang-up. Check final transcript turns, playback events and closure on hang-up. The app stores a transcript and no audio recording. Caller speech resets the inactivity timer. After 25 seconds without detected speech an eligible conversation can receive one check-in. After 60 seconds of silence the bridge shuts down. Delayed transcription or background noise can affect these times. The assistant is instructed to avoid reading web addresses aloud. Actual speech needs a controlled call test.

Signed terminal callbacks cannot reopen a closed case. A terminal callback arriving before any case exists is remembered only in the bounded in-memory call cache, which clears on restart.

## Owner checklist for a live smoke test

- [ ] Confirm test accounts, consenting destinations, sender capabilities, geographic and trial restrictions, registration, costs and the rollback destination for each webhook. Use fictional content and no private codes.
- [ ] Default to zero live requests. Proposed limits after approval are one substantive message per enabled text channel plus consent and stop commands, and one inbound call of at most 30 seconds. These are manual limits. Allow separately for model calls, typing actions, notices, callbacks and billable SMS segments.
- [ ] Match provider records with one case per session, the returned or accepted reply, available delivery evidence, completion reason and `report_state.status` at authenticated `GET /api/v1/cases/{case_id}`. Expect `available` after report generation. Record only redacted outcomes and timings.
- [ ] Stop on unexpected traffic, duplicate replies, failed consent or uncertain delivery. Reconcile the provider record before any new attempt. Restore earlier routing and disable unused channels after the test.
