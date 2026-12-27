"""Telegram registration is separate from app startup and only uses local fixtures here."""
import json

import httpx
import pytest

from app.config import Settings
from scripts import set_telegram_webhook as webhook


BASE = "https://backend.example"
TARGET = BASE + "/telegram/webhook"
PREVIOUS = "https://previous.example/private-destination"
REDACTED = "private-provider-description"


@pytest.fixture
def registration(monkeypatch):
    settings = Settings(app_mode="live", public_base_url=BASE, offline_demo=False, demo_mode=False,
                        telegram_bot_token="fixture-bot", telegram_webhook_secret="test-secret-" * 4)
    monkeypatch.setattr(webhook, "get_settings", lambda: settings)
    history = []
    remote = {"url": "", "ready": "ready", "channel": "configured", "mode": "live"}

    def handle(request):
        method = request.url.path.rsplit("/", 1)[-1]
        history.append(method)
        if request.url.host == "backend.example":
            assert request.method == "GET" and "Authorization" not in request.headers
            assert request.url.path in ("/health/ready", "/health") and not request.url.query
            if method == "ready":
                return httpx.Response(200, json={"status": remote["ready"]})
            return httpx.Response(200, json={"status": "ok", "mode": remote["mode"],
                                             "channel_status": {"telegram": {"state": remote["channel"]}}})
        assert request.url.host == "api.telegram.org" and request.method == "POST"
        if method == "getWebhookInfo":
            if remote.get("unavailable"):
                raise httpx.ConnectError(REDACTED)
            result = {"url": remote["url"], "pending_update_count": 5, "last_error_message": REDACTED,
                      "max_connections": 1, "allowed_updates": ["message"]}
        else:
            assert method == "setWebhook"
            assert json.loads(request.content) == {
                "url": TARGET, "secret_token": settings.telegram_webhook_secret,
                "drop_pending_updates": False, "allowed_updates": ["message"], "max_connections": 1,
            }
            if remote.get("reject"):
                return httpx.Response(400, json={"ok": False, "description": REDACTED})
            if not remote.get("ignore"):
                remote["url"] = TARGET
            result = True
        return httpx.Response(200, json={"ok": True, "result": result})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handle), **kw))
    return settings, history, remote


async def test_inspection_is_read_only_and_redacted(registration, capsys, caplog):
    settings, history, remote = registration
    remote["url"] = PREVIOUS
    assert await webhook.main([]) == 0
    assert history == ["getWebhookInfo"]
    out = capsys.readouterr().out + caplog.text
    assert "different" in out and "Pending updates 5" in out
    for private in (PREVIOUS, REDACTED, settings.telegram_bot_token, settings.telegram_webhook_secret):
        assert private not in out


@pytest.mark.parametrize("previous", [TARGET, PREVIOUS])
async def test_existing_target_requires_explicit_replacement_even_for_secret_rotation(registration, previous):
    _, history, remote = registration
    remote["url"] = previous
    assert await webhook.main(["--apply"]) == 1
    assert history == ["getWebhookInfo"]
    assert await webhook.main(["--apply", "--replace-existing"]) == 0
    assert history[1:] == ["getWebhookInfo", "ready", "health", "setWebhook", "getWebhookInfo"]


async def test_new_destination_needs_preflight_and_postcheck(registration):
    _, history, remote = registration
    assert await webhook.main(["--apply"]) == 0
    assert remote["url"] == TARGET
    assert history == ["getWebhookInfo", "ready", "health", "setWebhook", "getWebhookInfo"]


@pytest.mark.parametrize("problem", [dict(ready="not_ready"), dict(mode="synthetic_demo"),
                                     dict(channel="disabled"), dict(unavailable=True)])
async def test_registration_requires_successful_inspection_and_live_readiness(registration, problem):
    _, history, remote = registration
    remote.update(problem)
    assert await webhook.main(["--apply"]) == 1
    assert "setWebhook" not in history


@pytest.mark.parametrize("failure", ["reject", "ignore"])
async def test_failed_or_unconfirmed_registration_is_redacted_and_never_retried(registration, failure, capsys):
    _, history, remote = registration
    remote[failure] = True
    assert await webhook.main(["--apply"]) == 1
    assert history.count("setWebhook") == 1
    assert REDACTED not in capsys.readouterr().out


@pytest.mark.parametrize("overrides", [dict(public_base_url="http://backend.example"), dict(offline_demo=True),
                                       dict(public_base_url=BASE + ":8000"),
                                       dict(telegram_webhook_secret="invalid/secret"), dict(telegram_bot_token="")])
async def test_invalid_local_config_makes_no_requests(registration, overrides, monkeypatch):
    from dataclasses import replace

    settings, history, _ = registration
    monkeypatch.setattr(webhook, "get_settings", lambda: replace(settings, **overrides))
    assert await webhook.main(["--apply"]) == 1
    assert history == []
