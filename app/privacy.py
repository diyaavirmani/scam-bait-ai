"""Data protection helpers: redaction for secondary text, synthetic-case marking, audit records, training-reuse
policy and retention purge. docs/foundation/PRIVACY.md describes what is collected, stored and deleted.

Redaction here is for secondary text only (logs, error messages, export metadata). The case record keeps the
identifiers that are evidence (phone numbers, UPI IDs, accounts, links) unredacted on purpose; only OTP, PIN, CVV and
password values are masked before storage (app.persona.safety.redact_secrets, applied by the orchestrator).
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from app.models import utc_now
from app.persona.safety import redact_secrets

log = logging.getLogger(__name__)

CASE_ID_RE = re.compile(r"^c_[0-9a-f]{12}$")

# ---------------------------------------------------------------- redaction
# Credentials of a known shape first, so a token made of digits is not reported as a phone number.
_CREDENTIALS = (
    # header names as written in logs, dicts or JSON: Authorization: Basic x, 'x-api-key': 'x', "authorization"="x"
    (re.compile(r"(?i)\b(proxy-authorization|authorization)([\"']?\s*[:=]\s*[\"']?)"
                r"(?:(?:basic|bearer|token|digest)\s+)?[^\s,;\"']+"), r"\1\2<redacted>"),
    (re.compile(r"(?i)\b(x-api-key|x-twilio-signature|x-telegram-bot-api-secret-token)([\"']?\s*[:=]\s*[\"']?)"
                r"[^\s,;\"']+"), r"\1\2<redacted>"),
    (re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}"), "<redacted>"),  # Telegram bot token (also inside URLs)
    (re.compile(r"\b(?:sk|csk)-[A-Za-z0-9_-]{12,}"), "<redacted>"),  # OpenAI and Cerebras key shapes
    (re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{32}(?![0-9A-Za-z])"), "<redacted>"),  # Twilio auth token shape
)
# The value after a credential keyword. Runs after the OTP/PIN rule, which needs the words around a code intact:
# "my secret code is 4829" names a secret code, and the code is masked before "secret" takes the next word.
_KEYWORD_CREDENTIAL = (
    re.compile(r"(?i)\b(bearer|api[_-]?key|auth[_-]?token|access[_-]?token|token|secret)\b[\"']?\s*[:=]?\s*[\"']?"
               r"[^\s,;\"']+"), r"\1 <redacted>")
_ID_AT_RE = re.compile(r"\b[\w.+-]{1,64}@[\w.-]{2,64}\b")  # emails and UPI IDs
# case ids and ISO dates are kept; any other run of 7+ digits (spaces and dashes allowed) is masked: phone numbers,
# card numbers, Aadhaar-like 12-digit runs, bank accounts
_DIGITS_RE = re.compile(
    r"(?P<keep>\bc_[0-9a-f]{12}\b|\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?)"
    r"|(?<!\d)(?P<num>\+?\d[\d -]{5,}\d)(?!\d)")


def redact_text(text: str, *, keep_last: int = 4) -> str:
    """Mask credentials, authentication codes and identifiers in secondary text. Digit runs keep their last
    keep_last digits as <digits:NNNN>; emails and UPI IDs become <id@redacted>; credentials become <redacted>;
    OTP/PIN/CVV/password values become [redacted] (the same rule as the stored case record)."""
    if not text:
        return text or ""
    for pattern, repl in _CREDENTIALS:
        text = pattern.sub(repl, text)
    text, _ = redact_secrets(text)
    text = _KEYWORD_CREDENTIAL[0].sub(_KEYWORD_CREDENTIAL[1], text)
    text = _ID_AT_RE.sub("<id@redacted>", text)

    def _digits(m: re.Match) -> str:
        if m.group("keep"):
            return m.group("keep")
        digits = re.sub(r"\D", "", m.group("num"))
        return f"<digits:{digits[-keep_last:]}>" if keep_last > 0 else "<digits>"
    return _DIGITS_RE.sub(_digits, text)


def mask_phone(raw: Optional[str]) -> str:
    """A caller number with only its last 4 digits ("***1234"), as app.voice.state.mask_number shows it."""
    digits = re.sub(r"\D", "", raw or "")
    return "***" + digits[-4:] if len(digits) >= 4 else "***"


# ---------------------------------------------------------------- modes and policy
def current_settings():
    try:
        from app.runtime import get_runtime
        return get_runtime().settings
    except RuntimeError:
        from app.config import get_settings
        return get_settings()


def is_synthetic_mode(settings=None) -> bool:
    """True in APP_MODE=synthetic_demo: every case created now holds demo data and is marked synthetic."""
    return (settings or current_settings()).app_mode == "synthetic_demo"


def consent_metadata(settings=None) -> dict:
    """Consent configuration for workflows that need it. Consent prompts are channel specific in
    any channel; these values only record which notice a deployment says applies."""
    s = settings or current_settings()
    return {"consent_required": s.consent_required, "notice_version": s.consent_notice_version or None,
            "notice_url": s.consent_notice_url or None}


def training_reuse_allowed(case: dict, settings=None) -> bool:
    """Whether a case may be reused for training or evaluation sets. Off unless TRAINING_REUSE_ENABLED=1, and then
    only for synthetic cases: no per-case consent is collected, so real cases are never eligible in this build."""
    s = settings or current_settings()
    # Even in synthetic mode visitors can paste untrusted third-party material.
    return bool(s.training_reuse_enabled and case.get("synthetic") and case.get("channel") != "playground")


# ---------------------------------------------------------------- audit records
AUDIT_DDL = (
    "CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, "
    "action TEXT NOT NULL, case_id TEXT, actor TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{}')")
AUDIT_ACTIONS = ("case.reviewed", "evidence.reviewed", "case.deleted", "retention.purge")
MAX_ACTOR = 80


async def ensure_audit_table(store) -> None:
    await store._write(AUDIT_DDL)


async def audit(store, action: str, case_id: Optional[str] = None, actor: str = "", detail: Optional[dict] = None
                ) -> Optional[int]:
    """Append one audit record. The audit log outlives the cases it names (it holds ids, decisions and counts,
    never message text or identifiers). Never raises into the caller."""
    if action not in AUDIT_ACTIONS:
        raise ValueError(f"unknown audit action: {action}")
    try:
        await ensure_audit_table(store)
        return await store._write(
            "INSERT INTO audit_log (ts, action, case_id, actor, detail) VALUES (?,?,?,?,?)",
            (utc_now(), action, case_id, (actor or "")[:MAX_ACTOR], json.dumps(detail or {}, sort_keys=True)))
    except Exception as exc:
        log.error("audit record failed for %s (%s)", action, type(exc).__name__)
        return None


async def list_audit(store, case_id: Optional[str] = None, limit: int = 200) -> list[dict]:
    await ensure_audit_table(store)
    where, params = ("WHERE case_id=? ", (case_id, limit)) if case_id else ("", (limit,))
    rows = await store._all(f"SELECT * FROM audit_log {where}ORDER BY id DESC LIMIT ?", params)
    for r in rows:
        r["detail"] = json.loads(r["detail"] or "{}")
    return rows


# ---------------------------------------------------------------- store hooks
def install_store_hooks(store) -> None:
    """Wrap two Store methods on this instance (idempotent):
    - new_case: in synthetic_demo mode the new case is marked synthetic=1 (get_or_create_case goes through it);
    - add_review: every human review also writes an audit record (decision and whether a note was given)."""
    if getattr(store, "_privacy_hooks", False):
        return
    original_new_case, original_add_review = store.new_case, store.add_review

    async def new_case(channel: str, external_id: str) -> dict:
        case = await original_new_case(channel, external_id)
        if case and is_synthetic_mode():
            await store._write("UPDATE cases SET synthetic=1 WHERE id=?", (case["id"],))
            case = {**case, "synthetic": 1}
        return case

    async def add_review(case_id: str, decision: str, note: str = "", reviewer: str = "") -> dict:
        row = await original_add_review(case_id, decision, note, reviewer)
        await audit(store, "case.reviewed", case_id, actor=reviewer,
                    detail={"decision": decision, "note_given": bool(note), "review_id": (row or {}).get("id")})
        return row

    store.new_case, store.add_review = new_case, add_review
    store._privacy_hooks = True


# ---------------------------------------------------------------- retention and deletion
CASE_TABLES = ("playground_requests", "playground_cases", "sms_inbox", "messages", "intel_items", "events", "case_transitions", "usage_records", "campaign_members",
               "reviews", "evidence", "evidence_reviews")
Kind = Literal["all", "synthetic", "real"]


def _resolve(path: str | Path, base: Path) -> Optional[Path]:
    """A path as the app resolved it when it wrote the file: relative paths are relative to the app's directory."""
    try:
        p = Path(path).expanduser()
        return (p if p.is_absolute() else base / p).resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _inside(path: Optional[Path], roots: list[Path]) -> bool:
    return path is not None and any(path == r or r in path.parents for r in roots)


def select_cases(con: sqlite3.Connection, *, retention_days: Optional[int] = None, case_id: Optional[str] = None,
                 kind: Kind = "all") -> list[str]:
    """Ids of cases to delete: one case by id, or every case not updated for retention_days, optionally only
    synthetic or only real cases."""
    if kind not in ("all", "synthetic", "real"):
        raise ValueError("kind must be all, synthetic or real")
    cols = {r[1] for r in con.execute("PRAGMA table_info(cases)")}
    has_synthetic = "synthetic" in cols
    if kind == "synthetic" and not has_synthetic:
        return []
    clauses, params = [], []
    if case_id is not None:
        if not CASE_ID_RE.match(case_id):
            raise ValueError("bad case id")
        clauses.append("id=?")
        params.append(case_id)
    else:
        if retention_days is None or retention_days < 1:
            raise ValueError("retention_days must be at least 1")
        clauses.append("updated_at < ?")
        params.append((datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat())
    if kind != "all" and has_synthetic:
        clauses.append("synthetic=?")
        params.append(1 if kind == "synthetic" else 0)
    sql = "SELECT id FROM cases WHERE " + " AND ".join(clauses) + " ORDER BY updated_at, id"
    return [r[0] for r in con.execute(sql, params)]


def purge_cases(db_path: str, *, retention_days: Optional[int] = None, case_id: Optional[str] = None,
                kind: Kind = "all", dry_run: bool = True, export_dir: Optional[str] = None,
                report_dir: Optional[str] = None, base_dir: Optional[str] = None, actor: str = "") -> dict[str, Any]:
    """Delete expired (or one named) cases and everything derived from them: messages, intel, the case's events,
    transitions, usage rows, campaign memberships (and campaigns left empty), reviews, evidence reviews, evidence
    rows, evidence and report files, then the case row. Dry run by default: nothing changes and the counts say what
    would go. A real run writes one audit record. Run it with the app stopped (the app keeps per-case state in
    memory).

    Paths are resolved the way the app wrote them. base_dir is the directory the app runs in (default: the current
    directory); a relative export_dir, report_dir or stored evidence path is taken relative to it. export_dir
    defaults to the app's EXPORT_DIR and report_dir to REPORT_DIR.

    Rows are deleted and committed first, then the files the evidence rows point to and the case's folders. Files
    are removed only inside export_dir and report_dir; an evidence path outside them is left in place, counted in
    files_outside_roots and listed in kept_paths (in a dry run: what would be left), because once its row is gone no
    later purge can find it. The audit record holds the counts, not the paths."""
    from app.config import get_settings
    settings = get_settings()
    base = Path(base_dir).expanduser().resolve() if base_dir else Path.cwd()
    roots = [r for r in (_resolve(export_dir if export_dir is not None else settings.export_dir, base),
                         _resolve(report_dir if report_dir is not None else settings.report_dir, base)) if r is not None]
    # A misspelled database path must never create a new empty case store.
    mode = "ro" if dry_run else "rw"
    con = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=" + mode, uri=True)
    try:
        con.execute("PRAGMA foreign_keys=ON")
        ids = select_cases(con, retention_days=retention_days, case_id=case_id, kind=kind)
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        tables = [t for t in CASE_TABLES if t in have]
        rows: dict[str, int] = {t: 0 for t in tables}
        targets: list[Path] = []
        kept: list[str] = []
        for cid in ids:
            for table in tables:
                rows[table] += con.execute(f"SELECT COUNT(*) FROM {table} WHERE case_id=?", (cid,)).fetchone()[0]
            if "evidence" in have:
                for (stored,) in con.execute("SELECT path FROM evidence WHERE case_id=?", (cid,)):
                    resolved = _resolve(stored, base)
                    if _inside(resolved, roots):
                        targets.append(resolved)
                    else:
                        kept.append(str(resolved) if resolved is not None else str(stored))
        result: dict[str, Any] = {
            "dry_run": dry_run, "kind": kind, "retention_days": None if case_id else retention_days, "case_ids": ids,
            "rows": rows, "files_removed": 0, "folders_removed": 0, "files_outside_roots": len(kept),
            "kept_paths": kept, "file_errors": 0, "campaigns_removed": 0}
        if dry_run or not ids:
            return result
        for cid in ids:
            for table in tables:
                con.execute(f"DELETE FROM {table} WHERE case_id=?", (cid,))
            con.execute("DELETE FROM cases WHERE id=?", (cid,))
        if {"campaigns", "campaign_members"} <= have:
            result["campaigns_removed"] = con.execute(
                "DELETE FROM campaigns WHERE id NOT IN (SELECT campaign_id FROM campaign_members)").rowcount
        con.commit()
        for p in targets:
            try:
                if p.is_file():
                    p.unlink()
                    result["files_removed"] += 1
            except OSError:
                result["file_errors"] += 1
        for cid in ids:
            for folder in (root / cid for root in roots if CASE_ID_RE.match(cid)):
                if folder.is_dir():
                    try:
                        shutil.rmtree(folder)
                        result["folders_removed"] += 1
                    except OSError:
                        result["file_errors"] += 1
        con.execute(AUDIT_DDL)
        con.execute("INSERT INTO audit_log (ts, action, case_id, actor, detail) VALUES (?,?,?,?,?)",
                    (utc_now(), "case.deleted" if case_id else "retention.purge", case_id, (actor or "")[:MAX_ACTOR],
                     json.dumps({k: v for k, v in result.items() if k not in ("dry_run", "kept_paths")},
                                sort_keys=True)))
        con.commit()
        return result
    finally:
        con.close()


async def delete_playground_session(store, digest: str) -> None:
    """Purge a revoked visitor under its operation lock, without crossing case boundaries."""
    import asyncio
    from app.orchestrator import state
    from app.persona.memory import memory

    cases = await store._all(
        "SELECT c.id FROM cases c JOIN playground_cases p ON p.case_id=c.id "
        "WHERE p.digest=? AND c.channel='playground' AND c.synthetic=1", (digest,))
    ids = [row["id"] for row in cases]
    for cid in ids:
        st = state._states.get(cid)
        if st:
            st.termination_pending = "session_reset"
        work = [task for task in state._tasks if task.get_name() == "playground:" + cid]
        for task in work:
            task.cancel()
        await asyncio.gather(*work, return_exceptions=True)
        state._states.pop(cid, None)
        memory.forget(cid)

    async with store.snapshot():
        try:
            for cid in ids:
                for table in CASE_TABLES:
                    await store.db.execute(f"DELETE FROM {table} WHERE case_id=?", (cid,))
                await store.db.execute("DELETE FROM cases WHERE id=? AND channel='playground'", (cid,))
            await store.db.execute("DELETE FROM playground_sessions WHERE digest=?", (digest,))
            await store.db.commit()
        except BaseException:
            await store.db.rollback()
            raise

    # The public adapter returns in-memory exports. Only the report writer creates files.
    from app.runtime import get_runtime
    root = get_runtime().report_root.resolve()
    for cid in ids:
        folder = (root / cid).resolve()
        if folder.parent != root or folder.name != cid:
            continue
        for path in folder.glob("report_v*.json"):
            path.unlink(missing_ok=True)
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
