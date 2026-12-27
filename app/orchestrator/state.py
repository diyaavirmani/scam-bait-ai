"""In-process case state: the CaseState registry, committing state changes (store first, events after), the live
call listeners, and bounded eviction of finished cases.

commit() is the only place that changes a dimension. Under the per-case state lock it builds the plan against the
committed snapshot, validates every change with app.orchestrator.session (an invalid change is logged with reason
invalid_transition and dropped), writes the v3 and legacy columns and the case_transitions rows in one store
transaction, and only then updates memory, emits one case.state event per transition and notifies call listeners
of a mode change. A failed write changes nothing in memory and emits nothing. The commit runs to the end even when
its caller is cancelled (shielded): what the store holds, memory, the case.state events and the listeners never
disagree because a request was torn down halfway.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Union

from app.domain import InteractionAssessment, TurnObservation, legacy_verdict
from app.models import MAX_TEXT_CHARS, Event, utc_now
from app.orchestrator import session
from app.orchestrator.policy import BASIS_BY_REASON, Plan
from app.orchestrator.session import Change, Snapshot
from app.persona.memory import memory
from app.runtime import get_runtime

log = logging.getLogger("app.orchestrator")

MAX_OBSERVATIONS = 200
STATE_GRACE_S = 120.0  # a closed case's state stays this long after its work finished, for late callbacks
MAX_STATES = 2000  # above this, idle states are evicted least recently used first
IDLE_EVICT_S = 600.0  # an open state untouched this long may be evicted when over MAX_STATES (rebuilt on use)
EVICT_EVERY_S = 30.0
EVICTED_MEMO = 4096  # closed case ids remembered after eviction, so current_mode() still says closed

# set while handle_call_transcript runs for a case, so end_call called from inside it does not wait for itself
in_transcript: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("in_transcript", default=None)
# set inside end_call's closing work, so an end_call from inside it (a listener told "closed") returns at once
in_end_call: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("in_end_call", default=None)


@dataclass
class CaseState:
    """Typed in-memory case state; every field is declared (ST-01). The committed dimensions live in snap; the
    legacy views (status, verdict, closed, confirmed) are derived from it and never stored separately."""
    case_id: str
    last_language: str = ""  # the sender's last detected language, kept for messages without a signal
    channel: str = "api"
    snap: Snapshot = field(default_factory=Snapshot)
    basis: str = "none"  # how the fraud value was reached (app.orchestrator.policy.BASIS_BY_REASON)
    scam_type: str = "unknown"
    scammer_count: int = 0
    last_recheck_at: int = 0
    summary: str = ""
    decisions_available: bool = True
    degraded_count: int = 0
    still_scam_false: bool = False
    legit_close: bool = False
    recheck_running: bool = False
    recheck_task: Optional[asyncio.Task] = None
    reply_task: Optional[asyncio.Task] = None  # cancellable model work, never the inbound request
    intel_kinds: set = field(default_factory=set)
    last_scammer_mid: int = 0
    answered_upto: int = 0
    termination_pending: str = ""
    moderation_flagged: bool = False
    assistance_intent: str = ""
    corrected_loss: bool = False
    assist_latch: str = ""  # reason for protection even if committing the assistance transition failed
    loss_claim_pending: str = ""  # reason for the guidance needed by the turn that answers this burst
    loss_claims: int = 0  # disputed loss claims answered with the guidance text
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # one chat turn at a time
    state_lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # one state commit at a time (short)
    # versioned detector decisions
    dispatch_seq: int = 0
    applied_final_seq: int = 0  # newest final detector result that changed the case
    applied_provisional_seq: int = 0  # newest provisional detector result that changed the case
    closed_seq: Optional[int] = None
    mode_rev: int = 0
    # calls
    call_lines: list = field(default_factory=list)  # [(speaker, text)] not yet covered by a batch
    call_batch_task: Optional[asyncio.Task] = None
    last_batch_at: Optional[float] = None  # monotonic time of the last batch; None: no batch yet (due at once)
    caller_turns: int = 0
    gather_limit: int = 0  # only set by the signed, consented turn-based voice adapter
    fictional_practice: bool = False
    call_ended: bool = False  # end_call sealed the call: later lines are stored, never investigated
    end_task: Optional[asyncio.Task] = None  # end_call's closing work (survives a cancelled caller)
    call_end_done: bool = False  # end_call finished: case closed and transport ended
    last_nudge: str = ""
    decision_tasks: set = field(default_factory=set)  # in-flight per-utterance Decisions checks
    context_batch_requested: bool = False
    decisions_used: int = 0
    last_decided_text: str = ""
    last_prefilter: float = 0.0
    inflight: int = 0  # handle_call_transcript calls running for this case
    idle: asyncio.Event = field(default_factory=asyncio.Event)
    observations: list[TurnObservation] = field(default_factory=list)
    assessment: Optional[InteractionAssessment] = None
    last_persona_end_ms: Optional[int] = None
    report_scheduled: bool = False
    unreported_lines: int = 0  # lines stored after the close that no report covers yet
    late_report_pending: bool = False
    closed_at: Optional[float] = None
    last_used: float = field(default_factory=time.monotonic)

    def __post_init__(self) -> None:
        self.idle.set()

    @property
    def closed(self) -> bool:
        return self.snap.mode == "closed"

    @property
    def status(self) -> str:
        return session.legacy_status(self.snap)

    @property
    def verdict(self) -> str:
        return legacy_verdict(self.snap.fraud)

    @property
    def confirmed(self) -> bool:
        return self.snap.fraud in session.ENGAGEABLE_FRAUD

    @property
    def victim_report(self) -> bool:
        return self.snap.victim

    @property
    def review(self) -> str:
        """The latest review decision as stored in reviews.decision ("" when none)."""
        return session.REVIEW_STATE_TO_DECISION.get(self.snap.review, "")

    def next_seq(self) -> int:
        self.dispatch_seq += 1
        return self.dispatch_seq


_states: dict[str, CaseState] = {}
_tasks: set = set()
_call_listeners: dict[str, list] = {}
_evicted_closed: "OrderedDict[str, None]" = OrderedDict()
_counters = {"invalid_transitions": 0, "commit_failures": 0, "evicted": 0}
_last_evict = [0.0]


def spawn(coro) -> asyncio.Task:
    """Background task that is kept referenced and never raises into the event loop."""
    async def runner():
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("background task failed")
    t = asyncio.create_task(runner())
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return t


async def emit(st: CaseState, type_: str, data: dict) -> None:
    try:
        from app.events import emit as bus_emit
        await bus_emit(Event(case_id=st.case_id, channel=st.channel, type=type_, data=data))
    except Exception:
        log.exception("emit %s failed", type_)


# ---------- loading ----------
async def get_state(case_id: str, channel: str) -> CaseState:
    st = _states.get(case_id)
    if st is not None:
        st.last_used = time.monotonic()
        return st
    if time.monotonic() - _last_evict[0] >= EVICT_EVERY_S or len(_states) >= MAX_STATES:
        evict_states()
    st = CaseState(case_id=case_id, channel=channel)
    try:
        await _load(st)
    except Exception:
        log.exception("case state load failed for %s", case_id)
    return _states.setdefault(case_id, st)


async def _load(st: CaseState) -> None:
    store = get_runtime().store
    case = await store.get_case(st.case_id)
    if case:
        st.snap = session.snapshot_from_row(case)
        st.scam_type = case.get("scam_type") or "unknown"
        st.summary = case.get("summary") or ""
        if case.get("channel") in ("telegram", "sms", "api", "call", "playground"):
            st.channel = case["channel"]
        if st.closed:
            st.closed_at = time.monotonic()
            st.call_ended = st.channel == "call"
            st.call_end_done = st.call_ended and st.snap.transport in ("ended", "failed")
        last = getattr(store, "last_transition", None)
        row = await last(st.case_id, "fraud") if last else None
        st.basis = _basis_from(row, st.snap.fraud)
    st.scammer_count = await store.count_messages(st.case_id, "scammer")
    if st.scammer_count and not st.closed and hasattr(store, "recent_interaction"):
        lines, previous = await store.recent_interaction(st.case_id, MAX_OBSERVATIONS)
        st.observations = [TurnObservation(role="caller" if m["role"] == "scammer" else "persona",
                                           text=m["text"][:MAX_TEXT_CHARS]) for m in lines]
        if previous and previous.get("interaction_type") == st.snap.interaction:
            st.assessment = InteractionAssessment.model_validate(previous)
            if st.snap.current_interaction == "unknown":
                st.snap = st.snap.with_(current_interaction=st.assessment.current_interaction_type)
        if st.channel == "call":
            st.caller_turns = st.scammer_count
    st.last_recheck_at = st.scammer_count
    st.intel_kinds = {i["kind"] for i in await store.list_intel(st.case_id) if i.get("grounded", 1)}


def _basis_from(row: Optional[dict], fraud: str) -> str:
    if row:
        code = row.get("reason_code") or ""
        return "reviewer" if code.startswith("reviewer_") else BASIS_BY_REASON.get(code, "none")
    return "final" if fraud in ("suspected", "legitimate") else "none"  # migrated rows: a stored verdict


def reset() -> None:
    _states.clear()
    _evicted_closed.clear()


# ---------- committing ----------
Builder = Callable[[CaseState], Plan]
_MODE_CAUSE = {"persona": "engagement_allowed", "neutral": "engagement_withdrawn",
               "automated_observation": "automated_segment", "assistance": "victim_report"}


def _rows(st: CaseState, plan: Plan, source: str, reconcile: bool) -> tuple[list[dict], Snapshot]:
    """Validate the plan against the committed snapshot; returns the transition rows and the new snapshot."""
    snap = st.snap.with_(**plan.updates) if plan.updates else st.snap
    accepted: list[tuple[Change, str, str]] = []
    for ch in plan.changes:
        frm = getattr(snap, ch.dimension, None)
        if frm == ch.to:
            continue
        why = session.check(ch, snap, source)
        if why:
            _counters["invalid_transitions"] += 1
            log.warning("invalid_transition on %s: %s %s -> %s (%s, %s): %s", st.case_id, ch.dimension, frm, ch.to,
                        ch.reason_code, source, why)
            continue
        snap = snap.with_(**{ch.dimension: ch.to})
        accepted.append((ch, frm, source))
    if reconcile and snap.mode != "closed":
        cause = accepted[-1][0] if accepted else None
        for mode in session.mode_path(snap.mode, session.desired_mode(snap)):
            reason = cause.reason_code if cause else _MODE_CAUSE.get(mode, "mode_policy")
            expl = (f"mode follows {cause.dimension} {cause.to}" if cause else "mode follows the session state")
            ch = Change("mode", mode, reason, expl)
            why = session.check(ch, snap, "orchestrator")
            if why:
                _counters["invalid_transitions"] += 1
                log.warning("invalid_transition on %s: mode %s -> %s: %s", st.case_id, snap.mode, mode, why)
                break
            accepted.append((ch, snap.mode, "orchestrator"))
            snap = snap.with_(mode=mode)
    revision, rows, ts = st.snap.revision, [], utc_now()
    for ch, frm, src in accepted:
        revision += 1
        rows.append({"case_id": st.case_id, "revision": revision, "dimension": ch.dimension, "from_value": frm,
                     "to_value": ch.to, "reason_code": ch.reason_code, "explanation": ch.explanation[:300],
                     "source": src, "ts": ts})
    return rows, snap.with_(revision=revision)


def _apply_memory(st: CaseState, plan: Plan, snap: Snapshot, rows: list[dict]) -> None:
    st.snap = snap
    if plan.basis is not None:
        st.basis = plan.basis
    if plan.applied_seq is not None and plan.applied_kind == "final":
        st.applied_final_seq = max(st.applied_final_seq, plan.applied_seq)
    elif plan.applied_seq is not None and plan.applied_kind == "provisional":
        st.applied_provisional_seq = max(st.applied_provisional_seq, plan.applied_seq)
    if "scam_type" in plan.fields:
        st.scam_type = plan.fields["scam_type"]
    for r in rows:
        if r["dimension"] == "mode":
            st.mode_rev = r["revision"]


async def _write(st: CaseState, plan: Plan, snap: Snapshot, rows: list[dict]) -> Optional[bool]:
    """True committed, False revision conflict, None database error."""
    store = get_runtime().store
    cols = {**session.columns(snap), **plan.fields}
    for row in rows:
        if row["dimension"] == "mode" and row["to_value"] == "closed":
            cols.update(completion_reason=row["reason_code"], completed_at=row["ts"])
    write = getattr(store, "commit_state", None)
    try:
        if write is None:  # test fakes without SQL transactions
            await store.update_case(st.case_id, **cols)
            return True
        fut = asyncio.ensure_future(write(st.case_id, st.snap.revision, cols, rows))
        try:
            return await asyncio.shield(fut)
        except asyncio.CancelledError:
            await asyncio.wait({fut})  # the write finishes; memory must match what the store holds
            if not fut.cancelled() and fut.exception() is None and fut.result():
                _apply_memory(st, plan, snap, rows)
            raise
    except asyncio.CancelledError:
        raise
    except Exception:
        _counters["commit_failures"] += 1
        log.exception("state commit failed for %s; nothing applied", st.case_id)
        return None


async def run_shielded(coro) -> Any:
    """Run coro in its own task and wait for it. If the caller is cancelled the task still runs to the end (it is
    kept referenced in _tasks); the caller sees its CancelledError at once."""
    task = asyncio.ensure_future(coro)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if not task.done():
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)
            task.add_done_callback(_log_orphan_failure)
        raise


def _log_orphan_failure(task: asyncio.Task) -> None:
    """Shielded work whose caller was cancelled: nobody awaits it any more, so a failure is logged here."""
    if not task.cancelled() and task.exception() is not None:
        log.error("shielded work failed after its caller was cancelled", exc_info=task.exception())


async def commit(st: CaseState, build: Union[Plan, Builder], source: str, *, reconcile: bool = True,
                 data: Optional[dict] = None) -> Optional[list[dict]]:
    """Commit one plan. Returns the committed transition rows ([] when nothing changed), or None when the store
    write failed (then nothing was applied and nothing emitted). Shielded: a cancelled caller does not stop the
    write, the memory update, the case.state events or the listener notification halfway."""
    return await run_shielded(_commit(st, build, source, reconcile, data))


async def _commit(st: CaseState, build: Union[Plan, Builder], source: str, reconcile: bool,
                  data: Optional[dict]) -> Optional[list[dict]]:
    async with st.state_lock:
        for attempt in (1, 2):
            plan = build(st) if callable(build) else build
            if plan.discarded:
                log.info("input discarded on %s: %s", st.case_id, plan.discarded)
                return []
            rows, snap = _rows(st, plan, source, reconcile)
            stored_change = {k: v for k, v in session.columns(snap).items()
                             if k != "decision_revision" and session.columns(st.snap)[k] != v}
            if not rows and not stored_change and not plan.fields:
                _apply_memory(st, plan, snap, rows)
                return []
            ok = await _write(st, plan, snap, rows)
            if ok:
                _apply_memory(st, plan, snap, rows)
                break
            if ok is None or attempt == 2:
                return None
            await _reload_snapshot(st)  # another writer moved the revision: judge again on what is stored
        state = {**snap.as_dict(), "scam_type": st.scam_type}  # the dashboard shows the committed scam type
        for r in rows:  # inside the lock, so case.state events are stored in revision order
            await emit(st, "case.state", {"revision": r["revision"], "dimension": r["dimension"],
                                          "from": r["from_value"], "to": r["to_value"],
                                          "reason_code": r["reason_code"], "explanation": r["explanation"],
                                          "source": r["source"], "state": state, **(data or {})})
    modes = [r for r in rows if r["dimension"] == "mode"]
    if modes:
        await notify_mode(st, modes[-1]["revision"], modes[-1]["to_value"], modes[-1]["reason_code"])
    return rows


async def _reload_snapshot(st: CaseState) -> None:
    case = await get_runtime().store.get_case(st.case_id)
    if case:
        st.snap = session.snapshot_from_row(case)


# ---------- live call listeners (v3 contract between the orchestrator and app/voice) ----------
CallListener = Any  # async (mode: str, reason_code: str) -> None


def register_call_listener(case_id: str, callback: CallListener) -> None:
    """The voice bridge registers here for the life of a call. After a conversation-mode change for this case has
    been committed (persona allowed, assistance, automated observation, neutral, wrap-up, closed) the orchestrator
    awaits callback(mode, reason_code). Callback errors are logged and never reach the orchestrator."""
    _call_listeners.setdefault(case_id, []).append(callback)


def unregister_call_listener(case_id: str, callback: CallListener) -> None:
    cbs = _call_listeners.get(case_id)
    if cbs and callback in cbs:
        cbs.remove(callback)
    if not cbs:
        _call_listeners.pop(case_id, None)


async def notify_call(case_id: str, mode: str, reason_code: str) -> None:
    for cb in list(_call_listeners.get(case_id, ())):
        try:
            await cb(mode, reason_code)
        except Exception:
            log.exception("call listener failed for %s", case_id)


async def notify_mode(st: CaseState, revision: int, mode: str, reason_code: str) -> None:
    """Tell the listeners about a committed mode, unless a newer mode was committed meanwhile (that one tells
    them instead), so a listener never receives an older mode after a newer one."""
    if st.mode_rev != revision:
        return
    from app import orchestrator  # the package attribute, so tests and the bridge can observe it
    await orchestrator._notify_call(st.case_id, mode, reason_code)


def current_mode(case_id: str) -> str:
    """The committed conversation mode of a case (app.domain.ConversationMode); "neutral" when not loaded."""
    st = _states.get(case_id)
    if st is not None:
        return st.snap.mode
    return "closed" if case_id in _evicted_closed else "neutral"


# ---------- eviction ----------
def busy(st: CaseState) -> bool:
    if st.inflight or st.lock.locked() or st.state_lock.locked() or st.late_report_pending:
        return True
    if any(not t.done() for t in st.decision_tasks):
        return True
    return any(t is not None and not t.done() for t in (st.call_batch_task, st.recheck_task, st.end_task))


def _evict(case_id: str) -> None:
    st = _states.pop(case_id, None)
    _call_listeners.pop(case_id, None)
    forget = getattr(memory, "forget", None) or getattr(memory, "drop", None)
    if callable(forget):
        forget(case_id)
    if st is not None and st.closed:
        _evicted_closed[case_id] = None
        while len(_evicted_closed) > EVICTED_MEMO:
            _evicted_closed.popitem(last=False)
    _counters["evicted"] += 1


def evict_states(now: Optional[float] = None) -> list[str]:
    """Drop the state of closed cases whose work finished at least STATE_GRACE_S ago (their call listeners and
    persona memory with them), then, while over MAX_STATES, the least recently used idle states. Everything
    evicted is rebuilt from the store on its next use, so a late callback on a closed case stays idempotent."""
    now = time.monotonic() if now is None else now
    _last_evict[0] = now
    out = []
    for cid, st in list(_states.items()):
        if st.closed and st.closed_at is not None and now - st.closed_at >= STATE_GRACE_S and not busy(st):
            _evict(cid)
            out.append(cid)
    over = len(_states) - MAX_STATES
    if over > 0:
        idle = sorted((st for st in _states.values() if not busy(st) and not _call_listeners.get(st.case_id)
                       and now - st.last_used >= (0.0 if st.closed else IDLE_EVICT_S)), key=lambda s: s.last_used)
        for st in idle[:over]:
            _evict(st.case_id)
            out.append(st.case_id)
    return out


def resource_counts() -> dict:
    """What the orchestrator holds in memory, for tests and /health style checks."""
    return {
        "states": len(_states),
        "closed_states": sum(1 for s in _states.values() if s.closed),
        "busy_states": sum(1 for s in _states.values() if busy(s)),
        "tasks": sum(1 for t in _tasks if not t.done()),
        "decision_tasks": sum(1 for s in _states.values() for t in s.decision_tasks if not t.done()),
        "listener_cases": len(_call_listeners),
        "listeners": sum(len(v) for v in _call_listeners.values()),
        "persona_memory": len(getattr(memory, "_cases", {}) or {}),
        "evicted_memo": len(_evicted_closed),
        **_counters,
    }
