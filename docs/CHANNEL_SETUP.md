# Voice and Telegram setup

The single Render web service serves the site, protected dashboard, Twilio Voice and Telegram private text. Both channels send observations into the existing investigation orchestrator and its closure and reporting policy. The public communication options are voice and Telegram only.

## Before changing provider routing

1. Confirm permission to change each destination. Record existing provider routing and rollback settings privately. Use only consenting test participants and fictional scenarios. Leave recording and training reuse disabled.
2. Deploy the approved revision of main with one worker. Use `APP_MODE=live`, `OFFLINE_DEMO=0`, `DEMO_MODE=0`, distinct `DASHBOARD_TOKEN` and `API_KEY`, provider credentials, and file-backed SQLite. See [configuration](configuration.md) and [operations](operations.md). Enable `CONSENT_REQUIRED=1`, set a version and review the linked privacy notice before opening traffic.
3. Use the backend HTTPS origin for every webhook, even if the public website moves. Supply `PUBLIC_BASE_URL` for a custom domain. Otherwise the Render process can use its trusted `RENDER_EXTERNAL_URL`. Local registration requires the same verified origin. Preserve paths, query strings, POST form data and signature headers without redirects.
4. Check the deployed host immediately before testing. Expect HTTP 200 and JSON from `/health/live`, `/health/ready` and `/health`. Require `ready`, database connectivity, live mode, dashboard authentication, no missing settings and both intended channels enabled in `channels`. A new worker reports `awaiting_first_event` in `channel_status`. Resolve degraded observations. Voice also needs `/health/voice` to return 200 with `voice_enabled` and `configured` true. A browser loading page does not count. Configuration alone leaves `verified` false. Model listings cannot establish inference or delivery.
5. [Render Free](https://render.com/docs/free) can sleep after 15 idle minutes, lose local files and take about a minute to start. This exceeds the [Voice trial](https://www.twilio.com/docs/usage/trials/try-out-voice) fetch limit of five seconds. A first call can fail. Wait for readiness before a demonstration. Avoid automated keep-alive traffic. Free storage is suitable only for disposable tests. Durable use needs persistent storage and tested backups.

## Twilio Voice

Supply `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, one voice-capable `TWILIO_PHONE_NUMBER` in E.164 format and `VOICE_ENABLED=1`. Set `VOICE_TRANSPORT=gather` for speech turns or `stream` for Media Streams. The live template and Render blueprint select Gather. An omitted setting preserves streaming on existing installations. Drain calls before changing modes and restarting. Leave `PUBLISH_VOICE=0` until the service number is authorized for publication.

### Trial eligibility and routing

1. In Twilio Console open **Communications > Voice > Overview > Try out Voice > Inbound**. Select the verified caller under **From**, then the **Custom** scenario. Confirm that the service number displayed for this participant matches `TWILIO_PHONE_NUMBER`. The [Voice trial guide](https://www.twilio.com/docs/usage/trials/try-out-voice) requires verified numbers, limits verification to five numbers per account and restricts calling to the sign-up country. Check the remaining minutes and trial expiry. [Current trial numbers](https://www.twilio.com/docs/usage/trials) are shared and can vary by participant. An empty IncomingPhoneNumbers list alone cannot establish whether the trial panel offers a number.
2. Replace `<host>` with the deployed backend host. Confirm the trial offers an external HTTPS webhook for this inbound scenario. Where exposed, configure the first two entries below as POST and save. For an owned voice number use its voice configuration and [call completion callback](https://www.twilio.com/docs/voice/twiml#ending-the-call-callback-requests). The remaining URLs come from the app.
3. If only templates or static TwiML are offered, inbound dynamic routing is blocked. If the completion callback cannot be configured, prompt closure on remote hang-up remains unverified. Check with Twilio before relying on either. Never route around a trial restriction.

| Purpose | Method | Destination |
|---|---|---|
| Incoming call | POST | `https://<host>/voice/incoming` |
| Call status | POST | `https://<host>/voice/status` |
| Keypad consent | POST | `https://<host>/voice/incoming?consent=<version>` |
| Gather speech | POST | `https://<host>/voice/gather?turn=<index>` |
| Stream lifecycle only | POST | `https://<host>/voice/stream-status` |
| Stream audio only | WSS | `wss://<host>/voice/stream` |

The [Twilio SDK signature check](https://www.twilio.com/docs/usage/webhooks/webhooks-security) uses the account auth token, exact public URL including the encoded query, and full form. Retain `X-Twilio-Signature` and use the default account-token signing configuration. Trial documentation describes URL rewriting for Redirect and callback proxying for Transcription. It permits Gather actions without guaranteeing how this account delivers or signs them. Gather here uses no Redirect. On a 403 check the origin, query preservation, signing configuration, account and destination. If a proxy breaks verification, stop testing and resolve the mismatch with Twilio. Keep signature validation enabled.

### Gather demonstration

* [Trial limits](https://www.twilio.com/docs/usage/trials/try-out-voice) include 10 chained actions or redirects, five seconds per TwiML fetch, 64 KB per response, ten minutes per call, five concurrent calls and 75 minutes in total. Stream, ConversationRelay, Record and ordinary [Dial](https://www.twilio.com/docs/voice/twiml/dial) to a number are blocked. No forwarding, recording or outbound leg is requested.
* The [Gather adapter](../app/voice/gather.py) uses at most eight actions including one consent action, up to six caller statements and one retry for silence or uncertain recognition. Clarification consumes a normal turn. A smaller `MAX_TURNS`, termination, recognition trouble or timeout can shorten the call. The 3.6-second processing budget leaves time for network and response handling. A deadline failure stops the conversation. Live latency remains unmeasured. A ten-minute local timer marks a still-open session as failed with `voice_status_missing` if no terminal action or callback arrives. It cannot determine call duration or confirm hang-up.
* Twilio handles [speech recognition](https://www.twilio.com/docs/voice/twiml/gather#speechmodel) in Indian English (`en-IN`) or Hindi (`hi-IN`) and [speech synthesis](https://www.twilio.com/docs/voice/twiml/say) with the [bilingual Polly.Aditi voice](https://www.twilio.com/docs/voice/twiml/say/text-speech). The selected recognition locale stays fixed. The shared text pipeline can interpret mixed language. Actual accuracy, language switching and spoken Hinglish need telephone tests. The generic `experimental_conversations` model is generally available and lists both locales. `speechTimeout=2` ends an utterance after a pause and `timeout=5` allows initial silence. Recognition confidence can be absent. A malformed score or a score below 0.5 shares the silence retry. A recognized stop still takes precedence. Confidence never measures fraud.
* For an authorized fictional exercise, privately set `VOICE_DEMO_CALLER` to one consenting participant's verified E.164 number, distinct from the service number. Leave blank otherwise. Limit access to the controlled session. Caller ID alone cannot authenticate a person. Remove this value and restart after practice. Use invented data only.

**After explicit approval for the call and model costs**

1. Warm the service manually and check all four health endpoints above. Confirm `transport=gather` in `/health/voice`. Open the authenticated dashboard. Call from the selected verified phone. Expect an AI and saved-transcript disclosure. The application does not store audio. Hang up to decline. Press 1 for English or 3 for Hindi. Only the configured practice caller gets the separate opt-in, 2 for English or 4 for Hindi. Participation never grants training permission.
2. Expect a greeting asking the reason for calling or an invitation to start the fictional scenario. Leave out private details and credentials. Verify in the provider logs that consent and the first numbered speech action both reach the backend with valid signatures. Check each XML response arrives within the fetch limit. A built-in speech example or successful initial POST alone cannot establish this.
3. Check one case, caller transcript, source-linked evidence and responses in the dashboard. Practice cases are synthetic. The fictional persona requires both practice consent and a supported suspicious decision. Ordinary callers retain the disclosed assistant. Help requests get protective guidance. Legitimate calls end without a transfer. Returning TwiML cannot prove playback.
4. Say stop or hang up. Confirm [Hangup](https://www.twilio.com/docs/voice/twiml/hangup) where applicable, a successful signed terminal callback, no further prompts and one eligible report. Check duration only when supplied by Twilio. See [verification](#verification) below. On missing callbacks check routing and the trial logs. For slow responses check cold starts and provider health. Keep logs, transcripts and numbers private.

### What the local checks cover

The signed Gather fixtures exercise recognition results supplied as text, including low or absent confidence, withdrawal, duplicate actions, provider timeouts and disconnects. The six-statement practice test checks the stored transcript, caller-linked observations, operator authorization, one report, its JSON, the CSV and PDF and the evidence manifest. Provider responses are fixtures. These tests cannot establish what a telephone caller will hear or whether the trial will route requests.

The Calls view labels speech turns and fictional practice. Practice records stay available for review. Live dashboard totals and charts and default monthly analytics exclude synthetic cases. A report snapshots the observations available when written. A later signed duration appears in the current case and export package without rewriting that report. A trial limit, missing status or timeout does not establish that an investigation succeeded.

### Restoring Media Streams

Only with Media Streams permission and OpenAI realtime access, remove `VOICE_DEMO_CALLER`, select `VOICE_TRANSPORT=stream`, confirm `LIVE_MODEL` and restart. Verify `/health/voice` reports `stream`. Keep the same incoming and status URLs. With consent enabled, digit 1 permits case creation. [Connect and Stream](https://www.twilio.com/docs/voice/twiml/stream) uses a single-use token bound to the call and checks the case, account and signed WebSocket upgrade. The app saves a transcript and discards audio.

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

### Private Telegram practice

Set `TELEGRAM_DEMO_USER_IDS` in the server environment only. Supply the consenting testers' positive Telegram sender IDs separated by commas. The signed-in operator should check registration on System. The application requires a secret-validated private update where the sender ID matches that chat's ID. A username cannot grant access.

1. Use `/stop` to close any active case, then send `/practice`. Read the disclosure. Use fictional details only.
2. Confirm with `/agree`. The next text starts a fresh synthetic investigation. The ordinary detector decides whether there is enough evidence to engage. A help request still takes precedence.
3. Send `/stop` to withdraw consent and finish immediately. Verify the practice marker, source messages and report in Live Chats and Cases. Check the CSV. A new exercise requires another disclosure and agreement. Use `/reset` for standard participation.
4. If a tester leaves without stopping, the five-minute sweep closes an idle practice case at the shorter of the goodbye and inactivity thresholds (normally one hour). Standard inactivity stays at 24 hours by default. Close exercises before removing the allowlist and restarting.

## Verification

Run the following offline with a clean process environment and installed development dependencies. Tests use local WebSocket servers, mock HTTP transports, scripted models and temporary SQLite storage.

```sh
export PYTHON_DOTENV_DISABLED=1
.venv/bin/python -m pytest -q tests/test_d_bridge.py tests/test_d_webhook.py tests/test_call_pipeline.py \
  tests/test_v3_voice_*.py tests/test_gather*.py tests/test_voice_session_protocol.py tests/test_b_telegram.py \
  tests/test_telegram_lifecycle.py tests/test_telegram_registration.py tests/test_channel_reliability.py \
  tests/test_phase5_integrated.py
.venv/bin/python scripts/sim_calls.py --sessions 1 5 10 25
```

The simulator checks isolation, interruptions, closure, report generation and cleanup. It cannot establish telephone capacity. No provider delivery is verified by these tests. A real test requires separate approval for the call, messaging and any provider costs. Confirm one investigation per session, the correct transcript, suppression after stop and eventual `report_state.status=available` at authenticated `GET /api/v1/cases/{case_id}`. Recheck Telegram routing, pending count and error status. Stop on duplicate replies, failed consent or uncertain delivery. Restore the previous routing if necessary. Record only redacted outcomes.

### Follow an authorised practice exercise

Open **Try it**. The practice console opens on Call. Switch to Messages in the sidebar to use Telegram. The pages use the published service destinations. Browser voice and the Telegram demo accept visitors after consent. Never enter real financial or personal details.

* **/try/call** - Over HTTPS, use a browser with speech recognition and synthesis. Consent, start the exercise, tap Speak one line before each turn, then End call. The speech provider may process audio remotely. Only text goes to the server. Browser sessions close after ten minutes or up to eight turns. Anonymous starts and turns have per-client and global limits.
* **Twilio phone** - Use a verified trial caller matching VOICE_DEMO_CALLER with VOICE_TRANSPORT=gather. Keep PUBLISH_VOICE=0 for shared trial numbers; follow the private Twilio trial console instructions and pair the viewer code via the Twilio phone option. Carrier and country restrictions may apply. Publish only a dedicated project-owned voice number when appropriate. Listen to the disclosure and consent with 2 or 4. Enter the spoken viewer code on the page. Hang up after the exercise. Configure signed POST callbacks to /voice/incoming and /voice/status. Speech turns use the returned Gather action.
* **/try/telegram** - Enable CONSENT_REQUIRED with a versioned notice. Use Start or send /demo in private chat (no allowlist required), read the notice, /agree if consenting, then one fictional line and /track. Type the private code into the page. Finish with /stop. Use the existing secret-protected /telegram/webhook registration.

One-time codes last three minutes. Viewer access is scoped to one synthetic case and expires after 30 minutes or a worker restart. Use the existing single worker. Collected retains this tab’s paired investigations across all supported practice channels until each original viewer grant expires. The CSV is built in the browser. PDF generation uses only the same masked case view and is available after closure. The view polls for committed turns and follows report updates for a minute after closure. It cannot display other investigations. Check /health/diagnostics as an operator for registration and practice availability. A configured channel awaiting its first event still needs a real authorised exercise to verify delivery.
