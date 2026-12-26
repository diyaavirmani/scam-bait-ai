"""Provider usage accounting (v3). One row per provider operation in usage_records.

Interface contract: record_usage() is the only entry point other modules call. A value the provider did not report
stays None (stored as NULL): missing usage is never counted as zero. measurement says how a row was obtained:
"actual" (the provider returned it), "estimated" (computed here, for example audio seconds from frame counts) or
"unavailable" (the operation ran but reported nothing). Never raises into the caller.

Every Cerebras chat_json call and every OpenAI Decisions, moderation and Responses call records one row, whatever
its outcome (a failed call has measurement "unavailable" unless a response with usage came back). The startup model
listing (self_test) is not a billed operation and is not recorded. Each row is followed by a "usage.updated" event
that carries counts only (no message text, no identifiers).

Costs: estimated_cost_usd is computed only from verified entries in config/pricing.json and is always an estimate,
never an invoice amount. A row without the token counts a price needs, or for an unpriced model or operation, has
estimated_cost_usd NULL.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException

from app.models import utc_now

log = logging.getLogger(__name__)

Measurement = Literal["actual", "estimated", "unavailable"]
PRICING_PATH = Path(__file__).resolve().parent.parent / "config" / "pricing.json"
COST_LABEL = "estimate from list prices in config/pricing.json (verified entries only); not an invoice"


@lru_cache(maxsize=4)
def load_pricing(path: str = str(PRICING_PATH)) -> dict:
    """{provider/model: entry}; an unreadable file gives {} (no estimates), never an error."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("models", {})
    except (OSError, ValueError) as exc:
        log.warning("pricing file not loaded (%s): no cost estimates", type(exc).__name__)
        return {}


def estimate_cost(provider: str, model: str, operation: str, input_tokens: Optional[int],
                  output_tokens: Optional[int], cached_tokens: Optional[int] = None,
                  pricing: Optional[dict] = None) -> tuple[Optional[float], str]:
    """(estimated USD, pricing source url) or (None, "") when no verified price applies or a needed count is
    missing. input_tokens includes cached_tokens (OpenAI-compatible usage); without a verified cached price the
    cached tokens are estimated at the input price."""
    entry = (pricing if pricing is not None else load_pricing()).get(f"{provider}/{model}")
    if not entry or entry.get("verified") is not True or operation in entry.get("unpriced_operations", ()):
        return None, ""
    rates = entry
    threshold = entry.get("long_context_threshold_tokens")
    if threshold and input_tokens is not None and input_tokens > threshold and entry.get("long_context"):
        rates = entry["long_context"]
    in_rate, out_rate = rates.get("input_per_mtok"), rates.get("output_per_mtok")
    if in_rate is None or out_rate is None:
        return None, ""
    if in_rate == 0 and out_rate == 0:
        return 0.0, entry.get("source_url", "")
    if input_tokens is None or output_tokens is None:
        return None, ""
    cached_rate = rates.get("cached_input_per_mtok")
    cached = min(cached_tokens or 0, input_tokens) if cached_rate is not None else 0
    cost = ((input_tokens - cached) * in_rate + cached * (cached_rate or 0) + output_tokens * out_rate) / 1_000_000
    return round(cost, 8), entry.get("source_url", "")


async def record_usage(*, case_id: Optional[str], provider: str, model: str, operation: str,
                       input_tokens: Optional[int] = None, output_tokens: Optional[int] = None,
                       cached_tokens: Optional[int] = None, audio_input_seconds: Optional[float] = None,
                       audio_output_seconds: Optional[float] = None, duration_ms: Optional[int] = None,
                       queue_ms: Optional[int] = None, retries: int = 0,
                       measurement: Measurement = "actual", emit: bool = True) -> Optional[int]:
    """Store one usage row and emit usage.updated; returns the row id, or None when no store is available or the
    write failed."""
    try:
        from app.runtime import get_runtime
        store = get_runtime().store
        write = getattr(store, "_write", None)
        if write is None:  # test fakes without SQL
            return None
        cost, source = estimate_cost(provider, model, operation, input_tokens, output_tokens, cached_tokens)
        row_id = await write(
            "INSERT INTO usage_records (case_id, provider, model, operation, input_tokens, output_tokens, "
            "cached_tokens, audio_input_seconds, audio_output_seconds, duration_ms, queue_ms, retries, measurement, "
            "estimated_cost_usd, pricing_source, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (case_id, provider, model, operation, input_tokens, output_tokens, cached_tokens, audio_input_seconds,
             audio_output_seconds, duration_ms, queue_ms, retries, measurement, cost, source, utc_now()))
    except Exception:
        log.exception("usage record failed for %s/%s", provider, operation)
        return None
    if emit:
        from app.providers.cerebras import emit_event  # never raises
        await emit_event(case_id, "usage.updated", {
            "usage_id": row_id, "provider": provider, "model": model, "operation": operation,
            "input_tokens": input_tokens, "output_tokens": output_tokens, "cached_tokens": cached_tokens,
            "audio_input_seconds": audio_input_seconds, "audio_output_seconds": audio_output_seconds,
            "duration_ms": duration_ms, "queue_ms": queue_ms, "retries": retries, "measurement": measurement,
            "estimated_cost_usd": cost, "cost_is_estimate": True})
    return row_id


# ---------------------------------------------------------------- summaries
_SUM_FIELDS = ("input_tokens", "output_tokens", "cached_tokens", "audio_input_seconds", "audio_output_seconds",
               "duration_ms", "queue_ms", "estimated_cost_usd")


def _summary_sql(where: str) -> str:
    sums = ", ".join(f"SUM({f}) AS {f}, SUM({f} IS NULL) AS {f}_missing" for f in _SUM_FIELDS)
    return (f"SELECT provider, model, operation, COUNT(*) AS requests, SUM(retries) AS retries, "
            f"SUM(measurement = 'actual') AS measured, SUM(measurement = 'estimated') AS estimated, "
            f"SUM(measurement = 'unavailable') AS unavailable, {sums} "
            f"FROM usage_records {where} GROUP BY provider, model, operation ORDER BY provider, model, operation")


async def usage_summary(store, *, case_id: Optional[str] = None, since: Optional[str] = None,
                        until: Optional[str] = None) -> dict:
    """Usage per provider, model and operation for one case and/or a period [since, until) of ISO timestamps.
    A sum covers only the rows that reported the value; <field>_missing counts the rows that did not (a sum of
    known values is not a total when rows are missing). Costs are estimates (COST_LABEL)."""
    clauses, params = [], []
    if case_id is not None:
        clauses.append("case_id = ?")
        params.append(case_id)
    if since is not None:
        clauses.append("created_at >= ?")
        params.append(since)
    if until is not None:
        clauses.append("created_at < ?")
        params.append(until)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    groups = await store._all(_summary_sql(where), tuple(params))
    totals: dict = {"requests": 0, "retries": 0, "measured": 0, "estimated": 0, "unavailable": 0}
    for f in _SUM_FIELDS:
        known = [g[f] for g in groups if g[f] is not None]
        totals[f] = round(sum(known), 8) if known else None
        totals[f + "_missing"] = sum(g[f + "_missing"] or 0 for g in groups)
    for g in groups:
        for k in ("requests", "retries", "measured", "estimated", "unavailable"):
            totals[k] += g[k] or 0
    return {"case_id": case_id, "since": since, "until": until, "groups": groups, "totals": totals,
            "cost_label": COST_LABEL}


# ---------------------------------------------------------------- API (behind DASHBOARD_TOKEN, app/web/access.py)
router = APIRouter()


def _iso_or_422(name: str, value: Optional[str]) -> Optional[str]:
    """An ISO 8601 time as the UTC isoformat the store writes (no offset means UTC), so string order is time order."""
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{name} must be an ISO 8601 timestamp") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


@router.get("/api/v1/usage")
async def get_usage(case_id: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None) -> dict:
    """Provider usage for one case (case_id) and/or a period (since, until). Estimates only, never invoices."""
    from app.privacy import CASE_ID_RE
    from app.runtime import get_runtime
    if case_id is not None and not CASE_ID_RE.match(case_id):
        raise HTTPException(status_code=404, detail="case not found")
    return await usage_summary(get_runtime().store, case_id=case_id, since=_iso_or_422("since", since),
                               until=_iso_or_422("until", until))
