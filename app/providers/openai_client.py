"""OpenAI: Decisions (gpt-6-luna), moderation, Responses fallback for the case report. Track A, commit 4/7.

Error messages carry the HTTP status, never the key. No retries (SDK max_retries=0, one httpx request for
Decisions). Every call records one usage row (app.usage); case_id is optional and only used for that row.
"""
from __future__ import annotations

import json
import time
from typing import Any, Optional

import httpx
import openai

from app.providers.health import observe
from app.providers import ProviderError

DECISIONS_URL = "https://api.openai.com/v1/decisions"
DECISIONS_TIMEOUT_S = 15.0
MODERATION_MODEL = "omni-moderation-latest"


def _field(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


def usage_counts(usage: Any) -> dict:
    """{input_tokens, output_tokens, cached_tokens} from a Responses-style or Chat-style usage object or dict;
    None for anything the provider did not report."""
    if usage is None:
        return {"input_tokens": None, "output_tokens": None, "cached_tokens": None}
    inp = _field(usage, "input_tokens")
    if inp is None:
        inp = _field(usage, "prompt_tokens")
    out = _field(usage, "output_tokens")
    if out is None:
        out = _field(usage, "completion_tokens")
    details = _field(usage, "input_tokens_details") or _field(usage, "prompt_tokens_details")
    cached = _field(details, "cached_tokens")
    as_int = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else None  # noqa: E731
    return {"input_tokens": as_int(inp), "output_tokens": as_int(out), "cached_tokens": as_int(cached)}


async def _record(case_id: Optional[str], model: str, operation: str, t0: float, usage: Any = None) -> None:
    from app.usage import record_usage
    counts = usage_counts(usage)
    measured = counts["input_tokens"] is not None or counts["output_tokens"] is not None
    await record_usage(case_id=case_id, provider="openai", model=model, operation=operation, **counts,
                       duration_ms=int((time.monotonic() - t0) * 1000), queue_ms=None, retries=0,
                       measurement="actual" if measured else "unavailable")


class OpenAIClient:
    def __init__(self, settings, http_client: Optional[httpx.AsyncClient] = None) -> None:
        self.settings = settings
        self.http = http_client or httpx.AsyncClient(timeout=DECISIONS_TIMEOUT_S)
        self.client = openai.AsyncOpenAI(api_key=settings.openai_api_key or "missing", max_retries=0, timeout=30,
                                         http_client=http_client)

    @observe("openai", "decisions")
    async def decisions(self, *, input, questions: list[dict], cache_key: str,
                        case_id: Optional[str] = None) -> dict:
        """POST /v1/decisions. input is a string or a list of input items. Returns the parsed JSON body."""
        t0 = time.monotonic()
        try:
            data = await self._decisions(input=input, questions=questions, cache_key=cache_key)
        except Exception:
            await _record(case_id, self.settings.decisions_model, "decisions", t0)
            raise
        await _record(case_id, self.settings.decisions_model, "decisions", t0, data.get("usage"))
        return data

    async def _decisions(self, *, input, questions: list[dict], cache_key: str) -> dict:
        body = {"model": self.settings.decisions_model, "input": input, "questions": questions,
                "prompt_cache_key": cache_key}
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}", "Content-Type": "application/json"}
        try:
            r = await self.http.post(DECISIONS_URL, json=body, headers=headers, timeout=DECISIONS_TIMEOUT_S)
        except httpx.TimeoutException:
            raise ProviderError("outage", "decisions: timeout") from None
        except httpx.HTTPError as e:
            raise ProviderError("outage", f"decisions: {type(e).__name__}") from None
        if r.status_code in (401, 403, 404):
            raise ProviderError("unavailable", f"decisions: HTTP {r.status_code}")
        if r.status_code == 429:
            raise ProviderError("rate_limit", "decisions: HTTP 429")
        if not 200 <= r.status_code < 300:
            raise ProviderError("outage", f"decisions: HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError:
            raise ProviderError("bad_output", "decisions: invalid JSON") from None
        if not isinstance(data, dict):
            raise ProviderError("bad_output", "decisions: JSON is not an object")
        return data

    @observe("openai", "moderation")
    async def moderate(self, text: str, case_id: Optional[str] = None) -> dict:
        """{flagged: bool, categories: [names]}"""
        t0 = time.monotonic()
        try:
            resp = await self._moderation_request(text)
        except Exception:
            await _record(case_id, MODERATION_MODEL, "moderation", t0)
            raise
        await _record(case_id, MODERATION_MODEL, "moderation", t0, getattr(resp, "usage", None))
        result = resp.results[0]
        cats = result.categories
        cat_map = cats.model_dump(by_alias=True) if hasattr(cats, "model_dump") else dict(cats)
        return {"flagged": bool(result.flagged), "categories": sorted(k for k, v in cat_map.items() if v)}

    @observe("openai", "report_fallback")
    async def responses_json(self, *, instructions: str, input: str, schema: dict, schema_name: str,
                             case_id: Optional[str] = None) -> dict:
        """Only for the case report after a hard Cerebras outage, never for a 429."""
        t0 = time.monotonic()
        try:
            resp = await self._responses_request(instructions=instructions, input=input, schema=schema,
                                                 schema_name=schema_name)
        except Exception:
            await _record(case_id, self.settings.decisions_model, "report_fallback", t0)
            raise
        await _record(case_id, self.settings.decisions_model, "report_fallback", t0, getattr(resp, "usage", None))
        try:
            data = json.loads(resp.output_text)
        except (TypeError, ValueError):
            raise ProviderError("bad_output", "responses: invalid JSON") from None
        if not isinstance(data, dict):
            raise ProviderError("bad_output", "responses: JSON is not an object")
        return data

    async def _moderation_request(self, text: str):
        try:
            return await self.client.moderations.create(model=MODERATION_MODEL, input=text)
        except openai.APIStatusError as e:
            kind = "unavailable" if e.status_code in (401, 403, 404) else "outage"
            raise ProviderError(kind, f"moderation: HTTP {e.status_code}") from None
        except (openai.APITimeoutError, openai.APIConnectionError) as e:
            raise ProviderError("outage", f"moderation: {type(e).__name__}") from None

    async def _responses_request(self, *, instructions: str, input: str, schema: dict, schema_name: str):
        try:
            return await self.client.responses.create(
                model=self.settings.decisions_model, instructions=instructions, input=input,
                text={"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}})
        except openai.APIStatusError as e:
            kind = "unavailable" if e.status_code in (401, 403, 404) else "outage"
            raise ProviderError(kind, f"responses: HTTP {e.status_code}") from None
        except (openai.APITimeoutError, openai.APIConnectionError) as e:
            raise ProviderError("outage", f"responses: {type(e).__name__}") from None
