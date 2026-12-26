"""DEFECT 3: the stored verdict, the case.state events, the API case JSON, report eligibility, networks and the
evidence export must agree after every path. Previously seen on the voice path: a per-utterance (fast) not_scam
followed by a final batch not_scam left the database at unknown, and a fast scam followed by a final not_scam left
it at scam. Real Store on a tmp database, real event bus, faked models."""
from __future__ import annotations

import asyncio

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
from app.persona.memory import memory
from app.runtime import Runtime, set_runtime
from app.store import Store
from test_a2_fakes import FakeCerebras, FakeOpenAI

LEGIT_CALL = ["Hello madam, this is Ravi from Bharat Gas, your cylinder will be delivered tomorrow morning.",
              "Please keep the empty cylinder ready near the door, thank you."]


@pytest.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPORT_DIR", str(tmp_path / "exports"))
    orch.reset_state()
    memory._cases.clear()
    reports: list[str] = []

    async def fake_report(case_id):
        reports.append((await store.get_case(case_id))["verdict"])
        return {}

    monkeypatch.setattr(report, "write_case_report", fake_report)
    store = Store(str(tmp_path / "d3.db"))
    await store.init()
    holder: dict = {"batch": {"is_scam": False, "p_scam": 0.05, "scam_type": "not_a_scam", "intel": [],
                              "summary": "Gas delivery reminder."}, "gate": None}

    async def handler(step, kw):
        if step == "call_batch":
            if holder["gate"] is not None:
                await holder["gate"].wait()
            return dict(holder["batch"])
        if step == "persona":
            return {"reply": "Okay, thank you.", "intel": [], "summary": "", "still_scam": True, "confidence": 0.5}
        raise AssertionError(step)

    rt = Runtime(settings=Settings(call_batch_seconds=0), store=store, bus=Bus(store),
                 cerebras=FakeCerebras(handler), openai=FakeOpenAI())
    set_runtime(rt)
    yield rt, holder, reports
    if holder["gate"] is not None:
        holder["gate"].set()
    await asyncio.wait_for(_drain(), 10)
    await store.close()


async def _drain():
    for _ in range(5):
        await asyncio.sleep(0)
    if orch._tasks:
        await asyncio.gather(*list(orch._tasks), return_exceptions=True)


def _recheck(verdict: str):
    async def fn(window, case_id):
        return FinalVerdict(verdict=verdict, stage="final", p_decisions=0.9 if verdict == "scam" else 0.05,
                            scam_type="digital_arrest" if verdict == "scam" else "not_a_scam", decided_by="decisions")
    return fn


async def _agree(rt, cid, want_verdict: str, want_fraud: str) -> None:
    """Database, the last case.state event, the API JSON, the evidence package and networks say the same."""
    case = await rt.store.get_case(cid)
    assert case["verdict"] == want_verdict and case["fraud_assessment"] == want_fraud
    states = [e for e in await rt.store.events_for_case(cid) if e.type == "case.state"]
    assert states and states[-1].data["state"]["fraud"] == want_fraud
    assert states[-1].data["revision"] == case["decision_revision"]
    a = FastAPI()
    a.include_router(web.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=a), base_url="http://test") as c:
        detail = (await c.get(f"/api/v1/cases/{cid}")).json()
        assert detail["case"]["verdict"] == want_verdict and detail["state"]["fraud"] == want_fraud
        pkg = (await c.get(f"/api/v1/cases/{cid}/evidence-package")).json()
        assert pkg["verdict"] == want_verdict and pkg["suspect_report"] is (want_verdict == "scam")
    in_networks = {r["case_id"] for r in await rt.store.network_rows()}
    assert cid not in in_networks or want_verdict == "scam"


async def _call(rt, lines, ext="call:CAD3"):
    cid = (await rt.store.get_or_create_case("call", ext))["id"]
    for line in lines:
        await orch.handle_call_transcript(cid, "caller", line, True)
        await asyncio.sleep(0.01)
    return cid


async def test_voice_fast_legit_then_final_legit_is_stored_legitimate(env, monkeypatch):
    rt, _holder, reports = env
    monkeypatch.setattr(ensemble, "recheck", _recheck("not_scam"))
    cid = await _call(rt, LEGIT_CALL)
    await orch.end_call(cid)
    await _drain()
    await _agree(rt, cid, "not_scam", "legitimate")
    assert reports == ["not_scam"]


async def test_voice_fast_scam_then_final_legit_ends_legitimate(env, monkeypatch):
    rt, holder, reports = env
    holder["gate"] = asyncio.Event()  # the batch answers only after the per-utterance check applied
    monkeypatch.setattr(ensemble, "recheck", _recheck("scam"))
    cid = await _call(rt, LEGIT_CALL[:1])
    await _drain_decisions(cid)
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "suspected"
    holder["gate"].set()
    await orch.end_call(cid)
    await _drain()
    await _agree(rt, cid, "not_scam", "legitimate")
    assert reports == ["not_scam"]
    path = [(t["from_value"], t["to_value"]) for t in await rt.store.list_transitions(cid)
            if t["dimension"] == "fraud"]
    assert path == [("unknown", "suspected"), ("suspected", "legitimate")]


async def _drain_decisions(cid):
    st = orch._states[cid]
    for _ in range(50):
        if not any(not t.done() for t in st.decision_tasks):
            return
        await asyncio.sleep(0.01)


async def test_chat_fast_scam_then_final_legit_is_legitimate_everywhere(env, monkeypatch):
    rt, _holder, _reports = env

    async def overturn(window, case_id, on_fast=None):
        await on_fast(FinalVerdict(verdict="scam", stage="fast", p_cerebras=0.9, scam_type="kyc_bank_pan"))
        return FinalVerdict(verdict="not_scam", stage="final", p_cerebras=0.9, p_decisions=0.05,
                            decided_by="decisions")

    monkeypatch.setattr(ensemble, "detect_opening", overturn)
    cid = (await rt.store.new_case("api", "api:d3"))["id"]
    r = await orch.handle_message(cid, "api", "Hello, your parcel is waiting at the post office counter.")
    assert r.verdict == "not_scam" and r.mode == "neutral"
    await _agree(rt, cid, "not_scam", "legitimate")
    assert (await rt.store.get_case(cid))["status"] == "watching"
