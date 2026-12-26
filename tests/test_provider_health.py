"""No network or credentials. Exercise provider clients against a controlled transport."""
import json

import httpx
import pytest

from app import main
from app.config import Settings
from app.detection.decisions import decisions_verdict
from app.providers import ProviderError, build_clients
from app.runtime import Runtime, set_runtime
from app.store import Store


@pytest.fixture
async def health(tmp_path, monkeypatch):
    settings = Settings(db_path=str(tmp_path / "health.db"), openai_api_key="fixture", cerebras_api_key="fixture")
    store = Store(settings.db_path)
    await store.init()
    model = {"status": 200, "count": 0}

    def fake(request):
        model["count"] += 1
        if model["status"] == "timeout":
            raise httpx.ReadTimeout("private response text", request=request)
        return httpx.Response(model["status"], json={"answers": [
            {"name": "is_scam", "type": "predicate", "probability": 0.81}], "private": "private response text"})

    monkeypatch.setattr(main, "_selftest", {"ok": True, "detail": "ok"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as transport:
        cb, oa = build_clients(settings, transport)
        runtime = Runtime(settings, store, None, cb, oa)
        monkeypatch.setattr("app.runtime._runtime", runtime)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.create_app(settings, run_startup=False)),
                                     base_url="http://test") as client:
            try:
                yield runtime, model, client
            finally:
                await store.close()


async def test_no_latched_decisions_and_no_paid_probes(health):
    rt, model, client = health
    for status, success in ((403, False), (403, False), (200, True), (429, False), ("timeout", False), (200, True)):
        model["status"] = status
        verdict = await decisions_verdict([{"role": "scammer", "text": "private question"}], "c_test")
        assert verdict.available is success
        before = model["count"]
        result = await client.get("/health")
        assert model["count"] == before
        assert "private" not in result.text and "fixture" not in result.text
        assert result.status_code == (200 if success else 503)
        observed = result.json()["providers"]["openai"]
        assert observed["state"] == ("healthy" if success else "unavailable")
        if status == 429:
            assert observed["last_failure_category"] == "rate_limit"
        if status == "timeout":
            assert observed["last_failure_category"] == "timeout"
    assert model["count"] == 6 and observed["last_success"] and observed["last_failure"]
    assert observed["last_latency_ms"] >= 0 and observed["last_outcome"] == "success"
    assert result.json()["checks"]["decisions"]["available"]


async def test_freshness_readiness_fallback_and_restart(health, monkeypatch):
    rt, model, client = health
    now = [1000.0]
    monkeypatch.setattr(rt.health, "clock", lambda: now[0])
    assert (await client.get("/health")).json()["providers"]["openai"]["state"] == "not_checked"
    for status in ("outage", "bad_output", "rate_limit_quota", None):
        async def call(**kwargs):
            if status:
                raise ProviderError(status, "private exception")
            return {"ok": True}, None

        monkeypatch.setattr(rt.cerebras, "_chat_json", call)
        try:
            await rt.cerebras.chat_json(step="report", model="synthetic", messages=[], schema={}, schema_name="r",
                                        priority=1, max_completion_tokens=10, reasoning_effort=None)
        except ProviderError as exc:
            assert exc.kind == status
        result = await client.get("/health")
        assert result.json()["checks"]["models"]["ok"] is (not status)
        assert (await client.get("/health/ready")).status_code == (503 if status else 200)
        if status == "outage":
            rt.health.observe("openai", "report_fallback", 19)
            assert (await client.get("/health")).json()["providers"]["openai"]["fallback_used"]
        assert (await client.get("/health/live")).status_code == 200
    now[0] += rt.settings.health_freshness_seconds + 1
    assert (await client.get("/health")).json()["providers"]["cerebras"]["state"] == "stale"
    set_runtime(Runtime(rt.settings, rt.store, None))
    assert (await client.get("/health")).json()["providers"]["cerebras"]["state"] == "not_checked"
    assert not model["count"]


async def test_startup_observed_and_reset_on_failure(tmp_path, monkeypatch):
    settings = Settings(db_path=str(tmp_path / "startup.db"), cerebras_api_key="fixture", openai_api_key="fixture")
    monkeypatch.setattr(main, "startup_problems", lambda s: [])
    monkeypatch.setenv("TELEGRAM_AUTO_WEBHOOK", "0")
    monkeypatch.setattr(main, "_selftest", {"ok": False})
    monkeypatch.setattr("app.runtime._runtime", None)

    class Startup:
        fail = False

        async def self_test(self):
            if self.fail:
                raise ProviderError("outage", "private response text")
            return {"ok": True, "models": ["synthetic"]}

    fake = Startup()
    monkeypatch.setattr(main, "build_clients", lambda s: (fake, None))
    rt = await main.start_runtime(settings)
    try:
        assert rt.health.snapshot(settings)["cerebras"]["state"] == "healthy"
        assert rt.health.snapshot(Settings(cerebras_api_key=""))["cerebras"]["state"] == "not_configured"
        assert "private" not in json.dumps(rt.health.snapshot(settings))
    finally:
        await rt.store.close()
    fake.fail = True
    with pytest.raises(ProviderError):
        await main.start_runtime(settings)
    assert not main._selftest["ok"]


def test_observation_and_turn_limits(monkeypatch):
    monkeypatch.setenv("MAX_TURNS", "36")
    monkeypatch.setenv("HEALTH_FRESHNESS_SECONDS", "60")
    assert Settings().max_turns == 36 and Settings().health_freshness_seconds == 60
    monkeypatch.setenv("MAX_TURNS", "0")
    assert Settings().max_turns > 0


async def test_independent_decisions_health_and_stale_warning(health, monkeypatch):
    rt, model, client = health
    now = [100.0]
    monkeypatch.setattr(rt.health, "clock", lambda: now[0])
    model["status"] = 403
    assert not (await decisions_verdict([], "c_x")).available
    rt.health.observe("openai", "moderation", 10)
    result = await client.get("/health")
    assert result.status_code == 503
    oa = result.json()["providers"]["openai"]
    assert oa["state"] == "healthy" and oa["decisions_state"] == "unavailable"
    now[0] += rt.settings.health_freshness_seconds
    result = (await client.get("/health")).json()
    assert result["providers"]["openai"]["decisions_state"] == "stale"
    assert result["checks"]["decisions"]["reason"] == "stale"
    model["status"] = 200
    assert (await decisions_verdict([], "c_x")).available
    recovered = (await client.get("/health")).json()
    assert recovered["providers"]["openai"]["decisions_state"] == "healthy"
    assert recovered["checks"]["decisions"]["available"]
