"""Authenticated model metadata only. Never submit a prompt or return catalog data to health routes."""
from __future__ import annotations

import asyncio

import openai

from app.providers import ProviderError, status_error

CATALOG_TIMEOUT_S = 8.0
MAX_PAGES = 4


async def available_models(client: openai.AsyncOpenAI, provider: str) -> set[str]:
    """Bound the entire catalog read. A partial or malformed list cannot prove a model is missing."""
    operation = f"{provider} model list"
    ids: set[str] = set()
    after = None
    try:
        async with asyncio.timeout(CATALOG_TIMEOUT_S):
            for _ in range(MAX_PAGES):
                # SDK 3.42.0's AsyncPage does not follow OpenAI's has_more/last_id cursor.
                # Cerebras returns a single page without these fields.
                response = await client.models.with_raw_response.list(
                    extra_query={"after": after} if after else {}, timeout=CATALOG_TIMEOUT_S)
                body = response.http_response.json()
                if not isinstance(body, dict) or body.get("error") or not isinstance(body.get("data"), list):
                    raise ValueError
                page = body["data"]
                if any(not isinstance(row, dict) or not isinstance(row.get("id"), str)
                       or not row["id"].strip() for row in page):
                    raise ValueError
                more = body.get("has_more", False)
                cursor = body.get("last_id")
                if not isinstance(more, bool) or more and (
                        not page or cursor != page[-1]["id"] or cursor in ids):
                    raise ValueError
                ids.update(row["id"] for row in page)
                if not more:
                    return ids
                after = cursor
    except openai.APIStatusError as exc:
        raise status_error(operation, exc.status_code) from None
    except (TimeoutError, openai.APITimeoutError):
        raise ProviderError("timeout", f"{operation}: deadline exceeded") from None
    except openai.APIConnectionError:
        raise ProviderError("outage", f"{operation}: connection failed") from None
    except (ValueError, RecursionError, openai.APIResponseValidationError):
        raise ProviderError("bad_output", f"{operation}: invalid response") from None
    raise ProviderError("bad_output", f"{operation}: incomplete result")


def require_models(provider: str, ids: set[str], **roles: str) -> dict:
    """Report missing roles without logging arbitrary environment values or the account's other IDs."""
    public_ids = {"gpt-oss-120b", "qwen-3.8-27b", "gpt-6-luna", "gpt-live-1"}
    missing = [f"{role} ({model})" if model in public_ids else role
               for role, model in roles.items() if model not in ids]
    if missing:
        raise ProviderError("unavailable", f"{provider} models missing: {', '.join(missing)}")
    return {"ok": True, "models": list(roles.values())}
