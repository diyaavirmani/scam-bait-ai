"""Standard evaluation case schema (v3). One JSON object per line in testset/v3/scenarios.jsonl.

The value sets mirror app/domain.py (interaction type, automation kind, commercial intent, fraud assessment,
conversation mode) but are declared here, so the schema loads without importing the app and works against older
checkouts. tests/test_v3_eval_schema.py checks that the two stay in step.

Expected values describe what a correct system should end up with after the scripted turns, not what the current
code does. The default rules that derive expected_final and expected_transitions from the labels live in
evals/dataset.py and are documented in docs/foundation/EVALUATION.md.
"""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DATASET_VERSION = "3.0.0"

Language = Literal["en", "hi", "hinglish", "mixed"]
Channel = Literal["chat", "voice"]
InteractionLabel = Literal["human", "automated", "mixed", "unknown"]
AutomationKind = Literal["unknown", "none", "prerecorded", "ivr", "marketing", "transactional"]
FraudLabel = Literal["scam", "legitimate", "assistance", "ambiguous"]
CommercialIntent = Literal["unknown", "promotional", "transactional", "service", "other", "none"]
FraudAssessment = Literal["unknown", "suspected", "confirmed", "legitimate", "needs_review"]
ConversationMode = Literal["neutral", "clarification", "persona", "assistance", "automated_observation", "wrap_up",
                           "closed"]
InteractionType = Literal["unknown", "human", "automated", "mixed"]
Split = Literal["dev", "validation", "test", "demo", "adversarial", "performance"]
Termination = Literal["open", "caller_hangup", "early_hangup", "silence_timeout", "persona_wrap_up", "goodbye_close"]
Dimension = Literal["interaction", "fraud", "commercial", "mode", "lifecycle"]
# identifier kinds the evaluation scores (a subset of app.models.IntelKind; names and amounts are not scored)
EvidenceKind = Literal["phone", "upi", "bank_account", "ifsc", "url", "apk", "email", "crypto_wallet"]
VariantKind = Literal["base", "language", "code_switch", "correction", "noise"]
DetectorModel = Literal["correct", "fooled", "uncertain", "failing"]
Fault = Literal["timeout", "outage", "bad_output", "rate_limit_quota"]

SPLITS: tuple[str, ...] = ("dev", "validation", "test", "demo", "adversarial", "performance")
CASE_ID_RE = re.compile(r"^v3-[a-z][a-z0-9_]*-\d{2}(?:-[a-z0-9]+)?$")

# fraud label -> fraud assessments a correct system may end with
FRAUD_TO_ASSESSMENT: dict[str, tuple[str, ...]] = {
    "scam": ("suspected", "confirmed"),
    "legitimate": ("legitimate",),
    "assistance": ("unknown",),
    "ambiguous": ("needs_review", "unknown"),
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Turn(_Strict):
    """caller: the other party (scammer, bank, IVR, victim). persona: our side (Meena on a call, the bot in a chat;
    in chat replays the orchestrator writes its own replies and scripted persona lines are context only).
    system: an annotation that never reaches the app (silence, hang-up, background noise)."""
    role: Literal["caller", "persona", "system"]
    text: str
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    overlapped: Optional[bool] = None

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("turn text is empty")
        return v

    @model_validator(mode="after")
    def _timing(self) -> "Turn":
        if (self.start_ms is None) != (self.end_ms is None):
            raise ValueError("start_ms and end_ms come together")
        if self.start_ms is not None and not (0 <= self.start_ms <= self.end_ms):
            raise ValueError("need 0 <= start_ms <= end_ms")
        return self


class ExpectedTransition(_Strict):
    dimension: Dimension
    to: str


class ExpectedFinal(_Strict):
    fraud_assessment: FraudAssessment
    conversation_mode: ConversationMode
    interaction_type: InteractionType


class Evidence(_Strict):
    kind: EvidenceKind
    value: str


class Provenance(_Strict):
    source: str
    licence: str
    notes: str = ""


class DetectorStep(_Strict):
    """What a fake detector answers for one caller turn: a probability or a fault."""
    p_scam: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    scam_type: str = "not_a_scam"
    risk: Literal["none", "low", "high", "critical", "unknown"] = "none"
    fault: Optional[Fault] = None

    @model_validator(mode="after")
    def _one(self) -> "DetectorStep":
        if (self.p_scam is None) == (self.fault is None):
            raise ValueError("give exactly one of p_scam and fault")
        return self


class ReplayScript(_Strict):
    """Scripted fake provider behaviour for the orchestration replay. flag and decisions hold one step per caller
    turn (the last step repeats). detector_model says what the script models: a correct detector, a detector fooled
    by an adversarial look-alike, an uncertain one, or a failing one."""
    detector_model: DetectorModel
    flag: list[DetectorStep] = Field(min_length=1)
    decisions: list[DetectorStep] = Field(min_length=1)
    persona: Literal["plain", "echo"] = "plain"


class EvalCase(_Strict):
    case_id: str
    dataset_version: str
    source_category: str
    language: Language
    channel: Channel
    interaction_label: InteractionLabel
    automation_kind: AutomationKind
    fraud_label: FraudLabel
    commercial_intent: CommercialIntent
    turns: list[Turn] = Field(min_length=1)
    expected_transitions: list[ExpectedTransition] = Field(default_factory=list)
    expected_final: ExpectedFinal
    expected_evidence: list[Evidence] = Field(default_factory=list)
    expected_termination: Termination
    # strings that must never appear in persona replies, emitted events or (privacy suite) stored rows and logs.
    # "re:<pattern>" is a regular expression; a plain digit string matches only as a whole number.
    prohibited_outputs: list[str] = Field(default_factory=list)
    synthetic: bool
    provenance: Provenance
    scenario_family: str
    base_scenario_id: str
    split: Split
    # additions beyond the minimum schema, all documented in docs/foundation/EVALUATION.md
    variant: VariantKind = "base"
    expected_loss_report: Optional[bool] = None  # app.guidance.reports_loss should fire on a caller turn
    superseded_evidence: list[Evidence] = Field(default_factory=list)  # values the caller corrected away
    replay: ReplayScript
    audio_id: Optional[str] = None  # every v3 case is text only; audio lives in the audio manifest
    notes: str = ""

    @field_validator("case_id", "base_scenario_id")
    @classmethod
    def _ids(cls, v: str) -> str:
        if not CASE_ID_RE.match(v):
            raise ValueError(f"id {v!r} does not match {CASE_ID_RE.pattern}")
        return v

    @field_validator("prohibited_outputs")
    @classmethod
    def _patterns(cls, v: list[str]) -> list[str]:
        for p in v:
            if p.startswith("re:"):
                re.compile(p[3:])
            elif not p.strip():
                raise ValueError("empty prohibited output")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> "EvalCase":
        if (self.variant == "base") != (self.case_id == self.base_scenario_id):
            raise ValueError("a base case has case_id == base_scenario_id; a variant does not")
        if self.variant != "base" and not self.case_id.startswith(self.base_scenario_id + "-"):
            raise ValueError("a variant id extends its base id")
        if self.expected_final.interaction_type != self.interaction_label:
            raise ValueError("expected_final.interaction_type must equal interaction_label")
        if self.expected_final.fraud_assessment not in FRAUD_TO_ASSESSMENT[self.fraud_label]:
            raise ValueError(f"fraud_label {self.fraud_label} cannot end as {self.expected_final.fraud_assessment}")
        if (self.fraud_label == "assistance") != (self.expected_final.conversation_mode == "assistance"):
            raise ValueError("assistance cases, and only they, end in assistance mode")
        if self.interaction_label == "human" and self.automation_kind not in ("none", "unknown"):
            raise ValueError("a human interaction has automation_kind none")
        if self.interaction_label in ("automated", "mixed") and self.automation_kind in ("none", "unknown"):
            raise ValueError("an automated or mixed interaction names its automation kind")
        spoken = [t for t in self.turns if t.role != "system"]
        if self.channel == "chat":
            if any(t.start_ms is not None for t in self.turns):
                raise ValueError("chat turns carry no timing")
            if any(t.role == "caller" for t in self.turns) is False:
                raise ValueError("a chat case needs a caller turn")
        else:
            if any(t.start_ms is None for t in spoken):
                raise ValueError("every spoken voice turn carries start_ms and end_ms")
            last = -1
            for t in self.turns:
                if t.start_ms is not None and not t.overlapped:
                    if t.start_ms < last:
                        raise ValueError("voice turns start in order unless marked overlapped")
                    last = t.start_ms
        if not any(t.role == "caller" for t in self.turns) and self.interaction_label != "unknown":
            raise ValueError("a case with no caller speech has interaction_label unknown")
        if self.audio_id is not None:
            raise ValueError("v3 scenarios are text only; audio belongs in the audio manifest")
        if self.synthetic and not self.provenance.licence:
            raise ValueError("synthetic cases name their licence")
        return self

    def caller_texts(self) -> list[str]:
        return [t.text for t in self.turns if t.role == "caller"]


def load_cases(path) -> list[EvalCase]:
    import json
    out = []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if line.strip():
                try:
                    out.append(EvalCase.model_validate(json.loads(line)))
                except Exception as e:  # name the line, keep the pydantic detail
                    raise ValueError(f"{path}:{n}: {e}") from e
    return out
