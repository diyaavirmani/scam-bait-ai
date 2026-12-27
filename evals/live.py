"""Shared preflight and HTTP accounting for explicitly enabled synthetic evaluation.

Prices, permitted endpoints and request limits are documented in
docs/evaluation/provider-verification.md and docs/evaluation/models142.md. Never use these estimates as invoices.
"""
from __future__ import annotations

import json
import logging
import math
import os
import statistics
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from threading import Lock
from time import perf_counter
from typing import Mapping, Optional

import httpx

CI_ENV_VARS = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "CIRCLECI", "JENKINS_URL", "TF_BUILD")
REQUIRED_KEYS = ("OPENAI_API_KEY", "CEREBRAS_API_KEY")
LIVE_SUITES = ("detection", "verification")
STEPS = ("cerebras.flag", "openai.decisions")
MODELS = {"cerebras.flag": "qwen-3.8-27b", "openai.decisions": "gpt-6-luna",
          "cerebras.report": "gpt-oss-120b", "cerebras.persona": "gpt-oss-120b"}
# Reserve the entire supported context before each call. Decisions has no output fee.
USD_CEILING_PER_REQUEST = {"cerebras.flag": .14, "openai.decisions": .30, "cerebras.report": .05,
                           "cerebras.persona": .05}
OUTPUT_CAPS = {"cerebras.flag": 150, "cerebras.report": 1500, "cerebras.persona": 900}
MAX_BODY = 65536


class LiveRefused(Exception):
    pass


class BudgetExceeded(Exception):
    pass


def refusal_reasons(suite: str, max_requests: Optional[int], max_usd: Optional[float],
                    env: Optional[Mapping[str, str]] = None) -> list[str]:
    env = os.environ if env is None else env
    reasons = []
    ci = [v for v in CI_ENV_VARS if (env.get(v) or "").strip()]
    if ci:
        reasons.append(f"live mode never runs in CI ({', '.join(ci)} set)")
    if any((env.get(k) or "").strip().lower() in ("1", "true", "yes", "on")
           for k in ("DEMO_MODE", "OFFLINE_DEMO")):
        reasons.append("demo modes block paid evaluation")
    if (env.get("APP_MODE") or "").strip().lower() not in ("", "local_dev", "live"):
        reasons.append("require a non-demo application mode")
    missing = [k for k in REQUIRED_KEYS if not (env.get(k) or "").strip()]
    if missing:
        reasons.append(f"missing provider keys: {', '.join(missing)}")
    if type(max_requests) is not int or max_requests <= 0:
        reasons.append("--max-requests must be a positive integer")
    if type(max_usd) not in (float, int) or not math.isfinite(max_usd) or max_usd <= 0:
        reasons.append("--max-usd must be finite and positive")
    if suite not in LIVE_SUITES:
        reasons.append(f"suite {suite!r} has no live mode (live suites: {', '.join(LIVE_SUITES)})")
    return reasons


def check_live_allowed(suite: str, max_requests: Optional[int], max_usd: Optional[float],
                       env: Optional[Mapping[str, str]] = None) -> None:
    reasons = refusal_reasons(suite, max_requests, max_usd, env)
    if reasons:
        raise LiveRefused("; ".join(reasons))


@dataclass
class Budget:
    """Reserve the complete run, including concurrent attempts, before opening a client."""
    max_requests: int
    max_usd: float
    requests: int = field(init=False, default=0)
    usd_upper_bound: float = field(init=False, default=0.0)
    by_step: dict = field(init=False, default_factory=dict)
    _lock: Lock = field(init=False, default_factory=Lock, repr=False)

    def charge(self, step: str) -> None:
        if step not in USD_CEILING_PER_REQUEST:
            raise BudgetExceeded("unpriced operation")
        with self._lock:
            if type(self.max_requests) is not int or self.requests >= self.max_requests:
                raise BudgetExceeded("request ceiling would be passed")
            total = Decimal(str(self.usd_upper_bound)) + Decimal(str(USD_CEILING_PER_REQUEST[step]))
            if not math.isfinite(self.max_usd) or total > Decimal(str(self.max_usd)):
                raise BudgetExceeded("USD ceiling would be passed")
            self.requests += 1
            self.usd_upper_bound = float(total)
            self.by_step[step] = self.by_step.get(step, 0) + 1


def reserve(count, settings, max_requests, max_usd, *, suite="detection", include_persona=False):
    check_live_allowed(suite, max_requests, max_usd)
    if settings.app_mode not in ("local_dev", "live") or settings.demo_mode or settings.offline_demo:
        raise LiveRefused("Require a non-demo environment")
    if (not settings.openai_api_key.strip() or not settings.cerebras_api_key.strip()
            or settings.cerebras_base_url != "https://api.cerebras.ai/v1"
            or settings.flag_model != MODELS[STEPS[0]] or settings.decisions_model != MODELS[STEPS[1]]
            or suite == "verification" and settings.persona_model != MODELS["cerebras.report"]):
        raise LiveRefused("Missing credentials or unpriced model or endpoint")
    if include_persona and (suite != "detection" or count != 1 or settings.persona_model != MODELS["cerebras.persona"]):
        raise LiveRefused("Persona verification requires one detector pair and the priced model")
    budget = Budget(max_requests, max_usd)
    for _ in range(count):
        for step in STEPS:
            budget.charge(step)
    if suite == "verification":
        budget.charge("cerebras.report")
    if include_persona:
        budget.charge("cerebras.persona")
    return budget


@asynccontextmanager
async def quiet_provider_logs():
    """Keep SDK diagnostics and raw request or response bodies out of a probe's logs."""
    prior = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(prior)


def _operation(request):
    """Reject changed endpoints, tools, premium options and unsupported schemas."""
    from app.detection import decisions, flag
    from app.report import REPORT_SCHEMA
    from app.persona.persona import PERSONA_SCHEMA

    if request.method != "POST" or len(request.content) > MAX_BODY:
        return None
    try:
        data = json.loads(request.content)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    if str(request.url) == "https://api.openai.com/v1/decisions":
        if (set(data) == {"model", "input", "questions", "prompt_cache_key"}
                and data["model"] == MODELS["openai.decisions"] and data["questions"] == decisions.QUESTIONS
                and isinstance(data["input"], str) and data["prompt_cache_key"] == decisions.CACHE_KEY):
            return "openai.decisions"
        return None
    if str(request.url) != "https://api.cerebras.ai/v1/chat/completions":
        return None
    if set(data) - {"model", "max_completion_tokens", "messages", "response_format", "reasoning_effort",
                    "prompt_cache_key", "seed"}:
        return None
    messages = data.get("messages")
    if not (isinstance(messages, list) and len(messages) == 2 and all(
            isinstance(m, dict) and set(m) == {"role", "content"} and m["role"] == role
            and isinstance(m["content"], str) for m, role in zip(messages, ("system", "user")))):
        return None
    for step, name, schema, effort in (("cerebras.flag", "scam_flag", flag.FLAG_SCHEMA, "none"),
                                       ("cerebras.report", "case_report", REPORT_SCHEMA, "low"),
                                       ("cerebras.persona", "persona_turn", PERSONA_SCHEMA, "low")):
        if (data.get("model") == MODELS[step] and data.get("max_completion_tokens") == OUTPUT_CAPS[step]
                and data.get("reasoning_effort") == effort and data.get("response_format") == {
                    "type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}):
            return step
    return None


def _estimate(step, usage):
    """Conservative estimate from returned counts. No cache discount assumed."""
    i, o = usage["input_tokens"], usage["output_tokens"]
    if i is None:
        return None
    if step == "openai.decisions":
        return i * .125 * (2 if i > 272000 else 1) * 1.1 / 1_000_000
    if o is None:
        return None
    incoming, outgoing = (.99, 1.49) if step == "cerebras.flag" else (.35, .75)
    return (i * incoming + o * outgoing) / 1_000_000


class Meter(httpx.AsyncBaseTransport):
    """Spend only pre-reserved slots, including attempts that fail or are cancelled."""
    def __init__(self, transport, reserved):
        self.transport = transport
        self.reserved = dict(reserved)
        self.calls = Counter()
        self.timeouts = Counter()
        self.refusals = Counter()
        self.usage = defaultdict(list)
        self.latency = defaultdict(list)
        self.status = defaultdict(Counter)
        self._lock = Lock()
        self.stopped = ""

    def check(self):
        # Production detector adapters convert transport errors to abstentions.
        # Preserve those outcomes but stop the harness on a hard guard failure.
        if self.stopped:
            raise BudgetExceeded(self.stopped)

    async def handle_async_request(self, request):
        from app.providers.openai_client import usage_counts
        step = _operation(request)
        with self._lock:
            if step is None or self.calls[step] >= self.reserved.get(step, 0):
                self.stopped = "HTTP request outside reservation"
            self.check()
            self.calls[step] += 1
        start = perf_counter()
        try:
            response = await self.transport.handle_async_request(request)
            await response.aread()
        except httpx.TimeoutException:
            self.timeouts[step] += 1
            raise
        finally:
            self.latency[step].append(round(1000 * (perf_counter() - start), 2))
        self.status[step][response.status_code] += 1
        if 300 <= response.status_code < 400 or response.status_code in (401, 403, 404):
            self.stopped = "provider access, model or redirect requires review"
        try:
            body = response.json()
        except (ValueError, RecursionError):
            return response
        if isinstance(body, dict):
            usage = usage_counts(body.get("usage"))
            self.usage[step].append(usage)
            limit = 1050000 if step == STEPS[1] else 131072
            if ((usage["input_tokens"] or 0) > limit
                    or step in OUTPUT_CAPS and (usage["output_tokens"] or 0) > OUTPUT_CAPS[step]):
                self.stopped = "reported usage outside documented bounds"
            answers = body.get("answers") if step == STEPS[1] else body.get("choices")
            if isinstance(answers, list) and any(
                    a.get("type") == "refusal" or isinstance(a.get("message"), dict) and a["message"].get("refusal")
                    for a in answers if isinstance(a, dict)):
                self.refusals[step] += 1
        return response

    async def aclose(self):
        await self.transport.aclose()

    def summary(self, step, results=()):
        times = sorted(self.latency[step])
        errors = Counter(v.error for v in results if not v.available)
        usage = self.usage[step]
        costs = [_estimate(step, row) for row in usage]
        priced = bool(costs) and len(costs) == self.calls[step] and None not in costs
        tokens = {}
        for key in ("input_tokens", "output_tokens", "cached_tokens"):
            values = [row[key] for row in usage if row[key] is not None]
            tokens[key] = {"sum": sum(values) if values else None, "responses": len(values)}
        return {
            "model": MODELS[step], "http_requests": self.calls[step], "http_status": self.status[step],
            "valid": sum(v.available for v in results) if results else None,
            "invalid": errors["bad_output"] if results else None, "errors": errors,
            "refusal_responses": self.refusals[step], "http_timeouts": self.timeouts[step],
            "operation_ms": {"median": statistics.median(times), "p95": times[math.ceil(.95 * len(times)) - 1]}
            if times else None,
            "reported_tokens": tokens, "estimated_usd": round(sum(costs), 8) if priced else None,
        }
