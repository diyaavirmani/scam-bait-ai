"""Access control review: with DASHBOARD_TOKEN set, every route answers 401 without it except the documented public
ones, which carry their own check. Walks the real route table, so a new route is covered automatically."""
from __future__ import annotations

import re

import httpx
import pytest
from fastapi.routing import iter_route_contexts  # included routers flattened to their effective routes
from starlette.routing import Mount, Route, WebSocketRoute

from app.config import Settings
from app.events import Bus
from app.main import create_app, start_runtime
from app.runtime import Runtime, set_runtime
from app.store import Store
from app.web.access import PUBLIC_PATHS, PUBLIC_PREFIXES, is_public

TOKEN = "walk-token"
# documented public routes and the check each one carries instead of the dashboard token
DOCUMENTED_PUBLIC = {
    "/try/call": "public instructions, no case data",
    "/try/telegram": "public instructions, no case data",
    "/practice/view": "one-time code exchange or channel-bound synthetic case viewer token",
    **{p: "public site without operator data" for p in ("/", "/privacy", "/terms", "/contact", "/icon.svg",
                                                       "/preview.png", "/icon.png", "/touch.png", "/jakarta.woff2", "/sitemap.xml", "/robots.txt")},

    "/health": "names and booleans only",
    "/health/live": "names and booleans only",
    "/health/ready": "names and booleans only",
    "/health/voice": "names and booleans only",
    "/api/v1/honeypot": "API_KEY (x-api-key)",
    "/sms/incoming": "X-Twilio-Signature",
    "/sms/status": "X-Twilio-Signature",
    "/telegram/webhook": "X-Telegram-Bot-Api-Secret-Token",
}
DOCUMENTED_PUBLIC_PREFIX = "/voice/"  # X-Twilio-Signature; the media stream socket takes a single-use token


def concrete(path: str) -> str:
    return re.sub(r"\{case_id\}", "c_000000000001", re.sub(r"\{(?!case_id)[^}]+\}", "x", path))


@pytest.fixture
async def app_and_client(tmp_path):
    store = Store(str(tmp_path / "w.db"))
    await store.init()
    settings = Settings(dashboard_token=TOKEN, api_key="k", app_mode="local_dev")
    set_runtime(Runtime(settings=settings, store=store, bus=Bus(store)))
    app = create_app(settings, run_startup=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield app, c
    await store.close()


def test_the_public_list_is_the_documented_one():
    assert PUBLIC_PATHS == set(DOCUMENTED_PUBLIC) and PUBLIC_PREFIXES == (DOCUMENTED_PUBLIC_PREFIX,)
    for near in ("/playground/private", "/api/v1/playground-other/", "/assets/other.json", "/health/diagnostics", "/healthz", "/api/v1/honeypot/x", "/api/v1/honeypotx", "/telegram/other"):
        assert not is_public(near), near


async def test_every_non_public_route_needs_the_token(app_and_client):
    app, c = app_and_client
    checked, public = [], []
    for route in iter_route_contexts(app.routes):
        original = getattr(route, "original_route", route)
        if isinstance(original, Mount):
            path = route.path + "/x"
            assert (await c.get(path)).status_code == 401, path
            checked.append(path)
            continue
        if isinstance(original, WebSocketRoute):
            assert route.path.startswith(DOCUMENTED_PUBLIC_PREFIX), f"undocumented websocket {route.path}"
            public.append(route.path)
            continue
        assert isinstance(original, Route), type(original)
        path = concrete(route.path)
        if is_public(route.path):
            assert route.path in DOCUMENTED_PUBLIC or route.path.startswith((DOCUMENTED_PUBLIC_PREFIX,)), route.path
            public.append(route.path)
            continue
        for method in sorted((route.methods or {"GET"}) - {"HEAD"}):
            r = await c.request(method, path)
            assert r.status_code == 401, f"{method} {route.path} answered {r.status_code} without the token"
            checked.append(f"{method} {route.path}")
    # the kinds of route the review names are all in the walk
    must = ["GET /playground", "POST /api/v1/playground/session", "GET /api/v1/cases", "GET /api/v1/cases/{case_id}", "POST /api/v1/cases/{case_id}/review",
            "GET /api/v1/events/stream", "GET /api/v1/cases/{case_id}/export.csv", "GET /api/v1/dashboard",
            "GET /api/networks", "GET /api/v1/usage", "GET /health/diagnostics", "GET /alt/api/cases",
            "GET /openapi.json", "GET /dashboard", "GET /overview"]
    for name in must:
        assert name in checked, name
    assert "/voice/stream" in public and "/api/v1/honeypot" in public
    assert len(checked) >= 25


async def test_live_mode_without_a_dashboard_token_refuses_startup(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("CEREBRAS_API_KEY", "y")
    with pytest.raises(RuntimeError, match="DASHBOARD_TOKEN"):
        await start_runtime(Settings(app_mode="live", dashboard_token="", api_key="k", openai_api_key="x",
                                     cerebras_api_key="y", twilio_account_sid="", twilio_auth_token="",
                                     twilio_phone_number="", voice_enabled=None, telegram_bot_token=""))


async def test_practice_pages_do_not_publish_case_access(app_and_client):
    _, client = app_and_client
    for url in ("/try/call", "/try/telegram"):
        response = await client.get(url)
        assert response.status_code == 200
        assert TOKEN not in response.text
    assert (await client.post("/practice/view")).status_code == 403
    for path in ("/practice/view/other", "/practice", "/try/private"):
        assert not is_public(path)
        assert (await client.get(path)).status_code == 401
