"""Session state dimensions shared by the orchestrator, the voice bridge, classification, statistics and the API.

Each dimension is independent: a call can be automated and legitimate, human and suspected fraud, or mixed with the
fraud assessment still unknown. Nothing here is a single boolean. The orchestrator (app/orchestrator/session.py) owns
the allowed transitions between values; this module only names them.

Legacy columns stay as they were for the existing API contract: cases.verdict (scam | not_scam | unknown) and
cases.status (watching | engaged | closed). legacy_verdict() derives the legacy verdict from the fraud assessment so
the two can never disagree.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

TransportStatus = Literal["created", "connecting", "live", "disconnecting", "ended", "failed"]
InteractionType = Literal["unknown", "human", "automated", "mixed"]
# finer description of an automated (or partly automated) interaction; "none" for a plain human conversation
AutomationKind = Literal["unknown", "none", "prerecorded", "ivr", "marketing", "transactional"]
FraudAssessment = Literal["unknown", "suspected", "confirmed", "legitimate", "needs_review"]
CommercialIntent = Literal["unknown", "promotional", "transactional", "service", "other", "none"]
ConversationMode = Literal["neutral", "clarification", "persona", "assistance", "automated_observation",
                           "wrap_up", "closed"]
ReviewState = Literal["unreviewed", "confirmed_by_reviewer", "rejected_by_reviewer", "more_info_required"]

INTERACTION_TYPES: tuple[str, ...] = ("unknown", "human", "automated", "mixed")
FRAUD_ASSESSMENTS: tuple[str, ...] = ("unknown", "suspected", "confirmed", "legitimate", "needs_review")
COMMERCIAL_INTENTS: tuple[str, ...] = ("unknown", "promotional", "transactional", "service", "other", "none")
CONVERSATION_MODES: tuple[str, ...] = ("neutral", "clarification", "persona", "assistance", "automated_observation",
                                       "wrap_up", "closed")
REVIEW_STATES: tuple[str, ...] = ("unreviewed", "confirmed_by_reviewer", "rejected_by_reviewer",
                                  "more_info_required")

# the existing review decisions (app.orchestrator.REVIEW_DECISIONS, reviews.decision) mapped onto ReviewState
REVIEW_DECISION_TO_STATE: dict[str, str] = {
    "": "unreviewed",
    "confirmed_scam": "confirmed_by_reviewer",
    "not_scam": "rejected_by_reviewer",
    "needs_more_info": "more_info_required",
}


def legacy_verdict(fraud: str) -> str:
    """cases.verdict as the existing API, dashboard, networks and exports read it."""
    if fraud in ("suspected", "confirmed"):
        return "scam"
    if fraud == "legitimate":
        return "not_scam"
    return "unknown"


def assessment(case: dict) -> str:
    """The legacy API projects both suspected and confirmed onto scam. Never infer confirmation from it."""
    return case.get("fraud_assessment") or {"scam": "suspected", "not_scam": "legitimate"}.get(
        case.get("verdict"), "unknown")


class Signal(BaseModel):
    """One observable feature behind a classification. Never a single deciding feature on its own."""
    name: str
    value: Any = None
    weight: float = 0.0
    note: str = ""


class InteractionAssessment(BaseModel):
    """Result of the automated-interaction classifier (app/detection/automation.py) for one session so far.

    interaction_type is the overall label for the session (mixed once an automated opening hands over to a person);
    current_interaction_type is what the latest segment looks like; initial_interaction_type is the first confident
    label. "unknown" whenever the evidence is not enough. Says nothing about fraud: that is a separate assessment."""
    interaction_type: InteractionType = "unknown"
    initial_interaction_type: InteractionType = "unknown"
    current_interaction_type: InteractionType = "unknown"
    automation_kind: AutomationKind = "unknown"
    commercial_intent: CommercialIntent = "unknown"
    transition_detected: bool = False
    confidence: float = 0.0
    signals: list[Signal] = Field(default_factory=list)
    classification_version: int = 0


class TurnObservation(BaseModel):
    """What the classifier may look at for one caller (or sender) utterance. Timing fields are None on chat."""
    text: str
    role: Literal["caller", "persona"] = "caller"
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    # True when the caller kept talking while persona audio was playing or right after it (responsiveness)
    overlapped_persona: Optional[bool] = None
    # milliseconds between the end of the last persona utterance and the start of this one, when known
    response_gap_ms: Optional[int] = None


class Transition(BaseModel):
    """One recorded change of one dimension. Stored in case_transitions and sent as the case.state event."""
    case_id: str
    revision: int
    dimension: Literal["transport", "interaction", "fraud", "commercial", "mode", "review", "lifecycle"]
    from_value: str
    to_value: str
    reason_code: str
    explanation: str = ""
    source: str = ""  # detector | classifier | reviewer | orchestrator | transport | sweeper
    ts: Optional[str] = None
