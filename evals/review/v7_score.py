"""Score a completed V7 trace without importing the application or writing to the corpus."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path


def rows(root, stem):
    return [json.loads(line) for line in (root / f"{stem}.jsonl").read_text(encoding="utf8").splitlines()]


def observation(item):
    return item["kind"], item["value"], item["message_index"]


def actual_result(event, result):
    prior, after = result["before"], result["after"]
    item = None if not after else next((r for r in after["items"] if observation(r) == observation(event)), None)
    changed = bool(after and after["history"] != prior["history"])
    if after:
        assert 0 <= after["history"] - prior["history"] <= 1
    decision = {None: None, "confirmed": "confirm", "rejected": "reject", "corrected": "correct"}
    return dict(accepted=200 <= result["status"] < 300, changed=changed,
                revision=item["revision"] if item else None,
                decision=decision[item["decision"]] if item else None,
                corrected_value=item["corrected_value"] if item else None)


def sets(items, by_decision):
    available, verified, rejected = set(), set(), set()
    for item in items:
        key = item["kind"], item["value"]
        if by_decision:
            # Diagnostic interpretation of the stored review, independent of displayed category.
            if item["decision"] == "rejected":
                rejected.add(key)
                continue
            if item["decision"] == "corrected":
                key = item["kind"], item["corrected_value"]
            available.add(key)
            if item["decision"] in ("confirmed", "corrected"):
                verified.add(key)
        else:
            if item["available"]:
                available.add(key)
            if item["category"] == "human_reviewed":
                verified.add(key)
            if item["category"] == "rejected":
                rejected.add(key)
    return available, verified, rejected


def projection(items, peers, by_decision):
    own = sets(items, by_decision)
    kinds = ["available_kinds", "verified_kinds", "rejected_kinds"]
    out = {k: sorted({t for t, _ in values}) for k, values in zip(kinds, own)}
    if peers is not None:
        others = sets(peers, by_decision)
        for i, field in enumerate(("shared_available", "shared_verified")):
            out[field] = any(kind in ("upi", "url") for kind, _ in own[i] & others[i])
    return out


def score_checks(counts, observed, expected, peer, same_scope):
    before, after = observed["before"], observed["after"]

    def compare(label, want, got):
        name = "tp" if want and got else "fn" if want else "fp" if got else "tn"
        counts[label][name] += 1
        counts[label]["total"] += 1
        counts[label]["matched"] += int(want == got)

    assert observed["report"] in ("outdated", "available")
    compare("report_stale", expected["report_stale_after"], observed["report"] == "outdated")
    compare("report_vs_committed_change", before["history"] != after["history"], observed["report"] == "outdated")
    compare("actual_checklist_change", expected["checklist_change"], before["checklist"] != after["checklist"])
    for by_decision, prefix in [(False, "evidence"), (True, "decisions")]:
        left = projection(before["items"], peer, by_decision)
        right = projection(after["items"], peer, by_decision)
        changes = {k for k in right if left[k] != right[k]}
        compare(prefix + "_kinds_change", expected["checklist_change"], any(k.endswith("_kinds") for k in changes))
        for k in ("available_kinds", "verified_kinds", "rejected_kinds"):
            counter = counts[prefix + "_after_kinds"]
            counter[k] += int(right[k] == expected["after"][k])
        counter["all"] += int(all(right[k] == expected["after"][k] for k in right if k.endswith("_kinds")))
        counter["total"] += 1
        compare(prefix + "_relationship_change", expected["relationship_change"],
                any(k.startswith("shared_") for k in changes))
        if peer is not None:
            for field in ("shared_available", "shared_verified"):
                compare(prefix + "_" + field, expected["after"][field], right[field])
    if peer is not None:
        peer_id = expected["after"]["peer"]
        was, now = peer_id in before["direct"], peer_id in after["direct"]
        if same_scope:
            compare("in_scope_direct_after", expected["after"]["shared_available"], now)
            compare("in_scope_direct_change",
                    expected["before"]["shared_available"] != expected["after"]["shared_available"], was != now)
        else:
            compare("cross_surface_leaks_after", False, now)
            compare("cross_surface_leaks_before", False, was)


def score(root, trace):
    manifest = json.loads((root / "manifest.json").read_text())
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
    inputs = {r["id"]: r for r in rows(root, "inputs")}
    labels = rows(root, "labels")
    checks = {r["event_id"]: r for r in rows(root, "checks")}
    state = trace["initial"].copy()
    truth = {(r["id"], *observation(item)) for r in labels for item in r["observations"]}
    predicted = {(rid, *observation(item)) for rid, items in state.items() for item in items}
    stats = defaultdict(lambda: defaultdict(Counter))
    counts = defaultdict(Counter)
    errors = defaultdict(list)
    statuses = Counter()
    wrong_fields = Counter()
    processed = set()
    for event, gold, observed in zip(rows(root, "events"), rows(root, "expected"), trace["attempts"], strict=True):
        eid, rid = event["event_id"], event["id"]
        assert observed["event_id"] == eid == gold["event_id"] and observed["id"] == rid == gold["id"]
        actual = actual_result(event, observed)
        mismatch = [field for field, result in actual.items() if gold[field] != result]
        wrong_fields.update(mismatch)
        statuses[observed["status"]] += 1
        # No visitor review route existed in Phase 9. A route-level 404 cannot
        # demonstrate unsupported-value or stale-request handling.
        missing_route = trace["mode"] == "phase9" and observed["visitor"]
        if missing_route:
            assert observed["status"] == 404
        outcome = not missing_route and not mismatch
        if not outcome:
            errors[gold["category"]].append(eid)
        channel = inputs.get(rid, {}).get("channel", "missing")
        for key, label in (("overall", "all"), ("category", gold["category"]), ("channel", channel),
                           ("kind", event["kind"]), ("language", inputs.get(rid, {}).get("language", "missing"))):
            stats[key][label].update(total=1, exact=int(outcome), accepted=int(actual["accepted"]),
                                     changed=int(actual["changed"]), unavailable_route=int(missing_route))
        if eid in checks:
            processed.add(eid)
            expected = checks[eid]
            assert state[rid] == observed["before"]["items"]
            peer = expected["after"].get("peer")
            same = peer and ((inputs[peer]["channel"] == "playground") == (channel == "playground"))
            score_checks(counts, observed, expected, state.get(peer), same)
            state[rid] = observed["after"]["items"]
    if trace.get("reviews_only", True):
        counts.pop("actual_checklist_change")
    assert processed == checks.keys()
    assert trace["audit"] == trace["reviews"] == stats["overall"]["all"]["changed"]
    return dict(mode=trace["mode"], operator_only=trace["operator_only"], python=trace["python"],
                participant_events=not trace.get("reviews_only", True),
                observations=dict(expected=len(truth), matched=len(truth & predicted),
                                  missing=sorted(truth - predicted), extra=sorted(predicted - truth)),
                attempts=stats, checks=counts, audit_rows=trace["audit"], review_rows=trace["reviews"],
                status_codes=statuses, wrong_fields=wrong_fields, errors=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = score(args.corpus, json.loads(args.trace.read_text(encoding="utf8")))
    print(result["mode"], result["attempts"]["overall"]["all"])
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf8")
