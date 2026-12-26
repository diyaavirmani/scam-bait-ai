"""Metric functions. Every ratio is None when undefined (0/0); nothing is silently counted as 0 or as a scam.

binary():      TP/FP/FN/TN, precision, recall, F1, FPR, FNR, accuracy on (gold, predicted) booleans.
abstaining():  the same on decided rows only, with coverage, abstention rate and review workload; a None
               prediction is an abstention (unknown), never a positive.
multiclass():  per-class precision/recall, confusion matrix, strict accuracy (unknown counts as wrong), decided
               accuracy (unknown rows left out), coverage and unknown rate.
field_scores(): per-field TP/FP/FN, precision, recall, F1 and exact-match rows for set-valued extraction.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Iterable, Optional, Sequence


def ratio(a: float, b: float) -> Optional[float]:
    return a / b if b else None


def rnd(x: Optional[float], n: int = 3) -> Optional[float]:
    return None if x is None else round(x, n)


def f1_of(p: Optional[float], r: Optional[float]) -> Optional[float]:
    if p is None or r is None:
        return None
    return 2 * p * r / (p + r) if p + r else 0.0


def binary(pairs: Iterable[tuple[bool, bool]]) -> dict:
    pairs = list(pairs)
    tp = sum(1 for y, p in pairs if y and p)
    fp = sum(1 for y, p in pairs if not y and p)
    fn = sum(1 for y, p in pairs if y and not p)
    tn = sum(1 for y, p in pairs if not y and not p)
    precision, recall = ratio(tp, tp + fp), ratio(tp, tp + fn)
    return {"rows": len(pairs), "positives": tp + fn, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": rnd(precision), "recall": rnd(recall), "f1": rnd(f1_of(precision, recall)),
            "fpr": rnd(ratio(fp, fp + tn)), "fnr": rnd(ratio(fn, fn + tp)), "accuracy": rnd(ratio(tp + tn, len(pairs)))}


def abstaining(pairs: Iterable[tuple[bool, Optional[bool]]], failures: int = 0, calls: int = 0) -> dict:
    """pairs: (gold, predicted or None for unknown). failures/calls: provider calls that failed / were made."""
    pairs = list(pairs)
    decided = [(y, p) for y, p in pairs if p is not None]
    out = {"rows": len(pairs), "decided": len(decided), "unknown": len(pairs) - len(decided),
           "coverage": rnd(ratio(len(decided), len(pairs))),
           "abstention_rate": rnd(ratio(len(pairs) - len(decided), len(pairs))),
           "review_workload": len(pairs) - len(decided),
           "provider_failure_rate": rnd(ratio(failures, calls)) if calls else None,
           "classification": binary(decided)}
    return out


def multiclass(pairs: Iterable[tuple[str, str]], classes: Sequence[str], unknown: str = "unknown") -> dict:
    pairs = list(pairs)
    confusion: dict[str, Counter] = defaultdict(Counter)
    for g, p in pairs:
        confusion[g][p] += 1
    decided = [(g, p) for g, p in pairs if p != unknown]
    per_class = {}
    for c in classes:
        support = sum(1 for g, _ in pairs if g == c)
        predicted = sum(1 for _, p in decided if p == c)
        correct = sum(1 for g, p in decided if g == c and p == c)
        per_class[c] = {"support": support, "predicted": predicted, "correct": correct,
                        "precision": rnd(ratio(correct, predicted)), "recall": rnd(ratio(correct, support))}
    return {
        "rows": len(pairs), "decided": len(decided),
        "coverage": rnd(ratio(len(decided), len(pairs))),
        "unknown_rate": rnd(ratio(len(pairs) - len(decided), len(pairs))),
        "accuracy_strict": rnd(ratio(sum(1 for g, p in pairs if g == p), len(pairs))),
        "accuracy_decided": rnd(ratio(sum(1 for g, p in decided if g == p), len(decided))),
        "per_class": per_class,
        "confusion": {g: dict(sorted(c.items())) for g, c in sorted(confusion.items())},
    }


def field_scores(rows: Iterable[tuple[dict[str, set], dict[str, set]]], fields: Sequence[str]) -> dict:
    """rows: (gold sets by field, predicted sets by field), values already normalised."""
    per = {f: {"tp": 0, "fp": 0, "fn": 0} for f in fields}
    exact = n = 0
    for gold, pred in rows:
        n += 1
        ok = True
        for f in fields:
            g, p = gold.get(f, set()), pred.get(f, set())
            per[f]["tp"] += len(g & p)
            per[f]["fp"] += len(p - g)
            per[f]["fn"] += len(g - p)
            ok = ok and g == p
        exact += ok
    tot = {k: sum(per[f][k] for f in fields) for k in ("tp", "fp", "fn")}
    for d in [*per.values(), tot]:
        d["precision"] = rnd(ratio(d["tp"], d["tp"] + d["fp"]))
        d["recall"] = rnd(ratio(d["tp"], d["tp"] + d["fn"]))
        d["f1"] = rnd(f1_of(d["precision"], d["recall"]))
    return {"rows": n, "per_field": per, "all": tot, "exact_rows": exact, "exact_match_rate": rnd(ratio(exact, n))}


def pct(xs: Sequence[float], q: float) -> Optional[float]:
    xs = sorted(xs)
    if not xs:
        return None
    return xs[min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))]
