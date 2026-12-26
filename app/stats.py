"""Monthly and date-range statistics over the calls this deployment processed, with Asia/Kolkata day boundaries.

cases.created_at is stored as a UTC ISO timestamp. A period is a half-open UTC interval [start, end) computed from
local midnights in Asia/Kolkata, and every row is compared as a parsed datetime (not as a string), so
2026-11-30T18:29:59Z is still 30 November in India and 2026-11-30T18:30:00Z is 1 December.

Counts describe this system's own records and labels: interaction type and commercial intent from the local
classifier (app/detection/automation.py), fraud figures from this system's assessments. They are not ground truth,
not all calls to a phone number and not population statistics; every response says so in "scope". Synthetic cases
(cases.synthetic = 1) are left out unless include_synthetic is set, and their number is always reported.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Any, Optional

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    IST: tzinfo = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:  # no tz database on the host: India has had no DST since 1945
    IST = timezone(timedelta(hours=5, minutes=30), "IST")

TIMEZONE = "Asia/Kolkata"
MAX_RANGE_DAYS = 366
TOP_CAMPAIGNS = 5
CHANNELS = ("call", "telegram", "sms", "api", "all")
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SCOPE = ("Counts cover only the conversations this deployment processed and stored (calls by default). They are not "
         "all calls to a phone number and not population statistics. Interaction type and commercial intent come "
         "from a local text classifier and fraud figures from this system's own assessments; neither is ground truth.")
SYNTHETIC_NOTE = "Synthetic cases (demo and test data, cases.synthetic = 1)."
DEFINITIONS = {
    "observed": "Cases of the selected channel created in the period.",
    "human": "Classified as a live person throughout.",
    "automated": "Classified as automated throughout (prerecorded, IVR, marketing or transactional).",
    "mixed": "An automated part and a live part in one session.",
    "unknown_interaction": "Not enough evidence to classify.",
    "promotional": "Commercial intent promotional (offers, loans, cards, property).",
    "transactional": "Commercial intent transactional (deliveries, alerts, reminders).",
    "suspected_fraud": "Fraud assessment suspected or confirmed. Independent of the interaction type.",
    "legitimate": "Fraud assessment legitimate.",
    "needs_review": "Fraud assessment needs_review.",
}
METRICS = tuple(DEFINITIONS)
INTERACTION_TYPES = ("human", "automated", "mixed", "unknown")
AUTOMATION_KINDS = ("unknown", "none", "prerecorded", "ivr", "marketing", "transactional")
COMMERCIAL_INTENTS = ("unknown", "promotional", "transactional", "service", "other", "none")
FRAUD_ASSESSMENTS = ("unknown", "suspected", "confirmed", "legitimate", "needs_review")


def parse_utc(ts: Any) -> Optional[datetime]:
    """A stored timestamp as an aware UTC datetime (naive values are taken as UTC); None when unreadable."""
    if not isinstance(ts, str) or not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.strip())
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _local_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0, 0), tzinfo=IST).astimezone(timezone.utc)


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return _local_midnight(first), _local_midnight(nxt)


def month_window(month: str) -> tuple[datetime, datetime]:
    """YYYY-MM in India time as a UTC [start, end) pair. ValueError on bad input."""
    m = _MONTH_RE.match(month or "")
    if not m or not (2000 <= int(m.group(1)) <= 9998) or not (1 <= int(m.group(2)) <= 12):
        raise ValueError("month must be YYYY-MM (year 2000 to 9998)")
    return _month_bounds(int(m.group(1)), int(m.group(2)))


def parse_day(value: str, name: str) -> date:
    if not _DATE_RE.match(value or ""):
        raise ValueError(f"{name} must be YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} must be a valid date") from None


def date_window(start: str, end: str) -> tuple[datetime, datetime]:
    """Inclusive local dates YYYY-MM-DD as a UTC [start, end) pair. ValueError on bad input."""
    first, last = parse_day(start, "start"), parse_day(end, "end")
    if last < first:
        raise ValueError("end must not be before start")
    if (last - first).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"a range covers at most {MAX_RANGE_DAYS} days")
    if last >= date(9999, 12, 31):
        raise ValueError("end is out of range")
    return _local_midnight(first), _local_midnight(last + timedelta(days=1))


def current_month() -> str:
    return datetime.now(IST).strftime("%Y-%m")


def previous_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    return f"{year - (mon == 1):04d}-{(mon - 2) % 12 + 1:02d}"


async def case_rows(store: Any, start: datetime, end: datetime, channel: str = "call") -> list[dict]:
    """Cases created in [start, end): a coarse string prefilter in SQL (one day of slack on each side, so any
    stored offset or format still falls inside), then an exact comparison on parsed times."""
    if channel not in CHANNELS:
        raise ValueError("channel must be one of " + ", ".join(CHANNELS))
    lo, hi = (start - timedelta(days=1)).date().isoformat(), (end + timedelta(days=2)).date().isoformat()
    sql = ("SELECT id, channel, created_at, interaction_type, automation_kind, commercial_intent, fraud_assessment, "
           "synthetic FROM cases WHERE created_at >= ? AND created_at < ?")
    params: tuple = (lo, hi)
    if channel != "all":
        sql += " AND channel = ?"
        params += (channel,)
    rows = await store._all(sql, params)
    out = []
    for r in rows:
        dt = parse_utc(r.get("created_at"))
        if dt is not None and start <= dt < end:
            out.append(r)
    return out


def _tally(rows: list[dict], field: str, values: tuple[str, ...]) -> dict[str, int]:
    counts = dict.fromkeys(values, 0)
    for r in rows:
        v = r.get(field) or "unknown"
        counts[v] = counts.get(v, 0) + 1
    return counts


def totals(rows: list[dict]) -> dict[str, int]:
    inter = _tally(rows, "interaction_type", INTERACTION_TYPES)
    intent = _tally(rows, "commercial_intent", COMMERCIAL_INTENTS)
    fraud = _tally(rows, "fraud_assessment", FRAUD_ASSESSMENTS)
    return {"observed": len(rows), "human": inter["human"], "automated": inter["automated"],
            "mixed": inter["mixed"], "unknown_interaction": inter["unknown"],
            "promotional": intent["promotional"], "transactional": intent["transactional"],
            "suspected_fraud": fraud["suspected"] + fraud["confirmed"], "legitimate": fraud["legitimate"],
            "needs_review": fraud["needs_review"]}


async def top_campaigns(store: Any, case_ids: list[str], limit: int = TOP_CAMPAIGNS) -> list[dict]:
    """Campaign groups with the most members among these cases (content similarity: a lead, not proof)."""
    from app.campaigns import SCOPED_GROUPS
    counts: dict[str, int] = {}
    labels: dict[str, str] = {}
    for i in range(0, len(case_ids), 500):
        chunk = case_ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        rows = await store._all(
            f"SELECT m.campaign_id, g.label FROM campaign_members m JOIN campaigns g ON g.id = m.campaign_id "
            f"JOIN ({SCOPED_GROUPS}) scopes ON scopes.campaign_id=m.campaign_id WHERE m.case_id IN ({marks})", tuple(chunk))
        for r in rows:
            counts[r["campaign_id"]] = counts.get(r["campaign_id"], 0) + 1
            labels[r["campaign_id"]] = r["label"]
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [{"campaign_id": cid, "label": labels[cid], "calls": n} for cid, n in ranked]


async def period_stats(store: Any, start: datetime, end: datetime, *, channel: str = "call",
                       include_synthetic: bool = False) -> dict:
    rows = await case_rows(store, start, end, channel)
    synthetic = [r for r in rows if r.get("synthetic")]
    counted = rows if include_synthetic else [r for r in rows if not r.get("synthetic")]
    return {
        "scope": SCOPE,
        "timezone": TIMEZONE,
        "channel": channel,
        "period": {"start_utc": start.isoformat(), "end_utc_exclusive": end.isoformat(),
                   "start_local": start.astimezone(IST).date().isoformat(),
                   "end_local": (end.astimezone(IST) - timedelta(days=1)).date().isoformat()},
        "synthetic": {"included": include_synthetic, "count": len(synthetic), "note": SYNTHETIC_NOTE + (
            " Included in the totals." if include_synthetic else " Left out of the totals.")},
        "totals": totals(counted),
        "breakdown": {"interaction_type": _tally(counted, "interaction_type", INTERACTION_TYPES),
                      "automation_kind": _tally(counted, "automation_kind", AUTOMATION_KINDS),
                      "commercial_intent": _tally(counted, "commercial_intent", COMMERCIAL_INTENTS),
                      "fraud_assessment": _tally(counted, "fraud_assessment", FRAUD_ASSESSMENTS)},
        "top_campaigns": await top_campaigns(store, [r["id"] for r in counted]),
        "definitions": DEFINITIONS,
    }


def _change(current: dict[str, int], previous: dict[str, int]) -> dict[str, dict]:
    out = {}
    for k in METRICS:
        cur, prev = current.get(k, 0), previous.get(k, 0)
        out[k] = {"current": cur, "previous": prev, "change": cur - prev,
                  "change_pct": round(100.0 * (cur - prev) / prev, 1) if prev else None}
    return out


async def monthly(store: Any, month: str, *, channel: str = "call", include_synthetic: bool = False) -> dict:
    """Statistics for one month (YYYY-MM, India time) with the change from the month before. change_pct is None
    when the previous month had none."""
    start, end = month_window(month)
    before = previous_month(month)
    body = await period_stats(store, start, end, channel=channel, include_synthetic=include_synthetic)
    p_start, p_end = _month_bounds(int(before[:4]), int(before[5:7]))
    prev_rows = await case_rows(store, p_start, p_end, channel)
    if not include_synthetic:
        prev_rows = [r for r in prev_rows if not r.get("synthetic")]
    prev_totals = totals(prev_rows)
    return {"month": month, "previous_month": before, **body, "previous_totals": prev_totals,
            "month_over_month": _change(body["totals"], prev_totals)}


async def date_range(store: Any, start: str, end: str, *, channel: str = "call",
                     include_synthetic: bool = False) -> dict:
    """Statistics for inclusive local dates YYYY-MM-DD (India time), at most MAX_RANGE_DAYS days."""
    lo, hi = date_window(start, end)
    return {"start": start, "end": end,
            **await period_stats(store, lo, hi, channel=channel, include_synthetic=include_synthetic)}
