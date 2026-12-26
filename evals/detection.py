"""Detection suite (offline): the regex prefilter feature score and app.guidance.reports_loss.

1. Real public-message splits: the prefilter threshold is chosen on detection_real_dev.jsonl only (max F1, ties to
   the higher threshold, candidates = every dev score plus 0.05, a message scores positive only when score > 0),
   exactly as scripts/eval_offline.py does, then detection_real_test.jsonl is scored once. A second test slice
   leaves out the test rows that have an exact or near twin in dev (leakage audit).
2. v3 synthetic scenarios: the same threshold on the joined caller text, scam vs legitimate (assistance and
   ambiguous cases are reported as flag rates, not in P/R), by split, category, language and channel.
3. reports_loss() on v3 cases that say whether a loss report is present (victim reports, quoted scams, family
   discussions, second-person threats, refund openers).

The prefilter is a feature, never the shipped verdict: its numbers are not the detector's accuracy.
"""
from __future__ import annotations

import json
import pathlib
from collections import defaultdict
from typing import Optional

from evals.metrics import binary, rnd

ROOT = pathlib.Path(__file__).resolve().parent.parent


def lang_group(lang: Optional[str]) -> str:
    return lang if lang in ("en", "hinglish", "hi") else "mixed"


def _load(name: str) -> list[dict]:
    return [json.loads(line) for line in open(ROOT / "testset" / name, encoding="utf-8") if line.strip()]


def _scores(rows: list[dict]) -> list[dict]:
    from app.detection.prefilter import prefilter
    out = []
    for r in rows:
        meta = r.get("metadata") or {}
        pf = prefilter(r["vars"]["message"])
        out.append({"id": meta.get("id"), "y": r["vars"]["expected"] == "scam", "lang": lang_group(meta.get("language")),
                    "category": meta.get("scam_type") or "unknown", "score": pf["score"]})
    return out


def choose_threshold(dev: list[dict]) -> tuple[float, float]:
    """Max F1 on dev (F1 rounded to 3 places as in scripts/eval_offline.py), ties to the higher threshold."""
    best_f1, best_th = -1.0, None
    for th in sorted({s["score"] for s in dev} | {0.05}):
        m = binary((r["y"], r["score"] >= th and r["score"] > 0) for r in dev)
        f1 = m["f1"] if m["f1"] is not None else 0.0
        if f1 > best_f1 or (f1 == best_f1 and best_th is not None and th > best_th):
            best_f1, best_th = f1, th
    return best_th, best_f1


def _breakdown(rows: list[dict], key: str, pred: str = "pred") -> dict:
    groups: dict[str, list] = defaultdict(list)
    for r in rows:
        groups[r[key]].append((r["y"], r[pred]))
    return {g: binary(p) for g, p in sorted(groups.items())}


def _slice(rows: list[dict]) -> dict:
    m = binary((r["y"], r["pred"]) for r in rows)
    m.update(coverage=1.0 if rows else None, abstention_rate=0.0 if rows else None, provider_failure_rate=None,
             review_workload=0)
    return m


def real_splits(leaked_test_ids: Optional[set] = None) -> dict:
    dev, test = _scores(_load("detection_real_dev.jsonl")), _scores(_load("detection_real_test.jsonl"))
    th, dev_f1 = choose_threshold(dev)
    for r in dev + test:
        r["pred"] = r["score"] >= th and r["score"] > 0
    misses = [r for r in test if r["y"] != r["pred"]]
    misses.sort(key=lambda r: (r["score"] if r["y"] else 1 - r["score"]))
    out = {
        "threshold_from_dev": th, "dev_f1_at_threshold": dev_f1, "dev": _slice(dev), "test": _slice(test),
        "test_per_language": _breakdown(test, "lang"), "test_per_category": _breakdown(test, "category"),
        "test_worst_misses": [{"id": r["id"], "gold": "scam" if r["y"] else "legit", "category": r["category"],
                               "lang": r["lang"], "score": r["score"]} for r in misses[:10]],
    }
    if leaked_test_ids:
        clean = [r for r in test if r["id"] not in leaked_test_ids]
        out["test_without_dev_twins"] = dict(_slice(clean), removed=len(test) - len(clean))
    return out


def v3_prefilter(cases: list, th: float) -> dict:
    from app.detection.prefilter import prefilter
    rows, other = [], []
    for c in cases:
        score = prefilter(" ".join(c.caller_texts()))["score"] if c.caller_texts() else 0.0
        rec = {"id": c.case_id, "score": score, "pred": score >= th and score > 0, "split": c.split,
               "category": c.source_category, "lang": c.language, "channel": c.channel, "label": c.fraud_label}
        if c.fraud_label in ("scam", "legitimate"):
            rec["y"] = c.fraud_label == "scam"
            rows.append(rec)
        else:
            other.append(rec)
    flag_rates = {}
    for label in ("assistance", "ambiguous"):
        sub = [r for r in other if r["label"] == label]
        flag_rates[label] = {"rows": len(sub), "flagged": sum(r["pred"] for r in sub),
                             "flag_rate": rnd(sum(r["pred"] for r in sub) / len(sub)) if sub else None}
    return {"threshold_from_real_dev": th, "all": _slice(rows), "per_split": _breakdown(rows, "split"),
            "per_category": _breakdown(rows, "category"), "per_language": _breakdown(rows, "lang"),
            "per_channel": _breakdown(rows, "channel"), "flag_rate_non_binary_labels": flag_rates,
            "false_positive_ids": sorted(r["id"] for r in rows if r["pred"] and not r["y"])[:20],
            "false_negative_ids": sorted(r["id"] for r in rows if r["y"] and not r["pred"])[:20]}


def v3_reports_loss(cases: list) -> dict:
    from app.guidance import reports_loss
    rows = []
    for c in cases:
        if c.expected_loss_report is None:
            continue
        rows.append({"id": c.case_id, "y": c.expected_loss_report, "pred": any(reports_loss(t) for t in c.caller_texts()),
                     "lang": c.language, "category": c.source_category, "family": c.scenario_family,
                     "channel": c.channel})
    return {"all": binary((r["y"], r["pred"]) for r in rows), "per_language": _breakdown(rows, "lang"),
            "per_category": _breakdown(rows, "category"), "per_channel": _breakdown(rows, "channel"),
            "missed_ids": sorted(r["id"] for r in rows if r["y"] and not r["pred"]),
            "false_fire_ids": sorted(r["id"] for r in rows if r["pred"] and not r["y"])}


def run(cases: list, leaked_test_ids: Optional[set] = None) -> dict:
    real = real_splits(leaked_test_ids)
    return {"real_prefilter": real, "v3_prefilter": v3_prefilter(cases, real["threshold_from_dev"]),
            "v3_reports_loss": v3_reports_loss(cases)}
