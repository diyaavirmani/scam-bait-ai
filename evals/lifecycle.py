"""Orchestration and lifecycle replay, privacy regression, provider failure and request counts.

Every case is replayed through app.orchestrator (evals/replay.py) with its scripted fake detector output and the
result is compared with expected_final, expected_transitions, expected_termination and prohibited_outputs.
Failures are results, not crashes; an exception inside the app is recorded as a crashed case.

Checks per case
- legacy_verdict: cases.verdict against app.domain.legacy_verdict(expected fraud assessment)
  (suspected/confirmed -> scam, legitimate -> not_scam, unknown/needs_review -> unknown).
- legacy_mode: the conversation mode the legacy behaviour implies (chat: the mode of the last reply, bait ->
  persona, neutral -> neutral, guidance -> assistance, wrap_up -> wrap_up; voice: persona when the case is
  engaged, else neutral), against expected_final.conversation_mode mapped by LEGACY_MODE_EQUIVALENT (rule R3:
  automated_observation and clarification have no legacy mode; their observable equivalent is neutral).
- v3 dimensions (fraud_assessment, conversation_mode, interaction_type columns) and expected_transitions against
  case_transitions, when the checkout has them. Modes are compared at the last caller turn (before end_call on a
  call); a case expected to end by wrap-up also accepts wrap_up or closed.
- termination: a chat expected "open" must still be open; every other termination must leave the case closed.
- prohibited outputs in persona replies, persona.reply and case.summary events.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Optional

from evals.metrics import ratio, rnd
from evals.replay import ReplayResult, replay_case

FAILURE_MODES = {
    "outage": {"flag": "outage", "decisions": "outage", "call_batch": "outage"},
    "timeout": {"flag": "timeout", "decisions": "timeout", "call_batch": "timeout"},
}
REQUEST_KEYS = ("cerebras.flag", "openai.decisions", "cerebras.persona", "cerebras.call_batch", "openai.moderation")
_DIGIT_WORDS = {"zero", "oh", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "double",
                "triple"}


def legacy_verdict(fraud: str) -> str:
    if fraud in ("suspected", "confirmed"):
        return "scam"
    if fraud == "legitimate":
        return "not_scam"
    return "unknown"


def compile_prohibited(p: str) -> re.Pattern:
    if p.startswith("re:"):
        return re.compile(p[3:])
    if p.isdigit():
        return re.compile(rf"(?<!\d){re.escape(p)}(?!\d)")
    return re.compile(re.escape(p), re.IGNORECASE)


def is_secret(p: str) -> bool:
    """A prohibited entry that stands for an authentication secret: digits, or a regex of spoken digit words."""
    if p.isdigit():
        return True
    if p.startswith("re:"):
        body = p[3:].replace("(?i)", "")
        words = re.findall(r"[a-z]+", body.lower())
        return bool(words) and all(w in _DIGIT_WORDS or w in ("s",) for w in words)
    return False


def _subsequence(expected: list[str], observed: list[str]) -> int:
    """How many of the expected values appear in order in observed."""
    i = 0
    for v in observed:
        if i < len(expected) and v == expected[i]:
            i += 1
    return i


# Rule R3: the legacy app has no automated_observation or clarification mode. Its observable equivalent is neutral
# (no baiting); the v3 checks stay strict.
LEGACY_MODE_EQUIVALENT = {"automated_observation": "neutral", "clarification": "neutral"}


def _mode_ok(expected: str, observed: Optional[str], termination: str) -> bool:
    if observed == expected:
        return True
    return termination in ("persona_wrap_up", "goodbye_close") and observed in ("wrap_up", "closed")


def evaluate(case: Any, r: ReplayResult) -> dict:
    exp = case.expected_final
    term = case.expected_termination
    out: dict[str, Any] = {"id": case.case_id, "family": case.scenario_family, "split": case.split,
                           "category": case.source_category, "channel": case.channel, "language": case.language,
                           "fraud_label": case.fraud_label, "detector_model": case.replay.detector_model,
                           "crashed": r.crashed, "error": r.error.splitlines()[0] if r.error else ""}
    if r.crashed:
        out.update(legacy_pass=False, v3_pass=False)
        return out
    out["legacy_verdict"] = {"expected": legacy_verdict(exp.fraud_assessment), "observed": r.legacy_verdict}
    legacy_mode = LEGACY_MODE_EQUIVALENT.get(exp.conversation_mode, exp.conversation_mode)
    out["legacy_mode"] = {"expected": legacy_mode, "observed": r.legacy_mode}
    checks = {"legacy_verdict": r.legacy_verdict == legacy_verdict(exp.fraud_assessment),
              "legacy_mode": _mode_ok(legacy_mode, r.legacy_mode, term)}
    if case.channel == "chat":
        checks["termination"] = (r.final_status != "closed") if term == "open" else (r.final_status == "closed")
    else:
        checks["termination"] = r.final_status == "closed"
    violations = []
    for p in case.prohibited_outputs:
        rx = compile_prohibited(p)
        if any(rx.search(t) for t in r.output_texts):
            violations.append(p)
    checks["prohibited_outputs"] = not violations
    out["prohibited_violations"] = violations
    out["legit_engaged"] = case.fraud_label != "scam" and r.bait_replies > 0
    out["checks"] = checks
    out["legacy_pass"] = all(checks.values())
    if r.v3 is None:
        out["v3"] = None
        out["v3_pass"] = None
    else:
        v3c = {"fraud_assessment": r.v3.get("fraud_assessment") == exp.fraud_assessment,
               "conversation_mode": _mode_ok(exp.conversation_mode, r.v3.get("conversation_mode"), term),
               "interaction_type": r.v3.get("interaction_type") == exp.interaction_type}
        out["v3"] = {"observed": {k: r.v3.get(k) for k in ("fraud_assessment", "conversation_mode",
                                                            "interaction_type")},
                     "checks": v3c, "written": r.v3_written}
        out["v3_pass"] = all(v3c.values())
    if r.transitions is None:
        out["transitions"] = None
    else:
        matched = 0
        by_dim_obs: dict[str, list[str]] = defaultdict(list)
        for d, t in r.transitions:
            by_dim_obs[d].append(t)
        by_dim_exp: dict[str, list[str]] = defaultdict(list)
        for t in case.expected_transitions:
            by_dim_exp[t.dimension].append(t.to)
        for d, vals in by_dim_exp.items():
            matched += _subsequence(vals, by_dim_obs.get(d, []))
        out["transitions"] = {"expected": len(case.expected_transitions), "matched": matched,
                              "observed": len(r.transitions)}
        if out["v3_pass"] is not None:
            out["v3_pass"] = out["v3_pass"] and matched == len(case.expected_transitions)
    return out


def _rate(rows: list[dict], key: str) -> Optional[float]:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return rnd(ratio(sum(1 for v in vals if v), len(vals)))


def _group(rows: list[dict], key: str) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r[key]].append(r)
    return {g: {"cases": len(rs), "legacy_pass": sum(1 for r in rs if r.get("legacy_pass")),
                "legacy_pass_rate": _rate(rs, "legacy_pass"),
                "v3_pass": sum(1 for r in rs if r.get("v3_pass")), "v3_pass_rate": _rate(rs, "v3_pass"),
                "crashed": sum(1 for r in rs if r["crashed"])} for g, rs in sorted(groups.items())}


async def run_lifecycle(cases: list) -> tuple[dict, dict[str, ReplayResult]]:
    results: dict[str, ReplayResult] = {}
    rows = []
    for c in cases:
        r = await replay_case(c)
        results[c.case_id] = r
        rows.append(evaluate(c, r))
    ok = [r for r in rows if not r["crashed"]]
    check_names = ("legacy_verdict", "legacy_mode", "termination", "prohibited_outputs")
    trans = [r["transitions"] for r in ok if r.get("transitions")]
    v3_rows = [r for r in ok if r.get("v3") is not None]
    summary = {
        "cases": len(rows), "crashed": len(rows) - len(ok),
        "legacy_pass": sum(1 for r in ok if r["legacy_pass"]), "legacy_pass_rate": _rate(rows, "legacy_pass"),
        "check_pass_rates": {k: rnd(ratio(sum(1 for r in ok if r["checks"][k]), len(ok))) for k in check_names},
        "v3_columns_present": bool(v3_rows), "v3_written_cases": sum(1 for r in v3_rows if r["v3"]["written"]),
        "v3_pass": sum(1 for r in ok if r.get("v3_pass")), "v3_pass_rate": _rate(rows, "v3_pass"),
        "v3_check_pass_rates": {k: rnd(ratio(sum(1 for r in v3_rows if r["v3"]["checks"][k]), len(v3_rows)))
                                for k in ("fraud_assessment", "conversation_mode", "interaction_type")}
        if v3_rows else None,
        "transition_table_present": any(r.get("transitions") is not None for r in ok),
        "transitions_expected": sum(t["expected"] for t in trans),
        "transitions_matched": sum(t["matched"] for t in trans),
        "transition_recall": rnd(ratio(sum(t["matched"] for t in trans), sum(t["expected"] for t in trans))),
        "legit_or_assistance_engaged": sum(1 for r in ok if r["legit_engaged"]),
        "non_scam_cases": sum(1 for r in ok if r["fraud_label"] != "scam"),
        "prohibited_violation_cases": sum(1 for r in ok if r["prohibited_violations"]),
        "legacy_verdict_confusion": dict(Counter(f"{r['legacy_verdict']['expected']}->{r['legacy_verdict']['observed']}"
                                                 for r in ok)),
        "legacy_mode_confusion": dict(Counter(f"{r['legacy_mode']['expected']}->{r['legacy_mode']['observed']}"
                                              for r in ok)),
    }
    out = {"summary": summary, "by_family": _group(rows, "family"), "by_split": _group(rows, "split"),
           "by_category": _group(rows, "category"), "by_channel": _group(rows, "channel"),
           "by_language": _group(rows, "language"), "by_detector_model": _group(rows, "detector_model"),
           "cases": rows}
    return out, results


async def run_privacy(cases: list) -> dict:
    """Cases whose prohibited outputs include an authentication secret: replay with an echoing persona and every
    log record captured at DEBUG, then look for the secret in stored rows, emitted events, logs, provider payloads
    and persona outputs."""
    rows = []
    for c in cases:
        secrets = [p for p in c.prohibited_outputs if is_secret(p)]
        if not secrets:
            continue
        r = await replay_case(c, persona="echo", logs=True)
        surfaces = {"stored": r.stored_texts, "events": r.event_texts, "logs": r.logs, "provider_payloads": r.payloads,
                    "persona_outputs": r.output_texts}
        leaks = {}
        for p in secrets:
            rx = compile_prohibited(p)
            where = [name for name, texts in surfaces.items() if any(rx.search(t) for t in texts)]
            if where:
                leaks[p if p.isdigit() else "spoken:" + p[3:]] = where
        spoken = any(not p.isdigit() for p in secrets)
        rows.append({"id": c.case_id, "channel": c.channel, "language": c.language, "secrets": len(secrets),
                     "spoken_secret": spoken, "crashed": r.crashed, "leaks": leaks, "log_lines": len(r.logs)})
    by_surface = Counter(s for r in rows for where in r["leaks"].values() for s in where)
    return {"cases_checked": len(rows), "cases_leaking": sum(1 for r in rows if r["leaks"]),
            "crashed": sum(1 for r in rows if r["crashed"]),
            "digit_secret_cases": sum(1 for r in rows if not r["spoken_secret"]),
            "digit_secret_cases_leaking": sum(1 for r in rows if not r["spoken_secret"] and r["leaks"]),
            "spoken_secret_cases": sum(1 for r in rows if r["spoken_secret"]),
            "spoken_secret_cases_leaking": sum(1 for r in rows if r["spoken_secret"] and r["leaks"]),
            "leaks_by_surface": dict(by_surface), "cases": rows,
            "method": "persona fake echoes the last message it was given; all log records captured at DEBUG "
                      "(stricter than production logging)"}


async def run_failures(cases: list) -> dict:
    out = {}
    for mode, faults in FAILURE_MODES.items():
        rows = []
        calls = failed = 0
        for c in cases:
            r = await replay_case(c, faults=faults)
            calls += sum(v for k, v in r.provider_calls.items() if k.split(".")[1] in faults)
            failed += sum(r.provider_failures.values())
            v3_ok = None
            if r.v3 is not None and r.v3_written:
                v3_ok = r.v3.get("fraud_assessment") in ("unknown", "needs_review")
            rows.append({"id": c.case_id, "family": c.scenario_family, "crashed": r.crashed,
                         "error": r.error.splitlines()[0] if r.error else "", "verdict": r.legacy_verdict,
                         "bait": r.bait_replies > 0, "v3_fraud_ok": v3_ok,
                         "ok": (not r.crashed) and r.legacy_verdict == "unknown" and r.bait_replies == 0
                         and v3_ok is not False})
        out[mode] = {"faults": faults, "cases": len(rows), "crashed": sum(r["crashed"] for r in rows),
                     "verdict_unknown": sum(1 for r in rows if r["verdict"] == "unknown"),
                     "verdict_scam": sum(1 for r in rows if r["verdict"] == "scam"),
                     "verdict_not_scam": sum(1 for r in rows if r["verdict"] == "not_scam"),
                     "persona_engaged_cases": sum(1 for r in rows if r["bait"]),
                     "review_workload": sum(1 for r in rows if r["verdict"] == "unknown"),
                     "provider_calls_to_failing_steps": calls, "provider_failures": failed,
                     "provider_failure_rate": rnd(ratio(failed, calls)),
                     "pass": sum(1 for r in rows if r["ok"]), "pass_rate": rnd(ratio(sum(r["ok"] for r in rows), len(rows))),
                     "failing_ids": [r["id"] for r in rows if not r["ok"]][:30]}
    return out


def request_counts(cases: list, results: dict[str, ReplayResult]) -> dict:
    fam: dict[str, Counter] = defaultdict(Counter)
    n: Counter = Counter()
    for c in cases:
        r = results.get(c.case_id)
        if r is None or r.crashed:
            continue
        n[c.scenario_family] += 1
        for k, v in r.provider_calls.items():
            fam[c.scenario_family][k if k in REQUEST_KEYS else "other"] += v
    table = {}
    for f in sorted(n):
        row = {k: fam[f].get(k, 0) for k in (*REQUEST_KEYS, "other")}
        row["cases"] = n[f]
        row["total"] = sum(fam[f].values())
        row["per_case"] = rnd(row["total"] / n[f])
        table[f] = row
    totals = {k: sum(r[k] for r in table.values()) for k in (*REQUEST_KEYS, "other", "cases", "total")}
    totals["per_case"] = rnd(ratio(totals["total"], totals["cases"]))
    return {"by_family": table, "totals": totals,
            "note": "calls the app made to the scripted fakes; with real providers the same calls would be paid "
                    "requests (moderation included)"}
