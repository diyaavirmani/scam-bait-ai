"""Audit of the existing evaluation data: row counts, duplicates and leakage between splits, distinct base texts,
and licensing/provenance. Reports counts and example ids only, never bulk text.

Duplicate rules are in evals/textsim.py (normalise: lower case, digits -> 0, whitespace collapsed; near: word
3-shingle Jaccard >= 0.8, or >= 0.9 containment of a text of 8+ tokens).
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from collections import Counter
from typing import Any

from evals.textsim import clusters, cross_pairs, within_pairs

ROOT = pathlib.Path(__file__).resolve().parent.parent
TESTSET = ROOT / "testset"
EXAMPLES = 8

LICENSING_ISSUE = (
    "The original split contained restricted external messages. This import uses synthetic lexical proxies "
    "for those messages. See MIGRATION.md for provenance and limits.")
REMEDIATION = ["Keep restricted inputs out of the repository and uploaded evaluation reports."]


def _load(name: str) -> list[dict]:
    path = TESTSET / name
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def _sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _promptfoo_rows(rows: list[dict]) -> list[tuple[str, str]]:
    out = []
    for i, r in enumerate(rows):
        rid = (r.get("metadata") or {}).get("id") or r.get("id") or f"row{i}"
        out.append((rid, (r.get("vars") or {}).get("message", "")))
    return out


def _pairs_summary(res: dict) -> dict:
    return {"exact_pairs": len(res["exact"]), "near_pairs": len(res["near"]),
            "exact_examples": [list(p) for p in res["exact"][:EXAMPLES]],
            "near_examples": [list(p) for p in res["near"][:EXAMPLES]]}


def row_counts() -> dict:
    out = {}
    for path in sorted(TESTSET.glob("*.jsonl")) + sorted((TESTSET / "v3").glob("*.jsonl")):
        with open(path, encoding="utf-8") as fh:
            out[str(path.relative_to(ROOT))] = {"rows": sum(1 for line in fh if line.strip()), "sha256_16": _sha(path)}
    return out


def audit() -> dict:
    dev, test = _load("detection_real_dev.jsonl"), _load("detection_real_test.jsonl")
    real, msgs = _load("real_messages.jsonl"), _load("messages.jsonl")
    deval, dsynth = _load("detection_eval.jsonl"), _load("detection_synth_tests.jsonl")
    gold = _load("extraction_gold.jsonl")
    dev_rows, test_rows = _promptfoo_rows(dev), _promptfoo_rows(test)
    real_rows = [(r["id"], r["text"]) for r in real]
    msg_rows = [(r["id"], r["text"]) for r in msgs]
    deval_rows = [(r.get("id") or f"row{i}", r["vars"]["message"]) for i, r in enumerate(deval)]
    dsynth_rows = _promptfoo_rows(dsynth)

    out: dict[str, Any] = {"row_counts": row_counts(), "comparisons": {}}
    cmp = out["comparisons"]

    # 1. real dev vs real test (the detection threshold is tuned on dev and reported on test)
    dev_ids, test_ids = {i for i, _ in dev_rows}, {i for i, _ in test_rows}
    raw = cross_pairs(dev_rows, test_rows)
    c = _pairs_summary(raw)
    leaked = sorted({p[1] for p in raw["exact"] + raw["near"]})
    test_label = {(r.get("metadata") or {}).get("id"): r["vars"]["expected"] for r in test}
    c.update(shared_ids=sorted(dev_ids & test_ids)[:EXAMPLES], shared_id_count=len(dev_ids & test_ids),
             test_rows_with_dev_twin=len(leaked), test_rows_with_dev_twin_ids=leaked,
             test_rows_with_dev_twin_labels=dict(Counter(test_label.get(i) for i in leaked)),
             within_dev=_pairs_summary(within_pairs(dev_rows)), within_test=_pairs_summary(within_pairs(test_rows)))
    cmp["detection_real_dev_vs_test"] = c

    # 2. real_messages vs messages (the real set says it was deduped against messages.jsonl)
    c = _pairs_summary(cross_pairs(real_rows, msg_rows))
    c["shared_id_count"] = len({i for i, _ in real_rows} & {i for i, _ in msg_rows})
    cmp["real_messages_vs_messages"] = c
    split_ids = dev_ids | test_ids
    real_ids = {i for i, _ in real_rows}
    cmp["real_messages_vs_dev_plus_test"] = {
        "real_rows": len(real_ids), "split_rows": len(split_ids), "in_real_not_in_splits": len(real_ids - split_ids),
        "in_splits_not_in_real": len(split_ids - real_ids)}

    # 3. detection_eval vs detection_synth_tests (two promptfoo formats of the 154 non-ambiguous messages rows)
    c = _pairs_summary(cross_pairs(deval_rows, dsynth_rows))
    by_id_e = {r.get("id"): r for r in deval}
    by_id_s = {(r.get("metadata") or {}).get("id"): r for r in dsynth}
    shared = sorted(set(by_id_e) & set(by_id_s))
    label_mismatch = [i for i in shared if by_id_e[i]["assert_label"] != by_id_s[i]["vars"]["expected"]]
    msg_by_id = {r["id"]: r for r in msgs}
    real_flagged_synth = [i for i in shared if (by_id_s[i].get("metadata") or {}).get("synthetic") is True
                          and msg_by_id.get(i, {}).get("synthetic") is False]
    c.update(shared_id_count=len(shared), label_mismatches=len(label_mismatch),
             label_mismatch_examples=label_mismatch[:EXAMPLES],
             rows_marked_synthetic_but_real_in_messages=len(real_flagged_synth),
             synthetic_flag_examples=real_flagged_synth[:EXAMPLES],
             within_detection_eval=_pairs_summary(within_pairs(deval_rows)))
    cmp["detection_eval_vs_detection_synth_tests"] = c

    # 4. other cross-set overlaps that matter for leakage
    cmp["detection_real_splits_vs_messages"] = _pairs_summary(cross_pairs(dev_rows + test_rows, msg_rows))
    gold_rows = [(r["id"], r["text"]) for r in gold]
    cmp["extraction_gold_vs_messages"] = _pairs_summary(cross_pairs(gold_rows, msg_rows))

    # 5. distinct base texts (lexical clusters; translations of one base are not merged, see limitations)
    distinct = {}
    for name, rows in (("real_messages.jsonl", real_rows), ("messages.jsonl", msg_rows),
                       ("extraction_gold.jsonl", gold_rows)):
        w = within_pairs(rows)
        groups = clusters([i for i, _ in rows], w["exact"] + w["near"])
        distinct[name] = {"rows": len(rows), "distinct_lexical_clusters": len(groups),
                          "clusters_with_2_or_more": sum(1 for g in groups if len(g) > 1),
                          "largest_cluster": len(groups[0]) if groups else 0,
                          "largest_cluster_example_ids": groups[0][:EXAMPLES] if groups else []}
    both = real_rows + msg_rows
    w = within_pairs(both)
    distinct["real_messages+messages"] = {"rows": len(both),
                                          "distinct_lexical_clusters": len(clusters([i for i, _ in both],
                                                                                    w["exact"] + w["near"]))}
    distinct["conversations.jsonl"] = {"rows": len(_load("conversations.jsonl")),
                                       "note": "6 scammer-playbook seeds, each a distinct scam type"}
    hf = [r for r in msgs if r.get("origin") == "hf"]
    distinct["messages.jsonl hf rows"] = {
        "rows": len(hf), "languages": dict(Counter(r.get("language") for r in hf)),
        "note": "5 rows per label x 7 languages from one synthetic HF set; lexical clustering cannot tell whether "
                "rows in different languages share a base, so their distinct-base count is an upper bound"}
    out["distinct_bases"] = distinct

    # 6. provenance and licences
    lic: dict[str, dict] = {}
    for name, rows in (("real_messages.jsonl", real), ("messages.jsonl", msgs)):
        lic[name] = {"by_origin": dict(Counter(r.get("origin") for r in rows)),
                     "by_licence_prefix": dict(Counter((r.get("license") or "")[:48] for r in rows)),
                     "synthetic": dict(Counter(str(r.get("synthetic")) for r in rows))}
    out["provenance"] = lic
    x_rows = sum(1 for r in real if r.get("origin") == "x_search")
    news_rows = sum(1 for r in real if r.get("origin") in ("news_quote", "advisory_quote", "kaggle_verified_source"))
    out["licensing_issue"] = {
        "issue": LICENSING_ISSUE,
        "x_post_rows_with_full_text": {"real_messages.jsonl": x_rows,
                                       "detection_real_dev.jsonl": sum(
                                           1 for r in dev if not r["metadata"].get("synthetic")),
                                       "detection_real_test.jsonl": sum(
                                           1 for r in test if not r["metadata"].get("synthetic")),
                                       "messages.jsonl (origin xpost)": sum(1 for r in msgs if r.get("origin") == "xpost")},
        "quoted_news_advisory_or_page_excerpts_in_real_messages": news_rows,
        "other_terms": ["HF bhavya2910 rows: CC BY 4.0, attribution required wherever they are redistributed"],
        "remediation": REMEDIATION,
        "action_taken": "Replaced external message text on import",
    }
    return out


def v3_vs_existing(v3_cases: list) -> dict:
    """The new v3 caller text must not copy or near-copy any existing row."""
    existing = []
    for name in ("real_messages.jsonl", "messages.jsonl", "extraction_gold.jsonl"):
        existing += [(f"{name}:{r['id']}", r["text"]) for r in _load(name)]
    v3_rows = [(f"{c.case_id}#{i}", t) for c in v3_cases for i, t in enumerate(c.caller_texts())]
    res = cross_pairs(v3_rows, existing)
    return _pairs_summary(res)


def dev_test_twins() -> set:
    """Ids of detection_real_test rows with an exact or near twin in detection_real_dev."""
    raw = cross_pairs(_promptfoo_rows(_load("detection_real_dev.jsonl")),
                      _promptfoo_rows(_load("detection_real_test.jsonl")))
    return {p[1] for p in raw["exact"] + raw["near"]}
