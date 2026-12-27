"""Observe V8 finalization facts without changing its inputs, scorer or canonical results.

Run with PYTHONPATH=.:tests:evals/reporting from the checkout. Results omit evidence values.
"""
import argparse
import asyncio
from collections import defaultdict
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import v8_replay
import v8_recovery
import v8_score


def observe(original):
    def additional(detail, reverse):
        state = original(detail, reverse)
        facts = (detail["report_state"]["report"] or {}).get("analytics", {})
        positions = {m["id"]: i for i, m in enumerate(detail["messages"], 1)}
        state["actual_totals"] = facts.get("totals")
        state["sources"] = [[r["kind"], r["value"], r["sources"]] for r in detail["evidence_records"] if r["suspect"]]
        state["withdrawals"] = [[positions[r["message_id"]], *r["span"]] for r in facts.get("financial_history", [])]
        return state
    return additional


def final(view, before, expected):
    if expected["status"] == "open":
        return not view["closed"]
    return (view["closed"] and view["status"] == "available" and view["actual_totals"] == expected["totals"]
            and view["sources"] == before["sources"] and view["active"] == before["active"])


def measure(root, replay, recovery):
    labels = {x["id"]: x for x in v8_replay.rows(root, "labels")}
    inputs = {x["id"]: x for x in v8_replay.rows(root, "inputs")}
    events = {x["event_id"]: x for x in v8_replay.rows(root, "events")}
    diagnostics = defaultdict(list)
    right = 0
    for step in replay["events"]:
        event = events[step["event_id"]]
        request = events.get(event.get("duplicate_of"), event)
        if step["result"] == "unsupported":
            reason = "unsupported " + event["operation"]
        else:
            ok = v8_score.matches(request, event["expected"], step["after"])
            reason = "item"
            if request["operation"] == "final":
                ok = final(step["after"], step["before"], event["expected"])
                reason = "final totals and sources"
            if event["operation"] == "duplicate":
                ok &= step["before"] == step["after"]
                reason += " duplicate"
            ok &= step["result"] == "ok" and step["after"]["status"] == "available"
            right += ok
            if not ok:
                reason += " failed"
        diagnostics[reason].append(event["event_id"])

    recovered = 0
    for row in v8_replay.rows(root, "recovery"):
        event = events[row["event_id"]]
        item = recovery[row["test_id"]]
        reason = "recovery"
        if item.get("unsupported"):
            reason += " unsupported " + row["operation"] + " " + row["failure"]
        else:
            now, after = item["immediate"], item["recovered"]
            immediate = v8_score.matches(event, row["expected_immediate"], now)
            ok = v8_score.matches(event, row["expected_recovered"], after)
            if event["operation"] == "final":
                reason += " final totals and sources"
                immediate = final(now, item["initial"], row["expected_immediate"])
                ok = final(after, item["initial"], row["expected_recovered"])
            elif not immediate and row["phase"] == "pre_commit":
                # Still require rejection of the failed write, plus an unchanged actual snapshot.
                if event["operation"] == "correction":
                    assert all(event["before"]["value"] not in t for t in inputs[event["id"]]["turns"])
                    reason += " prior value absent"
                elif event["operation"] == "reject":
                    peer = event["before"]["direct_with"]
                    assert (inputs[peer]["channel"] == "playground") != (inputs[event["id"]]["channel"] == "playground")
                    reason += " cross surface peer"
                else:
                    raise AssertionError(row["test_id"])
                immediate = now == item["initial"]
            ok &= (immediate and item["injected"] and item["writes"] == row["expected_logical_writes"]
                   and item["unrelated_unchanged"] and after["status"] == "available" and item["outcome"] == "ok")
            recovered += ok
            if not ok:
                reason += " failed"
        diagnostics[reason].append(row["test_id"])

    expected = {(cid, p["turn"], p["start"], p["end"]) for cid, label in labels.items()
                for f in label["financial"] if f["role"] == "superseded" for p in f["occurrences"]}
    observed = {(cid, *pos) for cid, item in replay["initial"].items() for pos in item["withdrawals"]}
    reference = sum(item["actual_totals"] == labels[cid]["totals"] for cid, item in replay["initial"].items())
    return dict(compatible_updates=right, compatible_recovery=recovered, initial_totals=reference,
                superseded_positions=v8_score.metric(expected, observed), operations=diagnostics)


async def run(root, out):
    out.mkdir(exist_ok=True, parents=True)
    traces = []
    for module, name in ((v8_replay, "replay"), (v8_recovery, "recovery")):
        target = out / (name + ".trace.json")
        with patch.object(module, "view", observe(module.view)):
            await module.run(SimpleNamespace(mode="phase11", corpus=root, trace=target))
        traces.append(json.loads(target.read_text()))
    for name, scorer in (("strict", v8_score.score), ("projection", measure)):
        result = scorer(root, *traces)
        (out / (name + ".json")).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    asyncio.run(run(Path("evals/challenge_v8").resolve(), args.out.resolve()))
