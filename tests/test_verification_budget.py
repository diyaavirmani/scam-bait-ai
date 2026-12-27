"""No network. Drive the provider SDKs through their shared HTTP reservation."""
import asyncio
import json
from collections import Counter

import httpx
import pytest

from app import runtime
from app.detection import decisions
from evals import live, run, verification
from test_a1_providers import completion


@pytest.fixture
def permission(monkeypatch):
    for k in live.CI_ENV_VARS:
        monkeypatch.delenv(k, raising=False)
    for k in live.REQUIRED_KEYS:
        monkeypatch.setenv(k, "synthetic-only")
    for k, v in dict(APP_MODE="local_dev", OFFLINE_DEMO="0", DEMO_MODE="0", CEREBRAS_RPM_QWEN="20",
                     FLAG_MODEL="qwen-3.8-27b", DECISIONS_MODEL="gpt-6-luna", PERSONA_MODEL="gpt-oss-120b").items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(runtime, "_runtime", None)
    # Simulate a fresh CLI process without touching existing application tasks.
    monkeypatch.setattr(verification.orchestrator.state, "_states", {})
    monkeypatch.setattr(verification.orchestrator, "_states", verification.orchestrator.state._states)
    monkeypatch.setattr(verification.orchestrator.state, "_tasks", set())
    monkeypatch.setattr(verification.orchestrator, "_tasks", verification.orchestrator.state._tasks)


def test_verification_dry_run_needs_no_transport(capsys, monkeypatch):
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kwargs: pytest.fail("live HTTP"))
    assert run.main(["--suite", "verification"]) == 0
    plan = json.loads(capsys.readouterr().out)["plan"]
    assert plan["maximum_requests"] == 25 and plan["usd_ceiling"] == 5.33
    assert plan["by_step"] == {"cerebras.flag": 12, "openai.decisions": 12, "cerebras.report": 1}


async def test_complete_preflight_and_model_allowlist_precede_transport(permission, monkeypatch):
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kwargs: pytest.fail("live HTTP"))
    for requests, usd in [(24, 5.33), (25, 5.32)]:
        with pytest.raises(live.BudgetExceeded):
            await verification.verify(requests, usd)
    for requests, usd in [(None, 10), (25, float("nan")), (25, float("inf")), (True, 5), (25, None)]:
        with pytest.raises(live.LiveRefused):
            await verification.verify(requests, usd)
    for k, v in {"DEMO_MODE": "1", "OFFLINE_DEMO": "true", "APP_MODE": "synthetic_demo",
                 "GITHUB_ACTIONS": "yes", "FLAG_MODEL": "other", "DECISIONS_MODEL": "other",
                 "PERSONA_MODEL": "other", "CEREBRAS_API_KEY": "", "OPENAI_API_KEY": ""}.items():
        with monkeypatch.context() as m:
            m.setenv(k, v)
            with pytest.raises(live.LiveRefused):
                await verification.verify(25, 6)


def test_model_cost_envelopes():
    for step, limit in live.USD_CEILING_PER_REQUEST.items():
        tokens = dict(input_tokens=1050000 if step == "openai.decisions" else 131072,
                      output_tokens=live.OUTPUT_CAPS.get(step, 128000))
        assert 0 < live._estimate(step, tokens) <= limit
        assert live._estimate(step, dict(tokens, input_tokens=None)) is None
    with pytest.raises(live.BudgetExceeded):
        live.Budget(10, 10).charge("openai.responses")


def decision_body():
    return dict(model="gpt-6-luna", input="Synthetic message", questions=decisions.QUESTIONS,
                prompt_cache_key=decisions.CACHE_KEY)


async def test_wrong_endpoint_tier_body_and_limits_never_leave_meter():
    payload = decision_body()
    chat = dict(model="qwen-3.8-27b", max_completion_tokens=150, reasoning_effort="none",
                messages=[{"role": role, "content": "Synthetic"} for role in ("system", "user")],
                response_format={"type": "json_schema", "json_schema": {
                    "name": "scam_flag", "strict": True, "schema": verification.flag.FLAG_SCHEMA}})
    target = "https://api.cerebras.ai/v1/chat/completions"
    assert live._operation(httpx.Request("POST", target, json=chat)) == "cerebras.flag"
    for url, data in [
        ("https://api.openai.com/v1/responses", payload), ("https://api.openai.com/v1/decisions?x=1", payload),
        ("https://api.openai.com/v1/decisions", dict(payload, service_tier="priority")),
        ("https://api.openai.com/v1/decisions", dict(payload, input="Z"*live.MAX_BODY)),
        ("https://api.openai.com/v1/decisions", dict(payload, model="unknown")),
        (target, dict(chat, max_completion_tokens=151)), (target, dict(chat, model="gpt-oss-120b")),
        (target, dict(chat, response_format={"type": "json_object"})),
        ("https://api.cerebras.ai/v1/models", payload),
    ]:
        meter = live.Meter(httpx.MockTransport(lambda req: pytest.fail("sent")), dict.fromkeys(live.STEPS, 1))
        async with httpx.AsyncClient(transport=meter) as client:
            with pytest.raises(live.BudgetExceeded):
                await client.post(url, json=data)
        assert not meter.calls


async def test_inflight_and_failed_attempt_consume_the_slot_once():
    started, finish = asyncio.Event(), asyncio.Event()

    async def pending(request):
        started.set()
        await finish.wait()
        raise httpx.ReadTimeout("fixture")

    meter = live.Meter(httpx.MockTransport(pending), {"openai.decisions": 1})
    async with httpx.AsyncClient(transport=meter) as client:
        async def send():
            return await client.post("https://api.openai.com/v1/decisions", json=decision_body())

        task = asyncio.create_task(send())
        await asyncio.wait_for(started.wait(), timeout=1)
        with pytest.raises(live.BudgetExceeded):
            await send()
        finish.set()
        with pytest.raises(httpx.ReadTimeout):
            await task
        with pytest.raises(live.BudgetExceeded):
            await send()
    assert meter.calls == meter.timeouts == {"openai.decisions": 1}


def reply(request):
    data = json.loads(request.content)
    if data["model"] == "gpt-6-luna":
        answers = [{"type": q["type"], "name": q["name"], **(
            {"choice": "other"} if q["type"] == "choice" else
            {"score": 2} if q["type"] == "score" else
            {"probability": .93 if q["name"] == "is_scam" else .02})} for q in decisions.QUESTIONS]
        return httpx.Response(200, json={"answers": answers, "usage": {"input_tokens": 300}})
    if data["model"] == "gpt-oss-120b":
        body = completion(dict(summary="Only for the mock.", risk="medium", scam_type="other", key_points=[],
                               modus_operandi="", suspect_identifiers=[], recommended_action="Review"))
        body["model"] = "gpt-oss-120b"
    else:
        suspicious = "prize" in data["messages"][1]["content"]
        body = completion(dict(is_scam=suspicious, p_scam=.91 if suspicious else .04,
                               scam_type="other", risk="high" if suspicious else "low"))
    return httpx.Response(200, json=body)


async def test_matrix_commits_and_isolates_each_case_and_counts_actual_attempts(permission, monkeypatch):
    sent = Counter()

    def respond(request):
        data = json.loads(request.content)
        sent[data["model"]] += 1
        assert b"expected_intent" not in request.content and b"synthetic-only" not in request.content
        return reply(request)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: httpx.MockTransport(respond))
    result = await verification.verify(25, 5.33)
    assert result["complete"], result
    assert len(result["turns"]) == 11 and result["reserved_usd"] == 5.33
    assert result["actual_requests"] == sent.total() < 25
    assert 0 < sent["gpt-6-luna"] < sent["qwen-3.8-27b"] <= 12
    assert sent["gpt-oss-120b"] == 1
    assert result["report"]["generated_by"] == "cerebras" and result["report"]["current"]
    assert result["independent"] == {"openai": .93, "cerebras": .91}
    assert result["operations"]["openai.decisions"]["estimated_usd"] > 0
    assert result["turns"][0]["fraud"] in ("suspected", "confirmed")
    assert result["turns"][3]["assistance"] and result["turns"][3]["mode"] == "guidance"
    assert not result["turns"][3]["http_requests"] and not result["external_delivery"]
    # The final sentence explicitly denies having sent anything.
    assert result["turns"][-1]["financial_roles"] == ["negated"]
    assert result["turns"][-2]["financial_roles"] == ["reported_paid"]
    assert result["turns"][0]["estimates"]["p_decisions"] == .93
    assert runtime._runtime is None
    assert "synthetic-only" not in json.dumps(result) and "Only for the mock" not in json.dumps(result)


@pytest.mark.parametrize("status", [200, 403, 429, 503])
async def test_malformed_or_unavailable_provider_stops_before_matrix(permission, monkeypatch, status):
    calls = []

    def respond(request):
        calls.append(request.url.host)
        if request.url.host == "api.openai.com":
            return httpx.Response(status, json={"answers": [], "error": "private provider detail"})
        return reply(request)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: httpx.MockTransport(respond))
    result = await verification.verify(25, 5.33)
    assert not result["complete"] and not result["turns"]
    assert result["actual_requests"] == len(calls) <= 2 and calls.count("api.openai.com") == 1
    assert result["operations"]["openai.decisions"]["invalid"] == int(status == 200)
    assert "private provider detail" not in json.dumps(result)


async def test_report_outage_stops_matrix_with_local_report_only(permission, monkeypatch):
    def respond(request):
        if json.loads(request.content)["model"] == "gpt-oss-120b":
            return httpx.Response(503, json={})
        return reply(request)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: httpx.MockTransport(respond))
    result = await verification.verify(25, 5.33)
    assert not result["complete"] and len(result["turns"]) == 1
    assert result["report"]["generated_by"] == "deterministic" and result["report"]["current"]
    assert result["report"]["facts_equal"] and not result["stopped"]
    assert result["errors"] == {"report.outage": 1}
    assert result["operations"]["cerebras.report"]["http_requests"] == 1


def test_persona_dry_run_does_not_require_config_or_transport(monkeypatch, capsys):
    from evals import provider_probe

    monkeypatch.setattr("sys.argv", ["provider_probe", "--include-persona"])
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: pytest.fail("unexpected transport"))
    provider_probe.main()
    assert "No calls made" in capsys.readouterr().out


async def test_persona_requires_complete_reservation_and_existing_live_guards(permission, monkeypatch):
    from evals import provider_probe

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: pytest.fail("unexpected transport"))
    for count, usd in [(2, .49), (3, .48)]:
        with pytest.raises(live.BudgetExceeded):
            await provider_probe.probe(count, usd, include_persona=True)
    for count, usd in [(3, None), (None, .49), (3, float("inf"))]:
        with pytest.raises(live.LiveRefused):
            await provider_probe.probe(count, usd, include_persona=True)
    for name, value in {"CI": "1", "DEMO_MODE": "1", "OFFLINE_DEMO": "true", "APP_MODE": "synthetic_demo",
                        "PERSONA_MODEL": "other", "OPENAI_API_KEY": "", "CEREBRAS_API_KEY": ""}.items():
        with monkeypatch.context() as m:
            m.setenv(name, value)
            with pytest.raises(live.LiveRefused):
                await provider_probe.probe(3, .49, include_persona=True)
    with pytest.raises(live.LiveRefused):
        await verification.verify(26, 6, include_persona=True)


@pytest.mark.parametrize("mode", ["pair", "ok", "empty", "wrong_shape", "429", "outage", "overrun", "detector_failed"])
async def test_isolated_persona_probe_uses_exactly_one_extra_slot(permission, monkeypatch, mode):
    from evals import provider_probe
    from app.persona import conversation

    sent = []

    def handler(request):
        data = json.loads(request.content)
        sent.append(data["model"])
        assert b"synthetic-only" not in request.content
        if data["model"] != "gpt-oss-120b":
            if mode == "detector_failed" and data["model"] == "gpt-6-luna":
                return httpx.Response(200, json={"answers": []})
            return reply(request)
        assert data["response_format"]["json_schema"]["name"] == "persona_turn"
        assert data["max_completion_tokens"] == 900
        if mode in ("429", "outage"):
            return httpx.Response(429 if mode == "429" else 503, json={"error": "sensitive response"})
        answer = dict(reply=" " if mode == "empty" else "Which prize do you mean?", intel=[],
                      still_scam=True, confidence=.8, summary="sensitive response")
        if mode == "wrong_shape":
            del answer["intel"]
        body = completion(answer, completion_tokens=901 if mode == "overrun" else 50)
        body["model"] = data["model"]
        return httpx.Response(200, json=body)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: httpx.MockTransport(handler))
    result = await provider_probe.probe(3, .49, include_persona=mode != "pair")
    assert result["complete"] is (mode in {"pair", "ok"})
    assert result["actual_requests"] == len(sent) == (2 if mode in {"pair", "detector_failed"} else 3)
    assert result["reserved_usd"] == (.44 if mode == "pair" else .49)
    assert sent.count("gpt-oss-120b") == int(mode not in {"pair", "detector_failed"})
    assert not result["external_delivery"] and not result["turns"] and not result["report"]
    assert runtime._runtime is None and conversation.get("synthetic") is None
    assert "sensitive response" not in json.dumps(result) and "Which prize" not in json.dumps(result)
    if mode == "ok":
        summary = result["operations"]["cerebras.persona"]
        assert summary["valid"] == 1 and summary["estimated_usd"] > 0
        assert summary["reported_tokens"]["output_tokens"]["sum"] == 50
        assert result["reserved_requests"] == {"cerebras.flag": 1, "openai.decisions": 1, "cerebras.persona": 1}
    if mode == "overrun":
        assert "reported usage" in result["stopped"]
