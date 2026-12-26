"""Decisions and moderation requests name the case they were made for, so per-case usage does not undercount them."""
from __future__ import annotations

import pytest

from app.config import Settings
from app.detection import decisions as dec
from app.events import Bus
from app.runtime import Runtime, set_runtime
from app.store import Store


class RecordingOpenAI:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def decisions(self, **kw) -> dict:
        self.calls.append(("decisions", kw))
        return {"answers": []}

    async def moderate(self, text: str, **kw) -> dict:
        self.calls.append(("moderate", kw))
        return {"flagged": False, "categories": []}


@pytest.fixture
async def rt(tmp_path):
    store = Store(str(tmp_path / "u.db"))
    await store.init()
    runtime = Runtime(settings=Settings(openai_api_key="", cerebras_api_key="", app_mode="local_dev"), store=store,
                      bus=Bus(store))
    runtime.openai = RecordingOpenAI()
    set_runtime(runtime)
    yield runtime
    await store.close()


async def test_decisions_request_carries_the_case_id(rt, monkeypatch):
    monkeypatch.setitem(dec._status, "available", True)
    await dec.decisions_verdict([{"role": "scammer", "text": "Your KYC is pending, share the OTP"}], "c_00000000000b")
    kinds = [(k, kw.get("case_id")) for k, kw in rt.openai.calls]
    assert ("decisions", "c_00000000000b") in kinds


async def test_moderation_request_carries_the_case_id(rt):
    from app.orchestrator import _moderate
    from app.orchestrator.state import CaseState
    st = CaseState(case_id="c_00000000000c")
    await _moderate(st, "hello")
    assert rt.openai.calls == [("moderate", {"case_id": "c_00000000000c"})]
