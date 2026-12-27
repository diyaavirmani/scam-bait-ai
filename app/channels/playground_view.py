"""Project a committed investigation into the limited public playground contract."""
from __future__ import annotations

from datetime import datetime

from app.channels.decision import describe_decision
from app.privacy import redact_text
from app.runtime import get_runtime
from app.web import api


def provider() -> str:
    rt = get_runtime()
    if rt.settings.offline_demo or getattr(rt.cerebras, "simulated", False):
        return "simulated"
    health = rt.health.snapshot(rt.settings)
    primary, secondary = health["cerebras"], health["openai"]
    if (primary["state"] == secondary["state"] == "healthy" and primary.get("operation") != "startup"
            and secondary["decisions_state"] not in ("unavailable", "stale")):
        return "live"
    return "limited"


def masked(text: str) -> str:
    # The preview may come back in an import. Avoid nesting the email mask on each pass.
    return redact_text(text, keep_last=0).replace("<id@redacted>", "[redacted]")


def summary(row: dict) -> dict:
    keys = ("id", "mode", "status", "created_at", "turns", "fraud_assessment")
    return {**{k: row[k] for k in keys}, "scenario": row["scenario"] or None, "victim_report": bool(row["victim_report"])}


_EXPLANATIONS = {
    "protected_sender": "The sender appears to need help. Suspect attribution is paused.",
    "human_decision": "A reviewer recorded a decision.",
    "detector_timeout": "An assessment timed out. The conversation needs review.",
    "detector_unavailable": "The assessment could not be completed.",
    "provider_disagreement": "The two model assessments disagree.",
    "insufficient_context": "There is too little context to assess this conversation.",
    "conflicting_context": "The conversation contains conflicting signals.",
    "no_scores": "No comparable model scores are available yet.",
    "provisional": "An initial estimate is available. The final check is pending.",
    "uncertain_band": "The current assessment is close to the decision threshold.",
    "one_strong_score": "One model gives strong support for this assessment.",
    "strong_agreement": "Both models give strong support for this assessment.",
}

_LABELS = {
    "message.received": "Incoming message recorded",
    "interaction.classified": "Interaction assessed",
    "scam.detected": "Detector assessment recorded",
    "intel.extracted": "Evidence recorded",
    "persona.reply": "Reply generated",
    "task.retrying": "Provider retry recorded",
    "case.reviewed": "Case reviewed",
    "evidence.reviewed": "Evidence reviewed",
}


def _activity(events: list[dict]) -> tuple[list, dict, dict]:
    timeline, sources, latest = [], {}, {}
    mode = ""
    for event in events:
        kind, data = event["type"], event["data"]
        mid = data.get("message_id")
        label = _LABELS.get(kind)
        if kind == "case.state":
            if data["dimension"] == "mode":
                mode = data["to"]
            label = f'{data["dimension"].capitalize()} changed to {data["to"]}'.replace("_", " ")
        elif kind == "scam.detected":
            latest = data
        elif kind == "persona.reply":
            if data.get("mode") == "guidance":
                sources[mid], label = "guidance", "Safety guidance prepared"
            elif data.get("mode") == "clarification" or mode == "clarification":
                sources[mid], label = "clarification", "Clarification prepared"
        elif kind == "case.summary":
            if data.get("report"):
                label = "Report generated"
            elif data.get("report_status") == "generating":
                label = "Report generation started"
            elif data.get("report_error"):
                label = "Report generation failed"
            elif data.get("final"):
                label = "Investigation completed"
        if label and event.get("id") is not None:
            timeline.append({"id": event["id"], "type": kind, "ts": event["ts"],
                             "label": label, "message_id": mid})
    return timeline, sources, latest


def _observation(row: dict, sources: dict) -> dict:
    provenance = "imported" if row["provenance"] == "imported" else sources.get(row["id"], "live")
    return {"id": row["id"], "role": "sender" if row["role"] == "scammer" else "assistant",
            "text": masked(row["text"]), "ts": row["ts"], "source_timestamp": row["source_timestamp"],
            "provenance": provenance, "delivery": row["delivery"]}


def _evidence(row: dict, history: list[dict]) -> dict:
    from app.evidence import confirmable
    return {"item_id": next(iter(row["intel_ids"]), None), "revision": row["revision"],
            "transcription_only": row.get("transcription_only", False),
            "confirmable": confirmable(row), "decision": (row["review"] or {}).get("decision"),
            "reviews": [{"decision": r["decision"], "at": r["created_at"]}
                        for r in history if (r["kind"], r["norm"]) == (row["kind"], row["norm"])],
            **{k: row[k] for k in ("kind", "role", "category", "method", "suspect", "message_id")},
            "value": masked(row["value"]), "superseded_by": masked(row["superseded_by"]) or None,
            "sources": [{"message_id": s["message_id"]} for s in row["sources"]]}


def public_version(report: dict) -> dict:
    # The structured sections are deterministic and contain only classifications, amounts,
    # counts and references scoped to this visitor. Never expose raw report events or file paths.
    return {**{k: report[k] for k in ("version", "generated_by", "participant", "checklist", "analytics")
               if k in report},
            "key_points": [masked(p) for p in report.get("key_points") or []],
            **{k: masked(report.get(k) or "") for k in
               ("summary", "risk", "recommended_action", "modus_operandi")}}


def public_report(state: dict) -> dict:
    out = {k: state[k] for k in ("status", "generated_at", "error")}
    if state["report"] and state["status"] == "available":
        out["report"] = public_version(state["report"])
    out["versions"] = [{"report": public_version(v["report"]), "generated_at": v["generated_at"]}
                       for v in state.get("versions", [])]
    return out


async def case_snapshot(owned: dict) -> dict:
    detail = await api.case_detail(owned["id"])
    case = detail["case"]
    completed = case["completed_at"]
    duration = None
    if completed:
        elapsed = datetime.fromisoformat(completed) - datetime.fromisoformat(case["created_at"])
        duration = max(0, int(elapsed.total_seconds()))
    timeline, sources, latest = _activity(detail["events"])
    decision = describe_decision(case, latest)
    fields = ("completion_reason", "completed_at", "interaction_type", "conversation_mode",
              "assistance_kind", "scam_type")
    explanation = _EXPLANATIONS.get(decision.reason, "The assessment needs more information.")
    if latest.get("decided_by") == "offline_rules" and decision.reason == "no_scores":
        explanation = "Local rules assessed the sender’s messages. No model score is available."
    if provider() == "simulated" and decision.reason in {"one_strong_score", "strong_agreement"}:
        explanation = "This estimate comes from a local simulation. Check the supporting messages."
    return {
        "case": {**summary({**owned, **case, "turns": detail["turns"]}), **{k: case[k] for k in fields},
                 "step": owned["step"], "duration_seconds": duration},
        "related": detail["related"],
        "provider": provider(), "participant": detail["participant"], "checklist": detail["checklist"],
        "decision": {"confidence": decision.confidence, "reason": decision.reason, "uncertain": decision.uncertain,
                     "explanation": explanation},
        "messages": [_observation(m, sources) for m in detail["messages"]],
        "evidence": [_evidence(r, detail["item_reviews"]) for r in detail["evidence_records"]],
        "activity": timeline, "report_state": public_report(detail["report_state"]),
    }
