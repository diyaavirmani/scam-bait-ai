"""In-memory call state for the voice track: one-time stream tokens, per-call entries, the end-once guard.

One uvicorn worker (docs/CONTRACTS.md), so module-level dicts are the whole truth for live calls. Nothing grows for
ever: an ended call stays ENDED_TTL_S (late status callbacks still find it), then moves to a bounded LRU of
tombstones (call_sid -> case_id) so a callback after that is still recognised and never ends the call twice.
Entries that never got a bridge or a terminal callback are dropped after STALE_ENTRY_S. Expired tokens are pruned.

call.status data: {call_sid, status, transport, from_masked, detail}. status keeps the strings the dashboards read
(ringing, connecting, live, ended, error, plus Twilio's own CallStatus and StreamEvent values); transport is the
app.domain.TransportStatus value (created, connecting, live, disconnecting, ended, failed) or None when the status
does not change the transport (TRANSPORT_FOR_STATUS, documented in docs/foundation/VOICE_RELIABILITY.md).
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

from app import orchestrator
from app.models import Event
from app.runtime import get_runtime

if TYPE_CHECKING:
    from app.voice.gather import Session

log = logging.getLogger("scambait.voice")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


TOKEN_TTL_SECONDS = 120  # Twilio opens the stream a second or two after the webhook answers
TERMINAL_CALL_STATUSES = frozenset({"completed", "failed", "busy", "no-answer", "canceled"})
ENDED_TTL_S = _env_float("VOICE_ENDED_TTL_S", 600.0)
STALE_ENTRY_S = _env_float("VOICE_STALE_ENTRY_S", 3600.0)
TOMBSTONE_MAX = 1000
MAX_TOKENS = 5000

TRANSPORT_FOR_STATUS: dict[str, str] = {
    # our own statuses
    "ringing": "created", "connecting": "connecting", "live": "live", "disconnecting": "disconnecting",
    "ended": "ended",
    # Twilio CallStatus (/voice/status)
    "queued": "created", "initiated": "created", "completed": "ended", "canceled": "ended",
    "busy": "failed", "no-answer": "failed", "failed": "failed",
    # Twilio StreamEvent (/voice/stream-status)
    "stream-started": "connecting", "stream-stopped": "disconnecting",
}


@dataclass
class CallEntry:
    call_sid: str
    case_id: str
    from_masked: str
    stream_sid: Optional[str] = None
    duration_seconds: Optional[int] = None
    bridge_active: bool = False
    ended: bool = False
    finalized: bool = False
    failed: bool = False
    created_at: float = field(default_factory=time.monotonic)
    ended_at: Optional[float] = None
    gather: Optional[Session] = None


_calls: dict[str, CallEntry] = {}
_tokens: dict[str, tuple[str, float]] = {}  # token -> (call_sid, expires_at monotonic)
_ended: "OrderedDict[str, str]" = OrderedDict()  # tombstones: call_sid -> case_id, oldest first


def reset() -> None:
    """Tests only."""
    for entry in _calls.values():
        if entry.gather:
            entry.gather.stop()
    _calls.clear()
    _tokens.clear()
    _ended.clear()


def mask_number(raw: Optional[str]) -> str:
    """Keep only the last 4 digits of a phone number. Full numbers are never logged or emitted."""
    digits = re.sub(r"\D", "", raw or "")
    return "***" + digits[-4:] if len(digits) >= 4 else "***"


def remember_ended(call_sid: str, case_id: str = "") -> None:
    _ended[call_sid] = case_id
    _ended.move_to_end(call_sid)
    while len(_ended) > TOMBSTONE_MAX:
        _ended.popitem(last=False)


def sweep(now: Optional[float] = None) -> int:
    """Drop ended calls older than ENDED_TTL_S, stale never-bridged calls and expired tokens. Returns calls dropped."""
    now = time.monotonic() if now is None else now
    dropped = 0
    for sid, entry in list(_calls.items()):
        if entry.bridge_active:
            continue
        old_end = entry.ended and entry.ended_at is not None and now - entry.ended_at >= ENDED_TTL_S
        stale = not entry.ended and now - entry.created_at >= STALE_ENTRY_S
        if old_end or stale:
            del _calls[sid]
            remember_ended(sid, entry.case_id)
            dropped += 1
    for tok, (_, exp) in list(_tokens.items()):
        if exp < now:
            _tokens.pop(tok, None)
    return dropped


def register_call(call_sid: str, case_id: str, from_masked: str) -> CallEntry:
    sweep()
    entry = _calls.get(call_sid)
    if entry is None or entry.case_id != case_id:
        entry = CallEntry(call_sid=call_sid, case_id=case_id, from_masked=from_masked)
        _calls[call_sid] = entry
        _ended.pop(call_sid, None)
    return entry


def get_call(call_sid: str) -> Optional[CallEntry]:
    return _calls.get(call_sid)


def ended_case(call_sid: str) -> Optional[str]:
    """Return a swept case ID, an empty string for a pre-case terminal callback, or None."""
    return _ended.get(call_sid)


def counts() -> dict[str, int]:
    return {"calls": len(_calls), "tokens": len(_tokens), "tombstones": len(_ended)}


def issue_token(call_sid: str, ttl: float = TOKEN_TTL_SECONDS) -> str:
    now = time.monotonic()
    for tok, (_, exp) in list(_tokens.items()):
        if exp < now:
            _tokens.pop(tok, None)
    while len(_tokens) >= MAX_TOKENS:  # dicts keep insertion order: the oldest token goes first
        _tokens.pop(next(iter(_tokens)))
    token = secrets.token_urlsafe(24)
    _tokens[token] = (call_sid, now + ttl)
    return token


def consume_token(token: Optional[str], call_sid: Optional[str]) -> bool:
    """True once for a live token bound to this call_sid. Any presented token is burnt, match or not."""
    if not token or not call_sid:
        return False
    item = _tokens.pop(token, None)
    if item is None:
        return False
    bound_sid, expires_at = item
    return secrets.compare_digest(bound_sid, call_sid) and time.monotonic() <= expires_at


async def emit(event_type: str, case_id: Optional[str], data: dict) -> None:
    """Emit through the bus (app.events.emit). Never raises into the call path."""
    try:
        from app.events import emit as bus_emit
        await bus_emit(Event(case_id=case_id, channel="call", type=event_type, data=data))
    except Exception:
        log.exception("emit failed for type=%s", event_type)


async def emit_status(call_sid: str, status: str, detail: Optional[str] = None,
                      case_id: Optional[str] = None, from_masked: Optional[str] = None,
                      transport: Optional[str] = None, extra: Optional[dict[str, Any]] = None) -> None:
    entry = _calls.get(call_sid)
    if entry is not None:
        case_id = case_id or entry.case_id
        from_masked = from_masked or entry.from_masked
    else:
        case_id = case_id or _ended.get(call_sid)
    data: dict[str, Any] = {"call_sid": call_sid, "status": status,
                            "transport": transport or TRANSPORT_FOR_STATUS.get(status),
                            "from_masked": from_masked or "***", "detail": detail}
    if entry and entry.stream_sid:
        data["stream_sid"] = entry.stream_sid
    if entry and entry.duration_seconds is not None:
        data["duration_seconds"] = entry.duration_seconds
    if extra:
        data.update(extra)
    await emit("call.status", case_id, data)


def mark_failed(call_sid: str) -> None:
    """The transport failed (no GPT-Live, start timeout, bridge crash): the final status says failed."""
    entry = _calls.get(call_sid)
    if entry is not None:
        entry.failed = True


async def _finalize(entry: CallEntry) -> None:
    """A failed state commit can return normally. Verify it and allow one bounded retry."""
    lookup = getattr(get_runtime().store, "get_case", None)
    for attempt in (1, 2):
        try:
            if entry.gather and entry.gather.reason:
                await orchestrator.end_call(entry.case_id, failed=entry.failed, reason=entry.gather.reason)
            elif entry.failed:
                await orchestrator.end_call(entry.case_id, failed=True)
            else:
                await orchestrator.end_call(entry.case_id)
            if lookup:
                row = await lookup(entry.case_id)
                if row and (row["status"] != "closed" or row["transport_status"] not in ("ended", "failed")):
                    raise RuntimeError("call closure was not committed")
            entry.finalized = True
            return
        except Exception:
            if attempt == 2:
                raise
            log.warning("retrying uncommitted call closure for %s", entry.case_id)


async def finish_call(call_sid: str, metrics: Optional[dict[str, Any]] = None) -> bool:
    """Seal the physical stream once. Only the first caller runs the idempotent investigation close."""
    entry = _calls.get(call_sid)
    if entry is None or entry.ended:
        return False
    if entry.failed:
        get_runtime().channels.call(call_sid, "failed")
    entry.ended = True  # set before any await so concurrent callers return at once
    if entry.gather:
        entry.gather.stop()
    for token, (sid, _) in list(_tokens.items()):
        if call_sid == sid:
            del _tokens[token]
    entry.ended_at = time.monotonic()
    try:
        await _finalize(entry)
    except asyncio.CancelledError:
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise  # this task itself is being cancelled
        # end_call's own closing work was cancelled (a shutdown cancels background tasks): the case stays open for
        # a later end_call, and this call's clean-up below still runs
        log.warning("end_call work was cancelled for call %s", call_sid)
        await emit_status(call_sid, "error", detail="end_call cancelled")
    except Exception as exc:
        log.exception("end_call failed for call %s", call_sid)
        await emit_status(call_sid, "error", detail=f"end_call failed: {type(exc).__name__}")
    finally:
        if not entry.finalized and _calls.get(call_sid) is entry:
            # A later signed terminal callback can now recover the persisted open case.
            del _calls[call_sid]
            remember_ended(call_sid, entry.case_id)
    extra = {"metrics": metrics} if metrics else {}
    if not entry.finalized:
        extra["finalization_pending"] = True
    await emit_status(call_sid, "ended", transport="failed" if entry.failed else "ended",
                      extra=extra)
    entry.ended_at = time.monotonic()
    sweep()
    return True


async def recover_interrupted_calls() -> int:
    """Run once at single-worker startup, before accepting traffic. A WebSocket cannot survive a restart.

    Preserve an already observed terminal outcome. Otherwise record the interrupted transport as failed.
    No caller audio or text is replayed and the normal end_call path owns reports and campaign matching.
    """
    rt = get_runtime()
    if rt.settings.app_mode == "synthetic_demo":
        return 0
    rows = await rt.store._all(
        "SELECT c.id, c.external_id, c.transport_status, "
        "(SELECT json_extract(data, '$.transport') FROM events WHERE case_id=c.id AND type='call.status' "
        "AND json_extract(data, '$.transport') IN ('ended','failed') ORDER BY id LIMIT 1) AS terminal "
        "FROM cases c WHERE channel='call' AND imported=0 AND external_id LIKE 'call:%' "
        "AND (synthetic=0 OR EXISTS (SELECT 1 FROM events e WHERE e.case_id=c.id AND e.type='call.status' "
        "AND json_extract(e.data, '$.practice')=1)) "
        "AND (status!='closed' OR transport_status IN ('created','connecting','live','disconnecting'))")
    recovered = 0
    for row in rows:
        sid = row["external_id"].removeprefix("call:")
        if not sid or sid in _calls:
            continue
        entry = register_call(sid, row["id"], "***")
        transport = row["transport_status"]
        entry.failed = (transport if transport in ("ended", "failed") else row["terminal"]) != "ended"
        await finish_call(sid)
        recovered += int(entry.finalized)
    return recovered
