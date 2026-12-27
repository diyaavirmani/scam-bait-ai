"""Passive, process-local health from completed requests. No prompts, responses, keys or exception text."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from functools import wraps
from typing import Callable, Optional

import httpx
import openai

from app.providers import ProviderError


def _timestamp(value: float) -> str:
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


class ProviderHealth:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._latest: dict[str, dict] = {}
        self._operations: dict[str, dict[str, tuple[float, str | None]]] = {}
        self._decisions: Optional[tuple[float, str]] = None

    def observe(self, provider: str, operation: str, latency_ms: int, failure: Optional[str] = None) -> None:
        now = self.clock()
        if failure and failure not in {"outage", "timeout", "unavailable", "bad_output", "bad_request",
                                       "rate_limit", "rate_limit_quota"}:
            failure = "error"
        self._operations.setdefault(provider, {})[operation] = (now, failure)
        if operation == "decisions":
            self._decisions = now, "unavailable" if failure else "healthy"
        row = self._latest.setdefault(provider, {})
        row.update(operation=operation, observed_at=now, last_outcome="failure" if failure else "success",
                   fallback_used=operation == "report_fallback" and not failure)
        if failure:
            row.update(last_failure=_timestamp(now), last_failure_category=failure)
        else:
            row.update(last_success=_timestamp(now), last_latency_ms=latency_ms)

    def snapshot(self, settings) -> dict:
        now = self.clock()
        result = {}
        for name in ("openai", "cerebras"):
            configured = bool(getattr(settings, name + "_api_key").strip())
            row = self._latest.get(name, {})
            if not configured:
                state = "not_configured"
            elif not row:
                state = "not_checked"
            elif now - row["observed_at"] >= settings.health_freshness_seconds:
                state = "stale"
            elif row["last_outcome"] == "success":
                state = "healthy"
            else:
                state = "unavailable"
            result[name] = {**row, "configured": configured, "state": state,
                            "observed_at": _timestamp(row["observed_at"]) if row else None}
            # The compatibility state above describes the last request, including
            # metadata. Keep inference and each distinct role independently visible.
            roles = (("decisions", "moderation", "report_fallback") if name == "openai"
                     else ("flag", "persona", "call_batch", "extract", "report"))
            observed = self._operations.get(name, {})
            def status(op):
                if not configured:
                    return "not_configured"
                if op not in observed:
                    return "not_checked"
                at, error = observed[op]
                return ("stale" if now - at >= settings.health_freshness_seconds else
                        "unavailable" if error else "healthy")

            operations = {}
            for op in roles:
                item = observed.get(op)
                operations[op] = {"state": status(op), "observed_at": _timestamp(item[0]) if item else None,
                                  "error": item[1] if item else None}
                if op != "moderation":
                    operations[op]["structured_valid"] = (
                        True if status(op) == "healthy" else
                        False if status(op) == "unavailable" and item[1] == "bad_output" else None)
            recent = [status(op) for op in roles if op != "moderation" and op in observed]
            inference = ("not_configured" if not configured else "not_checked" if not recent else
                         "degraded" if "unavailable" in recent else "healthy" if "healthy" in recent else "stale")
            result[name].update(catalog_state=status("startup"), inference_state=inference,
                                models_listed=bool(configured and "startup" in observed and not observed["startup"][1]),
                                operations=operations)
        # Moderation and report fallback do not establish availability of the Decisions route.
        decisions = "not_checked" if result["openai"]["configured"] else "not_configured"
        if self._decisions and result["openai"]["configured"]:
            timestamp, outcome = self._decisions
            decisions = outcome if now - timestamp < settings.health_freshness_seconds else "stale"
        result["openai"]["decisions_state"] = decisions
        return result


def observe(provider: str, operation: str):
    """Observe the final outcome, including retries and validation. Never suppress or retry an error."""
    def decorate(method):
        @wraps(method)
        async def measured(self, *args, **kwargs):
            from app.runtime import get_runtime
            try:
                rt = get_runtime()
            except RuntimeError:  # the provider can also run standalone
                return await method(self, *args, **kwargs)
            if getattr(rt, provider) is not self:
                return await method(self, *args, **kwargs)
            op = operation
            if operation == "chat" and kwargs.get("step") in {"flag", "persona", "call_batch", "extract", "report"}:
                op = kwargs["step"]
            start = time.monotonic()
            try:
                result = await method(self, *args, **kwargs)
            except Exception as exc:
                category = exc.kind if isinstance(exc, ProviderError) else "error"
                timeouts = (TimeoutError, httpx.TimeoutException, openai.APITimeoutError)
                if isinstance(exc, timeouts) or isinstance(exc.__context__, timeouts):
                    category = "timeout"
                rt.health.observe(provider, op, 0, category)
                raise
            rt.health.observe(provider, op, round((time.monotonic() - start) * 1000))
            return result
        return measured
    return decorate
