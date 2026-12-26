"""The v3 store migration is additive, keeps old rows and their meaning, and is idempotent."""
import sqlite3

import pytest

from app.store import CASE_V3_COLUMNS, Store

OLD_SCHEMA = """
CREATE TABLE cases (
    id TEXT PRIMARY KEY, channel TEXT NOT NULL, external_id TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'watching',
    scam_type TEXT NOT NULL DEFAULT 'unknown', verdict TEXT NOT NULL DEFAULT 'unknown', summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, victim_report INTEGER NOT NULL DEFAULT 0,
    review_status TEXT NOT NULL DEFAULT ''
);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), role TEXT NOT NULL,
    text TEXT NOT NULL, ts TEXT NOT NULL, received_chars INTEGER NOT NULL DEFAULT 0, delivery TEXT NOT NULL DEFAULT ''
);
CREATE TABLE intel_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), kind TEXT NOT NULL,
    value TEXT NOT NULL, message_id INTEGER, first_seen TEXT NOT NULL, norm TEXT NOT NULL DEFAULT '',
    grounded INTEGER NOT NULL DEFAULT 1, role TEXT NOT NULL DEFAULT 'unspecified', UNIQUE(case_id, kind, value)
);
"""
ROWS = [  # id, status, verdict, victim_report, review_status -> expected fraud_assessment, conversation_mode
    ("c_000000000001", "engaged", "scam", 0, "", "suspected", "persona"),
    ("c_000000000002", "closed", "not_scam", 0, "", "legitimate", "closed"),
    ("c_000000000003", "watching", "unknown", 0, "", "unknown", "neutral"),
    ("c_000000000004", "closed", "scam", 0, "confirmed_scam", "confirmed", "closed"),
    ("c_000000000005", "watching", "unknown", 1, "", "unknown", "assistance"),
    ("c_000000000006", "closed", "unknown", 1, "", "unknown", "closed"),  # a closed victim case stays closed
]


def _old_db(path):
    con = sqlite3.connect(path)
    con.executescript(OLD_SCHEMA)
    for cid, status, verdict, victim, review, *_ in ROWS:
        con.execute("INSERT INTO cases (id, channel, external_id, status, verdict, created_at, updated_at, "
                    "victim_report, review_status) VALUES (?,?,?,?,?,?,?,?,?)",
                    (cid, "api", "api:" + cid, status, verdict, "2026-11-01T00:00:00+00:00",
                     "2026-11-01T00:00:00+00:00", victim, review))
    con.execute("INSERT INTO messages (case_id, role, text, ts) VALUES (?,?,?,?)",
                ("c_000000000001", "scammer", "pay to fraud@upi", "2026-11-01T00:00:00+00:00"))
    con.commit()
    con.close()


async def test_upgrade_keeps_rows_and_maps_verdicts(tmp_path):
    path = str(tmp_path / "old.db")
    _old_db(path)
    store = Store(path)
    await store.init()
    try:
        for cid, status, verdict, _v, _r, fraud, mode in ROWS:
            case = await store.get_case(cid)
            assert case["status"] == status and case["verdict"] == verdict
            assert case["fraud_assessment"] == fraud, cid
            assert case["conversation_mode"] == mode, cid
            assert case["interaction_type"] == "unknown" and case["decision_revision"] == 0
        assert len(await store.list_messages("c_000000000001")) == 1
        modes = (await store.state_counts())["mode"]
        assert modes["closed"] == 3 and modes["assistance"] == 1  # a closed victim case is not an open one
    finally:
        await store.close()


async def test_migration_is_idempotent(tmp_path):
    path = str(tmp_path / "old.db")
    _old_db(path)
    for _ in range(3):
        store = Store(path)
        await store.init()
        await store.update_case("c_000000000003", interaction_type="automated", decision_revision=4)
        await store.close()
    store = Store(path)
    await store.init()
    try:
        case = await store.get_case("c_000000000003")
        assert case["interaction_type"] == "automated" and case["decision_revision"] == 4
        assert (await store.get_case("c_000000000001"))["fraud_assessment"] == "suspected"
    finally:
        await store.close()


async def test_clean_database_has_every_v3_column_and_table(tmp_path):
    store = Store(str(tmp_path / "new.db"))
    await store.init()
    try:
        cols = {r["name"] for r in await store._all("PRAGMA table_info(cases)")}
        assert {name for name, _ in CASE_V3_COLUMNS} <= cols
        tables = {r["name"] for r in await store._all("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"case_transitions", "usage_records", "campaigns", "campaign_members"} <= tables
        case = await store.new_case("api", "api:x")
        assert case["fraud_assessment"] == "unknown" and case["conversation_mode"] == "neutral"
        with pytest.raises(ValueError):
            await store.update_case(case["id"], not_a_column=1)
    finally:
        await store.close()
