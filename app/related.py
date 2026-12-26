"""Case-scoped leads. Script similarity is independent of exact network membership."""
from __future__ import annotations

import asyncio
from collections import defaultdict

from app import campaigns, networks
from app.evidence import is_suspect_case, network_exclusions

MAX_CANDIDATES = 500
MAX_LINKS = 12


def script_links(cid: str, messages: list[dict], groups: list[dict]) -> tuple[dict, dict]:
    """Follow local evidence links without treating text overlap as identifier ownership.

    Compare distinct content words so reordering a demand does not hide a similar script.
    Evidence and numeric tokens never count as words. Only the case's reachable component
    is evaluated, within the same bounded and authorised candidate set.
    """
    samples = defaultdict(list)
    for m in messages:
        if len(samples[m["case_id"]]) < campaigns.MAX_CASE_MESSAGES:
            samples[m["case_id"]].append(m)
    terms = {}
    index = defaultdict(list)
    for key, rows in samples.items():
        words = {t for t in campaigns.normalise_tokens("\n".join(m["text"] for m in rows))
                 if not t.startswith("<")}
        if len(words) >= campaigns.MIN_TOKENS:
            terms[key] = {w for w in words if len(w) >= 3 and w not in campaigns._DISPLAY_STOP}
            for word in terms[key]:
                index[word].append(key)

    network = {key: group["case_ids"] for group in groups for key in group["case_ids"]}
    pending, via, matches = [cid], {cid: None}, {}
    # Record the first step on the shortest available path. Keep the exploration
    # bounded even if an unusually common script connects many records.
    while pending:
        following = []
        for key in pending:
            neighbours = set(network.get(key, ()))
            if key in terms:
                overlap = defaultdict(int)
                for word in terms[key]:
                    for other in index[word]:
                        overlap[other] += 1
                for other, common in overlap.items():
                    if key == other or common < 5:
                        continue
                    similarity = common / (len(terms[key]) * len(terms[other])) ** 0.5
                    if similarity >= campaigns.JOIN_THRESHOLD:
                        neighbours.add(other)
                        if key == cid:
                            matches[other] = {"similarity": round(similarity, 4),
                                              "sources": [[m["id"] for m in samples[k]] for k in (key, other)]}
            for other in sorted(neighbours):
                if other not in via:
                    via[other] = (via[key] or key) if key != cid else None
                    following.append(other)
        if len(via) > MAX_LINKS:
            break
        pending = following
    del via[cid]
    return matches, via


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
    scripts, via = {}, {}
    if len(channels) > 1:
        marks = ",".join("?" for _ in channels)
        texts = await store._all(
            f"""SELECT id,case_id,substr(text,1,?) AS text FROM messages
                WHERE role='scammer' AND case_id IN ({marks}) ORDER BY id""",
            (campaigns.MAX_CASE_CHARS, *channels))
        scripts, via = await asyncio.to_thread(script_links, cid, texts, groups)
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
    for other in members | via.keys():
        direct, script = shared[other], scripts.get(other)
        relationship = ("both" if script else "shared") if direct else ("similar" if script else "indirect")
        result.append({"case_id": other, "channel": channels.get(other), "relationship": relationship,
                       "shared": direct, "script": script, "network": other in members, "via": via.get(other)})
    result.sort(key=lambda r: (-len(r["shared"]), -(r["script"] or {}).get("similarity", 0), r["case_id"]))
    return result[:limit]
