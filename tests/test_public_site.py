"""The public site is static. The agent and case APIs retain their own access rules."""
from xml.etree import ElementTree

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.web.pages import PUBLIC_PAGES


@pytest.mark.parametrize("origin", ["", "https://demo.invalid"])
async def test_site_metadata_and_access(origin):
    app = create_app(Settings(public_base_url=origin, dashboard_token="private-test"), run_startup=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://untrusted.invalid") as c:
        for path, (title, description) in PUBLIC_PAGES.items():
            response = await c.get(path + "?message=secret")
            assert response.status_code == 200
            assert f"<title>{title}</title>" in response.text
            assert "untrusted.invalid" not in response.text and "secret" not in response.text
            assert description in response.text and 'property="og:image"' in response.text
            assert ('rel="canonical"' in response.text) == bool(origin)
            if origin:
                assert origin + path in response.text
        for path in ["/dashboard", "/overview", "/cases", "/api/v1/dashboard", "/health/diagnostics"]:
            assert (await c.get(path, headers={"Accept": "text/html"})).status_code == 401
        denied = await c.get("/dashboard", headers={"Accept": "text/html"})
        assert "Operator access required" in denied.text and "noindex" in denied.text
        assert "no-store" in denied.headers["Cache-Control"] and "Basic" in denied.headers["WWW-Authenticate"]
        for path in ["/touch.png", "/icon.png", "/icon.svg", "/jakarta.woff2", "/preview.png"]:
            assert (await c.get(path)).status_code == 200
        r = await c.get("/not-a-page", headers={"Accept": "text/html"})
        assert r.status_code == 404 and "Page not found" in r.text and "noindex" in r.text
        sitemap = ElementTree.fromstring((await c.get("/sitemap.xml")).content)
        assert {n.text for n in sitemap.findall(".//{*}loc")} == ({origin + p for p in PUBLIC_PAGES} if origin else set())
        assert "Disallow: /" in (await c.get("/robots.txt")).text


async def test_public_destinations_require_specific_publish_choices_and_private_settings_stay_private():
    from dataclasses import replace
    from app.web.pages import destinations

    private = Settings(dashboard_token="private-test", app_mode="live", voice_enabled=True,
                       twilio_sms_enabled=True, twilio_account_sid="AC" + "2" * 32,
                       twilio_auth_token="private-auth", twilio_phone_number="+12025550101",
                       twilio_sms_number="+12025550102", telegram_bot_token="private-bot",
                       telegram_webhook_secret="private-secret", public_base_url="https://backend.invalid",
                       public_site_url="https://front.invalid")
    assert destinations(private) == {}
    live = replace(private, publish_voice=True, publish_sms=True, public_telegram_username="fictional_test_bot")
    assert destinations(live) == dict(voice=live.twilio_phone_number, sms=live.twilio_sms_number,
                                      telegram=live.public_telegram_username)
    assert destinations(replace(live, app_mode="synthetic_demo")) == {}
    assert destinations(replace(live, app_mode="local_dev")) == {}
    assert destinations(replace(live, twilio_auth_token="", telegram_webhook_secret="")) == {}
    assert destinations(replace(live, twilio_sms_number="", voice_enabled=False,
                                public_telegram_username="bad/namebot")) == {}
    assert destinations(replace(live, public_base_url="http://invalid")) == {}
    assert list(destinations(replace(live, publish_sms=False, public_telegram_username=""))) == ["voice"]
    app = create_app(live, run_startup=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://backend.invalid") as c:
        html = (await c.get("/")).text
        assert "private-" not in html and live.twilio_account_sid not in html and "backend.invalid" not in html
        assert 'data-voice="+12025550101"' in html and 'data-sms="+12025550102"' in html
        assert 'data-telegram="fictional_test_bot"' in html
        assert 'content="https://front.invalid/preview.png"' in html
        assert "playground" not in html.lower()
        for path in ("/playground", "/api/v1/playground/session"):
            assert (await c.get(path)).status_code == 401
        assert "playground" not in (await c.get("/sitemap.xml")).text
