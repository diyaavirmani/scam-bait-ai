"""Back up the SQLite case database. Pause writers for a coordinated file archive.

Use the application working directory. Restore into clean storage with no old SQLite sidecars.

  .venv/bin/python scripts/backup_db.py --db scambait.db --out backups [--files out]
  .venv/bin/python scripts/backup_db.py --out backups --configured-files
"""
from __future__ import annotations

import argparse
import hashlib
import sqlite3
import sys
import tarfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TABLES = ("cases", "messages", "intel_items", "events", "evidence", "reviews", "case_transitions", "usage_records",
          "campaigns", "campaign_members", "audit_log", "evidence_reviews", "channel_preferences", "seen_keys",
          "sms_inbox", "playground_sessions", "playground_cases", "playground_requests")


def counts(con: sqlite3.Connection) -> dict:
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES if t in have}


def _check_files(con: sqlite3.Connection, roots: dict[str, Path]) -> int:
    """Count unresolved references without printing case identifiers or paths."""
    errors = 0
    for filename, digest in con.execute("SELECT path, sha256 FROM evidence"):
        path = Path(filename)
        try:
            if path.is_symlink() or not path.is_file() or not any(r in path.resolve().parents for r in roots.values()):
                errors += 1
                continue
            with path.open("rb") as f:
                errors += hashlib.file_digest(f, "sha256").hexdigest() != digest
        except OSError:
            errors += 1
    return errors


def backup(db: str, out_dir: str, files: str | None = None, *, configured_files: bool = False) -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    roots = {}
    if configured_files:
        from app.config import get_settings
        settings = get_settings()
        roots = {"reports": Path(settings.report_dir).resolve(), "exports": Path(settings.export_dir).resolve()}
    elif files:
        roots = {sub: (Path(files) / sub).resolve() for sub in ("reports", "exports")}
    out = Path(out_dir)
    for root in roots.values():
        if any(p.resolve().is_relative_to(root) for p in (out, Path(db), Path.cwd(), Path(__file__))):
            raise ValueError("Use dedicated report and export directories separate from the app, database and backups")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = out / f"{Path(db).stem}-{stamp}.db"
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)) as src:
        target.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            ok = dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            result = {"backup": str(target), "integrity_ok": ok, "source_rows": counts(src), "backup_rows": counts(dst),
                      "foreign_keys_ok": dst.execute("PRAGMA foreign_key_check").fetchone() is None}
            if roots and "evidence" in result["backup_rows"]:
                result["file_errors"] = _check_files(dst, roots)
    if roots:
        archive = out / f"files-{stamp}.tar.gz"
        archive.touch(mode=0o600, exist_ok=False)
        with tarfile.open(archive, "w:gz") as tar:
            for sub, p in roots.items():
                if p.is_dir():
                    tar.add(p, arcname=sub, filter=lambda m: m if (m.isfile() or m.isdir())
                            and not Path(m.name).name.startswith(".") else None)
        result["files_archive"] = str(archive)
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", help="default: DB_PATH")
    ap.add_argument("--out", default="backups")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--files", help="folder that holds exports/ and reports/ (for example out)")
    group.add_argument("--configured-files", action="store_true", help="archive EXPORT_DIR and REPORT_DIR")
    args = ap.parse_args()
    if not args.db:
        from app.config import get_settings
        args.db = get_settings().db_path
    if not Path(args.db).is_file():
        print(f"No database at {args.db}")
        return 2
    r = backup(args.db, args.out, args.files, configured_files=args.configured_files)
    for k, v in r.items():
        print(f"{k}: {v}")
    return 0 if (r["integrity_ok"] and r["foreign_keys_ok"] and not r.get("file_errors")
                 and r["source_rows"] == r["backup_rows"]) else 1


if __name__ == "__main__":
    sys.exit(main())
