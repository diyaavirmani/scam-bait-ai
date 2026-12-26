"""v3 voice bridge against a fake GPT-Live server and a fake Twilio socket: neutral start and mode changes (DEFECT 1),
pre-start audio (DEFECT 6), barge-in and playback delivery (DEFECT 5, 8), deterministic shutdown (DEFECT 7),
private captions (DEFECT 12), transport status (P0-7), metrics and usage (P1-8)."""
import asyncio
import json
import logging
import re

import pytest

import app.orchestrator as orch
from app.config import Settings
from app.runtime import Runtime, set_runtime
from app.voice import bridge, modes, state
from app.voice import live_protocol as lp
from test_a2_fakes import a2_cleanup  # noqa: F401  (fixture: closes the SQLite stores)
from test_v3_voice_fakes import (FakeBus, FakeLiveServer, FakeTwilio, media_message, mulaw_b64, start_messages,
                                 stop_message, until)

CALL = "CA_V3_0001"
STREAM = "MZ_V3_0001"
CASE = "c_0000000v3abc"
AUDIO = mulaw_b64(800)  # 100 ms of mu-law


@pytest.fixture
async def env(monkeypatch):
    state.reset()
    bus = FakeBus()
    set_runtime(Runtime(settings=Settings(openai_api_key="test-key", live_model="gpt-live-1",
                                          twilio_auth_token="t", public_base_url="https://x.example"),
                        store=None, bus=bus))
    live = await FakeLiveServer().start()
    monkeypatch.setattr(lp, "LIVE_URL", live.url)
    monkeypatch.setattr(bridge, "UTTERANCE_PAUSE_S", 0.1)
    monkeypatch.setattr(bridge, "CLOSE_WAIT_S", 1.0)
    monkeypatch.setattr(bridge, "RESPONSE_GAP_S", 0.15)
    log = {"handle": [], "end": [], "nudges": {}, "order": []}

    async def fake_handle(case_id, role, text, final, *, start_ms=None, end_ms=None, delivery=None):
        log["handle"].append({"case": case_id, "role": role, "text": text, "final": final, "start_ms": start_ms,
                              "end_ms": end_ms, "delivery": delivery})
        log["order"].append(("handle", role))
        return log["nudges"].get(text)

    async def fake_end(case_id, *, failed=False):
        log["end"].append(case_id)
        log["order"].append(("end", None))
    monkeypatch.setattr(orch, "handle_call_transcript", fake_handle)
    monkeypatch.setattr(orch, "end_call", fake_end)
    state.register_call(CALL, CASE, "***1234")
    yield {"bus": bus, "live": live, "log": log}
    await live.stop()


async def start_call(env, tw=None, auto_started=True, start_delay=0.0):
    env["live"].auto_started = auto_started
    env["live"].start_delay = start_delay
    tw = tw or FakeTwilio()
    for msg in start_messages(STREAM, CALL, state.issue_token(CALL), CASE):
        tw.push(msg)
    task = asyncio.create_task(bridge.handle_stream(tw))
    return tw, task


async def started_call(env, tw=None):
    tw, task = await start_call(env, tw)
    await until(lambda: CALL in bridge.ACTIVE and bridge.ACTIVE[CALL].live_started.is_set()
                and env["live"].conns and env["live"].conn.of(lp.COMMENTARY_APPEND))
    return tw, task, bridge.ACTIVE[CALL]


async def stop_call(tw, task):
    tw.push(stop_message(STREAM, CALL))
    return await asyncio.wait_for(task, 8)


def statuses(env):
    return [(e.data["status"], e.data["transport"]) for e in env["bus"].of("call.status")]


def playback(env):
    return [(e.data["response_seq"], e.data["state"]) for e in env["bus"].of("persona.playback")]


async def caller(conn, text, start_ms=0, end_ms=0):
    await conn.send({"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": text, "start_ms": start_ms, "end_ms": end_ms})


async def persona(conn, text, start_ms=0, end_ms=0):
    await conn.send({"type": lp.OUTPUT_TRANSCRIPT_DELTA, "delta": text, "start_ms": start_ms, "end_ms": end_ms})


async def audio(conn, n=1, payload=AUDIO):
    for _ in range(n):
        await conn.send({"type": lp.OUTPUT_AUDIO_DELTA, "delta": payload})


# ---------- DEFECT 1: neutral start, then the orchestrator's mode ----------
async def test_call_starts_neutral_and_meena_only_after_persona_mode(env):
    tw, task, br = await started_call(env)
    conn = env["live"].conn
    sess = conn.of(lp.SESSION_START)[0]["session"]
    assert sess["instructions"] == modes.NEUTRAL_INSTRUCTIONS and "Meena" not in json.dumps(conn.received)
    assert modes.GREETING in conn.of(lp.INSTRUCTIONS_APPEND)[0]["content"]
    assert br.on_mode in orch._call_listeners[CASE]
    from dataclasses import replace
    br.settings = replace(br.settings, app_mode="synthetic_demo")
    await orch._notify_call(CASE, "persona", "scam_confirmed")
    await until(lambda: len(conn.of(lp.INSTRUCTIONS_APPEND)) == 1 + len(modes.split_content(modes.PERSONA_INSTRUCTIONS)))
    persona_text = " ".join(m["content"] for m in conn.of(lp.INSTRUCTIONS_APPEND)[1:])
    assert persona_text == modes.PERSONA_INSTRUCTIONS and br.mode == "persona"
    assert all(m["delegation_id"] is None and m["event_id"].startswith("mode") for m in conn.of(lp.INSTRUCTIONS_APPEND)[1:])
    await stop_call(tw, task)
    assert CASE not in orch._call_listeners  # unregistered in cleanup


async def test_assistance_mode_speaks_reviewed_guidance(env):
    tw, task, br = await started_call(env)
    conn = env["live"].conn
    await orch._notify_call(CASE, "assistance", "victim_reported_loss")
    await until(lambda: len(conn.of(lp.COMMENTARY_APPEND)) == 2)
    sent = " ".join(m["content"] for m in conn.received if m["type"] in (lp.INSTRUCTIONS_APPEND, lp.COMMENTARY_APPEND))
    assert "1930" in sent and "cybercrime.gov.in" in sent and "Meena" not in sent
    await stop_call(tw, task)


async def test_automated_observation_withholds_audio_and_clears_playback(env):
    tw, task, br = await started_call(env)
    conn = env["live"].conn
    await audio(conn, 2)
    await until(lambda: len(br.pending_marks) == 2)
    await orch._notify_call(CASE, "automated_observation", "ivr_detected")
    await until(lambda: tw.events("clear"))
    await until(lambda: any("silent" in m["content"] for m in conn.of(lp.INSTRUCTIONS_APPEND)))
    media_before = len(tw.events("media"))
    await audio(conn, 3)
    await caller(conn, "Press one for offers. ")
    await until(lambda: env["bus"].of("transcript.partial"))
    assert len(tw.events("media")) == media_before  # the app enforces silence over the recording
    assert (1, "cleared") in playback(env)
    await stop_call(tw, task)
    assert br.metrics()["audio_withheld_ms"] == 300


async def test_closed_mode_says_goodbye_stops_investigation_and_ends_stream(env, monkeypatch):
    monkeypatch.setattr(bridge, "CLOSED_GRACE_S", 5.0)
    tw = FakeTwilio(auto_ack=True, ack_delay=0.02)
    tw, task, br = await started_call(env, tw)
    conn, log = env["live"].conn, env["log"]
    await caller(conn, "I am calling from your courier company about a parcel. ")
    await until(lambda: log["handle"])
    await caller(conn, "Half a sentence before the review ")
    await until(lambda: br._utt["caller"].parts)
    await orch._notify_call(CASE, "closed", "reviewer_marked_legitimate")
    await until(lambda: any("goodbye" in m["content"] for m in conn.of(lp.INSTRUCTIONS_APPEND)))
    await caller(conn, "My account number is 1234567890 ")  # after the decision: not investigated
    await audio(conn, 2)  # the goodbye
    await asyncio.wait_for(task, 5)  # the bridge ends the stream itself
    assert tw.closed is not None and log["end"] == [CASE]
    texts = [h["text"] for h in log["handle"]]
    assert texts == ["I am calling from your courier company about a parcel.", "Half a sentence before the review"]
    assert "1234567890" not in json.dumps([e.data for e in env["bus"].events])
    assert br.end_reason == "closed" and br.metrics()["transcript"]["deltas_withheld_after_close"] == 1


async def test_closed_mode_ends_after_bounded_grace_without_goodbye_audio(env, monkeypatch):
    monkeypatch.setattr(bridge, "CLOSED_GRACE_S", 0.3)
    tw, task, br = await started_call(env)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await orch._notify_call(CASE, "closed", "reviewer_marked_legitimate")
    await asyncio.wait_for(task, 5)
    assert 0.25 <= loop.time() - t0 < 3 and env["log"]["end"] == [CASE]
    await orch._notify_call(CASE, "persona", "late")  # unregistered: nothing happens


# ---------- DEFECT 6: audio before session.started ----------
async def test_early_audio_is_flushed_once_in_order(env):
    tw, task = await start_call(env, auto_started=False)
    live = env["live"]
    await until(lambda: live.conns and live.conn.of(lp.SESSION_START))
    early = [mulaw_b64(160, b) for b in range(5)]
    for p in early:
        tw.push(media_message(STREAM, p))
    await asyncio.sleep(0.1)
    assert live.conn.of(lp.INPUT_AUDIO_APPEND) == []
    await live.conn.send({"type": "session.started", "session": {"id": "live_slow"}})
    later = mulaw_b64(160, 9)
    tw.push(media_message(STREAM, later))
    await until(lambda: len(live.conn.of(lp.INPUT_AUDIO_APPEND)) == 6)
    await asyncio.sleep(0.05)
    sent = [m["audio"] for m in live.conn.of(lp.INPUT_AUDIO_APPEND)]
    assert sent == early + [later]  # in order, once
    kinds = [m["type"] for m in live.conn.received]
    assert kinds.index(lp.INPUT_AUDIO_APPEND) < kinds.index(lp.INSTRUCTIONS_APPEND)  # caller audio before greeting
    await stop_call(tw, task)
    m = bridge_metrics(env)
    # the frame sent right after session.started may join the flush; either way every frame goes once, in order
    assert m["prestart_buffered_ms"] in (100, 120) and m["prestart_flushed_ms"] == m["prestart_buffered_ms"]
    assert m["prestart_dropped_ms"] == 0


def bridge_metrics(env):
    ended = [e for e in env["bus"].of("call.status") if e.data["status"] == "ended"]
    return ended[-1].data["metrics"]


async def test_early_audio_overflow_keeps_newest_three_seconds(env):
    tw, task = await start_call(env, auto_started=False)
    live = env["live"]
    await until(lambda: live.conns and live.conn.of(lp.SESSION_START))
    frames = [mulaw_b64(160, i % 256) for i in range(200)]  # 4 s of 20 ms frames
    for p in frames:
        tw.push(media_message(STREAM, p))
    await until(lambda: len(bridge.ACTIVE[CALL].prestart) == 150)
    await live.conn.send({"type": "session.started", "session": {"id": "live_slow"}})
    await until(lambda: len(live.conn.of(lp.INPUT_AUDIO_APPEND)) == 150)
    assert [m["audio"] for m in live.conn.of(lp.INPUT_AUDIO_APPEND)] == frames[50:]
    await stop_call(tw, task)
    m = bridge_metrics(env)
    assert m["prestart_dropped_ms"] == 1000 and m["prestart_flushed_ms"] == 3000


async def test_stop_before_session_started_discards_audio_and_cleans_up(env):
    tw, task = await start_call(env, auto_started=False)
    live = env["live"]
    await until(lambda: live.conns and live.conn.of(lp.SESSION_START))
    tw.push(media_message(STREAM, mulaw_b64(160)))
    await until(lambda: len(bridge.ACTIVE[CALL].prestart) == 1)
    br = await stop_call(tw, task)
    assert live.conn.of(lp.INPUT_AUDIO_APPEND) == [] and live.conn.of(lp.SESSION_CLOSE) == []
    assert env["log"]["end"] == [CASE] and CALL not in bridge.ACTIVE and br.prestart.dropped_ms == 20
    assert CASE not in orch._call_listeners


async def test_slow_session_start_beyond_timeout_fails_gracefully(env, monkeypatch):
    monkeypatch.setattr(bridge, "LIVE_START_TIMEOUT_S", 0.3)
    tw, task = await start_call(env, auto_started=False)
    tw.push(media_message(STREAM, mulaw_b64(160)))
    br = await asyncio.wait_for(task, 5)
    st = statuses(env)
    errors = [e.data for e in env["bus"].of("call.status") if e.data["status"] == "error"]
    assert any("did not start within 0.3 s" in e["detail"] and e["transport"] == "failed" for e in errors)
    assert st[-1] == ("ended", "failed") and env["log"]["end"] == [CASE] and tw.closed is not None
    assert br.prestart.dropped_ms == 20 and env["live"].conn.of(lp.INPUT_AUDIO_APPEND) == []


async def test_twilio_start_timeout_rejects_without_gpt_live(env, monkeypatch):
    monkeypatch.setattr(bridge, "START_WAIT_S", 0.2)
    tw = FakeTwilio()
    tw.push({"event": "connected", "protocol": "Call", "version": "1.0.0"})  # "start" never comes
    assert await asyncio.wait_for(bridge.handle_stream(tw), 3) is None
    assert tw.closed == 1008 and env["live"].conns == [] and env["log"]["end"] == []


async def test_connect_failure_ends_with_failed_transport(env, monkeypatch):
    monkeypatch.setattr(lp, "LIVE_URL", "ws://127.0.0.1:1")
    tw, task = await start_call(env)
    await asyncio.wait_for(task, 15)
    assert statuses(env)[-1] == ("ended", "failed") and env["log"]["end"] == [CASE]


# ---------- DEFECT 5 + 8: barge-in and playback delivery ----------
async def test_backchannel_and_noise_do_not_interrupt_but_speech_does_once(env):
    tw, task, br = await started_call(env)
    conn = env["live"].conn
    await audio(conn, 3)
    await until(lambda: len(br.pending_marks) == 3)
    for text in ("haan ", "hmm ", "[noise] ", "... ", "ok ji "):
        await caller(conn, text)
    await until(lambda: len(env["bus"].of("transcript.partial")) >= 3)
    await asyncio.sleep(0.05)
    assert tw.events("clear") == []
    await caller(conn, "wait, who gave you my number ")
    await until(lambda: tw.events("clear"))
    await caller(conn, "tell me now ")
    await caller(conn, "right now ")
    await asyncio.sleep(0.1)
    assert tw.events("clear") == [{"event": "clear", "streamSid": STREAM}]
    assert playback(env) == [(1, "queued"), (1, "interrupted")]
    await stop_call(tw, task)
    m = bridge_metrics(env)
    assert m["interruption_latency_ms"]["count"] == 1 and m["clears_sent"] == 1


async def test_played_delivery_needs_every_mark_acknowledged(env):
    tw = FakeTwilio(auto_ack=True, ack_delay=0.03)
    tw, task, br = await started_call(env, tw)
    conn, log = env["live"].conn, env["log"]
    await persona(conn, "Hello, this is ")
    await audio(conn, 3)
    await persona(conn, "an AI assistant.")
    await until(lambda: any(h["role"] == "persona" for h in log["handle"]), 4)
    line = [h for h in log["handle"] if h["role"] == "persona"][0]
    assert line["text"] == "Hello, this is an AI assistant." and line["delivery"] == "played"
    ev = [e.data for e in env["bus"].of("persona.playback") if e.data["state"] == "played"][0]
    assert ev["marks_sent"] == 3 and ev["marks_acked"] == 3 and ev["interrupted_after_ms"] is None
    await stop_call(tw, task)


async def test_interrupted_delivery_and_marks_echoed_after_clear_not_played(env):
    tw = FakeTwilio(auto_ack=True)
    tw.hold_acks = True  # audio still playing at Twilio
    tw, task, br = await started_call(env, tw)
    conn, log = env["live"].conn, env["log"]
    await persona(conn, "Please tell me your ")
    await audio(conn, 4)
    await until(lambda: len(br.pending_marks) == 4)
    await caller(conn, "Stop, I am not giving anything ")
    await until(lambda: tw.events("clear"))
    await until(lambda: any(h["role"] == "persona" for h in log["handle"]), 4)
    line = [h for h in log["handle"] if h["role"] == "persona"][0]
    assert line["delivery"] == "interrupted"
    ev = [e.data for e in env["bus"].of("persona.playback") if e.data["state"] == "interrupted"][0]
    assert ev["marks_sent"] == 4 and ev["marks_acked"] == 0 and ev["interrupted_after_ms"] >= 0
    await asyncio.sleep(0.05)
    assert br.tracker.unknown_marks == 4  # Twilio sent the 4 pending marks back after the clear
    await stop_call(tw, task)
    assert br.metrics()["responses"]["played"] == 0


async def test_unknown_delivery_when_call_ends_with_marks_pending(env):
    tw, task, br = await started_call(env)
    conn, log = env["live"].conn, env["log"]
    await persona(conn, "One moment ")
    await audio(conn, 2)
    await until(lambda: len(br.pending_marks) == 2 and br._utt["persona"].responses)
    await stop_call(tw, task)
    line = [h for h in log["handle"] if h["role"] == "persona"][0]
    assert line["delivery"] == "unknown" and (1, "unknown") in playback(env)
    assert log["order"][-1] == ("end", None)


async def test_persona_line_without_any_audio_is_unknown(env):
    tw, task, br = await started_call(env)
    await persona(env["live"].conn, "Text with no audio.")
    await until(lambda: env["log"]["handle"])
    assert env["log"]["handle"][0]["delivery"] == "unknown"
    await stop_call(tw, task)


async def test_local_vad_interrupts_before_any_transcript(env, monkeypatch):
    monkeypatch.setenv("VOICE_LOCAL_VAD", "1")
    monkeypatch.setenv("VOICE_VAD_MIN_SPEECH_MS", "200")
    tw, task, br = await started_call(env)
    conn = env["live"].conn
    await audio(conn, 2)
    await until(lambda: len(br.pending_marks) == 2)
    for _ in range(5):
        tw.push(media_message(STREAM, mulaw_b64(160, 0x80)))  # 100 ms of loud audio: too short
    await asyncio.sleep(0.1)
    assert tw.events("clear") == []
    for _ in range(12):
        tw.push(media_message(STREAM, mulaw_b64(160, 0x80)))
    await until(lambda: tw.events("clear"))
    assert env["bus"].of("transcript.partial") == [] and br.vad.triggers == 1
    await stop_call(tw, task)


async def test_vad_is_off_by_default(env):
    tw, task, br = await started_call(env)
    assert br.vad is None
    await stop_call(tw, task)


# ---------- DEFECT 7: final transcript at shutdown ----------
async def test_deltas_after_session_close_are_flushed_before_end_call(env, monkeypatch):
    monkeypatch.setattr(bridge, "UTTERANCE_PAUSE_S", 30)
    live = env["live"]
    live.close_events = [
        {"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": "and the last ", "start_ms": 900, "end_ms": 1000},
        {"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": "words matter", "start_ms": 1000, "end_ms": 1200},
        {"type": lp.OUTPUT_TRANSCRIPT_DELTA, "delta": "Okay, goodbye.", "start_ms": 1200, "end_ms": 1500},
    ]
    live.close_delay = 0.05
    tw, task, br = await started_call(env)
    await caller(live.conn, "Hello I called ", 500, 800)
    await until(lambda: env["bus"].of("transcript.partial"))
    await stop_call(tw, task)
    log = env["log"]
    assert [(h["role"], h["text"]) for h in log["handle"]] == [
        ("caller", "Hello I called and the last words matter"), ("persona", "Okay, goodbye.")]
    assert log["handle"][0]["start_ms"] == 500 and log["handle"][0]["end_ms"] == 1200
    assert log["order"] == [("handle", "caller"), ("handle", "persona"), ("end", None)]
    finals = [e.data["text"] for e in env["bus"].of("transcript.final")]
    assert finals == ["Hello I called and the last words matter", "Okay, goodbye."]
    m = bridge_metrics(env)["transcript"]
    assert m["closed_cleanly"] and m["late_deltas"] == 3 and m["lines_submitted"] == 2


async def test_shutdown_deadline_when_session_closed_never_comes(env, monkeypatch):
    monkeypatch.setattr(bridge, "CLOSE_WAIT_S", 0.3)
    env["live"].answer_close = False
    tw, task, br = await started_call(env)
    await caller(env["live"].conn, "unfinished words")
    await until(lambda: br._utt["caller"].parts)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await stop_call(tw, task)
    assert loop.time() - t0 < 2 and env["log"]["handle"][0]["text"] == "unfinished words"
    assert env["log"]["end"] == [CASE] and bridge_metrics(env)["transcript"]["closed_cleanly"] is False


async def test_shutdown_waits_for_inflight_orchestrator_then_bounded(env, monkeypatch):
    monkeypatch.setattr(bridge, "SIDE_TASK_WAIT_S", 0.5)
    log = env["log"]
    gate = asyncio.Event()

    async def slow_handle(case_id, role, text, final, **kw):
        log["order"].append(("handle", role))
        if text == "hang":
            await gate.wait()  # never released
        else:
            await asyncio.sleep(0.2)
        return None
    monkeypatch.setattr(orch, "handle_call_transcript", slow_handle)
    tw, task, br = await started_call(env)
    await caller(env["live"].conn, "first line")
    await until(lambda: log["order"])
    await stop_call(tw, task)
    assert log["order"] == [("handle", "caller"), ("end", None)]  # waited for the in-flight call
    state.reset()
    state.register_call(CALL, CASE, "***1234")
    log["order"].clear()
    tw, task, br = await started_call(env)
    await caller(env["live"].conn, "hang")
    await until(lambda: log["order"])
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await stop_call(tw, task)
    assert loop.time() - t0 < 3 and log["order"][-1] == ("end", None)
    m = br.metrics()["transcript"]
    assert m["lines_running_at_end"] == 1 and m["lines_late"] == 0  # left running, never cancelled
    gate.set()
    await until(lambda: not [t for t in bridge._LINGERING if t.get_loop() is loop])


# ---------- DEFECT 12: captions never leak a code ----------
async def test_otp_split_across_deltas_never_leaks(env, caplog):
    caplog.set_level(logging.DEBUG)
    tw, task, br = await started_call(env)
    conn = env["live"].conn
    for d in ("My OTP is 48", "29", "13 and my number is +91 900", "00 00", "001 ok"):
        await caller(conn, d)
    await until(lambda: env["log"]["handle"])
    await stop_call(tw, task)
    partials = [e.data for e in env["bus"].of("transcript.partial")]
    assert partials and all(not re.search(r"\d", p["delta"] + p["text"]) for p in partials)
    everything = json.dumps([e.data for e in env["bus"].events]) + caplog.text
    for secret in ("482913", "4829", "2913", "48 29"):
        assert secret not in everything
    finals = [e.data["text"] for e in env["bus"].of("transcript.final")]
    assert finals == ["My OTP is [redacted] and my number is +91 90000 00001 ok"]
    assert "90000" not in caplog.text


async def test_otp_never_stored_with_real_orchestrator(tmp_path, monkeypatch, caplog, a2_cleanup):
    """The real orchestrator and SQLite store: the code is in no message, event or log line."""
    import dataclasses

    from test_a2_fakes import install

    caplog.set_level(logging.DEBUG)

    def handler(step, kw):
        if step == "flag":
            return {"is_scam": True, "p_scam": 0.9, "scam_type": "kyc", "risk": "high", "reason": "otp"}
        if step == "call_batch":
            return {"is_scam": True, "p_scam": 0.9, "scam_type": "kyc", "intel": [], "summary": "OTP request."}
        if step == "report":
            return {"summary": "s", "scam_type": "kyc", "modus_operandi": "m", "key_points": [],
                    "suspect_identifiers": [], "risk": "high", "recommended_action": "r"}
        return {}
    rt = await install(tmp_path, handler)
    from app.events import Bus
    rt.bus = Bus(rt.store)
    orch.reset_state()
    state.reset()
    live = await FakeLiveServer().start()
    monkeypatch.setattr(lp, "LIVE_URL", live.url)
    monkeypatch.setattr(bridge, "UTTERANCE_PAUSE_S", 0.1)
    rt.settings = dataclasses.replace(rt.settings, openai_api_key="test-key")
    case = await rt.store.get_or_create_case("call", f"call:{CALL}")
    state.register_call(CALL, case["id"], "***1234")
    try:
        tw = FakeTwilio()
        for msg in start_messages(STREAM, CALL, state.issue_token(CALL), case["id"]):
            tw.push(msg)
        task = asyncio.create_task(bridge.handle_stream(tw))
        await until(lambda: live.conns and live.conn.of(lp.COMMENTARY_APPEND))
        for d in ("Your OTP is 48", "29", "13, tell me now"):
            await caller(live.conn, d)
        await until(lambda: bridge.ACTIVE[CALL]._outbox_wake.is_set() or bridge.ACTIVE[CALL].lines_submitted, 3)
        await asyncio.sleep(0.3)
        tw.push(stop_message(STREAM, CALL))
        await asyncio.wait_for(task, 20)
        for _ in range(100):
            if not orch._tasks:
                break
            await asyncio.sleep(0.05)
        msgs = await rt.store.list_messages(case["id"])
        events = await rt.store.events_for_case(case["id"])
        stored = json.dumps([m["text"] for m in msgs]) + json.dumps([e.data for e in events])
        assert any("[redacted]" in m["text"] for m in msgs)
        # timestamps and the random case id in SQL debug lines can hold these digits by chance (".482936")
        noise = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(\+00:00|Z)?|" + re.escape(case["id"]))
        stored, logs = noise.sub("<x>", stored), noise.sub("<x>", caplog.text)
        for secret in ("482913", "4829", "2913"):
            assert secret not in stored and secret not in logs
    finally:
        await live.stop()


# ---------- P0-7 transport status, P1-8 metrics and usage ----------
async def test_transport_status_sequence_and_metrics(env, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="scambait.voice")
    usage = []

    async def fake_usage(**kw):
        usage.append(kw)
    import app.usage
    monkeypatch.setattr(app.usage, "record_usage", fake_usage)
    tw = FakeTwilio(auto_ack=True, ack_delay=0.01)
    tw, task, br = await started_call(env, tw)
    conn = env["live"].conn
    await audio(conn, 1)  # greeting audio
    await until(lambda: br._first_audio_at is not None)
    await until(lambda: br.tracker.current.state == "played")
    await caller(conn, "I am from the bank, sir ")
    await asyncio.sleep(0.05)
    await audio(conn, 2)  # reply, sooner than the response gap: a new response because the caller spoke
    await until(lambda: br.turn_latencies)
    await stop_call(tw, task)
    st = statuses(env)
    assert [s for s, _ in st] == ["connecting", "live", "disconnecting", "ended"]
    assert [t for _, t in st] == ["connecting", "live", "disconnecting", "ended"]
    m = bridge_metrics(env)
    assert m["greeting_latency_ms"] is not None and m["first_response_latency_ms"] is not None
    assert m["turn_latency_ms"]["count"] == 1 and m["audio_out_ms"] == 300 and m["marks_sent"] == 3
    assert m["end_reason"] == "twilio_stop" and m["transcript"]["closed_cleanly"]
    ended_log = [r.getMessage() for r in caplog.records if "ended:" in r.getMessage()]
    assert ended_log and "bank" not in ended_log[0]
    actual = [u for u in usage if u["measurement"] == "actual"]
    estimated = [u for u in usage if u["measurement"] == "estimated"]
    assert actual[0]["duration_ms"] == 3000 and actual[0].get("audio_input_seconds") is None
    assert actual[0]["operation"] == "live_session" and actual[0]["provider"] == "openai"
    assert estimated[0]["audio_output_seconds"] == 0.3


async def test_usage_unavailable_when_provider_reports_nothing(env, monkeypatch):
    usage = []

    async def fake_usage(**kw):
        usage.append(kw)
    import app.usage
    monkeypatch.setattr(app.usage, "record_usage", fake_usage)
    env["live"].close_usage = None
    tw, task, br = await started_call(env)
    await stop_call(tw, task)
    assert usage[0]["measurement"] == "unavailable" and usage[0]["duration_ms"] is None
    assert len(usage) == 1  # no audio moved, so no estimate either


async def test_nudge_from_orchestrator_is_sent(env):
    tw, task, br = await started_call(env)
    env["log"]["nudges"]["Pay the fine."] = "Ask for the UPI ID."
    await caller(env["live"].conn, "Pay the fine.")
    conn = env["live"].conn
    await until(lambda: any(m.get("event_id", "").startswith("nudge") for m in conn.of(lp.INSTRUCTIONS_APPEND)))
    await stop_call(tw, task)


async def test_local_call_stays_disclosed_and_stop_has_no_goodbye(env):
    tw, task, br = await started_call(env)
    conn = env["live"].conn
    await orch._notify_call(CASE, "persona", "provisional_scam")
    await until(lambda: len(conn.of(lp.INSTRUCTIONS_APPEND)) >= 2)
    text = " ".join(m["content"] for m in conn.of(lp.INSTRUCTIONS_APPEND)[1:])
    assert "automated AI assistant" in text and "Meena" not in text
    assert "Never ask" in text
    count = len(conn.of(lp.COMMENTARY_APPEND))
    await orch._notify_call(CASE, "closed", "sender_stop")
    await until(lambda: br._withhold and br.mode == "closed")
    await audio(conn, 2)
    await stop_call(tw, task)
    assert len(conn.of(lp.COMMENTARY_APPEND)) == count
    assert not tw.events("media")
