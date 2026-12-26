"""Case-scoped leads. Script similarity is independent of exact network membership."""
from __future__ import annotations

import asyncio
from collections import defaultdict

from app import campaigns, networks
from app.evidence import is_suspect_case, network_exclusions

MAX_CANDIDATES = 500
MAX_LINKS = 5


def script_links(cid: str, messages: list[dict]) -> dict:
    """Use campaign tokenisation and cosine, with no assignment to a campaign."""
    samples = defaultdict(list)
    for m in messages:
        if len(samples[m["case_id"]]) < campaigns.MAX_CASE_MESSAGES:
            samples[m["case_id"]].append(m)
    tokens = {key: [t for t in campaigns.normalise_tokens("\n".join(m["text"] for m in rows))
                    if not t.startswith("<")] for key, rows in samples.items()}
    if len(set(tokens.get(cid, []))) < 8:
        return {}
    groups = {k: [v] for k, v in tokens.items() if k != cid and len(set(v) & set(tokens[cid])) >= 5}
    matches = {}
    for other, docs in groups.items():
        match = campaigns._compare(tokens[cid], {other: docs})
        if match["score"] >= campaigns.JOIN_THRESHOLD:
            matches[other] = {"similarity": round(match["score"], 4),
                              "sources": [[m["id"] for m in samples[k]] for k in (cid, other)]}
    return matches


async def related(store, case: dict, *, limit: int = MAX_LINKS) -> list[dict]:
    if not is_suspect_case(case) or not hasattr(store, "_all") or not hasattr(store, "network_rows"):
        return []
    cid = case["id"]
    playground = case["channel"] == "playground"
    if playground:
        scope = """c.channel='playground' AND c.id IN (SELECT case_id FROM playground_cases
                   WHERE digest=(SELECT digest FROM playground_cases WHERE case_id=?))"""
        args = (cid,)
        rows = await network_exclusions(store, await store.network_rows(visitor_case=cid))
        groups = networks.build_networks(rows, visitor_only=True)
    else:
        scope, args = "c.channel != 'playground'", ()
        groups = await networks.compute_networks(store)
    net = networks.network_for_case(groups, cid)
    # Bound script comparisons independently of exact identifiers. Include the focal case even when old.
    candidates = await store._all(
        f"""SELECT c.id,c.channel FROM cases c WHERE {scope} AND c.synthetic=?
            AND c.fraud_assessment IN ('suspected','confirmed') AND c.victim_report=0
            ORDER BY c.id=? DESC,c.updated_at DESC,c.id LIMIT ?""",
        (*args, int(case.get("synthetic", 0)), cid, MAX_CANDIDATES + 1))
    channels = {r["id"]: r["channel"] for r in candidates}
    if cid not in channels:
        return []
    scripts = {}
    if len(channels) > 1:
        marks = ",".join("?" for _ in channels)
        texts = await store._all(
            f"""SELECT id,case_id,substr(text,1,?) AS text FROM messages
                WHERE role='scammer' AND case_id IN ({marks}) ORDER BY id""",
            (campaigns.MAX_CASE_CHARS, *channels))
        scripts = await asyncio.to_thread(script_links, cid, texts)
    shared = defaultdict(list)
    members = set()
    if net:
        members.update(net["case_ids"])
        members.discard(cid)
        for field in net["shared"]:
            source = {s["case_id"]: s["message_id"] for s in field["evidence"] if s["message_id"]}
            if cid in source:
                for other in source.keys() - {cid}:
                    shared[other].append({"kind": field["field"], "here": source[cid], "there": source[other]})
    result = []
    for other in members | scripts.keys():
        direct, script = shared[other], scripts.get(other)
        relationship = ("both" if script else "shared") if direct else ("similar" if script else "indirect")
        result.append({"case_id": other, "channel": channels.get(other), "relationship": relationship,
                       "shared": direct, "script": script, "network": other in members})
    result.sort(key=lambda r: (-len(r["shared"]), -(r["script"] or {}).get("similarity", 0), r["case_id"]))
    return result[:limit]
