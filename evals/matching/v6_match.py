"""Run once per frozen checkout, using its real extractor, SQLite store and matcher.

Use the repo as the working directory and include it on PYTHONPATH. The scoring
module controls upstream case states and keeps relationship annotations separate.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import platform
import statistics
import time

from app import evidence, networks
from app.extraction import extract
from app.store import Store
import v6_score


@asynccontextmanager
async def database(source=None):
    store = Store(":memory:")
    await store.init()
    try:
        if source is not None:
            await source.db.backup(store.db)
        yield store
    finally:
        await store.close()


async def transcript(store, cid, turns):
    for body in turns:
        mid = await store.add_message(cid, "scammer", body)
        for item in extract(body):
            # Match the orchestrator's grounding rule. Include excluded cases
            # deliberately so discarding their identifiers is the matcher's job.
            source, text = mid, body
            if item.source != "regex":
                history = await store.list_messages(cid)
                source = evidence.find_source(item.kind, item.value, history)
                text = next((m["text"] for m in history if m["id"] == source), "")
            await store.add_intel(cid, item.kind, item.value, source, grounded=source is not None,
                                  role=evidence.infer_role(item.kind, item.value, text))


async def seed(store, cid, record):
    # Stable case keys make top-five ties reproducible. No labels in keys or text.
    channel = "call" if record["channel"] == "voice" else record["channel"]
    await store._write(
        "INSERT INTO cases (id,channel,external_id,created_at,updated_at,synthetic) "
        "VALUES (?,?,?,datetime('now'),datetime('now'),1)", (cid, channel, cid))
    await store.update_case(cid, **record["state"])
    if channel == "playground":
        digest = hashlib.sha256(record["visitor_id"].encode()).hexdigest()
        await store._write("INSERT OR IGNORE INTO playground_sessions (digest,expires) VALUES (?,?)",
                           (digest, 4102444800))
        await store._write("INSERT INTO playground_cases (case_id,digest,mode) VALUES (?,?,'interactive')",
                           (cid, digest))
    await transcript(store, cid, record["turns"])


async def patch(store, cid, change):
    if "turns" in change:
        # A corrected transcript replaces the old text in this disposable copy.
        await store._write("DELETE FROM intel_items WHERE case_id=?", (cid,))
        await store._write("DELETE FROM messages WHERE case_id=?", (cid,))
        await transcript(store, cid, change["turns"])
    else:
        await store.update_case(cid, **change["state"])


def baseline_links(network, cid):
    """Project every existing network member and its cited messages, without script edges."""
    if not network:
        return []
    rows = []
    for other in network["case_ids"]:
        if other == cid:
            continue
        shared = []
        for field in network["shared"]:
            sources = {r["case_id"]: r["message_id"] for r in field["evidence"]}
            if cid in sources and other in sources:
                shared.append(dict(kind=field["field"], here=sources[cid], there=sources[other]))
        rows.append(dict(case_id=other, relationship="shared" if shared else "indirect",
                         shared=shared, script=None, network=True))
    return rows


async def observe(store, lookup, related):
    """Query every focal case, including all ineligible cases. No post-filter."""
    results = {}
    groups = None if related else await networks.compute_networks(store)
    cases = {r["id"]: r for r in await store._all("SELECT * FROM cases")}
    assert cases.keys() == lookup.keys()
    for cid, rid in lookup.items():
        if related:
            links = await related(store, cases[cid])
        else:
            links = baseline_links(networks.network_for_case(groups, cid), cid)
        edges = {}
        for row in links:
            other = lookup[row["case_id"]]
            assert other != rid and other not in edges
            edges[other] = {k: row[k] for k in ("relationship", "shared", "script", "network")}
        results[rid] = {"eligible": evidence.is_suspect_case(cases[cid]), "links": edges}
    return results


async def benchmark(records, related):
    """Local, warm single-case lookups with all candidates in one scope."""
    pool = [r for r in records.values() if r["channel"] != "playground"
            and r["state"]["fraud_assessment"] == "suspected" and not r["state"]["victim_report"]]
    measurements = {}
    async with database() as store:
        cases = []
        for size in (25, 100, 500):
            while len(cases) < size:
                i = len(cases)
                cid = f"c_{i:012x}"
                await seed(store, cid, pool[i % len(pool)])
                cases.append(await store.get_case(cid))
            elapsed = []
            for i in range(-3, 30):  # coprime stride, three warmups
                case = cases[(i * 37) % size]
                start = time.perf_counter_ns()
                if related:
                    await related(store, case)
                else:
                    networks.network_for_case(await networks.compute_networks(store), case["id"])
                ms = (time.perf_counter_ns() - start) / 1e6
                if i >= 0:
                    elapsed.append(ms)
            measurements[size] = dict(n=len(elapsed), distinct_inputs=min(len(pool), size),
                                      median_ms=round(statistics.median(elapsed), 3),
                                      p95_ms=round(sorted(elapsed)[math.ceil(.95 * len(elapsed)) - 1], 3),
                                      max_ms=round(max(elapsed), 3))
    return measurements


async def run(args):
    has_related = importlib.util.find_spec("app.related") is not None
    if has_related != (args.mode == "phase9"):
        raise ValueError("Select the checkout matching --mode")
    related = None
    if has_related:
        from app.related import related
    records, changes = v6_score.fixtures(args.corpus)
    lookup = {"c_" + rid.removeprefix("v6-"): rid for rid in records}
    reverse = {rid: cid for cid, rid in lookup.items()}
    assert len(lookup) == len(records)
    async with database() as frozen:
        for cid, rid in lookup.items():
            await seed(frozen, cid, records[rid])
        messages = {m["id"]: lookup[m["case_id"]] for m in await frozen._all("SELECT id,case_id FROM messages")}
        intel = [dict(case=lookup[r["case_id"]], message=r["message_id"], kind=r["kind"], value=r["value"])
                 for r in await frozen._all("SELECT * FROM intel_items WHERE grounded=1 ORDER BY id")]
        initial = await observe(frozen, lookup, related)
        print(args.mode, "initial", sum(len(row["links"]) for row in initial.values()), "directed leads", flush=True)
        events = {}
        for event, (rid, change) in changes.items():
            async with database(frozen) as clone:
                await patch(clone, reverse[rid], change)
                revised = await observe(clone, lookup, related)
                events[event] = {key: value for key, value in revised.items() if initial[key] != value}
            if len(events) % 8 == 0:
                print(args.mode, len(events), "events complete", flush=True)
    trace = dict(mode=args.mode, messages=messages, intel=intel, initial=initial, changes=events)
    if args.trace:
        args.trace.write_text(json.dumps(trace, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf8")
    report = v6_score.score(args.corpus, trace)
    report["python"] = platform.python_version()
    report["lookup_ms"] = await benchmark(records, related)
    args.out.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("baseline", "phase9"), required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trace", type=Path)
    asyncio.run(run(parser.parse_args()))
