"""Per-case session state machine: which value of each dimension may follow which, and under what conditions.

Pure functions, no I/O. app.orchestrator commits what this module allows in one store transaction together with the
legacy columns (cases.verdict, cases.status) and emits case.state only after that transaction committed.

Dimensions (app/domain.py): transport (calls only; "" for chat), interaction, fraud, commercial, mode, review. A
change that the table or its guard does not allow is rejected with reason code invalid_transition and never
applied. Rules in short:

- mode: closed is terminal. assistance can be entered from any open mode and is sticky: only closed follows it,
  except that a reviewer who confirms the scam and finds the loss claim was the sender's own trick (which clears
  the victim report) moves it back to neutral.
  persona only from neutral or clarification, and only while fraud is suspected or confirmed, the case is not a
  victim report, no reviewer rejected it and the current segment is not automated.
- fraud: confirmed is set and left by a reviewer only. A detector cannot change fraud once a reviewer decided.
  legitimate -> suspected needs a detector final verdict. Nothing goes back to unknown.
- review: changed by a reviewer only; a decision can be changed, never unset.
- interaction / commercial: classifier only; never back to unknown; mixed is the last interaction label.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Optional

from app.domain import (COMMERCIAL_INTENTS, CONVERSATION_MODES, REVIEW_DECISION_TO_STATE, REVIEW_STATES,
                        legacy_verdict)

DIMENSIONS: tuple[str, ...] = ("transport", "interaction", "fraud", "commercial", "mode", "review")
ENGAGEABLE_FRAUD = ("suspected", "confirmed")
REVIEW_STATE_TO_DECISION = {v: k for k, v in REVIEW_DECISION_TO_STATE.items()}

TRANSPORT: dict[str, frozenset] = {
    "": frozenset({"created", "connecting", "live", "ended", "failed"}),
    "created": frozenset({"connecting", "live", "ended", "failed"}),
    "connecting": frozenset({"live", "ended", "failed"}),
    "live": frozenset({"disconnecting", "ended", "failed"}),
    "disconnecting": frozenset({"ended", "failed"}),
    "ended": frozenset(),
    "failed": frozenset(),
}
INTERACTION: dict[str, frozenset] = {
    "unknown": frozenset({"human", "automated", "mixed"}),
    "human": frozenset({"automated", "mixed"}),
    "automated": frozenset({"human", "mixed"}),
    "mixed": frozenset(),
}
COMMERCIAL: dict[str, frozenset] = {v: frozenset(set(COMMERCIAL_INTENTS) - {v, "unknown"}) for v in COMMERCIAL_INTENTS}
FRAUD: dict[str, frozenset] = {
    "unknown": frozenset({"suspected", "legitimate", "needs_review", "confirmed"}),
    "suspected": frozenset({"legitimate", "needs_review", "confirmed"}),
    "legitimate": frozenset({"suspected", "needs_review", "confirmed"}),
    "needs_review": frozenset({"suspected", "legitimate", "confirmed"}),
    "confirmed": frozenset({"legitimate", "needs_review"}),
}
_OPEN = set(CONVERSATION_MODES) - {"closed"}
MODE: dict[str, frozenset] = {
    "neutral": frozenset(_OPEN - {"neutral"} | {"closed"}),
    "clarification": frozenset(_OPEN - {"clarification"} | {"closed"}),
    "persona": frozenset({"neutral", "assistance", "automated_observation", "wrap_up", "closed"}),
    "automated_observation": frozenset({"neutral", "assistance", "wrap_up", "closed"}),
    "wrap_up": frozenset({"assistance", "closed"}),
    "assistance": frozenset({"neutral", "closed"}),  # neutral: only a reviewer, after clearing the victim report
    "closed": frozenset(),
}
REVIEW: dict[str, frozenset] = {s: frozenset(set(REVIEW_STATES) - {s, "unreviewed"}) for s in REVIEW_STATES}
TABLES: dict[str, dict[str, frozenset]] = {"transport": TRANSPORT, "interaction": INTERACTION, "fraud": FRAUD,
                                           "commercial": COMMERCIAL, "mode": MODE, "review": REVIEW}
SOURCES: dict[str, tuple[str, ...]] = {  # who may change each dimension
    "transport": ("transport", "orchestrator", "sweeper"),
    "interaction": ("classifier",),
    "commercial": ("classifier",),
    "fraud": ("detector", "reviewer", "orchestrator"),
    "mode": ("orchestrator", "reviewer", "transport", "sweeper", "detector", "classifier"),
    "review": ("reviewer",),
}
# fraud reason codes that mean a detector's final (not provisional) verdict
FINAL_REASONS = frozenset({"detector_final_scam", "detector_final_legit", "final_overturns_provisional",
                           "conflict_resolved"})


@dataclass(frozen=True)
class Snapshot:
    """Committed state of one case. current_interaction describes the latest segment."""
    transport: str = ""
    interaction: str = "unknown"
    fraud: str = "unknown"
    commercial: str = "unknown"
    mode: str = "neutral"
    review: str = "unreviewed"
    victim: bool = False
    automation_kind: str = "unknown"
    current_interaction: str = "unknown"
    revision: int = 0
    assistance_kind: str = ""

    def with_(self, **kw) -> "Snapshot":
        return replace(self, **kw)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["verdict"] = legacy_verdict(self.fraud)
        d["status"] = legacy_status(self)
        return d


@dataclass(frozen=True)
class Change:
    dimension: str
    to: str
    reason_code: str
    explanation: str = ""


def legacy_status(s: Snapshot) -> str:
    """cases.status as the existing API reads it: closed, engaged (the persona is talking to a suspect), watching."""
    if s.mode == "closed":
        return "closed"
    if s.mode == "persona" or (s.mode == "wrap_up" and s.fraud in ENGAGEABLE_FRAUD):
        return "engaged"
    return "watching"


def persona_allowed(s: Snapshot) -> bool:
    return (s.fraud in ENGAGEABLE_FRAUD and not s.victim and s.review != "rejected_by_reviewer"
            and s.current_interaction != "automated")


def check(change: Change, s: Snapshot, source: str) -> Optional[str]:
    """None when the change is allowed from snapshot s by source, otherwise why not."""
    dim, to = change.dimension, change.to
    table = TABLES.get(dim)
    if table is None:
        return f"unknown dimension {dim}"
    frm = getattr(s, dim)
    if to not in table.get(frm, frozenset()):
        return f"{dim} {frm or 'none'} -> {to} is not in the table"
    if source not in SOURCES[dim]:
        return f"{source} may not change {dim}"
    if dim == "fraud":
        return _check_fraud(frm, to, s, source, change.reason_code)
    if dim == "mode":
        return _check_mode(to, s, source)
    return None


def _check_fraud(frm: str, to: str, s: Snapshot, source: str, reason: str) -> Optional[str]:
    if source == "reviewer":
        return None
    if "confirmed" in (frm, to):
        return "only a reviewer confirms a scam or overrides a confirmation"
    if s.review in ("confirmed_by_reviewer", "rejected_by_reviewer"):
        return "a reviewer decided this case"
    if to == "suspected" and s.victim:
        return "a person reporting a loss is never a suspect"
    if frm == "legitimate" and to == "suspected" and reason not in FINAL_REASONS:
        return "legitimate -> suspected needs a detector final verdict"
    return None


def _check_mode(to: str, s: Snapshot, source: str = "") -> Optional[str]:
    if s.mode == "assistance" and to != "closed" and (source != "reviewer" or s.victim):
        return "assistance is left only for closed, or by a reviewer who cleared the victim report"
    if to == "persona" and not persona_allowed(s):
        return "persona needs suspected or confirmed fraud, no victim report, no rejection, a human segment"
    if to == "automated_observation" and s.current_interaction != "automated":
        return "automated observation needs an automated segment"
    return None


def desired_mode(s: Snapshot) -> str:
    """The mode the other dimensions call for. wrap_up and closed are entered explicitly, never left here."""
    if s.mode in ("closed", "wrap_up", "assistance"):
        return "assistance" if s.victim and s.mode == "wrap_up" else s.mode
    if s.victim:
        return "assistance"
    if s.current_interaction == "automated":
        return "automated_observation"
    if persona_allowed(s):
        return "persona"
    return "clarification" if s.mode == "clarification" else "neutral"


def mode_path(frm: str, to: str) -> list[str]:
    """Modes to step through from frm to to (persona from automated observation goes through neutral)."""
    if frm == to:
        return []
    if to in MODE.get(frm, frozenset()):
        return [to]
    if to == "persona" and "neutral" in MODE.get(frm, frozenset()):
        return ["neutral", "persona"]
    return []


def snapshot_from_row(case: dict) -> Snapshot:
    """Rebuild the committed snapshot from a cases row (after a restart or an eviction). A row written only through
    the legacy columns (revision 0, older scripts) is read the way the v3 migration maps it."""
    fraud = case.get("fraud_assessment") or "unknown"
    mode = case.get("conversation_mode") or "neutral"
    verdict, status = case.get("verdict") or "unknown", case.get("status") or "watching"
    review = REVIEW_DECISION_TO_STATE.get(case.get("review_status") or "", "unreviewed")
    victim = bool(case.get("victim_report"))
    if not case.get("decision_revision"):
        if fraud == "unknown" and verdict in ("scam", "not_scam"):
            fraud = "suspected" if verdict == "scam" else "legitimate"
        if review == "confirmed_by_reviewer":
            fraud = "confirmed"
        if status == "closed":
            mode = "closed"
        elif mode == "neutral" and victim:
            mode = "assistance"
        elif mode == "neutral" and status == "engaged":
            mode = "persona"
    interaction = case.get("interaction_type") or "unknown"
    return Snapshot(transport=case.get("transport_status") or "", interaction=interaction, fraud=fraud,
                    commercial=case.get("commercial_intent") or "unknown", mode=mode, review=review, victim=victim,
                    assistance_kind=case.get("assistance_kind") or ("reported_loss" if victim else ""),
                    automation_kind=case.get("automation_kind") or "unknown",
                    current_interaction=interaction if interaction in ("human", "automated") else (case.get("current_interaction") or "unknown"),
                    revision=int(case.get("decision_revision") or 0))


def columns(s: Snapshot) -> dict:
    """Every cases column a snapshot owns, v3 and legacy, written together in one transaction."""
    return {"transport_status": s.transport, "interaction_type": s.interaction, "automation_kind": s.automation_kind,
            "commercial_intent": s.commercial, "fraud_assessment": s.fraud, "conversation_mode": s.mode,
            "review_status": REVIEW_STATE_TO_DECISION.get(s.review, ""), "victim_report": 1 if s.victim else 0,
            "assistance_kind": s.assistance_kind, "current_interaction": s.current_interaction,
            "decision_revision": s.revision, "verdict": legacy_verdict(s.fraud), "status": legacy_status(s)}
