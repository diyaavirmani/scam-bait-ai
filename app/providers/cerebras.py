"""Cerebras through the openai SDK (base_url=https://api.cerebras.ai/v1, max_retries=0). Track A, commit 4.

Rules (docs/REBUILD_REPORT.md, Rate limits and model pinning):
- one pooled client, SDK retries off, one deadline across attempts and queue waits;
- a 429 waits (Retry-After or 3 s) and retries the SAME model, never another one;
- a 429 that names an hourly or daily bucket raises ProviderError("rate_limit_quota") at once;
- 5xx, timeouts and connection errors retry twice (1 s, 2 s), then ProviderError("outage").
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from email.utils import parsedate_to_datetime
from typing import Any, Optional

import httpx
import openai

from app.models import CallMetrics, Event
from app.providers.health import observe
from app.providers import PRIORITY_BACKGROUND, ProviderError
from app.providers.catalog import available_models, require_models
from app.providers.limiter import RateLimiter
from app.providers.structured import parse_object, usage_counts

log = logging.getLogger(__name__)

MAX_429_ATTEMPTS = 6
INTERACTIVE_TIMEOUT_S = 12.0
BACKGROUND_TIMEOUT_S = 30.0
DEFAULT_429_WAIT_S = 3.0
OUTAGE_BACKOFF_S = (1.0, 2.0)
QUOTA_RE = re.compile(r"\b(hour|hours|hourly|day|days|daily)\b", re.IGNORECASE)

_case_channels: dict[str, str] = {}


async def _channel_for(case_id: Optional[str]) -> str:
    """Channel of a case for event routing; "api" when unknown. Never raises."""
    if not case_id:
        return "api"
    if case_id in _case_channels:
        return _case_channels[case_id]
    channel = "api"
    try:
        from app.runtime import get_runtime
        case = await get_runtime().store.get_case(case_id)
        if case and case.get("channel") in ("telegram", "sms", "api", "call", "playground"):
            channel = case["channel"]
            _case_channels[case_id] = channel
    except Exception as e:  # store not ready or stubbed
        log.debug("channel lookup failed: %s", type(e).__name__)
    return channel


async def emit_event(case_id: Optional[str], type_: str, data: dict) -> None:
    """Emit through app.events; a missing or stub bus never breaks a model call."""
    try:
        from app import events
        channel = await _channel_for(case_id)
        await events.emit(Event(case_id=case_id, channel=channel, type=type_, data=data))
    except Exception as e:
        log.debug("event %s not emitted: %s", type_, type(e).__name__)


def _retry_after_s(err: openai.APIStatusError) -> float:
    raw = err.response.headers.get("retry-after")
    if not raw:
        return DEFAULT_429_WAIT_S
    try:
        seconds = float(raw)
    except ValueError:
        try:
            seconds = parsedate_to_datetime(raw).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError):
            return DEFAULT_429_WAIT_S
    return max(0.0, seconds) if math.isfinite(seconds) else DEFAULT_429_WAIT_S


def _err_text(err: openai.APIStatusError) -> str:
    parts = [str(getattr(err, "message", "") or "")]
    body = getattr(err, "body", None)
    if body is not None:
        parts.append(json.dumps(body) if not isinstance(body, str) else body)
    return " ".join(parts)


def _time_info(resp: Any) -> dict:
    ti = None
    extra = getattr(resp, "model_extra", None) or {}
    if isinstance(extra, dict):
        ti = extra.get("time_info")
    if ti is None:
        ti = getattr(resp, "time_info", None)
    if ti is None:
        return {}
    if isinstance(ti, dict):
        return ti
    try:
        return dict(ti.model_dump()) if hasattr(ti, "model_dump") else dict(vars(ti))
    except Exception:
        return {}


async def _record(acct: dict, *, case_id: Optional[str], step: str, model: str) -> None:
    """One usage row for a chat_json call: token counts only when a response reported them (never 0 for missing)."""
    from app.usage import record_usage
    usage = getattr(acct["resp"], "usage", None) if acct["resp"] is not None else None
    tokens = usage_counts(usage)
    measured = tokens["input_tokens"] is not None or tokens["output_tokens"] is not None
    await record_usage(case_id=case_id, provider="cerebras", model=model, operation=step, **tokens,
                       duration_ms=int((time.monotonic() - acct["t0"]) * 1000), queue_ms=acct["queued_ms"],
                       retries=acct["retries"], measurement="actual" if measured else "unavailable")


def parse_metrics(resp: Any, *, step: str, model: str, ms: int, queued_ms: int, retries: int) -> CallMetrics:
    """usage + Cerebras time_info -> CallMetrics. tokens_per_s = completion_tokens / completion_time."""
    counts = usage_counts(getattr(resp, "usage", None))
    completion_tokens = counts["output_tokens"]
    tps = None
    ct = _time_info(resp).get("completion_time")
    if completion_tokens and type(ct) in (int, float) and 0 < ct < math.inf:
        speed = completion_tokens / ct
        if math.isfinite(speed):
            tps = round(speed, 1)
    return CallMetrics(step=step, provider="cerebras", model=model, ms=ms, queued_ms=queued_ms, retries=retries,
                       tokens_per_s=tps, prompt_tokens=counts["input_tokens"], completion_tokens=completion_tokens,
                       cached_tokens=counts["cached_tokens"])


class CerebrasClient:
    def __init__(self, settings, http_client: Optional[httpx.AsyncClient] = None, *, retry: bool = True) -> None:
        self.retry = retry
        self.settings = settings
        self.client = openai.AsyncOpenAI(base_url=settings.cerebras_base_url, api_key=settings.cerebras_api_key or "missing",
                                         max_retries=0, timeout=30, http_client=http_client)
        self.limiters: dict[str, RateLimiter] = {}
        self._sleep = asyncio.sleep  # tests replace this

    def limiter(self, model: str) -> RateLimiter:
        if model not in self.limiters:
            rpm = self.settings.cerebras_rpm_qwen if model == self.settings.flag_model else self.settings.cerebras_rpm_oss
            self.limiters[model] = RateLimiter(model, rpm)
        return self.limiters[model]

    @observe("cerebras", "chat")
    async def chat_json(self, *, step: str, model: str, messages: list[dict], schema: dict, schema_name: str,
                        priority: int, max_completion_tokens: int, reasoning_effort: Optional[str],
                        case_id: Optional[str] = None, cache_key: Optional[str] = None,
                        seed: Optional[int] = None) -> tuple[dict, CallMetrics]:
        """Strict json_schema call. Retries a 429 on the same model. Emits metrics.speed. Raises ProviderError.
        Records one usage row per call, whatever the outcome (app.usage)."""
        acct = {"retries": 0, "queued_ms": 0, "resp": None, "t0": time.monotonic()}
        budget = BACKGROUND_TIMEOUT_S if priority == PRIORITY_BACKGROUND else INTERACTIVE_TIMEOUT_S
        acct["deadline"] = acct["t0"] + budget
        try:
            async with asyncio.timeout(budget):
                return await self._chat_json(
                    step=step, model=model, messages=messages, schema=schema, schema_name=schema_name,
                    priority=priority, max_completion_tokens=max_completion_tokens,
                    reasoning_effort=reasoning_effort, case_id=case_id, cache_key=cache_key, seed=seed, acct=acct)
        except TimeoutError:
            kind = "rate_limit" if acct.get("queued") else "timeout"
            raise ProviderError(kind, f"{model}: operation deadline reached") from None
        finally:
            await _record(acct, case_id=case_id, step=step, model=model)

    async def _chat_json(self, *, step: str, model: str, messages: list[dict], schema: dict, schema_name: str,
                         priority: int, max_completion_tokens: int, reasoning_effort: Optional[str],
                         case_id: Optional[str], cache_key: Optional[str], seed: Optional[int],
                         acct: dict) -> tuple[dict, CallMetrics]:
        kwargs: dict[str, Any] = {
            "model": model, "messages": messages, "max_completion_tokens": max_completion_tokens,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": schema_name, "strict": True, "schema": schema}},
        }
        if reasoning_effort:
            kwargs["reasoning_effort"] = reasoning_effort
        if seed is not None:
            kwargs["seed"] = seed
        if cache_key:
            kwargs["extra_body"] = {"prompt_cache_key": cache_key}

        lim = self.limiter(model)
        retries, rl_attempts, outage_attempts, queued_total = 0, 0, 0, 0
        t0 = time.monotonic()
        while True:
            if lim.earliest_slot_s() >= acct["deadline"] - time.monotonic():
                raise ProviderError("rate_limit", f"{model}: no request slot before deadline")
            acct["queued"] = True
            start = time.monotonic()
            try:
                queued_total += await lim.acquire(priority)
                acct["queued"] = False
            finally:
                acct["queued_ms"] = queued_total + (int((time.monotonic() - start) * 1000) if acct["queued"] else 0)
            await emit_event(case_id, "ratelimit.status", lim.status())
            try:
                acct["retries"] = retries
                resp = await self.client.chat.completions.create(**kwargs)
                acct["resp"] = resp
                break
            except (openai.APIResponseValidationError, ValueError, RecursionError):
                raise ProviderError("bad_output", "chat: invalid response") from None
            except openai.RateLimitError as e:
                rl_attempts += 1
                text = _err_text(e)
                if QUOTA_RE.search(text):
                    # Do not guess an hourly or daily reset. If supplied, apply the
                    # provider's Retry-After to other calls sharing this model.
                    if e.response.headers.get("retry-after"):
                        lim.defer(_retry_after_s(e))
                    raise ProviderError("rate_limit_quota", f"{model}: hourly or daily bucket exhausted (429)") from None
                wait = _retry_after_s(e)
                lim.defer(wait)
                if not self.retry or rl_attempts >= MAX_429_ATTEMPTS:
                    raise ProviderError("rate_limit", f"{model}: still 429 after {rl_attempts} attempts") from None
                if wait >= acct["deadline"] - time.monotonic():
                    raise ProviderError("rate_limit", f"{model}: retry deferred beyond deadline") from None
                retries += 1
                await emit_event(case_id, "task.retrying", {"step": step, "model": model,
                                                            "retry_in_ms": int(wait * 1000), "reason": "rate_limit_429"})
                await self._sleep(wait)
            except (openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as e:
                if not self.retry or outage_attempts >= len(OUTAGE_BACKOFF_S):
                    raise ProviderError("outage", f"{model}: {type(e).__name__} after {retries + 1} attempts") from None
                wait = OUTAGE_BACKOFF_S[outage_attempts]
                if isinstance(e, openai.APIStatusError) and "retry-after" in e.response.headers:
                    wait = max(wait, _retry_after_s(e))
                if wait >= acct["deadline"] - time.monotonic():
                    raise ProviderError("outage", f"{model}: retry deferred beyond deadline") from None
                outage_attempts += 1
                retries += 1
                await emit_event(case_id, "task.retrying", {"step": step, "model": model,
                                                            "retry_in_ms": int(wait * 1000), "reason": type(e).__name__})
                await self._sleep(wait)
            except (openai.AuthenticationError, openai.PermissionDeniedError, openai.NotFoundError) as e:
                raise ProviderError("unavailable", f"{model}: HTTP {e.status_code}") from None
            except openai.APIStatusError as e:  # other 4xx: our request is wrong
                raise ProviderError("bad_request", f"{model}: HTTP {e.status_code}") from None

        ms = int((time.monotonic() - t0) * 1000)
        metrics = parse_metrics(resp, step=step, model=model, ms=ms, queued_ms=queued_total, retries=retries)
        await emit_event(case_id, "metrics.speed", metrics.model_dump())
        await emit_event(case_id, "ratelimit.status", lim.status())

        choices = getattr(resp, "choices", None)
        if not isinstance(choices, list) or len(choices) != 1 or getattr(choices[0], "finish_reason", None) != "stop":
            raise ProviderError("bad_output", f"{model}: incomplete response")
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content or getattr(message, "refusal", None):
            raise ProviderError("bad_output", f"{model}: no answer")
        return parse_object(content, "chat", schema), metrics

    async def available_models(self) -> set[str]:
        if not self.settings.cerebras_api_key.strip():
            raise ProviderError("unavailable", "Missing CEREBRAS_API_KEY")
        return await available_models(self.client, "Cerebras")

    async def self_test(self) -> dict:
        return require_models("Cerebras", await self.available_models(), PERSONA_MODEL=self.settings.persona_model,
                              FLAG_MODEL=self.settings.flag_model)
