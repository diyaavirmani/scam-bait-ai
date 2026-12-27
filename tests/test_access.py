"""Review P0 7: with DASHBOARD_TOKEN set, case data needs the token; webhooks and health keep their own checks.
Without it the demo stays open (tests/test_c_web.py)."""
from __future__ import annotations

import base64

import httpx
import pytest

from app.config import Settings
from app.events import Bus
from app.main import create_app
from app.runtime import Runtime, set_runtime
from app.store import Store

TOKEN = "s3cret-token"
PROTECTED = ["/dashboard", "/overview", "/chats", "/cases", "/api/v1/cases", "/api/v1/dashboard", "/api/networks", "/alt/api/cases", "/docs",
             "/openapi.json"]


def basic(password: str, user: str = "reviewer") -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


@pytest.fixture
async def client(tmp_path):
    store = Store(str(tmp_path / "a.db"))
    await store.init()
    settings = Settings(public_base_url="", dashboard_token=TOKEN)
    set_runtime(Runtime(settings=settings, store=store, bus=Bus(store)))
    app = create_app(settings, run_startup=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c, store
    await store.close()


@pytest.mark.parametrize("path", PROTECTED)
async def test_case_data_needs_the_token(client, path):
    c, _ = client
    r = await c.get(path)
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
    assert (await c.get(path, headers=basic("wrong"))).status_code == 401
    assert (await c.get(path, headers={"Authorization": "Bearer nope"})).status_code == 401
    assert (await c.get(path, headers=basic(TOKEN))).status_code != 401
    assert (await c.get(path, headers={"Authorization": f"Bearer {TOKEN}"})).status_code != 401


async def test_exports_need_the_token(client):
    c, store = client
    case = await store.new_case("telegram", "tg:1")
    assert (await c.get(f"/api/v1/cases/{case['id']}/export.csv")).status_code == 401
    assert (await c.get(f"/api/v1/cases/{case['id']}/export.csv", headers=basic(TOKEN))).status_code == 200


async def test_webhooks_and_health_keep_their_own_checks(client):
    c, _ = client
    assert (await c.get("/health")).json()["dashboard_auth"] is True
    assert (await c.post("/telegram/webhook", json={"update_id": 1})).status_code == 403  # secret header, not 401
    assert (await c.post("/api/v1/honeypot", json={})).status_code != 401


async def test_without_a_token_the_demo_stays_open(tmp_path):
    store = Store(str(tmp_path / "o.db"))
    await store.init()
    settings = Settings(public_base_url="", dashboard_token="")
    set_runtime(Runtime(settings=settings, store=store, bus=Bus(store)))
    app = create_app(settings, run_startup=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get("/api/v1/cases")).status_code == 200
        assert (await c.get("/health")).json()["dashboard_auth"] is False
    await store.close()
