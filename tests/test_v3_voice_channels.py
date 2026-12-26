"""Local, signed provider callbacks and the production bridge. No provider connection."""
import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock
from xml.etree import ElementTree

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

from app import orchestrator
from app.config import Settings
from app.events import Bus
from app.runtime import Runtime, get_runtime, set_runtime
from app.store import Store
from app.voice import bridge, router, state
from app.voice import live_protocol as lp
from test_v3_orch_support import drain
from test_v3_voice_bridge import CALL, STREAM, env, started_call, stop_call  # noqa: F401
from test_v3_voice_fakes import FakeTwilio, mulaw_b64, start_messages, stop_message, until

BASE = "https://voice.example"
SIGNER = RequestValidator("voice-fixture")
FORM = {"CallSid": CALL, "AccountSid": "AC_TEST", "From": "+12025550111", "To": "+12025550122"}
INCOMING = "/voice/incoming"
STATUS = "/voice/status"


def app():
    instance = FastAPI()
    instance.include_router(router)
    return instance


async def post(client, path, **fields):
    data = {**FORM, **fields}
    return await client.post(path, data=data, headers={"X-Twilio-Signature": SIGNER.compute_signature(BASE + path, data)})


@pytest.fixture
async def voice(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    state.reset()
    orchestrator.reset_state()
    store = Store(str(tmp_path / "voice.db"))
    await store.init()
    cfg = Settings(twilio_auth_token="voice-fixture", twilio_account_sid="AC_TEST", public_base_url=BASE)
    set_runtime(Runtime(settings=cfg, store=store, bus=Bus(store)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=BASE) as client:
        yield client, store
    state.reset()
    orchestrator.reset_state()
    await store.close()


async def test_concurrent_incoming_retry_and_persisted_terminal_callback(voice, monkeypatch):
    client, store = voice
    calls = []
    async def finish(cid, **kwargs):
        calls.append(cid)
        await store.update_case(cid, status="closed", transport_status="ended")
    monkeypatch.setattr(orchestrator, "end_call", finish)
    responses = await asyncio.gather(*(post(client, INCOMING) for _ in range(3)))
    assert all("<Connect>" in r.text for r in responses)
    case, = await store.list_cases()
    state.reset()
    await post(client, STATUS, CallStatus="completed", CallDuration="81")
    assert calls == [case["id"]]
    state.reset()
    await post(client, STATUS, CallStatus="completed", CallDuration="81")
    await post(client, STATUS, CallStatus="in-progress")
    assert "<Stream " not in (await post(client, INCOMING)).text
    assert calls == [case["id"]] and len(await store.list_cases()) == 1
    statuses = [e.data for e in await store.events_for_case(case["id"]) if e.type == "call.status"]
    assert sum(s["status"] == "ringing" for s in statuses) == 1
    assert statuses[-1]["transport"] == "ended"
    assert any(s.get("duration_seconds") == 81 for s in statuses)


async def test_consent_before_case_or_media(voice):
    client, store = voice
    rt = get_runtime()
    rt.settings = replace(rt.settings, consent_required=True, consent_notice_version="v2")
    prompt = ElementTree.fromstring((await post(client, INCOMING)).text)
    gather = prompt.find("Gather")
    assert gather is not None and gather.attrib["input"] == "dtmf"
    callback = gather.attrib["action"].removeprefix(BASE)
    for digits in ("", "2"):
        assert "<Hangup" in (await post(client, callback, Digits=digits)).text
    assert not await store.list_cases()
    assert "<Connect>" in (await post(client, callback, Digits="1")).text
    case, = await store.list_cases()
    event, = await store.events_for_case(case["id"])
    assert event.data["consent_notice_version"] == "v2" and event.data["consent"] == "granted"


async def test_disabled_demo_and_unrelated_account_are_refused(voice):
    client, store = voice
    rt = get_runtime()
    assert (await post(client, INCOMING, AccountSid="AC_OTHER")).status_code == 403
    rt.settings = replace(rt.settings, app_mode="synthetic_demo")
    assert (await post(client, INCOMING)).status_code == 403
    rt.settings = replace(rt.settings, app_mode="local_dev", voice_enabled=False)
    assert (await post(client, INCOMING)).status_code == 403
    assert not await store.list_cases()


async def test_websocket_requires_twilio_signature(voice):
    with TestClient(app()) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/voice/stream") as socket:
                socket.send_json({"event": "stop"})


async def test_terminal_callback_wakes_active_bridge_and_flushes_last_line(env):
    rt = get_runtime()
    rt.settings = replace(rt.settings, twilio_auth_token="voice-fixture", public_base_url=BASE)
    tw, task, br = await started_call(env)
    try:
        await env["live"].conn.send({"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": "last words"})
        await until(lambda: br._utt["caller"].parts)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=BASE) as client:
            await post(client, "/voice/stream-status", StreamEvent="stream-error", StreamSid="MZ_other")
            assert not br._end.is_set()
            await post(client, STATUS, CallStatus="completed", CallDuration="17")
            await asyncio.wait_for(asyncio.shield(task), 3)
        assert [m["text"] for m in env["log"]["handle"]] == ["last words"]
        assert env["log"]["end"] == [br.case_id]
        assert not bridge.ACTIVE and tw.closed is not None
        assert env["bus"].of("call.status")[-1].data["duration_seconds"] == 17
    finally:
        if not task.done():
            await stop_call(tw, task)


@pytest.mark.parametrize("started", [True, False])
async def test_sender_stop_cuts_both_audio_directions_without_waiting_for_goodbye(voice, started):
    client, _ = voice
    await post(client, INCOMING)
    tw = FakeTwilio()
    br = bridge.CallBridge(tw, STREAM, CALL, state.get_call(CALL).case_id, get_runtime().settings)
    br.live = AsyncMock()
    frame = mulaw_b64(160)
    if started:
        await br._on_started({})
        await br._on_audio(frame)  # playback is queued and unacknowledged
        br.live.send.reset_mock()
    else:
        await br._on_media(frame)  # buffered until session.started

    await br.on_mode("closed", "sender_stop")
    await br._on_media(frame)
    await br._on_audio(frame)
    if not started:
        await br._on_started({})  # a late start must not release the buffer or greet
    br.live.send.assert_not_awaited()
    assert not br.prestart and len(tw.events("media")) == int(started)
    await asyncio.wait_for(br._end.wait(), 1)
    await asyncio.gather(*br._side)
    assert len(tw.events("clear")) == int(started)
    assert "grace" not in br._tasks


async def test_replayed_transcript_event_is_not_a_second_observation(env):
    tw, task, br = await started_call(env)
    ev = {"type": lp.INPUT_TRANSCRIPT_DELTA, "event_id": "segment-1", "delta": "yes "}
    for msg in [ev, ev, dict(ev, event_id="segment-2")]:
        await env["live"].conn.send(msg)
    await until(lambda: env["log"]["handle"])
    await stop_call(tw, task)
    assert [m["text"] for m in env["log"]["handle"]] == ["yes yes"]


async def test_other_stream_cannot_replace_active_call_or_interrupt_playback(env):
    tw, task, br = await started_call(env)
    try:
        other = FakeTwilio()
        for msg in start_messages("MZ_other", CALL, state.issue_token(CALL), br.case_id):
            other.push(msg)
        other.push(stop_message("MZ_other", CALL))
        assert await bridge.handle_stream(other) is None
        tw.push(stop_message("MZ_other", CALL))
        tw.push({"event": "dtmf", "streamSid": STREAM})
        await until(lambda: br.dtmf_events or br._end.is_set())
        assert not br._end.is_set()
    finally:
        await stop_call(tw, task)


@pytest.mark.parametrize("status", ["busy", "failed", "no-answer"])
async def test_failed_call_stays_failed_on_late_completed_callback(voice, monkeypatch, status):
    client, store = voice
    monkeypatch.setattr(orchestrator, "_schedule_report", lambda *args: None)
    await post(client, INCOMING)
    await post(client, STATUS, CallStatus=status)
    await post(client, STATUS, CallStatus="completed", CallDuration="0")
    case, = await store.list_cases()
    assert (case["status"], case["transport_status"]) == ("closed", "failed")
    assert (await store.last_transition(case["id"], "mode"))["reason_code"] == "call_failed"
    assert not state.counts()["tokens"]


@pytest.mark.parametrize("changes", [{"mediaFormat": {"encoding": "wav", "sampleRate": 8000, "channels": 1}},
                                    {"accountSid": "AC_OTHER"}, {"customParameters": {"case_id": "c_wrong"}}])
async def test_stream_rejects_wrong_format_account_or_case(voice, changes):
    client, store = voice
    await post(client, INCOMING)
    case, = await store.list_cases()
    tw = FakeTwilio()
    connected, start = start_messages(STREAM, CALL, state.issue_token(CALL), case["id"])
    if "customParameters" in changes:
        start["start"]["customParameters"].update(changes["customParameters"])
    else:
        start["start"].update(changes)
    for msg in [connected, start, stop_message(STREAM, CALL)]:
        tw.push(msg)
    assert await bridge.handle_stream(tw) is None
    assert tw.closed == bridge.POLICY_VIOLATION and not bridge.ACTIVE


async def test_unbridged_call_receives_terminal_callback_after_memory_sweep(voice, monkeypatch):
    client, store = voice
    monkeypatch.setattr(orchestrator, "_schedule_report", lambda *args: None)
    await post(client, INCOMING)
    monkeypatch.setattr(state, "STALE_ENTRY_S", 0)
    assert state.sweep() == 1
    await post(client, STATUS, CallStatus="completed", CallDuration="22")
    case, = await store.list_cases()
    assert case["status"] == "closed" and case["transport_status"] == "ended"


async def test_terminal_commit_failure_retries_once_and_allows_later_callback(voice, monkeypatch):
    client, store = voice
    reports = []
    monkeypatch.setattr(orchestrator, "_schedule_report", lambda cid, *_: reports.append(cid))
    await post(client, INCOMING)
    cid = state.get_call(CALL).case_id
    await store.add_message(cid, "scammer", "Can you hear me?")
    commit = store.commit_state
    unavailable = AsyncMock(side_effect=OSError("temporary write failure"))
    monkeypatch.setattr(store, "commit_state", unavailable)
    async with asyncio.timeout(3):
        await post(client, STATUS, CallStatus="completed")
    assert unavailable.await_count == 2 and not reports
    assert (await store.get_case(cid))["status"] != "closed"
    monkeypatch.setattr(store, "commit_state", commit)
    for _ in range(2):
        await post(client, STATUS, CallStatus="completed")
    await drain()
    case = await store.get_case(cid)
    assert (case["status"], case["transport_status"]) == ("closed", "ended")
    assert reports == [cid]


async def test_startup_closes_interrupted_voice_cases_without_reopening_or_replaying(voice, monkeypatch):
    client, store = voice
    reports = []
    monkeypatch.setattr(orchestrator, "_schedule_report", lambda cid, *_: reports.append(cid))
    await post(client, INCOMING)
    live = state.get_call(CALL).case_id
    await store.update_case(live, transport_status="live")
    mid = await store.add_message(live, "scammer", "Did my call go through?")
    await post(client, INCOMING, CallSid="CA_unbridged")
    silent = state.get_call("CA_unbridged").case_id
    await state.emit_status("CA_unbridged", "completed")  # crash before the close transaction
    untouched = await store.new_case("call", "call:CA_synthetic")
    await store.update_case(untouched["id"], synthetic=1)

    state.reset()
    orchestrator.reset_state()
    await store.close()
    await store.init()
    async with asyncio.timeout(3):
        assert await state.recover_interrupted_calls() == 2
        assert await state.recover_interrupted_calls() == 0
        await post(client, STATUS, CallStatus="completed", CallDuration="6")
        await drain()
    active = await store.get_case(live)
    assert (active["status"], active["transport_status"], active["completion_reason"]) == (
        "closed", "failed", "call_failed")
    assert [m["id"] for m in await store.list_messages(live)] == [mid]
    assert (await store.get_case(silent))["transport_status"] == "ended"
    assert (await store.get_case(untouched["id"]))["status"] != "closed"
    assert reports.count(live) == 1
    assert not (await store.dashboard_totals(600))["active_calls"]
    assert "<Hangup" in (await post(client, INCOMING)).text
