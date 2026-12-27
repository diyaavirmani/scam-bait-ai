"""Exercise a cold application lifespan and the public API without network or model doubles."""
import asyncio
import socket
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
import yaml

from app import main, runtime
from app.channels import playground as pg
from app.channels.telegram_api import TelegramAPI
from app.config import Settings
from app.detection import ensemble


@pytest.fixture
def offline(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runtime, "_runtime", None)
    monkeypatch.setattr(main, "_selftest", {})
    for key in ("DASHBOARD_TOKEN", "API_KEY", "OPENAI_API_KEY", "CEREBRAS_API_KEY", "DB_PATH",
                "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER", "TWILIO_SMS_ENABLED",
                "TWILIO_SMS_NUMBER", "TWILIO_MESSAGING_SERVICE_SID", "TELEGRAM_BOT_TOKEN",
                "TELEGRAM_WEBHOOK_SECRET", "VOICE_ENABLED", "RECORDING_ENABLED", "TRAINING_REUSE_ENABLED"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OFFLINE_DEMO", "1")
    monkeypatch.setenv("APP_MODE", "synthetic_demo")
    attempts = []

    def forbidden(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("Unexpected network or provider operation")

    for target, name in ((socket.socket, "connect"), (socket, "getaddrinfo"), (main, "build_clients"),
                         (TelegramAPI, "set_webhook"), (ensemble, "cerebras_flag"), (ensemble, "decisions_verdict")):
        monkeypatch.setattr(target, name, forbidden)
    yield Settings()
    assert not attempts


async def test_only_an_explicit_offline_demo_can_skip_credentials(offline, monkeypatch):
    assert offline.db_path == ":memory:"
    assert len(offline.api_key) >= 32 and len(offline.dashboard_token) >= 32
    assert offline.api_key != offline.dashboard_token != Settings().dashboard_token
    assert main.startup_problems(offline) == []
    monkeypatch.delenv("APP_MODE")
    with pytest.raises(RuntimeError, match="APP_MODE=synthetic_demo"):
        await main.start_runtime(Settings(demo_mode=True))
    monkeypatch.delenv("OFFLINE_DEMO")
    for mode in ("synthetic_demo", "local_dev", "live"):
        with pytest.raises(RuntimeError, match="OPENAI_API_KEY, CEREBRAS_API_KEY"):
            await main.start_runtime(Settings(app_mode=mode))


@pytest.mark.parametrize("key,value", [
    ("APP_MODE", "live"), ("APP_MODE", "local_dev"), ("DB_PATH", "real.db"), ("VOICE_ENABLED", "1"),
    ("OPENAI_API_KEY", "test-only"), ("CEREBRAS_API_KEY", "test-only"), ("TELEGRAM_BOT_TOKEN", "test-only"),
    ("TELEGRAM_WEBHOOK_SECRET", "test-only"), ("TWILIO_ACCOUNT_SID", "test-only"),
    ("TWILIO_AUTH_TOKEN", "test-only"), ("TWILIO_PHONE_NUMBER", "test-only"), ("TWILIO_SMS_ENABLED", "1"),
    ("TWILIO_SMS_NUMBER", "test-only"), ("TWILIO_MESSAGING_SERVICE_SID", "test-only"),
])
async def test_forbidden_setting_refused_before_store(offline, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    monkeypatch.setattr(main, "Store", lambda *_: pytest.fail("Opened storage"))
    with pytest.raises(RuntimeError, match=key) as err:
        await main.start_runtime(Settings())
    assert "test-only" not in str(err.value)


def browser(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://demo.example",
                             headers={"X-Playground": "1"})


async def post(http, path, **payload):
    result = await http.post(pg.BASE + path, json=payload)
    assert result.status_code == 200, result.text
    return result.json()


async def test_anonymous_entry_keeps_access_controls_and_passive_health(offline):
    app = main.create_app(offline)
    async with app.router.lifespan_context(app), browser(app) as http:
        rt = runtime.get_runtime()
        assert rt.cerebras is rt.openai is None
        landing = await http.get("/")
        assert landing.status_code == 200 and "og:title" in landing.text
        assert (await http.get("/playground")).status_code == 401
        assert (await http.post(pg.BASE + "/session", json={})).status_code == 401
        for path in ("/api/v1/cases", "/api/v1/events/stream", "/docs", "/health/diagnostics"):
            assert (await http.get(path)).status_code == 401
        assert (await http.post("/api/v1/honeypot", json={})).status_code == 401
        assert (await http.post("/telegram/webhook", json={})).status_code == 403
        for path in ("/health", "/health/ready"):
            response = await http.get(path)
            assert response.status_code == 200
            data = response.json()
            assert data["offline_demo"] and data["provider"] == "simulated"
            assert all(p["state"] == "not_configured" for p in data["providers"].values())
            assert offline.api_key not in response.text and offline.dashboard_token not in response.text
        assert data["checks"]["model_self_test"] is False
        assert (await http.get("/dashboard", headers={"Authorization": f"Bearer {offline.dashboard_token}"})).status_code == 200
    async with browser(main.create_app(replace(offline, offline_demo=False), run_startup=False)) as http:
        assert (await http.get("/dashboard")).status_code == 401


async def completed(http, path):
    async with asyncio.timeout(5):
        while True:
            data = (await http.get(pg.BASE + path)).json()
            if data["report_state"]["status"] == "available":
                return data
            await asyncio.sleep(.01)


async def test_guided_visitor_history_review_and_isolation(offline):
    app = main.create_app(offline)
    async with app.router.lifespan_context(app), browser(app) as http, browser(app) as other:
        for session in (http, other):
            session.headers["Authorization"] = f"Bearer {offline.dashboard_token}"
        root = runtime.get_runtime().report_root
        assert (await post(http, "/session"))["provider"] == "simulated"
        assert (await post(other, "/session"))["cases"] == []
        for name in ("notice", "assistance", "recruitment", "authority", "investment", "verification",
                     "clarification", "kyc"):
            data = await post(http, "/cases", mode="guided", scenario=name, client_id=name)
            cid = data["case"]["id"]
            path = "/cases/" + cid
            for index in range(len(pg.SCENARIOS[name].turns)):
                step = await post(http, path + "/next", step=index, client_id=f"{name}-{index}")
                if name == "kyc" and index == 0:
                    assert step["case"]["fraud_assessment"] == "needs_review"
            data = await completed(http, path)
            assert data["case"]["status"] == "closed" and data["provider"] == "simulated"
            assert data["decision"]["confidence"] is None
            assert data["report_state"]["report"]["generated_by"] == "deterministic"
            assert data["checklist"] and data["participant"]
            if name in ("assistance", "verification", "clarification"):
                assert data["case"]["victim_report"] and not any(r["suspect"] for r in data["evidence"])
                assert any(m["provenance"] == "guidance" for m in data["messages"])
            else:
                expected = "legitimate" if name == "notice" else "suspected"
                assert data["case"]["fraud_assessment"] == expected
                assert data["evidence"]
            assert (await other.get(pg.BASE + path)).status_code == 404
        assert len((await post(http, "/session"))["cases"]) == 8
        assert (await post(other, "/session"))["cases"] == []
        item, = data["evidence"]
        assert item["value"] == "INR 150"
        reviewed = await post(http, path + "/review", client_id="review", item_id=item["item_id"],
                              decision="confirmed", expected_revision=item["revision"])
        assert reviewed["evidence"][0]["decision"] == "confirmed"
        await completed(http, path)
        assert (await http.get(pg.BASE + path + "/export.json")).status_code == 200
        assert (await other.get(pg.BASE + path + "/export.json")).status_code == 404
        assert (root / cid / "report_v1.json").is_file()
        assert (await post(http, "/reset"))["cases"] == []
        assert not (root / cid).exists()
    assert not root.exists()


async def test_import_and_interactive_use_only_visitor_scoped_sender_text(offline):
    app = main.create_app(offline)
    async with app.router.lifespan_context(app), browser(app) as http, browser(app) as other:
        script = "Pay the refundable registration fee of ₹749 to secure your remote employment application now."
        for client in (other, http):
            client.headers["Authorization"] = f"Bearer {offline.dashboard_token}"
            await post(client, "/session")
            imported = await post(client, "/import", client_id="import", messages=[{"role": "sender", "text": script}])
            assert imported["case"]["fraud_assessment"] == "suspected"
            assert not imported["related"]
        data = await post(http, "/cases", client_id="fresh", mode="interactive")
        path = "/cases/" + data["case"]["id"]
        result = await post(http, path + "/messages", client_id="message", text=script)
        assert [row["case_id"] for row in result["related"]] == [imported["case"]["id"]]
        assert result["evidence"][0]["value"] == "INR 749"
        ambiguous = await post(http, "/import", client_id="ambiguous", messages=[
            {"role": "sender", "text": "Hello there."}, {"role": "assistant", "text": script}])
        assert ambiguous["case"]["fraud_assessment"] == "needs_review"
        assert not ambiguous["related"]


def test_blueprint_is_an_offline_single_worker_without_live_keys():
    repo = Path(__file__).resolve().parents[1]
    service, = yaml.safe_load((repo / "deploy" / "render.offline.yaml").read_text())["services"]
    assert service["plan"] == "free" and service["numInstances"] == 1 and "disk" not in service
    assert service["autoDeployTrigger"] == "off" and service["healthCheckPath"] == "/health/ready"
    assert "uvicorn app.main:app" in service["startCommand"] and "--workers 1" in service["startCommand"]
    env = {item["key"]: item["value"] for item in service["envVars"]}
    assert env.pop("PYTHON_VERSION").startswith("3.12.")
    assert env == {"PYTHON_DOTENV_DISABLED": "1", "APP_MODE": "synthetic_demo",
                   "OFFLINE_DEMO": "1", "DB_PATH": ":memory:"}
