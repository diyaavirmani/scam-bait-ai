"""Usage accounting: one usage_records row per provider call (missing usage stays NULL), usage.updated events
without message text, cost estimates from verified prices only, summaries, GET /api/v1/usage, and bounded retries
(no retry storm). All HTTP is mocked; no paid API is called."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.events import Bus
from app.main import create_app
from app.providers import PRIORITY_LIVE, ProviderError
from app.providers.cerebras import MAX_429_ATTEMPTS, OUTAGE_BACKOFF_S, CerebrasClient
from app.providers.openai_client import OpenAIClient
from app.runtime import Runtime, set_runtime
from app.store import Store
from app.usage import COST_LABEL, PRICING_PATH, estimate_cost, usage_summary

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["ok"],
          "properties": {"ok": {"type": "boolean"}}}
CASE = "c_00000000000a"
USER_TEXT = "Pay to fraud.ring@okaxis or call +91 90000 00001"


def settings(**kw) -> Settings:
    base = dict(openai_api_key="sk-test", cerebras_api_key="csk-test", cerebras_rpm_oss=1000, cerebras_rpm_qwen=1000,
                persona_model="gpt-oss-120b", flag_model="qwen-3.8-27b", decisions_model="gpt-6-luna",
                app_mode="local_dev")
    base.update(kw)
    return Settings(**base)


@pytest.fixture
async def rt(tmp_path):
    store = Store(str(tmp_path / "u.db"))
    await store.init()
    await store._write("INSERT INTO cases (id, channel, external_id, created_at, updated_at) VALUES (?,?,?,?,?)",
                       (CASE, "telegram", "tg:1", "2026-12-01T00:00:00+00:00", "2026-12-01T00:00:00+00:00"))
    runtime = Runtime(settings=settings(), store=store, bus=Bus(store))
    set_runtime(runtime)
    yield runtime
    await store.close()


def completion(usage: dict | None = None, content: str = '{"ok": true}') -> dict:
    body = {"id": "c1", "object": "chat.completion", "created": 1, "model": "qwen-3.8-27b",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}]}
    if usage is not None:
        body["usage"] = usage
    return body


def cerebras(handler, **kw) -> CerebrasClient:
    client = CerebrasClient(settings(**kw), http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client._sleep = lambda s: asyncio.sleep(0)
    return client


async def call(client, **kw):
    args = dict(step="flag", model="qwen-3.8-27b", messages=[{"role": "user", "content": USER_TEXT}], schema=SCHEMA,
                schema_name="flag", priority=PRIORITY_LIVE, max_completion_tokens=50, reasoning_effort=None,
                case_id=CASE)
    args.update(kw)
    return await client.chat_json(**args)


async def rows(store) -> list[dict]:
    return await store._all("SELECT * FROM usage_records ORDER BY id")


async def usage_events(store) -> list[dict]:
    return [json.loads(r["data"]) for r in
            await store._all("SELECT data FROM events WHERE type='usage.updated' ORDER BY id")]


# ---------------------------------------------------------------- recording
async def test_cerebras_call_records_actual_usage_and_an_event(rt):
    seen = []

    def handler(req):
        seen.append(1)
        if len(seen) == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"message": "per minute"})
        usage = {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200,
                 "prompt_tokens_details": {"cached_tokens": 400}}
        return httpx.Response(200, json=completion(usage))

    await call(cerebras(handler))
    [row] = await rows(rt.store)
    assert (row["provider"], row["model"], row["operation"]) == ("cerebras", "qwen-3.8-27b", "flag")
    assert row["case_id"] == CASE
    assert (row["input_tokens"], row["output_tokens"], row["cached_tokens"]) == (1000, 200, 400)
    assert row["retries"] == 1 and row["measurement"] == "actual"
    assert row["duration_ms"] is not None and row["queue_ms"] is not None
    # qwen-3.8-27b verified at 0.99 in / 1.49 out, no verified cached price: cached tokens at the input rate
    assert row["estimated_cost_usd"] == pytest.approx((1000 * 0.99 + 200 * 1.49) / 1e6)
    assert row["pricing_source"].startswith("https://inference-docs.cerebras.ai/")
    [event] = await usage_events(rt.store)
    assert event["usage_id"] == row["id"] and event["cost_is_estimate"] is True and event["retries"] == 1
    flat = json.dumps(event)
    assert "okaxis" not in flat and "90000" not in flat and "content" not in flat


async def test_missing_usage_stays_null(rt):
    await call(cerebras(lambda r: httpx.Response(200, json=completion(usage=None))))
    [row] = await rows(rt.store)
    assert row["input_tokens"] is None and row["output_tokens"] is None and row["cached_tokens"] is None
    assert row["measurement"] == "unavailable" and row["estimated_cost_usd"] is None


async def test_failed_call_is_recorded_without_tokens(rt):
    with pytest.raises(ProviderError):
        await call(cerebras(lambda r: httpx.Response(503, json={"message": "down"})))
    [row] = await rows(rt.store)
    assert row["measurement"] == "unavailable" and row["input_tokens"] is None
    assert row["retries"] == len(OUTAGE_BACKOFF_S)


async def test_bad_output_still_counts_the_tokens_it_used(rt):
    with pytest.raises(ProviderError) as ei:
        await call(cerebras(lambda r: httpx.Response(200, json=completion(
            {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}, content="not json"))))
    assert ei.value.kind == "bad_output"
    [row] = await rows(rt.store)
    assert (row["input_tokens"], row["output_tokens"], row["measurement"]) == (10, 5, "actual")


async def test_openai_calls_record_usage(rt):
    def handler(req: httpx.Request):
        if req.url.path.endswith("/decisions"):
            return httpx.Response(200, json={"answers": [], "usage": {"input_tokens": 50, "output_tokens": 7}})
        if req.url.path.endswith("/moderations"):
            return httpx.Response(200, json={"id": "m", "model": "omni-moderation-latest", "results": [
                {"flagged": False, "categories": {"harassment": False}, "category_scores": {"harassment": 0.0}}]})
        return httpx.Response(200, json={
            "id": "r", "object": "response", "created_at": 1, "model": "gpt-6-luna", "status": "completed",
            "output": [{"type": "message", "id": "m1", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": '{"ok": true}', "annotations": []}]}],
            "usage": {"input_tokens": 300000, "output_tokens": 100, "total_tokens": 300100,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}},
            "parallel_tool_calls": False, "tool_choice": "auto", "tools": []})

    oc = OpenAIClient(settings(), http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await oc.decisions(input="x", questions=[], cache_key="k", case_id=CASE)
    await oc.moderate("x")
    await oc.responses_json(instructions="i", input="x", schema=SCHEMA, schema_name="r", case_id=CASE)
    dec, mod, rep = await rows(rt.store)
    assert (dec["operation"], dec["input_tokens"], dec["output_tokens"], dec["case_id"]) == ("decisions", 50, 7, CASE)
    assert dec["estimated_cost_usd"] is None  # the Decisions endpoint has no listed price
    assert mod["operation"] == "moderation" and mod["measurement"] == "unavailable" and mod["input_tokens"] is None
    assert mod["estimated_cost_usd"] == 0.0 and mod["case_id"] is None  # listed as Free
    assert rep["operation"] == "report_fallback" and rep["queue_ms"] is None and rep["retries"] == 0
    # above 272,000 input tokens the long-context gpt-6-luna rates apply
    assert rep["estimated_cost_usd"] == pytest.approx((300000 * 0.20 + 100 * 0.75) / 1e6)


async def test_openai_failure_is_recorded(rt):
    oc = OpenAIClient(settings(), http_client=httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(500, json={}))))
    with pytest.raises(ProviderError):
        await oc.decisions(input="x", questions=[], cache_key="k")
    [row] = await rows(rt.store)
    assert row["measurement"] == "unavailable" and row["output_tokens"] is None


# ---------------------------------------------------------------- pricing
def test_pricing_file_entries_are_complete_and_sourced():
    models = json.loads(Path(PRICING_PATH).read_text())["models"]
    assert models
    for key, entry in models.items():
        assert {"input_per_mtok", "output_per_mtok", "source_url", "effective_date", "verified"} <= set(entry), key
        if entry["verified"]:
            assert entry["source_url"].startswith("https://") and entry.get("retrieved_on"), key


def test_estimates_use_verified_entries_only():
    pricing = {"p/verified": {"input_per_mtok": 1.0, "output_per_mtok": 2.0, "verified": True, "source_url": "u"},
               "p/unverified": {"input_per_mtok": 1.0, "output_per_mtok": 2.0, "verified": False, "source_url": "u"},
               "p/null": {"input_per_mtok": None, "output_per_mtok": None, "verified": True, "source_url": "u"},
               "p/cached": {"input_per_mtok": 1.0, "output_per_mtok": 2.0, "cached_input_per_mtok": 0.1,
                            "verified": True, "source_url": "u"}}
    assert estimate_cost("p", "verified", "x", 1_000_000, 1_000_000, pricing=pricing) == (3.0, "u")
    assert estimate_cost("p", "unverified", "x", 1_000_000, 1_000_000, pricing=pricing) == (None, "")
    assert estimate_cost("p", "null", "x", 1_000_000, 1_000_000, pricing=pricing) == (None, "")
    assert estimate_cost("p", "missing", "x", 1_000_000, 1_000_000, pricing=pricing) == (None, "")
    assert estimate_cost("p", "verified", "x", None, 10, pricing=pricing) == (None, "")
    assert estimate_cost("p", "cached", "x", 1_000_000, 0, 500_000, pricing=pricing)[0] == pytest.approx(0.55)


# ---------------------------------------------------------------- summaries and API
async def _seed_usage(store):
    from app.usage import record_usage
    await record_usage(case_id=CASE, provider="cerebras", model="gpt-oss-120b", operation="persona",
                       input_tokens=100, output_tokens=10, duration_ms=5)
    await record_usage(case_id=CASE, provider="cerebras", model="gpt-oss-120b", operation="persona",
                       measurement="unavailable", retries=2)
    await record_usage(case_id=None, provider="openai", model="omni-moderation-latest", operation="moderation",
                       measurement="unavailable")


async def test_summary_keeps_missing_values_apart(rt):
    await _seed_usage(rt.store)
    s = await usage_summary(rt.store, case_id=CASE)
    [group] = s["groups"]
    assert group["requests"] == 2 and group["retries"] == 2 and group["measured"] == 1 and group["unavailable"] == 1
    assert group["input_tokens"] == 100 and group["input_tokens_missing"] == 1
    assert s["totals"]["estimated_cost_usd"] == pytest.approx((100 * 0.35 + 10 * 0.75) / 1e6)
    assert s["totals"]["estimated_cost_usd_missing"] == 1 and s["cost_label"] == COST_LABEL
    everything = await usage_summary(rt.store, since="2000-01-01T00:00:00+00:00")
    assert everything["totals"]["requests"] == 3
    assert (await usage_summary(rt.store, until="2000-01-01T00:00:00+00:00"))["totals"]["requests"] == 0
    assert (await usage_summary(rt.store, case_id="c_ffffffffffff"))["totals"]["input_tokens"] is None


async def test_usage_api_is_behind_the_dashboard_token(rt):
    await _seed_usage(rt.store)
    app = create_app(settings(dashboard_token="tok"), run_startup=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get(f"/api/v1/usage?case_id={CASE}")).status_code == 401
        auth = {"Authorization": "Bearer tok"}
        r = await c.get(f"/api/v1/usage?case_id={CASE}", headers=auth)
        assert r.status_code == 200 and r.json()["totals"]["requests"] == 2 and "estimate" in r.json()["cost_label"]
        r = await c.get("/api/v1/usage?since=2000-01-01T05:30:00%2B05:30", headers=auth)
        assert r.status_code == 200 and r.json()["since"] == "2000-01-01T00:00:00+00:00"
        assert (await c.get("/api/v1/usage?case_id=../etc", headers=auth)).status_code == 404
        assert (await c.get("/api/v1/usage?since=yesterday", headers=auth)).status_code == 422


# ---------------------------------------------------------------- bounded retries
async def test_sdk_retries_are_off():
    c = CerebrasClient(settings())
    o = OpenAIClient(settings())
    assert c.client.max_retries == 0 and o.client.max_retries == 0


async def test_no_retry_storm_on_mixed_failures(rt):
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) % 2:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"message": "per minute"})
        return httpx.Response(503, json={"message": "down"})

    with pytest.raises(ProviderError):
        await call(cerebras(handler))
    assert len(calls) <= MAX_429_ATTEMPTS + len(OUTAGE_BACKOFF_S)
    [row] = await rows(rt.store)
    assert row["retries"] == len(calls) - 1


async def test_retries_go_through_the_rate_limiter(rt):
    """20 concurrent calls against a provider that always fails: each makes at most 3 requests, and every request
    (first try or retry) took a limiter slot, so retries can never exceed the configured RPM."""
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503, json={"message": "down"})

    client = cerebras(handler)
    results = await asyncio.gather(*(call(client) for _ in range(20)), return_exceptions=True)
    assert all(isinstance(r, ProviderError) and r.kind == "outage" for r in results)
    assert len(calls) == 20 * (1 + len(OUTAGE_BACKOFF_S))
    assert client.limiter("qwen-3.8-27b").status()["rpm_used"] == len(calls)
    assert len(await rows(rt.store)) == 20


async def test_openai_never_retries(rt):
    calls = []
    oc = OpenAIClient(settings(), http_client=httpx.AsyncClient(transport=httpx.MockTransport(
        lambda r: calls.append(1) or httpx.Response(503, json={}))))
    for fn in (lambda: oc.decisions(input="x", questions=[], cache_key="k"), lambda: oc.moderate("x"),
               lambda: oc.responses_json(instructions="i", input="x", schema=SCHEMA, schema_name="r")):
        with pytest.raises(ProviderError):
            await fn()
    assert len(calls) == 3
