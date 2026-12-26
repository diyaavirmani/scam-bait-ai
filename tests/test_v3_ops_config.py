"""Operating modes: defaults, live-mode refusal of unsafe configurations, data-protection settings and synthetic
case marking. No network: startup checks fail before any client is built."""
from __future__ import annotations

import logging

import pytest

from app.config import APP_MODES, Settings
from app.events import Bus
from app.main import start_runtime, startup_problems
from app.privacy import install_store_hooks, is_synthetic_mode, training_reuse_allowed
from app.runtime import Runtime, set_runtime
from app.store import Store

SECRETS = {"openai_api_key": "sk-live-AAAA1111", "cerebras_api_key": "csk-live-BBBB2222",
           "dashboard_token": "dash-CCCC3333", "api_key": "api-DDDD4444", "twilio_auth_token": "e" * 32,
           "telegram_bot_token": "123456789:" + "F" * 35, "telegram_webhook_secret": "tg-GGGG5555"}


def live(**kw) -> Settings:
    base = dict(SECRETS, app_mode="live", public_base_url="https://sb.example", twilio_account_sid="AC1",
                voice_enabled=None)
    base.update(kw)
    return Settings(**base)


def test_mode_defaults_follow_demo_mode(monkeypatch):
    monkeypatch.delenv("APP_MODE", raising=False)
    assert Settings(demo_mode=True).app_mode == "synthetic_demo"
    assert Settings(demo_mode=False).app_mode == "local_dev"
    monkeypatch.setenv("APP_MODE", "LIVE")
    assert Settings(demo_mode=True).app_mode == "live"  # an explicit APP_MODE wins
    assert set(APP_MODES) == {"synthetic_demo", "local_dev", "live"}


def test_data_protection_defaults(monkeypatch):
    for name in ("RECORDING_ENABLED", "TRAINING_REUSE_ENABLED", "CONSENT_REQUIRED", "RETENTION_DAYS"):
        monkeypatch.delenv(name, raising=False)
    s = Settings()
    assert s.recording_enabled is False and s.training_reuse_enabled is False and s.consent_required is False
    assert s.retention_days == 90 and s.advisories() == []
    monkeypatch.setenv("RECORDING_ENABLED", "1")
    assert "no audio recorder" in Settings().advisories()[0]


def test_unknown_mode_is_refused_in_any_environment():
    assert startup_problems(Settings(app_mode="production", openai_api_key="x", cerebras_api_key="y"))


def test_safe_live_configuration_passes():
    assert live().live_problems() == []


@pytest.mark.parametrize("field,needle", [
    ("dashboard_token", "DASHBOARD_TOKEN"),
    ("api_key", "API_KEY"),
    ("twilio_auth_token", "TWILIO_AUTH_TOKEN"),
    ("telegram_webhook_secret", "TELEGRAM_WEBHOOK_SECRET"),
])
async def test_live_mode_refuses_unsafe_config_at_startup(monkeypatch, field, needle):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-live-AAAA1111")
    monkeypatch.setenv("CEREBRAS_API_KEY", "csk-live-BBBB2222")
    settings = live(**{field: ""})
    with pytest.raises(RuntimeError, match=needle) as ei:
        await start_runtime(settings)
    message = str(ei.value)
    assert "APP_MODE=live" in message
    for value in SECRETS.values():
        assert value not in message


def test_voice_checks_apply_only_when_voice_is_enabled():
    no_voice = live(twilio_account_sid="", twilio_auth_token="", voice_enabled=None)
    assert no_voice.voice_enabled is False and no_voice.live_problems() == []
    plain_http = live(public_base_url="http://sb.example")
    assert any("PUBLIC_BASE_URL" in p for p in plain_http.live_problems())
    forced = live(twilio_account_sid="", twilio_auth_token="", voice_enabled=True)
    assert any("TWILIO_AUTH_TOKEN" in p for p in forced.live_problems())


def test_local_and_demo_modes_keep_open_defaults():
    for mode in ("local_dev", "synthetic_demo"):
        assert Settings(app_mode=mode, dashboard_token="", api_key="").live_problems() == []


async def _store(tmp_path, mode: str) -> Store:
    store = Store(str(tmp_path / f"{mode}.db"))
    await store.init()
    set_runtime(Runtime(settings=Settings(app_mode=mode), store=store, bus=Bus(store)))
    install_store_hooks(store)
    install_store_hooks(store)  # idempotent
    return store


async def test_synthetic_demo_marks_new_cases(tmp_path):
    store = await _store(tmp_path, "synthetic_demo")
    assert is_synthetic_mode()
    case = await store.get_or_create_case("api", "api:s1")
    assert case["synthetic"] == 1 and (await store.get_case(case["id"]))["synthetic"] == 1
    tg = await store.new_case("telegram", "tg:1")
    assert (await store.get_case(tg["id"]))["synthetic"] == 1
    await store.close()


async def test_other_modes_do_not_mark_cases(tmp_path):
    store = await _store(tmp_path, "local_dev")
    case = await store.new_case("api", "api:s2")
    assert (await store.get_case(case["id"]))["synthetic"] == 0
    await store.close()


def test_training_reuse_needs_the_flag_and_a_synthetic_case():
    off, on = Settings(training_reuse_enabled=False), Settings(training_reuse_enabled=True)
    assert training_reuse_allowed({"synthetic": 1}, off) is False
    assert training_reuse_allowed({"synthetic": 1}, on) is True
    assert training_reuse_allowed({"synthetic": 0}, on) is False  # real cases: no consent collected


async def test_startup_logs_no_setting_values(monkeypatch, caplog):
    monkeypatch.setenv("OPENAI_API_KEY", "")
    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError):
        await start_runtime(live(dashboard_token=""))
    for value in SECRETS.values():
        assert value not in caplog.text
