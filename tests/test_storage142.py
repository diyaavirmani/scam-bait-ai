"""File-backed deployment and recovery drills confined to temporary synthetic data."""
import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import tarfile
from pathlib import Path

import pytest

import app.runtime as runtime
from app.config import Settings
from app.events import Bus
from app.privacy import purge_cases
from app.report import refresh_case_report, write_case_report
from app.store import Store
from app.web.export import evidence_package, export_case, export_json
from scripts.backup_db import backup


@pytest.fixture
async def service(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DB_PATH", "data/cases.db")
    monkeypatch.setenv("REPORT_DIR", "files/case-history")
    monkeypatch.setenv("EXPORT_DIR", "files/downloads")
    settings = Settings(app_mode="synthetic_demo")
    store = Store(settings.db_path)
    await store.init()
    rt = runtime.Runtime(settings=settings, store=store, bus=Bus(store))
    monkeypatch.setattr(runtime, "_runtime", rt)
    try:
        yield rt
    finally:
        await store.close()


async def _closed(rt):
    cid = (await rt.store.new_case("telegram", "tg:example"))["id"]
    mid = await rt.store.add_message(cid, "scammer", "Pay ₹500 to register. Email hiring@example.com.")
    await rt.store.add_intel(cid, "email", "hiring@example.com", mid)
    await rt.store.update_case(cid, synthetic=1, status="closed", verdict="scam")
    return cid


async def test_idempotent_init_and_concurrent_wal_writes(service):
    store = service.store
    connection = store.db
    await asyncio.gather(store.init(), store.init())
    assert store.db is connection
    assert (await store._one("PRAGMA journal_mode"))["journal_mode"] == "wal"
    assert (await store._one("PRAGMA busy_timeout"))["timeout"] == 5000
    assert (await store._one("PRAGMA foreign_keys"))["foreign_keys"] == 1
    with pytest.raises(sqlite3.IntegrityError):
        await store.add_message("missing", "scammer", "Synthetic")
    assert not connection.in_transaction
    cid = (await store.new_case("call", "voice:example"))["id"]
    await asyncio.gather(*(store.add_message(cid, "scammer", str(i)) for i in range(32)))
    assert sum(await asyncio.gather(*(store.mark_seen("duplicate") for _ in range(8)))) == 1
    await store.close()
    await store.init()
    assert len(await store.list_messages(cid)) == 32
    assert not await store.mark_seen("duplicate")


async def test_failed_migration_rolls_back_and_closes(tmp_path, monkeypatch):
    store = Store(str(tmp_path / "new" / "cases.db"))

    async def interrupted():
        await store.db.execute("ALTER TABLE cases ADD COLUMN incomplete TEXT")
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_migrate", interrupted)
        with pytest.raises(RuntimeError, match="interrupted"):
            await store.init()
    assert store._db is None
    await store.init()
    try:
        assert "incomplete" not in {r["name"] for r in await store._all("PRAGMA table_info(cases)")}
    finally:
        await store.close()


async def test_unwritable_database_parent_preserves_existing_file(tmp_path, monkeypatch):
    parent = tmp_path / "occupied"
    parent.write_text("keep")
    store = Store(str(parent / "cases.db"))
    with pytest.raises(OSError):
        await store.init()
    assert parent.read_text() == "keep" and store._db is None
    locked = tmp_path / "denied"
    locked.mkdir(mode=0o500)
    store = Store(str(locked / "cases.db"))
    try:
        # A root-owned test runner can still write mode 0500. Exercise the same failure there.
        if os.access(locked, os.W_OK):
            def denied(*args, **kwargs):
                raise sqlite3.OperationalError("unable to open database file")

            monkeypatch.setattr("app.store.aiosqlite.connect", denied)
        with pytest.raises(sqlite3.OperationalError):
            await store.init()
        assert store._db is None
    finally:
        locked.chmod(0o700)


async def test_restart_restores_missing_report_history_without_new_revision(service):
    cid = await _closed(service)
    folder = service.report_root / cid
    folder.mkdir(parents=True)
    # An earlier interrupted write left an orphan. Never reuse that version.
    (folder / "report_v1.json").write_bytes(b"orphan")
    assert (await write_case_report(cid))["version"] == 2
    assert (await write_case_report(cid))["version"] == 3
    expected = await service.store.list_evidence(cid)
    await service.store.close()
    for row in expected:
        Path(row["path"]).unlink()
    await service.store.init()
    service.bus.report_refresh.recover()
    await service.bus.report_refresh._task
    assert (folder / "report_v1.json").read_bytes() == b"orphan"
    assert await service.store.list_evidence(cid) == expected
    for row in expected:
        assert hashlib.sha256(Path(row["path"]).read_bytes()).hexdigest() == row["sha256"]
    assert json.loads((await export_json(cid, 2)).body)["status"] == "historical"
    assert json.loads((await export_json(cid)).body)["report"]["version"] == 3


async def test_unverifiable_report_requires_backup_and_keeps_version(service):
    cid = await _closed(service)
    await write_case_report(cid)
    row, = await service.store.list_evidence(cid)
    path = Path(row["path"])
    path.unlink()
    await service.store._write("UPDATE evidence SET sha256=? WHERE id=?", ("0" * 64, row["id"]))
    assert (await refresh_case_report(cid))["version"] == 1
    assert not path.exists()
    result = backup(service.settings.db_path, "backups", configured_files=True)
    assert result["file_errors"] == 1
    assert (await write_case_report(cid))["version"] == 2


async def test_backup_restore_exports_and_retention(service, tmp_path, monkeypatch):
    cid = await _closed(service)
    await write_case_report(cid)
    first = await export_case(cid, with_pdf=True)
    assert first["pdf_bytes"].startswith(b"%PDF") and b"hiring@example.com" in first["csv_bytes"]
    assert Path(first["csv"]["path"]).parent.parent.parent == Path(service.settings.export_dir)
    assert not Path("out").exists()
    # Exercise SQLite's backup API while committed WAL content is still present.
    result = backup(service.settings.db_path, "backups", configured_files=True)
    assert result["source_rows"] == result["backup_rows"]
    assert result["integrity_ok"] and result["foreign_keys_ok"] and result["file_errors"] == 0
    await service.store.close()
    restored = tmp_path / "recovered"
    db = restored / service.settings.db_path
    db.parent.mkdir(parents=True)
    shutil.copyfile(result["backup"], db)
    with tarfile.open(result["files_archive"]) as archive:
        archive.extractall(restored, filter="data")
    (restored / "files").mkdir()
    (restored / "reports").rename(restored / service.settings.report_dir)
    (restored / "exports").rename(restored / service.settings.export_dir)
    monkeypatch.chdir(restored)
    await service.store.init()
    assert (await service.store.get_case(cid))["status"] == "closed"
    assert (await export_case(cid, with_pdf=True)) == first
    assert len(await service.store.list_evidence(cid)) == 4
    assert json.loads((await export_json(cid)).body)["report"]["version"] == 1
    await service.store.close()
    selected = purge_cases(str(db), case_id=cid)
    assert selected["case_ids"] == [cid] and not selected["files_outside_roots"]
    result = purge_cases(str(db), case_id=cid, dry_run=False)
    assert result["files_removed"] == 4 and not result["file_errors"]
    assert not (service.report_root / cid).exists()
    assert not (Path(service.settings.export_dir) / cid).exists()
    assert (tmp_path / service.report_root / cid).exists()


async def test_missing_download_and_unlogged_package_rebuilt(service):
    cid = await _closed(service)
    await write_case_report(cid)
    previous = await evidence_package(cid)
    Path(previous["files"]["pdf"]["path"]).unlink()
    regenerated = await evidence_package(cid)
    assert regenerated["package_id"] == previous["package_id"]
    assert Path(regenerated["files"]["pdf"]["path"]).read_bytes().startswith(b"%PDF")
    await service.store._write("DELETE FROM evidence WHERE path=?", (regenerated["files"]["csv"]["path"],))
    current = await evidence_package(cid)
    logged = {(r["path"], r["sha256"]) for r in await service.store.list_evidence(cid)}
    assert all((f["path"], f["sha256"]) in logged for f in current["files"].values())


async def test_backup_requires_dedicated_directories(service, tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        backup(service.settings.db_path, service.settings.report_dir, configured_files=True)
    monkeypatch.setenv("REPORT_DIR", ".")
    with pytest.raises(ValueError):
        backup(service.settings.db_path, str(tmp_path / "backups"), configured_files=True)
