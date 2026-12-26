"""Fixture adapter and post-hoc metrics for the frozen V6 matching challenge."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import itertools
import json


def rows(root, stem):
    with (root / (stem + ".jsonl")).open(encoding="utf8") as f:
        return [json.loads(line) for line in f]


def indexed(root, stem):
    return {r["id"]: r for r in rows(root, stem)}


def state(reason, review):
    """Oracle upstream states only. Victim cases retain a suspected assessment."""
    victim = reason in ("assistance", "victim")
    return dict(fraud_assessment="suspected" if victim or reason == "suspicious" else "legitimate",
                victim_report=int(victim), conversation_mode="assistance" if victim else "neutral",
                review_status="not_scam" if review == "rejected" else "",
                commercial_intent="promotional" if reason == "commercial" else "unknown")


def fixtures(root):
    """Only expose text, scope and case state to the runner, never pair or group labels."""
    manifest = (root / "manifest.json").read_bytes()
    assert hashlib.sha256(manifest).hexdigest() == (root / "manifest.sha256").read_text().split()[0]
    for name, checksum in json.loads(manifest)["sha256"].items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == checksum, name
    contexts = indexed(root, "contexts")
    reasons = {r["id"]: r["reason"] for r in rows(root, "labels")}
    records, changes = {}, {}
    for rid, row in indexed(root, "inputs").items():
        ctx = contexts[rid]
        records[rid] = dict(channel=row["channel"], turns=row["turns"], visitor_id=ctx["visitor_id"],
                            state=state(reasons[rid], ctx["review_status"]))
    for event, row in indexed(root, "events").items():
        p = row["patch"]
        change = dict(turns=p["turns"]) if "turns" in p else dict(state=state(p["reason"], p["review_status"]))
        changes[event] = row["target"], change
    return records, changes


def metrics(expected, predicted):
    tp, fp, fn = len(expected & predicted), len(predicted - expected), len(expected - predicted)
    return dict(tp=tp, fp=fp, fn=fn, precision=round(tp / (tp + fp), 5) if tp + fp else None,
                recall=round(tp / (tp + fn), 5) if tp + fn else None,
                f1=round(2 * tp / (2 * tp + fp + fn), 5) if 2 * tp + fp + fn else None)


def pair(a, b):
    return tuple(sorted((a, b)))


def leads(observed, field=None):
    return {pair(a, b) for a, case in observed.items() for b, edge in case["links"].items()
            if field is None or edge[field]}


def components(observed, edges):
    """Scorer only. Leave any out-of-scope or excluded link visible as an error."""
    adjacent = defaultdict(set)
    for a, b in edges:
        adjacent[a].add(b)
        adjacent[b].add(a)
    found = {}
    for rid, case in observed.items():
        if rid in found:
            continue
        if not case["eligible"] and rid not in adjacent:
            found[rid] = None
            continue
        seen, pending = set(), [rid]
        while pending:
            key = pending.pop()
            if key not in seen:
                seen.add(key)
                pending.extend(adjacent[key] - seen)
        found.update(dict.fromkeys(seen, frozenset(seen)))
    return found


def group_pairs(groups):
    return {key for g in set(groups.values()) if g for key in itertools.combinations(sorted(g), 2)}


def pair_report(pairs, observed, inferred):
    prediction = leads(observed)
    exact = leads(observed, "shared")
    scripts = leads(observed, "script")
    networks = leads(observed, "network")
    universe = {(p["a"], p["b"]) for p in pairs}
    gold = {(p["a"], p["b"]) for p in pairs if p["related"]}
    gold_exact = {(p["a"], p["b"]) for p in pairs if p["related"] and p["support"]["identifiers"]}
    gold_script = {(p["a"], p["b"]) for p in pairs if p["related"] and p["support"]["script_id"]}
    category, exclusions = {}, {}
    for p in pairs:
        key = (p["a"], p["b"])
        result = category.setdefault(p["category"], Counter(total=0, returned=0, exact=0, script=0,
                                                            network=0, inferred=0))
        result.update(total=1, returned=int(key in prediction), exact=int(key in exact), script=int(key in scripts),
                      network=int(key in networks), inferred=int(key in inferred))
        if p["category"] == "excluded":
            support = p["support"]
            x = exclusions.setdefault(support["reason"], Counter(total=0, collisions=0, returned=0, inferred=0))
            x.update(total=1, collisions=int(bool(support["identifiers"] or support["script_id"])),
                     returned=int(key in prediction), inferred=int(key in inferred))
    return dict(pairs=len(universe), positives=len(gold),
                returned=metrics(gold, prediction & universe),
                direct=metrics(gold_exact | gold_script, (exact | scripts) & universe),
                exact_signal=metrics(gold_exact, exact & universe),
                script_signal=metrics(gold_script, scripts & universe),
                network_membership=metrics(gold, networks & universe),
                inferred_components=metrics(gold, inferred & universe),
                categories=category, exclusions=exclusions)


def citations(trace, labels):
    """Validate message ownership and literal identifier support at each cited turn."""
    turns = defaultdict(list)
    for mid, rid in sorted((int(m), r) for m, r in trace["messages"].items()):
        turns[rid].append(mid)
    expected = {(rid, turns[rid][item["turn"]], item["type"], item["value"])
                for rid, label in labels.items() for item in label["support"]["identifiers"]}
    actual = {(r["case"], r["message"], r["kind"], r["value"]) for r in trace["intel"]
              if r["kind"] in ("url", "upi")}
    evidence = defaultdict(set)
    for rid, mid, kind, val in actual & expected:
        evidence[rid, mid, kind].add(val)
    counts = Counter(exact_citations=0, exact_invalid=0, script_citations=0, script_invalid=0)
    for a, case in trace["initial"].items():
        for b, edge in case["links"].items():
            for ref in edge["shared"]:
                matching = evidence[a, ref["here"], ref["kind"]] & evidence[b, ref["there"], ref["kind"]]
                counts.update(exact_citations=1, exact_invalid=int(not matching))
            if edge["script"]:
                valid = edge["script"]["sources"] == [turns[a], turns[b]]
                counts.update(script_citations=1, script_invalid=int(not valid))
    return dict(identifier_message_tuples=metrics(expected, actual), directed_leads=counts)


def projection(expected):
    result = {i: frozenset(g) for g in expected["groups"] for i in g}
    result.update({i: frozenset([i]) for i in expected["singletons"]})
    result.update(dict.fromkeys(expected["ineligible"]))
    return result


def event_report(root, trace):
    initial = trace["initial"]
    base_edges = leads(initial)
    base_groups = components(initial, base_edges)
    base_members = group_pairs(base_groups)
    counts = {}
    errors = defaultdict(list)
    for event, row in indexed(root, "events").items():
        observed = initial | trace["changes"][event]
        edges = leads(observed)
        groups = components(observed, edges)
        before, after = projection(row["before"]), projection(row["expected"])
        assert before.keys() == after.keys()
        old, new = group_pairs(before), group_pairs(after)
        members = group_pairs(groups)
        matched = all(groups[i] == group for i, group in after.items())
        had_match = all(base_groups[i] == group for i, group in before.items())
        target = row["target"]
        removed = target in row["expected"]["ineligible"]
        stale = any(target in key for key in edges)
        excluded = {i for i, r in observed.items() if not r["eligible"]}
        c = counts.setdefault(row["op"], Counter())
        c.update(events=1, groups_before_exact=int(had_match), groups_after_exact=int(matched),
                 groups_both_exact=int(had_match and matched), target_exclusions=int(removed),
                 target_exclusions_with_prior_lead=int(removed and any(target in key for key in base_edges)),
                 excluded_target_still_linked=int(removed and stale),
                 all_excluded_links=sum(bool(excluded.intersection(key)) for key in edges),
                 expected_pair_removals=len(old - new), prior_visible_removals=len((old - new) & base_edges),
                 stale_returned_pairs=len((old - new) & edges), stale_inferred_pairs=len((old - new) & members),
                 expected_pair_additions=len(new - old), returned_additions=len((new - old) & edges),
                 inferred_additions=len((new - old) & members),
                 unrelated_membership_changes=sum(key[0] not in before and key[1] not in before
                                                  for key in members ^ base_members))
        if not matched:
            errors[row["op"]].append(event)
    return dict(by_operation=counts, group_misses=errors)


def script_diagnostics(inputs, pairs):
    """Re-evaluate only the annotated script positives after prediction to attribute misses."""
    from app import campaigns
    tokens = {rid: [t for t in campaigns.normalise_tokens("\n".join(r["turns"])) if not t.startswith("<")]
              for rid, r in inputs.items()}
    counts = Counter()
    for p in pairs:
        if not p["related"] or not p["support"]["script_id"]:
            continue
        a, b = tokens[p["a"]], tokens[p["b"]]
        if min(len(set(a)), len(set(b))) < 8:
            counts["short"] += 1
        elif len(set(a) & set(b)) < 5:
            counts["insufficient_shared_tokens"] += 1
        elif campaigns._compare(a, {"other": [b]})["score"] < campaigns.JOIN_THRESHOLD:
            counts["below_threshold"] += 1
        else:
            counts["passes"] += 1
    return dict(threshold=campaigns.JOIN_THRESHOLD, pairs=counts)


def score(root, trace):
    labels, inputs = indexed(root, "labels"), indexed(root, "inputs")
    all_pairs = rows(root, "pairs_all")
    observed = trace["initial"]
    assert set(observed) == set(labels) == set(inputs)
    edges = leads(observed)
    groups = components(observed, edges)
    inferred = group_pairs(groups)
    wanted = {frozenset(rid for rid, l in labels.items() if l["expected_group"] == group)
              for group in {l["expected_group"] for l in labels.values()} if group}
    found = {g for g in groups.values() if g and len(g) > 1}
    result = dict(mode=trace["mode"], cases=len(observed), states=Counter(r["reason"] for r in labels.values()),
                  eligible=sum(r["eligible"] for r in observed.values()),
                  disagreement_with_controlled_state=sum(observed[k]["eligible"] != l["eligible"]
                                                         for k, l in labels.items()),
                  directed_leads=sum(len(r["links"]) for r in observed.values()),
                  asymmetric_pairs=sum(a not in observed[b]["links"] or b not in observed[a]["links"]
                                       for a, b in edges),
                  cases_with_leads=sum(bool(r["links"]) for r in observed.values()),
                  exact_group_sets=metrics(wanted, found), evidence=citations(trace, labels),
                  all=pair_report(all_pairs, observed, inferred),
                  sample=pair_report(rows(root, "pairs"), observed, inferred),
                  events=event_report(root, trace))
    for dim in ("channel", "language"):
        result[dim] = {}
        for value in sorted({r[dim] for r in inputs.values()}):
            focal = {k for k, r in inputs.items() if r[dim] == value}
            expected = {key for p in all_pairs if p["related"] for key in
                        [(p["a"], p["b"]), (p["b"], p["a"])] if key[0] in focal}
            actual = {(a, b) for a in focal for b in observed[a]["links"]}
            result[dim][value] = metrics(expected, actual)
    if trace["mode"] == "phase9":
        result["script_diagnostics"] = script_diagnostics(inputs, all_pairs)
    return result
