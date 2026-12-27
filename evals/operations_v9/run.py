"""One isolated SQLite database per transition. No live clients or message delivery."""
import argparse
import asyncio
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from app import report
from app.events import Bus
from app.extraction import extract
from app.models import Event
from app.web import api
from v8_replay import check_json, drain, fixture, seed

ROOT = Path(__file__).resolve().parent
DIGESTS = {
    "inputs": "4d38daa12a8ab484b9da96a74cf06b0906cbd45c5c0fd3d00e10520ead1877c2",
    "expected": "8f8b4abfa75d716d6ad73aa77acd3eacd2795954455100a5fb6ba325da8f5a46",
}


def load(name):
    raw = (ROOT / (name + ".jsonl")).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == DIGESTS[name]
    return [json.loads(line) for line in raw.splitlines()]


async def observe(folder, row, elapsed, single_support):
    async with fixture(folder) as (rt, _):
        store = rt.store
        cid = await seed(store, row, is_open=not row["closed"])
        peer = None
        if row["peer"]:
            # The original fixture also gave the peer the replacement. That leaves an
            # independent link. Test the single-support contract separately.
            lines = row["turns"][:1] if single_support and row.get("replacement") else row["turns"]
            peer = await seed(store, dict(id="neighbor", turns=["Reference " + line for line in lines],
                                          channel="sms"))
        other = await seed(store, dict(id="unrelated", turns=["Delivery received."], channel="telegram"))
        await report.write_case_report(other)
        if peer:
            await report.write_case_report(peer)
        start = perf_counter()
        first = await report.write_case_report(cid)
        elapsed["write_report"].append((perf_counter() - start) * 1000)
        prior = await api.case_detail(cid)
        control = await api.case_detail(other)
        established = bool(prior["related"])
        invalidated = False
        action = None
        for command in row["steps"]:
            if command == "duplicate":
                await api.review_evidence_item(cid, action)
            elif command in ("confirmed", "rejected", "cleared", "corrected"):
                action = api.EvidenceReviewIn(kind=row["kind"], value=row["target"], decision=command,
                                              corrected_value=row.get("replacement"),
                                              expected_revision=len(prior["item_reviews"]))
                start = perf_counter()
                await api.review_evidence_item(cid, action)
                elapsed["save_review"].append((perf_counter() - start) * 1000)
            elif command in ("restart", "recover"):
                if command == "restart":
                    await store.close()
                    await store.init()
                    rt.bus = Bus(store)
                rt.bus.report_refresh.recover()
            else:
                kind = {"metrics": "metrics.speed", "invalidation": "network.invalidated",
                        "interruption": "case.summary"}.get(str(command), "message.received")
                if kind == "message.received":
                    body = command["sender"]
                    mid = await store.add_message(cid, "scammer", body)
                    for item in extract(body):
                        await store.add_intel(cid, item.kind, item.value, mid)
                    body = dict(message_id=mid, role="scammer", text=body)
                else:
                    body = dict(report_status="generating") if kind == "case.summary" else {}
                await rt.bus.emit(Event(case_id=cid, type=kind, channel=prior["case"]["channel"], data=body))
            pending = await api.case_detail(cid)
            invalidated |= pending["report_state"]["status"] != "available"
            await drain()
            if isinstance(command, dict):
                await api.finish_case(cid)
                await drain()
            if command in ("confirmed", "rejected") and command != row["steps"][-1]:
                prior = await api.case_detail(cid)
                first = prior["report_state"]["report"] or first
                invalidated = False

        result = await api.case_detail(cid)
        state = result["report_state"]
        saved = state["report"] or {}
        records = [r for r in result["evidence_records"] if r["kind"] == row["kind"]]
        enabled = [r for r in records if r["suspect"]]
        ids = {m["id"] for m in result["messages"] if m["case_id"] == cid and m["role"] == "scammer"}
        sources = all(r["message_id"] in ids and all(ref["message_id"] in ids and ref["case_id"] == cid
                                                    for ref in r["sources"]) for r in records)
        source_ids = {k for r in result["evidence_records"] if r["suspect"] for k in r["intel_ids"]}
        plan = result["checklist"]
        checklist_ok = all(set(o["message_ids"]) <= ids and set(o["evidence_ids"]) <= source_ids
                           for o in plan["objectives"])
        supported = {(r["kind"], r["value"]) for r in enabled}
        actual = {(r["kind"], r["value"]) for r in saved.get("identifier_roles", []) if r["kind"] == row["kind"]}
        links = result["related"]
        peer_ok = True
        if peer:
            neighbor = await api.case_detail(peer)
            mirror = neighbor["related"]
            peer_ok = (established and bool(links) == bool(mirror)
                       and neighbor["report_state"]["status"] == "available"
                       and neighbor["report_state"]["report"]["analytics"]["related"] == mirror)
        changed = saved.get("version") != first["version"]
        metrics = dict(
            categories={r["value"]: r["category"] for r in records},
            review_history=[r["decision"] for r in result["item_reviews"]],
            shared=any(r["shared"] for r in links), version_change=changed, invalidated=invalidated,
            current=(state["status"] == "available" and saved.get("input_revision") == state["revision"]
                     and saved.get("analytics") == result["analytics"] and saved.get("checklist") == plan
                     and await check_json(cid, saved) == "ok"),
            previous_available=await check_json(cid, first, historical=changed) == "ok",
            totals=saved.get("analytics", {}).get("totals"), other_unchanged=control == await api.case_detail(other),
            checklist_sources=checklist_ok, evidence_sources=sources, report_evidence=actual == supported,
            relationship_state=peer_ok, version_once=saved.get("version") == first["version"] + int(changed))
        return metrics


async def main(path, single_support):
    path.parent.mkdir(parents=True, exist_ok=True)
    samples, timings = {}, defaultdict(list)
    rows = load("inputs")
    assert len(rows) == len({r["id"] for r in rows}) == 160
    for number, row in enumerate(rows, 1):
        samples[row["id"]] = await observe(path.parent, row, timings, single_support)
        if not number % 20:
            print(number, "transitions", flush=True)
    groups, missed = defaultdict(Counter), {}
    for row, label in zip(rows, load("expected"), strict=True):
        assert row["id"] == label["id"]
        observed = samples[row["id"]]
        expected = label["expected"] | dict(checklist_sources=True, evidence_sources=True, report_evidence=True,
                                            relationship_state=True, version_once=True,
                                            invalidated=label["expected"]["version_change"])
        errors = sorted(k for k, v in expected.items() if observed.get(k) != v)
        if errors:
            missed[row["id"]] = errors
        groups[row["family"]].update(total=1, passed=int(not errors))
    latency = {k: dict(count=len(v), median=round(median(v), 2), p95=round(sorted(v)[int(.95*len(v))], 2))
               for k, v in timings.items()}
    result = dict(single_support=single_support, passed=len(rows)-len(missed), total=len(rows), families=groups, failures=missed, ms=latency)
    path.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--single-support", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.out.resolve(), args.single_support))
