"""Exercise strict output handling with local fixtures through the SDK."""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app.config import Settings
from app.detection.decisions import decisions_verdict
from app.providers import ProviderError, build_clients
from app.providers.cerebras import parse_metrics
from app.report import REPORT_SCHEMA
from app.runtime import Runtime


@pytest.fixture
async def runtime(monkeypatch):
    sent, replies = [], []

    async def respond(request):
        sent.append(request)
        response = replies.pop(0)
        if response is None:
            await asyncio.Event().wait()
        return response

    settings = Settings(openai_api_key="synthetic", cerebras_api_key="synthetic")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as transport:
        cb, oa = build_clients(settings, transport)
        rt = Runtime(settings, None, None, cb, oa)
        monkeypatch.setattr("app.runtime._runtime", rt)
        yield rt, sent, replies


def response(text):
    return httpx.Response(200, json={"status": "completed", "output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "role": "assistant", "status": "completed",
         "content": [{"type": "output_text", "text": text}]},
    ]})


REPORT = {"summary": "Requested an advance fee", "scam_type": "unknown", "modus_operandi": "unverified",
          "key_points": ["fee"], "suspect_identifiers": [], "risk": "high", "recommended_action": "Review"}


async def fallback(client):
    return await client.responses_json(instructions="fixture", input="fixture",
                                       schema=REPORT_SCHEMA, schema_name="case_report")


@pytest.mark.parametrize("bad", [
    {"summary": "Missing fields"}, dict(REPORT, risk="impossible"), dict(REPORT, hidden=True),
    dict(REPORT, key_points=[True]), dict(REPORT, suspect_identifiers=[{"kind": "phone"}]),
])
async def test_responses_fallback_enforces_schema_before_reporting_success(runtime, bad):
    rt, sent, replies = runtime
    replies.extend([response(json.dumps(bad)), response(json.dumps(REPORT))])
    with pytest.raises(ProviderError, match="bad_output"):
        await fallback(rt.openai)
    state = rt.health.snapshot(rt.settings)["openai"]
    assert not state["fallback_used"] and state["last_failure_category"] == "bad_output"
    assert await fallback(rt.openai) == REPORT
    state = rt.health.snapshot(rt.settings)["openai"]
    assert state["fallback_used"] and state["decisions_state"] == "not_checked"
    assert len(sent) == 2
    assert str(sent[-1].url) == "https://api.openai.com/v1/responses"
    body = json.loads(sent[-1].content)
    assert body["model"] == rt.settings.decisions_model and body["store"] is False
    assert body["max_output_tokens"] == 4096
    assert body["text"]["format"] == {"type": "json_schema", "strict": True, "name": "case_report",
                                      "schema": REPORT_SCHEMA}


@pytest.mark.parametrize("field", ['"probability":0,"probability":1', '"probability":NaN'])
async def test_ambiguous_wire_answer_cannot_decide(runtime, field):
    rt, _, replies = runtime
    raw = '{"answers":[{"type":"predicate","name":"is_scam",' + field + '}]}'
    replies.append(httpx.Response(200, content=raw))
    verdict = await decisions_verdict([], "case")
    assert not verdict.available and verdict.error == "bad_output"
    assert rt.health.snapshot(rt.settings)["openai"]["decisions_state"] == "unavailable"


@pytest.mark.parametrize("operation", ["DECISIONS", "MODERATION", "REPORT"])
async def test_wall_clock_deadline_covers_transport(runtime, operation, monkeypatch):
    rt, sent, replies = runtime
    monkeypatch.setattr(f"app.providers.openai_client.{operation}_TIMEOUT_S", 0.05)
    replies.append(None)
    with pytest.raises(ProviderError):
        if operation == "REPORT":
            await fallback(rt.openai)
        elif operation == "MODERATION":
            await rt.openai.moderate("fixture")
        else:
            await rt.openai.decisions(input="fixture", questions=[], cache_key="fixture")
    assert len(sent) == 1 and rt.health.snapshot(rt.settings)["openai"]["last_failure_category"] == "timeout"


def test_bad_usage_does_not_break_or_invent_cerebras_metrics():
    resp = SimpleNamespace(usage={"prompt_tokens": 5, "completion_tokens": "unexpected",
                                  "prompt_tokens_details": {"cached_tokens": -1}},
                           time_info={"completion_time": 0.1})
    metrics = parse_metrics(resp, step="flag", model="fixture", ms=4, queued_ms=0, retries=0)
    assert metrics.prompt_tokens == 5
    assert metrics.completion_tokens is metrics.cached_tokens is metrics.tokens_per_s is None
