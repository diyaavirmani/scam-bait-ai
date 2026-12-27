"""Trial protocol: signed local POSTs, production orchestration and SQLite. No provider traffic."""
import asyncio
from dataclasses import replace
from xml.etree import ElementTree as ET

import httpx
import pytest

from app import main, orchestrator
from app.config import Settings
from app.providers import ProviderError
from app.providers.openai_client import OpenAIClient
from app.voice import gather, state
from test_v3_orch_support import SCAM_LINE, drain, v3  # noqa: F401
from test_v3_voice_channels import BASE, CALL, FORM, INCOMING, SIGNER, STATUS, app, post
from test_v3_voice_fakes import until

CONSENT = INCOMING + "?consent=v1"
FIRST = "/voice/gather?turn=1"


@pytest.fixture
async def calls(v3):
    rt, sc = v3
    rt.settings = replace(rt.settings, voice_enabled=True, voice_transport="gather", app_mode="live",
                          twilio_auth_token="voice-fixture", public_base_url=BASE, twilio_account_sid=FORM["AccountSid"],
                          twilio_phone_number=FORM["To"], consent_required=True, consent_notice_version="v1")
    state.reset()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=BASE) as client:
        yield client, rt, sc
    state.reset()


def xml(response):
    assert response.status_code == 200 and response.headers["content-type"].startswith("application/xml")
    assert response.headers["cache-control"] == "no-store"
    root = ET.fromstring(response.content)
    assert root.tag == "Response"
    assert {node.tag for node in root.iter()} <= {"Response", "Say", "Gather", "Hangup"}
    assert all(node.get("voice") == "Polly.Aditi" for node in root.iter("Say"))
    return root


async def test_decline_before_case_and_no_delayed_override(calls):
    client, rt, sc = calls
    prompt = xml(await post(client, INCOMING))
    assert prompt.find("Gather").get("action") == BASE + CONSENT
    assert "transcript" in prompt.findtext("Gather/Say")
    for url, data in [(FIRST, {"SpeechResult": SCAM_LINE}), (CONSENT, {"Digits": "9"}), (CONSENT, {"Digits": "1"})]:
        assert xml(await post(client, url, **data)).find("Gather") is None
    assert not await rt.store.list_cases() and not any(sc.calls.values())


async def test_signed_turn_requires_bound_account_number_query_and_session(calls):
    client, rt, sc = calls
    await post(client, CONSENT, Digits="1")
    assert not state.counts()["tokens"]
    for data in [{"To": "+12025550100"}, {"AccountSid": "another"}]:
        assert (await post(client, FIRST, **data)).status_code == 403
    assert (await client.post(FIRST, data=FORM)).status_code == 403
    sig = SIGNER.compute_signature(BASE + FIRST, FORM)
    r = await client.post(FIRST + "&other=1", data=FORM, headers={"X-Twilio-Signature": sig})
    assert r.status_code == 403
    for url, data in [("/voice/gather", {}), (FIRST, {"CallSid": "CA_unseen"}), (FIRST + "2", {})]:
        assert xml(await post(client, url, SpeechResult=SCAM_LINE, **data)).find("Gather") is None
    assert len(await rt.store.list_cases()) == 1 and not any(sc.calls.values())
    rt.settings = replace(rt.settings, voice_transport="stream")
    assert (await post(client, FIRST, SpeechResult=SCAM_LINE)).status_code == 403


@pytest.mark.parametrize("digit,language", [("1", "en-IN"), ("3", "hi-IN")])
async def test_locale_and_concurrent_retries_share_one_turn(calls, digit, language):
    client, rt, sc = calls
    start, retry = await asyncio.gather(*(post(client, CONSENT, Digits=digit) for _ in range(2)))
    assert start.content == retry.content
    node = xml(start).find("Gather")
    assert node.get("action") == BASE + FIRST and node.get("language") == language
    assert node.get("speechModel") == "experimental_conversations" and node.get("speechTimeout") == "2"
    assert node.get("actionOnEmptyResult") == "true"
    assert not any(sc.calls.values())
    one, two = await asyncio.gather(*(post(client, FIRST, SpeechResult=SCAM_LINE) for _ in range(2)))
    assert one.content == two.content and xml(one).find("Gather").get("language") == language
    assert sc.calls["detect"] == sc.calls["persona"] == 1
    case, = await rt.store.list_cases()
    events = await rt.store.events_for_case(case["id"])
    assert sum(e.data.get("consent") == "granted" for e in events) == 1
    assert len(await rt.store.list_messages(case["id"])) == 2
    assert state.get_call(CALL).gather.hops_used == 2
    changed = xml(await post(client, FIRST, SpeechResult="Different statement."))
    assert [node.tag for node in changed] == ["Hangup"]
    assert len(await rt.store.list_messages(case["id"])) == 2
    await post(client, STATUS, CallStatus="completed")
    assert xml(await post(client, FIRST, SpeechResult=SCAM_LINE)).find("Say") is None
    await drain()
    assert sc.calls["report"] == 1


@pytest.mark.parametrize("fields", [{}, {"SpeechResult": "   "}, {"Digits": "5"}] + [
    {"SpeechResult": SCAM_LINE, "Confidence": value} for value in ("0.12", "NaN", "1.1", "bad")])
async def test_unreliable_speech_never_becomes_evidence_and_shares_one_retry(calls, fields):
    client, rt, sc = calls
    await post(client, CONSENT, Digits="1")
    assert xml(await post(client, FIRST, **fields)).find("Gather") is not None
    assert xml(await post(client, "/voice/gather?turn=2")).find("Gather") is None
    await drain()
    case, = await rt.store.list_cases()
    assert case["completion_reason"] == "speech_unavailable"
    assert not await rt.store.list_messages(case["id"]) and not any(sc.calls.values())


async def test_low_confidence_stop_has_precedence(calls):
    client, rt, sc = calls
    await post(client, CONSENT, Digits="1")
    root = xml(await post(client, FIRST, SpeechResult="Please stop calling me.", Confidence="0.1"))
    assert [el.tag for el in root] == ["Hangup"]
    case, = await rt.store.list_cases()
    assert case["completion_reason"] == "sender_stop" and not sc.calls["persona"]


async def test_trial_budget_counts_consent_silence_and_final_action(calls):
    client, rt, sc = calls
    response = await post(client, CONSENT, Digits="1")
    for index in range(1, 9):
        action = xml(response).find("Gather").get("action").removeprefix(BASE)
        assert action == f"/voice/gather?turn={index}"
        line = SCAM_LINE if index == 1 else f"The reference for today's registration is part {index}."
        response = await post(client, action, SpeechResult=line if index != 3 else "")
        if xml(response).find("Gather") is None:
            break
    assert index == 7  # one consent action plus these seven speech actions
    assert state.get_call(CALL).gather.hops_used == gather.MAX_HOPS == 8
    assert xml(response).find("Gather") is None and "limit" in xml(response).findtext("Say")
    await drain()
    case, = await rt.store.list_cases()
    assert case["completion_reason"] == "trial_turn_limit" and sc.calls["report"] == 1
    assert await rt.store.count_messages(case["id"], "scammer") == 6


@pytest.mark.parametrize("end", ["timeout", "disconnect", "reviewer", "withdrawal"])
async def test_inflight_suppression_and_one_report(calls, monkeypatch, end):
    client, rt, sc = calls
    await post(client, CONSENT, Digits="1")
    cid = state.get_call(CALL).case_id
    sc.gates["persona"] = asyncio.Event()
    if end == "timeout":
        monkeypatch.setattr(gather, "TURN_SECONDS", .45)
    pending = asyncio.create_task(post(client, FIRST, SpeechResult=SCAM_LINE))
    await until(lambda: sc.calls["persona"] == 1)
    if end == "disconnect":
        await post(client, STATUS, CallStatus="completed", CallDuration="21")
    elif end == "reviewer":
        await orchestrator.finish_investigation(cid)
    elif end == "withdrawal":
        end_xml = xml(await post(client, FIRST, SpeechResult="Stop calling me."))
        assert [node.tag for node in end_xml] == ["Hangup"]
    root = xml(await asyncio.wait_for(pending, 2))
    assert root.find("Gather") is None and root.find("Hangup") is not None
    if end == "timeout":
        assert "try again" in root.findtext("Say")
    else:
        assert root.find("Say") is None
    sc.gates["persona"].set()
    await post(client, STATUS, CallStatus="completed")
    await post(client, STATUS, CallStatus="ringing")
    await drain()
    case = await rt.store.get_case(cid)
    assert case["status"] == "closed" and sc.calls["report"] == 1
    if end == "timeout":
        assert case["completion_reason"] == "voice_turn_timeout" and case["transport_status"] == "failed"
    if end == "withdrawal":
        assert case["completion_reason"] == "sender_stop"
    assert [m["text"] for m in await rt.store.list_messages(cid)] == [SCAM_LINE]
    assert xml(await post(client, FIRST, SpeechResult=SCAM_LINE)).find("Gather") is None


async def test_restart_recovers_practice_without_resuming(calls):
    client, rt, sc = calls
    rt.settings = replace(rt.settings, voice_demo_caller=FORM["From"])
    await post(client, CONSENT, Digits="2")
    await post(client, FIRST, SpeechResult=SCAM_LINE)
    await drain()
    state.reset()
    orchestrator.reset_state()
    assert await state.recover_interrupted_calls() == 1
    assert await state.recover_interrupted_calls() == 0
    assert xml(await post(client, CONSENT, Digits="2")).find("Gather") is None
    await drain()
    assert sc.calls["report"] == 1


def test_speech_not_provider_markup():
    node = ET.fromstring(gather.say("**Hill & Co** <Dial>fiction</Dial>\x01 https://test.invalid"))
    assert node.text == "Hill & Co <Dial>fiction</Dial>" and not list(node)


async def test_transport_catalog_and_health(monkeypatch):
    settings = Settings(voice_enabled=True, voice_transport="gather", live_model="",
                        public_base_url=BASE, app_mode="live", db_path="test.sqlite", api_key="test",
                        dashboard_token="operator", consent_required=True, consent_notice_version="v1",
                        twilio_auth_token="voice-fixture", twilio_account_sid=FORM["AccountSid"],
                        twilio_phone_number=FORM["To"], openai_api_key="fixture", cerebras_api_key="fixture")
    assert not settings.live_problems() and main.voice_check(settings)["configured"]
    assert Settings().voice_transport == "stream"
    for changes in ({"voice_transport": "other"}, {"consent_required": False},
                    {"voice_demo_caller": "*"}, {"voice_demo_caller": FORM["To"]}, {"twilio_account_sid": ""}):
        assert replace(settings, **changes).live_problems()
    async def models(self):
        return {settings.decisions_model}
    monkeypatch.setattr(OpenAIClient, "available_models", models)
    client = OpenAIClient(settings)
    try:
        assert (await client.self_test())["ok"]
        client.settings = replace(settings, voice_transport="stream", live_model="missing")
        with pytest.raises(ProviderError):
            await client.self_test()
        client.settings = settings
        monkeypatch.setattr(OpenAIClient, "available_models", lambda self: asyncio.sleep(0, result=set()))
        with pytest.raises(ProviderError):
            await client.self_test()
    finally:
        await client.client.close()
        await client.http.aclose()


async def test_missing_status_expires_without_claiming_duration(calls, monkeypatch):
    client, rt, sc = calls
    monkeypatch.setattr(gather, "CALL_SECONDS", .8)
    await post(client, CONSENT, Digits="1")
    await post(client, FIRST, SpeechResult=SCAM_LINE)
    entry = state.get_call(CALL)
    await until(lambda: entry.finalized)
    await drain()
    assert entry.gather.expiry is None and entry.duration_seconds is None
    case = await rt.store.get_case(entry.case_id)
    assert case["transport_status"] == "failed" and case["completion_reason"] == "voice_status_missing"
    assert sc.calls["report"] == 1


async def test_late_provider_return_cannot_resume_call(calls, monkeypatch):
    client, rt, sc = calls
    await post(client, CONSENT, Digits="1")
    gate = asyncio.Event()
    cancelled = asyncio.Event()

    async def delayed(step, kw):
        try:
            await gate.wait()
        except asyncio.CancelledError:
            cancelled.set()
            await gate.wait()
        return await sc.model(step, kw)

    rt.cerebras.handler = delayed
    monkeypatch.setattr(gather, "TURN_SECONDS", .6)
    try:
        response = await post(client, FIRST, SpeechResult=SCAM_LINE)
        assert xml(response).find("Gather") is None
        await asyncio.wait_for(cancelled.wait(), 2)
    finally:
        gate.set()
    await drain()
    cid = state.get_call(CALL).case_id
    assert [m["text"] for m in await rt.store.list_messages(cid)] == [SCAM_LINE]
    assert (await rt.store.get_case(cid))["completion_reason"] == "voice_turn_timeout"


async def test_invalid_spoken_output_is_withheld(calls, monkeypatch):
    client, rt, sc = calls
    await post(client, CONSENT, Digits="1")

    async def invalid(*args):
        from app.models import Reply
        return Reply(case_id=args[0], text='{"internal_status":"HTTP 503"}')

    monkeypatch.setattr(orchestrator, "handle_message", invalid)
    root = xml(await post(client, FIRST, SpeechResult=SCAM_LINE))
    assert root.find("Gather") is None and "HTTP" not in root.findtext("Say")
    case, = await rt.store.list_cases()
    assert case["completion_reason"] == "voice_reply_invalid"


async def test_private_code_is_masked_before_inference(calls):
    client, rt, sc = calls
    await post(client, CONSENT, Digits="1")
    await post(client, FIRST, SpeechResult="My OTP is 483912. Should I share it?")
    case, = await rt.store.list_cases()
    assert "483912" not in str(await rt.store.list_messages(case["id"]))
    assert "483912" not in str(await rt.store.events_for_case(case["id"]))
    assert "483912" not in str(rt.cerebras.calls)
