"""Shared typed models. This file is the contract between tracks (see docs/CONTRACTS.md)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_TEXT_CHARS = 4000  # detection, extraction and the persona read at most this much of one message
MAX_STORED_CHARS = 10000  # the case record keeps the message up to this (the API accepts 10000); longer is marked


def utc_now() -> str:
    """UTC ISO timestamp, the only timestamp format used in the app."""
    return datetime.now(timezone.utc).isoformat()


# ---------- Kept API contract: POST /api/v1/honeypot (old app/models.py) ----------
class Message(BaseModel):
    sender: str
    text: str = Field(..., max_length=10000)
    timestamp: Union[str, int]


class Metadata(BaseModel):
    channel: Optional[str] = "unknown"
    language: Optional[str] = "en"
    locale: Optional[str] = "IN"


class HoneypotRequest(BaseModel):
    sessionId: str
    message: Message
    conversationHistory: list[Message] = Field(default_factory=list, description=(
        "Compatibility only. The server owns session history. Use /api/v1/investigations/analyse-transcript "
        "to analyse an independent redacted transcript."))
    metadata: Optional[Metadata] = None


class DecisionInfo(BaseModel):
    """Uncalibrated model scores for this decision, independent of human findings and evidence coverage."""
    fraudAssessment: str
    source: str
    stage: Optional[str]
    reason: str
    review: Optional[str]
    provisional: bool
    uncertain: bool
    providersDisagree: Optional[bool]
    providerScores: dict[str, Optional[float]]
    providerAvailability: dict[str, Optional[bool]]
    evidenceCounts: Optional[dict[str, int]] = None
    confidence: Optional[Literal["low", "medium", "high"]] = None


class ResponseMeta(BaseModel):
    agentState: Literal["engaging", "completed"]
    sessionStatus: Literal["active", "closed"]
    persona: str
    turn: int
    confidence: Optional[str] = None  # closed sessions with comparable model evidence only
    decision: Optional[DecisionInfo] = None
    historySource: Literal["server"] = "server"
    scamType: Optional[str] = "UNKNOWN"
    agentNotes: str
    degraded: bool = False  # new, additive: true when the reply is a fallback after an internal error


class JudgeResponse(BaseModel):
    status: str = "success"  # "degraded" when meta.degraded is true
    reply: str
    meta: ResponseMeta


# ---------- Internal contract ----------
Channel = Literal["telegram", "sms", "api", "call", "playground"]
Role = Literal["scammer", "persona"]
CaseStatus = Literal["watching", "engaged", "closed"]
VerdictLabel = Literal["scam", "not_scam", "unknown"]
EventType = Literal[
    "message.received", "persona.reply", "scam.detected", "intel.extracted", "case.summary",
    "transcript.partial", "transcript.final", "transcript.committed", "call.status", "metrics.speed",
    "ratelimit.status", "task.retrying", "network.updated", "message.delivery",
    "case.reviewed", "evidence.reviewed", "network.invalidated",
    # v3 (docs/foundation/ARCHITECTURE.md): emitted only after the matching store write committed
    "case.state",              # one dimension changed: {revision, dimension, from, to, reason_code, explanation, ...}
    "interaction.classified",  # app.domain.InteractionAssessment for the session so far
    "persona.playback",        # what happened to generated speech: queued | played | interrupted | cleared | unknown
    "usage.updated",           # provider usage for one operation (measured, estimated or unavailable)
    "campaign.matched",        # a case joined a content-similarity group (a lead, not proof of a link)
]
IntelKind = Literal[
    "phone", "upi", "bank_account", "ifsc", "card", "url", "apk", "email", "crypto_wallet",
    "social_handle", "name", "employee_id", "organisation", "amount", "reference_code",
]


class Event(BaseModel):
    id: Optional[int] = None  # set by the store (SQLite autoincrement), used as the SSE id
    ts: str = Field(default_factory=utc_now)
    case_id: Optional[str] = None
    channel: Channel
    type: EventType
    data: dict[str, Any] = {}


class Verdict(BaseModel):
    """One detector's opinion. p_scam is in [0, 1]; None when the detector did not answer."""
    source: Literal["regex", "cerebras", "decisions", "ensemble"]
    available: bool = True
    is_scam: Optional[bool] = None
    p_scam: Optional[float] = None
    p_assistance: Optional[float] = None
    p_insufficient: Optional[float] = None
    scam_type: str = "unknown"
    risk: str = "unknown"  # none | low | high | critical | unknown
    error: Optional[str] = None
    ms: Optional[int] = None


class FinalVerdict(BaseModel):
    verdict: VerdictLabel
    stage: Literal["fast", "final"]
    p_cerebras: Optional[float] = None
    p_decisions: Optional[float] = None
    scam_type: str = "unknown"
    risk: str = "unknown"
    decisions_available: bool = True
    decided_by: str = "none"
    reason_code: str = ""
    p_assistance: Optional[float] = None
    p_insufficient: Optional[float] = None


class IntelCandidate(BaseModel):
    kind: IntelKind
    value: str  # normalised value (validators run before anything is stored)
    # spoken: read from words, spaced digit groups or spoken punctuation (app/extraction/spoken.py); grounded
    # through app.evidence.find_source like a model value, so an unverified reading is never evidence
    source: Literal["regex", "persona", "call_batch", "spoken"] = "regex"


class PersonaTurn(BaseModel):
    reply_source: str = "model"
    reply: str
    intel: list[IntelCandidate] = []
    summary: str = ""
    still_scam: bool = True
    confidence: float = 0.5


class Reply(BaseModel):
    """What a channel sends back. Empty text with coalesced=True means another call answers this burst."""
    case_id: str
    text: str
    degraded: bool = False
    closed: bool = False
    coalesced: bool = False
    turn: int = 0
    verdict: VerdictLabel = "unknown"
    scam_type: str = "unknown"
    mode: str = ""  # persona mode actually used: bait | neutral | wrap_up ("" when no persona turn ran)
    message_id: Optional[int] = None  # the stored persona reply; the channel records its delivery against it


class CallMetrics(BaseModel):
    step: str  # flag | persona | call_batch | report | decisions | moderation
    provider: Literal["cerebras", "openai"]
    model: str
    ms: int
    queued_ms: int = 0
    retries: int = 0
    tokens_per_s: Optional[float] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    cached_tokens: Optional[int] = None
