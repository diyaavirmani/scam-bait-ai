"""Supplemental controls and post-hoc diagnostics, excluded from V6 metrics."""
import argparse
import asyncio
import importlib.util
import json
from pathlib import Path

from app.evidence import review_evidence
from v6_match import database, observe, patch, seed
import v6_score as scoring


async def control():
    related = None
    if importlib.util.find_spec("app.related"):
        from app.related import related

    async with database() as store:
        # Five nodes with four consecutive shared URLs. No script evidence.
        ids = {f"c_{i:012x}": letter for i, letter in enumerate("ABCDE")}
        urls = [f"https://asset-{i}.invalid/item" for i in range(4)]
        for i, cid in enumerate(ids):
            body = " ".join(urls[max(0, i - 1):i + 1])
            await seed(store, cid, dict(channel="sms", turns=[body], state=dict(fraud_assessment="suspected")))
        bridge = list(ids)[2]

        async def check(groups):
            obs = await observe(store, ids, related)
            for a, row in obs.items():
                expected = next((set(g) - {a} for g in groups if a in g), set())
                assert expected == set(row["links"]), (a, row, expected)
                for b, edge in row["links"].items():
                    assert edge["network"] and not edge["script"]
                    assert edge["relationship"] == ("shared" if abs(ord(a) - ord(b)) == 1 else "indirect")
            return groups

        result = dict(mode="phase9" if related else "baseline", original=await check(["ABCDE"]))
        await review_evidence(store, bridge, "url", urls[1], "rejected")
        result["one_item_rejected"] = await check(["AB", "CDE"])
        await review_evidence(store, bridge, "url", urls[1], "confirmed")
        result["one_item_restored"] = await check(["ABCDE"])
        await store.update_case(bridge, victim_report=1)
        result["bridge_victim"] = await check(["AB", "DE"])
        await store.update_case(bridge, victim_report=0, fraud_assessment="legitimate", review_status="not_scam")
        result["bridge_rejected"] = await check(["AB", "DE"])
        print(json.dumps(result, sort_keys=True))


async def check_limit(root, trace):
    """Locate missing shared-identifier edges after scoring and retry with a higher display limit."""
    from app.related import related

    records, changes = scoring.fixtures(root)
    ids = {rid: "c_" + rid.removeprefix("v6-") for rid in records}
    labels = scoring.indexed(root, "labels")
    initial = scoring.rows(root, "pairs_all")
    expected = {(p["a"], p["b"]) for p in initial if p["related"] and p["support"]["identifiers"]}
    recovered = {}
    async with database() as baseline:
        for rid, cid in ids.items():
            await seed(baseline, cid, records[rid])
        for event, row in scoring.indexed(root, "events").items():
            target, change = changes[event]
            label, update = labels[target], row["patch"]
            fields = update.get("identifiers", label["support"]["identifiers"])
            values = {r["value"] for r in fields}
            revised = {key for key in expected if target not in key}
            if update.get("eligible", label["eligible"]):
                for rid, peer in labels.items():
                    if rid != target and peer["eligible"] and peer["scope"] == label["scope"]:
                        if values.intersection(r["value"] for r in peer["support"]["identifiers"]):
                            revised.add(scoring.pair(target, rid))
            actual = trace["initial"] | trace["changes"][event]
            missing = revised - scoring.leads(actual, "shared")
            if not missing:
                continue
            async with database(baseline) as store:
                await patch(store, ids[target], change)
                for a, b in missing:
                    assert len(actual[a]["links"]) == len(actual[b]["links"]) == 5
                    peers = await related(store, await store.get_case(ids[a]), limit=500)
                    assert any(r["case_id"] == ids[b] and r["shared"] for r in peers)
                recovered[event] = len(missing)
    print(json.dumps(dict(extra_exact_pairs_after_raising_limit=recovered), sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--phase9-trace", type=Path)
    args = parser.parse_args()
    asyncio.run(control())
    if args.phase9_trace:
        if not args.corpus:
            parser.error("--corpus is required with --phase9-trace")
        asyncio.run(check_limit(args.corpus, json.loads(args.phase9_trace.read_text(encoding="utf8"))))
