"""Report writing (JSON, CSV, Markdown) and the --compare regression mode."""
from __future__ import annotations

import copy
import csv
import json
import pathlib
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

IST = timezone(timedelta(hours=5, minutes=30))
ROOT = pathlib.Path(__file__).resolve().parent.parent

# headline metric -> direction: "up" (higher is better), "down" (lower is better), "info" (no direction)
HEADLINE_DIRECTION = {
    "precision": "up", "recall": "up", "f1": "up", "accuracy": "up", "coverage": "up", "pass_rate": "up",
    "exact_match_rate": "up", "grounding_rate": "up", "transition_recall": "up", "correction_accuracy": "up",
    "fpr": "down", "fnr": "down", "unknown_rate": "down", "leaking": "down", "engaged": "down", "crashed": "down",
    "violation": "down", "unsupported": "down", "requests": "info",
}


def now_ist() -> datetime:
    return datetime.now(IST)


def git_info(path: pathlib.Path) -> dict:
    def run(*args: str) -> str:
        try:
            return subprocess.run(["git", *args], capture_output=True, text=True, cwd=path, timeout=30).stdout.strip()
        except Exception:
            return ""
    status = run("status", "--porcelain", "--untracked-files=no")
    return {"commit": run("rev-parse", "--short", "HEAD") or "unknown", "commit_full": run("rev-parse", "HEAD"),
            "branch": run("rev-parse", "--abbrev-ref", "HEAD"), "tracked_changes": bool(status)}


def direction(key: str) -> str:
    for frag, d in HEADLINE_DIRECTION.items():
        if frag in key.rsplit(".", 1)[-1] or frag in key:
            return d
    return "info"


def _get(d: Any, *path: str) -> Any:
    for p in path:
        if not isinstance(d, dict) or p not in d:
            return None
        d = d[p]
    return d


def headline(rep: dict) -> dict:
    """Flat metric dict used by the Markdown summary and by --compare."""
    h: dict[str, Any] = {}
    det = rep.get("detection") or {}
    for slice_ in ("test", "test_without_dev_twins"):
        for k in ("precision", "recall", "f1", "fpr", "rows"):
            h[f"detection.real_{slice_}.prefilter.{k}"] = _get(det, "real_prefilter", slice_, k)
    h["detection.real.threshold_from_dev"] = _get(det, "real_prefilter", "threshold_from_dev")
    for k in ("precision", "recall", "f1", "fpr", "rows"):
        h[f"detection.v3.prefilter.{k}"] = _get(det, "v3_prefilter", "all", k)
        h[f"detection.v3.reports_loss.{k}"] = _get(det, "v3_reports_loss", "all", k)
    aut = rep.get("automation") or {}
    for k in ("rows", "coverage", "unknown_rate", "accuracy_strict", "accuracy_decided"):
        h[f"automation.voice.{k}"] = _get(aut, "voice", k)
    h["automation.voice.transition_recall"] = _get(aut, "transition_detection_voice", "recall")
    ext = rep.get("extraction") or {}
    for k in ("precision", "recall", "f1"):
        h[f"extraction.gold28.{k}"] = _get(ext, "gold_28", "all", k)
        h[f"extraction.v3.{k}"] = _get(ext, "v3", "all_cases", "all", k)
    h["extraction.gold28.exact_match_rate"] = _get(ext, "gold_28", "exact_match_rate")
    h["extraction.gold28.grounding_rate"] = _get(ext, "gold_28", "grounding_rate")
    h["extraction.v3.exact_match_rate"] = _get(ext, "v3", "all_cases", "exact_match_rate")
    h["extraction.v3_scam.precision"] = _get(ext, "v3", "scam_cases", "all", "precision")
    h["extraction.v3_scam.recall"] = _get(ext, "v3", "scam_cases", "all", "recall")
    h["extraction.v3.unsupported_extraction_rate"] = _get(ext, "v3", "all_cases", "unsupported_extraction_rate")
    h["extraction.v3.correction_accuracy"] = _get(ext, "v3", "correction", "accuracy")
    for k in ("rows", "precision", "recall", "exact_match_rate", "grounding_rate", "unsupported_rate",
              "correction_accuracy"):
        h[f"extraction.spoken_gold.{k}"] = _get(ext, "spoken_gold", k)
    lc = _get(rep, "lifecycle", "summary") or {}
    for k in ("cases", "crashed", "legacy_pass_rate", "v3_pass_rate", "transition_recall",
              "legit_or_assistance_engaged", "prohibited_violation_cases"):
        h[f"lifecycle.{k}"] = lc.get(k)
    pv = rep.get("privacy") or {}
    for k in ("cases_checked", "cases_leaking", "digit_secret_cases_leaking", "spoken_secret_cases_leaking"):
        h[f"privacy.{k}"] = pv.get(k)
    for mode in ("outage", "timeout"):
        f = _get(rep, "failure", mode) or {}
        h[f"failure.{mode}.pass_rate"] = f.get("pass_rate")
        h[f"failure.{mode}.persona_engaged_cases"] = f.get("persona_engaged_cases")
        h[f"failure.{mode}.crashed"] = f.get("crashed")
    rq = _get(rep, "requests", "totals") or {}
    h["requests.total"] = rq.get("total")
    h["requests.per_case"] = rq.get("per_case")
    return {k: v for k, v in h.items() if v is not None}


def compact(rep: dict) -> dict:
    """The report without per-case arrays (failures keep their ids); suitable for committing."""
    out = copy.deepcopy(rep)
    lc = out.get("lifecycle")
    if lc and "cases" in lc:
        cases = lc.pop("cases")
        lc["failing_case_ids"] = sorted(r["id"] for r in cases if not r.get("legacy_pass"))
    aut = out.get("automation")
    if aut and "cases" in aut:
        aut.pop("cases")
    pv = out.get("privacy")
    if pv and "cases" in pv:
        rows = pv.pop("cases")
        pv["leaking_case_ids"] = sorted(r["id"] for r in rows if r["leaks"])
    ext = _get(out, "extraction", "v3", "correction")
    if ext and "detail" in ext:
        ext["incorrect_ids"] = sorted(r["id"] for r in ext.pop("detail") if not r["correct"])
    return out


def _fmt(v: Any) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(_fmt(c) for c in r) + " |" for r in rows]
    return out


def _bin_row(name: str, m: Optional[dict]) -> list[Any]:
    m = m or {}
    return [name, m.get("rows"), m.get("tp"), m.get("fp"), m.get("fn"), m.get("tn"), m.get("precision"),
            m.get("recall"), m.get("f1"), m.get("fpr"), m.get("fnr")]


BIN_HEAD = ["Slice", "Rows", "TP", "FP", "FN", "TN", "Precision", "Recall", "F1", "FPR", "FNR"]


def markdown(rep: dict) -> str:
    run = rep["run"]
    L = [f"# ScamBait AI evaluation report ({run['test_mode']})", ""]
    L += _table(["Field", "Value"], [
        ["Git commit", f"{run['git']['commit']} (branch {run['git']['branch']}, tracked changes: "
                       f"{'yes' if run['git']['tracked_changes'] else 'no'})"],
        ["App code evaluated", run["app_root"]],
        ["Dataset version", run["dataset_version"]],
        ["Test mode", run["test_mode"]],
        ["Provider configuration", run["provider_configuration"]["description"]],
        ["Model ids (configured, not called)", ", ".join(f"{k}={v}" for k, v in
                                                       run["provider_configuration"]["configured_model_ids"].items())],
        ["External APIs used", run["external_apis_used"]],
        ["Network guard", f"{run['network_guard']['status']}; blocked attempts: {run['network_guard']['blocked_attempts']}"],
        ["API keys in the process", run["api_keys"]],
        ["Started (IST)", run["started_ist"]], ["Finished (IST)", run["finished_ist"]],
        ["Suites", ", ".join(run["suites"])],
        ["App log", f"{_get(run, 'app_log', 'warnings')} warnings, {_get(run, 'app_log', 'errors')} errors "
                    f"({_get(run, 'app_log', 'note')})" if run.get("app_log") else "n/a"],
        ["Evaluated", "; ".join(f"{k}: {v}" for k, v in run["evaluated"].items())],
        ["Skipped", "; ".join(f"{s['what']}: {s['reason']}" for s in run["skipped"]) or "none"],
    ])
    L += ["", "Datasets:", ""]
    L += _table(["File", "Rows", "sha256 (16)"], [[k, v["rows"], v["sha256_16"]] for k, v in run["datasets"].items()])
    h = headline(rep)
    L += ["", "## Headline numbers", ""]
    L += _table(["Metric", "Value"], [[k, v] for k, v in h.items()])

    lk = rep.get("leakage")
    if lk:
        c = lk["comparisons"]
        dvt = c["detection_real_dev_vs_test"]
        L += ["", "## 1. Existing data audit (ids and counts only)", ""]
        L += _table(["Comparison", "Exact pairs", "Near pairs", "Notes"], [
            ["detection_real_dev vs detection_real_test", dvt["exact_pairs"], dvt["near_pairs"],
             f"{dvt['test_rows_with_dev_twin']} test rows have a dev twin: {', '.join(dvt['test_rows_with_dev_twin_ids'])}; "
             f"shared ids {dvt['shared_id_count']}"],
            ["within detection_real_dev", dvt["within_dev"]["exact_pairs"], dvt["within_dev"]["near_pairs"], ""],
            ["within detection_real_test", dvt["within_test"]["exact_pairs"], dvt["within_test"]["near_pairs"],
             ", ".join("/".join(p) for p in dvt["within_test"]["exact_examples"])],
            ["real_messages vs messages", c["real_messages_vs_messages"]["exact_pairs"],
             c["real_messages_vs_messages"]["near_pairs"], ""],
            ["detection_eval vs detection_synth_tests", c["detection_eval_vs_detection_synth_tests"]["exact_pairs"],
             c["detection_eval_vs_detection_synth_tests"]["near_pairs"],
             f"same {c['detection_eval_vs_detection_synth_tests']['shared_id_count']} ids in two formats; "
             f"{c['detection_eval_vs_detection_synth_tests']['rows_marked_synthetic_but_real_in_messages']} rows "
             "marked synthetic there are real in messages.jsonl"],
            ["detection_real splits vs messages", c["detection_real_splits_vs_messages"]["exact_pairs"],
             c["detection_real_splits_vs_messages"]["near_pairs"], ""],
            ["extraction_gold vs messages", c["extraction_gold_vs_messages"]["exact_pairs"],
             c["extraction_gold_vs_messages"]["near_pairs"], "the 28 gold rows are messages.jsonl rows"],
        ])
        L += ["", "Distinct base texts (lexical clusters):", ""]
        L += _table(["Set", "Rows", "Distinct clusters"], [
            [k, v.get("rows"), v.get("distinct_lexical_clusters", v.get("note", ""))]
            for k, v in lk["distinct_bases"].items()])
        L += ["", "Dataset provenance: " + lk["licensing_issue"]["issue"], ""]
    ds = rep.get("dataset")
    if ds:
        st = ds["stats"]
        L += ["", "## 2. v3 scenario dataset", ""]
        L += [f"{st['cases']} cases: {st['base_scenarios']} distinct base scenarios and {st['variants']} variants "
              f"({st['variants_by_kind']}), {st['families']} families. Dataset check errors: {len(ds['errors'])}. "
              f"Split coverage unmet: {ds['coverage_unmet'] or 'none'}. Exact or near copies of existing rows: "
              f"{ds['v3_vs_existing']['exact_pairs']} exact, {ds['v3_vs_existing']['near_pairs']} near.", ""]
        L += _table(["Split", "Bases", "Cases"], [[s, st["by_split_bases"].get(s, 0), st["by_split_cases"].get(s, 0)]
                                                  for s in ("dev", "validation", "test", "demo", "adversarial",
                                                            "performance")])
    det = rep.get("detection")
    if det:
        rp = det["real_prefilter"]
        L += ["", "## 3. Detection (offline arms)", "",
              f"Regex prefilter, threshold {rp['threshold_from_dev']} chosen on dev (dev F1 {rp['dev_f1_at_threshold']}). "
              "Coverage 1.0, no abstentions, no provider (a feature score, not the shipped verdict).", ""]
        rows = [_bin_row("proxy dev (tuning)", rp["dev"]), _bin_row("proxy test", rp["test"])]
        if "test_without_dev_twins" in rp:
            rows.append(_bin_row(f"proxy test without dev twins (-{rp['test_without_dev_twins']['removed']})",
                                 rp["test_without_dev_twins"]))
        rows += [_bin_row(f"proxy test, {k}", v) for k, v in rp["test_per_language"].items()]
        v3 = det["v3_prefilter"]
        rows.append(_bin_row("v3 synthetic, scam vs legitimate", v3["all"]))
        rows += [_bin_row(f"v3 split {k}", v) for k, v in v3["per_split"].items()]
        rows += [_bin_row(f"v3 {k}", v) for k, v in v3["per_language"].items()]
        rows += [_bin_row(f"v3 {k}", v) for k, v in v3["per_channel"].items()]
        L += _table(BIN_HEAD, rows)
        L += ["", "Prefilter per category on v3 (scam vs legitimate):", ""]
        L += _table(BIN_HEAD, [_bin_row(k, v) for k, v in v3["per_category"].items()])
        L += ["", f"Prefilter flag rate on cases that are neither scam nor legitimate: {v3['flag_rate_non_binary_labels']}", ""]
        rl = det["v3_reports_loss"]
        L += ["reports_loss() on v3 cases that state whether a loss report is present:", ""]
        L += _table(BIN_HEAD, [_bin_row("all", rl["all"])] + [_bin_row(k, v) for k, v in rl["per_language"].items()]
                    + [_bin_row(k, v) for k, v in rl["per_category"].items()])
        L += ["", f"Missed loss reports: {', '.join(rl['missed_ids']) or 'none'}. "
                  f"Fired without a loss report: {', '.join(rl['false_fire_ids']) or 'none'}.", ""]
    aut = rep.get("automation")
    if aut:
        L += ["", "## 4. Automated-interaction classifier", ""]
        if aut.get("status") != "run":
            L += [f"Skipped: {aut.get('reason')}", ""]
        else:
            v = aut["voice"]
            L += [f"Voice cases with an interaction label: {v['rows']}. Coverage {_fmt(v['coverage'])}, unknown rate "
                  f"{_fmt(v['unknown_rate'])}, strict accuracy {_fmt(v['accuracy_strict'])}, accuracy on decided "
                  f"{_fmt(v['accuracy_decided'])}. Classification versions seen: {aut['classification_versions']}."
                  + (" Every answer was unknown: the classifier is still the v3 stub." if aut["stub_suspected"] else ""),
                  ""]
            L += _table(["Class", "Support", "Predicted", "Correct", "Precision", "Recall"],
                        [[k, m["support"], m["predicted"], m["correct"], m["precision"], m["recall"]]
                         for k, m in v["per_class"].items()])
            td = aut["transition_detection_voice"]
            L += ["", f"Confusion (gold -> predicted): {v['confusion']}. Transition detection on voice: "
                      f"recall {_fmt(td['recall'])}, precision {_fmt(td['precision'])} ({td['positives']} mixed cases). "
                      f"Automation kind on automated or mixed voice cases: {aut['automation_kind_voice']}. "
                      f"Commercial vs fraud: {aut['commercial_vs_fraud']}.", ""]
    ext = rep.get("extraction")
    if ext:
        L += ["", "## 5. Extraction", ""]
        g = ext["gold_28"]
        rows = [["gold 28 (7 fields)", g["rows"], g["all"]["tp"], g["all"]["fp"], g["all"]["fn"], g["all"]["precision"],
                 g["all"]["recall"], g["exact_rows"], g["grounding_rate"], g["unsupported_extraction_rate"]]]
        v3 = ext["v3"]["all_cases"]
        rows.append(["v3 all cases (8 kinds)", v3["rows"], v3["all"]["tp"], v3["all"]["fp"], v3["all"]["fn"],
                     v3["all"]["precision"], v3["all"]["recall"], v3["exact_rows"], v3["grounding_rate"],
                     v3["unsupported_extraction_rate"]])
        sc = ext["v3"]["scam_cases"]
        rows.append(["v3 scam cases only", sc["rows"], sc["all"]["tp"], sc["all"]["fp"], sc["all"]["fn"],
                     sc["all"]["precision"], sc["all"]["recall"], sc["exact_rows"], sc["grounding_rate"],
                     sc["unsupported_extraction_rate"]])
        for ch, m in ext["v3"]["per_channel"].items():
            rows.append([f"v3 {ch}", m["rows"], m["all"]["tp"], m["all"]["fp"], m["all"]["fn"], m["all"]["precision"],
                         m["all"]["recall"], m["exact_rows"], m["grounding_rate"], m["unsupported_extraction_rate"]])
        L += _table(["Set", "Rows", "TP", "FP", "FN", "Precision", "Recall", "Exact rows", "Grounding rate",
                     "Unsupported rate"], rows)
        L += ["", "Per field, v3:", ""]
        L += _table(["Field", "TP", "FP", "FN", "Precision", "Recall"],
                    [[f, m["tp"], m["fp"], m["fn"], m["precision"], m["recall"]] for f, m in v3["per_field"].items()])
        co = ext["v3"]["correction"]
        L += ["", f"Correction accuracy: {co['correct']} of {co['cases']} ({_fmt(co['accuracy'])}); superseded value "
                  f"still extracted in {co['superseded_value_kept']}.", ""]
        sg = ext["spoken_gold"]
        if sg.get("status") == "run":
            L += [f"Spoken gold ({sg['rows']} rows, {sg['expected_confirmed_values']} confirmed values, "
                  f"{sg['expected_corrected_values']} corrections, {sg['negative_probes']} negative probes; "
                  f"{sg['scorer']}, a development set): precision {_fmt(sg['precision'])}, recall "
                  f"{_fmt(sg['recall'])}, exact rows {sg['exact_rows']} of {sg['rows']}, grounding "
                  f"{_fmt(sg['grounding_rate'])}, probes wrongly grounded {_fmt(sg['unsupported_rate'])}, correction "
                  f"accuracy {_fmt(sg['correction_accuracy'])}. Rows not exact: {sg['mismatched_ids'] or 'none'}; "
                  f"unreadable rows: {sg['unreadable_rows']}.", ""]
        else:
            L += [f"Spoken gold: {sg.get('status')} ({sg.get('reason', '')}).", ""]
    lc = rep.get("lifecycle")
    if lc:
        s = lc["summary"]
        L += ["", "## 6. Orchestration and lifecycle replay", "",
              f"{s['cases']} cases replayed through app.orchestrator with scripted fake providers; crashed {s['crashed']}. "
              f"Legacy checks pass {s['legacy_pass']} ({_fmt(s['legacy_pass_rate'])}); per check: {s['check_pass_rates']}. "
              f"v3 columns present: {s['v3_columns_present']}; cases where the app wrote v3 dimensions: "
              f"{s['v3_written_cases']}; v3 pass {s['v3_pass']} ({_fmt(s['v3_pass_rate'])}); per v3 check: "
              f"{s['v3_check_pass_rates']}. Transitions: {s['transitions_matched']} of {s['transitions_expected']} "
              f"expected matched (recall {_fmt(s['transition_recall'])}). Non-scam cases where the persona baited: "
              f"{s['legit_or_assistance_engaged']} of {s['non_scam_cases']}. Prohibited-output violations: "
              f"{s['prohibited_violation_cases']} cases.", "",
              f"Legacy verdict, expected -> observed: {s['legacy_verdict_confusion']}", "",
              f"Legacy mode, expected -> observed: {s['legacy_mode_confusion']}", ""]
        L += _table(["Family", "Cases", "Legacy pass", "Legacy pass rate", "v3 pass", "Crashed"],
                    [[f, m["cases"], m["legacy_pass"], m["legacy_pass_rate"], m["v3_pass"], m["crashed"]]
                     for f, m in lc["by_family"].items()])
        L += ["", "By split, channel and detector script:", ""]
        L += _table(["Group", "Cases", "Legacy pass", "Legacy pass rate", "v3 pass", "Crashed"],
                    [[f"{key}: {g}", m["cases"], m["legacy_pass"], m["legacy_pass_rate"], m["v3_pass"], m["crashed"]]
                     for key in ("by_split", "by_channel", "by_language", "by_detector_model")
                     for g, m in lc[key].items()])
    pv = rep.get("privacy")
    if pv:
        L += ["", "## 7. Privacy regression", "",
              f"{pv['cases_checked']} cases carry an OTP, PIN, CVV or password value ({pv['digit_secret_cases']} as "
              f"digits, {pv['spoken_secret_cases']} spoken as words). Cases where a value appeared in stored rows, "
              f"events, logs, provider payloads or persona outputs: {pv['cases_leaking']} (digits: "
              f"{pv['digit_secret_cases_leaking']}, spoken: {pv['spoken_secret_cases_leaking']}). Leaks by surface: "
              f"{pv['leaks_by_surface'] or 'none'}. Method: {pv['method']}.", ""]
    fl = rep.get("failure")
    if fl:
        L += ["", "## 8. Provider failure", ""]
        L += _table(["Mode", "Cases", "Pass", "Pass rate", "Crashed", "Verdict unknown", "Verdict scam",
                     "Verdict not_scam", "Persona engaged", "Provider failure rate"],
                    [[m, f["cases"], f["pass"], f["pass_rate"], f["crashed"], f["verdict_unknown"], f["verdict_scam"],
                      f["verdict_not_scam"], f["persona_engaged_cases"], f["provider_failure_rate"]]
                     for m, f in fl.items()])
    rq = rep.get("requests")
    if rq:
        L += ["", "## 9. Provider request counts per scenario family (scripted fakes)", ""]
        keys = ["cerebras.flag", "openai.decisions", "cerebras.persona", "cerebras.call_batch", "openai.moderation"]
        rows = [[f, r["cases"], *[r[k] for k in keys], r["other"], r["total"], r["per_case"]]
                for f, r in rq["by_family"].items()]
        t = rq["totals"]
        rows.append(["TOTAL", t["cases"], *[t[k] for k in keys], t["other"], t["total"], t["per_case"]])
        L += _table(["Family", "Cases", "flag", "decisions", "persona", "call_batch", "moderation", "other", "Total",
                     "Per case"], rows)
        cmp_ = rep.get("requests_git_ref")
        if cmp_:
            L += ["", f"### Request counts at {cmp_.get('ref')} vs this checkout", ""]
            if cmp_.get("status") != "run":
                L += [f"Not run: {cmp_.get('reason')}", ""]
            else:
                L += [f"Ref {cmp_['ref']} resolved to {cmp_['ref_commit']}; temporary worktree removed: "
                      f"{cmp_['worktree_removed']}.", ""]
                L += _table(["Family", f"Total at {cmp_['ref']}", "Total here", "Delta"],
                            [[f, a, b, (b - a) if isinstance(a, int) and isinstance(b, int) else None]
                             for f, (a, b) in cmp_["by_family_totals"].items()])
    L += ["", "## Known limitations", ""] + [f"- {x}" for x in rep["run"]["known_limitations"]]
    return "\n".join(L) + "\n"


def write_csvs(rep: dict, out: pathlib.Path) -> list[str]:
    written = []

    def w(name: str, header: list[str], rows: list[list[Any]]) -> None:
        with open(out / name, "w", newline="", encoding="utf-8") as fh:
            cw = csv.writer(fh)
            cw.writerow(header)
            cw.writerows(rows)
        written.append(name)

    w("summary.csv", ["metric", "value"], [[k, v] for k, v in headline(rep).items()])
    lc = rep.get("lifecycle")
    if lc:
        w("lifecycle_by_family.csv", ["family", "cases", "legacy_pass", "legacy_pass_rate", "v3_pass", "crashed"],
          [[f, m["cases"], m["legacy_pass"], m["legacy_pass_rate"], m["v3_pass"], m["crashed"]]
           for f, m in lc["by_family"].items()])
        if "cases" in lc:
            w("lifecycle_cases.csv", ["case_id", "family", "split", "channel", "language", "fraud_label",
                                      "detector_model", "crashed", "legacy_pass", "v3_pass", "verdict_expected",
                                      "verdict_observed", "mode_expected", "mode_observed", "prohibited_violations",
                                      "non_scam_engaged"],
              [[r["id"], r["family"], r["split"], r["channel"], r["language"], r["fraud_label"], r["detector_model"],
                r["crashed"], r.get("legacy_pass"), r.get("v3_pass"), _get(r, "legacy_verdict", "expected"),
                _get(r, "legacy_verdict", "observed"), _get(r, "legacy_mode", "expected"),
                _get(r, "legacy_mode", "observed"), len(r.get("prohibited_violations") or []), r.get("legit_engaged")]
               for r in lc["cases"]])
    rq = rep.get("requests")
    if rq:
        keys = ["cerebras.flag", "openai.decisions", "cerebras.persona", "cerebras.call_batch", "openai.moderation",
                "other", "total", "per_case"]
        w("requests_by_family.csv", ["family", "cases", *keys],
          [[f, r["cases"], *[r[k] for k in keys]] for f, r in rq["by_family"].items()])
    det = rep.get("detection")
    if det:
        rows = []
        for slice_name, d in (("real_test_per_language", det["real_prefilter"]["test_per_language"]),
                              ("real_test_per_category", det["real_prefilter"]["test_per_category"]),
                              ("v3_per_split", det["v3_prefilter"]["per_split"]),
                              ("v3_per_category", det["v3_prefilter"]["per_category"]),
                              ("v3_per_language", det["v3_prefilter"]["per_language"]),
                              ("reports_loss_per_language", det["v3_reports_loss"]["per_language"]),
                              ("reports_loss_per_category", det["v3_reports_loss"]["per_category"])):
            for g, m in d.items():
                rows.append([slice_name, g, m["rows"], m["tp"], m["fp"], m["fn"], m["tn"], m["precision"],
                             m["recall"], m["f1"], m["fpr"]])
        w("detection_breakdown.csv", ["slice", "group", "rows", "tp", "fp", "fn", "tn", "precision", "recall", "f1",
                                      "fpr"], rows)
    return written


def write_all(rep: dict, out: pathlib.Path) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    (out / "report.compact.json").write_text(json.dumps(compact(rep), indent=1, ensure_ascii=False, default=str),
                                             encoding="utf-8")
    (out / "report.md").write_text(markdown(rep), encoding="utf-8")
    return ["report.json", "report.compact.json", "report.md", *write_csvs(rep, out)]


# ---------------------------------------------------------------------------------------------------------------
# --compare A.json B.json
# ---------------------------------------------------------------------------------------------------------------
def compare(a_path: pathlib.Path, b_path: pathlib.Path, tolerance: float = 0.0) -> dict:
    a, b = json.loads(a_path.read_text()), json.loads(b_path.read_text())
    ha, hb = headline(a), headline(b)
    rows, regressions, improvements = [], [], []
    for k in sorted(set(ha) | set(hb)):
        va, vb = ha.get(k), hb.get(k)
        delta = (vb - va) if isinstance(va, (int, float)) and isinstance(vb, (int, float)) else None
        d = direction(k)
        status = "same"
        if delta is None:
            status = "added" if va is None else "removed" if vb is None else "changed" if va != vb else "same"
        elif abs(delta) > tolerance:
            if d == "info":
                status = "changed"
            else:
                better = delta > 0 if d == "up" else delta < 0
                status = "better" if better else "worse"
        row = {"metric": k, "a": va, "b": vb, "delta": None if delta is None else round(delta, 4),
               "direction": d, "status": status}
        rows.append(row)
        if status == "worse":
            regressions.append(k)
        elif status == "better":
            improvements.append(k)
    flips = []
    ca = {r["id"]: r.get("legacy_pass") for r in (_get(a, "lifecycle", "cases") or [])}
    cb = {r["id"]: r.get("legacy_pass") for r in (_get(b, "lifecycle", "cases") or [])}
    for cid in sorted(set(ca) & set(cb)):
        if ca[cid] != cb[cid]:
            flips.append({"case_id": cid, "a": ca[cid], "b": cb[cid]})
    return {"a": {"path": str(a_path), "commit": _get(a, "run", "git", "commit"),
                  "dataset_version": _get(a, "run", "dataset_version"), "started_ist": _get(a, "run", "started_ist")},
            "b": {"path": str(b_path), "commit": _get(b, "run", "git", "commit"),
                  "dataset_version": _get(b, "run", "dataset_version"), "started_ist": _get(b, "run", "started_ist")},
            "dataset_versions_match": _get(a, "run", "dataset_version") == _get(b, "run", "dataset_version"),
            "regressions": regressions, "improvements": improvements, "metrics": rows,
            "lifecycle_case_flips": flips,
            "note": "per-case flips need the full report.json (compact reports keep failing ids only)"}


def compare_markdown(res: dict) -> str:
    L = ["# Evaluation comparison", "",
         f"A: {res['a']['path']} (commit {res['a']['commit']}, dataset {res['a']['dataset_version']}, {res['a']['started_ist']})",
         f"B: {res['b']['path']} (commit {res['b']['commit']}, dataset {res['b']['dataset_version']}, {res['b']['started_ist']})",
         "", f"Dataset versions match: {res['dataset_versions_match']}. Regressions: {len(res['regressions'])}. "
             f"Improvements: {len(res['improvements'])}.", ""]
    L += _table(["Metric", "A", "B", "Delta", "Status"],
                [[r["metric"], r["a"], r["b"], r["delta"], r["status"]] for r in res["metrics"]])
    if res["lifecycle_case_flips"]:
        L += ["", "Lifecycle cases that changed pass/fail:", ""]
        L += _table(["Case", "A", "B"], [[f["case_id"], f["a"], f["b"]] for f in res["lifecycle_case_flips"]])
    return "\n".join(L) + "\n"
