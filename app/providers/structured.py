"""Validation for the application's bounded subset of structured provider outputs."""
from __future__ import annotations

import json
from typing import Any

from app.providers import ProviderError


def response_field(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


def usage_counts(usage: Any) -> dict:
    """{input_tokens, output_tokens, cached_tokens} from a Responses-style or Chat-style usage object or dict;
    None for anything the provider did not report."""
    if usage is None:
        return {"input_tokens": None, "output_tokens": None, "cached_tokens": None}
    inp = response_field(usage, "input_tokens")
    if inp is None:
        inp = response_field(usage, "prompt_tokens")
    out = response_field(usage, "output_tokens")
    if out is None:
        out = response_field(usage, "completion_tokens")
    details = response_field(usage, "input_tokens_details") or response_field(usage, "prompt_tokens_details")
    cached = response_field(details, "cached_tokens")
    as_int = lambda v: v if type(v) is int and 0 <= v < 2**63 else None  # noqa: E731
    return {"input_tokens": as_int(inp), "output_tokens": as_int(out), "cached_tokens": as_int(cached)}


def _unique_fields(pairs: list[tuple]) -> dict:
    fields = {}
    for name, value in pairs:
        if name in fields:
            raise ValueError
        fields[name] = value
    return fields


def _invalid_constant(_value: str):
    raise ValueError


def parse_object(content: str | bytes, operation: str, schema: dict | None = None) -> dict:
    """Reject duplicate fields and non-JSON numeric literals before trusting any model output."""
    try:
        data = json.loads(content, object_pairs_hook=_unique_fields, parse_constant=_invalid_constant)
    except (TypeError, ValueError, RecursionError):
        raise ProviderError("bad_output", f"{operation}: invalid JSON") from None
    if not isinstance(data, dict) or schema is not None and not _matches_schema(data, schema):
        raise ProviderError("bad_output", f"{operation}: response did not match schema")
    return data


def _matches_schema(value: Any, schema: dict) -> bool:
    """Check the strict object, list and scalar shapes used by the chat and report operations."""
    kind = schema.get("type")
    if "enum" in schema and value not in schema["enum"]:
        return False
    if kind == "object":
        fields = schema["properties"]
        return (isinstance(value, dict) and all(k in value for k in schema.get("required", ()))
                and all(k in fields and _matches_schema(v, fields[k]) for k, v in value.items()))
    if kind == "array":
        return isinstance(value, list) and all(_matches_schema(item, schema["items"]) for item in value)
    if kind == "number":
        # p_scam and persona confidence are the only numeric fields in our response schemas.
        return type(value) in (float, int) and 0 <= value <= 1
    return (kind == "boolean" and type(value) is bool) or (kind == "string" and isinstance(value, str))
