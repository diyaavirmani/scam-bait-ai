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
        for path in ["/icon.svg", "/jakarta.woff2", "/preview.png"]:
            assert (await c.get(path)).status_code == 200
        r = await c.get("/not-a-page", headers={"Accept": "text/html"})
        assert r.status_code == 404 and "Page not found" in r.text and "noindex" in r.text
        sitemap = ElementTree.fromstring((await c.get("/sitemap.xml")).content)
        assert {n.text for n in sitemap.findall(".//{*}loc")} == ({origin + p for p in PUBLIC_PAGES} if origin else set())
        assert "Disallow: /" in (await c.get("/robots.txt")).text
