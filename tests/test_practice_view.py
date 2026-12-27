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
