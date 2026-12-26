"""Score the frozen V8 traces. Uses no application or provider code."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import json
from pathlib import Path


def rows(root, name):
    return [json.loads(s) for s in (root / (name + ".jsonl")).read_text(encoding="utf8").splitlines()]


def metric(gold, seen):
    hit = len(gold & seen)
    return dict(expected=len(gold), observed=len(seen), matched=hit, missed=len(gold - seen), extra=len(seen - gold),
                precision=round(hit / len(seen), 5) if seen else None, recall=round(hit / len(gold), 5) if gold else None)


def totals(observed):
    """Diagnostic only. The application itself intentionally emits no totals."""
    values = defaultdict(Counter)
    for role, value in set(observed):
        if role in ("requested", "paid", "reward"):
            currency, amount = value.split(" ", 1)
            values[role][currency] += Decimal(amount)
    return values


def finances(labels, initial):
    expected, predicted, spans, source_refs, actual_refs, roles = set(), set(), set(), set(), set(), defaultdict(Counter)
    expected_values, actual_values, sources = set(), set(), set()
    aggregate = Counter()
    subset = defaultdict(Counter)
    ref_counts = Counter()
    examples = defaultdict(list)
    for rid, label in labels.items():
        view = initial[rid]
        for ref in label["references"]:
            ref_counts["all_occurrences"] += len(ref["occurrences"])
            expected_values.add((rid, ref["kind"], ref["value"]))
            for loc in ref["occurrences"]:
                source_refs.add((rid, ref["kind"], ref["value"], loc["turn"]))
        for ref in view["identifiers"]:
            if ref["kind"] in ("amount", "upi", "url"):
                actual_values.add((rid, ref["kind"], ref["value"]))
                actual_refs.add((rid, ref["kind"], ref["value"], ref["turn"]))
        for fact in label["financial"]:
            for loc in fact["occurrences"]:
                key = rid, fact["value"], loc["turn"], loc["start"], loc["end"]
                sources.add(key)
                expected.add((*key, fact["role"]))
        observed = view["financial"] if view["analytics"] else [r for r in view["identifiers"] if r["kind"] == "amount"]
        facts = set()
        for fact in observed:
            key = rid, fact["value"], fact["turn"], *(fact["span"] or (None, None))
            spans.add(key)
            role = {"requested_amount": "requested", "reported_paid": "paid"}.get(fact["role"], fact["role"])
            facts.add((role, fact["value"]))
            if role not in ("unspecified", "unverified"):
                predicted.add((*key, role))
        for category in label["financial_subsets"]:
            subset[category].update(cases=1, expected_facts=len(label["financial"]),
                                    matched_facts=sum((f["role"], f["value"]) in facts for f in label["financial"]))
        aggregate["product_total_fields"] += int(view["totals"] is not None)
        if label["totals"]:
            aggregate["nonempty_expected"] += 1
            aggregate["derived_nonempty_exact"] += int(totals(facts) == label["totals"])
        else:
            aggregate["empty_expected"] += 1
            aggregate["derived_false_nonempty"] += int(bool(totals(facts)))
        if "multicurrency" in label["financial_subsets"]:
            aggregate["multicurrency_cases"] += 1
            aggregate["derived_multicurrency_exact"] += int(totals(facts) == label["totals"])
    for key in sorted(expected):
        role = key[-1]
        roles[role].update(total=1, correct=int(key in predicted), span_found=int(key[:-1] in spans))
        if key not in predicted and key[0] not in examples[role] and len(examples[role]) < 3:
            examples[role].append(key[0])
    for key in predicted:
        roles[key[-1]]["predicted"] += 1
    by_value = lambda items: {(rid, value, role) for rid, value, _, _, _, role in items}
    return dict(total_occurrences=ref_counts["all_occurrences"], by_financial_subset=subset,
                distinct_financial_facts=metric(by_value(expected), by_value(predicted)),
                missing_currency=Counter(val.split()[0] for _, kind, val in expected_values - actual_values
                                         if kind == "amount"),
                identifier_values=metric(expected_values, actual_values), identifier_turns=metric(source_refs, actual_refs),
                amount_spans=metric(sources, spans), exact_role_and_span=metric(expected, predicted),
                by_role=roles, scorer_totals=aggregate, example_missed_case_ids=examples)


def direct(view, other, saved=False):
    return view["saved_links" if saved else "links"].get(other) in ("shared", "both")


def relationships(labels, inputs, trace):
    by_type = defaultdict(Counter)
    for rid, row in labels.items():
        r = row["relationship"]
        if r["outcome"] == "untested":
            continue
        other = r["other_id"]
        different = (inputs[rid]["channel"] == "playground") != (inputs[other]["channel"] == "playground")
        first, last = trace["initial"][rid], trace["after"][rid]
        for key in ("all", r["outcome"], "cross_surface" if different else "same_scope"):
            group = by_type[key]
            group.update(total=1, positive_before=int(r["direct_before"]), positive_after=int(r["direct_after"]))
            for name, view in (("before", first), ("after", last)):
                predicted, wanted = direct(view, other), r["direct_" + name]
                group[name + "_correct"] += int(predicted == wanted)
                group[name + "_false_positive"] += int(predicted and not wanted)
                group[name + "_false_negative"] += int(wanted and not predicted)
                if first["analytics"] and view["status"] == "available":
                    group[name + "_saved_scored"] += 1
                    group[name + "_saved_correct"] += int(direct(view, other, True) == wanted)
        if r["outcome"] == "indirect":
            by_type["indirect"]["indirect_before"] += int(first["links"].get(other) == "indirect")
        if r["outcome"] == "removal":
            by_type["removal"]["observable_removed"] += int(direct(first, other) and not direct(last, other))
    return by_type


def human(labels, trace):
    by_type = defaultdict(Counter)
    for rid, row in labels.items():
        human, view = row["human"], trace["after"][rid]
        action = human["outcome"]
        data = by_type[action]
        data["cases"] += 1
        if action in ("unreviewed", "unresolved"):
            data["no_item_review"] += int(not view["reviews"])
            if action == "unreviewed":
                continue
        key = [human["kind"], human["value"]]
        data["active_expected"] += int((key in view["active"]) == human["active_after"])
        if action != "unresolved":
            decision = [human["kind"], human.get("previous_value", human["value"]), action,
                        human["value"] if action == "corrected" else None]
            data["decision_recorded"] += int(decision in view["decisions"])
            data["current_report"] += int(view["status"] == "available")
            data["current_value_expected"] += int(view["status"] == "available" and
                                                  (key in view["current_values"]) == human["active_after"])
    return by_type


def matches(event, expected, view):
    """Check partial case postconditions. Missing fields never pass a strict check."""
    if "review" in expected:
        return False  # no relationship decision field
    if "status" in expected:
        return ((expected["status"] == "final") == view["closed"] and
                "totals" not in expected and "preserve_references" not in expected)
    kind = event["payload"]["kind"]
    value = expected["value"]
    if expected["outcome"] != "unresolved":
        wanted = [kind, event["before"]["value"], expected["outcome"],
                  value if expected["outcome"] == "corrected" else None]
        if wanted not in view["decisions"]:
            return False
    elif view["reviews"]:
        return False
    if ([kind, value] in view["active"]) != expected["active"]:
        return False
    if "direct_with" in expected:
        linked = direct(view, event["before"]["direct_with"])
        if linked != bool(expected["direct_with"]):
            return False
    return True


def changes(events, records):
    result = defaultdict(Counter)
    for event, record in zip(events.values(), records, strict=True):
        assert event["event_id"] == record["event_id"]
        op, before, after = event["operation"], record["before"], record["after"]
        request = events[event["duplicate_of"]] if op == "duplicate" else event
        data = result[op]
        if record["result"] == "unsupported":
            data.update(total=1, unsupported=1)
            continue
        data.update(total=1, accepted=int(record["result"] == "ok"),
                    before_matches=int(matches(request, event["before"], before)),
                    postcondition_matches=int(matches(request, event["expected"], after)),
                    current_after=int(after["status"] == "available"),
                    version_advanced=int(after["version"] > before["version"]))
        if request["operation"] == "final":
            data["closed_after"] += int(after["closed"])
            data["active_preserved"] += int(after["active"] == before["active"])
        if op == "duplicate":
            data["unchanged"] += int(before == after)
    return result


def recovery(root, events, trace):
    results = defaultdict(Counter)
    for r in rows(root, "recovery"):
        run = trace[r["test_id"]]
        event = events[r["event_id"]]
        for key in ("all", r["operation"], r["failure"]):
            data = results[key]
            data["specified"] += 1
            if run.get("unsupported"):
                data["unsupported"] += 1
                continue
            immediate = matches(event, r["expected_immediate"], run["immediate"])
            recovered = matches(event, r["expected_recovered"], run["recovered"])
            one = run["writes"] == r["expected_logical_writes"]
            isolated = run["unrelated_unchanged"] == r["unrelated_cases_unchanged"]
            current = run["recovered"]["status"] == "available"
            data.update(exercised=1, injected=int(run["injected"]), one_write=int(one), unrelated_preserved=int(isolated),
                        immediate_partial=int(immediate), recovered_partial=int(recovered), current_after=int(current),
                        strict=int(run["injected"] and one and isolated and immediate and recovered),
                        successful_retry=int(run["outcome"] == "ok"))
    return results


def score(root, trace, faults):
    labels = {x["id"]: x for x in rows(root, "labels")}
    inputs = {x["id"]: x for x in rows(root, "inputs")}
    events = {x["event_id"]: x for x in rows(root, "events")}
    assert labels.keys() == inputs.keys() == trace["initial"].keys() == trace["after"].keys()
    for rid, label in labels.items():
        for ref in label["references"]:
            for loc in ref["occurrences"]:
                assert inputs[rid]["turns"][loc["turn"] - 1][loc["start"]:loc["end"]] == loc["text"]
    initial = list(trace["initial"].values())
    after = list(trace["after"].values())
    files = dict(total=len(initial), current=sum(v["status"] == "available" for v in initial),
                 files_verified=sum(bool(v.get("file_ok")) for v in initial),
                 packages_verified=sum(bool(v.get("package_ok")) for v in initial),
                 structured_json=Counter(v["export_json"] for v in initial),
                 analytics_equal=sum(v["analytics_match"] for v in initial),
                 post_status=Counter(v["status"] for v in after),
                 post_json=Counter(v["export_json"] for v in after if "export_json" in v),
                 historical_json=Counter(v["historical"] for v in after if "historical" in v),
                 post_analytics_equal=sum(bool(v.get("matches_detail")) for v in after),
                 advanced_versions=sum(v["version"] > 1 for v in after))
    return dict(mode=trace["mode"], artifacts=files,
                scripted_report_calls={k: trace[k] for k in ("model_initial", "model_after_events", "model_total")},
                financial=finances(labels, trace["initial"]), relationships=relationships(labels, inputs, trace),
                human=human(labels, trace), updates=changes(events, trace["events"]), recovery=recovery(root, events, faults))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--recovery", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = score(args.corpus, json.loads(args.replay.read_text()), json.loads(args.recovery.read_text()))
    args.out.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
