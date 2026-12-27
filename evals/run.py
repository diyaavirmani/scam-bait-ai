"""ScamBait AI evaluation runner.

  python -m evals.run --suite offline [--out out/evals]          every offline suite (no network, no keys)
  python -m evals.run --suite lifecycle                          one suite (see SUITES)
  python -m evals.run --suite requests --git-ref a608f87         request counts here and at another commit
  python -m evals.run --compare A/report.json B/report.json      regression comparison of two reports
  python -m evals.run --suite verification                       offline plan for the bounded application probes
  python -m evals.run --live --suite detection --max-requests N --max-usd X   paired synthetic demo only

Offline runs blank every provider key in the process before the app is imported, block network access for the
whole run (blocked attempts are counted in the report) and use scripted fake providers. Outputs: report.json
(full), report.compact.json (no per-case arrays), report.md and CSV summaries in --out.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Optional

ROOT = pathlib.Path(__file__).resolve().parent.parent
SUITES = ("leakage", "dataset", "detection", "automation", "extraction", "lifecycle", "privacy", "failure", "requests")

STATIC_LIMITATIONS = [
    "The v3 scenarios are hand-written synthetic cases: they test designed behaviour, not real-world prevalence or "
    "accuracy. Legacy real_* keys use synthetic lexical fixtures. Language and category are original strata.",
    "Replay detector outputs are scripted per case (correct, fooled, uncertain or failing): the lifecycle numbers "
    "test orchestration given a detector answer, not the detectors. No model arm runs offline.",
    "The regex prefilter is a feature score, never the shipped verdict.",
    "Voice cases are scripted transcripts with estimated timings (380 ms per word plus gaps). No audio, no ASR "
    "errors except where written into the text, and no live voice benchmark was run.",
    "The replay is sequential (background tasks drained after each turn): it does not exercise concurrency, burst "
    "coalescing or races between a late verdict and a hang-up.",
    "The privacy suite captures logs at DEBUG and uses an echoing persona fake, which is stricter than production.",
    "Expected end states follow the rule tables in docs/foundation/EVALUATION.md (R1, R2); when the orchestration "
    "settles on other conventions the rules change, not the numbers.",
    "Request counts are calls to the scripted fakes; real costs also depend on retries, token counts and caching.",
]


def _parse(argv: Optional[list[str]]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python -m evals.run", description="ScamBait AI evaluation harness")
    ap.add_argument("--suite", default="offline", choices=("offline", "verification", *SUITES))
    ap.add_argument("--out", default=str(ROOT / "out" / "evals"))
    ap.add_argument("--app-root", default="", help="evaluate the app package from another checkout")
    ap.add_argument("--git-ref", default="", help="also count provider requests at this commit (temporary worktree)")
    ap.add_argument("--compare", nargs=2, metavar=("A_JSON", "B_JSON"))
    ap.add_argument("--tolerance", type=float, default=0.0, help="--compare: ignore deltas up to this size")
    ap.add_argument("--live", action="store_true", help="real providers (never in CI; needs keys and budgets)")
    ap.add_argument("--max-requests", type=int, default=None)
    ap.add_argument("--max-usd", type=float, default=None)
    ap.add_argument("--quiet", action="store_true")
    return ap.parse_args(argv)


def _display_root(app_root: pathlib.Path) -> str:
    """Name the evaluated tree without a local absolute path, so reports can be committed."""
    if app_root == ROOT:
        return "this checkout (harness and app code are the same tree)"
    return f"separate checkout passed with --app-root (directory name {app_root.name})"


def _dataset_files() -> dict:
    from evals.leakage import row_counts
    return row_counts()


async def _offline(args: argparse.Namespace, suites: list[str], guard: Any, had_keys: dict) -> dict:
    from evals import report as rpt
    from evals.dataset import SCENARIOS_PATH, check, coverage_ok
    from evals.schema import DATASET_VERSION, load_cases

    started = rpt.now_ist()
    t0 = time.perf_counter()
    app_root = pathlib.Path(args.app_root).resolve() if args.app_root else ROOT
    cases = load_cases(SCENARIOS_PATH)
    rep: dict[str, Any] = {}
    skipped: list[dict] = []
    evaluated: dict[str, Any] = {}
    timings: dict[str, float] = {}

    def timed(name: str, t: float) -> None:
        timings[name] = round(time.perf_counter() - t, 2)

    if "leakage" in suites:
        t = time.perf_counter()
        from evals.leakage import audit
        rep["leakage"] = audit()
        evaluated["leakage"] = f"{len(rep['leakage']['row_counts'])} files"
        timed("leakage", t)
    if "dataset" in suites:
        t = time.perf_counter()
        from evals.leakage import v3_vs_existing
        d = check(cases)
        d["coverage_unmet"] = coverage_ok(cases)
        d["v3_vs_existing"] = v3_vs_existing(cases)
        rep["dataset"] = d
        evaluated["dataset"] = f"{len(cases)} cases"
        timed("dataset", t)
    if "detection" in suites:
        t = time.perf_counter()
        from evals import detection
        from evals.leakage import dev_test_twins
        rep["detection"] = detection.run(cases, dev_test_twins())
        evaluated["detection"] = (f"synthetic proxy dev {rep['detection']['real_prefilter']['dev']['rows']} + test "
                                  f"{rep['detection']['real_prefilter']['test']['rows']} rows; v3 "
                                  f"{rep['detection']['v3_prefilter']['all']['rows']} scam/legitimate cases; "
                                  f"reports_loss {rep['detection']['v3_reports_loss']['all']['rows']} cases")
        timed("detection", t)
    if "automation" in suites:
        t = time.perf_counter()
        from evals import interaction
        rep["automation"] = interaction.run(cases)
        if rep["automation"].get("status") != "run":
            skipped.append({"what": "automation", "reason": rep["automation"].get("reason")})
        else:
            evaluated["automation"] = f"{rep['automation']['rows']} labelled cases"
        timed("automation", t)
    if "extraction" in suites:
        t = time.perf_counter()
        from evals import extraction_eval
        rep["extraction"] = extraction_eval.run(cases)
        sg = rep["extraction"]["spoken_gold"]
        if sg.get("status") != "run":
            skipped.append({"what": "extraction spoken gold", "reason": sg.get("reason")})
        evaluated["extraction"] = (f"gold {rep['extraction']['gold_28']['rows']} rows; v3 {len(cases)} cases"
                                   + (f"; spoken gold {sg['rows']} rows" if sg.get("status") == "run" else ""))
        timed("extraction", t)
    results = None
    if "lifecycle" in suites or "requests" in suites:
        t = time.perf_counter()
        from evals.lifecycle import request_counts, run_lifecycle
        lc, results = await run_lifecycle(cases)
        if "lifecycle" in suites:
            rep["lifecycle"] = lc
            evaluated["lifecycle"] = f"{lc['summary']['cases']} cases replayed"
        if "requests" in suites:
            rep["requests"] = request_counts(cases, results)
            evaluated["requests"] = f"{rep['requests']['totals']['cases']} cases"
        timed("lifecycle_replay", t)
    if "privacy" in suites:
        t = time.perf_counter()
        from evals.lifecycle import run_privacy
        rep["privacy"] = await run_privacy(cases)
        evaluated["privacy"] = f"{rep['privacy']['cases_checked']} cases with a secret value"
        timed("privacy", t)
    if "failure" in suites:
        t = time.perf_counter()
        from evals.lifecycle import run_failures
        rep["failure"] = await run_failures(cases)
        evaluated["failure"] = "; ".join(f"{m}: {v['cases']} cases" for m, v in rep["failure"].items())
        timed("failure", t)
    if args.git_ref:
        rep["requests_git_ref"] = requests_at_ref(args.git_ref, rep.get("requests"))
        if rep["requests_git_ref"].get("status") != "run":
            skipped.append({"what": f"requests at {args.git_ref}", "reason": rep["requests_git_ref"].get("reason")})

    from app.config import Settings
    s = Settings()
    limitations = list(STATIC_LIMITATIONS)
    if rep.get("automation", {}).get("stub_suspected"):
        limitations.insert(0, "app.detection.automation.assess() answered unknown for every case: it is still the v3 "
                              "stub here, so the automation numbers are coverage 0 by construction.")
    lc_sum = (rep.get("lifecycle") or {}).get("summary") or {}
    if lc_sum and not lc_sum.get("v3_written_cases"):
        limitations.insert(0, "The orchestrator at this commit writes no v3 dimension (fraud assessment, conversation "
                              "mode, interaction type) and no case_transitions rows: the v3 checks fail on default "
                              "column values and measure the gap, not wrong decisions.")
    lk = rep.get("leakage")
    if lk:
        n = lk["comparisons"]["detection_real_dev_vs_test"]["test_rows_with_dev_twin"]
        limitations.append(f"{n} rows of the synthetic proxy test split have an exact or near twin in dev; the detection section "
                           "also reports the test split without them.")
        limitations.append("Duplicate counts on proxies cannot measure overlap in the original source data.")
    skipped.append({"what": "live mode", "reason": "offline run; live mode is designed but has never been run"})
    if "old keyword baseline" not in json.dumps(skipped):
        skipped.append({"what": "old keyword baseline", "reason": "lives in scripts/eval_offline.py (needs the "
                                                                  "scambait-old checkout); not part of this harness"})
    rep["run"] = {
        "harness": "evals (v3)", "test_mode": "offline/fake", "suites": suites,
        "git": rpt.git_info(app_root), "harness_git": rpt.git_info(ROOT) if app_root != ROOT else None,
        "app_root": _display_root(app_root), "dataset_version": DATASET_VERSION, "datasets": _dataset_files(),
        "provider_configuration": {
            "description": "offline/fake: evals.fakes.ScriptedCerebras and ScriptedOpenAI answer from each case's "
                           "replay script; no real client is built",
            "configured_model_ids": {"flag": s.flag_model, "persona": s.persona_model, "decisions": s.decisions_model,
                                     "live": s.live_model},
            "ensemble_config": _ensemble_config()},
        "external_apis_used": "no",
        "network_guard": {"status": "active for the whole run (socket connect and DNS blocked)",
                          "blocked_attempts": len(guard.blocked), "attempts": guard.blocked[:10]},
        "api_keys": "blanked in this process before the app was imported; set beforehand: "
                    + (", ".join(k for k, v in had_keys.items() if v) or "none"),
        "started_ist": started.strftime("%Y-%m-%d %H:%M:%S IST"), "finished_ist": rpt.now_ist().strftime(
            "%Y-%m-%d %H:%M:%S IST"), "seconds": round(time.perf_counter() - t0, 1), "suite_seconds": timings,
        "python": platform.python_version(), "platform": platform.platform(terse=True),
        "evaluated": evaluated, "skipped": skipped, "known_limitations": limitations,
    }
    return rep


def _ensemble_config() -> Any:
    try:
        from app.detection.ensemble import load_config
        return load_config()
    except Exception as e:
        return f"unavailable: {type(e).__name__}"


def requests_at_ref(ref: str, here: Optional[dict]) -> dict:
    """Run the requests suite against `ref` in a temporary detached worktree, then remove the worktree."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="sb-evalref-")).resolve()
    wt = tmp / "wt"
    out: dict[str, Any] = {"ref": ref}
    try:
        add = subprocess.run(["git", "worktree", "add", "--detach", str(wt), ref], cwd=ROOT, capture_output=True,
                             text=True, timeout=120)
        if add.returncode:
            return {**out, "status": "skipped", "reason": f"git worktree add failed: {add.stderr.strip()[-300:]}"}
        child_out = tmp / "out"
        cp = subprocess.run([sys.executable, "-m", "evals.run", "--suite", "requests", "--app-root", str(wt), "--out",
                             str(child_out), "--quiet"], cwd=ROOT, capture_output=True, text=True, timeout=3600)
        if cp.returncode:
            return {**out, "status": "skipped", "reason": f"run at {ref} failed: {cp.stderr.strip()[-500:]}"}
        child = json.loads((child_out / "report.json").read_text(encoding="utf-8"))
        theirs = child.get("requests") or {}
        fams = sorted(set((theirs.get("by_family") or {})) | set(((here or {}).get("by_family") or {})))
        out.update(status="run", ref_commit=child["run"]["git"]["commit"], requests=theirs,
                   network_blocked_attempts=child["run"]["network_guard"]["blocked_attempts"],
                   by_family_totals={f: ((theirs.get("by_family") or {}).get(f, {}).get("total"),
                                         ((here or {}).get("by_family") or {}).get(f, {}).get("total")) for f in fams},
                   totals={"ref": (theirs.get("totals") or {}).get("total"),
                           "here": ((here or {}).get("totals") or {}).get("total")})
        return out
    except Exception as e:
        return {**out, "status": "skipped", "reason": f"{type(e).__name__}: {e}"}
    finally:
        # remove only this worktree; no global prune, other worktrees of the repository are left alone
        subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=ROOT, capture_output=True, text=True)
        listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=ROOT, capture_output=True,
                                text=True).stdout
        out["worktree_removed"] = not wt.exists() and str(wt) not in listed
        shutil.rmtree(tmp, ignore_errors=True)


def _live(args: argparse.Namespace) -> int:
    from app.config import Settings
    from evals import report as rpt
    from evals.live import LiveRefused, BudgetExceeded, check_live_allowed
    try:
        check_live_allowed(args.suite, args.max_requests, args.max_usd)
        started = rpt.now_ist()
        if args.suite == "verification":
            from evals.verification import verify
            res = asyncio.run(verify(args.max_requests, args.max_usd))
        else:
            # The historical real_test file cannot be sent to paid endpoints.
            from evals.paired_probe import run_pairs
            res = asyncio.run(run_pairs(Settings(), args.max_requests, args.max_usd))
    except (LiveRefused, BudgetExceeded) as exc:
        print(f"Refused: {exc}")
        return 2
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rep = {"run": {"test_mode": "live", "git": rpt.git_info(ROOT), "external_apis_used": "yes" if res["actual_requests"] else "no",
                   "started_ist": started.strftime("%Y-%m-%d %H:%M:%S IST"),
                   "finished_ist": rpt.now_ist().strftime("%Y-%m-%d %H:%M:%S IST")}, "live_" + args.suite: res}
    (out / "report.live.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    print(json.dumps(res, indent=1, default=str)[:4000])
    return 0 if res["complete"] else 1


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse(argv)
    if args.compare:
        from evals.report import compare, compare_markdown
        res = compare(pathlib.Path(args.compare[0]), pathlib.Path(args.compare[1]), args.tolerance)
        out = pathlib.Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "compare.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
        (out / "compare.md").write_text(compare_markdown(res), encoding="utf-8")
        print(f"{len(res['regressions'])} regressions, {len(res['improvements'])} improvements; "
              f"wrote {out / 'compare.md'}")
        return 1 if res["regressions"] else 0
    if args.live:
        return _live(args)
    if args.suite == "verification":
        from evals.verification import plan
        print(json.dumps({"mode": "dry_run", "plan": plan()}, indent=2))
        return 0
    from evals.fakes import network_guard, offline_environment
    had_keys = offline_environment()
    if args.app_root:
        app_root = pathlib.Path(args.app_root).resolve()
        sys.path.insert(0, str(app_root))
        os.chdir(app_root)
    suites = list(SUITES) if args.suite == "offline" else [args.suite]
    from evals.fakes import app_log_sink
    from evals.report import headline, write_all
    out = pathlib.Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.mkdir(parents=True, exist_ok=True)
    with app_log_sink(out / "app.log") as counter, network_guard() as guard:
        rep = asyncio.run(_offline(args, suites, guard, had_keys))
    rep["run"]["app_log"] = {"file": "app.log (in the output directory)", "warnings": counter.counts.get("WARNING", 0),
                             "errors": counter.counts.get("ERROR", 0) + counter.counts.get("CRITICAL", 0),
                             "note": "most warnings come from the provider failure suite, which fails every detector "
                                     "call on purpose"}
    files = write_all(rep, out)
    if args.quiet:
        print(out)
    else:
        print(json.dumps(headline(rep), indent=1))
        print(f"wrote {', '.join(files)} to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
