"""The paired probe is exercised entirely with synthetic input and offline transports."""
import json
from collections import Counter

import httpx
import pytest

from app.config import Settings
from app.models import Verdict
from evals import paired_probe as probe
from evals.live import CI_ENV_VARS, BudgetExceeded, LiveRefused
from test_a1_providers import completion


def test_plan_and_refusal_never_construct_transports(monkeypatch, capsys):
    def deny(**kwargs):
        pytest.fail("constructed a live transport")

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", deny)
    probe.main([])
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "dry_run"
    assert result["plan"]["scenarios"] == 5 and result["plan"]["sender_turns"] == 13
    assert result["plan"]["estimated_usd_ceiling"] == 2.20
    assert result["plan"]["distribution"] == {"cerebras.flag": 5, "openai.decisions": 5}
    monkeypatch.setenv("CI", "1")
    with pytest.raises(SystemExit):
        probe.main(["--live", "--max-requests", "10", "--max-usd", "1"])
    assert "never runs in CI" in capsys.readouterr().err


def test_entire_probe_must_fit_budget_before_dispatch(monkeypatch):
    for key in CI_ENV_VARS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("CEREBRAS_API_KEY", "fixture")
    monkeypatch.setenv("DEMO_MODE", "0")
    settings = Settings(app_mode="local_dev")
    with pytest.raises(LiveRefused):
        probe.reserve(5, Settings(app_mode="synthetic_demo"), 10, 1)
    with pytest.raises(LiveRefused):
        probe.reserve(5, settings, 10, float("nan"))
    with pytest.raises(BudgetExceeded):
        probe.reserve(5, settings, 9, 1)
    with pytest.raises(BudgetExceeded):
        probe.reserve(5, settings, 10, .05)
    with pytest.raises(BudgetExceeded):
        probe.reserve(5, settings, 10, 2.19)
    assert probe.reserve(5, settings, 10, 2.20).requests == 10


async def test_pair_once_with_real_parsers_no_retries_and_only_aggregates():
    seen = Counter()

    def respond(request):
        name = request.url.host
        seen[name] += 1
        i = seen[name]
        assert b"8159" not in request.content
        if name == "api.cerebras.ai":
            if i == 2:
                raise httpx.ReadTimeout("fixture")
            if i == 3:
                return httpx.Response(429, json={"error": {"message": "fixture"}})
            return httpx.Response(200, json=completion(
                {"is_scam": False, "p_scam": .1, "risk": "low", "scam_type": "not_a_scam"}))
        assert name == "api.openai.com"
        if i == 2:
            return httpx.Response(200, json={"answers": [{"type": "refusal", "name": "is_scam"}]})
        return httpx.Response(200, json={"answers": [{"type": "predicate", "name": "is_scam", "probability": .9}],
                                         "usage": {"input_tokens": 110, "output_tokens": 20}})

    meter = probe.Meter(httpx.MockTransport(respond), dict.fromkeys(probe.STEPS, 5))
    settings = Settings(cerebras_api_key="fixture", openai_api_key="fixture", cerebras_rpm_qwen=5)
    report = await probe.compare(list(probe.samples()), settings, meter)
    assert seen == {"api.cerebras.ai": 5, "api.openai.com": 5}
    cb, oa = report["providers"]["cerebras"], report["providers"]["openai"]
    assert cb["valid"] == 3 and cb["http_timeouts"] == 1
    assert cb["reported_tokens"]["input_tokens"] == {"sum": 360, "responses": 3}
    assert oa["valid"] == 4 and oa["invalid"] == oa["refusal_responses"] == 1
    assert oa["estimated_usd"] is None and oa["reported_tokens"]["output_tokens"]["sum"] == 80
    assert "fixture" not in json.dumps(report) and "8159" not in json.dumps(report)
    assert set(report["strategies"]) == {"openai", "cerebras", "phase3", "candidate"}
    for values in report["strategies"].values():
        assert values["binary"]["n"] == 4
        assert sum(values["assistance_verdicts_before_routing"].values()) == 1


def test_cached_second_opinion_does_not_change_low_risk_routing():
    low = Verdict(source="cerebras", p_scam=.04, risk="low")
    high = Verdict(source="decisions", p_scam=.95)
    result, second = probe.strategies([{"role": "scammer", "text": "Good evening."}], low, high)
    assert not second
    assert result == {"cerebras": "not_scam", "openai": "scam", "phase3": "not_scam", "candidate": "not_scam"}
    conflict, second = probe.strategies([{"role": "scammer", "text": "Please pay the bank fee."}], low, high)
    assert second and conflict["phase3"] == conflict["candidate"] == "unknown"


async def test_transport_rejects_extra_attempts_before_they_leave_the_client():
    sent = []

    def respond(request):
        sent.append(request.url.host)
        return httpx.Response(503, json={})

    body = dict(model="gpt-6-luna", input="Synthetic message", questions=probe.decisions.QUESTIONS,
                prompt_cache_key=probe.decisions.CACHE_KEY)
    meter = probe.Meter(httpx.MockTransport(respond), dict.fromkeys(probe.STEPS, 1))
    async with httpx.AsyncClient(transport=meter) as client:
        await client.post("https://api.openai.com/v1/decisions", json=body)
        with pytest.raises(BudgetExceeded):
            await client.post("https://api.openai.com/v1/decisions", json=body)
    assert sent == ["api.openai.com"]
