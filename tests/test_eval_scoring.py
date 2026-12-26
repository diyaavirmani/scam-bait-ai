"""Eval scoring (review P0 6): a full detector outage must report zero decision coverage, not a 0.79 F1."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from app.detection.ensemble import combine, load_config
from app.detection.evaluation import prf, score_ensemble
from app.detection.prefilter import prefilter
from app.models import Verdict

ROOT = Path(__file__).resolve().parent.parent
SPLIT = ROOT / "testset" / "detection_real_test.jsonl"


def _rows():
    return [json.loads(line) for line in SPLIT.read_text("utf-8").splitlines() if line.strip()]


def test_outage_on_the_real_split_has_zero_coverage():
    down_c = Verdict(source="cerebras", available=False, error="outage")
    down_d = Verdict(source="decisions", available=False, error="outage")
    cfg = load_config()
    rows = []
    for row in _rows():
        final = combine(down_c, down_d, prefilter(row["vars"]["message"])["score"], cfg)
        rows.append({"y_scam": row["vars"]["expected"] == "scam", "e2": final.verdict,
                     "cerebras_ok": False, "decisions_ok": False})
    s = score_ensemble(rows)
    assert (s["rows"], s["decided"], s["unknown"]) == (122, 0, 122)
    assert s["coverage"] == 0.0 and s["abstention_rate"] == 1.0
    c = s["classification"]
    assert c["rows"] == 0 and c["precision"] is None and c["recall"] is None and c["f1"] is None
    assert s["cerebras_failure_rate"] == 1.0 and s["decisions_failure_rate"] == 1.0
    assert s["review_workload"] == 122 and s["legit_engaged"] == 0 and s["legit_rows"] == 43
    # The old convention ("unknown counted as scam") gave this outage F1 0.79:
    old = prf([(r["y_scam"], r["e2"] != "not_scam") for r in rows])
    assert round(old["f1"], 2) == 0.79 and old["fp"] == 43


def test_decided_rows_only():
    rows = ([{"y_scam": True, "e2": "scam", "cerebras_ok": True, "decisions_ok": True}] * 3
            + [{"y_scam": False, "e2": "scam", "cerebras_ok": True, "decisions_ok": True}]
            + [{"y_scam": False, "e2": "not_scam", "cerebras_ok": True, "decisions_ok": True}] * 2
            + [{"y_scam": True, "e2": "unknown", "cerebras_ok": False, "decisions_ok": True}] * 4)
    s = score_ensemble(rows)
    assert (s["decided"], s["unknown"]) == (6, 4) and s["coverage"] == 0.6
    c = s["classification"]
    assert (c["tp"], c["fp"], c["fn"], c["tn"]) == (3, 1, 0, 2)
    assert c["precision"] == 0.75 and c["recall"] == 1.0 and round(c["f1"], 3) == 0.857
    assert round(c["fpr"], 3) == 0.333 and s["legit_engaged"] == 1 and s["cerebras_failure_rate"] == 0.4


def test_eval_script_under_full_outage(tmp_path, monkeypatch):
    """The reviewer's experiment: scripts/eval_detection.py on the 122-row split with both detectors down."""
    spec = importlib.util.spec_from_file_location("eval_detection_under_test", ROOT / "scripts" / "eval_detection.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    async def down_c(window, case_id):
        return Verdict(source="cerebras", available=False, error="outage")

    async def down_d(window, case_id):
        return Verdict(source="decisions", available=False, error="outage")

    monkeypatch.setattr(mod, "cerebras_flag", down_c)
    monkeypatch.setattr(mod, "decisions_verdict", down_d)
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["eval_detection.py", str(SPLIT)])
    import asyncio
    assert asyncio.run(mod.main()) == 0
    summary = (tmp_path / "out" / "eval" / "detection_real_test_summary.md").read_text("utf-8")
    assert "Decision coverage 0.00 (0 of 122 rows decided, 122 unknown)" in summary
    assert "| E2 ensemble (decided rows only) | 0 | 0.00 | n/a | n/a | n/a | 0 |" in summary
    assert "0.79" not in summary
