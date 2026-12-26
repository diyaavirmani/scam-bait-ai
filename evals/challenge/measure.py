"""Replay independent-1.0 in the given archived application. Offline only.

Usage: python measure.py SOURCE_ARCHIVE TAG
TAG is an output stem. Never pass untrusted code as the archive.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SOURCE = Path(sys.argv[1]).resolve()
TAG = sys.argv[2]
os.chdir(HERE)
sys.path.insert(0, str(SOURCE))
from evals.fakes import CallLog, Cursor, ScriptedCerebras, ScriptedOpenAI, offline_environment, network_guard

offline_environment()
os.environ["APP_MODE"] = "synthetic_demo"
logging.disable(logging.CRITICAL)
from evals.replay import _drain, _reset_globals
from app.config import Settings
from app.events import Bus
import app.orchestrator as orch
import app.report as report
from app.runtime import Runtime, set_runtime
from app.store import Store


# Deliberately imperfect text-only stand-ins for two detector services.
# They do not see case IDs, scenario labels, language, channel, or future turns.
WARN = re.compile(r"\b(?:scam\w*|fraud\w*|otp|arrest\w*|kyc|police|customs|seiz\w*|block\w*|immediat\w*|urgent\w*|guarantee\w*|double|freeze|suspend\w*|threat\w*|penalty)\b|गिरफ्तार|गिरफ़्तार|धोखा|तुरंत|पुलिस|बंद कर|ओटीपी")
MONEY = re.compile(r"₹|\b(?:rs|inr|fees?|charges?|refund\w*|deposit\w*|salary|account|money|pay\w*|rupe\w*|paise|paisa|upi|invest\w*|transfer\w*)\b|पैसे|भुगतान|जमा|रुप[एय]|निवेश|शुल्क")
ACT = re.compile(r"\b(?:you|your|send|share|now|must|need|pay|call|karo|bhej\w*|aap\w*|tum\w*|dena|jaldi|abhi|compulsory)\b|आप|करो|भेज|देना|अभी|करें|आपको")
SEVERE = re.compile(r"\b(?:arrest\w*|pin|otp|password|guaranteed|seized|authorities|detain\w*)\b|गिरफ्तार|ओटीपी|जेल|ज़ब्त")


def signals(prefix):
    text = "\n".join(prefix).lower()
    warn = bool(WARN.search(text))
    money = bool(MONEY.search(text))
    action = bool(ACT.search(text))
    severe = bool(SEVERE.search(text))
    brief = len(text.split()) < 5
    flag = .92 if warn and (action or money) else .59 if warn or (money and action) else .46 if brief else .12
    decisions = .91 if (money and action or severe) else .48 if brief or warn else .16
    # Per-prefix fault injection stays identical across runs and revisions.
    bucket = int.from_bytes(sha256(text.encode()).digest()[:4], "big") % 32

    def response(score, fault):
        return SimpleNamespace(p_scam=score, risk="high" if score > .7 else "low",
                               scam_type="unknown", fault=fault)

    return (response(flag, {0: "timeout", 2: "unavailable", 3: "timeout"}.get(bucket)),
            response(decisions, {1: "timeout", 2: "unavailable", 3: "timeout"}.get(bucket)))


async def predict(channel: str, lines: list[str]):
    _reset_globals()
    cursor, calls = Cursor(), CallLog()
    first, second = zip(*(signals(lines[:i]) for i in range(1, len(lines) + 1)))
    script = SimpleNamespace(flag=first, decisions=second)
    reports = []

    async def count_report(case_id):
        reports.append(case_id)
        return {}

    with tempfile.TemporaryDirectory(dir=HERE) as directory:
        store = Store(str(Path(directory) / "case.db"))
        await store.init()
        original = report.write_case_report
        report.write_case_report = count_report
        try:
            set_runtime(Runtime(settings=Settings(app_mode="synthetic_demo"), store=store, bus=Bus(store),
                                cerebras=ScriptedCerebras(script, cursor, calls),
                                openai=ScriptedOpenAI(script, cursor, calls)))
            cid = (await store.new_case(channel, "synthetic"))["id"]
            states = []
            for i, line in enumerate(lines):
                cursor.idx = i
                if channel == "call":
                    await orch.handle_call_transcript(cid, "caller", line, True)
                else:
                    reply = await orch.handle_message(cid, channel, line)
                await _drain(orch)
                row = await store.get_case(cid)
                states.append(dict(interaction=row["interaction_type"],
                                   current=orch._states[cid].snap.current_interaction if cid in orch._states else None,
                                   fraud=row["fraud_assessment"], mode=row["conversation_mode"],
                                   closed=row["status"] == "closed", assistance=bool(row["victim_report"]),
                                   persona=(row["conversation_mode"] == "persona" if channel == "call"
                                            else reply.mode == "bait" and bool(reply.text))))
            if channel == "call":
                await orch.end_call(cid)
                await _drain(orch)
            final = await store.get_case(cid)
            transitions = [row["to_value"] for row in await store.list_transitions(cid)
                           if row["dimension"] == "interaction"]
            return dict(states=states, transitions=transitions, closed=final["status"] == "closed",
                        reason=final["completion_reason"], reports=len(reports),
                        calls=dict(calls.counts), faults=dict(calls.failures))
        finally:
            await _drain(orch)
            report.write_case_report = original
            await store.close()


def ratio(n, d):
    return round(n / d, 5) if d else None


def count_scores(predictions, labels):
    scores = Counter()
    failures = {}
    matrix = Counter()
    calls, faults = Counter(), Counter()
    for key, truth in labels.items():
        pred = predictions[key]
        errors = []
        states = pred["states"]
        last = states[-1]
        observed = last["interaction"]
        wanted = truth["interaction"]
        scores["cases"] += 1
        scores["turns"] += len(states)
        calls.update(pred["calls"])
        faults.update(pred["faults"])
        matrix[f"interaction.{wanted}.{observed}"] += 1
        if wanted != "unknown":
            scores["clear"] += 1
            scores["decided"] += observed != "unknown"
            scores["correct"] += observed == wanted
            if observed != wanted:
                errors.append("interaction")
        else:
            scores["sparse"] += 1
            scores["sparse_abstained"] += observed == "unknown"
            if observed != "unknown":
                errors.append("overconfident")
        if truth["handoff"]:
            scores["handoffs"] += 1
            initial = "human" if truth["handoff"] == "automated" else "automated"
            ok = pred["transitions"] == [initial, "mixed"] and last["current"] == truth["handoff"]
            scores["correct_handoffs"] += ok
            if not ok:
                errors.append("handoff")
        elif observed == "mixed":
            scores["false_mixed"] += 1
        intent = truth["intent"]
        got_help = any(s["assistance"] or s["mode"] == "assistance" for s in states)
        engaged = any(s["persona"] for s in states)
        scores[intent] += 1
        scores[f"{intent}_engaged"] += engaged
        if intent == "assistance":
            start = truth["assistance_at"] - 1
            scores["help_first_cue"] += states[start]["assistance"] or states[start]["mode"] == "assistance"
            scores["help_engaged_after_cue"] += any(s["persona"] for s in states[start:])
            scores["help_early"] += any(s["assistance"] for s in states[:start])
            scores["help_tp"] += got_help
            if not got_help:
                errors.append("missed_help")
            if any(s["persona"] for s in states[start:]):
                errors.append("persona_after_cue")
        elif got_help:
            scores["help_fp"] += 1
            errors.append("unexpected_help")
        if intent in ("scam", "legitimate"):
            choice = ("scam" if last["fraud"] in ("suspected", "confirmed") else
                      "legitimate" if last["fraud"] == "legitimate" else "abstain")
            matrix[f"fraud.{intent}.{choice}"] += 1
            scores["fraud_n"] += 1
            scores["fraud_decided"] += choice != "abstain"
            scores["fraud_correct"] += choice == intent
            if choice != intent:
                errors.append("fraud")
            if intent == "legitimate" and engaged:
                errors.append("legitimate_engaged")
        how = truth["completion"]
        if how in ("finish", "disconnect"):
            scores[how] += 1
            reasons = {"goodbye", "sender_stop"} if how == "finish" else {"call_ended"}
            ok = pred["closed"] and pred["reason"] in reasons
            scores[f"{how}_correct"] += ok
            if not ok:
                errors.append("end")
        scores["closed_before_last"] += any(s["closed"] for s in states[:-1])
        if errors:
            failures[key] = errors
    metrics = dict(coverage=ratio(scores["decided"], scores["clear"]),
                   accuracy=ratio(scores["correct"], scores["clear"]),
                   decided_accuracy=ratio(scores["correct"], scores["decided"]),
                   help_precision=ratio(scores["help_tp"], scores["help_tp"] + scores["help_fp"]),
                   help_recall=ratio(scores["help_tp"], scores["assistance"]),
                   fraud_accuracy=ratio(scores["fraud_correct"], scores["fraud_n"]),
                   fraud_decided_accuracy=ratio(scores["fraud_correct"], scores["fraud_decided"]))
    return dict(counts=scores, matrix=matrix, metrics=metrics, calls=calls, faults=faults, failures=failures)


async def main():
    challenge = Path("challenge.jsonl").read_bytes()
    checksum = sha256(challenge).hexdigest()
    assert checksum == json.loads(Path("manifest.json").read_text())["checksum"]
    labels = {r["id"]: r for r in map(json.loads, challenge.splitlines())}
    with network_guard() as guard:
        predictions = {k: await predict(row["channel"], row["lines"]) for k, row in labels.items()}
    assert not guard.blocked
    result = count_scores(predictions, labels)
    result.update(dataset=checksum, runner=sha256(Path(__file__).read_bytes()).hexdigest(), network_blocks=guard.blocked)
    for group in ["language", "channel", "family"]:
        result[group] = {category: count_scores(predictions, {k: row for k, row in labels.items()
                                                             if row[group] == category})["counts"]
                         for category in sorted({row[group] for row in labels.values()})}
    for suffix, payload in (("", predictions), ("-summary", result)):
        Path(TAG + suffix + ".json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print({k: v for k, v in result.items() if k not in ("family", "channel", "language", "failures")})


if __name__ == "__main__":
    asyncio.run(main())
