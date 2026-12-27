"""Dashboard JSON API: GET /api/v1/cases and GET /api/v1/cases/{id}. Login cookie required. Track C, commit 18.

v3 (additive): every case object carries its session dimensions (interaction_type, automation_kind,
commercial_intent, fraud_assessment, conversation_mode, transport_status, decision_revision) as stored, and the case
detail adds "state", the same snapshot the case.state events carry. GET /api/v1/cases/{id}/state gives the
snapshot with the transition history; GET /api/v1/sessions/active lists the open sessions with their dimensions."""
from __future__ import annotations

import asyncio
import re
from typing import Optional
from weakref import WeakValueDictionary

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.evidence import intel_with_source

router = APIRouter()

CASE_ID_RE = re.compile(r"^c_[0-9a-f]{12}$")
CASE_EVENT_LIMIT = 2000


def max_turns() -> int:
    from app.runtime import get_runtime
    return getattr(get_runtime().settings, "max_turns", 20)


def _store():
    from app.runtime import get_runtime
    return get_runtime().store


async def load_case(case_id: str) -> dict:
    if not CASE_ID_RE.match(case_id or ""):
        raise HTTPException(status_code=404, detail="case not found")
    case = await _store().get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="case not found")
    return case


async def case_events(case_id: str, limit: int = CASE_EVENT_LIMIT) -> list:
    store = _store()
    if hasattr(store, "events_for_case"):
        from app.report.state import material_events
        return await material_events(store, case_id, limit)
    out, cursor = [], 0  # fallback scan for stores without the per-case query
    while True:
        batch = await store.events_after(cursor, 1000)
        out.extend(e for e in batch if e.case_id == case_id)
        if len(batch) < 1000:
            return out[-limit:]
        cursor = batch[-1].id


async def case_detail(case_id: str) -> dict:
    from app.report.state import snapshot
    async with snapshot(_store()):
        return await _case_detail(case_id)


async def _case_detail(case_id: str) -> dict:
    store = _store()
    case = await load_case(case_id)
    events = await case_events(case_id)
    messages = await store.list_messages(case_id)
    from app.evidence import annotate_intel, build_records, check_amounts, list_evidence_reviews
    from app.report.state import load_state
    intel = intel_with_source(check_amounts(await store.list_intel(case_id), messages), events)
    from app.related import related
    leads = await related(store, case)
    report = await load_state(store, case, messages, intel, events, leads=leads)
    item_reviews = await list_evidence_reviews(store, case_id)
    records = build_records(case, messages, intel, item_reviews)
    intel = annotate_intel(intel, records)
    evidence = await store.list_evidence(case_id) if hasattr(store, "list_evidence") else []
    reviews = await store.list_reviews(case_id) if hasattr(store, "list_reviews") else []
    if case["channel"] in ("sms", "telegram", "call"):
        from app.report.channels import channel_stats
        case["communication_stats"] = await channel_stats(store, case, messages)
    from app.orchestrator.intent import project
    from app.report.analytics import assess
    purpose = project(case, messages, events)
    checklist, analytics = assess(case, messages, records, purpose, leads)
    turns = sum(1 for m in messages if m.get("role") == "scammer")
    return {
        "related": leads, "analytics": analytics,
        "participant": purpose, "checklist": checklist,
        "case": case, "messages": messages, "intel": intel, "evidence": evidence, "reviews": reviews,
        "events": [e.model_dump() for e in events], "turns": turns, "max_turns": max_turns(),
        "state": case_state(case), "report_state": report,
        "evidence_records": records, "item_reviews": item_reviews,
    }


def case_state(case: dict) -> dict:
    """The committed session snapshot of a stored case (the "state" of a case.state event)."""
    from app.orchestrator.session import snapshot_from_row
    snap = snapshot_from_row(case)
    live = _live_state(case["id"])
    if live is not None:  # the latest segment of a live call is known only in memory
        snap = snap.with_(current_interaction=live.snap.current_interaction)
    return snap.as_dict()


def _live_state(case_id: str):
    from app.orchestrator.state import _states
    return _states.get(case_id)


@router.get("/api/v1/cases")
async def list_cases(channel: Optional[str] = None, limit: int = 100, with_evidence: bool = False) -> dict:
    store = _store()
    limit = max(1, min(int(limit), 500))
    rows = await store.list_cases(limit)
    if channel:
        wanted = {c.strip() for c in channel.split(",") if c.strip()}
        rows = [r for r in rows if r.get("channel") in wanted]
    for r in rows:
        r["turns"] = await store.count_messages(r["id"], "scammer")
        if with_evidence:
            r["evidence"] = await store.list_evidence(r["id"])
    return {"cases": rows, "max_turns": max_turns()}


@router.get("/api/v1/cases/{case_id}")
async def get_case(case_id: str) -> dict:
    return await case_detail(case_id)


@router.get("/api/v1/cases/{case_id}/state")
async def get_case_state(case_id: str, limit: int = 1000) -> dict:
    """All dimensions, the decision revision and the transition history of one case."""
    case = await load_case(case_id)
    store = _store()
    rows = await store.list_transitions(case_id, max(1, min(int(limit), 5000))) \
        if hasattr(store, "list_transitions") else []
    return {"case_id": case_id, "channel": case.get("channel"), "revision": int(case.get("decision_revision") or 0),
            "state": case_state(case), "live": _live_state(case_id) is not None,
            "transitions": [{k: r[k] for k in ("revision", "dimension", "from_value", "to_value", "reason_code",
                                               "explanation", "source", "created_at")} for r in rows]}


@router.get("/api/v1/sessions/active")
async def active_sessions(limit: int = 200, live_only: bool = False) -> dict:
    """Sessions whose conversation is not closed, newest first, with their dimensions. live: this process holds
    the session (a call in progress or a chat turned recently); live_only=true lists only those."""
    store = _store()
    rows = await store.open_cases(max(1, min(int(limit), 1000))) if hasattr(store, "open_cases") else []
    from app.orchestrator.state import _call_listeners
    out = []
    for case in rows:
        live = _live_state(case["id"]) is not None
        if live_only and not live:
            continue
        out.append({"case_id": case["id"], "channel": case.get("channel"), "updated_at": case.get("updated_at"),
                    "revision": int(case.get("decision_revision") or 0), "state": case_state(case), "live": live,
                    "call_listeners": len(_call_listeners.get(case["id"], ()))})
    return {"sessions": out, "count": len(out)}


class ReviewIn(BaseModel):
    decision: str = Field(description="confirmed_scam, not_scam or needs_more_info")
    note: str = Field(default="", max_length=2000)
    reviewer: str = Field(default="", max_length=80)
    loss_claim_by_sender: bool = Field(
        default=False, description="with confirmed_scam only: the sender's loss claim was their own trick, so a "
                                   "victim report is cleared and the sender is treated as the suspect. Without it a "
                                   "confirmed victim report stays a victim report.")


@router.post("/api/v1/cases/{case_id}/review")
async def review_case(case_id: str, body: ReviewIn) -> dict:
    """Record a person's decision on a case and apply it (app.orchestrator.apply_review). Behind DASHBOARD_TOKEN
    like the rest of the dashboard API."""
    from app.orchestrator import REVIEW_DECISIONS, apply_review
    await load_case(case_id)
    if body.decision not in REVIEW_DECISIONS:
        raise HTTPException(status_code=422, detail="decision must be one of " + ", ".join(REVIEW_DECISIONS))
    if body.loss_claim_by_sender and body.decision != "confirmed_scam":
        raise HTTPException(status_code=422, detail="loss_claim_by_sender goes only with confirmed_scam")
    row = await apply_review(case_id, body.decision, body.note.strip(), body.reviewer.strip(),
                             loss_claim_by_sender=body.loss_claim_by_sender)
    return {"review": row, "case": await _store().get_case(case_id)}


@router.post("/api/v1/cases/{case_id}/finish")
async def finish_case(case_id: str) -> dict:
    from app.orchestrator import finish_investigation
    await load_case(case_id)
    try:
        return {"case": await finish_investigation(case_id)}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Could not finish this case. Please retry.") from exc


_manual_reports: dict[str, asyncio.Task] = {}


async def _generate_report(case_id: str) -> dict:
    from app.report import _running, write_case_report
    try:
        if case_id not in _running:
            await write_case_report(case_id)
        return (await case_detail(case_id))["report_state"]
    finally:
        _manual_reports.pop(case_id, None)


class ReportRequest(BaseModel):
    revision: Optional[str] = Field(default=None, max_length=64)


@router.post("/api/v1/cases/{case_id}/report/regenerate")
async def regenerate_report(case_id: str, body: Optional[ReportRequest] = None) -> dict:
    """Manual generation shares the completion pipeline. Concurrent clicks await the same attempt."""
    state = (await case_detail(case_id))["report_state"]
    if body and body.revision and body.revision != state["revision"]:
        raise HTTPException(status_code=409, detail="The case changed. Refresh before generating a report.")
    if case_id not in _manual_reports:
        _manual_reports[case_id] = asyncio.create_task(_generate_report(case_id))
    return {"report_state": await asyncio.shield(_manual_reports[case_id])}


class EvidenceReviewIn(BaseModel):
    kind: str = Field(max_length=40, description="intel kind of the record, as listed in the case's intel")
    value: str = Field(max_length=500, description="the identifier as recorded (any duplicate of it works)")
    decision: str = Field(description="confirmed, rejected, corrected or cleared")
    corrected_value: str | None = Field(default=None, min_length=1, max_length=500)
    source_message_id: int | None = Field(default=None, gt=0)
    expected_revision: int | None = Field(default=None, ge=0)
    note: str = Field(default="", max_length=2000)
    reviewer: str = Field(default="", max_length=80)


_review_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


@router.post("/api/v1/cases/{case_id}/evidence/review")
async def review_evidence_item(case_id: str, body: EvidenceReviewIn) -> dict:
    async with _review_locks.setdefault(case_id, asyncio.Lock()):
        return await _review_item(case_id, body)


async def _review_item(case_id: str, body: EvidenceReviewIn) -> dict:
    """A person's decision on one identifier of a case (app.evidence.review_evidence): confirmed (it is in the
    transcript as recorded) or rejected (not evidence; left out of suspect fields and networks). Only an identifier
    the case actually has can be reviewed. The latest decision for a record wins; the next evidence package shows it.
    Each decision also writes an audit_log record (reviewer, decision, kind; not the value or the note)."""
    from app.evidence import EVIDENCE_DECISIONS, list_evidence_reviews, record_key, review_evidence
    from app.privacy import audit
    from app.models import Event
    from app.runtime import get_runtime
    from app.evidence import confirmable
    detail = await case_detail(case_id)
    if body.decision not in EVIDENCE_DECISIONS:
        raise HTTPException(status_code=422, detail="decision must be one of " + ", ".join(EVIDENCE_DECISIONS))
    key = record_key(body.kind, body.value)
    store = _store()
    record = next((r for r in detail["evidence_records"] if (r["kind"], r["norm"]) == key and r["intel_ids"]), None)
    if not record:
        raise HTTPException(status_code=404, detail="no such identifier in this case")
    if body.decision == "confirmed" and not confirmable(record):
        raise HTTPException(status_code=422, detail="Confirmation requires a supported transcript reference.")
    history = detail["item_reviews"]
    last = next((r for r in reversed(history) if (r["kind"], r["norm"]) == key), None)
    from app.privacy import redact_text
    actor = redact_text(body.reviewer.strip(), keep_last=0)
    note = redact_text(body.note.strip(), keep_last=0)
    replacement = None
    reference = record["message_id"] if body.decision == "confirmed" else None
    if body.decision == "corrected":
        substitute = record_key(body.kind, body.corrected_value or "")
        # Point at an independently supported value. Never turn reviewer text into intel.
        candidate = next((r for r in detail["evidence_records"] if (r["kind"], r["norm"]) == substitute), None)
        if not candidate or substitute == key or not candidate["intel_ids"] or not confirmable(candidate) or (
                candidate["category"] in ("rejected", "unverified")):
            raise HTTPException(422, "Select a different supported value in this investigation.")
        replacement, reference = candidate["value"], candidate["message_id"]
    elif body.corrected_value is not None:
        raise HTTPException(422, "Unexpected replacement.")
    if body.source_message_id is not None and body.source_message_id != reference:
        raise HTTPException(422, "The selected source does not support this decision.")
    signature = body.decision, actor, note
    if (last and (last["decision"], last["reviewer"], last["note"]) == signature
            and last["corrected_value"] == replacement and last["source_message_id"] == reference):
        return {"review": last, "item_reviews": history}
    if body.expected_revision is not None and body.expected_revision != record["revision"]:
        raise HTTPException(409, "This observation changed. Reload the review before saving.")
    if body.decision == "cleared" and not last:
        raise HTTPException(422, "There is no decision to clear.")
    row = await review_evidence(store, case_id, body.kind, record["value"], *signature,
                                source_message_id=reference, corrected_value=replacement)
    await get_runtime().bus.emit(Event(type="evidence.reviewed", case_id=case_id, channel=detail["case"]["channel"],
                                       data={"review_id": row["id"], "decision": body.decision, "kind": key[0]}))
    await audit(store, "evidence.reviewed", case_id, actor=actor,
                detail={"decision": body.decision, "kind": key[0], "note_given": bool(body.note.strip()),
                        "review_id": (row or {}).get("id")})
    return {"review": row, "item_reviews": await list_evidence_reviews(store, case_id)}


@router.get("/api/networks")
async def list_networks() -> list:
    """Scammer networks: cases sharing an identical normalised identifier, grouped with union-find."""
    from app.networks import compute_networks
    return await compute_networks(_store())
