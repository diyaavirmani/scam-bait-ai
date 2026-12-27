"""Bounded detector comparison on the synthetic demo split of original_lifecycle_167.

Defaults to an offline plan. With --live, both detectors see each final window
once. No conversation replay, external channel, follow-up, retries or raw logs.
A spending estimate cannot enforce account billing. Verify prices and set
account limits before authorising a run.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
from collections import Counter, defaultdict
from unittest.mock import patch

import httpx

from app import runtime
from app.config import Settings
from app.detection import decisions, ensemble, flag
from app.detection.prefilter import prefilter
from app.events import Bus
from app.models import Verdict
from app.persona.safety import redact_secrets
from app.providers.cerebras import CerebrasClient
from app.providers.openai_client import OpenAIClient
from evals.dataset import SCENARIOS_PATH
from evals.live import BudgetExceeded, LiveRefused, Meter, STEPS, USD_CEILING_PER_REQUEST, quiet_provider_logs, reserve
from evals.phase3 import binary
from evals.schema import DATASET_VERSION, load_cases


def samples():
    for case in load_cases(SCENARIOS_PATH):
        if case.split != "demo":
            continue
        if not case.synthetic or not case.caller_texts():
            raise LiveRefused("Expected a synthetic conversation with a sender")
        history, previous = [], {}
        for turn in case.turns:
            if turn.role == "system":
                continue
            text, _ = redact_secrets(turn.text, previous.get(turn.role, ""))
            previous[turn.role] = text
            history.append({"role": "scammer" if turn.role == "caller" else "persona", "text": text})
        while history[-1]["role"] == "persona":
            history.pop()
        yield case.fraud_label, len(case.caller_texts()), ensemble.decision_context(history)


def plan(rows, settings: Settings) -> dict:
    inputs = Counter()
    for _, _, window in rows:
        # A coarse size proxy, not a billable tokenizer. Include the schema and questions.
        inputs["cerebras"] += len(flag.SYSTEM_PROMPT + flag._window_block(window) + json.dumps(flag.FLAG_SCHEMA))
        inputs["openai"] += len(decisions.build_input(window) + json.dumps(decisions.QUESTIONS))
    return {
        "dataset": f"original_lifecycle_167/{DATASET_VERSION}/demo",
        "dataset_sha256": hashlib.sha256(SCENARIOS_PATH.read_bytes()).hexdigest(),
        "preparation": "redact-secrets / final sender decision_context / paired-v1",
        "scenarios": len(rows), "intent_counts": Counter(label for label, _, _ in rows),
        "sender_turns": sum(n for _, n, _ in rows),
        "models": {"cerebras": settings.flag_model, "openai": settings.decisions_model},
        "max_requests": 2 * len(rows), "distribution": dict.fromkeys(STEPS, len(rows)), "max_retries": 0,
        "estimated_input_tokens": {p: math.ceil(n / 3) for p, n in inputs.items()},
        "output_token_limits": {"cerebras": 150 * len(rows), "openai": None},
        "token_note": "Three characters per input token. Script, framing and tokenization vary. "
                      "Decisions output length is unknown. Cerebras shows a cap, not expected usage.",
        "usd_assumptions_per_request": {step: USD_CEILING_PER_REQUEST[step] for step in STEPS},
        "estimated_usd_ceiling": round(len(rows) * sum(USD_CEILING_PER_REQUEST[s] for s in STEPS), 6),
        "cost_note": "Full-context reservations in evals.live. "
                     "Verify current account limits and pricing before approval. No invoice data.",
    }


def strategies(window: list[dict], c: Verdict, d: Verdict) -> tuple[dict, bool]:
    """Replay identical observations through the two conditional policies."""
    cfg = ensemble.load_config()
    use_second = (ensemble.requires_opinion(window) or not ensemble._ok(c)
                  or c.p_scam > cfg["lo"] or c.risk in ("high", "critical"))
    latest = window[-1]["text"]
    raw = ensemble.adjudicate(c, d if use_second else None, prefilter(latest)["score"], cfg)
    if not use_second:
        raw.reason_code = "low_risk_primary"
    # Phase 3 contextualize at 7b23575 retained its original two patterns.
    original = raw.verdict
    if original == "scam" and ensemble._PROTECTIVE.search(latest) and not any(
            ensemble._ACTION.search(t["text"]) for t in window if t["role"] == "scammer"):
        original = "unknown"
    return {
        "cerebras": ensemble.combine(c, None, 0, cfg).verdict,
        "openai": ensemble.combine(None, d, 0, cfg).verdict,
        "phase3": original,
        "candidate": ensemble.contextualize(raw, window).verdict,
    }, use_second


async def compare(rows, settings, meter: Meter) -> dict:
    outputs, answers, opinions = defaultdict(list), defaultdict(list), 0
    async with httpx.AsyncClient(transport=meter, follow_redirects=False) as http:
        rt = runtime.Runtime(settings, None, Bus(None), CerebrasClient(settings, http, retry=False),
                             OpenAIClient(settings, http))
        with patch.object(runtime, "_runtime", rt):
            for i, (label, _, window) in enumerate(rows):
                c, d = await asyncio.gather(flag.cerebras_flag(window, f"pair-{i}"),
                                            decisions.decisions_verdict(window, f"pair-{i}"))
                answers[STEPS[0]].append(c)
                answers[STEPS[1]].append(d)
                predictions, second = strategies(window, c, d)
                opinions += second
                for arm, result in predictions.items():
                    outputs[arm].append((label, result))
                if meter.stopped:
                    break
    return {
        "providers": {step.split(".")[0]: meter.summary(step, answers[step]) for step in STEPS},
        "conditional_second_opinions": opinions,
        "scope": "Detector comparison only. Full pairs collected once. Conditional arms use only selected answers. "
                 "Refusals can overlap invalid responses. Latency measures attempted HTTP round trips.",
        "strategies": {arm: {
            "binary": binary([(label == "scam", {"scam": True, "not_scam": False, "unknown": None}[result])
                              for label, result in values if label in ("scam", "legitimate")]),
            "assistance_verdicts_before_routing": Counter(v for k, v in values if k == "assistance"),
        } for arm, values in outputs.items()},
    }


async def run_pairs(settings, max_requests, max_usd):
    rows = list(samples())
    budget = reserve(len(rows), settings, max_requests, max_usd)
    if len(rows) != 5 or runtime._runtime is not None:
        raise LiveRefused("Run the five synthetic pairs in a separate process")
    meter = Meter(httpx.AsyncHTTPTransport(retries=0, trust_env=False), budget.by_step)
    async with quiet_provider_logs():
        result = await compare(rows, settings, meter)
    complete = not meter.stopped and all(item["valid"] == len(rows) for item in result["providers"].values())
    return dict(result, complete=complete, stopped=meter.stopped, actual_requests=sum(meter.calls.values()),
                reserved_usd=budget.usd_upper_bound, reserved_requests=budget.by_step, billed_usd=None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--max-usd", type=float)
    args = parser.parse_args(argv)
    settings = Settings()
    try:
        rows = list(samples())
        report = {"mode": "dry_run", "plan": plan(rows, settings)}
        if args.live:
            report.update(mode="live", results=asyncio.run(run_pairs(settings, args.max_requests, args.max_usd)))
    except (LiveRefused, BudgetExceeded) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    if args.live and not report["results"]["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
