"""Report lifecycle across generation, failures and changes to the committed inputs."""
import asyncio
from pathlib import Path

import pytest

from app.events import Bus
from app.evidence import review_evidence
from app.models import Event
from app.providers import ProviderError
from app.report import write_case_report
from app.store import Store
from app.web.api import case_detail
from app.web.export import build_pack
from test_report import Cerebras, rt  # noqa: F401


@pytest.fixture
async def reporting(rt):
    runtime, case = rt
    runtime.bus = Bus(runtime.store)
    return runtime, case["id"]


async def state(cid):
    return (await case_detail(cid))["report_state"]


async def test_failure_keeps_previous_version_after_restart(reporting, tmp_path):
    runtime, cid = reporting
    old = await write_case_report(cid)
    runtime.cerebras = Cerebras(ProviderError("rate_limit_quota", "sensitive_provider_details"))
    assert await write_case_report(cid) == {}
    assert (await build_pack(cid))["report_status"] == "stale"
    s = await state(cid)
    assert s["status"] == "outdated" and s["report"] == old and s["generated_at"]
    assert s["error"] and "sensitive_provider_details" not in str(s)
    other = Store(str(tmp_path / "r.db"))
    await other.init()
    original, runtime.store = runtime.store, other
    try:
        assert await state(cid) == s
    finally:
        runtime.store = original
        await other.close()
    runtime.cerebras = Cerebras()
    assert (await write_case_report(cid))["version"] == 2
    assert (await state(cid))["status"] == "available"
    assert (Path("out/reports") / cid / "report_v1.json").exists()
    await runtime.bus.emit(Event(case_id=cid, channel="telegram", type="case.summary", data={"report": old}))
    assert (await state(cid))["report"]["version"] == 2


async def test_failure_without_success_and_fallback_failure(reporting, monkeypatch):
    runtime, cid = reporting
    assert (await state(cid))["status"] == "not_generated"

    async def unavailable(**kwargs):
        raise ProviderError("timeout", "sensitive_provider_details")

    runtime.cerebras = Cerebras(ProviderError("outage", "failure"))
    monkeypatch.setattr(runtime.openai, "responses_json", unavailable)
    assert await write_case_report(cid) == {}
    s = await state(cid)
    assert s["status"] == "failed" and s["report"] is None and "sensitive_provider_details" not in str(s)


@pytest.mark.parametrize("change", ["message", "intel", "review", "evidence", "classification", "close"])
async def test_revision_invalidation(reporting, change):
    runtime, cid = reporting
    store = runtime.store
    await write_case_report(cid)
    if change == "message":
        await store.add_message(cid, "scammer", "Correction: send to corrected.demo@okaxis")
    elif change == "intel":
        await store.add_intel(cid, "name", "demo", 1)
    elif change == "review":
        await store.add_review(cid, "needs_more_info")
    elif change == "evidence":
        await review_evidence(store, cid, "upi", "fakeinvest.demo@okaxis", "rejected")
    elif change == "classification":
        await store.update_case(cid, fraud_assessment="confirmed")
    else:
        await store.update_case(cid, status="closed")
    assert (await build_pack(cid))["report_status"] == "stale"
    assert (await state(cid))["status"] == "outdated"


async def test_late_generation_and_duplicate_requests(reporting, monkeypatch):
    runtime, cid = reporting
    started, release = asyncio.Event(), asyncio.Event()
    provider = runtime.cerebras.chat_json

    async def delayed(**kwargs):
        started.set()
        await release.wait()
        return await provider(**kwargs)

    monkeypatch.setattr(runtime.cerebras, "chat_json", delayed)
    pending = asyncio.create_task(write_case_report(cid))
    await asyncio.wait_for(started.wait(), 2)
    try:
        assert (await state(cid))["status"] == "generating"
        await write_case_report(cid)
        await runtime.store.add_message(cid, "scammer", "New details")
        await write_case_report(cid)
        await write_case_report(cid)
    finally:
        release.set()
        await pending
    assert len(runtime.cerebras.calls) == 2
    assert (await state(cid))["status"] == "available"
    assert len(await runtime.store.list_evidence(cid)) == 1
