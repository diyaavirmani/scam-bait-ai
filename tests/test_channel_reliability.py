"""Signed local webhooks, real SQLite, isolated voice and messaging transports."""
import asyncio
from dataclasses import replace

import pytest

from app.channels import sms, telegram
from app.runtime import get_runtime
from app.voice import bridge, modes, state
from app.voice import live_protocol as lp
from test_b_telegram import _post, _update, env as telegram_env  # noqa: F401
from test_phase5_sms import SENDER, TO, messaging, sid  # noqa: F401
from test_v3_orch_support import drain, v3  # noqa: F401
from test_v3_voice_bridge import caller, env, started_call, stop_call  # noqa: F401
from test_v3_voice_channels import INCOMING, STATUS, post, voice  # noqa: F401
from test_v3_voice_fakes import until


async def test_service_pool_separates_destination_histories_and_preserves_global_stop(messaging, monkeypatch):
    rt, _, receive, sent, _ = messaging
    service, other = "MG" + "b" * 32, "+12025550198"
    rt.settings = replace(rt.settings, twilio_messaging_service_sid=service)

    async def sms_to(n, number, body):
        response = await receive(n, body, To=number, MessagingServiceSid=service)
        assert response.status_code == 200

    with monkeypatch.context() as patch:
        patch.setattr(sms, "_wake", lambda ref: None)
        await sms_to(1, TO, "I already sent them money.")
        await sms_to(2, other, "Hello")
        await sms_to(3, other, "Ji")
        await sms_to(3, other, "Ji")
    await sms.recover()
    await sms.drain()
    histories = {}
    for case in await rt.store.list_cases():
        assert not any(number in case["external_id"] for number in (SENDER, TO, other))
        messages = await rt.store.list_messages(case["id"])
        histories[case["id"]] = [m["text"] for m in messages if m["role"] == "scammer"]
    assert sorted(histories.values()) == [["Hello", "Ji"], ["I already sent them money."]]
    before = len(sent)
    await sms_to(4, TO, "STOP")
    await sms_to(5, other, "Hello again")
    await sms.drain()
    await drain()
    assert len(sent) == before
    assert all(case["completion_reason"] == "sms_opt_out" for case in await rt.store.list_cases())
    await sms_to(6, other, "START")
    await sms_to(7, TO, "Namaste")
    await sms.drain()
    assert len(await rt.store.list_cases()) == 3
    assert len(sent) == before + 1


async def test_late_assistance_message_cancels_superseded_reply_at_dispatch(messaging, monkeypatch):
    rt, _, receive, sent, _ = messaging
    record = sms._record

    async def inject(row, status, *args, **kwargs):
        await record(row, status, *args, **kwargs)
        if row["sid"] == sid(1) and status == "submitted":
            await receive(2, "मेरे पैसे कट गए हैं।")

    monkeypatch.setattr(sms, "_record", inject)
    await receive(1, "Hello")
    await sms.drain()
    rows = await rt.store._all("SELECT outcome FROM sms_inbox ORDER BY id")
    assert [row["outcome"] for row in rows] == ["canceled", "queued"]
    assert len(sent) == 1 and "1930" in sent[0][1]


async def test_mismatched_delivery_receipt_never_falls_back_to_sid(messaging):
    rt, sc, receive, sent, _ = messaging
    await receive(1, "Hello")
    await sms.drain()
    await receive(1001, path="/sms/status?ref=unrelated", MessageStatus="failed")
    assert (await rt.store._one("SELECT outcome FROM sms_inbox"))["outcome"] == "queued"
    await receive(1001, path="/sms/status", MessageStatus="delivered")
    assert (await rt.store._one("SELECT outcome FROM sms_inbox"))["outcome"] == "delivered"
    await receive(1001, "Outbound copy", MessageStatus="delivered")
    await sms.drain()
    assert sc.calls["detect"] == 1 and len(sent) == 1


async def test_privacy_available_before_consent_and_edits_never_change_state(telegram_env):
    rt = get_runtime()
    rt.settings = replace(rt.settings, consent_required=True, consent_notice_version="notice")
    update = _update(1, text="/privacy")
    await _post(telegram_env, update)
    await _post(telegram_env, update)
    await _post(telegram_env, {"update_id": 2, "edited_message": _update(2, text="/start")["message"]})
    assert telegram_env["sent"] == [("sendMessage", {"chat_id": 42, "text": telegram.PRIVACY_REPLY})]
    assert not telegram_env["orch"] and not telegram_env["store"].cases


@pytest.mark.parametrize("path,fields", [(STATUS, {"CallStatus": "completed"}),
                                         ("/voice/stream-status", {"StreamEvent": "stream-error"})])
async def test_early_terminal_callback_prevents_late_incoming_without_case(voice, path, fields):
    client, store = voice
    assert (await post(client, path, **fields)).status_code == 204
    assert "<Hangup" in (await post(client, INCOMING)).text
    assert not state.counts()["tokens"] and not await store.list_cases()


async def test_silence_check_in_resets_with_caller_speech_and_ends_once(env, monkeypatch):
    monkeypatch.setattr(bridge, "SILENCE_PROMPT_S", .1)
    monkeypatch.setattr(bridge, "SILENCE_END_S", .4)
    tw, task, br = await started_call(env)
    conn = env["live"].conn
    try:
        await until(lambda: len(conn.of(lp.COMMENTARY_APPEND)) == 2)
        await caller(conn, "जी सुन रहा हूँ।")
        await until(lambda: len(conn.of(lp.COMMENTARY_APPEND)) == 3)
        await asyncio.wait_for(asyncio.shield(task), 3)
        comments = [m["content"] for m in conn.of(lp.COMMENTARY_APPEND)]
        assert comments == [modes.GREETING_COMMENTARY, modes.SILENCE_COMMENTARY, modes.SILENCE_COMMENTARY]
        assert br.end_reason == "caller_silence" and env["log"]["end"] == [br.case_id]
        assert not bridge.ACTIVE and not state.counts()["tokens"]
    finally:
        if not task.done():
            await stop_call(tw, task)


async def test_silence_never_interrupts_automated_observation(env, monkeypatch):
    monkeypatch.setattr(bridge, "SILENCE_PROMPT_S", .15)
    monkeypatch.setattr(bridge, "SILENCE_END_S", .3)
    tw, task, br = await started_call(env)
    try:
        await br.on_mode("automated_observation", "recording")
        await asyncio.wait_for(asyncio.shield(task), 3)
        assert len(env["live"].conn.of(lp.COMMENTARY_APPEND)) == 1
        assert br.end_reason == "caller_silence"
    finally:
        if not task.done():
            await stop_call(tw, task)


async def test_spoken_disclosure_and_guidance_do_not_read_web_addresses(voice):
    client, _ = voice
    rt = get_runtime()
    rt.settings = replace(rt.settings, consent_required=True, consent_notice_version="local")
    prompt = (await post(client, INCOMING)).text
    assert "AI assistant" in prompt and "transcript" in prompt and "does not store call audio" in prompt
    assert "transcript" in modes.GREETING and "discards the call audio" in modes.GREETING
    assert "1930" in modes.ASSISTANCE_COMMENTARY and "bank" in modes.ASSISTANCE_COMMENTARY
    assert ".gov" not in modes.ASSISTANCE_COMMENTARY
