"""Shared fixtures for the v3 orchestrator tests: a real Store on a tmp database, the real event bus, scripted
detectors and models, and a recording call listener. No network calls; every model is faked."""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import httpx
import pytest
from fastapi import FastAPI

import app.detection.ensemble as ensemble
import app.orchestrator as orch
import app.report as report
import app.web as web
from app.config import Settings
from app.events import Bus
from app.models import FinalVerdict
from app.orchestrator import state as orch_state
from app.persona.memory import memory
from app.runtime import Runtime, set_runtime
from app.store import Store
from test_a2_fakes import FakeCerebras, FakeOpenAI

SCAM_LINE = "I am calling from the cyber police, your Aadhaar is linked to a money laundering case, pay the fine."
LEGIT_LINE = "Hello madam, this is Ravi from Bharat Gas, your cylinder will be delivered tomorrow morning."


def verdict(v: str, stage: str = "final", scam_type: str = "digital_arrest") -> FinalVerdict:
    return FinalVerdict(verdict=v, stage=stage, p_cerebras=0.95 if v == "scam" else 0.03,
                        p_decisions=0.9 if v == "scam" else 0.05,
                        scam_type=scam_type if v == "scam" else ("not_a_scam" if v == "not_scam" else "unknown"),
                        decided_by="cerebras" if v != "unknown" else "none")


class Scripted:
    """Detector, batch and persona answers that a test changes as it goes. Counts every model call."""

    def __init__(self) -> None:
        self.opening = "scam"  # chat detect_opening final verdict, or "raise", or "hang"
        self.fast: Optional[str] = None  # chat fast-stage verdict (None: same as final)
        self.decision = "scam"  # per-utterance Decisions (ensemble.recheck) on calls and chat rechecks
        self.batch: Any = True  # call batch is_scam, or "raise"
        self.gates: dict[str, asyncio.Event] = {}
        self.calls: dict[str, int] = {"detect": 0, "recheck": 0, "call_batch": 0, "persona": 0, "report": 0}
        self.reports: list[str] = []

    async def gate(self, name: str) -> None:
        g = self.gates.get(name)
        if g is not None:
            await g.wait()

    async def detect_opening(self, window, case_id, on_fast=None):
        self.calls["detect"] += 1
        await self.gate("detect_fast")
        if self.opening == "raise":
            raise RuntimeError("both detectors down")
        if self.opening == "hang":
            await asyncio.sleep(3600)
        if on_fast is not None:
            await on_fast(verdict(self.fast or self.opening, "fast"))
        await self.gate("detect")
        return verdict(self.opening)

    async def recheck(self, window, case_id):
        self.calls["recheck"] += 1
        await self.gate("recheck")
        if self.decision == "raise":
            raise RuntimeError("decisions down")
        if self.decision == "hang":
            await asyncio.sleep(3600)
        return verdict(self.decision)

    async def model(self, step, kw):
        self.calls[step] = self.calls.get(step, 0) + 1
        await self.gate(step)
        if step == "call_batch":
            if self.batch == "raise":
                raise RuntimeError("cerebras outage")
            return {"is_scam": bool(self.batch), "p_scam": 0.9 if self.batch else 0.05,
                    "scam_type": "digital_arrest" if self.batch else "not_a_scam", "intel": [],
                    "summary": "Caller summary."}
        if step == "persona":
            return {"reply": "Oh dear, who is this? Tell me again slowly.", "intel": [], "summary": "",
                    "still_scam": True, "confidence": 0.8}
        if step == "report":
            return {"summary": "Report.", "scam_type": "x", "modus_operandi": "x", "key_points": [], "risk": "low",
                    "recommended_action": "x", "suspect_identifiers": []}
        raise AssertionError(step)


class Listener:
    """A call listener that records each (mode, reason, conversation_mode in the store when it was called)."""

    def __init__(self, store, case_id: str) -> None:
        self.store, self.case_id, self.seen = store, case_id, []

    async def __call__(self, mode: str, reason: str) -> None:
        stored = (await self.store.get_case(self.case_id))["conversation_mode"]
        self.seen.append((mode, reason, stored))

    @property
    def modes(self) -> list[str]:
        return [m for m, _r, _s in self.seen]


@pytest.fixture
async def v3(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPORT_DIR", str(tmp_path / "exports"))
    orch.reset_state()
    memory._cases.clear()
    orch_state._call_listeners.clear()
    sc = Scripted()

    async def fake_report(case_id):
        sc.calls["report"] += 1
        sc.reports.append((await store.get_case(case_id))["verdict"])
        return {}

    monkeypatch.setattr(ensemble, "detect_opening", sc.detect_opening)
    monkeypatch.setattr(ensemble, "recheck", sc.recheck)
    monkeypatch.setattr(report, "write_case_report", fake_report)
    store = Store(str(tmp_path / "v3.db"))
    await store.init()
    rt = Runtime(settings=Settings(call_batch_seconds=3600), store=store, bus=Bus(store),
                 cerebras=FakeCerebras(sc.model), openai=FakeOpenAI())
    set_runtime(rt)
    yield rt, sc
    for g in sc.gates.values():
        g.set()
    await asyncio.wait_for(drain(), 10)
    orch_state._call_listeners.clear()
    await store.close()


async def drain() -> None:
    for _ in range(3):
        for _ in range(5):
            await asyncio.sleep(0)
        pending = [t for t in orch._tasks if not t.done()]
        for st in list(orch._states.values()):
            pending += [t for t in st.decision_tasks if not t.done()]
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


async def new_case(rt, channel: str = "call", ext: str = "call:CA1") -> str:
    return (await rt.store.new_case(channel, ext))["id"]


async def caller(cid: str, *lines: str) -> list:
    out = []
    for line in lines:
        out.append(await orch.handle_call_transcript(cid, "caller", line, True))
        await drain()
    return out


async def fraud_path(rt, cid: str) -> list[tuple[str, str]]:
    return [(t["from_value"], t["to_value"]) for t in await rt.store.list_transitions(cid) if t["dimension"] == "fraud"]


async def mode_path(rt, cid: str) -> list[str]:
    return [t["to_value"] for t in await rt.store.list_transitions(cid) if t["dimension"] == "mode"]


async def state_events(rt, cid: str) -> list:
    return [e for e in await rt.store.events_for_case(cid) if e.type == "case.state"]


def client() -> httpx.AsyncClient:
    a = FastAPI()
    a.include_router(web.router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=a), base_url="http://test")


async def assert_agree(rt, cid: str) -> dict:
    """Stored columns, memory, the last case.state event, the API case JSON, the state endpoint, the evidence
    package and networks all say the same thing about the case. Returns the stored case."""
    case = await rt.store.get_case(cid)
    from app.domain import legacy_verdict
    assert case["verdict"] == legacy_verdict(case["fraud_assessment"])
    st = orch._states.get(cid)
    if st is not None:
        assert (st.snap.fraud, st.snap.mode, st.snap.revision) == (
            case["fraud_assessment"], case["conversation_mode"], case["decision_revision"])
        assert st.status == case["status"] and st.verdict == case["verdict"]
    events = await state_events(rt, cid)
    rows = await rt.store.list_transitions(cid)
    assert [e.data["revision"] for e in events] == [r["revision"] for r in rows] == list(range(1, len(rows) + 1))
    if events:
        last = events[-1].data["state"]
        assert (last["fraud"], last["mode"], last["verdict"], last["status"]) == (
            case["fraud_assessment"], case["conversation_mode"], case["verdict"], case["status"])
    async with client() as c:
        detail = (await c.get(f"/api/v1/cases/{cid}")).json()
        assert detail["case"]["verdict"] == case["verdict"]
        assert detail["state"]["fraud"] == case["fraud_assessment"] and detail["state"]["mode"] == case[
            "conversation_mode"]
        st_json = (await c.get(f"/api/v1/cases/{cid}/state")).json()
        assert st_json["revision"] == case["decision_revision"] and len(st_json["transitions"]) == len(rows)
        pkg = (await c.get(f"/api/v1/cases/{cid}/evidence-package")).json()
        suspect = case["verdict"] == "scam" and not case["victim_report"]
        assert pkg["verdict"] == case["verdict"] and pkg["suspect_report"] is suspect  # a victim is never a suspect
    in_networks = {r["case_id"] for r in await rt.store.network_rows()}
    assert suspect or cid not in in_networks
    return case
