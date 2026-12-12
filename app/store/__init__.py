"""SQLite store: WAL, one aiosqlite connection that is the only writer (C-01). Schema in docs/CONTRACTS.md."""
from __future__ import annotations

import asyncio
import json
import secrets
from typing import Optional

import aiosqlite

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
CREATE TABLE IF NOT EXISTS seen_keys (key TEXT PRIMARY KEY, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id), decision TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', reviewer TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_case ON reviews(case_id, id);
"""

CASE_FIELDS = {"channel", "external_id", "status", "scam_type", "verdict", "summary", "victim_report", "review_status"}
NORM_VERSION = 2  # 2: links on shared platforms keep their query; bare shared hosts never link


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        self._db: Optional[aiosqlite.Connection] = None
        self._lock = asyncio.Lock()  # one write at a time on the one connection

    async def init(self) -> None:
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.execute("PRAGMA synchronous=NORMAL")
        await self._db.execute("PRAGMA busy_timeout=5000")
        await self._db.execute("PRAGMA foreign_keys=ON")
        await self._db.executescript(SCHEMA)
        await self._migrate()
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_intel_norm ON intel_items(kind, norm)")
        await self._db.commit()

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
        async with self._db.execute("PRAGMA table_info(cases)") as cur:
            ccols = {r[1] for r in await cur.fetchall()}
        if "victim_report" not in ccols:
            await self._db.execute("ALTER TABLE cases ADD COLUMN victim_report INTEGER NOT NULL DEFAULT 0")
        if "review_status" not in ccols:
            await self._db.execute("ALTER TABLE cases ADD COLUMN review_status TEXT NOT NULL DEFAULT ''")
        async with self._db.execute("PRAGMA table_info(messages)") as cur:
            mcols = {r[1] for r in await cur.fetchall()}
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

    async def _write(self, sql: str, params: tuple = ()) -> int:
        async with self._lock:
            cur = await self.db.execute(sql, params)
            await self.db.commit()
            return cur.lastrowid

    async def _all(self, sql: str, params: tuple = ()) -> list[dict]:
        async with self.db.execute(sql, params) as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def _one(self, sql: str, params: tuple = ()) -> Optional[dict]:
        async with self.db.execute(sql, params) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

    # ---------- cases ----------
    async def new_case(self, channel: str, external_id: str) -> dict:
        case_id = "c_" + secrets.token_hex(6)
        now = utc_now()
        await self._write(
            "INSERT INTO cases (id, channel, external_id, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (case_id, channel, external_id, "watching", now, now))
        return await self.get_case(case_id)

    async def get_or_create_case(self, channel: str, external_id: str) -> dict:
        """The newest case for this external id that is not closed, or a new one."""
        row = await self._one(
            "SELECT * FROM cases WHERE external_id=? AND status!='closed' ORDER BY created_at DESC LIMIT 1",
            (external_id,))
        return row or await self.new_case(channel, external_id)

    async def get_case(self, case_id: str) -> Optional[dict]:
        return await self._one("SELECT * FROM cases WHERE id=?", (case_id,))

    async def update_case(self, case_id: str, **fields) -> None:
        bad = set(fields) - CASE_FIELDS
        if bad:
            raise ValueError(f"unknown case fields: {sorted(bad)}")
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        await self._write(f"UPDATE cases SET {cols}, updated_at=? WHERE id=?",
                          (*fields.values(), utc_now(), case_id))

    async def list_cases(self, limit: int = 100) -> list[dict]:
        return await self._all("SELECT * FROM cases ORDER BY updated_at DESC LIMIT ?", (limit,))

    # ---------- dashboard (app/web/summary.py): fixed number of queries, whatever the number of cases ----------
    async def case_rows(self, limit: int = 100, before: Optional[tuple[str, str]] = None) -> list[dict]:
        """Newest cases first (updated_at, then id), each with its counts, in one query. before=(updated_at, id) of
        the last row already shown gives the next page; a case updated in the meantime moves to the first page."""
        where, params = ("WHERE (c.updated_at, c.id) < (?, ?) ", (*before, limit)) if before else ("", (limit,))
        return await self._all(
            "SELECT c.*, "
            "(SELECT COUNT(*) FROM messages m WHERE m.case_id = c.id AND m.role = 'scammer') AS turns, "
            "(SELECT COUNT(*) FROM messages m WHERE m.case_id = c.id) AS message_count, "
            "(SELECT COUNT(*) FROM intel_items i WHERE i.case_id = c.id AND i.grounded = 1) AS intel_count, "
            "(SELECT MAX(m.ts) FROM messages m WHERE m.case_id = c.id) AS last_message_at "
            f"FROM cases c {where}ORDER BY c.updated_at DESC, c.id DESC LIMIT ?", params)

    async def dashboard_totals(self, reply_gap_s: float) -> dict:
        """Counts over every case. sender_replies: sender messages that answered a persona message (one the channel
        did not reject) in a confirmed scam case that is not a victim report; reply_seconds adds the time from
        each such persona message to the answer, leaving out gaps over reply_gap_s (counted in long_gaps)."""
        cases = await self._one(
            "SELECT COUNT(*) AS cases, COALESCE(SUM(verdict = 'scam'), 0) AS confirmed_scams, "
            "COALESCE(SUM(verdict = 'not_scam'), 0) AS not_scam, COALESCE(SUM(victim_report = 1), 0) AS victim_reports, "
            "COALESCE(SUM(status = 'engaged'), 0) AS active_engagements, "
            "COALESCE(SUM(verdict = 'unknown' AND victim_report = 0 AND EXISTS (SELECT 1 FROM messages m "
            "WHERE m.case_id = cases.id AND m.role = 'scammer')), 0) AS needs_review FROM cases")
        intel = await self._one(
            "SELECT COALESCE(SUM(i.grounded = 1 AND c.verdict = 'scam'), 0) AS identifiers_from_sender, "
            "COALESCE(SUM(i.grounded = 0), 0) AS model_only_suggestions "
            "FROM intel_items i JOIN cases c ON c.id = i.case_id")
        replies = await self._one(
            "WITH seq AS (SELECT m.role, m.ts, LAG(m.role) OVER w AS prev_role, LAG(m.ts) OVER w AS prev_ts, "
            "LAG(m.delivery) OVER w AS prev_delivery FROM messages m JOIN cases c ON c.id = m.case_id "
            "WHERE c.verdict = 'scam' AND c.victim_report = 0 WINDOW w AS (PARTITION BY m.case_id ORDER BY m.id)), "
            "gaps AS (SELECT (julianday(ts) - julianday(prev_ts)) * 86400.0 AS gap FROM seq "
            "WHERE role = 'scammer' AND prev_role = 'persona' AND prev_delivery != 'failed') "
            "SELECT COUNT(*) AS sender_replies, "
            "COALESCE(SUM(CASE WHEN gap >= 0 AND gap <= ? THEN gap ELSE 0 END), 0) AS reply_seconds, "
            "COALESCE(SUM(gap > ?), 0) AS long_gaps FROM gaps", (reply_gap_s, reply_gap_s))
        undelivered = await self._one(
            "SELECT COUNT(*) AS n FROM messages WHERE role = 'persona' AND delivery IN ('failed', 'unknown')")
        return {**cases, **intel, **replies, "undelivered_replies": undelivered["n"]}

    async def intel_for_cases(self, case_ids: list[str]) -> list[dict]:
        """intel_items rows of these cases with the case verdict and the extraction source (regex, persona,
        call_batch) from the intel.extracted events."""
        if not case_ids:
            return []
        marks = ",".join("?" * len(case_ids))
        rows = await self._all(
            f"SELECT i.*, c.verdict FROM intel_items i JOIN cases c ON c.id = i.case_id "
            f"WHERE i.case_id IN ({marks}) ORDER BY i.id", tuple(case_ids))
        events = await self._all(
            f"SELECT case_id, data FROM events WHERE type = 'intel.extracted' AND case_id IN ({marks}) ORDER BY id",
            tuple(case_ids))
        src: dict = {}
        for e in events:
            d = json.loads(e["data"])
            src.setdefault((e["case_id"], d.get("kind"), d.get("value")), d.get("source"))
        return [{**r, "source": src.get((r["case_id"], r["kind"], r["value"]))} for r in rows]

    async def recent_messages(self, limit: int) -> list[dict]:
        """The newest messages of all cases, oldest first."""
        rows = await self._all(
            "SELECT m.id, m.case_id, m.role, m.text, m.ts, m.delivery, m.received_chars, c.channel, c.verdict "
            "FROM messages m JOIN cases c ON c.id = m.case_id ORDER BY m.id DESC LIMIT ?", (limit,))
        return rows[::-1]

    async def message_times(self, role: str, since: str, limit: int) -> list[str]:
        rows = await self._all("SELECT ts FROM messages WHERE role = ? AND ts >= ? ORDER BY id DESC LIMIT ?",
                               (role, since, limit))
        return [r["ts"] for r in reversed(rows)]

    # ---------- messages ----------
    async def add_message(self, case_id: str, role: str, text: str, received_chars: Optional[int] = None,
                          delivery: str = "") -> int:
        """Keeps up to MAX_STORED_CHARS of the text. received_chars is the length that arrived (default: len(text));
        a stored text shorter than it is a truncated record, and exports say so. delivery (persona replies):
        pending until the channel reports sent, failed, unknown or returned; spoken for call audio."""
        from app.models import MAX_STORED_CHARS
        if role not in ("scammer", "persona"):
            raise ValueError("role must be scammer or persona")
        received = len(text) if received_chars is None else received_chars
        return await self._write(
            "INSERT INTO messages (case_id, role, text, ts, received_chars, delivery) VALUES (?,?,?,?,?,?)",
            (case_id, role, text[:MAX_STORED_CHARS], utc_now(), max(received, 0), delivery))

    async def set_delivery(self, message_id: int, delivery: str) -> None:
        await self._write("UPDATE messages SET delivery=? WHERE id=?", (delivery, message_id))

    async def list_messages(self, case_id: str) -> list[dict]:
        return await self._all("SELECT * FROM messages WHERE case_id=? ORDER BY id", (case_id,))

    async def quiet_open_cases(self, before: str) -> list[dict]:
        """Cases that are not closed whose newest sender message is older than before (ISO time), with that
        message's time and text and the number of sender messages."""
        return await self._all(
            "SELECT c.id, c.channel, m.ts AS last_ts, m.text AS last_text, "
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
        async with self._lock:
            cur = await self.db.execute(
                "INSERT INTO intel_items (case_id, kind, value, message_id, first_seen, norm, grounded, role) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(case_id, kind, value) DO UPDATE SET grounded=1, "
                "message_id=excluded.message_id, role=excluded.role "
                "WHERE intel_items.grounded=0 AND excluded.grounded=1",
                (case_id, kind, value, message_id, utc_now(), normalise(kind, value), 1 if grounded else 0, role))
            await self.db.commit()
            return cur.rowcount == 1

    async def list_intel(self, case_id: str) -> list[dict]:
        return await self._all("SELECT * FROM intel_items WHERE case_id=? ORDER BY id", (case_id,))

    async def network_rows(self) -> list[dict]:
        """Every (field, normalised value) shared by 2 or more confirmed scam cases, joined with case facts.
        Cases that are legitimate or undecided never take part: sharing a website with a scam is not a link."""
        return await self._all(
            "WITH eligible AS (SELECT i.case_id, i.kind, i.norm, i.first_seen, i.message_id, c.scam_type, "
            "c.created_at FROM intel_items i JOIN cases c ON c.id = i.case_id "
            "WHERE i.norm != '' AND i.grounded = 1 AND c.verdict = 'scam') "
            "SELECT * FROM eligible WHERE (kind, norm) IN ("
            "SELECT kind, norm FROM eligible GROUP BY kind, norm HAVING COUNT(DISTINCT case_id) >= 2)")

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
        async with self._lock:
            cur = await self.db.execute("INSERT OR IGNORE INTO seen_keys (key, ts) VALUES (?,?)", (key, utc_now()))
            await self.db.commit()
            return cur.rowcount == 1
