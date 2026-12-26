"""Insights API: monthly and date-range statistics and campaign groups.

GET /api/v1/insights/monthly?month=YYYY-MM (default: the current month in India time)
GET /api/v1/insights/range?start=YYYY-MM-DD&end=YYYY-MM-DD (inclusive local dates, at most 366 days)
GET /api/v1/campaigns?start=YYYY-MM-DD&end=YYYY-MM-DD (both optional)
GET /api/v1/campaigns/{campaign_id}

Statistics take channel (call, telegram, sms, api or all; default call) and include_synthetic (default false). Bad
dates, months or channels answer 400. Every statistics response carries a "scope" note (app/stats.py) and every
campaign response a "note" that a group is a lead, not proof.

Behind DASHBOARD_TOKEN like the other /api/v1 case routes: app/web/access.py closes every path outside its open
prefixes, and these paths are not among them.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException

from app import campaigns, stats

router = APIRouter()


def _store():
    from app.runtime import get_runtime
    return get_runtime().store


@router.get("/api/v1/insights/monthly")
async def insights_monthly(month: Optional[str] = None, channel: str = "call",
                           include_synthetic: bool = False) -> dict:
    try:
        return await stats.monthly(_store(), month or stats.current_month(), channel=channel,
                                   include_synthetic=include_synthetic)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/api/v1/insights/range")
async def insights_range(start: Optional[str] = None, end: Optional[str] = None, channel: str = "call",
                         include_synthetic: bool = False) -> dict:
    if not start or not end:
        raise HTTPException(status_code=400, detail="start and end are required (YYYY-MM-DD)")
    try:
        return await stats.date_range(_store(), start, end, channel=channel, include_synthetic=include_synthetic)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/api/v1/campaigns")
async def list_campaign_groups(start: Optional[str] = None, end: Optional[str] = None, limit: int = 100) -> dict:
    lo = hi = None
    if start or end:
        if not (start and end):
            raise HTTPException(status_code=400, detail="give both start and end (YYYY-MM-DD) or neither")
        try:
            lo, hi = stats.date_window(start, end)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    rows = await campaigns.list_campaigns(_store(), lo, hi, limit=max(1, min(int(limit), 500)))
    return {"campaigns": rows, "start": start, "end": end, "timezone": stats.TIMEZONE,
            "threshold": campaigns.JOIN_THRESHOLD, "note": campaigns.LEAD_NOTE}


@router.get("/api/v1/campaigns/{campaign_id}")
async def get_campaign_group(campaign_id: str) -> dict:
    detail = await campaigns.campaign_detail(_store(), campaign_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="campaign not found")
    return detail
