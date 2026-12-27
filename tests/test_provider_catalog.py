"""Synthetic SDK transport for the read-only provider checks. No inference requests."""
import asyncio
from dataclasses import replace

import httpx
import pytest

from app.config import Settings
from app.providers import ProviderError, build_clients
from app.providers.cerebras import CerebrasClient
from app.providers.openai_client import OpenAIClient


@pytest.fixture
def settings():
    return Settings(app_mode="live", voice_enabled=True, openai_api_key="synthetic", cerebras_api_key="synthetic")


def _page(*names, **metadata):
    return httpx.Response(200, json={"object": "list", "data": [{"id": name} for name in names], **metadata})


async def test_catalog_uses_only_authenticated_metadata_requests(settings, monkeypatch):
    sent = []
    monkeypatch.setenv("OPENAI_BASE_URL", "https://unrelated.invalid")

    def respond(request):
        assert request.method == "GET" and request.url.path == "/v1/models" and not request.content
        assert request.headers["Authorization"] == "Bearer synthetic"
        sent.append(request.url.host)
        if request.url.host == "api.cerebras.ai":
            return _page(settings.persona_model, settings.flag_model)
        if not request.url.params:
            return _page(settings.decisions_model, last_id=settings.decisions_model, has_more=True)
        assert request.url.params["after"] == settings.decisions_model
        return _page(settings.live_model, has_more=False)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as transport:
        cb, oa = build_clients(settings, transport)
        assert await cb.self_test() == {"ok": True, "models": [settings.persona_model, settings.flag_model]}
        assert await oa.self_test() == {"ok": True, "models": [settings.decisions_model, settings.live_model]}
    assert sent == ["api.cerebras.ai", "api.openai.com", "api.openai.com"]


async def test_voice_is_conditional_and_account_model_ids_stay_private(settings):
    def respond(_):
        return _page(settings.decisions_model, "unrelated-private-model")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as transport:
        oa = OpenAIClient(replace(settings, voice_enabled=False), transport)
        assert (await oa.self_test())["models"] == [settings.decisions_model]
        oa = OpenAIClient(replace(settings, live_model="unlisted-private-model"), transport)
        with pytest.raises(ProviderError, match="LIVE_MODEL") as exc:
            await oa.self_test()
        assert "private" not in str(exc.value)


@pytest.mark.parametrize("client_type", [CerebrasClient, OpenAIClient])
async def test_absent_credentials_prevent_catalog_request(client_type, settings):
    def unexpected(_):
        pytest.fail("No model listing without credentials")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as transport:
        client = client_type(replace(settings, openai_api_key="", cerebras_api_key=" "), transport)
        with pytest.raises(ProviderError, match="API_KEY"):
            await client.available_models()


@pytest.mark.parametrize("status,kind", [
    (401, "unavailable"), (403, "unavailable"), (404, "unavailable"),
    (400, "bad_request"), (429, "rate_limit"), (503, "outage"),
])
@pytest.mark.parametrize("client_type", [CerebrasClient, OpenAIClient])
async def test_catalog_failure_is_redacted_and_can_recover(status, kind, client_type, settings):
    replies = [httpx.Response(status, json={"error": {"message": "synthetic private text"}}),
               _page("permitted")]

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: replies.pop(0))) as transport:
        client = client_type(settings, transport)
        with pytest.raises(ProviderError) as error:
            await client.available_models()
        assert error.value.kind == kind and f"HTTP {status}" in str(error.value)
        assert "synthetic" not in str(error.value)
        assert await client.available_models() == {"permitted"}


@pytest.mark.parametrize("body", [
    {}, {"data": [{"id": None}]}, {"data": ["private text"]}, {"data": [], "error": {"message": "private"}},
    {"data": [{"id": "private"}], "has_more": True}, {"data": [], "has_more": "false"},
])
async def test_malformed_catalog_never_claims_model_unavailable(body, settings):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))) as transport:
        with pytest.raises(ProviderError) as error:
            await OpenAIClient(settings, transport).self_test()
        assert error.value.kind == "bad_output" and "private" not in str(error.value)


async def test_catalog_cursor_loop_stops(settings):
    requests = []

    def repeated(request):
        requests.append(request)
        return _page("same", last_id="same", has_more=True)

    async with httpx.AsyncClient(transport=httpx.MockTransport(repeated)) as transport:
        with pytest.raises(ProviderError, match="bad_output"):
            await OpenAIClient(settings, transport).self_test()
    assert len(requests) == 2


async def test_catalog_deadline_is_total_and_cancellation_propagates(settings, monkeypatch):
    started = asyncio.Event()

    async def hang(_):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr("app.providers.catalog.CATALOG_TIMEOUT_S", 0.05)
    async with httpx.AsyncClient(transport=httpx.MockTransport(hang)) as transport:
        client = CerebrasClient(settings, transport)
        with pytest.raises(ProviderError, match="timeout"):
            await client.self_test()
        started.clear()
        task = asyncio.create_task(client.self_test())
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.parametrize("script", ["smoke_providers.py", "smoke_decisions.py"])
def test_legacy_probe_never_dispatches_or_writes_fixtures(script, tmp_path, monkeypatch):
    import runpy
    from pathlib import Path

    entrypoint = Path(__file__).resolve().parents[1] / "scripts" / script
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", [script, "--live"])
    monkeypatch.setattr(httpx.AsyncClient, "send", lambda *a, **kw: pytest.fail("Unexpected external request"))
    with pytest.raises(SystemExit, match="python scripts/check_environment.py --providers"):
        runpy.run_path(str(entrypoint), run_name="__main__")
    assert not list(tmp_path.iterdir())
