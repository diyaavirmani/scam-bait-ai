"""Retention: delete cases (and everything derived from them) not updated for RETENTION_DAYS, or one case by id.

Deletes the case's messages, intel, events, state transitions, usage rows, campaign memberships, reviews, evidence
reviews and evidence rows, its evidence and report files, then the case row (app.privacy.purge_cases). Dry run unless
--apply: the default only prints what would go. --kind keeps synthetic (demo) and real cases apart. A real run writes
an audit record (audit_log). Stop the app first (it keeps per-case state in memory).

Files are found where the app wrote them. --app-dir is the directory the app runs in (default: this repository);
DB_PATH, EXPORT_DIR, the report folder (out/reports) and the paths stored in evidence rows are resolved against it
when they are relative, so a cron job started in another directory deletes the same files. Paths given on the
command line (--db, --export-dir, --report-dir) are resolved against the current directory as usual.

Exit status: 0 done (or dry run), 1 the rows were deleted but a file was left on disk (outside the export and report
folders, or it could not be removed; the paths are printed), 2 no database.

  .venv/bin/python scripts/purge_cases.py --db scambait.db                       # dry run, RETENTION_DAYS
  .venv/bin/python scripts/purge_cases.py --db scambait.db --older-than-days 90 --kind synthetic --apply
  .venv/bin/python scripts/purge_cases.py --db scambait.db --case c_0123456789ab --apply
  .venv/bin/python scripts/purge_cases.py --app-dir /srv/scambait --apply         # cron, any working directory
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.privacy import purge_cases  # noqa: E402


def purge(db: str, older_than_days: int | None = None, case_id: str | None = None, dry_run: bool = True,
          export_dir: str | None = None, report_dir: str | None = None, kind: str = "all",
          base_dir: str | None = None) -> list[str]:
    """Ids of the deleted (or, with dry_run, selected) cases. A dry run by default, like the command line and
    app.privacy.purge_cases: pass dry_run=False to delete."""
    result = purge_cases(db, retention_days=older_than_days, case_id=case_id, kind=kind, dry_run=dry_run,
                         export_dir=export_dir, report_dir=report_dir, base_dir=base_dir,
                         actor="scripts/purge_cases.py")
    return result["case_ids"]


def _given(path: str | None) -> str | None:
    return str(Path(path).expanduser().resolve()) if path else None


def main() -> int:
    from app.config import get_settings
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None, help="default: DB_PATH (relative to --app-dir)")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--older-than-days", type=int, help="default: RETENTION_DAYS")
    group.add_argument("--case")
    ap.add_argument("--kind", choices=("all", "synthetic", "real"), default="all")
    ap.add_argument("--apply", action="store_true", help="delete; without it nothing changes")
    ap.add_argument("--dry-run", action="store_true", help="the default; kept for older instructions")
    ap.add_argument("--app-dir", default=str(ROOT),
                    help="the directory the app runs in (default: this repository); relative DB_PATH, EXPORT_DIR, "
                         "report folder and stored evidence paths are resolved against it")
    ap.add_argument("--export-dir", default=None, help="default: EXPORT_DIR, else out/exports (relative to --app-dir)")
    ap.add_argument("--report-dir", default=None, help="default: out/reports (relative to --app-dir)")
    ap.add_argument("--actor", default="", help="who ran the purge, for the audit record")
    args = ap.parse_args()
    settings = get_settings()
    app_dir = Path(args.app_dir).expanduser().resolve()
    db = _given(args.db) or str(app_dir / settings.db_path)
    if not Path(db).is_file():
        print(f"No database at {db}")
        return 2
    days = args.older_than_days if args.older_than_days is not None else settings.retention_days
    if args.case:
        days = None
    dry_run = not args.apply or args.dry_run
    r = purge_cases(db, retention_days=days, case_id=args.case, kind=args.kind, dry_run=dry_run,
                    export_dir=_given(args.export_dir), report_dir=_given(args.report_dir), base_dir=str(app_dir),
                    actor=args.actor or "scripts/purge_cases.py")
    ids = r["case_ids"]
    print(("Would delete" if dry_run else "Deleted") + f" {len(ids)} case(s)" + (": " + ", ".join(ids) if ids else ""))
    print("rows: " + ", ".join(f"{t}={n}" for t, n in r["rows"].items()))
    if not dry_run:
        print(f"files removed: {r['files_removed']}, folders removed: {r['folders_removed']}, "
              f"outside export/report dirs (kept): {r['files_outside_roots']}, errors: {r['file_errors']}, "
              f"empty campaigns removed: {r['campaigns_removed']}")
    elif ids:
        print("Dry run: nothing changed. Add --apply to delete.")
    if r["kept_paths"]:
        print(("Would leave" if dry_run else "Left") + f" {len(r['kept_paths'])} evidence file(s) outside the export "
              "and report folders (not deleted; remove them by hand or pass the right --app-dir/--export-dir):",
              file=sys.stderr)
        for path in r["kept_paths"]:
            print("  " + path, file=sys.stderr)
    if not dry_run and r["file_errors"]:
        print(f"{r['file_errors']} file(s) could not be removed", file=sys.stderr)
    return 1 if not dry_run and (r["files_outside_roots"] or r["file_errors"]) else 0


if __name__ == "__main__":
    sys.exit(main())
