"""Voice bridge review fixes, from the reviewer's reproduction scripts (fake GPT-Live, fake Twilio, no network):

1. A slow orchestrator at hang-up: no line is cancelled inside handle_call_transcript, and the lines it had no time
   for are handed over after the seal, so they are stored masked and flagged late (t2_shutdown B).
2. Barge-in is judged on complete words, and Hindi, Hinglish and English acknowledgements never interrupt (t4).
3. A malformed Twilio frame is ignored and counted; it never fails the call (t4 marks).
4. A stop during the pre-start flush: nothing reaches GPT-Live after session.close (t5).
5. A stalled GPT-Live socket cannot block stop and mark handling (bounded sends).
"""
import asyncio
import json
import time

import pytest

import app.orchestrator as orch
from app.voice import bridge, state
from app.voice import live_protocol as lp
from app.voice.playback import PlaybackTracker, is_backchannel, split_partial
from test_a2_fakes import a2_cleanup  # noqa: F401  (fixture: closes the SQLite stores)
from test_v3_voice_bridge import (CALL, CASE, STREAM, audio, bridge_metrics, caller, env,  # noqa: F401  (env: fixture)
                                  playback, start_call, started_call, statuses, stop_call)
from test_v3_voice_fakes import FakeLiveServer, FakeTwilio, media_message, mulaw_b64, start_messages, until

LINES = ["I am calling from your bank", "your card is blocked", "give me the UPI ID", "send to fraud@upi"]


# ---------- 1. slow orchestrator at hang-up ----------
async def test_slow_orchestrator_at_hangup_cancels_no_line_and_hands_the_rest_over_late(env, monkeypatch):
    monkeypatch.setattr(bridge, "UTTERANCE_PAUSE_S", 0.05)
    monkeypatch.setattr(bridge, "SIDE_TASK_WAIT_S", 0.5)
    sealed: list = []
    started, finished, cancelled, late, order = [], [], [], [], []

    async def slow_handle(case_id, role, text, final, **kw):
        if sealed:  # the orchestrator after end_call: stored and flagged late, no model work
            late.append(text)
            order.append(("late", text))
            return None
        started.append(text)
        order.append(("handle", text))
        try:
            await asyncio.sleep(0.4)  # classification and extraction model calls
        except asyncio.CancelledError:
            cancelled.append(text)
            raise
        finished.append(text)
        return None

    async def fake_end(case_id, *, failed=False):
        sealed.append(case_id)
        order.append(("end", None))
    monkeypatch.setattr(orch, "handle_call_transcript", slow_handle)
    monkeypatch.setattr(orch, "end_call", fake_end)
    tw, task, br = await started_call(env)
    for text in LINES:
        await caller(env["live"].conn, text + " ")
        await asyncio.sleep(0.12)  # longer than the pause: each is its own line
    await stop_call(tw, task)
    await until(lambda: len(finished) + len(late) == len(LINES), 3)  # the in-flight line finishes on its own
    assert cancelled == []
    assert started + late == LINES and late  # every line reached the orchestrator once, in order
    assert order.index(("end", None)) < order.index(("late", late[0]))  # handed over only after the seal
    m = bridge_metrics(env)["transcript"]
    assert m["lines_late"] == len(late) and m["lines_running_at_end"] == 1


async def test_lines_left_at_hangup_are_stored_masked_and_flagged_late(tmp_path, monkeypatch, a2_cleanup):
    """The real orchestrator and SQLite store, with extraction slowed down: every caller line becomes a stored,
    masked message; the ones handed over after the seal are flagged late."""
    import app.extraction
    from test_a2_fakes import install

    def handler(step, kw):
        if step == "call_batch":
            return {"is_scam": True, "p_scam": 0.9, "scam_type": "kyc", "intel": [], "summary": "UPI request."}
        if step == "report":
            return {"summary": "s", "scam_type": "kyc", "modus_operandi": "m", "key_points": [],
                    "suspect_identifiers": [], "risk": "high", "recommended_action": "r"}
        return {"is_scam": True, "p_scam": 0.9, "scam_type": "kyc", "risk": "high", "reason": "upi"}
    real_extract = app.extraction.extract

    def slow_extract(text):
        time.sleep(0.4)
        return real_extract(text)
    monkeypatch.setattr(app.extraction, "extract", slow_extract)
    rt = await install(tmp_path, handler)
    orch.reset_state()
    state.reset()
    live = await FakeLiveServer().start()
    monkeypatch.setattr(lp, "LIVE_URL", live.url)
    monkeypatch.setattr(bridge, "UTTERANCE_PAUSE_S", 0.05)
    monkeypatch.setattr(bridge, "SIDE_TASK_WAIT_S", 0.5)
    import dataclasses
    rt.settings = dataclasses.replace(rt.settings, openai_api_key="test-key")
    case = await rt.store.get_or_create_case("call", f"call:{CALL}")
    state.register_call(CALL, case["id"], "***1234")
    lines = LINES[:3] + ["send to fraud@upi, the OTP is 482913"]
    try:
        tw = FakeTwilio()
        for msg in start_messages(STREAM, CALL, state.issue_token(CALL), case["id"]):
            tw.push(msg)
        task = asyncio.create_task(bridge.handle_stream(tw))
        await until(lambda: live.conns and live.conn.of(lp.COMMENTARY_APPEND))
        br = bridge.ACTIVE[CALL]
        for text in lines:
            await caller(live.conn, text + " ")
            await asyncio.sleep(0.12)
        tw.push({"event": "stop", "streamSid": STREAM, "stop": {"callSid": CALL}})
        await asyncio.wait_for(task, 20)
        for _ in range(100):
            if not orch._tasks:
                break
            await asyncio.sleep(0.05)
        msgs = await rt.store.list_messages(case["id"])
        stored = [m["text"] for m in msgs if m["role"] == "scammer"]
        assert stored == LINES[:3] + ["send to fraud@upi, the OTP is [redacted]"]
        late = [e.data for e in rt.bus.of("message.received") if e.data.get("late")]
        assert late and all(d["late_reason"] == "after_call_end" for d in late)
        assert [d["text"] for d in late] == stored[len(stored) - len(late):]
        assert br.metrics()["transcript"]["lines_late"] == len(late)
        assert "482913" not in json.dumps([e.data for e in rt.bus.events])
    finally:
        await live.stop()


# ---------- 2. barge-in on complete words, Hindi and Hinglish acknowledgements ----------
def test_acknowledgements_in_english_hinglish_and_hindi_are_backchannels():
    for text in ["theek hai", "ठीक है", "haan ji theek hai", "ok sir", "Theek hai, madam.", "sahi", "bilkul",
                 "बिल्कुल", "हाँ जी", "achha ji", "acha", "thik hai", "hmmm", "Mm-hmm.", "uh huh", "okay..",
                 "yes sir", "right, right", "sahi hai", "जी हाँ", "accha"]:
        assert is_backchannel(text), text
    for text in ["hai", "sir", "sir listen", "theek hai but who is this", "stop", "Ac", "रुकिए", "hello"]:
        assert not is_backchannel(text), text


def test_split_partial_holds_back_a_word_still_being_transcribed():
    assert split_partial("Ac") == ("", "Ac")
    assert split_partial("haan Ac") == ("haan ", "Ac")
    assert split_partial("Accha ") == ("Accha ", "")
    assert split_partial("theek hai.") == ("theek hai.", "")
    assert split_partial("ठीक है।") == ("ठीक है।", "")
    assert split_partial("") == ("", "")


def test_tracker_judges_only_complete_words():
    tr = PlaybackTracker(gap_s=0.5)
    r, _, _ = tr.add_audio(800, 0.0)
    assert tr.caller_speech("Ac", 0.1) is None and tr.word_pending()
    assert tr.caller_speech("cha", 0.15) is None
    assert tr.caller_pause() is None  # "Accha" with nothing after it: an acknowledgement
    assert tr.caller_speech(" theek", 0.2) is None and tr.caller_speech(" hai.", 0.25) is None
    assert not tr.word_pending()
    assert tr.caller_speech(" Wa", 0.3) is None and tr.caller_speech("it", 0.35) is None
    assert tr.caller_pause() is r  # "Wait" with nothing after it: an interruption
    tr2 = PlaybackTracker(gap_s=0.5)
    r2, _, _ = tr2.add_audio(800, 0.0)
    assert tr2.caller_speech(" ", 0.05) is None and r2.caller_first_at is None  # whitespace is no speech
    assert tr2.caller_speech("Stop", 0.1) is None
    assert tr2.caller_speech(" ", 0.12) is r2  # the boundary completes the word


@pytest.mark.parametrize("deltas", [
    ["Ac", "cha "], ["theek ", "hai "], ["Hm", "m "], ["ठीक ", "है"], ["haan ", "ji"], ["ok ", "sir."],
    ["Ac", "cha", " theek", " hai"], ["haan", " ji", " sahi", " hai"], ["बिल्", "कुल"]])
async def test_split_and_hindi_acknowledgements_never_interrupt(env, monkeypatch, deltas):
    monkeypatch.setattr(bridge, "WORD_HOLD_S", 0.1)
    tw = FakeTwilio(auto_ack=True, ack_delay=5.0)  # long playback: the response stays playing
    tw, task, br = await started_call(env, tw)
    conn = env["live"].conn
    await audio(conn, 3)
    await until(lambda: len(br.pending_marks) == 3)
    for d in deltas:
        await caller(conn, d)
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.3)  # longer than the word hold
    assert tw.events("clear") == []
    await stop_call(tw, task)


async def test_real_interruption_clears_once_and_a_lone_word_after_the_hold(env, monkeypatch):
    monkeypatch.setattr(bridge, "WORD_HOLD_S", 0.1)
    tw = FakeTwilio(auto_ack=True, ack_delay=5.0)
    tw, task, br = await started_call(env, tw)
    conn = env["live"].conn
    await audio(conn, 3)
    await until(lambda: len(br.pending_marks) == 3)
    for d in ("Ac", "cha", " wait", " who", " gave", " you", " my", " number?"):
        await caller(conn, d)
    await until(lambda: tw.events("clear"))
    await asyncio.sleep(0.2)
    assert len(tw.events("clear")) == 1
    await until(lambda: (1, "interrupted") in playback(env))  # playback events are emitted from a task
    await audio(conn, 2)  # a new response after the clear
    await until(lambda: len(br.pending_marks) == 2)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await caller(conn, "Stop")  # one word and no boundary: judged once the hold expires
    await until(lambda: len(tw.events("clear")) == 2)
    assert loop.time() - t0 >= 0.09
    await until(lambda: (2, "interrupted") in playback(env))
    await stop_call(tw, task)
    assert bridge_metrics(env)["interruption_latency_ms"]["count"] == 2


# ---------- 3. malformed Twilio frames ----------
def test_protocol_parsers_reject_malformed_frames_without_raising():
    assert lp.twilio_mark_name({"event": "mark", "mark": "m2"}) is None
    assert lp.twilio_mark_name({"event": "mark"}) is None
    assert lp.twilio_mark_name({"event": "mark", "mark": {"name": 7}}) is None
    assert lp.twilio_mark_name({"event": "mark", "mark": {"name": "m3"}}) == "m3"
    assert lp.twilio_media_payload({"event": "media", "media": "AAAA"}) is None
    assert lp.twilio_media_payload({"event": "media", "media": {"payload": 5}}) is None
    assert lp.twilio_media_payload({"event": "media", "media": {"track": "outbound", "payload": "AA"}}) == ""
    assert lp.twilio_media_payload({"event": "media", "media": {"track": "inbound", "payload": "AA=="}}) == "AA=="


async def test_malformed_twilio_frames_are_ignored_and_counted(env):
    tw, task, br = await started_call(env, FakeTwilio(auto_ack=False))
    conn = env["live"].conn
    await audio(conn, 2)
    await until(lambda: len(br.pending_marks) == 2)
    for bad in ({"event": "mark", "streamSid": STREAM, "mark": "m2"}, {"event": "mark", "streamSid": STREAM},
                {"event": "mark", "mark": {"name": 7}}, {"event": "media", "media": "AAAA"},
                {"event": "media", "media": {"payload": 5}}, ["not", "an", "object"], "text frame"):
        tw.push(bad)
    tw.push({"event": "mark", "streamSid": STREAM, "mark": {"name": "m1"}})
    await until(lambda: br.pending_marks == {"m2"})
    tw.push(media_message(STREAM, mulaw_b64(160)))
    await until(lambda: env["live"].conn.of(lp.INPUT_AUDIO_APPEND))  # media still flows
    assert not task.done()
    await stop_call(tw, task)
    assert br.end_reason == "twilio_stop" and statuses(env)[-1] == ("ended", "ended")
    assert bridge_metrics(env)["twilio_malformed"] == 7


async def test_malformed_frame_before_start_is_skipped(env):
    tw = FakeTwilio()
    tw.push(["not", "an", "object"])
    for msg in start_messages(STREAM, CALL, state.issue_token(CALL), CASE):
        tw.push(msg)
    task = asyncio.create_task(bridge.handle_stream(tw))
    await until(lambda: CALL in bridge.ACTIVE and bridge.ACTIVE[CALL].live_started.is_set())
    await stop_call(tw, task)
    assert env["log"]["end"] == [CASE] and tw.closed != 1008


# ---------- 4. stop during the pre-start flush ----------
async def test_stop_during_prestart_flush_sends_nothing_after_session_close(env, monkeypatch):
    monkeypatch.setattr(bridge, "CLOSE_WAIT_S", 0.3)
    live = env["live"]
    live.answer_close = False  # record what arrives
    tw, task = await start_call(env, auto_started=False)
    await until(lambda: live.conns and live.conn.of(lp.SESSION_START))
    br = bridge.ACTIVE[CALL]
    orig = br._send_live

    async def slow_send(msg):  # a GPT-Live socket a little slow to drain
        if msg["type"] == lp.INPUT_AUDIO_APPEND:
            await asyncio.sleep(0.01)
        return await orig(msg)
    monkeypatch.setattr(br, "_send_live", slow_send)
    for _ in range(150):
        tw.push(media_message(STREAM, mulaw_b64(160)))
    await until(lambda: len(br.prestart) == 150)
    await live.conn.send({"type": "session.started", "session": {"id": "s1"}})
    await until(lambda: len(live.conn.of(lp.INPUT_AUDIO_APPEND)) >= 5)  # the flush is running
    tw.push({"event": "stop", "streamSid": STREAM, "stop": {"callSid": CALL}})
    await asyncio.wait_for(task, 10)
    await asyncio.sleep(0.1)
    kinds = [m["type"] for m in live.conn.received]
    assert lp.SESSION_CLOSE in kinds and kinds[-1] == lp.SESSION_CLOSE  # nothing after session.close
    assert lp.INSTRUCTIONS_APPEND not in kinds and lp.COMMENTARY_APPEND not in kinds  # no greeting after stop
    assert len(live.conn.of(lp.INPUT_AUDIO_APPEND)) < 150
    m = bridge_metrics(env)
    assert m["prestart_flushed_ms"] + m["prestart_dropped_ms"] == m["prestart_buffered_ms"] == 3000


# ---------- 5. a stalled GPT-Live socket ----------
async def test_stalled_gpt_live_send_cannot_block_stop(env, monkeypatch):
    monkeypatch.setattr(bridge, "SEND_TIMEOUT_S", 0.3)
    tw, task, br = await started_call(env)
    stall = asyncio.Event()

    async def stalled_send(data):  # the peer stopped reading: send waits for the buffer to drain, forever
        await stall.wait()
    monkeypatch.setattr(br.live, "send", stalled_send)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    tw.push(media_message(STREAM, mulaw_b64(160)))
    tw.push({"event": "mark", "streamSid": STREAM, "mark": {"name": "m1"}})
    tw.push({"event": "stop", "streamSid": STREAM, "stop": {"callSid": CALL}})
    try:
        await asyncio.wait_for(asyncio.shield(task), 5)
    finally:
        stall.set()
        if not task.done():
            task.cancel()
    assert loop.time() - t0 < 2.5
    assert env["log"]["end"] == [CASE] and tw.closed is not None and CALL not in bridge.ACTIVE
    errors = [e.data for e in env["bus"].of("call.status") if e.data["status"] == "error"]
    assert [e["detail"] for e in errors] == ["GPT-Live send timed out after 0.3 s"]
    assert errors[0]["transport"] == "failed" and statuses(env)[-1] == ("ended", "failed")
    assert bridge_metrics(env)["send_timeouts"] == 1


async def test_stalled_gpt_live_at_shutdown_bounds_session_close(env, monkeypatch):
    monkeypatch.setattr(bridge, "SEND_TIMEOUT_S", 0.3)
    tw, task, br = await started_call(env)
    stall = asyncio.Event()

    async def stalled_send(data):
        await stall.wait()
    monkeypatch.setattr(br.live, "send", stalled_send)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    tw.push({"event": "stop", "streamSid": STREAM, "stop": {"callSid": CALL}})  # no media: only session.close stalls
    try:
        await asyncio.wait_for(asyncio.shield(task), 5)
    finally:
        stall.set()
        if not task.done():
            task.cancel()
    assert loop.time() - t0 < 2.5 and env["log"]["end"] == [CASE]
    m = bridge_metrics(env)
    assert m["send_timeouts"] == 1 and m["transcript"]["close_sent"] is False
    assert statuses(env)[-1] == ("ended", "ended")  # the caller hung up first: not a transport failure
