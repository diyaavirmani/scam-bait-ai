"""DEFECT 10 (voice side) and P0-7: bounded call state, tombstones for late status callbacks, transport status."""
import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

import app.orchestrator as orch
from app.config import Settings
from app.runtime import Runtime, set_runtime
from app.voice import bridge, state
from app.voice import live_protocol as lp
from app.voice import router as voice_router
from test_v3_voice_fakes import FakeBus, FakeLiveServer, FakeTwilio, start_messages, stop_message, until

AUTH = "test-auth-token"
BASE = "https://scambait-test.example"


@pytest.fixture
async def env(monkeypatch):
    state.reset()
    bus = FakeBus()
    set_runtime(Runtime(settings=Settings(openai_api_key="test-key", live_model="gpt-live-1",
                                          twilio_auth_token=AUTH, public_base_url=BASE), store=None, bus=bus))
    live = await FakeLiveServer().start()
    monkeypatch.setattr(lp, "LIVE_URL", live.url)
    monkeypatch.setattr(bridge, "UTTERANCE_PAUSE_S", 0.05)
    ended = []

    async def fake_handle(case_id, role, text, final, **kw):
        return None

    async def fake_end(case_id, *, failed=False):
        ended.append(case_id)
    monkeypatch.setattr(orch, "handle_call_transcript", fake_handle)
    monkeypatch.setattr(orch, "end_call", fake_end)
    yield {"bus": bus, "live": live, "ended": ended}
    await live.stop()


async def run_call(i: int) -> None:
    sid, stream, case = f"CA_LC_{i:04d}", f"MZ_LC_{i:04d}", f"c_lc{i:010d}"
    state.register_call(sid, case, "***0000")
    tw = FakeTwilio(auto_ack=True, ack_delay=0.005)
    for msg in start_messages(stream, sid, state.issue_token(sid), case):
        tw.push(msg)
    task = asyncio.create_task(bridge.handle_stream(tw))
    await until(lambda: sid in bridge.ACTIVE and bridge.ACTIVE[sid].live_started.is_set(), 5)
    tw.push(stop_message(stream, sid))
    await asyncio.wait_for(task, 5)


async def test_many_calls_leave_only_bounded_tombstones(env, monkeypatch):
    monkeypatch.setattr(state, "ENDED_TTL_S", 0.0)
    monkeypatch.setattr(state, "TOMBSTONE_MAX", 5)
    before = {t for t in asyncio.all_tasks()}
    await asyncio.gather(*(run_call(i) for i in range(12)))
    assert len(env["ended"]) == 12 and len(set(env["ended"])) == 12
    state.sweep()
    assert state.counts() == {"calls": 0, "tokens": 0, "tombstones": 5}
    assert bridge.ACTIVE == {}
    assert not any(c.startswith("c_lc") for c in orch._call_listeners)
    await asyncio.sleep(0.05)
    leftover = [t for t in asyncio.all_tasks() - before if t is not asyncio.current_task() and not t.done()]
    assert leftover == []  # no bridge loop, timer, outbox worker or fake-server handler left behind
    # a late terminal callback for a swept call is recognised and ends nothing. Which five calls keep a tombstone
    # depends on the order the twelve concurrent calls ended, so take one that has it.
    swept = [i for i in range(12) if state.ended_case(f"CA_LC_{i:04d}") is not None]
    assert len(swept) == 5
    sid = f"CA_LC_{swept[-1]:04d}"
    assert state.ended_case(sid) == f"c_lc{swept[-1]:010d}"
    assert await state.finish_call(sid) is False


async def test_token_store_is_bounded(env, monkeypatch):
    monkeypatch.setattr(state, "MAX_TOKENS", 10)
    for i in range(25):
        state.issue_token(f"CA_T{i}")
    assert state.counts()["tokens"] == 10


async def test_stale_entries_without_bridge_are_dropped(env, monkeypatch):
    monkeypatch.setattr(state, "STALE_ENTRY_S", 0.0)
    state.register_call("CA_STALE", "c_stale", "***1")
    entry = state.register_call("CA_LIVE", "c_live", "***2")
    entry.bridge_active = True
    state.sweep()
    assert state.get_call("CA_STALE") is None and state.get_call("CA_LIVE") is entry
    assert state.ended_case("CA_STALE") == "c_stale"


def _post(client, path, params):
    sig = RequestValidator(AUTH).compute_signature(BASE + path, params)
    return client.post(path, data=params, headers={"X-Twilio-Signature": sig})


class _Store:
    async def latest_case(self, channel, external_id):
        return None

    async def get_or_create_case(self, channel, external_id):
        return {"id": "c_000000000hook", "channel": channel, "external_id": external_id}


def test_status_callbacks_carry_transport_and_late_ones_stay_idempotent(monkeypatch):
    state.reset()
    bus = FakeBus()
    set_runtime(Runtime(settings=Settings(twilio_auth_token=AUTH, public_base_url=BASE, openai_api_key="k"),
                        store=_Store(), bus=bus))
    ended = []

    async def fake_end(case_id, *, failed=False):
        ended.append(case_id)
    monkeypatch.setattr(orch, "end_call", fake_end)
    monkeypatch.setattr(state, "ENDED_TTL_S", 0.0)
    app = FastAPI()
    app.include_router(voice_router)
    client = TestClient(app)
    form = {"CallSid": "CA_HOOK", "From": "+919000001234", "To": "+15550000000", "CallStatus": "ringing"}
    assert _post(client, "/voice/incoming", form).status_code == 200
    err = {"CallSid": "CA_HOOK", "StreamSid": "MZ", "StreamEvent": "stream-error", "StreamError": "boom"}
    assert _post(client, "/voice/stream-status", err).status_code == 204
    state.sweep()  # TTL 0: the ended call is now only a tombstone
    assert state.get_call("CA_HOOK") is None and state.ended_case("CA_HOOK") == "c_000000000hook"
    done = dict(form, CallStatus="completed")
    assert _post(client, "/voice/status", done).status_code == 204
    assert ended == ["c_000000000hook"]
    data = [e.data for e in bus.of("call.status")]
    assert [(d["status"], d["transport"]) for d in data] == [
        ("ringing", "created"), ("error", "failed"), ("ended", "failed"), ("completed", "ended")]
    assert all(e.case_id == "c_000000000hook" for e in bus.of("call.status"))
    assert data[-1]["from_masked"] == "***1234"
