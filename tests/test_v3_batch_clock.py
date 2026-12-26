"""The first call batch is due at once whatever the machine's uptime: time.monotonic() counts from boot on Linux,
so a freshly started server (or CI runner) must not wait call_batch_seconds before judging a call."""
from __future__ import annotations

import app.orchestrator as orch
from app.config import Settings
from app.orchestrator.state import CaseState
from app.runtime import Runtime, set_runtime


def _runtime(batch_seconds: int) -> None:
    set_runtime(Runtime(settings=Settings(call_batch_seconds=batch_seconds), store=None, bus=None))


def test_first_batch_is_due_at_once_just_after_boot(monkeypatch):
    _runtime(3600)
    monkeypatch.setattr(orch.time, "monotonic", lambda: 42.0)  # booted 42 s ago
    spawned = []
    monkeypatch.setattr(orch, "_spawn", lambda coro: spawned.append(coro.close()) or object())
    st = CaseState(case_id="c_00000000000d", channel="call")
    st.call_lines.append(("caller", "Sir your electricity will be cut tonight, pay the dues now."))
    orch._maybe_batch(st)
    assert len(spawned) == 1


def test_a_later_batch_waits_for_the_interval(monkeypatch):
    _runtime(20)
    now = [1000.0]
    monkeypatch.setattr(orch.time, "monotonic", lambda: now[0])
    spawned = []
    monkeypatch.setattr(orch, "_spawn", lambda coro: spawned.append(coro.close()) or object())
    st = CaseState(case_id="c_00000000000e", channel="call", last_batch_at=995.0)
    st.call_lines.append(("caller", "Sir your electricity will be cut tonight, pay the dues now."))
    orch._maybe_batch(st)
    assert spawned == []
    now[0] = 1016.0
    orch._maybe_batch(st)
    assert len(spawned) == 1
