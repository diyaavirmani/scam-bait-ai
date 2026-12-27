"""Signed speech turns with real ensemble, router and persistence. Provider scores are fixtures."""
import asyncio
from dataclasses import replace
from xml.etree import ElementTree as ET

import httpx
import pytest

from app.detection import ensemble
from app.detection.ensemble import detect_opening, recheck
from app.orchestrator.intent import Intent
from app.privacy import install_store_hooks
from app.voice import state
from test_v3_orch_support import drain, v3  # noqa: F401
from test_v3_voice_channels import BASE, CALL, FORM, INCOMING, app, post

OFFER = "Congratulations, you've been selected for our new role. Pay ₹850 as a refundable registration fee today."
ACCOUNT = "Your account will be blocked unless you verify now at https://restore.example.invalid/check."
INVESTMENT = "We guarantee 40 percent returns in one week. Pay ₹1200 today."
AMBIGUOUS = "Hello, I am calling regarding your account."
HELP = "Someone asked me to pay a registration fee. Is this genuine?"


@pytest.fixture
async def line(v3, monkeypatch):
    rt, scripted = v3
    state.reset()
    rt.settings = replace(rt.settings, app_mode="live", public_base_url=BASE, voice_enabled=True,
                          voice_transport="gather", consent_required=True, consent_notice_version="v1",
                          twilio_phone_number=FORM["To"], voice_demo_caller=FORM["From"],
                          twilio_account_sid=FORM["AccountSid"], twilio_auth_token="voice-fixture")
    install_store_hooks(rt.store)
    # Restore the real detector functions the v3 fixture substitutes. Supply only
    # the provider observations so routing and prompt choices remain under test.
    monkeypatch.setattr(ensemble, "detect_opening", detect_opening)
    monkeypatch.setattr(ensemble, "recheck", recheck)

    def scores(primary, secondary, category="other"):
        async def chat(step, kwargs):
            if step == "flag":
                return {"p_scam": primary, "is_scam": primary >= .5, "scam_type": category,
                        "risk": "high" if primary > .8 else "none"}
            return await scripted.model(step, kwargs)

        async def decisions(**kwargs):
            return {"answers": [{"name": "is_scam", "type": "predicate", "probability": secondary}]}

        rt.cerebras.handler = chat
        rt.openai.decisions = decisions

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=BASE) as client:
        yield client, rt, scores
        await drain()
    state.reset()


async def consent(client, digit="2", **fields):
    prompt = ET.fromstring((await post(client, INCOMING, **fields)).content)
    assert prompt.find("Gather").get("input") == "dtmf"
    response = await post(client, INCOMING + "?consent=v1", Digits=digit, **fields)
    assert ET.fromstring(response.content).find("Gather").get("input") == "speech"
    return state.get_call(fields.get("CallSid", CALL)).case_id


async def speak(client, text, turn=1, **fields):
    response = await post(client, f"/voice/gather?turn={turn}", SpeechResult=text, **fields)
    assert response.status_code == 200
    return ET.fromstring(response.content)


def prompts(rt, step):
    return [req for req in rt.cerebras.calls if req["step"] == step]


@pytest.mark.parametrize("line_text,category,kind", [
    (OFFER, "job_task", "amount"),
    (ACCOUNT, "kyc_phishing", "url"),
    (INVESTMENT, "investment_trading", "amount"),
])
async def test_suspicion_on_first_statement_uses_only_caller_evidence(line, line_text, category, kind):
    client, rt, scores = line
    scores(.97, .91, category)
    cid = await consent(client)
    reply = await speak(client, line_text)
    assert reply.findtext("Gather/Say")
    row = await rt.store.get_case(cid)
    assert row["fraud_assessment"] == "suspected" and row["scam_type"] == category
    assert row["conversation_mode"] == "persona" and row["synthetic"]
    request, = prompts(rt, "persona")
    assert "Meena" in request["messages"][0]["content"]
    caller, agent = await rt.store.list_messages(cid)
    assert caller["text"] == line_text and agent["delivery"] == "returned"
    records = await rt.store.list_intel(cid)
    assert kind in {r["kind"] for r in records}
    assert all(r["message_id"] == caller["id"] for r in records)


@pytest.mark.parametrize("line_text", [
    "I'm calling to confirm tomorrow's meeting.",
    "Hello, I'm with the courier. Your parcel will arrive tomorrow afternoon.",
])
async def test_legitimate_caller_never_triggers_engagement_or_transfer(line, line_text):
    client, rt, scores = line
    scores(.03, .05, "not_a_scam")
    cid = await consent(client, "1")
    response = await speak(client, line_text)
    await drain()
    assert [item.tag for item in response] == ["Say", "Hangup"]
    assert not prompts(rt, "persona")
    row = await rt.store.get_case(cid)
    assert row["status"] == "closed" and row["fraud_assessment"] == "legitimate"
    assert row["completion_reason"] == "legit_close"


async def test_ambiguous_account_opener_clarified_before_reassessment(line):
    client, rt, scores = line
    scores(.52, .53)
    cid = await consent(client)
    response = await speak(client, AMBIGUOUS)
    assert response.findtext("Gather/Say").endswith("?")
    first = await rt.store.get_case(cid)
    assert first["fraud_assessment"] == "needs_review" and first["conversation_mode"] == "clarification"
    assert not prompts(rt, "persona")
    scores(.98, .99, "kyc_phishing")
    await speak(client, ACCOUNT, 2)
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "suspected"
    assert AMBIGUOUS in prompts(rt, "flag")[-1]["messages"][1]["content"]


@pytest.mark.parametrize("statement,intent", [
    (HELP, Intent.VERIFY),
    ("I'm reporting a scam. A stranger asked me to send money.", Intent.REPORT),
])
async def test_quoted_demand_goes_directly_to_guidance_even_in_practice(line, statement, intent):
    client, rt, scores = line
    scores(.98, .98)
    cid = await consent(client)
    response = await speak(client, statement)
    assert response.findtext("Gather/Say")
    assert (await rt.store.get_case(cid))["conversation_mode"] == "assistance"
    event, = [e for e in await rt.store.events_for_case(cid) if e.type == "message.received"]
    assert event.data["participant"]["intent"] == intent
    assert not rt.cerebras.calls and not await rt.store.list_intel(cid)


@pytest.mark.parametrize("withdrawal", ["Please stop this call.", "I withdraw my consent."])
async def test_stop_suppresses_pending_conversation_and_future_turns(line, withdrawal):
    client, rt, scores = line
    scores(.98, .96, "job_task")
    cid = await consent(client)
    await speak(client, OFFER)
    count = len(rt.cerebras.calls)
    for number, statement in enumerate([withdrawal, INVESTMENT], start=2):
        assert [item.tag for item in await speak(client, statement, number)] == ["Hangup"]
    await drain()
    row = await rt.store.get_case(cid)
    assert row["completion_reason"] == "sender_stop" and row["transport_status"] == "ended"
    assert (await rt.store.list_messages(cid))[-1]["text"] == withdrawal
    assert len(rt.cerebras.calls) == count


@pytest.mark.parametrize("disclosure,language", [
    ("मैंने उन्हें पैसे भेज दिए हैं।", "hi"),
    ("Mere account se paise kat gaye.", "hinglish"),
])
async def test_language_switch_on_recognised_text_preserves_protection(line, disclosure, language):
    client, rt, scores = line
    scores(.52, .54)
    cid = await consent(client)
    await speak(client, AMBIGUOUS)
    result = await speak(client, disclosure, 2)
    assert result.findtext("Gather/Say")
    replies = [e.data for e in await rt.store.events_for_case(cid) if e.type == "persona.reply"]
    assert replies[-1]["language"] == language and replies[-1]["mode"] == "guidance"
    assert not prompts(rt, "persona")


async def test_change_from_performing_a_scenario_to_seeking_help(line):
    client, rt, scores = line
    scores(.98, .95, "investment_trading")
    cid = await consent(client)
    await speak(client, INVESTMENT)
    assert len(prompts(rt, "persona")) == 1
    await speak(client, "Actually, I'm reporting a scam.", 2)
    await speak(client, "Okay.", 3)
    assert (await rt.store.get_case(cid))["conversation_mode"] == "assistance"
    assert len(prompts(rt, "persona")) == 1


async def test_concurrent_calls_keep_history_and_practice_permission_separate(line):
    client, rt, scores = line
    scores(.98, .94)
    other = {"CallSid": "CA_OTHER", "From": "+12025550188"}
    first, second = await asyncio.gather(consent(client), consent(client, "1", **other))
    await asyncio.gather(speak(client, OFFER), speak(client, INVESTMENT, **other))
    requests = {r["case_id"]: r["messages"] for r in prompts(rt, "persona")}
    assert set(requests) == {first, second}
    assert "Meena" in requests[first][0]["content"] and "Meena" not in requests[second][0]["content"]
    assert "40 percent" not in str(requests[first]) and "registration" not in str(requests[second])
    assert (await rt.store.get_case(first))["synthetic"] and not (await rt.store.get_case(second))["synthetic"]
    assert (await rt.store.list_messages(first))[0]["text"] == OFFER
    assert (await rt.store.list_messages(second))[0]["text"] == INVESTMENT


async def test_eligible_caller_choosing_ordinary_consent_never_enters_practice(line):
    client, rt, scores = line
    scores(.98, .96, "job_task")
    cid = await consent(client, "1")
    await speak(client, OFFER)
    request, = prompts(rt, "persona")
    assert not (await rt.store.get_case(cid))["synthetic"]
    assert "Meena" not in request["messages"][0]["content"]
    assert "STRATEGY (neutral)" in request["messages"][0]["content"]


@pytest.mark.parametrize("allowed", ["", "+12025550180"])
async def test_practice_digit_cannot_authorise_itself(line, allowed):
    client, rt, _ = line
    rt.settings = replace(rt.settings, voice_demo_caller=allowed)
    disclosure = await post(client, INCOMING)
    assert "fictional" not in disclosure.text
    response = await post(client, INCOMING + "?consent=v1", Digits="2")
    assert [item.tag for item in ET.fromstring(response.content)] == ["Hangup"]
    assert not await rt.store.list_cases() and not rt.cerebras.calls


async def test_initial_suspicion_alone_never_launches_practice_before_final_review(line):
    client, rt, scores = line
    scores(.98, .02, "job_task")
    cid = await consent(client)
    await speak(client, OFFER)
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "needs_review"
    assert all("Meena" not in req["messages"][0]["content"] for req in prompts(rt, "persona"))


async def test_recorded_instructions_do_not_trigger_persona(line):
    client, rt, scores = line
    scores(.97, .98, "kyc_phishing")
    cid = await consent(client)
    await speak(client, "This is an automated message. Press 1 to verify your account immediately.")
    await drain()
    assert (await rt.store.get_case(cid))["interaction_type"] == "automated"
    assert not prompts(rt, "persona")
