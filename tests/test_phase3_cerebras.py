"""Run the Cerebras protocol through the installed SDK and an offline transport."""
import asyncio
import json
import time
from email.utils import formatdate

import httpx
import pytest

from app.detection.flag import FLAG_SCHEMA, cerebras_flag
from app.providers import ProviderError
from app.providers.cerebras import CerebrasClient
from app.runtime import Runtime, set_runtime
from test_a1_providers import FakeBus, FakeStore, call, cerebras_with, completion, settings

FLAG = {"is_scam": False, "p_scam": .04, "scam_type": "not_a_scam", "risk": "none"}


@pytest.mark.parametrize("patch", [
    {"p_scam": "0.6"}, {"p_scam": True}, {"p_scam": None}, {"p_scam": float("nan")},
    {"p_scam": float("inf")}, {"p_scam": 1.2}, {"p_scam": -.1}, {"is_scam": "false"},
    {"scam_type": "invalid"}, {"risk": []}, {"explanation": "extraneous"},
])
async def test_wrong_flag_shape_is_unavailable(patch):
    client = cerebras_with(lambda _: httpx.Response(200, json=completion({**FLAG, **patch})))
    runtime = Runtime(settings=settings(), store=FakeStore(), bus=FakeBus(), cerebras=client)
    set_runtime(runtime)
    result = await cerebras_flag([{"role": "scammer", "text": "Good morning"}], "case_1")
    assert not result.available and result.p_scam is None and result.is_scam is None
    assert result.error == "bad_output"
    assert runtime.health.snapshot(runtime.settings)["cerebras"]["state"] == "unavailable"


@pytest.mark.parametrize("reason", ["length", "content_filter", "tool_calls", None])
async def test_partial_or_interrupted_json_never_decides(reason):
    response = completion(FLAG)
    response["choices"][0]["finish_reason"] = reason
    with pytest.raises(ProviderError) as exc:
        await call(cerebras_with(lambda _: httpx.Response(200, json=response)), schema=FLAG_SCHEMA)
    assert exc.value.kind == "bad_output"


async def test_role_aware_compact_flag_context():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json=completion(FLAG))

    set_runtime(Runtime(settings=settings(), store=FakeStore(), bus=FakeBus(), cerebras=cerebras_with(handler)))
    turns = [{"role": "scammer", "text": "It said 'Pay now'."}, {"role": "persona", "text": "When?"},
             {"role": "scammer", "text": "Just got that message, is it genuine?"}]
    verdict = await cerebras_flag(turns, "case_2")
    assert verdict.available and verdict.p_scam == .04
    system, data = seen[0]["messages"]
    assert "quoted" in system["content"] and "assistance" in system["content"]
    assert json.loads(data["content"].split("\n", 1)[1])["conversation"] == turns


@pytest.mark.parametrize("delay", ["120", "http_date"])
async def test_long_retry_after_is_deferred_without_an_early_retry(delay):
    requests = []
    if delay == "http_date":
        delay = formatdate(time.time() + 120, usegmt=True)

    def handler(req):
        requests.append(req)
        return httpx.Response(429, headers={"Retry-After": delay}, json={"message": "limit"})

    client = cerebras_with(handler)
    with pytest.raises(ProviderError) as exc:
        await call(client)
    assert exc.value.kind == "rate_limit" and len(requests) == 1


@pytest.mark.parametrize("status", [429, 503])
async def test_bounded_evaluation_uses_one_http_attempt(status):
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(status, headers={"Retry-After": "0"}, json={"message": "busy"})

    transport = httpx.MockTransport(handler)
    client = CerebrasClient(settings(), http_client=httpx.AsyncClient(transport=transport), retry=False)
    with pytest.raises(ProviderError):
        await call(client)
    assert len(requests) == 1


async def test_queue_exhaustion_falls_back_instead_of_waiting_for_next_minute():
    requests = []
    client = cerebras_with(lambda r: requests.append(r) or httpx.Response(200, json=completion(FLAG)))
    model = client.settings.flag_model
    for _ in range(client.limiter(model).rpm):
        await client.limiter(model).acquire(0)
    with pytest.raises(ProviderError) as exc:
        await asyncio.wait_for(call(client, schema=FLAG_SCHEMA), 0.5)
    assert exc.value.kind == "rate_limit"
    assert not requests and client.limiter(model).status()["waiting"] == 0


async def test_cancel_during_backoff_does_not_count_an_unsent_retry(monkeypatch):
    requests, rows = [], []
    paused = asyncio.Event()

    async def hold(_):
        paused.set()
        await asyncio.Event().wait()

    async def record(**kw):
        rows.append(kw)

    monkeypatch.setattr("app.usage.record_usage", record)
    client = cerebras_with(lambda req: requests.append(req) or httpx.Response(503, json={}))
    client._sleep = hold
    pending = asyncio.create_task(call(client))
    await asyncio.wait_for(paused.wait(), 2)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert len(requests) == 1 and len(rows) == 1
    assert rows[0]["retries"] == 0 and rows[0]["measurement"] == "unavailable"


async def test_retry_after_on_temporary_outage_and_non_retryable_configuration_error():
    requests, sleeps = [], []

    def handler(req):
        requests.append(req)
        status = 503 if len(requests) == 1 else 400
        return httpx.Response(status, headers={"Retry-After": "4"}, json={"message": "private response"})

    async def capture(seconds):
        sleeps.append(seconds)

    client = cerebras_with(handler)
    client._sleep = capture
    with pytest.raises(ProviderError) as exc:
        await call(client)
    assert exc.value.kind == "bad_request" and "private response" not in str(exc.value)
    assert sleeps == [4] and len(requests) == 2


@pytest.mark.parametrize("message", ["Requests per minute exceeded", "Tokens per day exceeded"])
async def test_retry_after_is_shared_across_same_model_calls(message):
    requests = []

    def handler(req):
        requests.append(req)
        if len(requests) == 1:
            return httpx.Response(429, headers={"Retry-After": "120"}, json={"message": message})
        return httpx.Response(200, json=completion({"is_scam": False, "p_scam": .04}))

    client = cerebras_with(handler)
    with pytest.raises(ProviderError):
        await call(client)
    with pytest.raises(ProviderError) as exc:
        await call(client, step="report", case_id="another_case")
    assert exc.value.kind == "rate_limit"
    assert len(requests) == 1
    # A separately configured model can still admit its own request.
    data, _ = await call(client, model=client.settings.persona_model)
    assert data["is_scam"] is False
    assert len(requests) == 2


async def test_deferred_limiter_respects_priority_and_recovers():
    from app.providers.limiter import RateLimiter
    lim = RateLimiter("m", rpm=2, window_s=.01)
    lim.defer(.2)
    order = []

    async def take(priority):
        await lim.acquire(priority)
        order.append(priority)

    low = asyncio.create_task(take(3))
    high = asyncio.create_task(take(0))
    await asyncio.sleep(.005)
    assert not order
    await asyncio.wait_for(asyncio.gather(low, high), 1)
    assert order == [0, 3]
