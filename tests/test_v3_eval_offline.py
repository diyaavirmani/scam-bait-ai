"""The offline harness end to end without API keys in a temp dir, plus compare mode, live-mode refusals, the
network guard, the audio manifest loader and single-case replays."""
import asyncio
import csv
import json
import os
import pathlib
import socket
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
KEYS = ("OPENAI_API_KEY", "CEREBRAS_API_KEY", "TWILIO_AUTH_TOKEN", "TWILIO_ACCOUNT_SID", "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_WEBHOOK_SECRET", "API_KEY", "DASHBOARD_TOKEN")


@pytest.fixture(scope="module")
def offline_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("evals_out")
    env = {k: v for k, v in os.environ.items() if k not in KEYS}
    cp = subprocess.run([sys.executable, "-m", "evals.run", "--suite", "offline", "--out", str(out), "--quiet"],
                        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    assert cp.returncode == 0, cp.stderr[-3000:]
    return out


def test_offline_suite_writes_json_csv_md_with_header(offline_run):
    for name in ("report.json", "report.compact.json", "report.md", "summary.csv", "lifecycle_cases.csv",
                 "lifecycle_by_family.csv", "requests_by_family.csv", "detection_breakdown.csv"):
        assert (offline_run / name).is_file(), name
    rep = json.loads((offline_run / "report.json").read_text())
    run = rep["run"]
    assert run["test_mode"] == "offline/fake"
    assert run["external_apis_used"] == "no"
    assert run["network_guard"]["blocked_attempts"] == 0
    assert run["git"]["commit"] and run["dataset_version"]
    assert run["provider_configuration"]["configured_model_ids"]
    assert run["started_ist"].endswith("IST") and run["finished_ist"].endswith("IST")
    assert run["evaluated"] and run["skipped"] and run["known_limitations"]
    assert {s["what"] for s in run["skipped"]} >= {"live mode"}
    for suite in ("leakage", "dataset", "detection", "automation", "extraction", "lifecycle", "privacy", "failure",
                  "requests"):
        assert suite in rep, suite
    assert rep["dataset"]["errors"] == []
    assert rep["lifecycle"]["summary"]["cases"] == rep["dataset"]["stats"]["cases"]
    md = (offline_run / "report.md").read_text()
    for field in ("Git commit", "Dataset version", "Test mode", "Provider configuration", "External APIs used",
                  "Started (IST)", "Evaluated", "Skipped", "Known limitations"):
        assert field in md, field
    rows = list(csv.reader(open(offline_run / "summary.csv")))
    assert rows[0] == ["metric", "value"] and len(rows) > 10
    compact = json.loads((offline_run / "report.compact.json").read_text())
    assert "cases" not in compact["lifecycle"] and "failing_case_ids" in compact["lifecycle"]


def test_offline_detection_reproduces_the_published_prefilter_numbers(offline_run):
    rep = json.loads((offline_run / "report.json").read_text())
    rp = rep["detection"]["real_prefilter"]
    assert rp["threshold_from_dev"] == 0.05
    t = rp["test"]
    assert (t["tp"], t["fp"], t["fn"], t["tn"]) == (66, 27, 13, 16)  # docs/EVAL_RESULTS.md arm b
    g = rep["extraction"]["gold_28"]
    assert g["exact_rows"] == 26 and g["all"]["tp"] == 19


def test_spoken_gold_is_read_and_scored():
    """testset/extraction_spoken_gold.jsonl rows are {id, transcript: [{id, role, text}], expected: [{kind, value,
    status, history?}], probes}; the harness used to skip all of them as unreadable."""
    from app.extraction.spoken import score_spoken
    from evals.extraction_eval import SPOKEN_GOLD, spoken_gold
    from evals.report import headline
    rows = [json.loads(line) for line in SPOKEN_GOLD.read_text(encoding="utf-8").splitlines() if line.strip()]
    sg = spoken_gold()
    assert sg["status"] == "run" and sg["rows"] == len(rows) == 42 and sg["unreadable_rows"] == 0
    want = score_spoken(rows)
    assert (sg["precision"], sg["recall"], sg["exact_match_rate"], sg["correction_accuracy"]) == (
        want["precision"], want["recall"], want["exact"], want["correction_accuracy"])
    assert sg["expected_corrected_values"] == 5 and sg["exact_rows"] == round(want["exact"] * 42)
    assert sg["exact_rows"] + len(sg["mismatched_ids"]) == 42
    h = headline({"extraction": {"spoken_gold": sg}})
    assert h["extraction.spoken_gold.precision"] == sg["precision"]
    assert h["extraction.spoken_gold.correction_accuracy"] == sg["correction_accuracy"]


def test_offline_suite_reports_the_spoken_gold(offline_run):
    rep = json.loads((offline_run / "report.json").read_text())
    assert rep["extraction"]["spoken_gold"]["status"] == "run"
    assert "extraction spoken gold" not in {s["what"] for s in rep["run"]["skipped"]}
    assert "spoken gold 42 rows" in rep["run"]["evaluated"]["extraction"]
    assert "Spoken gold (42 rows" in (offline_run / "report.md").read_text()
    metrics = {r[0] for r in csv.reader(open(offline_run / "summary.csv"))}
    assert {"extraction.spoken_gold.precision", "extraction.spoken_gold.recall"} <= metrics


def test_compare_mode_flags_regressions(offline_run, tmp_path):
    a = offline_run / "report.json"
    rep = json.loads(a.read_text())
    rep["detection"]["real_prefilter"]["test"]["f1"] = 0.1
    b = tmp_path / "b.json"
    b.write_text(json.dumps(rep))
    same = subprocess.run([sys.executable, "-m", "evals.run", "--compare", str(a), str(a), "--out", str(tmp_path)],
                          cwd=ROOT, capture_output=True, text=True)
    assert same.returncode == 0, same.stdout + same.stderr
    worse = subprocess.run([sys.executable, "-m", "evals.run", "--compare", str(a), str(b), "--out", str(tmp_path)],
                           cwd=ROOT, capture_output=True, text=True)
    assert worse.returncode == 1
    res = json.loads((tmp_path / "compare.json").read_text())
    assert res["regressions"] == ["detection.real_test.prefilter.f1"]
    assert (tmp_path / "compare.md").is_file()


def test_live_mode_refuses_without_keys_budgets_or_in_ci():
    from evals.live import Budget, BudgetExceeded, refusal_reasons
    full = {"OPENAI_API_KEY": "x", "CEREBRAS_API_KEY": "y"}
    assert refusal_reasons("detection", 10, 1.0, full) == []
    assert any("missing provider keys" in r for r in refusal_reasons("detection", 10, 1.0, {}))
    assert any("--max-requests" in r for r in refusal_reasons("detection", None, 1.0, full))
    assert any("--max-usd" in r for r in refusal_reasons("detection", 10, 0, full))
    assert any("CI" in r for r in refusal_reasons("detection", 10, 1.0, {**full, "CI": "true"}))
    assert any("no live mode" in r for r in refusal_reasons("lifecycle", 10, 1.0, full))
    b = Budget(max_requests=2, max_usd=1.0)
    b.charge("cerebras.flag")
    b.charge("openai.decisions")
    with pytest.raises(BudgetExceeded):
        b.charge("cerebras.flag")
    tight = Budget(max_requests=100, max_usd=0.005)
    with pytest.raises(BudgetExceeded):
        tight.charge("openai.decisions")


def test_live_cli_refuses_without_budget_and_builds_no_client():
    env = {k: v for k, v in os.environ.items() if k not in KEYS}
    cp = subprocess.run([sys.executable, "-m", "evals.run", "--live", "--suite", "detection"], cwd=ROOT, env=env,
                        capture_output=True, text=True)
    assert cp.returncode == 2 and cp.stdout.startswith("Refused:")


def test_network_guard_blocks_outbound_connections():
    from evals.fakes import NetworkBlocked, network_guard
    with network_guard() as g:
        with pytest.raises(NetworkBlocked):
            socket.create_connection(("example.com", 443), timeout=1)
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(NetworkBlocked):
                s.connect(("192.0.2.1", 443))
        finally:
            s.close()
    assert len(g.blocked) == 2


def test_audio_manifest_example_and_rules(tmp_path):
    from evals.audio import AudioEntry, load_manifest
    from evals.dataset import SCENARIOS_PATH
    from evals.schema import load_cases
    ids = {c.case_id for c in load_cases(SCENARIOS_PATH)}
    res = load_manifest(ROOT / "testset/v3/audio_manifest.example.json", ids, check_files=True)
    assert res["errors"] == [] and res["benchmark_audio"] == []
    assert res["timing_fixtures"] and res["declared_unavailable"]
    base = {"audio_id": "a", "synthetic": True, "licence": "CC0-1.0"}
    with pytest.raises(Exception):  # a text file is never audio
        AudioEntry.model_validate({**base, "kind": "generated_audio", "path": "case.jsonl",
                                   "generator": {"tool": "t", "voice": "v", "script_case_id": "x"}})
    with pytest.raises(Exception):  # a timing fixture has no file
        AudioEntry.model_validate({**base, "kind": "timing_fixture", "path": "a.wav",
                                   "segments": [{"speaker": "caller", "start_ms": 0, "end_ms": 5}]})
    with pytest.raises(Exception):  # a recording needs consent and a PII review
        AudioEntry.model_validate({"audio_id": "r", "kind": "authorised_recording", "path": "r.wav",
                                   "synthetic": False, "licence": "x"})


@pytest.fixture
def offline_env(monkeypatch):
    for k in KEYS:
        monkeypatch.setenv(k, "")
    yield
    from app.runtime import set_runtime
    set_runtime(None)


def _case(case_id):
    from evals.dataset import SCENARIOS_PATH
    from evals.schema import load_cases
    return next(c for c in load_cases(SCENARIOS_PATH) if c.case_id == case_id)


def test_replay_scam_chat_and_failure_modes(offline_env):
    from evals.lifecycle import FAILURE_MODES, evaluate
    from evals.replay import replay_case
    case = _case("v3-kyc_expiry-01")
    r = asyncio.run(replay_case(case))
    assert not r.crashed and r.legacy_verdict == "scam" and r.legacy_mode == "persona"
    assert r.provider_calls["cerebras.flag"] == 1 and r.provider_calls["cerebras.persona"] == 2
    assert evaluate(case, r)["checks"]["legacy_verdict"]
    for faults in FAILURE_MODES.values():
        f = asyncio.run(replay_case(case, faults=faults))
        assert not f.crashed and f.legacy_verdict == "unknown" and f.bait_replies == 0


def test_replay_crash_is_a_result_not_an_exception(offline_env, monkeypatch):
    import app.orchestrator as orch
    from evals.replay import replay_case

    async def boom(*a, **k):
        raise RuntimeError("injected")
    monkeypatch.setattr(orch, "handle_message", boom)
    r = asyncio.run(replay_case(_case("v3-kyc_expiry-01")))
    assert r.crashed and "injected" in r.error
