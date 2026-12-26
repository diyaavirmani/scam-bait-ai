"""Voice bridge fixes from the second verification review (fake GPT-Live, fake Twilio, no network):

N10  A Twilio send that times out or fails on the socket starts the shutdown at once: GPT-Live is closed, the call
     ends with transport failed and a clear end reason, playback tracking stops and a persona line that was not
     played is delivered as unknown, never as played or interrupted (t13_twilio_stall_zombie).
#9   An acknowledgement split across the moment persona playback starts ("Ac" | "cha", "theek" | "hai") does not
     interrupt; a real interruption still clears exactly once (t12_word_across_response_start).
     Media payloads that are not base64 never reach GPT-Live; they are dropped and counted as malformed (t9).
     Orchestrator work a finished bridge leaves running is not referenced forever.
"""
import asyncio

import pytest

from app.voice import bridge
from app.voice import live_protocol as lp
from app.voice.playback import PlaybackTracker
from test_v3_voice_bridge import (CALL, STREAM, audio, bridge_metrics, caller, env, persona,  # noqa: F401  (env)
                                  started_call, statuses, stop_call)
from test_v3_voice_fakes import FakeTwilio, media_message, mulaw_b64, stop_message, until


# ---------- N10: a failed Twilio socket ends the call ----------
class StallingTwilio(FakeTwilio):
    """A Twilio socket that stops draining: from the first media frame on, send_text never completes."""

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.stall = asyncio.Event()
        self.stalled = False

    async def send_text(self, text: str) -> None:
        if '"media"' in text or self.stalled:
            self.stalled = True
            await self.stall.wait()
        return await super().send_text(text)


class BrokenTwilio(FakeTwilio):
    """A Twilio socket whose sends fail once media starts (the connection is gone), with no stop from Twilio.
    stop_first: Twilio sent stop and closed the socket, and the bridge has not read the stop yet."""

    def __init__(self, stop_first: bool = False, **kw) -> None:
        super().__init__(**kw)
        self.stop_first = stop_first
        self.broken = False

    async def send_text(self, text: str) -> None:
        if '"media"' in text and not self.broken:
            self.broken = True
            if self.stop_first:
                self.push(stop_message(STREAM, CALL))
        if self.broken:
            from starlette.websockets import WebSocketDisconnect
            raise WebSocketDisconnect(1006)
        return await super().send_text(text)


async def _persona_speaks(conn, chunks: int = 30) -> None:
    await persona(conn, "Namaste ji, main Meena bol rahi hoon, aap kaun? ")
    for _ in range(chunks):
        await audio(conn, 1)


def _errors(env) -> list[dict]:
    return [e.data for e in env["bus"].of("call.status") if e.data["status"] == "error"]


def _persona_deliveries(env) -> list:
    return [h["delivery"] for h in env["log"]["handle"] if h["role"] == "persona"]


async def test_twilio_send_timeout_ends_the_call_failed_and_closes_gpt_live(env, monkeypatch):
    monkeypatch.setattr(bridge, "SEND_TIMEOUT_S", 0.3)
    tw = StallingTwilio(auto_ack=True)
    tw, task, br = await started_call(env, tw)
    conn = env["live"].conn
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await _persona_speaks(conn)
    await caller(conn, "I am calling from SBI ")
    try:
        await asyncio.wait_for(asyncio.shield(task), 4)  # no stop from Twilio: the bridge ends the call itself
    finally:
        tw.stall.set()
        if not task.done():
            tw.push(stop_message(STREAM, CALL))
            await asyncio.wait_for(task, 8)
    assert loop.time() - t0 < 3.0
    assert conn.of(lp.SESSION_CLOSE) and conn.closed_by_server  # GPT-Live closed, not left running (and billing)
    assert [(e["detail"], e["transport"]) for e in _errors(env)] == [("Twilio send timed out after 0.3 s", "failed")]
    assert statuses(env)[-1] == ("ended", "failed")
    m = bridge_metrics(env)
    assert m["end_reason"] == "twilio_send_timeout" and m["send_timeouts"] == 1
    assert m["responses"]["interrupted"] == 0 and m["responses"]["played"] == 0 and m["clears_sent"] == 0
    assert _persona_deliveries(env) == ["unknown"]  # never reached the caller: not played, not interrupted
    assert tw.events("media") == []  # the stalled frame never completed; nothing else was tried


async def test_twilio_socket_error_on_send_ends_the_call_failed(env):
    tw = BrokenTwilio(auto_ack=True)
    tw, task, br = await started_call(env, tw)
    conn = env["live"].conn
    await _persona_speaks(conn)
    try:
        await asyncio.wait_for(asyncio.shield(task), 4)
    finally:
        if not task.done():
            tw.push(stop_message(STREAM, CALL))
            await asyncio.wait_for(task, 8)
    assert conn.of(lp.SESSION_CLOSE)
    errors = _errors(env)
    assert [(e["detail"], e["transport"]) for e in errors] == [
        ("Twilio socket failed on send: WebSocketDisconnect", "failed")]
    assert statuses(env)[-1] == ("ended", "failed")
    m = bridge_metrics(env)
    assert m["end_reason"] == "twilio_send_error" and m["send_timeouts"] == 0
    assert m["responses"]["interrupted"] == 0 and m["responses"]["played"] == 0
    assert _persona_deliveries(env) == ["unknown"]


async def test_send_error_racing_a_hang_up_is_not_a_failure(env):
    """Twilio sent stop and closed the socket; a persona send fails before the bridge has read the stop. The call
    ended normally."""
    tw = BrokenTwilio(stop_first=True, auto_ack=True)
    tw, task, br = await started_call(env, tw)
    await _persona_speaks(env["live"].conn, chunks=3)
    await asyncio.wait_for(task, 4)
    assert _errors(env) == [] and statuses(env)[-1] == ("ended", "ended")
    assert bridge_metrics(env)["end_reason"] == "twilio_stop"


async def test_persona_speech_after_twilio_is_gone_is_never_delivered_as_played(env):
    """The last response had fully played when the Twilio socket went; the persona kept talking. Its line covers
    audio that never reached Twilio, so it is unknown even though the response before it was played."""
    from app.voice.playback import delivery_for
    tw, task, br = await started_call(env, FakeTwilio(auto_ack=True, ack_delay=0.0))
    await audio(env["live"].conn, 1)
    await until(lambda: br.tracker.current is not None and not br.pending_marks)  # acknowledged, within the gap
    br._twilio_gone = True  # the reader saw the socket close
    await br._on_audio(mulaw_b64(800))
    await br._on_transcript("persona", {"delta": "Namaste ji, ", "start_ms": 0, "end_ms": 0})
    responses = list(br._utt["persona"].responses)
    br.tracker.finalize(br._now())
    assert br.tracker.current.state == "played" and delivery_for(responses) == "unknown"
    assert br.unsent_bytes == 800 and br.tracker.marks_sent == 1  # no mark registered for unsent audio
    await stop_call(tw, task)


async def test_send_timeout_after_the_hang_up_is_counted_but_not_a_failure(env, monkeypatch):
    monkeypatch.setattr(bridge, "SEND_TIMEOUT_S", 0.3)
    tw = StallingTwilio(auto_ack=True)
    tw, task, br = await started_call(env, tw)
    br._stopping = True  # the caller's stop has been read; the call is already ending
    await audio(env["live"].conn, 1)
    await until(lambda: br.send_timeouts == 1, 3)
    tw.stall.set()
    tw.push(stop_message(STREAM, CALL))
    await asyncio.wait_for(task, 8)
    assert _errors(env) == [] and statuses(env)[-1] == ("ended", "ended")


# ---------- #9: an acknowledgement split across the start of playback ----------
@pytest.mark.parametrize("before,after", [
    (["Ac"], ["cha "]), (["Hm"], ["m "]), (["haa"], ["n ji "]), (["theek "], ["hai "]), (["Ac"], ["cha"]),
    (["ठीक "], ["है"]), (["haan ", "Ac"], ["cha ", "theek ", "hai"]), (["ok "], ["sir."])])
async def test_acknowledgement_split_across_playback_start_does_not_interrupt(env, monkeypatch, before, after):
    monkeypatch.setattr(bridge, "WORD_HOLD_S", 0.3)  # the default: deltas a few ms apart join, even under load
    tw = FakeTwilio(auto_ack=True, ack_delay=5.0)  # long playback: the response stays playing
    tw, task, br = await started_call(env, tw)
    conn = env["live"].conn
    for d in before:
        await caller(conn, d)
    await asyncio.sleep(0.02)
    await audio(conn, 3)
    await until(lambda: len(br.pending_marks) == 3)
    for d in after:
        await caller(conn, d)
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.5)  # longer than the word hold
    assert tw.events("clear") == []
    assert br.tracker.current.state == "queued"
    await stop_call(tw, task)


@pytest.mark.parametrize("before,after", [
    (["Ac"], ["cha ", "wait ", "who ", "is ", "this "]), (["Wa"], ["it"]), (["theek "], ["hai ", "but ", "who "]),
    (["I am from SBI "], ["sir "])])
async def test_real_interruption_across_playback_start_clears_once(env, monkeypatch, before, after):
    monkeypatch.setattr(bridge, "WORD_HOLD_S", 0.3)
    tw = FakeTwilio(auto_ack=True, ack_delay=5.0)
    tw, task, br = await started_call(env, tw)
    conn = env["live"].conn
    for d in before:
        await caller(conn, d)
    await asyncio.sleep(0.02)
    await audio(conn, 3)
    await until(lambda: len(br.pending_marks) == 3)
    for d in after:
        await caller(conn, d)
        await asyncio.sleep(0.02)
    await until(lambda: tw.events("clear"))
    await asyncio.sleep(0.5)  # longer than the word hold: no second clear
    assert len(tw.events("clear")) == 1
    await stop_call(tw, task)
    assert bridge_metrics(env)["responses"]["interrupted"] == 1


def test_tracker_carries_a_word_across_the_start_of_a_response():
    tr = PlaybackTracker(gap_s=0.5, hold_s=0.3)
    assert tr.caller_speech("Ac", 0.0) is None  # nothing playing: never judged
    r, _, _ = tr.add_audio(800, 0.05)
    assert tr.caller_speech("cha ", 0.1) is None  # "Accha": an acknowledgement
    assert tr.caller_speech("theek", 0.15) is None and tr.word_pending()
    assert tr.caller_pause() is None  # "theek" with nothing after it
    assert tr.caller_speech(" who", 0.2) is None and tr.caller_speech(" is", 0.25) is r


def test_tracker_judges_words_before_the_response_only_as_context():
    tr = PlaybackTracker(gap_s=0.5, hold_s=0.3)
    tr.caller_speech("I am calling from your bank ", 0.0)  # said before the persona spoke: never judged
    r, _, _ = tr.add_audio(800, 0.05)
    assert tr.caller_speech("haan ", 0.1) is None
    tr2 = PlaybackTracker(gap_s=0.5, hold_s=0.3)
    tr2.caller_speech("theek ", 0.0)
    r2, _, _ = tr2.add_audio(800, 0.05)
    assert tr2.caller_speech("hai ", 0.1) is None  # "theek hai"
    tr3 = PlaybackTracker(gap_s=0.5, hold_s=0.3)
    tr3.caller_speech("from SBI ", 0.0)
    r3, _, _ = tr3.add_audio(800, 0.05)
    assert tr3.caller_speech("sir ", 0.1) is r3  # "sir" alone is no acknowledgement


def test_tracker_drops_context_older_than_the_word_hold():
    tr = PlaybackTracker(gap_s=5.0, hold_s=0.3)
    tr.caller_speech("Ac", 0.0)
    r, _, _ = tr.add_audio(800, 0.1)
    assert tr.caller_speech("cha ", 0.5) is r  # "Ac" was complete 0.3 s later: "cha" is a word of its own
    tr2 = PlaybackTracker(gap_s=5.0, hold_s=0.3)
    tr2.caller_speech("theek ", 0.0)
    r2, _, _ = tr2.add_audio(800, 0.1)
    assert tr2.caller_speech("hai ", 0.5) is r2


def test_tracker_carries_a_word_from_the_previous_response():
    tr = PlaybackTracker(gap_s=0.2, hold_s=0.3)
    r1, _, _ = tr.add_audio(800, 0.0)
    assert tr.caller_speech("Ac", 0.0) is None
    r2, _, _ = tr.add_audio(800, 0.25)  # a new response after the gap; r1 still has marks pending
    assert r2 is not r1
    assert tr.caller_speech("cha ", 0.3) is None


# ---------- media payloads that are not base64 ----------
def test_media_payload_must_be_base64():
    good = mulaw_b64(160)
    assert lp.twilio_media_payload({"event": "media", "media": {"payload": good}}) == good
    for bad in ["!!!not-base64-482913", "\u00e9\u00e9\u00e9\u00e9", "AAA", "AAAAA===", "AA=A", "AA AA"]:
        assert lp.twilio_media_payload({"event": "media", "media": {"payload": bad}}) is None, bad


async def test_media_that_is_not_base64_is_dropped_and_counted(env):
    tw, task, br = await started_call(env)
    for bad in ["!!!not-base64-482913", "\u00e9\u00e9\u00e9\u00e9", "AAA"]:
        tw.push(media_message(STREAM, bad))
    good = mulaw_b64(160)
    tw.push(media_message(STREAM, good))
    await until(lambda: env["live"].conn.of(lp.INPUT_AUDIO_APPEND))
    await stop_call(tw, task)
    assert [m["audio"] for m in env["live"].conn.of(lp.INPUT_AUDIO_APPEND)] == [good]
    m = bridge_metrics(env)
    assert m["twilio_malformed"] == 3 and m["audio_in_ms"] == 20


async def test_media_that_is_not_base64_is_not_buffered_before_start(env):
    from test_v3_voice_bridge import start_call
    tw, task = await start_call(env, auto_started=False)
    await until(lambda: env["live"].conns and env["live"].conn.of(lp.SESSION_START))
    br = bridge.ACTIVE[CALL]
    tw.push(media_message(STREAM, "not base64!"))
    tw.push(media_message(STREAM, mulaw_b64(160)))
    await until(lambda: len(br.prestart) == 1 and br.twilio_malformed == 1)
    await stop_call(tw, task)


# ---------- orchestrator work left running is not referenced forever ----------
async def test_lingering_task_reference_is_dropped_after_the_limit(monkeypatch):
    monkeypatch.setattr(bridge, "LINGER_MAX_S", 0.1)
    before = bridge.LINGER_STATS["dropped"]
    hung = asyncio.create_task(asyncio.Event().wait())
    quick = asyncio.create_task(asyncio.sleep(0.01))
    bridge._linger(hung)
    bridge._linger(quick)
    assert hung in bridge._LINGERING and quick in bridge._LINGERING
    await asyncio.sleep(0.05)
    assert quick not in bridge._LINGERING and hung in bridge._LINGERING
    await asyncio.sleep(0.15)
    assert hung not in bridge._LINGERING and not hung.done()  # dropped, not cancelled
    assert bridge.LINGER_STATS["dropped"] == before + 1  # only the hung one is counted
    hung.cancel()
