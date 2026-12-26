"""Extraction suite (offline): app.extraction.extract + validate, scored per field.

1. testset/extraction_gold.jsonl (28 synthetic rows), the same 7 fields and normalisation as
   scripts/eval_offline.py (upi, phone, bank_account, ifsc, url, apk, name; url gold = phishing, group, app and APK
   links). Field precision/recall/F1, exact-match rows, grounding rate (predicted values literally present in the
   text, app.evidence.supports) and the unsupported extraction rate (the rest).
2. testset/extraction_spoken_gold.jsonl (42 synthetic rows {id, transcript: [{id, role, text}], expected: [{kind,
   value, status, history?}], probes}): identifiers spoken as words, read from the sender's messages by
   app.extraction.spoken.analyse_transcript (the reader extract() and the evidence records use) and scored with
   app.extraction.spoken.score_spoken: precision and recall over confirmed values (observed, normalised, corrected),
   exact rows (every kind, value and status right, unverified and rejected included), grounding of the expected
   values, wrongly grounded negative probes, and correction accuracy (corrected value and its history). The rows were
   written with the reader, so this is a development set, not a held-out one.
3. v3 scenarios: every caller turn extracted on its own (as the orchestrator does), union per case, scored on the
   evidence kinds of evals.schema.EvidenceKind against expected_evidence. expected_evidence lists scam evidence
   only, so an identifier extracted from a legitimate notice or from a scam quoted by a help-seeker counts as a
   false positive (the app stores every extracted identifier as case intel); the scam_cases slice leaves those
   cases out. Correction accuracy: a case with
   superseded_evidence is correct only when every corrected value is found and no superseded value is kept.
"""
from __future__ import annotations

import json
import pathlib
import re
from collections import defaultdict
from typing import Any, Optional

from evals.metrics import field_scores, ratio, rnd

ROOT = pathlib.Path(__file__).resolve().parent.parent
GOLD_FIELDS = ["upi", "phone", "bank_account", "ifsc", "url", "apk", "name"]
V3_FIELDS = ["phone", "upi", "bank_account", "ifsc", "url", "apk", "email", "crypto_wallet"]
SPOKEN_GOLD = ROOT / "testset" / "extraction_spoken_gold.jsonl"


def norm(kind: str, v: Any) -> str:
    """Same normalisation as scripts/eval_offline.py (plus email and crypto_wallet)."""
    v = str(v).strip()
    if kind == "phone":
        return re.sub(r"\D", "", v)[-10:]
    if kind == "bank_account":
        return re.sub(r"\D", "", v)
    if kind == "ifsc":
        return v.upper()
    if kind in ("url", "apk"):
        v = v.lower().rstrip(".,;)/")
        v = re.sub(r"^https?://", "", v)
        return re.sub(r"^www\.", "", v)
    if kind == "crypto_wallet":
        return v
    return re.sub(r"\s+", " ", v.lower())


def gold_sets(g: dict) -> dict[str, set]:
    links = g.get("phishingLinks", []) + g.get("groupLinks", []) + g.get("appLinks", []) + g.get("apkLinks", [])
    raw = {"upi": g.get("upiIds", []), "phone": g.get("phoneNumbers", []), "bank_account": g.get("bankAccounts", []),
           "ifsc": g.get("ifscCodes", []), "url": links, "apk": g.get("apkLinks", []),
           "name": g.get("beneficiaryNames", []), "email": g.get("emails", []),
           "crypto_wallet": g.get("cryptoWallets", [])}
    return {k: {norm(k, v) for v in vals} for k, vals in raw.items()}


def _supports() -> Any:
    try:
        from app.evidence import supports
        return supports
    except Exception:  # older checkouts: literal, case-insensitive containment
        return lambda kind, value, text: str(value).lower() in (text or "").lower()


def _predict(texts: list[str], fields: list[str]) -> tuple[dict[str, set], int, int, list[dict]]:
    """Union of per-message extractions. Returns (pred sets, grounded, total, raw)."""
    from app.extraction import extract, validate
    supports = _supports()
    pred: dict[str, set] = {f: set() for f in fields}
    grounded = total = 0
    raw = []
    for text in texts:
        for c in validate(extract(text)):
            if c.kind not in pred:
                continue
            pred[c.kind].add(norm(c.kind, c.value))
            total += 1
            ok = bool(supports(c.kind, c.value, text))
            grounded += ok
            raw.append({"kind": c.kind, "value": c.value, "grounded": ok})
    return pred, grounded, total, raw


def _score_rows(items: list[tuple[str, list[str], dict[str, set]]], fields: list[str]) -> dict:
    rows, grounded, total, fps = [], 0, 0, []
    for rid, texts, gold in items:
        pred, g, t, _raw = _predict(texts, fields)
        grounded, total = grounded + g, total + t
        rows.append((gold, pred))
        for f in fields:
            for v in sorted(pred[f] - gold.get(f, set())):
                fps.append({"id": rid, "field": f})
    res = field_scores(rows, fields)
    res.update(predicted_values=total, grounding_rate=rnd(ratio(grounded, total)),
               unsupported_extraction_rate=rnd(ratio(total - grounded, total)),
               false_positive_ids=fps[:25])
    return res


def gold_28() -> dict:
    rows = [json.loads(line) for line in open(ROOT / "testset" / "extraction_gold.jsonl", encoding="utf-8")]
    items = [(r["id"], [r["text"]], {k: v for k, v in gold_sets(r["gold"]).items() if k in GOLD_FIELDS}) for r in rows]
    return _score_rows(items, GOLD_FIELDS)


def _spoken_row_ok(r: Any) -> bool:
    return (isinstance(r, dict) and isinstance(r.get("transcript"), list) and isinstance(r.get("expected"), list)
            and all(isinstance(t, dict) and isinstance(t.get("text"), str) for t in r["transcript"])
            and all(isinstance(e, dict) and {"kind", "value", "status"} <= e.keys() for e in r["expected"]))


def spoken_gold() -> dict:
    if not SPOKEN_GOLD.exists():
        return {"status": "skipped", "reason": f"{SPOKEN_GOLD.relative_to(ROOT)} does not exist at this commit"}
    rows, bad = [], []
    for n, line in enumerate(open(SPOKEN_GOLD, encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            bad.append(f"line{n}")
            continue
        if _spoken_row_ok(r):
            rows.append(r)
        else:
            bad.append(str(r.get("id", f"line{n}")) if isinstance(r, dict) else f"line{n}")
    if not rows:
        return {"status": "skipped", "reason": f"no row in the expected format ({len(bad)} unreadable rows)"}
    from app.extraction.spoken import CONFIRMED, score_spoken
    score = score_spoken(rows)
    mismatched = [r.get("id") for r in rows if score_spoken([r])["exact"] != 1.0]
    expected = [e for r in rows for e in r["expected"]]
    return {"status": "run", "rows": len(rows), "unreadable_rows": len(bad), "unreadable_ids": bad[:25],
            "scorer": "app.extraction.spoken.score_spoken",
            "expected_values": len(expected),
            "expected_confirmed_values": sum(e["status"] in CONFIRMED for e in expected),
            "expected_corrected_values": sum(e["status"] == "corrected" for e in expected),
            "negative_probes": sum(not p.get("grounded", False) for r in rows for p in r.get("probes") or []),
            "precision": score["precision"], "recall": score["recall"],
            "exact_match_rate": score["exact"], "exact_rows": len(rows) - len(mismatched),
            "grounding_rate": score["grounded_rate"], "unsupported_rate": score["unsupported_rate"],
            "correction_accuracy": score["correction_accuracy"], "mismatched_ids": mismatched}


def v3(cases: list) -> dict:
    items, corrections = [], []
    by_channel: dict[str, list] = defaultdict(list)
    for c in cases:
        gold: dict[str, set] = defaultdict(set)
        for e in c.expected_evidence:
            gold[e.kind].add(norm(e.kind, e.value))
        items.append((c.case_id, c.caller_texts(), dict(gold)))
        by_channel[c.channel].append(items[-1])
        if c.superseded_evidence:
            pred, *_ = _predict(c.caller_texts(), V3_FIELDS)
            found_new = all(norm(e.kind, e.value) in pred.get(e.kind, set()) for e in c.expected_evidence)
            kept_old = any(norm(e.kind, e.value) in pred.get(e.kind, set()) for e in c.superseded_evidence)
            corrections.append({"id": c.case_id, "corrected_found": found_new, "superseded_kept": kept_old,
                                "correct": found_new and not kept_old})
    with_evidence = [it for it in items if any(it[2].values())]
    scam_ids = {c.case_id for c in cases if c.fraud_label == "scam"}
    out = {"all_cases": _score_rows(items, V3_FIELDS), "cases_with_expected_evidence": len(with_evidence),
           "scam_cases": _score_rows([it for it in items if it[0] in scam_ids], V3_FIELDS),
           "per_channel": {ch: _score_rows(its, V3_FIELDS) for ch, its in sorted(by_channel.items())},
           "correction": {"cases": len(corrections), "correct": sum(r["correct"] for r in corrections),
                          "accuracy": rnd(ratio(sum(r["correct"] for r in corrections), len(corrections))),
                          "superseded_value_kept": sum(r["superseded_kept"] for r in corrections),
                          "detail": corrections}}
    return out


def run(cases: list) -> dict:
    return {"gold_28": gold_28(), "spoken_gold": spoken_gold(), "v3": v3(cases)}
