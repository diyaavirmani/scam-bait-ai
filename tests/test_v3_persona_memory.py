"""v3 persona: bounded memory (LRU over cases, capped history), forget(), and the store rebuild (C-03) after an
eviction. Prompt size measured on the conversations.jsonl fixtures. The speech provider interface."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.persona import conversation
from app.persona.memory import SessionMemory
from test_a2_fakes import a2_cleanup, install  # noqa: F401

pytestmark = pytest.mark.usefixtures("a2_cleanup")


def _reply(step, kw):
    return {"reply": "Okay.", "intel": [], "summary": "", "still_scam": True, "confidence": 0.9}


async def _case_with(rt, n_messages: int, ext: str) -> str:
    cid = (await rt.store.new_case("api", ext))["id"]
    await rt.store.add_message(cid, "scammer", "Hello, I am Rahul Mehta from SEBI. Your referral code is GOLD77.")
    for i in range(1, n_messages):
        await rt.store.add_message(cid, "persona" if i % 2 else "scammer", f"message {i}")
    return cid


async def test_memory_is_lru_bounded_and_rebuilds_an_evicted_case(tmp_path):
    rt = await install(tmp_path, _reply)
    mem = SessionMemory(max_cases=2)
    a, b, c = [await _case_with(rt, 3, f"api:{x}") for x in "abc"]
    await mem.get(a)
    await mem.get(b)
    await mem.get(a)  # a is now the most recently used
    await mem.get(c)
    assert len(mem) == 2 and mem.has(a) and mem.has(c) and not mem.has(b)
    rebuilt = await mem.get(b)  # evicted, rebuilt from the store: nothing lost
    assert [h["text"] for h in rebuilt["history"]][-1] == "message 2"
    assert any("GOLD77" in f for f in rebuilt["key_facts"]) and rebuilt["stage"] == "engaged"


async def test_history_per_case_is_capped_and_first_message_survives_as_key_facts(tmp_path):
    rt = await install(tmp_path, _reply)
    mem = SessionMemory(max_history=10)
    cid = await _case_with(rt, 25, "api:long")
    m = await mem.get(cid)
    assert len(m["history"]) == 10 and m["history"][-1]["text"] == "message 24"
    assert any("GOLD77" in f for f in m["key_facts"]) and any("Rahul Mehta" in f for f in m["key_facts"])
    for i in range(30):
        mem.append(cid, "scammer", f"more {i}")
    assert len(m["history"]) == 10 and m["history"][-1]["text"] == "more 29"


async def test_writes_to_a_missing_case_are_skipped_and_the_store_rebuild_has_them(tmp_path):
    rt = await install(tmp_path, _reply)
    mem = SessionMemory()
    cid = await _case_with(rt, 2, "api:skip")
    await rt.store.add_message(cid, "scammer", "persisted first")  # C-02: the store write comes first
    mem.append(cid, "scammer", "persisted first")
    mem.add_key_fact(cid, "Code they gave: XYZ9")
    mem.set_stage(cid, "engaged")
    assert not mem.has(cid)  # no partial history was created
    m = await mem.get(cid)
    assert [h["text"] for h in m["history"]] == [
        "Hello, I am Rahul Mehta from SEBI. Your referral code is GOLD77.", "message 1", "persisted first"]


async def test_forget_drops_memory_and_conversation_state(tmp_path):
    rt = await install(tmp_path, _reply)
    mem = SessionMemory()
    cid = await _case_with(rt, 3, "api:forget")
    m = await mem.get(cid)
    conversation.observe(cid, m["history"], m["key_facts"])
    assert conversation.get(cid) is not None
    mem.forget(cid)
    assert not mem.has(cid) and conversation.get(cid) is None
    assert len((await mem.get(cid))["history"]) == 3  # still rebuildable


async def test_eviction_also_drops_conversation_state(tmp_path):
    rt = await install(tmp_path, _reply)
    mem = SessionMemory(max_cases=1)
    a = await _case_with(rt, 2, "api:ea")
    b = await _case_with(rt, 2, "api:eb")
    conversation.observe(a, (await mem.get(a))["history"])
    await mem.get(b)
    assert not mem.has(a) and conversation.get(a) is None


# ---------- prompt size on the conversations.jsonl fixtures ----------
def _prompt_size():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "testset" / "v3_persona"))
    try:
        import prompt_size
    finally:
        sys.path.pop(0)
    return prompt_size


def test_prompt_size_reduction_on_fixtures():
    ps = _prompt_size()
    res = ps.measure()
    assert len(res["rows"]) == len(ps.seeds()) >= 6
    t = res["totals"]
    # a 20-turn chat: the last prompt is at least 25% smaller, and the sum over all turns is smaller too
    assert t["after_last_turn_chars"] <= 0.75 * t["before_last_turn_chars"]
    assert t["after_all_turns_chars"] < t["before_all_turns_chars"]
    for row in res["rows"]:
        assert row["after_last_turn_chars"] < row["before_last_turn_chars"]
    assert res["approx_tokens"]["after_all_turns_tokens_approx"] == -(-t["after_all_turns_chars"] // 4)


def test_prompt_growth_is_bounded():
    """After the window fills, the prompt grows only with KEY FACTS and the capped summary, not with the chat."""
    ps = _prompt_size()
    seed = ps.seeds()[0]
    sizes = []
    for turns in (12, 20, 40):
        history = []
        for i, (msg, _r) in enumerate(ps.synth_chat(seed, turns)):
            history += [msg, {"role": "persona", "text": ps.MEENA_EN[i % len(ps.MEENA_EN)]}]
        sizes.append(ps.new_chars(history[:-1], [], "en", []))
    assert sizes[2] - sizes[1] < 400 and sizes[1] - sizes[0] < 400


# ---------- speech provider interface ----------
def test_speech_registry_defaults_to_gpt_live_and_is_not_wired():
    import app.speech as speech
    p = speech.registry.get()
    assert p.name == "gpt-live" and p.kind == "realtime" and "app/voice/bridge.py" in p.implemented_in
    assert p.telephony_format == speech.AudioFormat("mulaw", 8000, 1)
    assert p.session_factory is None and p.stt_factory is None and p.tts_factory is None
    assert speech.registry.names() == ["gpt-live"]
    with pytest.raises(KeyError):
        speech.registry.get("sarvam")
    import app.voice.bridge as bridge
    assert "app.speech" not in bridge.__dict__ and not hasattr(bridge, "speech")


def test_speech_protocols_are_structural():
    from app.speech import (AudioFormat, RealtimeVoiceSession, SpeechToText, TextToSpeech, Transcript,
                            VoiceEvent)

    class FakeSession:
        async def start(self, instructions, fmt, voice=None): ...
        async def send_audio(self, audio_b64): ...
        async def append_instructions(self, text): ...
        async def append_commentary(self, text): ...
        def events(self): ...
        async def close(self): ...

    class FakeTTS:
        name = "fake"

        async def synthesize(self, text, fmt, language, voice=None):
            return b""

    assert isinstance(FakeSession(), RealtimeVoiceSession)
    assert isinstance(FakeTTS(), TextToSpeech) and not isinstance(FakeTTS(), SpeechToText)
    assert VoiceEvent("caller_transcript", transcript=Transcript("namaste", True, "hi-IN")).transcript.final
    assert AudioFormat().sample_rate == 8000
