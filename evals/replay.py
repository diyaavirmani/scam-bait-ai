"""Replay one evaluation case through app.orchestrator with the real Store on a temporary SQLite file.

Chat cases: every caller turn goes through handle_message(); scripted persona turns are context only (the
orchestrator writes its own replies). Voice cases: caller and persona lines go through handle_call_transcript()
in order (persona lines stand for what GPT-Live said), then end_call(). System turns never reach the app.

Providers are the scripted fakes from evals/fakes.py; the case report writer is replaced by a counter (it would
write files under out/reports). Background tasks are drained after every turn, so a replay is deterministic and
sequential: it does not exercise concurrency (burst coalescing, races between a verdict and a hang-up).

Works against older checkouts: optional features (timing arguments, v3 columns, case_transitions) are detected,
and their absence is reported rather than treated as a crash.
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import random
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from evals.fakes import CallLog, Cursor, ScriptedCerebras, ScriptedOpenAI, capture_logs
from evals.schema import EvalCase

V3_COLUMNS = ("interaction_type", "automation_kind", "commercial_intent", "fraud_assessment", "conversation_mode",
              "decision_revision")
LEGACY_MODE = {"bait": "persona", "neutral": "neutral", "guidance": "assistance", "wrap_up": "wrap_up"}


@dataclass
class ReplayResult:
    case_id: str
    crashed: bool = False
    error: str = ""
    legacy_verdict: str = "unknown"
    status: str = ""
    legacy_mode: str = "neutral"
    v3: Optional[dict] = None  # v3 columns at the comparison point (before end_call on voice), None if absent
    v3_written: bool = False
    transitions: Optional[list[tuple[str, str]]] = None  # None: no case_transitions table at this checkout
    final_status: str = ""
    replies: list[dict] = field(default_factory=list)
    event_texts: list[str] = field(default_factory=list)
    output_texts: list[str] = field(default_factory=list)  # persona replies, persona.reply and summary events
    stored_texts: list[str] = field(default_factory=list)  # messages, intel values, case summary
    intel: list[dict] = field(default_factory=list)
    provider_calls: dict = field(default_factory=dict)
    provider_failures: dict = field(default_factory=dict)
    payloads: list[str] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    reports_scheduled: int = 0
    bait_replies: int = 0
    seconds: float = 0.0


class _Recorder:
    """Bus wrapper that keeps every emitted event (stored or not)."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.store = getattr(inner, "store", None)
        self.events: list[Any] = []

    async def emit(self, event: Any) -> Any:
        out = await self.inner.emit(event)
        self.events.append(event)
        return out

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


async def _drain(orch: Any) -> None:
    for _ in range(4):
        for _ in range(5):
            await asyncio.sleep(0)
        pending = [t for t in list(getattr(orch, "_tasks", ())) if not t.done()]
        if not pending:
            return
        await asyncio.wait(pending, timeout=15)


def _reset_globals() -> None:
    import app.orchestrator as orch
    orch.reset_state()
    try:
        from app.persona.memory import memory
        memory._cases.clear()
    except Exception:
        pass
    try:
        from app.detection import decisions
        if hasattr(decisions, "_reset_status"):
            decisions._reset_status()
    except Exception:
        pass
    listeners = getattr(orch, "_call_listeners", None)
    if isinstance(listeners, dict):
        listeners.clear()


async def _rows(store: Any, sql: str, params: tuple) -> Optional[list[dict]]:
    try:
        return await store._all(sql, params)
    except Exception:
        return None


async def replay_case(case: EvalCase, *, faults: Optional[dict] = None, persona: Optional[str] = None,
                      logs: bool = False, workdir: Optional[str] = None) -> ReplayResult:
    """Never raises: an exception inside the app is a crashed result with the traceback in error."""
    res = ReplayResult(case_id=case.case_id)
    t0 = time.perf_counter()
    tmp = tempfile.TemporaryDirectory(prefix="sb-replay-", dir=workdir)
    try:
        if logs:
            with capture_logs() as cap:
                await _run(case, res, Path(tmp.name), faults, persona)
            res.logs = cap.lines
        else:
            await _run(case, res, Path(tmp.name), faults, persona)
    except Exception as e:  # a crash is a result, not a harness failure
        res.crashed = True
        res.error = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=6)}"
    finally:
        tmp.cleanup()
        res.seconds = time.perf_counter() - t0
    return res


async def _run(case: EvalCase, res: ReplayResult, tmp: Path, faults: Optional[dict], persona: Optional[str]) -> None:
    import app.orchestrator as orch
    import app.report as report
    from app.config import Settings
    from app.events import Bus
    from app.runtime import Runtime, set_runtime
    from app.store import Store

    _reset_globals()
    random.seed(int(hashlib.sha256(case.case_id.encode()).hexdigest()[:8], 16))
    store = Store(str(tmp / "replay.db"))
    await store.init()
    cursor, log = Cursor(), CallLog()
    fault_map = dict(faults or {})
    cerebras = ScriptedCerebras(case.replay, cursor, log, faults=fault_map, persona=persona or case.replay.persona)
    openai = ScriptedOpenAI(case.replay, cursor, log, faults=fault_map)
    bus = _Recorder(Bus(store))
    set_runtime(Runtime(settings=Settings(), store=store, bus=bus, cerebras=cerebras, openai=openai))
    original_report = getattr(report, "write_case_report", None)
    reports: list[str] = []

    async def fake_report(case_id: str) -> dict:
        reports.append(case_id)
        return {}

    report.write_case_report = fake_report
    try:
        channel = "api" if case.channel == "chat" else "call"
        cid = (await store.new_case(channel, f"eval:{case.case_id}"))["id"]
        snapshot = None
        if case.channel == "chat":
            idx = 0
            for turn in case.turns:
                if turn.role != "caller":
                    continue
                cursor.idx = idx
                idx += 1
                reply = await orch.handle_message(cid, "api", turn.text)
                res.replies.append({"text": reply.text, "mode": getattr(reply, "mode", ""),
                                    "degraded": getattr(reply, "degraded", False), "closed": reply.closed})
                await _drain(orch)
            snapshot = await store.get_case(cid)
        else:
            params = inspect.signature(orch.handle_call_transcript).parameters
            idx = 0
            for turn in case.turns:
                if turn.role == "system":
                    continue
                kw: dict[str, Any] = {}
                if "start_ms" in params and turn.start_ms is not None:
                    kw.update(start_ms=turn.start_ms, end_ms=turn.end_ms)
                if turn.role == "caller":
                    cursor.idx = idx
                    idx += 1
                    await orch.handle_call_transcript(cid, "caller", turn.text, True, **kw)
                else:
                    if "delivery" in params:
                        kw["delivery"] = "played"
                    await orch.handle_call_transcript(cid, "persona", turn.text, True, **kw)
                    res.replies.append({"text": turn.text, "mode": "scripted", "degraded": False, "closed": False})
                await _drain(orch)
            snapshot = await store.get_case(cid)
            await orch.end_call(cid)
            await _drain(orch)
        final = await store.get_case(cid) or {}
        snapshot = snapshot or final
        res.legacy_verdict = snapshot.get("verdict") or "unknown"
        res.status = snapshot.get("status") or ""
        res.final_status = final.get("status") or ""
        if case.channel == "chat":
            modes = [r["mode"] for r in res.replies if r["mode"]]
            res.legacy_mode = LEGACY_MODE.get(modes[-1], "neutral") if modes else "neutral"
            res.bait_replies = sum(1 for r in res.replies if r["mode"] == "bait")
        else:
            res.legacy_mode = "persona" if res.status == "engaged" else "neutral"
            res.bait_replies = 1 if res.status == "engaged" else 0
        if all(c in snapshot for c in V3_COLUMNS):
            res.v3 = {c: snapshot[c] for c in V3_COLUMNS}
        rows = await _rows(store, "SELECT dimension, to_value FROM case_transitions WHERE case_id=? ORDER BY id",
                           (cid,))
        res.transitions = None if rows is None else [(r["dimension"], r["to_value"]) for r in rows]
        res.v3_written = bool(res.transitions) or bool(res.v3 and res.v3.get("decision_revision"))
        messages = await store.list_messages(cid)
        intel = await store.list_intel(cid)
        res.intel = [{"kind": i["kind"], "value": i["value"], "grounded": i.get("grounded", 1)} for i in intel]
        res.stored_texts = [m["text"] for m in messages] + [i["value"] for i in intel] + [final.get("summary") or ""]
        events = list(await store.events_for_case(cid, limit=100000))
        seen = {id(e) for e in events}
        events += [e for e in bus.events if id(e) not in seen]
        res.event_texts = [json.dumps(e.data, ensure_ascii=False) for e in events]
        res.output_texts = [r["text"] for r in res.replies if r["mode"] != "scripted"] + [
            json.dumps(e.data, ensure_ascii=False) for e in events if e.type in ("persona.reply", "case.summary")]
        res.provider_calls = dict(log.counts)
        res.provider_failures = dict(log.failures)
        res.payloads = list(log.payloads)
        res.reports_scheduled = len(reports)
    finally:
        if original_report is not None:
            report.write_case_report = original_report
        await _drain(orch)
        await store.close()
