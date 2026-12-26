"""v3 splits: deterministic hash assignment, no base-scenario leakage across splits, no duplicate or near-duplicate
text across bases, and no copy of the existing datasets."""
from collections import defaultdict

from evals import dataset
from evals.leakage import v3_vs_existing
from evals.schema import load_cases
from evals.textsim import compare, normalise

CASES = load_cases(dataset.SCENARIOS_PATH)


def test_split_assignment_is_deterministic_and_salted():
    for c in CASES:
        assert dataset.split_for(c.base_scenario_id, c.scenario_family) == c.split
        assert dataset.split_for(c.base_scenario_id, c.scenario_family) == dataset.split_for(
            c.base_scenario_id, c.scenario_family)
    # the hash depends on the salt and only on the base id for hashed families
    assert dataset.bucket("v3-x-01", "a") == dataset.bucket("v3-x-01", "a")
    assert {dataset.split_for(f"v3-x-{i:02d}", "x", "s") for i in range(60)} >= {"dev", "validation", "test"}
    for fam, split in dataset.FAMILY_SPLITS.items():
        assert dataset.split_for("v3-anything-01", fam) == split


def test_variants_never_cross_splits():
    by_base = defaultdict(set)
    for c in CASES:
        by_base[c.base_scenario_id].add(c.split)
    assert all(len(s) == 1 for s in by_base.values())
    assert all(c.case_id.startswith(c.base_scenario_id) for c in CASES)


def test_dataset_checks_pass_and_salt_meets_the_coverage_rule():
    res = dataset.check(CASES)
    assert res["errors"] == []
    assert dataset.coverage_ok(CASES) == []
    assert res["stats"]["base_scenarios"] >= 100


def test_no_duplicate_text_across_splits():
    owner = {}
    for c in CASES:
        for t in c.caller_texts():
            if len(t.split()) < 6:
                continue
            n = normalise(t)
            if n in owner:
                assert owner[n] == c.base_scenario_id, (owner[n], c.case_id)
            owner[n] = c.base_scenario_id
    texts = {}
    for c in CASES:
        texts.setdefault(c.base_scenario_id, []).append(" ".join(c.caller_texts()))
    split_of = {c.base_scenario_id: c.split for c in CASES}
    bases = sorted(texts)
    for i, a in enumerate(bases):
        for b in bases[i + 1:]:
            if split_of[a] == split_of[b]:
                continue
            for ta in texts[a]:
                for tb in texts[b]:
                    assert not compare(ta, tb)["near"], (a, b)


def test_v3_does_not_copy_existing_rows():
    res = v3_vs_existing(CASES)
    assert res["exact_pairs"] == 0 and res["near_pairs"] == 0


def test_near_duplicate_rules_on_tiny_examples():
    assert normalise("  Call 98765  NOW ") == "call 00000 now"
    assert compare("Pay Rs 500 now to win", "pay rs 900 NOW to   win")["exact"]
    long = "your electricity will be disconnected tonight at nine thirty please call the officer"
    assert compare(long, "Screenshot of SMS: " + long + " is this real?")["near"]  # contained
    assert not compare("hello how are you", "the parcel is out for delivery today")["near"]
