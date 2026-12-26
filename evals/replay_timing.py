"""Local wall time and request volume, separate from frozen scoring and provider latency.

Run once per checkout with the same Python environment and no concurrent loads.
Only aggregates are retained. A voice callback can return before background work.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import statistics
import sys
from collections import Counter
from functools import wraps
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from evals.dataset import SCENARIOS_PATH
from evals.fakes import network_guard, offline_environment
from evals.replay import replay_case
from evals.schema import load_cases


def distribution(times: list[float]) -> dict:
    ms = sorted(t * 1000 for t in times)
    return {"n": len(ms), "median_ms": round(statistics.median(ms), 3),
            "p95_ms": round(ms[math.ceil(.95 * len(ms)) - 1], 3)}


async def measure() -> dict:
    from app import orchestrator as orch
    chat, callbacks, whole = [], [], []
    calls, failures, channel = Counter(), Counter(), {}
    totals = Counter()

    def timed(function, samples):
        @wraps(function)
        async def run(*args, **kwargs):
            start = perf_counter()
            result = await function(*args, **kwargs)
            samples.append(perf_counter() - start)
            return result
        return run

    with (patch.object(orch, "handle_message", timed(orch.handle_message, chat)),
          patch.object(orch, "handle_call_transcript", timed(orch.handle_call_transcript, callbacks))):
        for case in load_cases(SCENARIOS_PATH):
            result = await replay_case(case)
            if result.crashed:
                raise RuntimeError(f"Replay failed for {case.case_id}")
            whole.append(result.seconds)
            calls.update(result.provider_calls)
            channel.setdefault(case.channel, Counter()).update(result.provider_calls)
            failures.update(result.provider_failures)
            totals["sender_turns"] += len(case.caller_texts())
            totals["report_schedules"] += result.reports_scheduled
            totals["serialized_input_chars"] += sum(map(len, result.payloads))
            closed = guided = False
            for reply in result.replies:
                if reply["mode"] == "scripted":
                    continue
                totals["degraded_chat_replies"] += int(reply["degraded"])
                totals["chat_output_after_closure"] += int(closed and bool(reply["text"]))
                totals["bait_after_guidance"] += int(guided and reply["mode"] == "bait")
                closed |= reply["closed"]
                guided |= reply["mode"] == "guidance"

    return {"chat_turn": distribution(chat), "voice_callback": distribution(callbacks),
            "whole_case_including_sqlite_setup_and_drain": distribution(whole),
            "scripted_calls": calls, "by_channel": channel, "scripted_failures": failures, **totals,
            "calls_per_turn": calls.total() / totals["sender_turns"],
            "calls_per_case": calls.total() / len(whole),
            "inference_latency_queue_retries_tokens": "NOT MEASURED. Provider doubles bypass HTTP and queues."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if not (args.app_root / "app/orchestrator").is_dir():
        parser.error("missing application")
    sys.path.insert(0, str(args.app_root.resolve()))
    offline_environment()
    with network_guard() as guard:
        data = asyncio.run(measure())
    if guard.blocked:
        raise RuntimeError("Unexpected network attempt")
    print(json.dumps(data, indent=2))
