import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import practice
from app.store import Store
from app.web import practice as web
from app.web.access import DashboardAccess


def test_code_redeem_once_and_expire(monkeypatch):
    now = [10.]
    monkeypatch.setattr(practice, "time", SimpleNamespace(monotonic=lambda: now[0]))
    viewers = practice.Viewers()
    code = viewers.issue("call", "one")
    assert viewers.issue("call", "one") == code
    assert not viewers.exchange("telegram", code)
    token = viewers.exchange("call", code)
    assert viewers.sessions[token].case_id == "one"
    assert not viewers.exchange("call", code)
    other = viewers.issue("telegram", "two")
    now[0] += 181
    assert not viewers.exchange("telegram", other)
    now[0] += 1800
    viewers.prune()
    assert not viewers.sessions


def test_view_endpoint(monkeypatch):
    rt = SimpleNamespace(viewers=practice.Viewers(), settings=SimpleNamespace(is_live=True))
    monkeypatch.setattr(web, "get_runtime", lambda: rt)
    app = FastAPI()
    app.include_router(web.router)
    app.add_middleware(DashboardAccess, token="private")
    with TestClient(app) as client:
        headers = {"X-Practice-Channel": "call"}
        def post(**extra):
            return client.post("/practice/view", headers={**headers, **extra})
        assert post().status_code == 403
        code = rt.viewers.issue("call", "one")
        result = post(**{"X-Practice-Code": code})
        assert "no-store" in result.headers["cache-control"]
        headers["X-Practice-View"] = result.json()["token"]
        assert post(**{"X-Practice-Channel": "telegram"}).status_code == 403
        assert post(**{"X-Practice-Close": "1"}).status_code == 200
        assert post().status_code == 403
        for _ in range(30):
            assert post(**{"X-Practice-Code": "wrong"}).status_code == 403
        assert post(**{"X-Practice-Code": "wrong"}).status_code == 429


@pytest.mark.parametrize("channel", ["call", "telegram"])
async def test_snapshot_scoped_to_exercise(tmp_path, channel):
    store = Store(str(tmp_path / "exercise.db"))
    await store.init()
    try:
        grant = lambda cid: practice.Grant(channel, cid, 1)
        real = await store.new_case(channel, "private")
        assert await web.snapshot(store, grant(real["id"])) is None
        case = await store.new_case(channel, "private", synthetic=True)
        cid = case["id"]
        mid = await store.add_message(cid, "scammer", "Pay jobs@demo")
        await store.add_intel(cid, "upi", "jobs@demo", mid)
        await store.add_intel(cid, "upi", "unsupported@demo", None, grounded=False)
        await store.add_message(cid, "persona", "Why?")
        view = await asyncio.wait_for(web.snapshot(store, grant(cid)), 3)
        assert len(view["messages"]) == 2
        assert [i["value"] for i in view["items"]] == ["jobs@demo"]
        assert view["items"][0]["turn"] == 1
        assert "private" not in str(view) and cid not in str(view)
        assert await web.snapshot(store, practice.Grant("other", cid, 1)) is None
    finally:
        await store.close()


def test_gather_reads_only_the_exercise_code(monkeypatch):
    from app.voice import gather
    settings = SimpleNamespace(public_base_url="https://example.org")
    monkeypatch.setattr(gather, "get_runtime", lambda: SimpleNamespace(settings=settings))
    session = gather.Session(True, "en-IN", viewer_code="0123456789")
    xml = gather.greeting(session)
    assert xml.index("0, 1, 2, 3") < xml.index("<Gather")
    assert "0, 1, 2, 3" not in gather.listen(session, "Next turn")
    session.practice = False
    assert "0, 1, 2, 3" not in gather.greeting(session)


async def test_private_track_requires_active_grant(monkeypatch):
    from unittest.mock import AsyncMock
    from app.channels import telegram
    rt = SimpleNamespace(viewers=practice.Viewers(), store=object(),
                         settings=SimpleNamespace(consent_required=True, consent_notice_version="v1"))
    monkeypatch.setattr(telegram, "get_runtime", lambda: rt)
    consent = AsyncMock(return_value=False)
    monkeypatch.setattr(telegram, "has_consent", consent)
    api = AsyncMock()
    case = {"synthetic": True, "id": "one"}
    args = (telegram._Chat(), api, 111, "ref", "/track")
    assert await telegram._control(*args, eligible=True, case=case)
    assert not rt.viewers.codes
    consent.return_value = True
    assert await telegram._control(*args, eligible=False, case=case)
    assert not rt.viewers.codes
    assert await telegram._control(*args, eligible=True, case=case)
    code, = rt.viewers.codes
    assert code in api.send_message.await_args.args[1]
    assert rt.viewers.codes[code].case_id == "one"


async def test_completed_view_timing_and_pdf(tmp_path):
    store = Store(str(tmp_path / "timing.db"))
    await store.init()
    try:
        case = await store.new_case("call", "private", synthetic=True)
        cid = case["id"]
        end = "2026-12-27T10:10:11+00:00"
        await store.add_message(cid, "scammer", "The fee is ₹2,500")
        await store.commit_state(cid, 0, {"status": "closed", "conversation_mode": "closed"},
                                 [dict(dimension="conversation_mode", revision=1, from_value="neutral",
                                       to_value="closed", reason_code="done", ts=end)])
        await store.update_case(cid, summary="Practice ended")
        data = await web.snapshot(store, practice.Grant("call", cid, 1))
        assert data["ended"] == end
        assert web.practice_pdf("call", data).startswith(b"%PDF-")
    finally:
        await store.close()


def test_bounded_browser_starts_and_turns(monkeypatch):
    now = [100.]
    monkeypatch.setattr(practice, "time", SimpleNamespace(monotonic=lambda: now[0]))
    viewers = practice.Viewers()
    assert all(viewers.allow("alice", start=True) for _ in range(5))
    assert not viewers.allow("alice", start=True)
    assert viewers.allow("bob", start=True)
    assert all(viewers.allow("alice") for _ in range(15))
    assert not viewers.allow("alice")
    now[0] += 601
    assert viewers.allow("alice", start=True) and viewers.allow("alice")


async def test_browser_withdrawal_supersedes_inflight_reply(monkeypatch):
    import httpx
    from unittest.mock import AsyncMock
    from app import orchestrator

    viewers = practice.Viewers()
    settings = SimpleNamespace(is_live=True, consent_required=False, consent_notice_version="")
    cid = "fixture"
    case = {"id": cid, "channel": "call", "synthetic": True, "external_id": "browser:fixture", "status": "open"}
    store = SimpleNamespace(get_case=AsyncMock(return_value=case), count_messages=AsyncMock(return_value=0))
    rt = SimpleNamespace(viewers=viewers, settings=settings, store=store)
    monkeypatch.setattr(web, "get_runtime", lambda: rt)
    start = AsyncMock(return_value=cid)
    monkeypatch.setattr(orchestrator, "start_browser", start)
    waiting, released = asyncio.Event(), asyncio.Event()

    async def reply(*args):
        waiting.set()
        await released.wait()
        return SimpleNamespace(case_id=cid, message_id=1, text="This answer is superseded", mode="neutral",
                               closed=False, coalesced=False)

    monkeypatch.setattr(orchestrator, "handle_message", reply)
    monkeypatch.setattr(orchestrator, "reply_superseded", lambda reply: False)
    record = AsyncMock()
    monkeypatch.setattr(orchestrator, "record_delivery", record)
    end = AsyncMock()
    monkeypatch.setattr(orchestrator, "end_call", end)
    app = FastAPI()
    app.include_router(web.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        async def post(action, payload, token=""):
            return await client.post("/practice/view", json=payload, headers={
                "X-Practice-Channel": "browser", "X-Practice-Action": action, "X-Practice-View": token})
        assert (await post("start", {"consent": True})).status_code == 403
        settings.consent_required = True
        assert (await post("start", {"consent": True})).status_code == 403
        start.assert_not_awaited()
        settings.consent_notice_version = "v1"
        result = await post("start", {"consent": True})
        assert result.status_code == 200
        token = result.json()["token"]
        turn = asyncio.create_task(post("turn", {"text": "fictional line", "turn": 1}, token))
        await asyncio.wait_for(waiting.wait(), 3)
        stopped = await post("end", {}, token)
        assert stopped.status_code == 200 and stopped.json()["closed"]
        end.assert_awaited_once_with(cid, reason="sender_stop")
        released.set()
        response = await asyncio.wait_for(turn, 3)
        assert response.json() == {"closed": True}
        record.assert_awaited_once_with(cid, "call", 1, "failed")
        assert (await post("turn", {"text": "another", "turn": 2}, token)).json() == {"closed": True}
