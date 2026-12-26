"""Completion is a committed case transition. Text termination never hangs up an active call."""
import asyncio
from dataclasses import replace

import pytest

from app import orchestrator as orch
from test_v3_orch_support import SCAM_LINE, caller, client, drain, new_case, v3  # noqa: F401
from test_v3_voice_fakes import until


@pytest.mark.parametrize("text,reason", [
    ("Bye.", "goodbye"), ("That's all.", "goodbye"), ("End this conversation.", "sender_stop"),
    ("Stop replying.", "sender_stop"), ("I don't want to continue.", "sender_stop"),
    ("Bas, ab band karo.", "sender_stop"), ("Ab mujhe message mat karna.", "sender_stop"),
    ("Conversation khatam karo.", "sender_stop"), ("कृपया बात बंद करो", "sender_stop"),
])
async def test_early_termination(v3, text, reason):
    rt, sc = v3
    cid = await new_case(rt, "api")
    r = await orch.handle_message(cid, "api", text)
    assert r.closed and not sc.calls["persona"]
    assert not r.text if reason == "sender_stop" else r.mode == "wrap_up"
    row = await rt.store.get_case(cid)
    assert row["completion_reason"] == reason and row["completed_at"]
    assert (await rt.store.list_messages(cid))[0]["text"] == text
    await drain()
    assert len(sc.reports) == 1
    count = len(await rt.store.list_messages(cid))
    orch.reset_state()
    duplicate = await orch.handle_message(cid, "api", text)
    await drain()
    assert duplicate.closed and not duplicate.text and len(sc.reports) == 1
    assert len(await rt.store.list_messages(cid)) == count


@pytest.mark.parametrize("text", [
    "I will say goodbye after the meeting.", "He told me to stop talking.", "Don't stop explaining.",
    "Before you go, tell me what this means.", "I am not ending this conversation.", 'He wrote "Bye."',
    "If I say stop replying, will you?", "Goodbye is his favourite word.",
])
async def test_reference_is_not_an_instruction(v3, text):
    rt, _ = v3
    cid = await new_case(rt, "api")
    assert not orch.is_goodbye(text)
    assert not (await orch.handle_message(cid, "api", text)).closed


@pytest.mark.parametrize("turns", [1, 3, 5])
async def test_stop_supersedes_ongoing_exchange(v3, turns):
    rt, sc = v3
    cid = await new_case(rt, "telegram")
    for n in range(turns - 1):
        await orch.handle_message(cid, "telegram", f"{SCAM_LINE} offer {n}")
    r = await orch.handle_message(cid, "telegram", "Stop replying.")
    assert r.closed and not r.text
    await drain()
    assert len(sc.reports) == 1 and (await rt.store.dashboard_totals(600))["active_conversations"] == 0


async def test_stop_during_persona(v3):
    rt, sc = v3
    cid = await new_case(rt, "api")
    sc.gates["persona"] = asyncio.Event()
    pending = asyncio.create_task(orch.handle_message(cid, "api", SCAM_LINE))
    await until(lambda: sc.calls["persona"])
    stop = asyncio.create_task(orch.handle_message(cid, "api", "Stop replying."))
    await until(lambda: orch._states[cid].scammer_count == 2)
    sc.gates["persona"].set()
    first, last = await asyncio.gather(pending, stop)
    assert not first.text and not last.text and last.closed
    assert await rt.store.count_messages(cid, "persona") == 0


async def test_manual_completion_during_persona_is_idempotent(v3):
    rt, sc = v3
    cid = await new_case(rt, "api")
    sc.gates["persona"] = asyncio.Event()
    pending = asyncio.create_task(orch.handle_message(cid, "api", SCAM_LINE))
    await until(lambda: sc.calls["persona"])
    async with client() as http:
        async def finish():
            return await http.post(f"/api/v1/cases/{cid}/finish")
        try:
            a, b = await asyncio.gather(finish(), finish())
            assert a.status_code == b.status_code == 200
            assert a.json()["case"]["completion_reason"] == "reviewer_finished"
        finally:
            sc.gates["persona"].set()
            reply = await pending
    await drain()
    assert not reply.text and len(sc.reports) == 1
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "suspected"


async def test_sufficient_evidence_needs_context_and_multiple_supported_facts(v3):
    rt, sc = v3
    sc.opening = "scam"
    cid = await new_case(rt, "api")
    assert not (await orch.handle_message(cid, "api", "Pay to demo.bait@okaxis")).closed
    assert not (await orch.handle_message(cid, "api", "Call +91 90000 00001.")).closed
    result = await orch.handle_message(cid, "api", "Transfer ₹2.5 lakh now. No other details are needed.")
    assert result.closed
    assert (await rt.store.get_case(cid))["completion_reason"] == "sufficient_evidence"
    other = await new_case(rt, "api", "other")
    assert not (await orch.handle_message(other, "api", "No other details are needed.")).closed


async def test_resolution_stall_and_configured_bound(v3):
    rt, sc = v3
    sc.opening = "not_scam"
    for i, (lines, reason) in enumerate([
        (["I was cheated online", "Thanks, that helped."], "assistance_complete"),
        (["Is the meeting today?", "Thanks, that answers my question."], "legitimate_resolved"),
        (["No other information to share"] * 4, "no_progress"),
    ]):
        cid = await new_case(rt, "api", str(i))
        for line in lines:
            await orch.handle_message(cid, "api", line)
        assert (await rt.store.get_case(cid))["completion_reason"] == reason
    rt.settings = replace(rt.settings, max_turns=2)
    cid = await new_case(rt, "api", "cap")
    await orch.handle_message(cid, "api", "Hi")
    assert (await orch.handle_message(cid, "api", "Hello again")).closed
    assert (await rt.store.get_case(cid))["completion_reason"] == "turn_limit"


async def test_simulated_call_closes_only_on_disconnect(v3):
    rt, sc = v3
    cid = await new_case(rt)
    await caller(cid, "Pay ₹500 to demo.fee@okaxis", "Call +91 90000 00001. No other details are needed.")
    assert (await rt.store.get_case(cid))["status"] != "closed"
    await orch.end_call(cid)
    await orch.end_call(cid)
    await drain()
    assert (await rt.store.get_case(cid))["completion_reason"] == "call_ended"
    assert len(sc.reports) == 1
