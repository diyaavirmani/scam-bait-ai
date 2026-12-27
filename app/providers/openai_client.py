"""OpenAI: Decisions (gpt-6-luna), moderation, Responses fallback for the case report. Track A, commit 4/7.

Error messages carry the HTTP status, never the key. No retries (SDK max_retries=0, one httpx request for
Decisions). Every call records one usage row (app.usage); case_id is optional and only used for that row.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Optional

import httpx
import openai

from app.providers.health import observe
from app.providers import ProviderError, status_error
from app.providers.catalog import available_models, require_models
from app.providers.structured import parse_object, response_field, usage_counts

DECISIONS_URL = "https://api.openai.com/v1/decisions"
DECISIONS_TIMEOUT_S = 15.0
MODERATION_TIMEOUT_S = 5.0
REPORT_TIMEOUT_S = 30.0
REPORT_MAX_OUTPUT_TOKENS = 4096
MODERATION_MODEL = "omni-moderation-latest"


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
        self.client = openai.AsyncOpenAI(
            base_url="https://api.openai.com/v1", api_key=settings.openai_api_key or "missing",
            max_retries=0, timeout=30, http_client=http_client)

    async def available_models(self) -> set[str]:
        if not self.settings.openai_api_key.strip():
            raise ProviderError("unavailable", "Missing OPENAI_API_KEY")
        return await available_models(self.client, "OpenAI")

    async def self_test(self) -> dict:
        roles = {"DECISIONS_MODEL": self.settings.decisions_model}
        if self.settings.voice_enabled:
            roles["LIVE_MODEL"] = self.settings.live_model
        return require_models("OpenAI", await self.available_models(), **roles)

    @observe("openai", "decisions")
    async def decisions(self, *, input, questions: list[dict], cache_key: str,
                        case_id: Optional[str] = None) -> dict:
        """POST /v1/decisions. input is a string or a list of input items. Returns the parsed JSON body."""
        t0 = time.monotonic()
        data = {}
        try:
            data = await self._decisions(input=input, questions=questions, cache_key=cache_key)
            return data
        finally:
            await _record(case_id, self.settings.decisions_model, "decisions", t0, data.get("usage"))

    async def _decisions(self, *, input, questions: list[dict], cache_key: str) -> dict:
        body = {"model": self.settings.decisions_model, "input": input, "questions": questions,
                "prompt_cache_key": cache_key}
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}", "Content-Type": "application/json"}
        try:
            async with asyncio.timeout(DECISIONS_TIMEOUT_S):
                r = await self.http.post(DECISIONS_URL, json=body, headers=headers, timeout=DECISIONS_TIMEOUT_S)
        except (TimeoutError, httpx.TimeoutException):
            raise ProviderError("outage", "decisions: timeout") from None
        except httpx.HTTPError as e:
            raise ProviderError("outage", f"decisions: {type(e).__name__}") from None
        if not 200 <= r.status_code < 300:
            raise status_error("decisions", r.status_code)
        return parse_object(r.content, "decisions")

    @observe("openai", "moderation")
    async def moderate(self, text: str, case_id: Optional[str] = None) -> dict:
        """{flagged: bool, categories: [names]}"""
        t0 = time.monotonic()
        resp = None
        try:
            resp = await self._moderation_request(text)
            results = getattr(resp, "results", None)
            if not isinstance(results, list) or len(results) != 1:
                raise ProviderError("bad_output", "moderation: expected one result")
            result = results[0]
            cats = getattr(result, "categories", None)
            cat_map = cats.model_dump(by_alias=True) if hasattr(cats, "model_dump") else cats
            if not isinstance(getattr(result, "flagged", None), bool) or not isinstance(cat_map, dict):
                raise ProviderError("bad_output", "moderation: invalid result")
            return {"flagged": result.flagged, "categories": sorted(k for k, v in cat_map.items() if v is True)}
        finally:
            await _record(case_id, MODERATION_MODEL, "moderation", t0, getattr(resp, "usage", None))

    @observe("openai", "report_fallback")
    async def responses_json(self, *, instructions: str, input: str, schema: dict, schema_name: str,
                             case_id: Optional[str] = None) -> dict:
        """Only for the case report after a hard Cerebras outage, never for a 429."""
        t0 = time.monotonic()
        resp = None
        try:
            resp = await self._responses_request(instructions=instructions, input=input, schema=schema,
                                                 schema_name=schema_name)
        finally:
            await _record(case_id, self.settings.decisions_model, "report_fallback", t0, getattr(resp, "usage", None))
        if getattr(resp, "status", None) != "completed" or getattr(resp, "error", None):
            raise ProviderError("bad_output", "responses: report incomplete")
        output = getattr(resp, "output", None)
        messages = [item for item in output if response_field(item, "type") == "message"] if isinstance(output, list) else []
        if (len(messages) != 1 or response_field(messages[0], "status") != "completed"
                or response_field(messages[0], "role") != "assistant"):
            raise ProviderError("bad_output", "responses: expected one completed assistant message")
        content = response_field(messages[0], "content")
        if not isinstance(content, list) or len(content) != 1 or response_field(content[0], "type") != "output_text":
            raise ProviderError("bad_output", "responses: missing or refused output")
        return parse_object(response_field(content[0], "text"), "responses", schema)

    async def _moderation_request(self, text: str):
        try:
            async with asyncio.timeout(MODERATION_TIMEOUT_S):
                return await self.client.moderations.create(model=MODERATION_MODEL, input=text, timeout=MODERATION_TIMEOUT_S)
        except openai.APIStatusError as e:
            raise status_error("moderation", e.status_code) from None
        except (openai.APIResponseValidationError, ValueError, RecursionError):
            raise ProviderError("bad_output", "moderation: invalid response") from None
        except (TimeoutError, openai.APITimeoutError, openai.APIConnectionError) as e:
            raise ProviderError("outage", f"moderation: {type(e).__name__}") from None

    async def _responses_request(self, *, instructions: str, input: str, schema: dict, schema_name: str):
        try:
            async with asyncio.timeout(REPORT_TIMEOUT_S):
                return await self.client.responses.create(
                    model=self.settings.decisions_model, instructions=instructions, input=input, store=False,
                    max_output_tokens=REPORT_MAX_OUTPUT_TOKENS,
                    text={"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}})
        except openai.APIStatusError as e:
            raise status_error("responses", e.status_code) from None
        except (openai.APIResponseValidationError, ValueError, RecursionError):
            raise ProviderError("bad_output", "responses: invalid response") from None
        except (TimeoutError, openai.APITimeoutError, openai.APIConnectionError) as e:
            raise ProviderError("outage", f"responses: {type(e).__name__}") from None
