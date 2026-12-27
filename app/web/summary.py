"""GET /api/v1/dashboard: what the dashboard needs to open, in one request and a fixed number of queries.

Review P2: the old page load asked for 200 cases and then for each case on its own (201 requests) and dropped the
cases that failed without saying so. Now the list, the counts, the identifiers of the listed cases and the newest
messages come in one answer; a page loads the full record (messages, events, evidence) of one case only when it
is opened, and says so when that fails. GET /api/v1/dashboard?before=<updated_at>&before_id=<case id> of the
last case shown is the next page.

In live mode, totals exclude synthetic cases. The operator list includes all cases. The engagement figure replaces
"Scammer Minutes Wasted", which was the wall-clock time from first to last message and so counted the hours a
sender was away: sender_replies counts sender messages that answered a persona message in a suspected or confirmed case,
and reply_minutes adds up the time from each persona message to its answer, leaving out gaps longer than
REPLY_GAP_LIMIT_S. It is a lower bound on the time a sender spent on the conversation, not a count of money or
victims saved.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter

from app.models import utc_now
from app.runtime import get_runtime
from app.web.api import max_turns

router = APIRouter()

REPLY_GAP_LIMIT_S = 600  # a longer wait before the sender answers is not counted as time spent
FEED_LIMIT = 80
CHART_MINUTES = 60
CHART_LIMIT = 5000
DEFAULT_PAGE = 100
MAX_PAGE = 500

DEFINITIONS = {
    "confirmed_scams": "Confirmed fraud, excluding assistance. A legacy scam verdict alone is insufficient.",
    "suspected_scams": "Suspected fraud, excluding confirmed cases and assistance.",
    "unknown": "Unassessed cases outside assistance. Those with sender messages also need review.",
    "active_conversations": "All open cases, across assessments and assistance.",
    "closed_conversations": "All closed cases, across assessments and assistance.",
    "needs_review": "Cases with at least one sender message whose fraud assessment is unknown or needs_review "
                    "(no verdict yet, no detector answer, or conflicting verdicts), victim reports left out. The "
                    "persona only gives neutral replies in these cases; a person should look at them.",
    "not_scam": "Cases judged legitimate. They never take part in networks or suspect reports.",
    "victim_reports": "Assistance, including questions without a reported loss. Excluded from fraud totals.",
    "active_engagements": "Cases where the persona is still talking to a suspected or confirmed sender.",
    "identifiers_from_sender": "Identifiers in suspected or confirmed cases that the sender wrote in a message "
                               "(each linked to that message).",
    "model_only_suggestions": "Identifiers a model suggested that no sender message contains. Not evidence.",
    "sender_replies": "Sender messages that answered a persona message in a suspected or confirmed case.",
    "reply_minutes": "Time from each persona message to the sender's answer, summed, in suspected or confirmed cases. "
                     f"Waits over {REPLY_GAP_LIMIT_S // 60} minutes are left out. A lower bound on the sender's "
                     "time spent, not money or victims saved.",
    "undelivered_replies": "Persona replies the channel rejected or did not confirm.",
    "state_counts": "Cases per value of each session dimension (fraud assessment, conversation mode, interaction "
                    "type) in the current analytics scope. The legacy verdict is derived from the fraud assessment.",
}


def _store():
    return get_runtime().store


async def case_page(limit: int, before: Optional[tuple[str, str]]) -> dict:
    store = _store()
    rows = await store.case_rows(limit, before)
    intel = await store.intel_for_cases([r["id"] for r in rows])
    return {"cases": rows, "intel": intel, "limit": limit, "has_more": len(rows) == limit}


@router.get("/api/v1/dashboard")
async def dashboard(limit: int = DEFAULT_PAGE, before: str = "", before_id: str = "") -> dict:
    store = _store()
    limit = max(1, min(int(limit), MAX_PAGE))
    cursor = (before, before_id) if before and before_id else None
    live_only = get_runtime().settings.is_live
    totals = await store.dashboard_totals(REPLY_GAP_LIMIT_S, live_only=live_only)
    listed = totals.pop("listed_cases")
    totals["reply_minutes"] = round(totals.pop("reply_seconds") / 60.0, 1)
    since = (datetime.now(timezone.utc) - timedelta(minutes=CHART_MINUTES)).isoformat()
    page = await case_page(limit, cursor)
    return {
        "generated_at": utc_now(), "totals": totals, "definitions": DEFINITIONS, "total_cases": listed, "live_only": live_only,
        "reply_gap_limit_s": REPLY_GAP_LIMIT_S, "max_turns": max_turns(), **page,
        "state_counts": await store.state_counts(live_only=live_only) if hasattr(store, "state_counts") else {},
        "feed": await store.recent_messages(FEED_LIMIT),
        "scammer_times": await store.message_times("scammer", since, CHART_LIMIT, live_only=live_only),
    }
