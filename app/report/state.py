"""The report is current only for the committed inputs on which it was written."""
import hashlib
import json

from app.evidence import list_evidence_reviews


async def revision(store, case: dict, messages: list[dict], intel: list[dict]) -> str:
    """Exclude report-generated summaries, clock ticks, delivery receipts and unrelated service events."""
    cid = case["id"]
    fields = ("id", "channel", "fraud_assessment", "verdict", "scam_type", "review_status", "status",
              "interaction_type", "commercial_intent", "automation_kind", "victim_report", "assistance_kind")
    data = {
        "case": [case.get(k) for k in fields],
        "transcript": [[m.get(k) for k in ("id", "role", "text", "ts")] for m in messages],
        "intel": [[i.get(k) for k in ("id", "kind", "value", "message_id", "grounded", "role")] for i in intel],
        "reviews": await store.list_reviews(cid) if hasattr(store, "list_reviews") else [],
        "evidence_reviews": await list_evidence_reviews(store, cid),
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def report_state(events: list, current: str, running: bool) -> dict:
    """Replay report events by persisted id. A repeated old success cannot clear a later failure."""
    report, generated, failure, generating = None, None, "", False
    for event in events:
        if event.type != "case.summary":
            continue
        d = event.data or {}
        item = d.get("report")
        if item:
            if isinstance(item, str):
                item = {"summary": item}
            if report and report.get("version") and (item.get("version") or 0) <= report["version"]:
                continue
            report, generated, failure, generating = item, event.ts, "", False
        elif d.get("report_error"):
            failure, generating = d["report_error"], False
        elif d.get("report_status") == "generating":
            failure, generating = "", True
    if generating and not running:
        generating, failure = False, "interrupted"
    if generating:
        status = "generating"
    elif report:
        # Pre-migration reports without a revision cannot be certified current.
        status = "available" if not failure and report.get("input_revision") == current else "outdated"
    else:
        status = "failed" if failure else "not_generated"
    error = None
    if failure:
        error = "The latest report could not be generated." if report else "Report generation failed."
    return {"status": status, "report": report, "generated_at": generated, "error": error,
            "error_code": failure, "revision": current}


async def load_state(store, case, messages, intel, events):
    from app.report import _running
    return report_state(events, await revision(store, case, messages, intel), case["id"] in _running)
