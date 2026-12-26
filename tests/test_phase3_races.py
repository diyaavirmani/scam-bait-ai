"""Safety signals and stale detector results under controlled provider ordering."""
import asyncio

import app.orchestrator as orch
from app.detection import ensemble
from app.models import FinalVerdict
from app.providers import ProviderError
from app.report import write_case_report
from test_report import Cerebras, rt  # noqa: F401
from test_v3_orch_support import SCAM_LINE, drain, mode_path, new_case, v3  # noqa: F401


async def _assistance(window, case_id):
    return FinalVerdict(stage="final", verdict="unknown", reason_code="possible_assistance",
                        p_assistance=.98, p_decisions=.92)


async def test_protective_recheck_withdraws_chat_engagement(v3, monkeypatch):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:context")
    await orch.handle_message(cid, "api", SCAM_LINE)
    assert (await rt.store.get_case(cid))["conversation_mode"] == "persona"
    monkeypatch.setattr(ensemble, "recheck", _assistance)
    orch._schedule_recheck(orch._states[cid])
    await drain()
    sent = sc.calls["persona"]
    followup = await orch.handle_message(cid, "api", "What should happen next?")
    assert followup.mode == "guidance"
    assert sc.calls["persona"] == sent
    assert (await rt.store.get_case(cid))["victim_report"]


async def test_same_line_assistance_survives_faster_voice_batch(v3, monkeypatch):
    rt, sc = v3
    cid = await new_case(rt)
    release = asyncio.Event()

    async def delayed(window, case_id):
        await asyncio.wait_for(release.wait(), 5)
        return await _assistance(window, case_id)

    monkeypatch.setattr(ensemble, "recheck", delayed)
    await orch.handle_call_transcript(cid, "caller", SCAM_LINE, True)
    await asyncio.wait_for(orch._states[cid].call_batch_task, 5)
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "suspected"
    release.set()
    await drain()
    case = await rt.store.get_case(cid)
    assert case["conversation_mode"] == "assistance" and case["victim_report"]
    assert case["fraud_assessment"] != "suspected"


async def test_stale_batch_does_not_engage_while_newer_lines_are_queued(v3, monkeypatch):
    rt, sc = v3
    sc.decision = "not_scam"
    started, release = asyncio.Event(), asyncio.Event()
    windows = []

    async def judge(**kwargs):
        windows.append(kwargs["messages"][-1]["content"])
        first = len(windows) == 1
        if first:
            started.set()
            await asyncio.wait_for(release.wait(), 5)
        return {"is_scam": first, "p_scam": .9 if first else .05, "intel": [],
                "scam_type": "other" if first else "not_a_scam", "summary": "Billing discussion."}, None

    monkeypatch.setattr(rt.cerebras, "chat_json", judge)
    cid = await new_case(rt)
    await orch.handle_call_transcript(cid, "caller", "I was calling about a message you sent me.", True)
    await asyncio.wait_for(started.wait(), 5)
    clarification = "Everything is okay now, thank you for checking in."
    await orch.handle_call_transcript(cid, "caller", clarification, True)
    release.set()
    await drain()
    assert "persona" not in await mode_path(rt, cid)
    assert len(windows) == 2 and clarification in windows[-1]
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "legitimate"


async def test_generation_deadline_uses_same_fallback_as_provider_outage(rt):
    runtime, case = rt
    runtime.cerebras = Cerebras(ProviderError("timeout", "operation deadline reached"))
    report = await write_case_report(case["id"])
    assert runtime.openai.calls == 1
    assert report["generated_by"] == "openai_responses_fallback"


async def test_review_closure_suppresses_inflight_neutral_and_bait_replies(v3):
    from test_v3_voice_fakes import until
    runtime, sc = v3
    for decision in ("not_scam", "scam"):
        sc.opening = decision
        cid = await new_case(runtime, "api", "api:close-" + decision)
        sc.gates["persona"] = asyncio.Event()
        before = sc.calls["persona"]
        task = asyncio.create_task(orch.handle_message(cid, "api", "Will you call later if I am at home?"))
        await until(lambda: sc.calls["persona"] > before and orch._states[cid].snap.fraud != "unknown")
        await orch.apply_review(cid, "not_scam", "legitimate conversation", "reviewer")
        sc.gates["persona"].set()
        reply = await task
        assert reply.closed and reply.coalesced and not reply.text
        assert not await runtime.store.count_messages(cid, "persona")
        assert all(e.type != "persona.reply" for e in await runtime.store.events_for_case(cid))


async def test_call_never_solicits_payment_details_and_stops_before_disconnect(v3):
    from test_v3_orch_support import caller
    runtime, sc = v3
    cid = await new_case(runtime)
    nudges = await caller(cid, SCAM_LINE, "We are still waiting for your payment.")
    assert not any(nudges)
    assert (await caller(cid, "Stop replying.")) == [None]
    case = await runtime.store.get_case(cid)
    assert case["completion_reason"] == "sender_stop" and case["transport_status"] == "live"
    assert case["status"] == "closed"
    await orch.end_call(cid)
    await drain()
    assert (await runtime.store.get_case(cid))["transport_status"] == "ended"
    assert len(sc.reports) == 1
