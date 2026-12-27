"""Deployment configuration and startup with no real keys, inference or channel traffic."""
from dataclasses import replace
from pathlib import Path
import secrets

import httpx
import pytest
import yaml
from dotenv import dotenv_values

from app import main
from app.channels import telegram_api
from app.config import Settings, valid_origin
from app.providers import ProviderError
from scripts import check_environment as validator

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PDF_FONT_PATH", raising=False)
    return Settings(app_mode="live", db_path="data/db.sqlite", report_dir="data/reports", export_dir="data/exports",
                    voice_enabled=True, public_base_url="https://calls.example", api_key=secrets.token_hex(),
                    dashboard_token=secrets.token_hex(), telegram_webhook_secret=secrets.token_hex(),
                    consent_required=True, consent_notice_version="v1", telegram_bot_token="123:fixture_only",
                    twilio_account_sid="AC" + "1"*32, twilio_phone_number="+12025550111", twilio_auth_token="fixture",
                    openai_api_key="fixture", cerebras_api_key="fixture")


def test_render_blueprint_build_and_guarded_launch(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    service, = yaml.safe_load((ROOT / "render.yaml").read_text())["services"]
    assert service["plan"] == "free" and service["numInstances"] == 1 and "disk" not in service
    assert service["autoDeployTrigger"] == "off" and service["healthCheckPath"] == "/health/live"
    assert service["branch"] == "main" and service["runtime"] == "python"
    assert all(part in service["buildCommand"] for part in ("pip install -r requirements.txt", "dashboard ci", "dashboard run build"))
    assert all(part in service["startCommand"] for part in ("check_environment.py &&", "uvicorn app.main:app",
                                                            "--port $PORT", "--workers 1", "--no-access-log"))
    private = set()
    example = dotenv_values(ROOT / ".env.example")
    for item in service["envVars"]:
        key = item["key"]
        if item.get("sync") is False:
            assert "value" not in item and example[key] == ""
            private.add(key)
        else:
            if key in example:
                assert item["value"] == example[key]
            monkeypatch.setenv(key, item["value"])
    assert private == set(validator.APPLICATION_SECRETS) | {"OPENAI_API_KEY", "CEREBRAS_API_KEY",
        "TWILIO_PHONE_NUMBER", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TELEGRAM_BOT_TOKEN"}
    assert Settings().is_live and not Settings().offline_demo and Settings().db_path != ":memory:"
    assert not any("SMS" in k or "PLAYGROUND" in k for k in example)


def test_trusted_origin_and_consent_precedence(monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "")
    monkeypatch.setenv("CONSENT_NOTICE_URL", "")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://service.onrender.com/")
    monkeypatch.delenv("RENDER", raising=False)
    assert not Settings().public_base_url
    monkeypatch.setenv("RENDER", "true")
    assert Settings(consent_required=True).consent_notice_url == "https://service.onrender.com/privacy"
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://service.onrender.com.example")
    assert not Settings().public_base_url
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://custom.example/")
    assert Settings(consent_required=True).public_base_url == "https://custom.example"
    monkeypatch.setenv("CONSENT_NOTICE_URL", "https://other.example/legal")
    assert Settings(consent_required=True).consent_notice_url == "https://other.example/legal"


@pytest.mark.parametrize("origin", ["http://x.example","https://x.example?","https://x.example:65537",
                                    "https://x.example/#","https://a@x.example","https://x.example/path",
                                    "https://x..example","https://x.example\n"])
def test_reject_non_origins(origin):
    assert not valid_origin(origin)


@pytest.mark.parametrize("field,bad", [
    ("app_mode","unrecognised"), ("db_path",":memory:"), ("db_path","file::memory:"), ("report_dir",""),
    ("export_dir"," "), ("demo_mode",True), ("offline_demo",True), ("public_base_url",""),
    ("telegram_webhook_secret","x"*40+"!"), ("dashboard_token","abc"), ("consent_required",False),
    ("consent_notice_url","http://example.invalid"), ("consent_notice_version",""), ("retention_days",0),
    ("twilio_phone_number","123"), ("twilio_sms_enabled",True), ("flag_model",""), ("live_model"," "),
    ("decisions_model",""), ("decisions_model","unrelated"), ("live_model","gpt-realtime"), ("persona_model",""), ("openai_api_key",""), ("cerebras_api_key","")])
def test_reject_incomplete_service(live,field,bad):
    assert validator.checks(replace(live, **{field:bad}))[field.upper() if field!="twilio_sms_enabled" else "SMS_DISABLED"] != "PASS"


async def test_preflight_preserves_secrets_and_does_not_call_catalog(live,monkeypatch,capsys):
    monkeypatch.setattr(validator, "get_settings", lambda:live)
    monkeypatch.setattr(validator, "build_clients", lambda *_:pytest.fail("provider call"))
    assert await validator.run() == 0
    assert Path("data/reports").is_dir() and Path("data/exports").is_dir()
    assert not Path(live.db_path).exists()
    output = capsys.readouterr().out
    assert all(getattr(live, key.lower()) not in output for key in validator.APPLICATION_SECRETS)
    assert "fixture" not in output and "calls.example" not in output
    assert validator.checks(replace(live,api_key=live.dashboard_token))["INDEPENDENT_SECRETS"] == "INVALID"
    Path("not-a-dir").touch()
    assert validator.checks(replace(live,report_dir="not-a-dir/reports"))["REPORT_DIR"] == "INVALID"
    assert live.live_problems() == []
    assert not validator.separate_roots(replace(live, report_dir="data"))
    assert not validator.separate_roots(replace(live, export_dir="data/reports/items"))
    assert not validator.separate_roots(replace(live, report_dir=str(ROOT / "app/web/dist/records")))


async def test_preflight_refuses_external_in_ci(live,monkeypatch,capsys):
    monkeypatch.setenv("CI","1")
    monkeypatch.setattr(validator, "get_settings", lambda:live)
    monkeypatch.setattr(validator, "build_clients", lambda *_:pytest.fail("provider call"))
    assert await validator.run(True,True) == 1
    assert "REFUSED" in capsys.readouterr().out


async def test_verify_bot_identity_without_delivery(live,monkeypatch):
    async def post(self,method,payload):
        assert method == "getMe" and payload == {}
        return "accepted", {"result":{"username":"Example_Fixture_Bot","is_bot": True}}
    monkeypatch.setattr(telegram_api.TelegramAPI,"post",post)
    assert await telegram_api.verified_username(replace(live,public_telegram_username="auto")) == "Example_Fixture_Bot"
    assert not await telegram_api.verified_username(replace(live,public_telegram_username="unrelated_bot"))
    assert not await telegram_api.verified_username(replace(live,offline_demo=True))


async def test_live_startup_checks_both_and_recovers_once(live,monkeypatch):
    class Catalog:
        def __init__(self, failures):
            self.failures, self.count = failures, 0

        async def self_test(self):
            self.count += 1
            if self.failures:
                raise ProviderError(self.failures.pop(0))
            return {"ok":True}

    monkeypatch.setattr(main, "_selftest", {"ok": False})
    monkeypatch.setattr("app.runtime._runtime", None)
    a,b = Catalog(["outage"]),Catalog([])
    monkeypatch.setattr(main,"build_clients",lambda _: (a,b))
    rt = await main.start_runtime(live)
    try:
        assert (a.count,b.count)==(2,1)
        app = main.create_app(live,run_startup=False)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="https://test.invalid") as c:
            assert (await c.get("/health/ready")).status_code==200
            assert (await c.get("/health")).json()["providers"]["openai"]["decisions_state"]=="not_checked"
            rt.health.observe("openai","decisions",1,"bad_output")
            assert (await c.get("/health/ready")).status_code==503
            assert (await c.get("/health/live")).status_code==200
            assert (a.count,b.count)==(2,1)
    finally:
        await main.close_runtime(rt)
    b.failures=["unavailable"]
    with pytest.raises(ProviderError):
        await main.start_runtime(live)
    assert b.count==2 and not main._selftest["ok"]


async def test_role_checks_keep_model_access_separate_and_redacted(live, monkeypatch, capsys):
    async def listed(self):
        return {live.flag_model}

    async def denied(self):
        raise ProviderError("unavailable", "HTTP 401 private detail")

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(validator, "get_settings", lambda: live)
    monkeypatch.setattr("app.providers.cerebras.CerebrasClient.available_models", listed)
    monkeypatch.setattr("app.providers.openai_client.OpenAIClient.available_models", denied)
    assert await validator.run(providers=True) == 1
    out = capsys.readouterr().out
    assert "private detail" not in out and "fixture" not in out
    assert "NOT LISTED" in out and out.count("ACCESS DENIED") == 2
    assert any(line.startswith("FLAG_MODEL_ACCOUNT") and line.endswith("LISTED") for line in out.splitlines())
