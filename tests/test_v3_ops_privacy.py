"""Redaction for secondary text, log redaction and correlation, error categories, audit records and the retention
purge (temp databases only)."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.config import Settings
from app.events import Bus
from app.evidence import review_evidence
from app.logs import (ERROR_CATEGORIES, CorrelationFilter, RedactingFilter, RedactingFormatter, error_category,
                      log_context, log_failure, redact, watch_task)
from app.models import Event
from app.privacy import install_store_hooks, list_audit, mask_phone, purge_cases, redact_text
from app.providers import ProviderError
from app.runtime import Runtime, set_runtime
from app.store import Store

TWILIO_TOKEN = "0123456789abcdef0123456789abcdef"
TG_TOKEN = "123456789:AAH" + "x" * 32


# ---------------------------------------------------------------- redaction
@pytest.mark.parametrize("text,gone", [
    ("Your OTP for HDFC Bank login is 482913", "482913"),
    ("UPI PIN: 4321 dena", "4321"),
    ("card cvv 123 bhejo", "123"),
    ("password is Tiger@2024", "Tiger@2024"),
    ("card 4111 1111 1111 1111 exp 12/29", "4111 1111 1111"),
    ("aadhaar 2345 6789 0123 hai", "2345 6789"),
    ("call +91 98765 43210 now", "98765 43210"),
    ("pay fraud.ring@okaxis", "fraud.ring"),
    ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"),
    ("authorization=Bearer abc.def.ghi", "abc.def.ghi"),
    ("x-api-key: k-123456", "k-123456"),
    ("{'api_key': 'k-998877', \"auth_token\": \"t-665544\"}", "k-998877"),
    ("{\"auth_token\": \"t-665544\"}", "t-665544"),
    ("OPENAI key sk-proj-abcdefghijklmnop1234", "sk-proj-abcdefghijklmnop1234"),
    ("auth token " + TWILIO_TOKEN, TWILIO_TOKEN),
    (f"GET https://api.telegram.org/bot{TG_TOKEN}/sendMessage", TG_TOKEN),
])
def test_redact_text_masks_secrets_and_identifiers(text, gone):
    out = redact_text(text)
    assert gone not in out and redact(text).count(gone) == 0


def test_redaction_keeps_last_digits_case_ids_and_dates():
    assert redact_text("call +91 98765 43210") == "call <digits:3210>"
    assert redact("call +91 98765 43210") == "call <digits:10>"  # logs keep 2 (tests/test_logs.py)
    kept = "case c_0123456789ab at 2026-12-20T10:11:12 from ***3210"
    assert redact(kept) == kept and redact_text(kept) == kept
    assert redact_text("Rs 5000 bhejo") == "Rs 5000 bhejo"  # an amount is not a secret


def test_masked_caller_number_matches_the_voice_masking():
    from app.voice.state import mask_number
    for raw in ("+91 98765 43210", "+1-415-555-0100", "12", None):
        assert mask_phone(raw) == mask_number(raw)


# ---------------------------------------------------------------- logging
def _logger(name: str) -> tuple[logging.Logger, io.StringIO]:
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(RedactingFormatter("%(levelname)s %(message)s%(correlation)s"))
    handler.addFilter(CorrelationFilter())
    handler.addFilter(RedactingFilter())
    lg = logging.getLogger(name)
    lg.handlers[:] = [handler]
    lg.propagate = False
    lg.setLevel(logging.DEBUG)
    return lg, buf


def test_log_lines_and_tracebacks_are_redacted():
    lg, buf = _logger("t.redact")
    lg.info("headers %s", {"Authorization": "Bearer sk-abcdefghijklmnop12", "x-api-key": "secretvalue"})
    lg.info("twilio token %s otp 482913 for +91 98765 43210", TWILIO_TOKEN)
    try:
        raise RuntimeError(f"POST https://api.telegram.org/bot{TG_TOKEN}/sendMessage failed for 9876543210")
    except RuntimeError:
        lg.exception("send failed")
    out = buf.getvalue()
    for secret in ("sk-abcdefghijklmnop12", "secretvalue", TWILIO_TOKEN, "482913", "98765 43210", TG_TOKEN,
                   "9876543210"):
        assert secret not in out, secret
    assert "Traceback" in out  # the traceback is kept, only its values are masked


def test_correlation_fields_are_added():
    lg, buf = _logger("t.corr")
    with log_context(case_id="c_0123456789ab", channel="call", operation="persona"):
        lg.info("turn done")
        log_failure(lg, ProviderError("outage", "gpt-oss-120b: APITimeoutError after retries"), "persona failed",
                    level=logging.WARNING)
    lg.info("outside")
    first, second, third = buf.getvalue().splitlines()
    assert first.endswith("case_id=c_0123456789ab channel=call operation=persona")
    assert "error_category=provider_timeout" in second and "case_id=c_0123456789ab" in second
    assert third == "INFO outside"


def test_correlation_values_cannot_forge_log_lines():
    lg, buf = _logger("t.forge")
    with log_context(operation="x\nERROR forged"):
        lg.info("ok")
    assert len(buf.getvalue().splitlines()) == 1


@pytest.mark.parametrize("exc,category", [
    (ProviderError("rate_limit", "m: still 429"), "provider_rate_limited"),
    (ProviderError("rate_limit_quota", "m: daily"), "provider_rate_limited"),
    (ProviderError("outage", "decisions: timeout"), "provider_timeout"),
    (ProviderError("outage", "m: HTTP 503"), "provider_unavailable"),
    (ProviderError("unavailable", "decisions: HTTP 401"), "invalid_configuration"),
    (ProviderError("unavailable", "decisions: HTTP 404"), "provider_unavailable"),
    (ProviderError("bad_output", "m: invalid JSON"), "malformed_provider_response"),
    (ProviderError("bad_request", "m: HTTP 400"), "invalid_configuration"),
    (asyncio.CancelledError(), "session_cancelled"),
    (asyncio.TimeoutError(), "session_deadline_exceeded"),
    (sqlite3.OperationalError("database is locked"), "database_failure"),
])
def test_error_categories(exc, category):
    assert error_category(exc) == category and category in ERROR_CATEGORIES


def test_exceptions_can_name_their_own_category():
    class InvalidTransition(ValueError):
        error_category = "invalid_state_transition"
    assert error_category(InvalidTransition()) == "invalid_state_transition"
    from starlette.websockets import WebSocketDisconnect
    assert error_category(WebSocketDisconnect()) == "audio_protocol_failure"


async def test_background_task_failures_are_logged(caplog):
    async def boom():
        raise ProviderError("bad_output", "m: empty content")
    with caplog.at_level(logging.ERROR, logger="scambait.tasks"):
        task = watch_task(asyncio.create_task(boom()), "sweeper")
        with pytest.raises(ProviderError):
            await task
        await asyncio.sleep(0)
    [rec] = [r for r in caplog.records if r.name == "scambait.tasks"]
    assert rec.error_category == "malformed_provider_response" and "sweeper" in rec.getMessage()


# ---------------------------------------------------------------- audit
async def test_reviews_write_audit_records(tmp_path):
    store = Store(str(tmp_path / "a.db"))
    await store.init()
    set_runtime(Runtime(settings=Settings(app_mode="local_dev"), store=store, bus=Bus(store)))
    install_store_hooks(store)
    case = await store.new_case("api", "api:a")
    await store.add_review(case["id"], "confirmed_scam", note="pays to fraud@okaxis", reviewer="analyst-1")
    [row] = await list_audit(store, case["id"])
    assert row["action"] == "case.reviewed" and row["actor"] == "analyst-1"
    assert row["detail"]["decision"] == "confirmed_scam" and row["detail"]["note_given"] is True
    assert "okaxis" not in json.dumps(row)  # the note itself stays in the review, not in the audit log
    await store.close()


# ---------------------------------------------------------------- retention purge
OLD = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()


async def _seed(tmp_path) -> tuple[str, dict]:
    db = str(tmp_path / "p.db")
    store = Store(db)
    await store.init()
    set_runtime(Runtime(settings=Settings(app_mode="local_dev"), store=store, bus=Bus(store)))
    exports, reports = tmp_path / "exports", tmp_path / "reports"
    ids = {}
    for name, synthetic, old in (("old_real", 0, True), ("old_demo", 1, True), ("new_real", 0, False)):
        case = await store.new_case("telegram", f"tg:{name}")
        cid = case["id"]
        ids[name] = cid
        mid = await store.add_message(cid, "scammer", "pay ring@okaxis")
        await store.add_intel(cid, "upi", "ring@okaxis", mid)
        await store.add_event(Event(case_id=cid, channel="telegram", type="message.received", data={"x": 1}))
        await store.add_review(cid, "confirmed_scam")
        await review_evidence(store, cid, "upi", "ring@okaxis", "confirmed", reviewer="analyst", note="in chat")
        await store._write("INSERT INTO case_transitions (case_id, revision, dimension, from_value, to_value, "
                           "reason_code, created_at) VALUES (?,?,?,?,?,?,?)", (cid, 1, "fraud", "unknown",
                                                                               "suspected", "x", OLD))
        await store._write("INSERT INTO usage_records (case_id, provider, model, operation, created_at) "
                           "VALUES (?,?,?,?,?)", (cid, "cerebras", "m", "flag", OLD))
        await store._write("INSERT OR IGNORE INTO campaigns (id, created_at, updated_at) VALUES (?,?,?)",
                           (f"g_{name}", OLD, OLD))
        await store._write("INSERT INTO campaign_members (campaign_id, case_id, similarity, created_at) "
                           "VALUES (?,?,?,?)", (f"g_{name}", cid, 0.9, OLD))
        folder = exports / cid / "pkg"
        folder.mkdir(parents=True)
        (folder / "a.csv").write_text("x")
        await store.add_evidence(cid, "csv", str(folder / "a.csv"), "0" * 64)
        (reports / cid).mkdir(parents=True)
        (reports / cid / "report_v1.json").write_text("{}")
        await store._write("UPDATE cases SET synthetic=?, updated_at=? WHERE id=?",
                           (synthetic, OLD if old else datetime.now(timezone.utc).isoformat(), cid))
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("keep me")
    await store.add_evidence(ids["old_real"], "csv", str(outside), "0" * 64)
    await store._write("INSERT INTO usage_records (case_id, provider, model, operation, created_at) "
                       "VALUES (NULL,'openai','m','moderation',?)", (OLD,))
    await store.close()
    return db, {"ids": ids, "exports": str(exports), "reports": str(reports), "outside": outside}


def _count(db: str, table: str, cid: str) -> int:
    con = sqlite3.connect(db)
    try:
        col = "id" if table == "cases" else "case_id"
        return con.execute(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (cid,)).fetchone()[0]
    finally:
        con.close()


TABLES = ("cases", "messages", "intel_items", "events", "case_transitions", "usage_records", "campaign_members",
          "reviews", "evidence", "evidence_reviews")


async def test_purge_covers_every_table_keyed_by_case(tmp_path):
    """A table with a case_id column that the purge leaves out keeps that case's data after its deletion
    (evidence_reviews holds identifier values). audit_log is the one table meant to outlive the case."""
    from app.privacy import CASE_TABLES, ensure_audit_table
    store = Store(str(tmp_path / "s.db"))
    await store.init()
    await ensure_audit_table(store)
    keyed = set()
    for row in await store._all("SELECT name FROM sqlite_master WHERE type='table'"):
        cols = {c["name"] for c in await store._all(f"PRAGMA table_info({row['name']})")}
        if "case_id" in cols:
            keyed.add(row["name"])
    await store.close()
    assert keyed - {"audit_log"} == set(CASE_TABLES)


async def test_purge_is_a_dry_run_by_default(tmp_path):
    db, env = await _seed(tmp_path)
    r = purge_cases(db, retention_days=30, export_dir=env["exports"], report_dir=env["reports"])
    assert r["dry_run"] is True and set(r["case_ids"]) == {env["ids"]["old_real"], env["ids"]["old_demo"]}
    assert r["rows"]["messages"] == 2 and r["rows"]["evidence"] == 3
    for table in TABLES:
        assert _count(db, table, env["ids"]["old_real"]) >= 1
    con = sqlite3.connect(db)
    assert "audit_log" not in {t for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()


async def test_purge_deletes_derived_data_files_and_audits(tmp_path):
    db, env = await _seed(tmp_path)
    old, new = env["ids"]["old_real"], env["ids"]["new_real"]
    r = purge_cases(db, retention_days=30, kind="real", dry_run=False, export_dir=env["exports"],
                    report_dir=env["reports"], actor="ops")
    assert r["case_ids"] == [old]
    for table in TABLES:
        assert _count(db, table, old) == 0, table
        assert _count(db, table, new) >= 1, table
    assert _count(db, "cases", env["ids"]["old_demo"]) == 1  # synthetic cases are purged separately
    assert r["files_removed"] == 1 and r["folders_removed"] == 2 and r["files_outside_roots"] == 1
    assert env["outside"].exists()  # never deletes outside the export and report folders
    con = sqlite3.connect(db)
    try:
        assert con.execute("SELECT COUNT(*) FROM campaigns WHERE id='g_old_real'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM campaigns WHERE id='g_new_real'").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM usage_records WHERE case_id IS NULL").fetchone()[0] == 1
        action, actor, detail = con.execute("SELECT action, actor, detail FROM audit_log").fetchone()
    finally:
        con.close()
    assert action == "retention.purge" and actor == "ops" and json.loads(detail)["case_ids"] == [old]
    assert not (Path(env["exports"]) / old).exists() and (Path(env["exports"]) / new).exists()
    assert not (Path(env["reports"]) / old).exists()

    r = purge_cases(db, retention_days=30, kind="synthetic", dry_run=False, export_dir=env["exports"],
                    report_dir=env["reports"])
    assert r["case_ids"] == [env["ids"]["old_demo"]]


async def test_purge_one_case_by_id_and_input_checks(tmp_path):
    db, env = await _seed(tmp_path)
    new = env["ids"]["new_real"]
    r = purge_cases(db, case_id=new, dry_run=False, export_dir=env["exports"], report_dir=env["reports"])
    assert r["case_ids"] == [new] and _count(db, "cases", new) == 0
    with pytest.raises(ValueError):
        purge_cases(db, case_id="c_../../etc")
    with pytest.raises(ValueError):
        purge_cases(db, retention_days=0)
    with pytest.raises(ValueError):
        purge_cases(db, retention_days=30, kind="everything")


async def test_purge_script_is_a_dry_run_unless_applied(tmp_path, monkeypatch, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "purge_cases", Path(__file__).resolve().parent.parent / "scripts" / "purge_cases.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    db, env = await _seed(tmp_path)
    base = ["purge_cases.py", "--db", db, "--older-than-days", "30", "--export-dir", env["exports"],
            "--report-dir", env["reports"]]
    monkeypatch.setattr("sys.argv", base)
    assert mod.main() == 0
    assert "Would delete 2 case(s)" in capsys.readouterr().out
    assert _count(db, "cases", env["ids"]["old_real"]) == 1
    monkeypatch.setattr("sys.argv", base + ["--kind", "synthetic", "--apply"])
    assert mod.main() == 0
    assert "Deleted 1 case(s)" in capsys.readouterr().out
    assert _count(db, "cases", env["ids"]["old_demo"]) == 0 and _count(db, "cases", env["ids"]["old_real"]) == 1


# ---------------------------------------------------------------- purge: files where the app wrote them
async def _seed_app_case(db: str, files: dict[str, Path]) -> str:
    """One case whose evidence rows hold the given path strings (as the app stores them), each file created at the
    given real location."""
    store = Store(db)
    await store.init()
    cid = (await store.new_case("telegram", "tg:files"))["id"]
    for stored, real in files.items():
        real.parent.mkdir(parents=True, exist_ok=True)
        real.write_text("+919876543210")
        await store.add_evidence(cid, "report" if "report" in stored else "csv", stored, "0" * 64)
    await store._write("UPDATE cases SET updated_at=? WHERE id=?", (OLD, cid))
    await store.close()
    return cid


def _load_purge_script():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "purge_cases", Path(__file__).resolve().parent.parent / "scripts" / "purge_cases.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_purge_uses_the_app_export_dir_by_default(tmp_path, monkeypatch):
    """EXPORT_DIR moves the evidence packages; a purge that only looks under out/exports deletes the evidence rows
    and orphans the files, and no later purge can find them."""
    exports = tmp_path / "data" / "exports"
    monkeypatch.setenv("EXPORT_DIR", str(exports))
    (tmp_path / "cron").mkdir()
    monkeypatch.chdir(tmp_path / "cron")
    db = str(tmp_path / "p.db")
    csv_path = exports / "c_pending" / "pkg" / "case.csv"
    cid = await _seed_app_case(db, {str(csv_path): csv_path})
    r = purge_cases(db, case_id=cid, dry_run=False)
    assert r["files_outside_roots"] == 0 and r["files_removed"] == 1, r
    assert not csv_path.exists()


async def test_purge_resolves_stored_relative_paths_against_the_app_dir(tmp_path, monkeypatch):
    """The app stores paths relative to its own working directory (EXPORT_DIR=data/exports, out/reports); a purge
    run from cron elsewhere must resolve them there, and never touch a same-named file in its own directory."""
    app_dir, cron = tmp_path / "app", tmp_path / "cron"
    cron.mkdir(parents=True)
    monkeypatch.setenv("EXPORT_DIR", "data/exports")
    monkeypatch.chdir(cron)
    db = str(tmp_path / "p.db")
    rel_csv, rel_report = "data/exports/c_x/pkg/case.csv", "out/reports/c_x/report_v1.json"
    cid = await _seed_app_case(db, {rel_csv: app_dir / rel_csv, rel_report: app_dir / rel_report})
    decoy = cron / rel_csv
    decoy.parent.mkdir(parents=True)
    decoy.write_text("not the app's file")
    r = purge_cases(db, case_id=cid, dry_run=False, base_dir=str(app_dir))
    assert r["files_removed"] == 2 and r["files_outside_roots"] == 0 and r["kept_paths"] == [], r
    assert not (app_dir / rel_csv).exists() and not (app_dir / rel_report).exists()
    assert decoy.exists()


async def test_purge_reports_files_left_outside_the_roots(tmp_path):
    db = str(tmp_path / "p.db")
    exports, elsewhere = tmp_path / "exports", tmp_path / "elsewhere" / "case.csv"
    cid = await _seed_app_case(db, {str(elsewhere): elsewhere})
    dry = purge_cases(db, case_id=cid, export_dir=str(exports), report_dir=str(tmp_path / "reports"))
    assert dry["files_outside_roots"] == 1 and dry["kept_paths"] == [str(elsewhere.resolve())]
    r = purge_cases(db, case_id=cid, dry_run=False, export_dir=str(exports), report_dir=str(tmp_path / "reports"))
    assert r["files_outside_roots"] == 1 and r["kept_paths"] == [str(elsewhere.resolve())] and elsewhere.exists()
    con = sqlite3.connect(db)
    try:
        (detail,) = con.execute("SELECT detail FROM audit_log").fetchone()
    finally:
        con.close()
    assert "elsewhere" not in detail and json.loads(detail)["files_outside_roots"] == 1  # counts, not paths


async def test_purge_script_finds_files_under_export_dir_and_fails_on_files_left(tmp_path, monkeypatch, capsys):
    mod = _load_purge_script()
    app_dir, cron = tmp_path / "app", tmp_path / "cron"
    cron.mkdir(parents=True)
    monkeypatch.chdir(cron)
    monkeypatch.setenv("EXPORT_DIR", "data/exports")
    db = str(tmp_path / "p.db")
    rel = "data/exports/c_y/pkg/case.csv"
    cid = await _seed_app_case(db, {rel: app_dir / rel})
    monkeypatch.setattr("sys.argv", ["purge_cases.py", "--db", db, "--case", cid, "--app-dir", str(app_dir),
                                     "--apply"])
    assert mod.main() == 0
    assert "files removed: 1" in capsys.readouterr().out and not (app_dir / rel).exists()

    outside = tmp_path / "elsewhere.csv"
    cid = await _seed_app_case(db, {str(outside): outside})
    monkeypatch.setattr("sys.argv", ["purge_cases.py", "--db", db, "--case", cid, "--app-dir", str(app_dir),
                                     "--apply"])
    assert mod.main() == 1  # rows are gone but a file is still on disk: cron must see a failure
    out = capsys.readouterr()
    assert str(outside.resolve()) in out.out + out.err and outside.exists()


def test_purge_function_in_the_script_is_a_dry_run_by_default(tmp_path):
    import inspect
    assert inspect.signature(_load_purge_script().purge).parameters["dry_run"].default is True
