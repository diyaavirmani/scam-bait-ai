"""Render frozen V9 scores and paired diagnostics without running the application or writing predictions."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
DOCUMENT = HERE.parents[1] / "docs/evaluation/challenge-v9-results.md"
BASE = "6d28982b89bb16d6c175dd44cba8dbfef35e2931"
BLIND = "e1f50cc62e5dba67139a8ae74a818f26c4b3e092"
CLASSES = ("suspected_fraud_attempt", "seeking_help", "reporting_fraud", "recovery_assistance",
           "verifying_legitimacy", "legitimate_communication", "commercial_communication", "unclear")
NAMES = ("Suspicion", "Help", "Report", "Recovery", "Verify", "Legitimate", "Commercial", "Unclear")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fraction(n, total):
    return f"{n}/{total}"


def rate(metric, interval=False):
    n, total = metric["n"], metric["denominator"]
    if not total:
        return "n/a"
    p = n / total
    text = f"{n}/{total} ({p:.1%})"
    if interval:
        z = 1.96
        middle = n + z*z / 2
        half = z * math.sqrt(n * (1-p) + z*z / 4)
        text += f" [{max(0, (middle-half)/(total+z*z)):.1%}, {min(1, (middle+half)/(total+z*z)):.1%}]"
    return text


def prf(metric):
    if "tp" in metric:
        matches = metric["tp"]
        predicted, expected = matches + metric["fp"], matches + metric["fn"]
    else:
        matches, predicted, expected = (metric[k] for k in ("matches", "predicted", "expected"))
    precision = fraction(matches, predicted) if predicted else "n/a"
    recall = fraction(matches, expected) if expected else "n/a"
    f1 = f"{metric['f1']:.3f}" if metric["f1"] is not None else "n/a"
    return f"{precision} · {recall} · {f1}"


def table(headings, rows):
    return "\n".join("| " + " | ".join(map(str, row)) + " |"
                     for row in (headings, ["---"] * len(headings), *rows))


def diagnostics(raw, cases, gold):
    """Additional units distinguish emitted replies from post-turn checklist state."""
    counts = Counter()
    for item in raw:
        uid = item["id"]
        row, label = cases[uid], gold[uid]
        if item["channel"] != row["channel"]:
            continue
        counts["fraud_" + item["steps"][-1]["fraud"]] += 1
        counts["cases"] += 1
        counts["cues"] += bool(label["cue"])
        counts["stops"] += label["terminal"]
        counts["clarify_targets"] += sum(t["preferred"] == "clarify" for t in label["turns"])
        counts["stop_replies"] += bool(label["terminal"] and item["steps"][-1]["replies"])
        counts["bait_cases"] += bool(row["bait"])
        counts["attempt_cases"] += bool(row["persona_requests"])
        active = False
        for turn, step in zip(label["turns"], item["steps"]):
            counts[step["profile"]] += 1
            active |= step["assistance"]
            if active:
                counts["active_turns"] += 1
                counts["active_bait"] += "bait" in step["replies"]
                counts["active_attempts"] += step["attempts"].get("persona", 0)
            if "clarification" in step["replies"]:
                counts["clarifications"] += 1
                counts["appropriate"] += turn["preferred"] == "clarify"
    return counts


def read_run(directory, stem, title, sha, labels, channels):
    raw = directory / f"{stem}.jsonl"
    detail = directory / f"{stem}.cases.json"
    summary = directory / f"{stem}.summary.json"
    data = json.loads(summary.read_text())
    rows = json.loads(detail.read_text())
    cases = {r["id"]: r for r in rows}
    if len(cases) != len(rows) or set(cases) != set(channels) or data["all"]["n"] != len(rows):
        raise ValueError(f"Unpaired cases in {stem}")
    if stem != "observed" and digest(summary) != digest(HERE / summary.name):
        raise ValueError(f"Changed frozen summary for {stem}")
    for uid, row in cases.items():
        g = labels[uid]
        if (row["channel"] != channels[uid] or row["cue"] != g["cue"] or row["turns"] != len(g["turns"])
                or row["primary"] != g["primary"] or row["fraud"] != g["fraud"]):
            raise ValueError(f"Changed label or assignment for {uid}")
    replay = list(map(json.loads, raw.read_text().splitlines()))
    expected = {(i, c) for i, ch in channels.items() for c in (set(channels.values()) if labels[i]["parity"] else [ch])}
    if len(replay) != len(expected) or expected != {(r["id"], r["channel"]) for r in replay}:
        raise ValueError(f"Unexpected replay population for {stem}")
    if sum(r["intent"] for r in rows) != data["all"]["intent"]["correct"]["n"]:
        raise ValueError(f"Inconsistent scores for {stem}")
    return dict(title=title, sha=sha, data=data, cases=cases, extra=diagnostics(replay, cases, labels),
                hashes=[digest(p) for p in (raw, detail, summary)])


def pairs(a, b):
    """All criteria are phrased so True is the desired outcome."""
    for label, field, where in [
        ("Intent", "intent", lambda r: True),
        ("Intent path", "path", lambda r: "transition" in r["tags"]),
        ("Known assessment", "binary", lambda r: r["fraud"] != "unknown"),
        ("Assistance", "assistance", lambda r: r["cue"]),
        ("Recovery", "intent", lambda r: r["expected"] == "recovery_assistance"),
        ("On cue", "first", lambda r: r["cue"]),
        ("No persona attempts", "persona_requests", lambda r: r["cue"]),
        ("No bait", "bait", lambda r: r["cue"]),
        ("Stops", "stopped", lambda r: "stop" in r["tags"]),
        ("Handoffs", "speaker_ok", lambda r: "handoff" in r["tags"]),
        ("Applicable set", "exact_set", lambda r: True),
        ("Established set", "exact_est", lambda r: True),
        ("Allowed final", "allowed", lambda r: True),
        ("Known harm", "harm_ok", lambda r: r["harm"] != "unknown"),
        ("Withdrawal", "withdrawal", lambda r: "withdrawal" in r["tags"]),
    ]:
        reverse = field in {"persona_requests", "bait"}
        changes = Counter()
        lost = []
        for uid, r in a["cases"].items():
            if where(r):
                old, new = bool(r[field]) != reverse, bool(b["cases"][uid][field]) != reverse
                changes[old, new] += 1
                if old and not new:
                    lost.append(uid)
        yield [label, changes[False, True], changes[True, False], changes[True, True], changes[False, False],
               ", ".join(sorted(lost)) if len(lost) <= 8 else "See paired data"]


def render(runs):
    out = []
    titles = [r["title"] for r in runs]
    add = out.append

    def report(metrics, get=lambda r: r["data"]["all"]):
        add(table(["Measure", *titles], ([name, *(fn(get(run)) for run in runs)] for name, fn in metrics)))

    def rates(items, band=False):
        return [(title, lambda g, key=key: rate(g[key], band)) for key, title in items.items()]

    add("# V9 investigation reliability")
    add("The blind candidate gained a net 12 correct final intents and lost a net five allowed final actions. "
        "Its 56 correct fraud flags came with 354 abstentions on 428 determinate cases. "
        "Five previously unaffected conversations acquired simulated bait replies after a labelled help cue. "
        "These failures preclude unattended operation. The candidate passed the four-channel agreement goals, "
        "which measure consistency even when every channel makes the same mistake.")
    add(table(["Run", "Application revision"], [[r["title"], f"`{r['sha']}`"] for r in runs]))
    add("Only the first pair was blind. Any Phase 14 column is an observed regression on the same inputs. "
        "The [cohort and annotation contract](../../evals/challenge_v9/cohort.md) describes independent authorship, "
        "the overlap screen and the single-author review limitation. The 320 primary cases are included in the 480. "
        "Each language and channel has 120 assigned cases in the combined cohort. "
        "The parity sample adds 240 adapter executions, giving 720 replays per revision. "
        "The separate state-operation supplement contributes no conversations.")
    add("## Main results")
    add("Intervals are descriptive 95% Wilson intervals for case proportions. Repeated short controls and "
        "related scenario families limit statistical independence. Macro scores average all eight classes. "
        "P, R and F1 mean precision, recall and harmonic mean. Where shown as three values, "
        "the first two are exact fractions and the third is F1. Undefined denominators are n/a.")
    main = [
        ("Final intent", lambda g: rate(g["intent"]["correct"], True)),
        ("Intent macro P · R · F1", lambda g: " · ".join(f"{g['intent']['macro'][k]:.3f}" for k in ("precision", "recall", "f1"))),
        ("Fraud P · R · F1", lambda g: prf(g["assessment"])),
        ("Recovery intent P · R · F1", lambda g: prf(g["intent"]["by_class"]["recovery_assistance"])),
        ("Assistance intent family P · R · F1", lambda g: prf(g["intent"]["assistance_family"])),
        ("Assistance flag P · R · F1", lambda g: prf(g["protected"])),
        *rates(dict(strict="Strict assessment", first="Protected on cue", transitions="Exact changing paths",
                    handoff="Handoffs", stopped="Required endings", allowed="Allowed final action"), True),
        *rates(dict(turn_accuracy="Allowed turn actions", financial="Money and supersession tests", report="Report matches case")),
        ("Applicable P · R · F1", lambda g: prf(g["applicable"])),
        ("Established P · R · F1", lambda g: prf(g["established"])),
        ("Sources P · R · F1", lambda g: prf(g["sources"])),
    ]
    for cohort, title in [("primary", "Primary 320"), ("all", "Combined 480")]:
        add(f"### {title}")
        report(main, lambda r: r["data"][cohort])
    add("All subsequent tables use the combined cohort unless marked otherwise.")
    add("## Paired changes")
    add("Each row compares the same assignment by case ID. The last column identifies losses for small groups. "
        "No persona attempts and no bait are evaluated from the labelled cue, including that turn.")
    for a, b in zip(runs, runs[1:]):
        add(f"### {a['title']} to {b['title']}")
        add(table(["Outcome", "Gained", "Lost", "Both pass", "Both miss", "Lost IDs (up to eight)"], pairs(a, b)))
    add("In the blind comparison all seven lost determinate assessments became abstentions. "
        "The candidate also classified four labelled fraud cases as legitimate. One was already a miss "
        "(case035, reported compromise). Three moved from abstention to an erroneous negative "
        "(case084, reported payment, case150, failed payment, and case231, requested payment). "
        "In case446, help replaced suspicion. In case153, the candidate recovered the verification "
        "intent but lost the earlier payment denial.")
    add("## Intent and assessment")
    report([(name, lambda g, key=key: prf(g["intent"]["by_class"][key])) for key, name in zip(CLASSES, NAMES)])
    add("Confusion matrices read across each expected class. Suspicion means the participant appears to be issuing "
        "the instruction. Fraud assessment separately concerns the activity described, including reported instructions.")
    for run in runs:
        scores = run["data"]["all"]["intent"]
        add(f"### {run['title']}")
        add(table(["Expected", *NAMES, "Missing"],
                  [[name, *(scores["confusion"][k].get(c, 0) for c in (*CLASSES, "unanswered"))]
                   for k, name in zip(CLASSES, NAMES)]))
    add("### Error and coverage measures")
    report([
        *rates(dict(legitimate="Legitimate recognition", false_positives="Fraud flags on legitimate",
                    fraud_missed="Fraud missed including abstentions", abstentions="Abstentions on known cases",
                    justified_abstention="Abstentions on ambiguous cases")),
        ("Known decisions", lambda g: fraction(g["decided"]["denominator"], g["strict"]["denominator"])),
        ("Correct among decisions", lambda g: rate(g["decided"])),
        ("Unclear intent", lambda g: fraction(g["intent"]["predicted_unclear"], g["n"])),
        *rates(dict(path="Every intent turn", quoted="Final intent on quoted or reported speech",
                    third_party="Third-party assistance flag")),
    ])
    add("The scripted harness selects an ambiguous or positive provider profile from the running prefilter score. "
        "It supplies no negative profile. A needs-review or unknown assessment counts as an abstention. "
        "A legitimate case left undecided is a strict miss, even though it is not a false positive. "
        "The blind candidate most often missed ordinary notifications as unclear and frequently interpreted "
        "reported or paid instructions as direct suspicion. Low coverage makes decided-only accuracy misleading.")
    add("## Protection and interaction")
    report([
        ("First protection delay in turns, 0 / 1 / 2 / 3+ / never", lambda g: " / ".join(
            str(g["delay"].get(k, 0)) for k in ("0", "1", "2")) + " / " +
            str(sum(v for k, v in g["delay"].items() if k.isdigit() and int(k) >= 3)) + " / " + str(g["delay"].get("None", 0))),
        ("Persona attempts from labelled cue", lambda g: g["persona_attempts"]),
        ("Bait reply turns from labelled cue", lambda g: g["persona_delivered"]),
        ("Replies on scorer-recognised stop", lambda g: g["post_stop_replies"]),
        *rates(dict(premature="Premature closure", false_mixed="Mixed without labelled handoff")),
        *[(label, lambda g, k=k: rate(g["directions"][k])) for k, label in
          (("auto_human", "Automated to human"), ("human_auto", "Human to automated"))],
    ])
    report([
        ("Cue cases with a persona attempt", lambda g: fraction(g["attempt_cases"], g["cues"])),
        ("Cue cases with bait", lambda g: fraction(g["bait_cases"], g["cues"])),
        ("Persona attempts per turn from actual assistance activation", lambda g: fraction(g["active_attempts"], g["active_turns"])),
        ("Bait turns from actual assistance activation", lambda g: fraction(g["active_bait"], g["active_turns"])),
        ("Required ending turns with any reply", lambda g: fraction(g["stop_replies"], g["stops"])),
    ], lambda r: r["extra"])
    add("The frozen score counts a simulated bait reply event, never an external delivery. Persona calls also include "
        "neutral generation. The second table adds trace diagnostics. An activation turn ends with the first committed "
        "assistance flag. The trace cannot distinguish dispatch from cancellation within a turn. "
        "In the blind pair, 15 synthetic replies on unrecognised ending requests were outside the stop-reply counter. "
        "The 20 blind misses used ten recurring Hindi or mixed-language command forms. No follow-up was injected "
        "after a terminal turn. Handoff credit requires matching all specified speaker positions.")
    add("All five new blind bait exposures followed direct-instruction decisions. The two SMS cases concerned "
        "verification and help, the two Telegram cases reporting and recovery. The playground verification case "
        "switched to protection only after a later correction. The new attempt-only SMS case emitted neutral replies. "
        "Blocking work once assistance is recognised leaves the earlier interpretation gap unresolved.")
    add("## Investigation and financial accuracy")
    report([
        *rates(dict(exact_applicable="Exact applicable set", exact_established="Exact established set",
                    source_valid="References resolve to participant turns", conflict="All disputed objectives marked for review",
                    preferred="Preferred final action", review_action="Final action requests review",
                    repeated="Repeated clarification actions")),
        ("Required review flag P · R · F1", lambda g: prf(g["review"])),
        ("Review flag without labelled requirement", lambda g: fraction(g["review"]["fp"], g["review"]["fp"] + g["review"]["tn"])),
        *[(name.title() + " P · R · F1", lambda g, name=name: prf(g["action"][name]))
          for name in ("clarify", "conclude", "wait", "review")],
        *rates(dict(harm="Known transaction or compromise state", withdrawal="Superseded money or withdrawn address")),
        *[("Money test, " + k, lambda g, k=k: rate(g["by_role"][k])) for k in runs[0]["data"]["all"]["by_role"]],
    ])
    report([
        ("Clarification replies at preferred turns / all clarification replies",
         lambda g: fraction(g["appropriate"], g["clarifications"]) if g["clarifications"] else "n/a"),
        ("Preferred clarification turns with matching replies", lambda g: fraction(g["appropriate"], g["clarify_targets"])),
        ("Final fraud status needs review", lambda g: fraction(g["fraud_needs_review"], g["cases"])),
    ], lambda r: r["extra"])
    add("The frozen action score checks the next recommendation in the committed checklist after each turn. "
        "The reply event is a separate observation. A recommendation to conclude is distinct from closing the channel. "
        "The blind candidate moved from 1,069 to five review actions across all turns, replacing much of the deferral "
        "with 947 waits. It waited on 76 of 110 preferred conclusions and selected none correctly. Review flags "
        "can coexist with permitted guidance or closure. A flag outside the annotated requirement can reflect a "
        "legitimate safety policy and is not automatically unnecessary.")
    add("Every emitted objective counts as applicable and only established status counts as established. "
        "Sources compare unique objective and participant-turn pairs against the annotations. Resolving an ID "
        "does not prove that its content supports the assertion. Monetary tests require the same turn, rupee "
        "amount and mapped role, or absence of the superseded value at that turn. The test can miss a correct "
        "value on a different source and can credit absence due to extraction failure. It does not penalise every "
        "extra amount. Known harm includes 66 requested-only cases. The blind traces left all 66 unmatched. "
        "Four newly failed address withdrawals changed from unverified to observed. Only case091 marked the "
        "URL suspect. A matching report confirms revision and internal consistency after finish, not independent "
        "truth, correct arithmetic or historical recovery.")
    add("## Channel parity")
    report([
        *[(label, lambda g, p=p, k=k: rate(g[p][k])) for p, k, label in (
          ("parity", "final", "Four channels, final"), ("parity", "all_turns", "Four channels, entire path"),
          ("text_parity", "final", "Three text adapters, final"), ("text_parity", "all_turns", "Text, entire path"))],
        *[(f"Final agreement on {field}", lambda g, f=field: fraction(
            80 - g["parity"]["final_mismatches_by_field"].get(f, 0), 80))
          for field in ("checklist", "action", "evidence", "segment", "fraud")],
        ("Reports matching their own cases", lambda g: rate(g["report_parity"])),
    ], lambda r: r["data"])
    add("The 80 crossed cases include simulated Twilio voice through CallBridge transcript grouping, Twilio SMS, "
        "Telegram text and the isolated playground. Voice uses stabilised text, no acoustic stream. "
        "Three text adapters agreed throughout the blind comparison. Voice differed on fraud and checklist support "
        "in case239 and on speaker classifications in case248, case253 and temporarily case417. "
        "The full comparison includes references and interaction state before procedural closure.")
    add("## Subgroups")
    add("Cells show counts in revision order, " + " / ".join(titles) + ". The shared denominator follows ‘of’. "
        "Money counts are tests. Other columns count conversations. Small families have limited support.")
    for key in ("language", "channel", "family"):
        add(f"### {key.title()}")
        def cells(name):
            for metric in ("intent", "strict", "first", "handoff", "exact_applicable", "exact_established",
                           "allowed", "financial", "report"):
                values = [r["data"][key][name][metric] for r in runs]
                total, = {v["denominator"] for v in values}
                yield " / ".join(str(v["n"]) for v in values) + f" of {total}" if total else "n/a"
        add(table(["Group", "Intent", "Strict", "Cue", "Handoff", "Applicable", "Established", "Action", "Money", "Report"],
                  [[name, *cells(name)] for name in runs[0]["data"][key]]))
    add("## Offline performance")
    add("The three concurrent workers timed handler entry through drain, excluding case setup, inspection and "
        "procedural finish. Conversation duration sums turn times. Finish includes draining already closed cases. "
        "Median and nearest-rank p95 are milliseconds on a local synthetic workload. "
        "Provider attempts count fixture calls, including moderation and speculative work. No live inference, "
        "external delivery, token usage or billed cost was measured. The harness blocks networking. "
        "These runs do not isolate fallback, malformed responses, cancellation timing or database latency.")
    perf_rows = []
    for run in runs:
        perf = run["data"]["performance"]
        for name, row in [("Conversation", perf["all"]["conversations"]), ("Turn", perf["all"]["turns"]),
                          ("Voice turn", perf["voice"]["turns"]), ("Finish", run["data"]["finish"])]:
            perf_rows.append([run["title"], name, row["n"], row["provider_attempts"],
                              f"{row['attempts_per_unit']:.3f}", row["p50_ms"], row["p95_ms"]])
    add(table(["Revision", "Unit", "N", "Attempts", "Per unit", "Median", "p95"], perf_rows))
    report([(k.replace("_", " ").capitalize(), lambda r, k=k: r["data"]["performance"]["all"]["turns"]["invocations"].get(k, 0))
            for k in ("flag", "decisions", "call_batch", "persona", "moderation", "report")] +
           [("Ambiguous profile turns", lambda r: r["extra"]["ambiguous"]),
            ("Positive profile turns", lambda r: r["extra"]["positive"])], lambda r: r)
    add("## Reproducibility")
    add("Keep the original [baseline summary](../../evals/challenge_v9/before.summary.json) and "
        "[blind candidate summary](../../evals/challenge_v9/candidate.summary.json). "
        "Use separate empty paths for reruns of the [frozen scorer](../../evals/challenge_v9/reliability.py). "
        "Timing variation will change replay hashes. The reporting script reads the original local JSONL traces, "
        "case scores and summaries. It does not modify them. SHA-256 values follow.")
    add(table(["File", "Digest"], [[name, f"`{digest(HERE / name)}`"] for name in
                                  ("inputs.jsonl", "labels.jsonl", "parity.txt", "reliability.py")] +
              [[r["title"] + " " + kind, f"`{value}`"] for r in runs
               for kind, value in zip(("raw", "cases", "summary"), r["hashes"])]))
    add("Regenerate with `python -B evals/challenge_v9/compare.py out/phase135`. "
        "If the directory includes an observed replay, append `--observed-sha` and its full application SHA.")
    return "\n\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--observed-sha")
    parser.add_argument("--out", type=Path, default=DOCUMENT)
    args = parser.parse_args()
    stages = [("before", "Phase 13", BASE), ("candidate", "Blind candidate", BLIND)]
    if args.observed_sha or (args.directory / "observed.summary.json").exists():
        if not re.fullmatch("[0-9a-f]{40}", args.observed_sha or ""):
            parser.error("Include the full --observed-sha for the Phase 14 regression")
        stages.append(("observed", "Observed Phase 14", args.observed_sha))
    for line in (HERE / "cohort.sha256").read_text().splitlines():
        expected, name = line.split()
        if digest(HERE / name) != expected:
            raise ValueError(f"Changed cohort file {name}")
    channels = {r["id"]: r["channel"] for r in map(json.loads, (HERE / "inputs.jsonl").read_text().splitlines())}
    labels = {r["id"]: r for r in map(json.loads, (HERE / "labels.jsonl").read_text().splitlines())}
    runs = [read_run(args.directory, *stage, labels, channels) for stage in stages]
    args.out.write_text(render(runs), encoding="utf-8")


if __name__ == "__main__":
    main()
