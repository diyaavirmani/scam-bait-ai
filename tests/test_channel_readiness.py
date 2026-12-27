"""Offline operator diagnostics, publication and receipt boundaries."""
import asyncio
import time
from dataclasses import replace

import pytest

from app.channel_health import ChannelHealth
from app.channels import telegram_api
from app.config import Settings
from app.providers.health import ProviderHealth
from test_gather_report import action, practice  # noqa: F401
from test_v3_ops_health import make_client  # noqa: F401
from test_v3_orch_support import drain
from test_v3_voice_channels import FORM, INCOMING, STATUS, post


def configured(**changes):
    settings = Settings(app_mode="live", voice_enabled=True, voice_transport="gather", public_base_url="https://test.example",
                        dashboard_token="private-operator", consent_required=True, consent_notice_version="v1",
                        twilio_account_sid="AC" + "a" * 32, twilio_phone_number=FORM["To"], twilio_auth_token="private-twilio",
                        publish_voice=True, openai_api_key="fixture-model-one", cerebras_api_key="fixture-model-two",
                        public_contact_email="contact@example.org")
    return replace(settings, **changes)


@pytest.mark.parametrize("changes,state,publish", [
    ({}, "awaiting_first_event", True),
    ({"publish_voice": False}, "awaiting_first_event", False),
    ({"voice_enabled": False}, "disabled", False),
    ({"twilio_auth_token": ""}, "not_configured", False),
    ({"twilio_phone_number": ""}, "not_configured", False),
    ({"twilio_account_sid": ""}, "not_configured", False),
    ({"public_base_url": ""}, "not_configured", False),
    ({"app_mode": "synthetic_demo"}, "disabled", False),
])
async def test_publication_independent_from_receipts(make_client, changes, state, publish):
    s = configured(**changes)
    c, _ = await make_client(s)
    for path in ("/", "/contact"):
        page = (await c.get(path)).text
        assert (FORM["To"] in page) is publish
        assert s.dashboard_token not in page and "private-twilio" not in page
    for path in ("/health", "/health/ready", "/health/voice"):
        response = await c.get(path)
        assert FORM["To"] not in response.text and "demo_caller" not in response.text
    item = (await c.get("/health")).json()["channel_status"]["voice"]
    assert item["state"] == state and not item["verified"]
    assert (await c.get("/health/diagnostics")).status_code == 401
    info = await c.get("/health/diagnostics", auth=("operator", s.dashboard_token))
    v = info.json()["voice"]
    assert v["voice_published"] is publish and not v["practice_available"]
    assert not v["demo_caller_configured"] and not v["demo_caller_valid"]


async def test_private_operator_practice_visibility_and_contact(make_client):
    settings = configured(voice_demo_caller=FORM["From"], publish_voice=False)
    c, _ = await make_client(settings)
    info = await c.get("/health/diagnostics", auth=("operator", settings.dashboard_token))
    v = info.json()["voice"]
    assert v["demo_caller_configured"] and v["demo_caller_valid"] and v["practice_available"]
    assert v["consent_enabled"] and v["voice_enabled"] and v["voice_configured"] and not v["voice_published"]
    assert FORM["From"] not in info.text
    assert not configured(voice_demo_caller=FORM["To"]).demo_caller_valid
    assert 'data-contact="contact@example.org"' in (await c.get("/contact")).text
    c, _ = await make_client(configured(public_contact_email="hidden@example.org?bcc=private"))
    assert "hidden@" not in (await c.get("/contact")).text


async def test_signed_voice_stages_required_with_same_call(practice):
    client, rt, _ = practice
    assert (await client.get(INCOMING)).status_code == 200  # readiness text only
    assert not rt.channels.voice.events
    assert (await client.post(INCOMING, data=FORM)).status_code == 403
    assert not rt.channels.voice.events
    digit = action(await post(client, INCOMING), "dtmf")
    callback = action(await post(client, digit, Digits="2"), "speech")
    assert not rt.channels.voice.success_at
    await post(client, callback, SpeechResult="Pay a refundable application fee of Rs 300 for the job today.")
    assert "response" in rt.channels.voice.events and not rt.channels.voice.success_at
    await post(client, STATUS, CallStatus="completed", CallSid="CA_other")
    assert not rt.channels.voice.success_at
    await post(client, STATUS, CallStatus="completed")
    first = rt.channels.voice.success_at
    assert first and rt.channels.voice.snapshot(300, detail=True)["verified"]
    await post(client, STATUS, CallStatus="completed")
    assert first == rt.channels.voice.success_at


async def test_signed_hangup_after_consent_closes_without_verifying_speech(practice):
    client, rt, _ = practice
    await post(client, action(await post(client, INCOMING), "dtmf"), Digits="1")
    await post(client, STATUS, CallStatus="completed")
    await drain()
    case, = await rt.store.list_cases()
    assert case["status"] == "closed" and not rt.channels.voice.success_at
    detail = (await client.get("/api/v1/cases/" + case["id"], auth=("op", rt.settings.dashboard_token))).json()
    assert detail["report_state"]["status"] == "available"
    report = detail["report_state"]["report"]
    assert report["generated_by"] == "deterministic" and not rt.cerebras.calls
    assert report["communication_stats"]["incoming"] == 0 and not report["suspect_identifiers"]


def test_health_requires_a_fresh_exchange_and_recovers(monkeypatch):
    now = [1000.]
    monkeypatch.setattr("app.channel_health.time.time", lambda: now[0])
    h = ChannelHealth()
    for event in ("inbound", "consent", "speech", "failed", "response", "completed"):
        h.call("first", event)
    assert h.voice.snapshot(300, detail=False) == {"state": "degraded", "verified": False}
    now[0] += 1
    for event in ("inbound", "consent", "speech", "response", "completed"):
        h.call("next", event)
    assert h.voice.snapshot(300, detail=False)["verified"]
    now[0] += 310
    view = h.voice.snapshot(300, detail=True)
    assert view["state"] == "stale" and view["interaction_completed"] and not view["verified"]


@pytest.mark.parametrize("url,updates,recent,expected", [
    ("", ["message"], False, "missing"), ("https://other.invalid/hidden", [], False, "mismatch"),
    (None, ["edited_message"], False, "degraded"), (None, ["message"], True, "degraded"),
    (None, ["message"], False, "matched"), (None, [], False, "matched"),
])
async def test_telegram_registration_read_only_cached_and_private(make_client, monkeypatch, url, updates, recent, expected):
    calls = []
    settings = configured(telegram_bot_token="secret-token", telegram_webhook_secret="secret-header",
                          telegram_demo_user_ids="9123456", public_telegram_username="auto")
    async def fake(self, method, payload):
        calls.append(method)
        assert method in {"getMe", "getWebhookInfo"} and not payload
        data = ({"username": "testfixture_bot", "is_bot": True} if method == "getMe" else {
            "url": url if url is not None else settings.public_base_url + "/telegram/webhook",
            "pending_update_count": 7, "allowed_updates": updates, "last_error_message": "sensitive",
            "last_error_date": int(time.time()) - (10 if recent else 1000)})
        return "accepted", {"ok": True, "result": data}
    monkeypatch.setattr(telegram_api.TelegramAPI, "post", fake)
    c, _ = await make_client(settings)
    for path in ("/health", "/health/ready", "/health/voice", "/health/diagnostics"):
        assert "9123456" not in (await c.get(path)).text
    assert not calls
    responses = await asyncio.gather(*(c.get("/health/diagnostics", auth=("op", settings.dashboard_token))
                                       for _ in range(2)))
    assert calls == ["getMe", "getWebhookInfo"]
    for r in responses:
        result = r.json()["telegram_registration"]
        assert result["pending"] == 7 and result["state"] == expected and result["recent_error"] is recent
        assert result["identity_confirmed"] and not r.json()["channel_status"]["telegram"]["verified"]
        assert not any(s in r.text for s in ("secret-token", "secret-header", "sensitive", "hidden", "9123456"))


def test_role_health_is_independent_from_catalogue_and_moderation():
    now = [1000.]
    h = ProviderHealth(lambda: now[0])
    s = configured()
    h.observe("cerebras", "startup", 15)
    assert h.snapshot(s)["cerebras"]["inference_state"] == "not_checked"
    h.observe("cerebras", "flag", 240)
    h.observe("cerebras", "persona", 0, "rate_limit")
    h.observe("openai", "moderation", 27)
    assert h.snapshot(s)["openai"]["inference_state"] == "not_checked"
    h.observe("openai", "decisions", 0, "bad_output")
    assert h.snapshot(s)["openai"]["operations"]["decisions"]["structured_valid"] is False
    h.observe("openai", "moderation", 35)
    assert h.snapshot(s)["openai"]["decisions_state"] == "unavailable"
    data = h.snapshot(s)["cerebras"]
    assert data["operations"]["persona"]["error"] == "rate_limit" and data["inference_state"] == "degraded"
    assert data["models_listed"] and data["operations"]["flag"]["state"] == "healthy"
    h.observe("cerebras", "persona", 120)
    assert h.snapshot(s)["cerebras"]["inference_state"] == "healthy"
    now[0] += s.health_freshness_seconds
    assert h.snapshot(s)["cerebras"]["inference_state"] == "stale"
