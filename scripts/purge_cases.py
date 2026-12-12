"""Retention: delete cases (and everything about them) that have not changed for N days, or one case by id.

Deletes the case's messages, intel, events, evidence and review rows, its evidence and report files, then the case row.
Stop the app first (it keeps per-case state in memory). --dry-run lists what would go.

  .venv/bin/python scripts/purge_cases.py --db scambait.db --older-than-days 90 [--dry-run]
  .venv/bin/python scripts/purge_cases.py --db scambait.db --case c_0123456789ab
"""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CASE_ID_RE = re.compile(r"^c_[0-9a-f]{12}$")


def purge(db: str, older_than_days: int | None = None, case_id: str | None = None, dry_run: bool = False,
          export_dir: str = "out/exports", report_dir: str = "out/reports") -> list[str]:
    con = sqlite3.connect(db)
    try:
        if case_id:
            if not CASE_ID_RE.match(case_id):
                raise ValueError("bad case id")
            ids = [r[0] for r in con.execute("SELECT id FROM cases WHERE id=?", (case_id,))]
        else:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days or 0)).isoformat()
            ids = [r[0] for r in con.execute("SELECT id FROM cases WHERE updated_at < ?", (cutoff,))]
        if dry_run:
            return ids
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        tables = [t for t in ("messages", "intel_items", "events", "evidence", "reviews") if t in have]
        for cid in ids:
            for (path,) in con.execute("SELECT path FROM evidence WHERE case_id=?", (cid,)).fetchall():
                Path(path).unlink(missing_ok=True)
            for folder in (Path(export_dir) / cid, Path(report_dir) / cid):
                shutil.rmtree(folder, ignore_errors=True)
            for table in tables:
                con.execute(f"DELETE FROM {table} WHERE case_id=?", (cid,))
            con.execute("DELETE FROM cases WHERE id=?", (cid,))
        con.commit()
        return ids
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="scambait.db")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--older-than-days", type=int)
    group.add_argument("--case")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--export-dir", default="out/exports")
    ap.add_argument("--report-dir", default="out/reports")
    args = ap.parse_args()
    ids = purge(args.db, args.older_than_days, args.case, args.dry_run, args.export_dir, args.report_dir)
    print(("Would delete" if args.dry_run else "Deleted") + f" {len(ids)} case(s)" + (": " + ", ".join(ids) if ids else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
