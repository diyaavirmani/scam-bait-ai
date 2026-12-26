"""Offline decision comparison. Run python -m evals.strategies from the repository root.

Each arm sees the same history through the final sender turn and the same scripted
scores for that turn. These are deliberately correlated synthetic inputs. The
comparison isolates the detector, bypassing assistance gating, voice batches and
persona work. Use the frozen lifecycle replay for actual orchestration counts.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import statistics
from collections import Counter
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from evals.dataset import SCENARIOS_PATH
from evals.fakes import network_guard, offline_environment
from evals.metrics import ratio
from evals.phase3 import binary
from evals.schema import DATASET_VERSION, EvalCase, load_cases

ARMS = {
    "A": "Original E2, both detectors in parallel",
    "B": "Cerebras alone",
    "C": "OpenAI Decisions alone",
    "D": "Sequential E2, Decisions only for a missing or in-band primary score",
    "E": "Production detect_opening with conditional requests and conflict review",
}


async def measure(case: EvalCase, arm: str) -> dict:
    from app.detection import ensemble
    from app.detection.prefilter import prefilter
    from app.models import Verdict

    turns = [m for m in case.turns if m.role != "system"]
    positions = [i for i, m in enumerate(turns) if m.role == "caller"]
    if not positions:
        return {"verdict": "unknown", "calls": {}, "failures": 0, "us": None, "disagree": None}
    window = [{"role": "scammer" if m.role == "caller" else "persona", "text": m.text}
              for m in turns[:positions[-1] + 1]]
    calls, answers = Counter(), {}
    cfg = ensemble.load_config()

    async def scripted(provider, steps):
        calls[provider] += 1
        await asyncio.sleep(0)  # yield to other tasks, no simulated network or inference delay
        step = steps[min(len(positions), len(steps)) - 1]
        answers[provider] = Verdict(source=provider, available=step.fault is None, error=step.fault,
                                    p_scam=step.p_scam, scam_type=step.scam_type, risk=step.risk)
        return answers[provider]

    async def flag(*args, **kwargs):
        return await scripted("cerebras", case.replay.flag)

    async def decisions(*args, **kwargs):
        return await scripted("decisions", case.replay.decisions)

    with patch.object(ensemble, "cerebras_flag", flag), patch.object(ensemble, "decisions_verdict", decisions):
        start = perf_counter_ns()
        if arm == "E":
            result = await ensemble.detect_opening(window, "offline")
        else:
            context = ensemble.decision_context(window)
            regex = prefilter(context[-1]["text"])["score"]
            if arm == "A":
                await asyncio.gather(flag(), decisions())
            elif arm == "B":
                await flag()
            elif arm == "C":
                await decisions()
            elif arm == "D":
                first = await flag()
                if not first.available or cfg["lo"] < first.p_scam < cfg["hi"]:
                    await decisions()
            else:
                raise ValueError("unknown arm")
            result = ensemble.combine(answers.get("cerebras"), answers.get("decisions"), regex, cfg)
        us = (perf_counter_ns() - start) / 1000
    disagree = None
    if result.p_cerebras is not None and result.p_decisions is not None:
        disagree = (result.p_cerebras >= .5) != (result.p_decisions >= cfg["decisions_threshold"])
    return {"calls": dict(calls), "failures": sum(not answer.available for answer in answers.values()),
            "verdict": result.verdict, "us": us, "disagree": disagree}


async def compare(cases: list[EvalCase]) -> dict:
    output = {}
    for name, description in ARMS.items():
        rows = [await measure(case, name) for case in cases]
        pairs = [(case.fraud_label == "scam", {"scam": True, "not_scam": False, "unknown": None}[row["verdict"]])
                 for case, row in zip(cases, rows) if case.fraud_label in ("scam", "legitimate")]
        calls = Counter()
        for row in rows:
            calls.update(row["calls"])
        conflicts = [r["disagree"] for r in rows if r["disagree"] is not None]
        times = sorted(r["us"] for r in rows if r["us"] is not None)
        output[name] = {
            "description": description, "rows": len(rows), "no_sender": len(rows) - len(times),
            "binary_fraud": binary(pairs), "calls": dict(calls), "requests": sum(calls.values()),
            "failures": sum(r["failures"] for r in rows), "paired_answers": len(conflicts),
            "disagreements": sum(conflicts), "disagreement_rate": ratio(sum(conflicts), len(conflicts)),
            "local_dispatch_us": {"median": statistics.median(times), "p95": times[math.ceil(.95 * len(times)) - 1]}
            if times else None,
            **{label: dict(Counter(row["verdict"] for case, row in zip(cases, rows) if case.fraud_label == label))
               for label in ("ambiguous", "assistance")},
        }
    return {
        "method": __doc__, "scoring": "All binary rows count for accuracy and positive abstentions reduce recall. "
        "Separate raw predictions on assistance and ambiguous cases are before protective routing.",
        "timing": "Local Python dispatch and scoring in microseconds on sender cases, nearest-rank p95.",
        "provider_latency_tokens_and_live_quality": "NOT MEASURED. No live or recorded provider inference.",
        "arms": output,
    }


if __name__ == "__main__":
    offline_environment()
    with network_guard() as guard:
        comparison = asyncio.run(compare(load_cases(SCENARIOS_PATH)))
    if guard.blocked:
        raise RuntimeError("Unexpected network attempt")
    comparison.update(dataset=DATASET_VERSION, sha256=hashlib.sha256(SCENARIOS_PATH.read_bytes()).hexdigest())
    path = Path("out/phase3/provider-comparison.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(comparison, indent=2) + "\n", encoding="utf-8")
    print(path)
