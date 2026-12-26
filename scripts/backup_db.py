"""Back up the SQLite case database (and optionally the evidence and report files) while the app runs.

Uses SQLite's online backup API, so the copy is consistent even with the app writing (WAL). The copy is checked
with PRAGMA integrity_check and its row counts are printed next to the source's. Restore: stop the app, copy the
backup file over DB_PATH, start the app.

  .venv/bin/python scripts/backup_db.py --db scambait.db --out backups [--files out]
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

TABLES = ("cases", "messages", "intel_items", "events", "evidence", "reviews", "case_transitions", "usage_records",
          "campaigns", "campaign_members", "audit_log")


def counts(con: sqlite3.Connection) -> dict:
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES if t in have}


def backup(db: str, out_dir: str, files: str | None = None) -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{Path(db).stem}-{stamp}.db"
    src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        result = {"backup": str(target), "integrity_ok": ok, "source_rows": counts(src), "backup_rows": counts(dst)}
    finally:
        dst.close()
        src.close()
    if files:
        archive = out / f"files-{stamp}.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            for sub in ("exports", "reports"):
                p = Path(files) / sub
                if p.exists():
                    tar.add(p, arcname=sub)
        result["files_archive"] = str(archive)
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="scambait.db")
    ap.add_argument("--out", default="backups")
    ap.add_argument("--files", help="folder that holds exports/ and reports/ (for example out)")
    args = ap.parse_args()
    if not Path(args.db).is_file():
        print(f"No database at {args.db}")
        return 2
    r = backup(args.db, args.out, args.files)
    for k, v in r.items():
        print(f"{k}: {v}")
    return 0 if r["integrity_ok"] and r["source_rows"] == r["backup_rows"] else 1


if __name__ == "__main__":
    sys.exit(main())
