# Operations and recovery

[Setup and modes](configuration.md) · [HTTP API](api.md) · [Architecture](architecture.md)

## Release the synthetic demo

The [Render blueprint](../render.yaml) describes one free Python web service with one Uvicorn worker, automatic deployment off and no persistent disk. Use a separate service for each environment. Process-local locks, event subscribers and call state require a single worker. More workers would also split the in-memory database across visitors.

1. Test the intended revision locally with Python 3.12. Check that the committed `app/web/dist/index.html` and its hashed assets are present. The blueprint installs `requirements.txt` and serves those assets directly.
2. Review the blueprint and the selected revision before a manual deployment. Confirm `APP_MODE=synthetic_demo`, `OFFLINE_DEMO=1`, `DB_PATH=:memory:` and `PYTHON_DOTENV_DISABLED=1`. Leave provider keys, transport credentials, external channel routes and persistent volumes out of the demo.
3. Use the blueprint's `$PORT` binding and `/health/ready` probe. Its forwarded-header trust assumes the host's HTTPS proxy is the only ingress. Use the [loopback command](configuration.md#run-the-offline-site) for local work.
4. Check the four health resources below, load the home page and verify that it shows unavailable channels. An anonymous browser should not be able to read operator pages, the internal test tool or any case API.

```sh
PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m pytest -q \
  tests/test_offline_demo.py tests/test_phase6_playground.py \
  tests/test_v3_ops_config.py tests/test_v3_ops_health.py tests/test_storage_ops.py
```

A blueprint describes configuration only. Cold starts and restarts discard temporary sessions. This blueprint cannot serve real callers.

## Provider-backed HTTPS and voice streams

Use a separate authorised host with persistent, access-controlled storage. Set the [live configuration](configuration.md), including a persistent SQLite path and the report directory. Use a single worker, expose only the HTTPS proxy, and trust forwarded headers only from that proxy. Keep external request bodies, authorization headers and signed query strings out of logs.

The proxy must forward POST bodies, original paths and query strings unchanged, and support the WebSocket upgrade to `/voice/stream` over WSS. Keep upgraded connections alive throughout the call and disable buffering on the operator event stream. Use a host that can sustain long calls without suspending. Allow outbound HTTPS to the configured AI and messaging providers and outbound WSS to the voice provider. Verify database writes, reconnects and backups before admitting live traffic.

Configure all [channel callbacks](CHANNEL_SETUP.md) on the **backend origin**, even when the website has another domain. Disable any automatic retries or redirects that rewrite webhook paths. Confirm liveness and readiness return 200, the three configured channels appear in `/health`, and `/health/voice` returns 200. Inspect provider states for recent real observations. Configuration checks can leave `verified` false. Require separate consented end-to-end tests before advertising a live channel.

## Health and troubleshooting

| GET route | Meaning |
|---|---|
| `/health/live` | The process can respond. It touches no dependency. |
| `/health/ready` | Offline readiness needs valid isolated settings and a working database. Provider-backed readiness also requires a successful startup model check and no recent primary outage. |
| `/health` | Database, passive provider observations, channel configuration and pending work. Offline responses should show `offline_demo: true`, `provider: simulated`, both providers `not_configured` and channels disabled. |
| `/health/voice` | Configuration check only. An offline demo should return 503. A 200 response alone cannot establish that a call connected. |
| `/health/diagnostics` | Operator-only details including usage, rate limits, data protection and subscriber counts. |

The health routes make no model requests. A provider can show `not_checked` or `stale` until a recent observation exists. For live channels, compare accepted or returned messages with actual delivery callbacks or playback evidence. Preserve an unknown outcome after an interrupted send. Avoid automatic resubmission.

* **Readiness fails.** Check the startup error for setting names, the storage location and available space. In an offline demo remove inherited credentials and file-backed database paths. Keep the live checks enabled on provider-backed services.
* **Operator requests fail.** Check dashboard credentials, HTTPS forwarding and origin checks. A stale report requires a refresh and possibly a retry. The public homepage needs no operator session.
* **Unexpected access or external traffic.** Take the affected service out of rotation and retain redacted diagnostics. Inspect its mode, secrets and routing before restoring access. Keep request bodies, authorization headers, cookies and signed callback query strings out of logs and tickets.

## Rollback

Record the last working revision and configuration before deployment. If the new release fails readiness or the website checks, stop routing traffic to it. Redeploy the known working revision with its matching settings and dashboard assets. Repeat the readiness, access-control and guided-case checks before reopening traffic. The offline demo starts empty after rollback.

For persistent services, drain traffic and stop the worker before a change that may migrate SQLite. Keep a verified pre-change backup. Restore the matching data and files if the earlier application cannot read the new schema. Reconcile writes made after the backup separately. Never replay ambiguous channel submissions as part of a rollback.

## Persistent storage and backups

This section applies to a separate file-backed service. The offline demo uses process-local SQLite, temporary report files and in-memory internal downloads. Authenticated operator package downloads can still create files under `EXPORT_DIR`.

Run from the service working directory. Substitute the actual database path for `scambait.db`. Use private storage outside the application checkout. Pause writes while backing up the database and files together.

```sh
umask 077
backup_dir="$(mktemp -d "$HOME/scambait-backup.XXXXXXXX")" &&
  .venv/bin/python scripts/backup_db.py --db scambait.db --out "$backup_dir" --files out
```

The [backup utility](../scripts/backup_db.py) uses SQLite's online backup API so committed WAL changes are included. A raw copy of the active main database can omit committed transactions. Check for exit code zero, `integrity_ok: True` and matching reported row counts. With concurrent writes the counts can change during comparison. Quiesce the service and retry before relying on that backup.

`--files out` separately archives `out/reports` and `out/exports` when present. Check the archive contents and separately back up any custom export directory. The archive and database are separate operations. Protect both as sensitive data and keep them together with the corresponding application revision.

**Restore drill**

1. Stop all writers. Preserve the current database, any `-wal` and `-shm` companions, reports and exports together in a private recovery directory.
2. Restore the checked database to a fresh directory with no old SQLite sidecars. Restore the matching reports and exports to the expected paths. Preserve relative paths and access permissions.
3. Check `PRAGMA integrity_check`, row counts and sample evidence hashes before opening the restored database with the matching application version. Keep inbound routing and external deliveries disabled during the drill.
4. Check readiness, a sample case, its report history and the corresponding package manifest. Switch traffic only after verification. Keep the original files until the restoration is accepted.

## Retention and privacy

Internal session expiry denies access immediately. The periodic sweeper removes expired test cases and reports. Reset also revokes that operator test session. Keep all demo input fictional because masking can miss identifying details. Restrict filesystem access to reports, saved exports, backups and logs separately. Dashboard authentication covers HTTP access only.

`RETENTION_DAYS` defaults to 90. File-backed case deletion requires the separate [purge utility](../scripts/purge_cases.py). Start with a dry run and verify the selected IDs, case kind and storage roots.

```sh
.venv/bin/python scripts/purge_cases.py --db scambait.db --kind synthetic --dry-run
```

For an authorized purge, stop the application first and use `--apply` in place of `--dry-run`. Check for file errors and retained paths outside configured roots. Audit entries, downloaded copies and backups have separate retention requirements.
