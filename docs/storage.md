# SQLite and case files

Use one application instance with one worker. The application serializes writes on a single connection with WAL, foreign keys and a five-second busy timeout. A fresh file starts with an empty schema. Additive migrations and their data updates commit together. Keep `DB_PATH` pointed at an existing database when upgrading. Changing it to a missing file starts an empty service.

| Setting | Fresh local example and ephemeral Render settings | Existing persistent disk mounted at `/var/data` |
| --- | --- | --- |
| `DB_PATH` | `./data/scambait.db` | `/var/data/scambait.db` |
| `REPORT_DIR` | `./data/reports` | `/var/data/reports` |
| `EXPORT_DIR` | `./data/exports` | `/var/data/exports` |

Use private, dedicated directories outside the served assets. Relative paths resolve from the service working directory. Keep established paths across restarts. Before moving an existing installation to a disk, pause writes, take a checked backup, preserve stored evidence paths and test a restore. Use the disk settings only after the mount exists. A path alone cannot make storage durable.

Render Free can lose SQLite, reports, exports and local backups on restart, spin-down or redeployment. Limit that configuration to evaluation. Keep an independent, protected backup for durable deployments.

## Backup and recovery

Run from the application working directory with the same environment. Pause writes for a matching database and file snapshot. Choose a private destination outside both case-file roots.

```sh
umask 077
python scripts/backup_db.py --out backups --configured-files
```

On an existing disk, `--out /var/data/backups` stages the copy there. The command uses SQLite's online backup API, including committed WAL data. It checks integrity, foreign keys, row counts and SHA-256 hashes of logged files under both roots. Require exit code zero and inspect any `file_errors` before relying on the copy. Keep the database and matching archive together with the application revision. The archive uses `reports/` and `exports/` even when the configured directories have other names.

1. Stop the worker. Preserve the original database, WAL and SHM files and case files together.
2. Restore the checked database into clean storage without stale sidecars. Unpack the matching trusted archive into a private staging directory. Place its two trees at the original configured paths. Keep relative evidence paths relative to the same application working directory.
3. Before accepting traffic, check database integrity, counts, case history and sample download hashes against the backup. Run the backup checks again on the restored copy.

Closed-case recovery can recreate missing JSON files from committed report events when the original SHA-256 matches. It preserves existing files and version numbers. A missing or changed current CSV, PDF or transcript triggers package generation on demand. Historical file hashes remain in the evidence log. Recover a lost historical package or an unverifiable file from the matching backup. A newly generated download can have a different timestamp and hash.

## Retention

`RETENTION_DAYS` selects the age threshold for the purge utility. Setting it alone does not schedule deletion. With the service stopped, run `python scripts/purge_cases.py --dry-run`, check the selected cases and file roots privately, then use `--apply` for an authorized deletion. Review file errors and retained paths. Audit records, downloaded files and backups need separate retention controls.

Run `python -m pytest -q tests/test_storage142.py` for a temporary synthetic restore drill, including report history, CSV, PDF and retention.
