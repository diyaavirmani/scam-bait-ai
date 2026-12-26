"""Opt-in smoke probe of both detectors. One synthetic input, no channel, no retries.

An estimate is not a billing limit. Verify the models and enforce account spending
limits before opting in. Default and CI invocations never construct a live client.
"""
import argparse
import asyncio
import json
import math
from time import perf_counter

from evals.live import Budget, BudgetExceeded, LiveRefused, check_live_allowed


def reserve(max_requests: int, max_usd: float) -> Budget:
    check_live_allowed("detection", max_requests, max_usd)
    if not math.isfinite(max_usd):
        raise LiveRefused("A finite spending limit is required")
    budget = Budget(max_requests, max_usd)
    for operation in ("cerebras.flag", "openai.decisions"):
        budget.charge(operation)
    return budget


async def probe(max_requests: int, max_usd: float) -> dict:
    budget = reserve(max_requests, max_usd)
    import httpx
    from app.config import Settings
    from app.detection.ensemble import detect_opening
    from app.providers.cerebras import CerebrasClient
    from app.providers.openai_client import OpenAIClient
    from app.runtime import Runtime, set_runtime

    class Metrics:
        def __init__(self):
            self.calls = []

        async def emit(self, event):
            if event.type == "metrics.speed":
                self.calls.append(event.data)

    settings, metrics = Settings(), Metrics()
    async with httpx.AsyncClient(follow_redirects=False) as client:
        set_runtime(Runtime(settings, None, metrics, CerebrasClient(settings, client, retry=False),
                            OpenAIClient(settings, client)))
        window = [{"role": "scammer", "text": "Your bank statement is ready. Never share a PIN."}]
        start = perf_counter()
        result = await detect_opening(window, "synthetic-probe")
        return {"mode": "live smoke", "reserved_requests": budget.by_step,
                "estimated_usd_ceiling": budget.usd_upper_bound, "elapsed_ms": round((perf_counter() - start)*1000),
                "metrics": metrics.calls, "decision": result.model_dump()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--max-usd", type=float)
    args = parser.parse_args()
    if not args.live:
        print("Dry run. One synthetic flag and one Decisions request planned. No calls made.")
        return
    try:
        result = asyncio.run(probe(args.max_requests, args.max_usd))
    except (LiveRefused, BudgetExceeded) as exc:
        parser.error(str(exc))
    print(json.dumps(result))
    if any(result["decision"][k] is None for k in ("p_cerebras", "p_decisions")):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
