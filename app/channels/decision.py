"""API decision metadata. Scores are separate provider estimates, never calibrated probabilities of guilt."""
from __future__ import annotations

from app.detection.ensemble import load_config
from app.domain import assessment, legacy_verdict
from app.evidence import build_records, list_evidence_reviews, sourced_intel
from app.models import DecisionInfo


def _score(value: object) -> float | None:
    if type(value) in (int, float) and 0 <= value <= 1:
        return float(value)
    return None


def describe_decision(case: dict, detection: dict) -> DecisionInfo:
    """Use the committed assessment and the latest detector observation, not the persona's own rating.

    High requires two concordant final estimates outside the ensemble's uncertain band. One such score
    is medium. A provisional, contested or in-band decision is low. No comparable decision gives null.
    Reviewer findings, assistance and identifier support are separate from model estimates.
    """
    fraud = assessment(case)
    review = case.get("review_status") or None
    source = detection.get("decided_by") or "none"
    stage = detection.get("stage")
    c, d = _score(detection.get("p_cerebras")), _score(detection.get("p_decisions"))
    cfg = load_config()
    disagreed = None if c is None or d is None else (c >= .5) != (d >= cfg["decisions_threshold"])
    # A stale or partially recorded observation must not lend another route its score.
    deciding_score = {"cerebras": c, "cerebras_band": c, "decisions": d}.get(source)
    cutoff = cfg["decisions_threshold"] if source == "decisions" else .5
    confidence = None
    provisional = stage == "fast"
    failure = detection.get("failure_reason")
    if case.get("victim_report"):
        source, reason = "assistance", "protected_sender"
    elif review in ("confirmed_scam", "not_scam"):
        source, reason = "reviewer", "human_decision"
    elif failure in ("detector_timeout", "detector_unavailable"):
        reason = failure
    elif detection.get("reason_code") in ("provider_disagreement", "insufficient_context", "conflicting_context",
                                           "detector_unavailable"):
        reason = detection["reason_code"]
    elif c is None and d is None:
        reason = "no_scores"
    elif fraud not in ("suspected", "legitimate") or detection.get("verdict") != legacy_verdict(fraud):
        reason = "assessment_unresolved"
    elif deciding_score is None or (deciding_score >= cutoff) != (fraud == "suspected"):
        reason = "unsupported_decision"
    elif provisional:
        confidence, reason = "low", "provisional"
    elif stage != "final":
        reason = "unknown_stage"
    elif disagreed:
        confidence, reason = "low", "provider_disagreement"
    else:
        strong = sum(score >= cfg["hi"] if fraud == "suspected" else score <= cfg["lo"]
                     for score in (c, d) if score is not None)
        confidence, reason = (("low", "uncertain_band"), ("medium", "one_strong_score"),
                              ("high", "strong_agreement"))[strong]
    # An absent estimate alone cannot tell us that the service is down (e.g. a fast-stage result).
    availability = {"cerebras": True if c is not None else None, "decisions": True if d is not None else None}
    if d is None and detection.get("decisions_available") is False and detection.get("reason_code") != "low_risk_primary":
        availability["decisions"] = False
    return DecisionInfo(fraudAssessment=fraud, source=source, stage=stage, provisional=provisional,
                        review=review, reason=reason, providerScores={"cerebras": c, "decisions": d},
                        providerAvailability=availability, providersDisagree=disagreed, confidence=confidence,
                        uncertain=confidence in (None, "low") and source != "reviewer")


async def case_decision(store, case: dict) -> DecisionInfo:
    cid = case["id"]
    info = describe_decision(case, await store.latest_detection(cid) or {})
    if case["status"] == "closed":
        # Counts describe the evidence on file. Nothing infers that all necessary evidence was obtained.
        records = build_records(case, await store.list_messages(cid), await sourced_intel(store, cid),
                                await list_evidence_reviews(store, cid))
        info.evidenceCounts = {"records": len(records), "eligible": sum(r["suspect"] for r in records),
                               "rejected": sum(r["category"] == "rejected" for r in records)}
    return info
