"""Interaction is independent of fraud, with one observation path for all channels."""
import asyncio

import pytest

import app.orchestrator as orch
from app.persona.memory import memory
from test_v3_voice_fakes import until
from test_v3_orch_support import caller, drain, new_case, v3  # noqa: F401

MENU = "This is an automated service. Press 1 for your balance or press 2 for an agent."
AGENT = "Hi, this is Ravi from support. I can hear you now, how may I help you?"


@pytest.mark.parametrize("channel", ["api", "telegram"])
async def test_handoff_and_reload(v3, channel):
    rt, sc = v3
    sc.opening = "not_scam"
    cid = await new_case(rt, channel, channel + ":chat")
    await orch.handle_message(cid, channel, MENU)
    case = await rt.store.get_case(cid)
    assert case["interaction_type"] == "automated"
    assert case["conversation_mode"] == "automated_observation"
    assert sc.calls["persona"] == 0
    await orch.handle_message(cid, channel, AGENT)
    await drain()
    case = await rt.store.get_case(cid)
    assert case["interaction_type"] == "mixed" and case["current_interaction"] == "human"
    assert case["fraud_assessment"] == "legitimate"
    assert case["conversation_mode"] == "neutral"
    orch.reset_state()
    memory._cases.clear()
    st = await orch._state(cid, channel)
    assert st.snap.current_interaction == "human" and st.snap.interaction == "mixed"
    assert st.assessment.initial_interaction_type == "automated"
    assert [o.text for o in st.observations if o.role == "caller"] == [MENU, AGENT]


async def test_assistance_is_observed_without_detector(v3):
    rt, sc = v3
    for channel in ("call", "api"):
        cid = await new_case(rt, channel, channel + ":help")
        text = "I received this: 'Dear customer, press 9 to speak to an agent.' Is it real?"
        if channel == "api":
            await orch.handle_message(cid, channel, text)
        else:
            await caller(cid, text)
        case = await rt.store.get_case(cid)
        assert case["interaction_type"] == "human"
        assert case["victim_report"] and case["conversation_mode"] == "assistance"
        assert case["fraud_assessment"] == "unknown"
    assert sc.calls["persona"] == 0


async def test_newer_help_during_detection(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:concurrent")
    sc.gates["detect"] = asyncio.Event()
    first = asyncio.create_task(orch.handle_message(cid, "api", "Pay today to reactivate your KYC."))
    await until(lambda: sc.calls["detect"])
    second = asyncio.create_task(orch.handle_message(cid, "api", "I received this from someone else."))
    await until(lambda: orch._states[cid].scammer_count == 2)
    sc.gates["detect"].set()
    a, b = await asyncio.gather(first, second)
    assert a.coalesced and b.mode == "guidance"
    assert not any(t["to_value"] == "suspected" for t in await rt.store.list_transitions(cid))


async def test_disagreement_and_assistance_take_precedence(v3, monkeypatch):
    from app.detection import ensemble
    from app.models import FinalVerdict
    rt, sc = v3

    async def conflict(window, case_id, on_fast):
        return FinalVerdict(verdict="unknown", stage="final", p_cerebras=.9, p_decisions=.1,
                            reason_code="possible_assistance", p_assistance=.96)

    monkeypatch.setattr(ensemble, "detect_opening", conflict)
    cid = await new_case(rt, "api", "api:conflict")
    reply = await orch.handle_message(cid, "api", "Is anyone available to advise about an incident?")
    assert reply.mode == "guidance" and sc.calls["persona"] == 0
    assert (await rt.store.get_case(cid))["assistance_kind"] == "help"


async def test_voice_uncertainty_and_invalid_batch_are_not_verdicts(v3, monkeypatch):
    rt, sc = v3
    sc.decision = "raise"
    for n, score in enumerate((.5, float("nan"), 2, False, None)):
        async def batch(**kw):
            return {"is_scam": False, "p_scam": score, "intel": [], "summary": ""}, None

        monkeypatch.setattr(rt.cerebras, "chat_json", batch)
        cid = await new_case(rt, "call", f"call:bad{n}")
        await caller(cid, "Do you have a moment for an introduction?")
        await drain()
        case = await rt.store.get_case(cid)
        assert case["fraud_assessment"] == "needs_review" and case["conversation_mode"] == "neutral"


async def test_notice_clarification_pauses_engagement_without_clearing_risk(v3):
    runtime, script = v3
    cid = await new_case(runtime, "api", "api:notice")
    await orch.handle_message(cid, "api", "Transfer ₹400 to verify the account.")
    assert (await runtime.store.get_case(cid))["fraud_assessment"] == "suspected"
    reply = await orch.handle_message(cid, "api", "That was just a bank notification.")
    assert reply.mode == "neutral"
    case = await runtime.store.get_case(cid)
    assert case["fraud_assessment"] == "needs_review" and not case["victim_report"]


@pytest.mark.parametrize("message", [
    "Please stop sending me messages.",
    "Don't contact me any more.",
    "That is all for today, thank you.",
    "अब मुझे कॉल मत करो।",
    "Bas, baat band kijiye.",
])
async def test_courteous_stop_requests_close(v3, message):
    runtime, sc = v3
    cid = await new_case(runtime, "api", "api:stop")
    reply = await orch.handle_message(cid, "api", message)
    assert reply.closed and not sc.calls["persona"]


@pytest.mark.parametrize("opening", ["scam", "not_scam"])
async def test_wrap_up_is_visible_while_generating_then_closes_once(v3, opening):
    from dataclasses import replace
    runtime, sc = v3
    runtime.settings = replace(runtime.settings, max_turns=2)
    sc.opening = opening
    cid = await new_case(runtime, "api", "api:closing")
    await orch.handle_message(cid, "api", "Please explain the charges.")
    sc.gates["persona"] = asyncio.Event()
    task = asyncio.create_task(orch.handle_message(cid, "api", "I can explain those charges now."))
    await until(lambda: sc.calls["persona"] == 2)
    try:
        row = await runtime.store.get_case(cid)
        assert row["conversation_mode"] == "wrap_up" and row["status"] != "closed"
        assert (await runtime.store.list_transitions(cid))[-1]["reason_code"] == "turn_limit"
    finally:
        sc.gates["persona"].set()
        reply = await task
    await drain()
    assert reply.closed and reply.mode == "wrap_up"
    assert [r["to_value"] for r in await runtime.store.list_transitions(cid)
            if r["dimension"] == "mode"][-2:] == ["wrap_up", "closed"]
    assert len(sc.reports) == 1


async def test_observation_at_limit_stays_silent(v3):
    from dataclasses import replace
    runtime, sc = v3
    runtime.settings = replace(runtime.settings, max_turns=2)
    cid = await new_case(runtime, "api", "api:menu")
    await orch.handle_message(cid, "api", MENU)
    reply = await orch.handle_message(cid, "api", MENU)
    assert reply.closed and not reply.text and sc.calls["persona"] == 0
