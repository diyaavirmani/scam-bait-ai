"""Synthetic local WebSocket traffic. No real call, inference, or provider account is used."""
import asyncio

import pytest

from app.voice import bridge, live_protocol as lp
from test_v3_voice_bridge import CALL, STREAM, env, start_call, stop_call  # noqa: F401
from test_v3_voice_fakes import media_message, mulaw_b64, until


@pytest.mark.parametrize("handshake", [
    {"type": "session.started", "session": {"id": "fixture", "audio": {"format": {"type": "audio/pcm", "rate": 24000}}}},
    {"type": "session.started", "session": {}},
    {"type": "session.started", "session": {"id": "unexpected-storage", "store": True}},
    {"type": "error", "error": {"code": "model_not_found", "message": "private-description"}},
])
async def test_unconfirmed_or_incompatible_live_session_cannot_receive_audio(env, handshake, caplog, monkeypatch):
    monkeypatch.setattr(bridge, "LIVE_START_TIMEOUT_S", 30)
    tw, task = await start_call(env, auto_started=False)
    try:
        await until(lambda: env["live"].conns and env["live"].conn.of(lp.SESSION_START))
        conn = env["live"].conn
        tw.push(media_message(STREAM, mulaw_b64(160)))
        await conn.send(handshake)
        await asyncio.wait_for(asyncio.shield(task), 5)
        assert not conn.of(lp.INPUT_AUDIO_APPEND)
        assert not conn.of(lp.INSTRUCTIONS_APPEND)
        events = [ev.data for ev in env["bus"].of("call.status")]
        assert all(e["status"] != "live" for e in events)
        assert any(e["transport"] == "failed" for e in events)
        assert "private-description" not in str(events) + caplog.text
        assert CALL not in bridge.ACTIVE
    finally:
        if not task.done():
            await stop_call(tw, task)


async def test_only_valid_negotiated_audio_is_relayed_and_provider_detail_stays_private(env, caplog):
    tw, task = await start_call(env, auto_started=False)
    try:
        await until(lambda: env["live"].conns and env["live"].conn.of(lp.SESSION_START))
        conn = env["live"].conn
        assert conn.of(lp.SESSION_START)[0]["session"]["store"] is False
        audio = mulaw_b64(160)
        await conn.send({"type": lp.OUTPUT_AUDIO_DELTA, "delta": audio})
        await conn.send({"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": "unexpected-before-start"})
        await conn.send({"type": lp.SESSION_STARTED, "session": {"id": "test", "audio": {"format": lp.AUDIO_FORMAT}}})
        await until(lambda: conn.of(lp.COMMENTARY_APPEND))
        await conn.send({"type": lp.OUTPUT_AUDIO_DELTA, "delta": "not-a-frame"})
        await conn.send({"type": lp.OUTPUT_AUDIO_DELTA, "delta": audio})
        await conn.send({"type": lp.ERROR, "error": {"code": "private-detail"}})
        await conn.send({"type": lp.SESSION_CLOSED, "reason": "private-detail"})
        await asyncio.wait_for(asyncio.shield(task), 3)
        assert [m["media"]["payload"] for m in tw.events("media")] == [audio]
        assert not env["log"]["handle"]
        assert "private-detail" not in caplog.text + str(env["bus"].of("call.status"))
    finally:
        if not task.done():
            await stop_call(tw, task)


@pytest.mark.parametrize("seconds", [float("inf"), float("nan"), 10 ** 500, -1, False])
def test_unusable_session_duration_is_never_recorded(seconds):
    assert lp.usage_seconds({"usage": {"seconds": seconds}}) is None
