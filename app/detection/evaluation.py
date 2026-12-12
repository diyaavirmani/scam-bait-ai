"""Detection eval scoring that keeps decision coverage apart from classification quality (review P0 6).

The old scoring counted every "unknown" ensemble verdict as a scam. On the 122-row split (79 scam, 43 legit) a full
outage of both detectors then scored precision 0.65, recall 1.00, F1 0.79: higher than the working regex prefilter.
Here an unknown verdict is an abstention:

- coverage: share of rows that got a scam or not_scam decision;
- precision, recall, F1, false positives and the false positive rate are computed on decided rows only, and are
  None ("n/a") when nothing was decided;
- abstentions (unknown), provider failure rates and the human review workload are reported next to them;
- "legit engaged" counts legitimate rows that the shipped policy would bait (verdict scam). Unknown rows go to
  review in restricted (neutral) mode, so they are review workload, not engagement.
"""
from __future__ import annotations

from typing import Optional


def _ratio(a: int, b: int) -> Optional[float]:
    return a / b if b else None


def prf(pairs: list[tuple[bool, bool]]) -> dict:
    """pairs: (is_scam_label, predicted_scam). Metrics are None when they are undefined (no rows, 0/0)."""
    tp = sum(1 for y, p in pairs if y and p)
    fp = sum(1 for y, p in pairs if not y and p)
    fn = sum(1 for y, p in pairs if y and not p)
    tn = sum(1 for y, p in pairs if not y and not p)
    precision = _ratio(tp, tp + fp)  # None when nothing was predicted scam
    recall = _ratio(tp, tp + fn)  # None when there are no scam rows
    if precision is None or recall is None:
        f1 = None
    else:
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"rows": len(pairs), "tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": precision, "recall": recall,
            "f1": f1, "fpr": _ratio(fp, fp + tn)}


def score_ensemble(rows: list[dict]) -> dict:
    """rows: {y_scam: bool, e2: scam|not_scam|unknown, cerebras_ok: bool, decisions_ok: bool}."""
    n = len(rows)
    decided = [r for r in rows if r["e2"] in ("scam", "not_scam")]
    unknown = [r for r in rows if r["e2"] not in ("scam", "not_scam")]
    legit = [r for r in rows if not r["y_scam"]]
    cls = prf([(r["y_scam"], r["e2"] == "scam") for r in decided])
    return {
        "rows": n,
        "decided": len(decided),
        "unknown": len(unknown),
        "coverage": _ratio(len(decided), n),
        "abstention_rate": _ratio(len(unknown), n),
        "classification": cls,  # on decided rows only
        "cerebras_failure_rate": _ratio(sum(1 for r in rows if not r.get("cerebras_ok")), n),
        "decisions_failure_rate": _ratio(sum(1 for r in rows if not r.get("decisions_ok")), n),
        "review_workload": len(unknown),
        "legit_engaged": sum(1 for r in legit if r["e2"] == "scam"),
        "legit_rows": len(legit),
    }


def fmt(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:.2f}"


def markdown_lines(arms: dict[str, list[tuple[bool, bool]]], ens: dict) -> list[str]:
    """Per-detector arms (rows where that detector answered) and the ensemble with coverage first."""
    lines = ["| Arm | Rows scored | Coverage | Precision | Recall | F1 | False positives |", "|---|---|---|---|---|---|---|"]
    for arm, pairs in arms.items():
        m = prf(pairs)
        cov = fmt(_ratio(len(pairs), ens["rows"]))
        lines.append(f"| {arm} | {m['rows']} | {cov} | {fmt(m['precision'])} | {fmt(m['recall'])} | {fmt(m['f1'])} "
                     f"| {m['fp']} |")
    c = ens["classification"]
    lines.append(f"| E2 ensemble (decided rows only) | {c['rows']} | {fmt(ens['coverage'])} | {fmt(c['precision'])} "
                 f"| {fmt(c['recall'])} | {fmt(c['f1'])} | {c['fp']} |")
    lines += [
        "",
        f"Decision coverage {fmt(ens['coverage'])} ({ens['decided']} of {ens['rows']} rows decided, "
        f"{ens['unknown']} unknown). Classification metrics are on decided rows only; n/a means nothing was decided.",
        f"Provider failure rate: Cerebras {fmt(ens['cerebras_failure_rate'])}, "
        f"Decisions {fmt(ens['decisions_failure_rate'])}.",
        f"Human review workload: {ens['review_workload']} unknown rows (held in restricted neutral mode). "
        f"Legitimate rows the persona would bait: {ens['legit_engaged']} of {ens['legit_rows']}.",
    ]
    return lines
