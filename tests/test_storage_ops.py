"""Backup and retention scripts (review P0 7 and 8): a backup restores the same records; a purge removes a case and
every file about it, and nothing else."""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

from app.store import Store

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _seed(path: Path, exports: Path) -> list[str]:
    store = Store(str(path))
    await store.init()
    ids = []
    for i in range(2):
        case = await store.new_case("telegram", f"tg:{i}")
        mid = await store.add_message(case["id"], "scammer", f"Pay to UPI ring{i}@okaxis")
        await store.add_intel(case["id"], "upi", f"ring{i}@okaxis", mid)
        folder = exports / case["id"] / "pkg_x"
        folder.mkdir(parents=True)
        (folder / "a.csv").write_text("x")
        await store.add_evidence(case["id"], "csv", str(folder / "a.csv"), "0" * 64)
        ids.append(case["id"])
    await store.close()
    return ids


async def test_backup_is_consistent_and_restorable(tmp_path):
    db = tmp_path / "live.db"
    await _seed(db, tmp_path / "exports")
    r = _load("backup_db").backup(str(db), str(tmp_path / "backups"), files=None)
    assert r["integrity_ok"] and r["source_rows"] == r["backup_rows"] and r["backup_rows"]["cases"] == 2
    restored = Store(r["backup"])
    await restored.init()
    assert len(await restored.list_cases()) == 2
    await restored.close()


async def test_purge_removes_old_cases_and_their_files_only(tmp_path):
    db, exports = tmp_path / "live.db", tmp_path / "exports"
    old, recent = await _seed(db, exports)
    con = sqlite3.connect(db)
    con.execute("UPDATE cases SET updated_at='2020-01-01T00:00:00+00:00' WHERE id=?", (old,))
    con.commit()
    con.close()
    purge = _load("purge_cases").purge
    assert purge(str(db), older_than_days=30, dry_run=True, export_dir=str(exports)) == [old]
    assert (exports / old).exists()  # dry run touched nothing
    assert purge(str(db), older_than_days=30, export_dir=str(exports), report_dir=str(tmp_path / "r"),
                 dry_run=False) == [old]
    con = sqlite3.connect(db)
    for table in ("cases", "messages", "intel_items", "evidence"):
        col = "id" if table == "cases" else "case_id"
        assert con.execute(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (old,)).fetchone()[0] == 0
        assert con.execute(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (recent,)).fetchone()[0] == 1
    con.close()
    assert not (exports / old).exists() and (exports / recent).exists()
