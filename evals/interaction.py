"""Automation suite: app.detection.automation.assess() on scenarios with an interaction label.

Each caller utterance is fed in order with the earlier ones (TurnObservation with timing, overlap and the gap
after the last persona line), passing the previous assessment back in, as a live session would. The final
assessment is compared with the labels. "unknown" is an abstention: it lowers coverage and is counted in the unknown
rate; strict accuracy counts it as wrong, decided accuracy leaves it out. The classifier never decides fraud, so the
commercial-vs-fraud table only shows which commercial intent it gave to fraud and to legitimate commercial cases.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Optional

from evals.metrics import binary, multiclass, rnd

CLASSES = ("human", "automated", "mixed")


def _observations(case: Any, TurnObservation: Any) -> list[list[Any]]:
    """Observation lists after each caller turn."""
    seq, out, last_persona_end = [], [], None
    for t in case.turns:
        if t.role == "persona":
            last_persona_end = t.end_ms
            continue
        if t.role != "caller":
            continue
        gap = None
        if t.start_ms is not None and last_persona_end is not None:
            gap = t.start_ms - last_persona_end
        seq.append(TurnObservation(text=t.text, role="caller", start_ms=t.start_ms, end_ms=t.end_ms,
                                   overlapped_persona=t.overlapped if t.start_ms is not None else None,
                                   response_gap_ms=gap))
        out.append(list(seq))
    return out


def run(cases: list) -> dict:
    try:
        from app.detection.automation import assess
        from app.domain import TurnObservation
    except Exception as e:
        return {"status": "skipped", "reason": f"app.detection.automation or app.domain missing: {type(e).__name__}"}
    rows, crashes = [], []
    for c in cases:
        if c.interaction_label == "unknown":
            continue
        prev: Optional[Any] = None
        first_known = None
        try:
            for obs in _observations(c, TurnObservation):
                prev = assess(obs, prev)
                if first_known is None and prev.interaction_type != "unknown":
                    first_known = len(obs)
        except Exception as e:
            crashes.append({"id": c.case_id, "error": f"{type(e).__name__}: {e}"})
            continue
        a = prev
        rows.append({
            "id": c.case_id, "channel": c.channel, "language": c.language, "family": c.scenario_family,
            "gold": c.interaction_label, "pred": a.interaction_type if a else "unknown",
            "gold_kind": c.automation_kind, "pred_kind": a.automation_kind if a else "unknown",
            "gold_commercial": c.commercial_intent, "pred_commercial": a.commercial_intent if a else "unknown",
            "fraud": c.fraud_label, "transition_expected": c.interaction_label == "mixed",
            "transition_detected": bool(a and a.transition_detected), "first_known_after_turns": first_known,
            "confidence": a.confidence if a else 0.0, "version": a.classification_version if a else 0,
        })
    out: dict[str, Any] = {"status": "run", "rows": len(rows), "crashes": crashes}
    for ch in ("voice", "chat", "all"):
        sub = [r for r in rows if ch == "all" or r["channel"] == ch]
        out[ch] = multiclass([(r["gold"], r["pred"]) for r in sub], CLASSES)
    voice = [r for r in rows if r["channel"] == "voice"]
    out["voice_per_language"] = {lg: multiclass([(r["gold"], r["pred"]) for r in voice if r["language"] == lg], CLASSES)
                                 for lg in sorted({r["language"] for r in voice})}
    out["transition_detection_voice"] = binary((r["transition_expected"], r["transition_detected"]) for r in voice)
    auto = [r for r in voice if r["gold"] in ("automated", "mixed")]
    out["automation_kind_voice"] = {
        "rows": len(auto), "correct": sum(1 for r in auto if r["pred_kind"] == r["gold_kind"]),
        "unknown": sum(1 for r in auto if r["pred_kind"] == "unknown"),
        "accuracy_strict": rnd(sum(1 for r in auto if r["pred_kind"] == r["gold_kind"]) / len(auto)) if auto else None}
    groups: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if r["fraud"] == "scam":
            g = "fraud"
        elif r["fraud"] == "legitimate" and r["gold_commercial"] == "promotional":
            g = "legitimate_promotional"
        elif r["fraud"] == "legitimate":
            g = "legitimate_other"
        else:
            continue
        groups[g][r["pred_commercial"]] += 1
    out["commercial_vs_fraud"] = {
        "rows_are_ground_truth_groups_columns_are_predicted_commercial_intent": {g: dict(c) for g, c in groups.items()},
        "fraud_called_promotional": groups["fraud"].get("promotional", 0),
        "promotional_called_other_than_promotional": sum(
            n for k, n in groups["legitimate_promotional"].items() if k != "promotional")}
    versions = Counter(r["version"] for r in rows)
    out["classification_versions"] = dict(versions)
    out["stub_suspected"] = bool(rows) and all(r["pred"] == "unknown" for r in rows)
    out["cases"] = rows
    return out
