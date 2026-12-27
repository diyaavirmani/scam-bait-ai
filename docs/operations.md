# Operations and recovery

[Setup and modes](configuration.md) · [HTTP API](api.md) · [Architecture](architecture.md)

## Deploy one service

Follow the [Render guide](DEPLOY_RENDER.md) for the live profile and [channel setup](CHANNEL_SETUP.md) for manual routing. For a disposable offline service, the previous [offline blueprint](../deploy/render.offline.yaml) stays separate and must have no provider or channel credentials. Confirm `offline_demo: true` and the in-memory database before using that profile.

## Provider-backed HTTPS and voice streams

Use a separate authorised host with persistent, access-controlled storage. Set the [live configuration](configuration.md), including a persistent SQLite path and the report directory. Use a single worker, expose only the HTTPS proxy, and trust forwarded headers only from that proxy. Keep external request bodies, authorization headers and signed query strings out of logs.

The proxy must forward POST bodies, original paths and query strings unchanged, and support the WebSocket upgrade to `/voice/stream` over WSS. Keep upgraded connections alive throughout the call and disable buffering on the operator event stream. Use a host that can sustain long calls without suspending. Allow outbound HTTPS to the configured AI and messaging providers and outbound WSS to the voice provider. Verify database writes, reconnects and backups before admitting live traffic.

Configure all [channel callbacks](CHANNEL_SETUP.md) on the **backend origin**, even when the website has another domain. Disable any automatic retries or redirects that rewrite webhook paths. Confirm liveness and readiness return 200, both configured channels appear in `/health`, and `/health/voice` returns 200. Inspect provider states for recent real observations. Configuration checks can leave `verified` false. Require separate consented end-to-end tests before advertising a live channel.

## Health and troubleshooting

Use the [operator checklist](release-14-4.md) to distinguish configuration, registration and delivery. Public checks never initiate inference or a Telegram lookup. The signed-in System page can inspect bot identity and [webhook status](https://core.telegram.org/bots/api#getwebhookinfo) with a shared six-second deadline. Results, including failures, are cached for the freshness window (at least 60 seconds). Check for a destination mismatch, rejected message updates, recent delivery errors or an increasing queue before changing anything. Registration cannot prove a message was delivered.

Channel observations belong to this worker and reset on restart. A verified call requires the same signed inbound call, consent, recognised speech, response and completion callback. A verified Telegram exchange requires authenticated text processing and an accepted, non-degraded response. Neither proves the recipient listened or read. `degraded` indicates a failure, `stale` means the observation expired and `awaiting_first_event` means no conclusive exchange yet. Publication is independent. The System page also distinguishes catalogue lookup from role-specific inference, validation failures and timeouts. A successful moderation request cannot restore a failed Decisions check.

| GET route | Meaning |
|---|---|
| `/health/live` | The process can respond. It touches no dependency. |
| `/health/ready` | Offline readiness needs valid isolated settings and a working database. Provider-backed readiness also requires a successful startup model check and no recent primary outage. Live readiness also checks recent OpenAI and Decisions failures. |
| `/health` | Database, passive provider observations, channel configuration and pending work. Offline responses should show `offline_demo: true`, `provider: simulated`, both providers `not_configured` and channels disabled. |
| `/health/voice` | Configuration check only. An offline demo should return 503. A 200 response alone cannot establish that a call connected. |
| `/health/diagnostics` | Operator-only channel stages, timestamps, publication, practice, provider operations and usage. A live Telegram connection permits cached read-only registration checks here. |

The health routes make no model requests. A provider can show `not_checked` or `stale` until a recent observation exists. For live channels, compare accepted or returned messages with actual delivery callbacks or playback evidence. Preserve an unknown outcome after an interrupted send. Avoid automatic resubmission.

* **Readiness fails.** Check the startup error for setting names, the storage location and available space. In an offline demo remove inherited credentials and file-backed database paths. Keep the live checks enabled on provider-backed services.
* **Operator requests fail.** Check dashboard credentials, HTTPS forwarding and origin checks. A stale report requires a refresh and possibly a retry. The public homepage needs no operator session.
* **Unexpected access or external traffic.** Take the affected service out of rotation and retain redacted diagnostics. Inspect its mode, secrets and routing before restoring access. Keep request bodies, authorization headers, cookies and signed callback query strings out of logs and tickets.

## Rollback

Record the last working revision and configuration before deployment. If the new release fails readiness or the website checks, stop routing traffic to it. Redeploy the known working revision with its matching settings and dashboard assets. Repeat the readiness, access-control and guided-case checks before reopening traffic. The offline demo starts empty after rollback.

For persistent services, drain traffic and stop the worker before a change that may migrate SQLite. Keep a verified pre-change backup. Restore the matching data and files if the earlier application cannot read the new schema. Reconcile writes made after the backup separately. Never replay ambiguous channel submissions as part of a rollback.

## Persistent storage and backups

Follow the [storage runbook](storage.md) for backup, integrity checks, restoring the database and files together, and handling missing reports. Take a fresh backup before changing the service or storage paths. Free instances provide no durable local storage.

## Retention and privacy

Use the [purge procedure](storage.md#retention) with a dry run first. Restrict operator access, external logs and downloaded exports independently. Do not use real investigations on disposable services.
