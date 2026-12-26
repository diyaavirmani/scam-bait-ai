"""Offline assistance routing through the real orchestrator, SQLite and scripted providers."""
import asyncio
from collections import Counter

import pytest

import app.orchestrator as orch
from app.guidance import reports_loss
from app.persona.memory import memory
from app.voice import live_protocol as lp
from assistance_cases import AMBIGUOUS, FOLLOWUPS, HELP, LEGIT, LOSS, SCAM
from test_v3_orch_support import Listener, caller, drain, new_case, v3  # noqa: F401
from test_v3_voice_bridge import CASE, audio, env, started_call, stop_call  # noqa: F401
from test_v3_voice_fakes import until


@pytest.mark.parametrize("text", LOSS)
def test_completed_loss_claim(text):
    assert reports_loss(text)


@pytest.mark.parametrize("text", HELP + LEGIT + AMBIGUOUS + SCAM)
def test_no_completed_loss_claim(text):
    assert not reports_loss(text)


async def test_synthetic_routing(v3):
    """Counts assess routing under controlled detector outputs, not the accuracy of any live model."""
    rt, sc = v3
    counts, errors = Counter(), []
    groups = (("reported_loss", LOSS), ("help", HELP), ("possible_loss", AMBIGUOUS),
              ("legitimate", LEGIT), ("suspected", SCAM), ("followup", FOLLOWUPS))
    for label, cases in groups:
        for example in cases:
            cid = await new_case(rt, "api", f"api:assist{counts['total']}")
            # Stress help requests with an adverse detector, let legitimate and scam controls pass through.
            sc.opening = "not_scam" if label == "legitimate" else "scam"
            if label == "followup":
                opening, sc.opening, text = example
                await orch.handle_message(cid, "api", opening)
            else:
                text = example
            reply = await orch.handle_message(cid, "api", text)
            case = await rt.store.get_case(cid)
            kind = case.get("assistance_kind") or ("reported_loss" if case["victim_report"] else "")
            assisted = case["conversation_mode"] == "assistance" and reply.mode == "guidance"
            expected = label not in ("legitimate", "suspected")
            counts["total"] += 1
            counts["tp" if assisted else "fn"] += int(expected)
            counts["fp" if assisted else "tn"] += int(not expected)
            counts["baited"] += int(expected and reply.mode == "bait")
            if not expected:
                ok = not assisted and not kind and case["fraud_assessment"] == label
                ok = ok and reply.mode == ("bait" if label == "suspected" else "neutral")
            else:
                ok = assisted and kind == ("help" if label == "followup" else label)
                ok = ok and "1930" in reply.text
                if label != "followup":
                    ok = ok and not await rt.store.list_intel(cid)
                if label == "possible_loss":
                    ok = ok and case["fraud_assessment"] == "needs_review"
            counts[label] += int(ok)
            if not ok:
                errors.append((text, label, kind, case["fraud_assessment"], reply.mode))
    print("Synthetic assistance", dict(counts), {k: len(v) for k, v in groups})
    assert not errors, errors


async def test_protection_survives_reload_and_newly_reported_loss(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:reload")
    await orch.handle_message(cid, "api", HELP[3])
    assert (await rt.store.get_case(cid))["assistance_kind"] == "help"
    await drain()
    orch.reset_state()
    memory._cases.clear()
    for message in (LOSS[6], "Thank you"):
        assert (await orch.handle_message(cid, "api", message)).mode == "guidance"
        case = await rt.store.get_case(cid)
        assert case["victim_report"] and case["assistance_kind"] == "reported_loss"
    assert not await rt.store.list_intel(cid)
    assert sc.calls["persona"] == 0


async def test_help_replaces_a_pending_persona_response(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:race")
    sc.gates["persona"] = asyncio.Event()
    first, _, clarification = FOLLOWUPS[0]
    earlier = asyncio.create_task(orch.handle_message(cid, "api", first))
    await until(lambda: sc.calls["persona"])
    later = asyncio.create_task(orch.handle_message(cid, "api", clarification))
    await until(lambda: orch._states[cid].scammer_count == 2)
    sc.gates["persona"].set()
    a, b = await asyncio.gather(earlier, later)
    assert a.coalesced and not a.text
    assert b.mode == "guidance"
    assert [m["text"] for m in await rt.store.list_messages(cid) if m["role"] == "persona"] == [b.text]


async def test_call_receives_same_protection_and_cancels_batch(v3):
    rt, sc = v3
    cid = await new_case(rt)
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    first, _, clarification = FOLLOWUPS[0]
    await caller(cid, first)
    assert listener.modes == ["persona"]
    await caller(cid, clarification, LOSS[6])
    assert listener.modes == ["persona", "assistance"]
    case = await rt.store.get_case(cid)
    assert case["fraud_assessment"] == "needs_review"
    assert case["assistance_kind"] == "reported_loss"
    assert not await rt.store.list_intel(cid)


async def test_voice_discards_pending_persona_audio_when_help_takes_priority(env):
    tw, task, br = await started_call(env)
    try:
        conn = env["live"].conn
        await orch._notify_call(CASE, "persona", "detector_final_scam")
        await audio(conn, 2)
        await until(lambda: len(br.pending_marks) == 2)
        await orch._notify_call(CASE, "assistance", "victim_report")
        await audio(conn, 2)  # tail of the same response
        await until(lambda: br.audio_out_bytes == 3200)
        assert tw.events("clear") and len(tw.events("media")) == 2
        assert br.withheld_bytes == 1600
        await until(lambda: len(conn.of(lp.COMMENTARY_APPEND)) == 2)
        assert "1930" in conn.of(lp.COMMENTARY_APPEND)[-1]["content"]
        await audio(conn, 1)  # new guidance response can play
        await until(lambda: len(tw.events("media")) == 3)
    finally:
        await stop_call(tw, task)


@pytest.mark.parametrize("text,kind", [
    ("Mere paise nahi kat gaye.", ""),
    ("Mere account se paise nahi kate.", ""),
    ("Maybe I lost my wallet.", ""),
    ("I lost my savings in May.", "reported_loss"),
    ("I sent a message about a scam.", ""),
    ("I forwarded a scam message to my mother. Can you help?", "help"),
    ("I was cheated on by my girlfriend.", ""),
    ("Someone said I have been scammed. Is it true?", "help"),
    ("I received a message saying pay ₹500 to fake@bank. Is it a scam?", "help"),
    ("I got this SMS: send your OTP. Is it genuine?", "help"),
    ("Maine scammer ko payment kar di.", "reported_loss"),
    ("Mujhe ek WhatsApp message aaya, kya ye fraud hai?", "help"),
    ("I've just paid a fake seller.", "reported_loss"),
    ("I never paid a scammer.", ""),
    ("I shared my OTP by mistake. What do I do?", "help"),
    ("I didn't pay. They asked me to send money to scam@okbank. Is this real?", "help"),
    ("I got their text. Now send me ₹500.", ""),
    ("I received money in my bank account.", ""),
])
def test_reported_speech_payments_and_negation(text, kind):
    from app.guidance import assistance_kind
    assert assistance_kind(text) == kind


async def test_quoted_demand_does_not_become_the_senders_demand(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:quote")
    r = await orch.handle_message(cid, "api", '"Pay ₹350 to reactivate your KYC." Is this genuine?')
    assert r.mode == "guidance" and sc.calls["persona"] == 0
    assert (await rt.store.get_case(cid))["assistance_kind"] == "help"
    assert not await rt.store.list_intel(cid)


async def test_request_arriving_during_reply_persistence_suppresses_delivery(v3, monkeypatch):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:delivery-race")
    original = orch._remember
    started, release = asyncio.Event(), asyncio.Event()

    async def delay(st, role, *args, **kwargs):
        if role == "persona" and not started.is_set():
            started.set()
            await release.wait()
        return await original(st, role, *args, **kwargs)

    monkeypatch.setattr(orch, "_remember", delay)
    first, _, clarification = FOLLOWUPS[0]
    earlier = asyncio.create_task(orch.handle_message(cid, "api", first))
    await asyncio.wait_for(started.wait(), 3)
    later = asyncio.create_task(orch.handle_message(cid, "api", clarification))
    await until(lambda: orch._states[cid].scammer_count == 2)
    release.set()
    a, b = await asyncio.gather(earlier, later)
    assert a.coalesced and not a.text and b.mode == "guidance"
    replies = [e for e in await rt.store.events_for_case(cid) if e.type == "persona.reply"]
    assert [e.data["mode"] for e in replies] == ["guidance"]


async def test_honeypot_loss_does_not_create_offender_evidence(v3):
    import httpx
    from fastapi import FastAPI

    from app.channels import router
    from test_v3_orch_support import assert_agree

    rt, sc = v3
    server = FastAPI()
    server.include_router(router)
    text = "Maine ek scammer ko ₹15,000 bhej diye. Ab mujhe kya karna chahiye?"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server), base_url="http://test") as client:
        response = await client.post("/api/v1/honeypot", json={
            "sessionId": "assistance", "message": {"sender": "scammer", "text": text, "timestamp": 1}})
    assert response.status_code == 200
    result = response.json()
    assert result["meta"]["persona"] == "safety_guidance" and "1930" in result["reply"]
    cid = (await rt.store.get_or_create_case("api", "api:assistance"))["id"]
    assert (await assert_agree(rt, cid))["assistance_kind"] == "reported_loss"
    assert (await rt.store.list_messages(cid))[0]["text"] == text
    assert sc.calls["persona"] == 0 and not await rt.store.list_intel(cid)


@pytest.mark.parametrize("text,helping", [
    ("I got it.", False),
    ("I received your payment.", False),
    ("Can you verify your KYC now?", False),
    ("Can you help me with my homework?", False),
    ("That was sent to me by a stranger.", True),
    ("Someone else sent me the previous message.", True),
    ("It was a forward from a stranger.", True),
    ("This is what they sent me earlier.", True),
    ("I didn't send this. It came from someone else.", True),
    ("Can you help me?", True),
])
def test_followup_requires_an_actual_reference_or_question(text, helping):
    from app.guidance import assistance_kind
    assert bool(assistance_kind(text, "Pay the penalty for expired KYC by tonight.")) is helping
