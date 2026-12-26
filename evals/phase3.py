"""Read-only diagnostics alongside the frozen v3 offline run.

Run python -m evals.phase3 baseline --app-root PATH_TO_BASELINE and then
python -m evals.phase3 candidate. Both require the matching original offline
report at out/phase3/{stage}.json. No provider is contacted. Only structured
case metadata is retained, never transcripts, replies, logs or model payloads.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

from evals.dataset import SCENARIOS_PATH
from evals.fakes import network_guard, offline_environment
from evals.lifecycle import _subsequence, evaluate
from evals.metrics import ratio
from evals.replay import replay_case
from evals.schema import load_cases


def binary(pairs: list[tuple[bool, bool | None]]) -> dict:
    """Abstentions count against overall accuracy and positive recall, never as a decision."""
    cm = Counter()
    for truth, pred in pairs:
        if pred is None:
            cm["missed_positive" if truth else "missed_negative"] += 1
        else:
            cm[("t" if truth == pred else "f") + ("p" if pred else "n")] += 1
    keys = ("tp", "tn", "fp", "fn", "missed_positive", "missed_negative")
    tp, tn, fp, fn, mp, mn = (cm[k] for k in keys)
    n, decided = len(pairs), tp + tn + fp + fn
    return {"n": n, "confusion": {k: cm[k] for k in keys}, "coverage": ratio(decided, n),
            "abstention": ratio(mp + mn, n), "accuracy": ratio(tp + tn, n),
            "decided_accuracy": ratio(tp + tn, decided), "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, tp + fn + mp), "f1": ratio(2 * tp, 2 * tp + fp + fn + mp),
            "false_positive_rate": ratio(fp, tn + fp + mn), "false_negative_rate": ratio(fn, tp + fn + mp)}


def _ordered_count(expected: list[str], actual: list[str]) -> int:
    """Longest common subsequence for diagnosis only. Frozen scoring matches a prefix."""
    lengths = [0] * (len(actual) + 1)
    for target in expected:
        prev, lengths = lengths, [0]
        for i, value in enumerate(actual):
            lengths.append(prev[i] + 1 if target == value else max(prev[i + 1], lengths[-1]))
    return lengths[-1]


def transition_counts(expected: list[tuple], observed: list[tuple]) -> dict:
    """Separate missing values, inversions and later targets blocked by a gap.

    Labels are partial obligations. Extra observed transitions include legitimate
    closure, commercial intent and other unlabelled changes, not necessarily errors.
    """
    dimensions = {}
    totals = Counter()
    for dim in sorted({d for d, _ in expected + observed}):
        want = [v for d, v in expected if d == dim]
        got = [v for d, v in observed if d == dim]
        shared = (Counter(want) & Counter(got)).total()
        ordered = _ordered_count(want, got)
        matched = _subsequence(want, got)
        dimensions[dim] = {"expected": len(want), "observed": len(got), "matched": matched,
                           "missing": len(want) - shared, "reordered": shared - ordered,
                           "blocked_by_gap": ordered - matched, "unlabelled": len(got) - shared}
        totals.update(dimensions[dim])
    return {**totals, "dimensions": dimensions}


async def _snapshot(store) -> dict:
    """Inspect persisted rows after replay's final drain, just before temporary DB removal."""
    from app import orchestrator
    case, = await store.list_cases()
    cid = case["id"]
    state = orchestrator._states.get(cid)
    fields = ("dimension", "from_value", "to_value", "revision", "reason_code", "source")
    transitions = [{k: t[k] for k in fields} for t in await store.list_transitions(cid)]
    events = [(e.data["revision"], e.data["dimension"], e.data["to"])
              for e in await store.events_for_case(cid) if e.type == "case.state"]
    expected = [(t["revision"], t["dimension"], t["to_value"]) for t in transitions]
    keys = ("status", "fraud_assessment", "conversation_mode", "interaction_type",
            "decision_revision", "completion_reason")
    return {"after": {k: case.get(k) for k in keys}, "observed_transitions": transitions,
            "events_match": expected == events,
            "observations": len(state.observations) if state else None,
            "voice_guidance_nudge": state.last_nudge.startswith(orchestrator.ASSIST_NUDGE) if state else None}


def diagnose(row: dict) -> list[str]:
    """Observable contributors, not a claim about what a live model would have done."""
    if row["crashed"]:
        return ["replay_crash"]
    causes = []
    failed = row["failed"]
    if row["detector_model"] == "fooled" and ("fraud_assessment" in failed or row["legit_engaged"]):
        causes.append("scripted_wrong_detector")
    if row["premature_closure"]:
        causes.append("unexpected_closure")
    if "interaction_type" in failed:
        if row["observed"]["interaction_type"] == "unknown":
            causes.append("interaction_abstention" if row["observations"] else "missing_interaction_observations")
        else:
            causes.append("interaction_mismatch")
    if "fraud_assessment" in failed:
        causes.append("fraud_resolution")
    if "conversation_mode" in failed:
        causes.append("missed_assistance" if row["assistance_expected"] else "mode_resolution")
    if "transitions" in failed:
        for dim, t in row["transition_counts"]["dimensions"].items():
            if t["missing"]:
                causes.append(f"missing_{dim}_transition")
            if t["reordered"]:
                causes.append(f"reordered_{dim}_transition")
    if not row["events_match"]:
        causes.append("event_persistence_mismatch")
    return causes


async def observe(case, reference: dict) -> dict:
    """Use the unchanged replay, checking every frozen score against the original run."""
    from app.store import Store
    snapshot = {}

    class ObservedStore(Store):
        async def close(self):
            try:
                snapshot.update(await _snapshot(self))
            finally:
                await super().close()

    with patch("app.store.Store", ObservedStore):
        result = await replay_case(case)
    check = evaluate(case, result)
    if check != reference:
        raise ValueError(f"{case.case_id}: diagnostic replay differs from original, check app root and report")
    expected = [(t.dimension, t.to) for t in case.expected_transitions]
    counts = transition_counts(expected, result.transitions or [])
    failed = ["crashed"] if result.crashed else [k for k, ok in check["v3"]["checks"].items() if not ok]
    if counts.get("matched", 0) != len(expected):
        failed.append("transitions")
    chats = [r for r in result.replies if r["mode"] != "scripted"]
    modes = [r["mode"] for r in chats]
    replies = [r["text"].strip().casefold() for r in chats if r["text"].strip()]
    observed = result.v3 or {}
    row = {**{k: v for k, v in check.items() if k not in ("error", "prohibited_violations", "v3", "transitions")},
           **snapshot, "expected": case.expected_final.model_dump(), "observed": observed,
           "expected_transitions": expected, "transition_counts": counts, "failed": failed,
           "interaction_label": case.interaction_label, "expected_termination": case.expected_termination,
           "snapshot_status": result.status, "final_status": result.final_status,
           "premature_closure": case.expected_termination == "open" and result.final_status == "closed",
           "assistance_expected": case.fraud_label == "assistance",
           "assistance_active": observed.get("conversation_mode") == "assistance",
           "guidance_returned": "guidance" in modes if case.channel == "chat" else None,
           "persona_engaged": result.bait_replies > 0, "reply_modes": modes,
           "repeated_replies": len(replies) - len(set(replies)),
           "repeated_questions": sum(n - 1 for q, n in Counter(replies).items() if "?" in q),
           "scripted": True, "intentional_misdirection": case.replay.detector_model == "fooled",
           "caller_turns": len(case.caller_texts()), "provider_calls": result.provider_calls,
           "provider_failures": result.provider_failures, "reports_scheduled": result.reports_scheduled}
    causes = diagnose(row)
    row.update(primary_cause=causes[0] if causes else None, secondary_causes=causes[1:])
    return row


def interaction(rows: list[dict]) -> dict:
    pairs = [(r["interaction_label"], r["observed"].get("interaction_type", "unknown")) for r in rows]
    labelled = [(a, b) for a, b in pairs if a != "unknown"]
    decided = sum(b != "unknown" for _, b in labelled)
    correct = sum(a == b for a, b in labelled)
    return {"labelled": len(labelled), "decided": decided, "correct": correct,
            "confusion": Counter(f"{a}->{b}" for a, b in pairs),
            "coverage": ratio(decided, len(labelled)), "strict_accuracy": ratio(correct, len(labelled)),
            "decided_accuracy": ratio(correct, decided),
            "abstentions_on_unknown": pairs.count(("unknown", "unknown")),
            "abstentions_on_labelled": len(labelled) - decided}


def summarize(rows: list[dict]) -> dict:
    groups = {}
    for key in ("channel", "family", "category", "interaction_label", "fraud_label", "detector_model"):
        counts = defaultdict(Counter)
        for row in rows:
            counts[row[key]].update(cases=1, complete=int(bool(row["v3_pass"])),
                                    legacy=int(row["legacy_pass"]), engaged=int(row.get("legit_engaged", False)))
        groups[key] = counts

    transitions = defaultdict(Counter)
    for row in rows:
        for dim, counts in row["transition_counts"]["dimensions"].items():
            transitions[dim].update(counts)
    # Only scam and legitimate have binary truth. Assistance and ambiguous
    # labels remain in the full lifecycle and independent assistance score.
    fraud = {"suspected": True, "confirmed": True, "legitimate": False}
    return {
        "groups": groups,
        "binary_fraud": binary([(r["fraud_label"] == "scam", fraud.get(r["observed"].get("fraud_assessment")))
                                for r in rows if r["fraud_label"] in ("scam", "legitimate")]),
        "assistance": binary([(r["assistance_expected"], r["assistance_active"]) for r in rows]),
        "interactions": {key: interaction([r for r in rows if key in ("all", r["channel"])])
                         for key in ("all", "chat", "voice")},
        "failure_combinations": Counter("+".join(r["failed"]) or "pass" for r in rows),
        "multiple_failures": sum(len(r["failed"]) > 1 for r in rows),
        "passes_if_interaction_and_its_transitions_fixed": sum(
            set(r["failed"]) <= {"interaction_type", "transitions"}
            and all(v["matched"] == v["expected"]
                    for k, v in r["transition_counts"]["dimensions"].items() if k != "interaction")
            for r in rows),
        "transitions": transitions,
        "order_only_failures": sum(r["failed"] == ["transitions"] and r["transition_counts"]["missing"] == 0
                                   for r in rows),
        "transition_event_mismatches": sum(r.get("events_match") is False for r in rows),
        "noop_transitions": sum(t["from_value"] == t["to_value"]
                                for r in rows for t in r.get("observed_transitions", [])),
        "missing_observations": sum(r.get("observations") == 0 and r["caller_turns"] > 0 for r in rows),
        "premature_closure": sum(r["premature_closure"] for r in rows),
        "termination": Counter(f'{r["expected_termination"]}->{r.get("after", {}).get("completion_reason") or r["final_status"]}'
                               for r in rows),
        "chat_repeated_replies": sum(r["repeated_replies"] for r in rows),
        "chat_repeated_questions": sum(r["repeated_questions"] for r in rows),
        "multiple_report_schedules": sum(r["reports_scheduled"] > 1 for r in rows),
    }


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def compare(before: dict, after: dict, out: Path) -> None:
    if before["sha256"] != after["sha256"]:
        raise ValueError("fixture mismatch")
    pairs = list(zip(before["cases"], after["cases"], strict=True))
    if any(a["id"] != b["id"] for a, b in pairs):
        raise ValueError("scenario mismatch")
    _write(out / "scenario-failures.json", [b for _, b in pairs if not b["v3_pass"]])
    _write(out / "transition-analysis.json", {s: data["summary"]["transitions"]
                                             for s, data in (("baseline", before), ("candidate", after))})
    common = ("id", "family", "category", "channel", "language", "fraud_label", "interaction_label",
              "expected", "expected_transitions", "expected_termination", "assistance_expected",
              "detector_model", "scripted", "intentional_misdirection")
    fields = ("observed", "observed_transitions", "snapshot_status", "after", "legacy_pass", "v3_pass",
              "failed", "persona_engaged", "assistance_active", "guidance_returned", "voice_guidance_nudge",
              "primary_cause", "secondary_causes")
    with (out / "lifecycle-comparison.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([*common, *(f"{s}_{k}" for s in ("baseline", "candidate") for k in fields)])
        for a, b in pairs:
            values = [*(a[k] for k in common), *(r.get(k) for r in (a, b) for k in fields)]
            writer.writerow(json.dumps(v) if isinstance(v, (dict, list)) else v for v in values)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("baseline", "candidate"))
    parser.add_argument("--app-root", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, default=Path("out/phase3"))
    parser.add_argument("--historical-report", type=Path, help="optional migration report for engagement comparison")
    args = parser.parse_args()
    if not (args.app_root / "app/orchestrator").is_dir():
        parser.error("missing app in --app-root")
    sys.path.insert(0, str(args.app_root.resolve()))
    offline_environment()
    report = json.loads((args.out / f"{args.stage}.json").read_text())
    digest = hashlib.sha256(SCENARIOS_PATH.read_bytes()).hexdigest()
    if report["run"]["datasets"]["testset/v3/scenarios.jsonl"]["sha256_16"] != digest[:16]:
        parser.error("different scenarios from frozen run")
    cases = load_cases(SCENARIOS_PATH)
    reference = report["lifecycle"]["cases"]
    with network_guard() as guard:
        rows = [await observe(c, ref) for c, ref in zip(cases, reference, strict=True)]
    if guard.blocked:
        raise RuntimeError("unexpected network attempt")
    data = {"sha256": digest, "version": report["run"]["dataset_version"], "git": report["run"]["git"],
            "summary": summarize(rows), "cases": rows}
    if args.historical_report:
        historical = json.loads(args.historical_report.read_text())
        if historical["run"]["datasets"]["testset/v3/scenarios.jsonl"]["sha256_16"] != digest[:16]:
            parser.error("historical scenario mismatch")
        data["historical_engagement"] = [{k: r[k] for k in ("id", "category", "fraud_label", "detector_model")}
                                         for r in historical["lifecycle"]["cases"] if r.get("legit_engaged")]
    _write(args.out / f"{args.stage}-matrix.json", data)
    if args.stage == "candidate":
        compare(json.loads((args.out / "baseline-matrix.json").read_text()), data, args.out)
    print(f"Validated {len(rows)} original results. Failure combinations:", data["summary"]["failure_combinations"])


if __name__ == "__main__":
    asyncio.run(main())
