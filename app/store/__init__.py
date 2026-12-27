"""SQLite store: WAL, one aiosqlite connection that is the only writer (C-01). Schema in docs/CONTRACTS.md."""
from __future__ import annotations

import asyncio
import json
import secrets
from pathlib import Path
from typing import Optional

import aiosqlite

from app.domain import legacy_verdict
from app.models import Event, utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY, channel TEXT NOT NULL, external_id TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'watching',
    scam_type TEXT NOT NULL DEFAULT 'unknown', verdict TEXT NOT NULL DEFAULT 'unknown', summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, victim_report INTEGER NOT NULL DEFAULT 0,
    review_status TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_cases_external ON cases(external_id, status);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), role TEXT NOT NULL,
    text TEXT NOT NULL, ts TEXT NOT NULL, received_chars INTEGER NOT NULL DEFAULT 0,
    delivery TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_messages_case ON messages(case_id, id);
CREATE TABLE IF NOT EXISTS intel_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), kind TEXT NOT NULL,
    value TEXT NOT NULL, message_id INTEGER, first_seen TEXT NOT NULL, norm TEXT NOT NULL DEFAULT '',
    grounded INTEGER NOT NULL DEFAULT 1, role TEXT NOT NULL DEFAULT 'unspecified',
    UNIQUE(case_id, kind, value)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, case_id TEXT, channel TEXT NOT NULL, type TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_case ON events(case_id, id);
CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), kind TEXT NOT NULL,
    path TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_case ON evidence(case_id, id);
CREATE TABLE IF NOT EXISTS channel_preferences (
    ref TEXT PRIMARY KEY, consent TEXT NOT NULL DEFAULT '', blocked INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sms_inbox (
    id INTEGER PRIMARY KEY, sid TEXT UNIQUE NOT NULL, ref TEXT NOT NULL, created_at TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '', destination TEXT NOT NULL DEFAULT '', action TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued', case_id TEXT REFERENCES cases(id) ON DELETE CASCADE,
    inbound_id INTEGER REFERENCES messages(id) ON DELETE SET NULL, reply_id INTEGER REFERENCES messages(id) ON DELETE SET NULL,
    outbound_sid TEXT UNIQUE, receipt TEXT UNIQUE, outcome TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
    estimated_segments INTEGER, reported_segments INTEGER
);
CREATE INDEX IF NOT EXISTS idx_sms_queue ON sms_inbox(ref, state, id);
CREATE INDEX IF NOT EXISTS idx_sms_case ON sms_inbox(case_id);
CREATE TABLE IF NOT EXISTS seen_keys (key TEXT PRIMARY KEY, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), decision TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', reviewer TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_case ON reviews(case_id, id);
CREATE TABLE IF NOT EXISTS case_transitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), revision INTEGER NOT NULL,
    dimension TEXT NOT NULL, from_value TEXT NOT NULL, to_value TEXT NOT NULL, reason_code TEXT NOT NULL,
    explanation TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_transitions_case ON case_transitions(case_id, id);
CREATE TABLE IF NOT EXISTS usage_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, provider TEXT NOT NULL, model TEXT NOT NULL,
    operation TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER,
    audio_input_seconds REAL, audio_output_seconds REAL, duration_ms INTEGER, queue_ms INTEGER,
    retries INTEGER NOT NULL DEFAULT 0, measurement TEXT NOT NULL DEFAULT 'unavailable',
    estimated_cost_usd REAL, pricing_source TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_case ON usage_records(case_id, id);
CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY, label TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT 'content_similarity',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaign_members (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id), case_id TEXT NOT NULL REFERENCES cases(id),
    similarity REAL NOT NULL, reasons TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
    PRIMARY KEY (campaign_id, case_id)
);
CREATE INDEX IF NOT EXISTS idx_campaign_members_case ON campaign_members(case_id);
CREATE TABLE IF NOT EXISTS evidence_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), kind TEXT NOT NULL,
    norm TEXT NOT NULL, value TEXT NOT NULL, decision TEXT NOT NULL, reviewer TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_reviews_case ON evidence_reviews(case_id, id);
CREATE TABLE IF NOT EXISTS playground_sessions (
    digest TEXT PRIMARY KEY, expires INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_playground_expiry ON playground_sessions(expires);
CREATE TABLE IF NOT EXISTS playground_cases (
    case_id TEXT PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    digest TEXT NOT NULL REFERENCES playground_sessions(digest) ON DELETE CASCADE,
    mode TEXT NOT NULL, scenario TEXT NOT NULL DEFAULT '', step INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_playground_owner ON playground_cases(digest);
CREATE TABLE IF NOT EXISTS playground_requests (
    case_id TEXT NOT NULL REFERENCES playground_cases(case_id) ON DELETE CASCADE,
    digest TEXT NOT NULL REFERENCES playground_sessions(digest) ON DELETE CASCADE,
    client_id TEXT NOT NULL, fingerprint TEXT NOT NULL, before_turns INTEGER NOT NULL,
    complete INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(digest, client_id)
);
"""

# v3 columns on cases: one per independent state dimension (app/domain.py). Additive; defaults keep old rows valid.
CASE_V3_COLUMNS = (
    ("completion_reason", "TEXT NOT NULL DEFAULT ''"),
    ("completed_at", "TEXT"),
    ("imported", "INTEGER NOT NULL DEFAULT 0"),
    ("assistance_kind", "TEXT NOT NULL DEFAULT ''"),
    ("interaction_type", "TEXT NOT NULL DEFAULT 'unknown'"),
    ("current_interaction", "TEXT NOT NULL DEFAULT 'unknown'"),
    ("automation_kind", "TEXT NOT NULL DEFAULT 'unknown'"),
    ("commercial_intent", "TEXT NOT NULL DEFAULT 'unknown'"),
    ("fraud_assessment", "TEXT NOT NULL DEFAULT 'unknown'"),
    ("conversation_mode", "TEXT NOT NULL DEFAULT 'neutral'"),
    ("decision_revision", "INTEGER NOT NULL DEFAULT 0"),
    ("synthetic", "INTEGER NOT NULL DEFAULT 0"),
    ("transport_status", "TEXT NOT NULL DEFAULT ''"),  # calls: created .. ended | failed; '' for chat
)

CASE_FIELDS = {"channel", "external_id", "status", "scam_type", "verdict", "summary", "victim_report", "review_status",
               *(name for name, _ in CASE_V3_COLUMNS)}
LEGACY_VERDICT_TO_FRAUD = {"scam": "suspected", "not_scam": "legitimate", "unknown": "unknown"}
LEGACY_STATUS_TO_MODE = {"closed": "closed", "engaged": "persona", "watching": "neutral"}
NORM_VERSION = 2  # 2: links on shared platforms keep their query; bare shared hosts never link


# An item's latest human decision applies to all representations of its canonical value in that case.
REVIEW_JOIN = """LEFT JOIN evidence_reviews er ON er.id=(
    SELECT r.id FROM evidence_reviews r WHERE r.case_id=i.case_id AND r.kind=i.kind
    AND r.norm=COALESCE(NULLIF(i.norm,''),lower(trim(i.value))) ORDER BY r.id DESC LIMIT 1) """


SUPPORTED_ITEM = ("(i.grounded=1 OR (er.decision='confirmed' AND er.source_message_id IS NOT NULL)) "
                  "AND COALESCE(er.decision,'') NOT IN ('rejected','corrected')")


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        self._db: Optional[aiosqlite.Connection] = None
        self._lock = asyncio.Lock()  # one write at a time on the one connection

    async def init(self) -> None:
        async with self._lock:
            if self._db is not None:
                return
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._db = await aiosqlite.connect(self.path)
            try:
                await self._initialize()
            except BaseException:
                # Closing rolls back any unfinished migration and joins the worker.
                await self.close()
                raise

    async def _initialize(self) -> None:
        self._db.row_factory = aiosqlite.Row
        from app.evidence import supports

        def supports_amount(value: str, text: Optional[str]) -> bool:
            return supports("amount", value, text or "")

        await self._db.create_function("supports_amount", 2, supports_amount, deterministic=True)
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.execute("PRAGMA synchronous=NORMAL")
        await self._db.execute("PRAGMA busy_timeout=5000")
        await self._db.execute("PRAGMA foreign_keys=ON")
        # Keep additive schema changes and their data backfills in one transaction.
        await self._db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
        await self._migrate()
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_intel_norm ON intel_items(kind, norm)")
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_item_reviews ON evidence_reviews(case_id,kind,norm,id)")
        await self._db.commit()

    def snapshot(self) -> asyncio.Lock:
        """Keep related reads together on this service's single SQLite connection. No model or file IO inside."""
        return self._lock

    async def _migrate(self) -> None:
        """Older databases: add missing intel_items columns and recompute normalised values when the rules change
        (PRAGMA user_version tracks the version of app.networks.normalise the stored norms came from)."""
        from app.networks import normalise
        async with self._db.execute("PRAGMA table_info(intel_items)") as cur:
            cols = {r[1] for r in await cur.fetchall()}
        if "norm" not in cols:
            await self._db.execute("ALTER TABLE intel_items ADD COLUMN norm TEXT NOT NULL DEFAULT ''")
        if "grounded" not in cols:  # rows from before source grounding keep their old meaning (stored as found)
            await self._db.execute("ALTER TABLE intel_items ADD COLUMN grounded INTEGER NOT NULL DEFAULT 1")
        if "role" not in cols:
            await self._db.execute("ALTER TABLE intel_items ADD COLUMN role TEXT NOT NULL DEFAULT 'unspecified'")
        async with self._db.execute("PRAGMA table_info(evidence_reviews)") as cur:
            review_cols = {r[1] for r in await cur.fetchall()}
            if "corrected_value" not in review_cols:
                await self._db.execute("ALTER TABLE evidence_reviews ADD COLUMN corrected_value TEXT")
            if "source_message_id" not in review_cols:
                await self._db.execute("ALTER TABLE evidence_reviews ADD COLUMN source_message_id INTEGER")
        async with self._db.execute("PRAGMA table_info(cases)") as cur:
            ccols = {r[1] for r in await cur.fetchall()}
        if "victim_report" not in ccols:
            await self._db.execute("ALTER TABLE cases ADD COLUMN victim_report INTEGER NOT NULL DEFAULT 0")
        if "review_status" not in ccols:
            await self._db.execute("ALTER TABLE cases ADD COLUMN review_status TEXT NOT NULL DEFAULT ''")
        for name, decl in CASE_V3_COLUMNS:
            if name not in ccols:
                await self._db.execute(f"ALTER TABLE cases ADD COLUMN {name} {decl}")
        if "fraud_assessment" not in ccols:  # carry the stored verdict over once, so old cases keep their meaning
            await self._db.execute(
                "UPDATE cases SET fraud_assessment = CASE verdict WHEN 'scam' THEN 'suspected' "
                "WHEN 'not_scam' THEN 'legitimate' ELSE 'unknown' END")
            await self._db.execute(
                "UPDATE cases SET fraud_assessment = 'confirmed' WHERE review_status = 'confirmed_scam'")
            await self._db.execute("UPDATE cases SET conversation_mode = 'closed' WHERE status = 'closed'")
            await self._db.execute("UPDATE cases SET conversation_mode = 'persona' WHERE status = 'engaged'")
            await self._db.execute("UPDATE cases SET conversation_mode = 'assistance' "
                                   "WHERE victim_report = 1 AND status != 'closed'")  # a closed case stays closed
        async with self._db.execute("PRAGMA table_info(messages)") as cur:
            mcols = {r[1] for r in await cur.fetchall()}
        if "provenance" not in mcols:
            await self._db.execute("ALTER TABLE messages ADD COLUMN provenance TEXT NOT NULL DEFAULT 'channel'")
        if "source_timestamp" not in mcols:
            await self._db.execute("ALTER TABLE messages ADD COLUMN source_timestamp TEXT")
        if "received_chars" not in mcols:
            await self._db.execute("ALTER TABLE messages ADD COLUMN received_chars INTEGER NOT NULL DEFAULT 0")
        if "delivery" not in mcols:
            await self._db.execute("ALTER TABLE messages ADD COLUMN delivery TEXT NOT NULL DEFAULT ''")
        async with self._db.execute("PRAGMA user_version") as cur:
            version = (await cur.fetchone())[0]
        if "norm" not in cols or version < NORM_VERSION:
            async with self._db.execute("SELECT id, kind, value FROM intel_items") as cur:
                rows = await cur.fetchall()
            for rid, kind, value in rows:
                await self._db.execute("UPDATE intel_items SET norm=? WHERE id=?", (normalise(kind, value), rid))
        if version < NORM_VERSION:
            await self._db.execute(f"PRAGMA user_version={NORM_VERSION}")

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("Store.init() was not called")
        return self._db

    async def ping(self) -> bool:
        try:
            async with self.db.execute("SELECT 1") as cur:
                return (await cur.fetchone())[0] == 1
        except Exception:
            return False

    async def _write(self, sql: str, params: tuple = (), *, affected: bool = False) -> int:
        async with self._lock:
            try:
                async with self.db.execute(sql, params) as cur:
                    result = cur.rowcount if affected else cur.lastrowid
                await self.db.commit()
                return result
            except BaseException:
                # A rejected or cancelled statement can keep the single writer locked.
                await self.db.rollback()
                raise

    async def _all(self, sql: str, params: tuple = ()) -> list[dict]:
        async with self.db.execute(sql, params) as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def _one(self, sql: str, params: tuple = ()) -> Optional[dict]:
        async with self.db.execute(sql, params) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

    # ---------- cases ----------
    async def reserve_playground_request(self, digest: str, client_id: str, fingerprint: str,
                                         case_id: Optional[str], mode: str, scenario: str,
                                         before_turns: int, charge: bool) -> str:
        """The channel holds the session lock. Commit the command and any new case together before model work."""
        async with self._lock:
            try:
                if not case_id:
                    case_id, now = "c_" + secrets.token_hex(6), utc_now()
                    await self.db.execute(
                        "INSERT INTO cases(id,channel,external_id,status,created_at,updated_at,synthetic,imported) "
                        "VALUES (?, 'playground', ?, 'watching', ?, ?, 1, ?)",
                        (case_id, "playground:" + case_id, now, now, int(mode == "imported")))
                    await self.db.execute(
                        "INSERT INTO playground_cases(case_id,digest,mode,scenario) VALUES(?,?,?,?)",
                        (case_id, digest, mode, scenario))
                await self.db.execute(
                    "INSERT INTO playground_requests(case_id,digest,client_id,fingerprint,before_turns) "
                    "VALUES(?,?,?,?,?)", (case_id, digest, client_id, fingerprint, before_turns))
                if charge:
                    await self.db.execute("UPDATE playground_sessions SET attempts=attempts+1 WHERE digest=?",
                                          (digest,))
                await self.db.commit()
            except BaseException:
                await self.db.rollback()
                raise
        return case_id

    async def new_case(self, channel: str, external_id: str, *, synthetic: bool = False) -> dict:
        case_id = "c_" + secrets.token_hex(6)
        now = utc_now()
        await self._write(
            "INSERT INTO cases (id, channel, external_id, status, created_at, updated_at, synthetic) "
            "VALUES (?,?,?,?,?,?,?)", (case_id, channel, external_id, "watching", now, now, int(synthetic)))
        return await self.get_case(case_id)

    async def latest_detection(self, case_id: str) -> Optional[dict]:
        row = await self._one("SELECT data FROM events WHERE case_id=? AND type='scam.detected' ORDER BY id DESC LIMIT 1",
                              (case_id,))
        return json.loads(row["data"]) if row else None

    async def latest_case(self, channel: str, external_id: str) -> Optional[dict]:
        return await self._one(
            "SELECT * FROM cases WHERE channel=? AND external_id=? ORDER BY rowid DESC LIMIT 1",
            (channel, external_id))

    async def current_case(self, channel: str, external_id: str) -> Optional[dict]:
        """A closed latest session is a boundary, even if an older session was left open."""
        row = await self.latest_case(channel, external_id)
        return row if row and row["status"] != "closed" else None

    async def get_or_create_case(self, channel: str, external_id: str) -> dict:
        return await self.current_case(channel, external_id) or await self.new_case(channel, external_id)

    async def get_case(self, case_id: str) -> Optional[dict]:
        return await self._one("SELECT * FROM cases WHERE id=?", (case_id,))

    async def update_case(self, case_id: str, **fields) -> None:
        """Plain column update. The orchestrator changes state dimensions through commit_state; a caller that still
        writes only the legacy verdict or status (scripts, older tools) gets the matching v3 value with it, so the
        two never disagree."""
        bad = set(fields) - CASE_FIELDS
        if bad:
            raise ValueError(f"unknown case fields: {sorted(bad)}")
        if not fields:
            return
        if "verdict" in fields and "fraud_assessment" not in fields:
            fields["fraud_assessment"] = LEGACY_VERDICT_TO_FRAUD.get(fields["verdict"], "unknown")
        elif "fraud_assessment" in fields:
            fields["verdict"] = legacy_verdict(fields["fraud_assessment"])
        if "status" in fields and "conversation_mode" not in fields and fields["status"] in LEGACY_STATUS_TO_MODE:
            fields["conversation_mode"] = LEGACY_STATUS_TO_MODE[fields["status"]]
        cols = ", ".join(f"{k}=?" for k in fields)
        await self._write(f"UPDATE cases SET {cols}, updated_at=? WHERE id=?",
                          (*fields.values(), utc_now(), case_id))

    async def list_cases(self, limit: int = 100) -> list[dict]:
        return await self._all("SELECT * FROM cases ORDER BY updated_at DESC LIMIT ?", (limit,))

    # ---------- v3 session state (app/orchestrator/session.py) ----------
    async def commit_state(self, case_id: str, expected_revision: int, fields: dict,
                           transitions: list[dict]) -> bool:
        """One transaction: the case columns (v3 and legacy) and the case_transitions rows. False, with nothing
        written, when the stored decision_revision is not expected_revision (another writer got there first).
        Raises on a database error after rolling back."""
        bad = set(fields) - CASE_FIELDS
        if bad:
            raise ValueError(f"unknown case fields: {sorted(bad)}")
        now = utc_now()
        cols = ", ".join(f"{k}=?" for k in fields)
        async with self._lock:
            try:
                cur = await self.db.execute(
                    f"UPDATE cases SET {cols}, updated_at=? WHERE id=? AND decision_revision=?",
                    (*fields.values(), now, case_id, expected_revision))
                if cur.rowcount != 1:
                    await self.db.rollback()
                    return False
                for t in transitions:
                    await self.db.execute(
                        "INSERT INTO case_transitions (case_id, revision, dimension, from_value, to_value, "
                        "reason_code, explanation, source, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (case_id, t["revision"], t["dimension"], t["from_value"], t["to_value"], t["reason_code"],
                         t.get("explanation", ""), t.get("source", ""), t.get("ts") or now))
                await self.db.commit()
                return True
            except BaseException:
                await self.db.rollback()
                raise

    async def list_transitions(self, case_id: str, limit: int = 1000) -> list[dict]:
        return await self._all("SELECT * FROM case_transitions WHERE case_id=? ORDER BY id LIMIT ?", (case_id, limit))

    async def last_transition(self, case_id: str, dimension: str) -> Optional[dict]:
        return await self._one("SELECT * FROM case_transitions WHERE case_id=? AND dimension=? ORDER BY id DESC "
                               "LIMIT 1", (case_id, dimension))

    async def open_cases(self, limit: int = 200) -> list[dict]:
        """Cases whose conversation is not closed, most recently updated first."""
        return await self._all("SELECT * FROM cases WHERE status != 'closed' ORDER BY updated_at DESC LIMIT ?",
                               (limit,))

    @staticmethod
    def _analytics_cases(live_only: bool) -> str:
        return "WITH cases AS (SELECT * FROM main.cases WHERE synthetic=0) " if live_only else ""

    async def state_counts(self, *, live_only: bool = False) -> dict:
        """Cases per value of each v3 dimension in the dashboard's analytics scope."""
        rows = await self._all(
            self._analytics_cases(live_only) +
            "SELECT 'fraud' AS d, fraud_assessment AS v, COUNT(*) AS n FROM cases GROUP BY fraud_assessment "
            "UNION ALL SELECT 'mode', conversation_mode, COUNT(*) FROM cases GROUP BY conversation_mode "
            "UNION ALL SELECT 'interaction', interaction_type, COUNT(*) FROM cases GROUP BY interaction_type")
        out: dict = {"fraud": {}, "mode": {}, "interaction": {}}
        for r in rows:
            out[r["d"]][r["v"]] = r["n"]
        return out

    # ---------- dashboard (app/web/summary.py): fixed number of queries, whatever the number of cases ----------
    async def case_rows(self, limit: int = 100, before: Optional[tuple[str, str]] = None) -> list[dict]:
        """Newest cases first (updated_at, then id), each with its counts, in one query. before=(updated_at, id) of
        the last row already shown gives the next page; a case updated in the meantime moves to the first page."""
        where, params = ("WHERE (c.updated_at, c.id) < (?, ?) ", (*before, limit)) if before else ("", (limit,))
        return await self._all(
            "SELECT c.*, "
            "(SELECT COUNT(*) FROM messages m WHERE m.case_id = c.id AND m.role = 'scammer') AS turns, "
            "(SELECT COUNT(*) FROM messages m WHERE m.case_id = c.id) AS message_count, "
            f"(SELECT COUNT(*) FROM intel_items i {REVIEW_JOIN} WHERE i.case_id = c.id AND {SUPPORTED_ITEM} "
            "AND (i.kind != 'amount' OR supports_amount(i.value, (SELECT text FROM messages m WHERE m.id=i.message_id "
            "AND m.case_id=i.case_id AND m.role='scammer')))) AS intel_count, "
            "(SELECT MAX(m.ts) FROM messages m WHERE m.case_id = c.id) AS last_message_at "
            f"FROM cases c {where}ORDER BY c.updated_at DESC, c.id DESC LIMIT ?", params)

    async def dashboard_totals(self, reply_gap_s: float, *, live_only: bool = False) -> dict:
        """Live analytics exclude synthetic cases. The operator list still includes them.
        sender_replies counts sender messages answering a persona message the channel did not reject in a suspected or confirmed case outside assistance; reply_seconds adds the time from
        each such persona message to the answer, leaving out gaps over reply_gap_s (counted in long_gaps)."""
        scope = self._analytics_cases(live_only)
        cases = await self._one(
            scope + "SELECT (SELECT COUNT(*) FROM main.cases) AS listed_cases, "
            "(SELECT json_group_object(channel,n) FROM (SELECT channel, COUNT(*) AS n FROM cases "
            "GROUP BY channel)) AS channel_counts, "
            "(SELECT COUNT(*) FROM messages m JOIN cases c ON c.id=m.case_id "
            "WHERE c.channel='sms' AND m.role='scammer') AS incoming_sms, "
            "COALESCE(SUM(channel='call' AND status!='closed' AND transport_status IN ('connecting','live')),0) AS active_calls, "
            "(SELECT COUNT(DISTINCT case_id) FROM events JOIN cases c ON c.id=events.case_id WHERE type='case.summary' "
            "AND json_extract(data,'$.report') IS NOT NULL) AS available_reports, "
            "COUNT(*) AS cases, COALESCE(SUM(fraud_assessment = 'confirmed' AND victim_report=0), 0) AS confirmed_scams, "
            "COALESCE(SUM(fraud_assessment = 'suspected' AND victim_report=0), 0) AS suspected_scams, "
            "COALESCE(SUM(fraud_assessment = 'unknown' AND victim_report=0), 0) AS unknown, "
            "COALESCE(SUM(status != 'closed'), 0) AS active_conversations, "
            "COALESCE(SUM(status = 'closed'), 0) AS closed_conversations, "
            "COALESCE(SUM(fraud_assessment = 'legitimate' AND victim_report=0), 0) AS not_scam, COALESCE(SUM(victim_report = 1), 0) AS victim_reports, "
            "COALESCE(SUM(status = 'engaged' AND victim_report=0), 0) AS active_engagements, "
            "COALESCE(SUM(fraud_assessment IN ('unknown','needs_review') AND victim_report = 0 AND EXISTS (SELECT 1 FROM messages m "
            "WHERE m.case_id = cases.id AND m.role = 'scammer')), 0) AS needs_review FROM cases")
        intel = await self._one(
            scope + f"SELECT COALESCE(SUM({SUPPORTED_ITEM} AND c.fraud_assessment IN ('suspected','confirmed') AND c.victim_report=0 "
            "AND CASE WHEN i.kind='amount' THEN supports_amount(i.value, (SELECT text FROM messages m WHERE m.id=i.message_id "
            "AND m.case_id=i.case_id AND m.role='scammer')) ELSE 1 END), 0) AS identifiers_from_sender, "
            "COALESCE(SUM(i.grounded = 0 AND er.source_message_id IS NULL AND COALESCE(er.decision,'')!='rejected'), 0) AS model_only_suggestions "
            f"FROM intel_items i JOIN cases c ON c.id = i.case_id {REVIEW_JOIN}")
        replies = await self._one(
            (scope.rstrip() + ", " if scope else "WITH ") +
            "seq AS (SELECT m.role, m.ts, LAG(m.role) OVER w AS prev_role, LAG(m.ts) OVER w AS prev_ts, "
            "LAG(m.delivery) OVER w AS prev_delivery FROM messages m JOIN cases c ON c.id = m.case_id "
            "WHERE c.fraud_assessment IN ('suspected','confirmed') AND c.victim_report = 0 AND c.imported=0 WINDOW w AS (PARTITION BY m.case_id ORDER BY m.id)), "
            "gaps AS (SELECT (julianday(ts) - julianday(prev_ts)) * 86400.0 AS gap FROM seq "
            "WHERE role = 'scammer' AND prev_role = 'persona' AND prev_delivery != 'failed') "
            "SELECT COUNT(*) AS sender_replies, "
            "COALESCE(SUM(CASE WHEN gap >= 0 AND gap <= ? THEN gap ELSE 0 END), 0) AS reply_seconds, "
            "COALESCE(SUM(gap > ?), 0) AS long_gaps FROM gaps", (reply_gap_s, reply_gap_s))
        undelivered = await self._one(
            scope + "SELECT COUNT(*) AS n FROM messages m JOIN cases c ON c.id=m.case_id "
            "WHERE role = 'persona' AND delivery IN ('failed', 'unknown')")
        cases["channel_counts"] = json.loads(cases["channel_counts"])
        cases["telegram_conversations"] = cases["channel_counts"].get("telegram", 0)
        return {**cases, **intel, **replies, "undelivered_replies": undelivered["n"]}

    async def intel_for_cases(self, case_ids: list[str]) -> list[dict]:
        """intel_items rows of these cases with the case verdict and the extraction source (regex, persona,
        call_batch) from the intel.extracted events."""
        if not case_ids:
            return []
        marks = ",".join("?" * len(case_ids))
        from collections import defaultdict
        from app.evidence import annotate_intel, build_records, check_amounts, record_key

        rows = await self._all(
            "SELECT i.*, c.verdict, c.fraud_assessment, c.victim_report, er.decision, er.reviewer, er.note, er.created_at, "
            "er.source_message_id, er.corrected_value "
            f"FROM intel_items i JOIN cases c ON c.id=i.case_id {REVIEW_JOIN}"
            f"WHERE i.case_id IN ({marks}) ORDER BY i.id", tuple(case_ids))
        # One batch for the complete sender context, including later corrections and source events.
        context = await self._all(
            f"SELECT case_id, id, text, NULL AS data FROM messages WHERE role='scammer' AND case_id IN ({marks}) "
            f"UNION ALL SELECT case_id, id, NULL, data FROM events WHERE type='intel.extracted' "
            f"AND case_id IN ({marks}) ORDER BY id", tuple(case_ids + case_ids))
        messages, items, decisions = defaultdict(list), defaultdict(list), defaultdict(list)
        src = {}
        for row in context:
            cid = row["case_id"]
            if row["data"] is None:
                messages[cid].append({**row, "role": "scammer"})
            else:
                d = json.loads(row["data"])
                src.setdefault((cid, d.get("kind"), d.get("value")), d.get("source"))
        for row in rows:
            cid = row["case_id"]
            review = {k: row.pop(k) for k in ("decision", "reviewer", "note", "created_at",
                                               "corrected_value", "source_message_id")}
            if review["decision"]:
                key = record_key(row["kind"], row["value"])
                decisions[cid].append({**review, "kind": key[0], "norm": key[1], "value": row["value"]})
            row["source"] = src.get((cid, row["kind"], row["value"]))
            items[cid].append(row)
        result = []
        for cid, group in items.items():
            checked = check_amounts(group, messages[cid])
            records = build_records({**group[0], "id": cid}, messages[cid], checked, decisions[cid])
            result.extend(annotate_intel(checked, records))
        return sorted(result, key=lambda r: r["id"])

    async def recent_messages(self, limit: int) -> list[dict]:
        """The newest messages of all cases, oldest first."""
        rows = await self._all(
            "SELECT m.id, m.case_id, m.role, m.text, m.ts, m.delivery, m.received_chars, m.provenance, m.source_timestamp, c.channel, c.verdict, c.fraud_assessment, c.victim_report "
            "FROM messages m JOIN cases c ON c.id = m.case_id ORDER BY m.id DESC LIMIT ?", (limit,))
        return rows[::-1]

    async def message_times(self, role: str, since: str, limit: int, *, live_only: bool = False) -> list[str]:
        rows = await self._all(self._analytics_cases(live_only) +
                               "SELECT m.ts FROM messages m JOIN cases c ON m.case_id=c.id "
                               "WHERE m.role = ? AND m.ts >= ? ORDER BY m.id DESC LIMIT ?", (role, since, limit))
        return [r["ts"] for r in reversed(rows)]

    # ---------- messages ----------
    async def add_message(self, case_id: str, role: str, text: str, received_chars: Optional[int] = None,
                          delivery: str = "", *, provenance: str = "channel", source_timestamp: Optional[str] = None) -> int:
        """Keeps up to MAX_STORED_CHARS of the text. received_chars is the length that arrived (default: len(text));
        a stored text shorter than it is a truncated record, and exports say so. delivery (persona replies):
        pending until the channel reports sent, failed, unknown or returned; spoken for call audio."""
        from app.models import MAX_STORED_CHARS
        if role not in ("scammer", "persona"):
            raise ValueError("role must be scammer or persona")
        received = len(text) if received_chars is None else received_chars
        return await self._write(
            "INSERT INTO messages (case_id, role, text, ts, received_chars, delivery, provenance, source_timestamp) VALUES (?,?,?,?,?,?,?,?)",
            (case_id, role, text[:MAX_STORED_CHARS], utc_now(), max(received, 0), delivery, provenance, source_timestamp))

    async def set_delivery(self, message_id: int, delivery: str) -> None:
        await self._write("UPDATE messages SET delivery=? WHERE id=?", (delivery, message_id))

    async def recent_interaction(self, case_id: str, limit: int) -> tuple[list[dict], dict]:
        """Restore only recent speaker turns and the latest committed classifier metadata."""
        messages = await self._all(
            "SELECT role,text FROM messages WHERE case_id=? AND delivery != 'failed' ORDER BY id DESC LIMIT ?",
            (case_id, limit))
        rows = await self._all(
            "SELECT data FROM events WHERE case_id=? AND type='interaction.classified' ORDER BY id DESC LIMIT 1",
            (case_id,))
        return messages[::-1], json.loads(rows[0]["data"]) if rows else {}

    async def list_messages(self, case_id: str) -> list[dict]:
        return await self._all("SELECT * FROM messages WHERE case_id=? ORDER BY id", (case_id,))

    async def quiet_open_cases(self, before: str) -> list[dict]:
        """Cases that are not closed whose newest sender message is older than before (ISO time), with that
        message's time and text and the number of sender messages."""
        return await self._all(
            "SELECT c.id, c.channel, c.synthetic, m.ts AS last_ts, m.text AS last_text, "
            "(SELECT COUNT(*) FROM messages x WHERE x.case_id = c.id AND x.role = 'scammer') AS n "
            "FROM cases c JOIN messages m ON m.id = (SELECT MAX(y.id) FROM messages y "
            "WHERE y.case_id = c.id AND y.role = 'scammer') "
            "WHERE c.status != 'closed' AND m.ts < ? ORDER BY m.ts", (before,))

    async def count_messages(self, case_id: str, role: str) -> int:
        row = await self._one("SELECT COUNT(*) AS n FROM messages WHERE case_id=? AND role=?", (case_id, role))
        return int(row["n"])

    # ---------- intel ----------
    async def add_intel(self, case_id: str, kind: str, value: str, message_id: Optional[int],
                        grounded: bool = True, role: str = "unspecified") -> bool:
        """Stores the value as extracted plus its normalised form (field type = kind) for network matching.
        grounded: the value was found in a sender message (message_id). A model suggestion with no source message
        is stored with grounded=0 and upgraded in place when the sender later writes the value. role: what the
        sender used it for (app.evidence.infer_role). True when a row was added or upgraded."""
        from app.networks import normalise
        return await self._write(
            "INSERT INTO intel_items (case_id, kind, value, message_id, first_seen, norm, grounded, role) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(case_id, kind, value) DO UPDATE SET grounded=1, "
            "message_id=excluded.message_id, role=excluded.role "
            "WHERE intel_items.grounded=0 AND excluded.grounded=1",
            (case_id, kind, value, message_id, utc_now(), normalise(kind, value), 1 if grounded else 0, role),
            affected=True) == 1

    async def intel_identity(self, case_id: str, kind: str, value: str) -> dict:
        return await self._one("SELECT id, first_seen FROM intel_items WHERE case_id=? AND kind=? AND value=?",
                               (case_id, kind, value)) or {}

    async def list_intel(self, case_id: str) -> list[dict]:
        return await self._all("SELECT * FROM intel_items WHERE case_id=? ORDER BY id", (case_id,))

    async def network_rows(self, *, visitor_case: Optional[str] = None) -> list[dict]:
        """Every (field, normalised value) shared by 2 or more suspected or confirmed cases, joined with case facts.
        Cases that are legitimate or undecided never take part: sharing a website with a scam is not a link. A victim
        report never takes part either: the person who reported a loss is not a suspect."""
        scope = "c.channel != 'playground'"
        if visitor_case:
            scope = """c.channel='playground' AND c.synthetic=1 AND c.id IN
                        (SELECT case_id FROM playground_cases WHERE digest=
                         (SELECT digest FROM playground_cases WHERE case_id=?))"""
        return await self._all(
            "WITH eligible AS (SELECT i.case_id, i.kind, i.norm, i.first_seen, "
            "COALESCE(i.message_id,er.source_message_id) AS message_id, c.scam_type, c.created_at, c.fraud_assessment, c.channel, c.synthetic "
            f"FROM intel_items i JOIN cases c ON c.id = i.case_id {REVIEW_JOIN}"
            f"WHERE i.norm != '' AND {SUPPORTED_ITEM} AND c.fraud_assessment IN ('suspected','confirmed') AND c.victim_report = 0 AND {scope}) "
            "SELECT * FROM eligible WHERE (synthetic,kind,norm) IN ("
            "SELECT synthetic,kind,norm FROM eligible GROUP BY synthetic,kind,norm HAVING COUNT(DISTINCT case_id) >= 2)",
            (visitor_case,) if visitor_case else ())

    # ---------- events ----------
    async def add_event(self, event: Event) -> int:
        return await self._write(
            "INSERT INTO events (ts, case_id, channel, type, data) VALUES (?,?,?,?,?)",
            (event.ts, event.case_id, event.channel, event.type, json.dumps(event.data, ensure_ascii=False)))

    async def events_after(self, last_id: int, limit: int = 500) -> list[Event]:
        rows = await self._all("SELECT * FROM events WHERE id>? ORDER BY id LIMIT ?", (last_id, limit))
        return [Event(id=r["id"], ts=r["ts"], case_id=r["case_id"], channel=r["channel"], type=r["type"],
                      data=json.loads(r["data"])) for r in rows]

    async def events_for_case(self, case_id: str, limit: int = 1000) -> list[Event]:
        rows = await self._all("SELECT * FROM events WHERE case_id=? ORDER BY id LIMIT ?", (case_id, limit))
        return [Event(id=r["id"], ts=r["ts"], case_id=r["case_id"], channel=r["channel"], type=r["type"],
                      data=json.loads(r["data"])) for r in rows]

    async def extraction_events(self, case_id: str) -> list[Event]:
        rows = await self._all("SELECT * FROM events WHERE case_id=? AND type='intel.extracted' ORDER BY id", (case_id,))
        return [Event(**{**row, "data": json.loads(row["data"])}) for row in rows]

    async def report_events_after(self, case_id: str, cursor: int) -> list[Event]:
        rows = await self._all("SELECT * FROM events WHERE case_id=? AND type IN ('case.summary','intel.extracted','transcript.final') AND id>? ORDER BY id",
                               (case_id, cursor))
        return [Event(**{**row, "data": json.loads(row["data"])}) for row in rows]

    # ---------- human review ----------
    async def add_review(self, case_id: str, decision: str, note: str = "", reviewer: str = "") -> dict:
        rid = await self._write("INSERT INTO reviews (case_id, decision, note, reviewer, created_at) VALUES (?,?,?,?,?)",
                                (case_id, decision, note, reviewer, utc_now()))
        return await self._one("SELECT * FROM reviews WHERE id=?", (rid,))

    async def list_reviews(self, case_id: str) -> list[dict]:
        return await self._all("SELECT * FROM reviews WHERE case_id=? ORDER BY id", (case_id,))

    # ---------- evidence + idempotency ----------
    async def add_evidence(self, case_id: str, kind: str, path: str, sha256: str) -> None:
        await self._write("INSERT INTO evidence (case_id, kind, path, sha256, created_at) VALUES (?,?,?,?,?)",
                          (case_id, kind, path, sha256, utc_now()))

    async def list_evidence(self, case_id: str) -> list[dict]:
        return await self._all("SELECT * FROM evidence WHERE case_id=? ORDER BY id", (case_id,))

    async def mark_seen(self, key: str) -> bool:
        """True the first time a key is seen, False after (Telegram update_id, Twilio callbacks)."""
        return await self._write("INSERT OR IGNORE INTO seen_keys (key, ts) VALUES (?,?)", (key, utc_now()),
                                 affected=True) == 1
