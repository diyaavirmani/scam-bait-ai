"""Defect 11: liveness, readiness, voice configuration and diagnostics; safe error responses. No route calls a
provider, and no response carries a secret, a phone number or case data (docs/foundation/PRIVACY.md lists what the
health routes do return: booleans, status words, the mode, setting names, model names and the decisions reason)."""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi import APIRouter

import app.main as main
from app.config import Settings
from app.events import Bus
from app.main import create_app
from app.runtime import Runtime, set_runtime
from app.store import Store

SECRETS = {"openai_api_key": "sk-test-OPENAI0000secret", "cerebras_api_key": "csk-test-CEREBRAS0000secret",
           "twilio_auth_token": "a" * 32, "dashboard_token": "dash-token-0000secret", "api_key": "api-key-0000secret",
           "telegram_bot_token": "123456789:" + "B" * 35, "telegram_webhook_secret": "tg-secret-0000secret",
           "twilio_account_sid": "AC" + "c" * 32}
TOKEN = SECRETS["dashboard_token"]


class NoNetworkCerebras:
    """Any provider call from a health route fails the test."""
    limiters: dict = {}

    def __getattr__(self, name):
        raise AssertionError(f"health route touched the provider: {name}")


def full_settings(**kw) -> Settings:
    base = dict(SECRETS, public_base_url="https://sb.example", live_model="gpt-live-1", app_mode="local_dev")
    base.update(kw)
    return Settings(**base)


@pytest.fixture
async def make_client(tmp_path, monkeypatch):
    stores = []

    async def make(settings: Settings, selftest_ok: bool = True, with_store: bool = True):
        monkeypatch.setattr(main, "_selftest", {"ok": selftest_ok, "detail": "ok" if selftest_ok else "not run"})
        store = None
        if with_store:
            store = Store(str(tmp_path / f"h{len(stores)}.db"))
            await store.init()
            stores.append(store)
        set_runtime(Runtime(settings=settings, store=store, bus=Bus(store), cerebras=NoNetworkCerebras()))
        app = create_app(settings, run_startup=False)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                 base_url="http://test"), app

    yield make
    for s in stores:
        await s.close()


def assert_no_secret(body) -> None:
    text = json.dumps(body) if not isinstance(body, str) else body
    for value in SECRETS.values():
        assert value not in text


async def test_health_stays_backward_compatible(make_client):
    c, _ = await make_client(full_settings())
    r = await c.get("/health")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ok"
    assert set(body["checks"]) == {"database", "models", "decisions"} and body["dashboard_auth"] is True
    assert_no_secret(body)


async def test_unauthenticated_health_reveals_no_secret_phone_number_or_case_data(make_client, tmp_path):
    settings = full_settings(twilio_phone_number="+15551234567", consent_notice_url="https://notice.example/n",
                             db_path=str(tmp_path / "secret-db-name.db"))
    c, _ = await make_client(settings)
    main._selftest.update({"models": ["persona-model-x", "flag-model-y"]})  # as after a real startup self-test
    from app.runtime import get_runtime
    store = get_runtime().store
    case = await store.new_case("call", "call:CA0123456789abcdef")
    mid = await store.add_message(case["id"], "scammer", "Call me on +91 98765 43210")
    await store.add_intel(case["id"], "phone", "+919876543210", mid)
    for path in ("/health", "/health/live", "/health/ready", "/health/voice"):
        r = await c.get(path)
        assert_no_secret(r.text)
        for value in ("+15551234567", "5551234567", "sb.example", "notice.example", "secret-db-name", case["id"],
                      "CA0123456789abcdef", "9876543210", "98765 43210"):
            assert value not in r.text, (path, value)
    assert (await c.get("/health")).json()["checks"]["models"]["models"] == ["persona-model-x", "flag-model-y"]


async def test_live_needs_no_dependency(make_client):
    c, _ = await make_client(full_settings(), selftest_ok=False, with_store=False)
    r = await c.get("/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_ready_when_database_models_and_config_are_ok(make_client):
    c, _ = await make_client(full_settings())
    r = await c.get("/health/ready")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ready"
    assert body["checks"]["database"] is True and body["checks"]["model_self_test"] is True
    assert body["checks"]["config"]["ok"] is True
    assert_no_secret(body)


@pytest.mark.parametrize("case", ["no_db", "selftest", "config", "live_unsafe"])
async def test_not_ready_names_the_failing_check(make_client, case):
    settings = {"config": full_settings(openai_api_key=""),
                "live_unsafe": full_settings(app_mode="live", api_key="")}.get(case, full_settings())
    c, _ = await make_client(settings, selftest_ok=case != "selftest", with_store=case != "no_db")
    r = await c.get("/health/ready")
    body = r.json()
    assert r.status_code == 503 and body["status"] == "not_ready"
    if case == "no_db":
        assert body["checks"]["database"] is False
    if case == "selftest":
        assert body["checks"]["model_self_test"] is False
    if case == "config":
        assert body["checks"]["config"]["missing"] == ["OPENAI_API_KEY"]
    if case == "live_unsafe":
        assert any("API_KEY" in p for p in body["checks"]["config"]["problems"])
    assert_no_secret(body)


async def test_voice_configured(make_client):
    c, _ = await make_client(full_settings())
    r = await c.get("/health/voice")
    body = r.json()
    assert r.status_code == 200 and body["configured"] is True and body["missing"] == []
    assert all(v is True for v in body["checks"].values())
    assert "does not prove" in body["scope"] and "end-to-end telephone call" in body["scope"]
    assert_no_secret(body)


async def test_voice_not_configured_lists_names_only(make_client):
    settings = full_settings(openai_api_key="", twilio_auth_token="", public_base_url="http://sb.example")
    c, _ = await make_client(settings)
    r = await c.get("/health/voice")
    body = r.json()
    assert r.status_code == 503 and body["configured"] is False
    assert set(body["missing"]) == {"openai_api_key_present", "public_base_url_https", "twilio_auth_token_present",
                                    "signature_validation_enabled"}
    assert all(isinstance(v, bool) for v in body["checks"].values())
    assert "sb.example" not in json.dumps(body)
    assert_no_secret(body)


async def test_diagnostics_need_the_dashboard_token(make_client):
    c, _ = await make_client(full_settings())
    assert (await c.get("/health/diagnostics")).status_code == 401
    assert (await c.get("/health/diagnostics", headers={"Authorization": "Bearer wrong"})).status_code == 401
    r = await c.get("/health/diagnostics", headers={"Authorization": f"Bearer {TOKEN}"})
    body = r.json()
    assert r.status_code == 200 and body["mode"] == "local_dev"
    assert body["settings_present"]["OPENAI_API_KEY"] is True and body["model_self_test"] is True
    assert body["data_protection"]["recording_enabled"] is False
    assert body["usage_last_24h"]["requests"] == 0
    assert_no_secret(body)


async def test_diagnostics_refused_without_a_configured_token(make_client):
    c, _ = await make_client(full_settings(dashboard_token=""))
    assert (await c.get("/health/diagnostics")).status_code == 403


async def test_unhandled_error_is_a_safe_500(make_client):
    c, app = await make_client(full_settings(dashboard_token=""))
    boom = APIRouter()

    @boom.get("/api/v1/boom")
    async def explode():
        raise RuntimeError(f"db at /srv/x failed with key {SECRETS['openai_api_key']}")

    app.include_router(boom)
    r = await c.get("/api/v1/boom")
    assert r.status_code == 500
    assert r.json() == {"status": "error", "error": "internal error", "error_category": "unclassified"}
    assert "Traceback" not in r.text and "/srv/x" not in r.text
    assert_no_secret(r.text)


async def test_validation_errors_do_not_echo_input(make_client):
    c, _ = await make_client(full_settings(dashboard_token="", api_key=""))
    r = await c.post("/api/v1/honeypot", json={"sessionId": "s1", "message": {"sender": "scammer",
                                                                               "text": "OTP is 482913 " * 900,
                                                                               "timestamp": 1}})
    assert r.status_code == 422
    assert "482913" not in r.text and all(set(e) == {"loc", "msg", "type"} for e in r.json()["detail"])
