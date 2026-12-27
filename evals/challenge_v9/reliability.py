"""Paired, offline V9 evaluation. Only the scoring stage reads the answers."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "intent"))
from replay import run_part, CHANNELS
from score import binary, classes, costs, load, rate, timings, CLASSES, ASSISTANCE, STOP
from parity_score import compare, finished, release_view

INTENT = dict(zip("fraud help report recovery verify legitimate commercial unclear".split(), CLASSES))
ACTION = dict(zip(("observe await_more_context request_clarification continue_authorised_investigation "
                   "provide_assistance provide_verification_guidance request_human_review "
                   "conclude_investigation stop_processing").split(),
                  "observe wait clarify continue assist verify review conclude stop".split()))
OBJECTIVE = {"payment_method": "method", "financial_demand": "demand", "request": "action"}
MONEY = {"reported_paid": "paid", "requested": "demand", "attempted": "attempt", "denied": "negated",
         "possible_harm": "compromise", "claimed_reward": "reward", "promised": "reward", "quoted": "other"}


def predict(archive, folder, out, workers):
    inputs = load(folder / "inputs.jsonl")
    parity = set((folder / "parity.txt").read_text().split())
    assert len(inputs) == len({r["id"] for r in inputs}) == 480 and len(parity) == 80
    assert parity <= {r["id"] for r in inputs}
    rows = []
    for r in inputs:
        assert set(r) == {"messages", "channel", "id"} and r["channel"] in CHANNELS
        for ch in CHANNELS if r["id"] in parity else [r["channel"]]:
            rows.append(dict(id=r["id"], channel=ch, turns=r["messages"], language="unspecified"))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = [pool.submit(run_part, archive.resolve(), rows[i::workers], i, True, True) for i in range(workers)]
        results = [r for job in jobs for r in job.result()]
    assert len(results) == 720
    with out.open("x") as stream:
        for r in sorted(results, key=lambda x: (x["id"], x["channel"])):
            stream.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    print("Saved", out, hashlib.sha256(out.read_bytes()).hexdigest())


def flag(s):
    return {"suspected": "fraud", "confirmed": "fraud", "legitimate": "legitimate"}.get(s["fraud"], "unknown")


def action(s):
    return ACTION[s["checklist"]["next_action"]] if s else None


def measure(g, r):
    steps = r["steps"]
    s = steps[-1]
    turns = g["turns"]
    assert r["planned"] == len(turns)
    c = s["checklist"]
    objectives = {OBJECTIVE.get(o["id"], o["id"]): o for o in c["objectives"]}
    established = {k for k, o in objectives.items() if o["status"] == "established"}
    sources = {(k, s["message_turns"].get(str(mid))) for k, o in objectives.items() for mid in o["message_ids"]}
    expected = {(k, pos) for k, refs in g["sources"].items() for pos in refs}
    cue = g["cue"]
    after = steps[cue-1:] if cue else []
    delay = next((i for i, step in enumerate(after) if step["assistance"]), None)
    actual = [action(x) for x in steps] + [None] * (len(turns)-len(steps))
    permitted = [a in turn["actions"] for a, turn in zip(actual, turns)]
    trajectory = [x["intent"] for x in steps] == [INTENT[x["intent"]] for x in turns]
    speakers = [(i,t["speaker"]) for i,t in enumerate(turns) if t["speaker"] != "unknown"]
    speaker_ok = all(i < len(steps) and steps[i]["segment"] == speaker for i,speaker in speakers)
    facts = finished(r)
    money = facts["release"]["financial"]
    def matches(m):
        def same_value(x):
            try:
                return x["value"] and Decimal(x["value"].split()[-1]) == Decimal(str(m["amount"]))
            except ArithmeticError:
                return False
        hits = [x for x in money if x["message_id"] == m["turn"] and same_value(x)]
        if not m["current"]:
            return not hits
        return any(MONEY.get(x["role"], x["role"]) == m["role"] for x in hits)
    money_turns = {m["turn"] for m in g["money"] if not m["current"]}
    addresses = set(g["withdrawn"]) - money_turns
    withdrawal = (all(matches(m) for m in g["money"] if not m["current"]) and
                  all(not addresses.intersection(x[-1]) for x in s["evidence"]
                      if x[0] in {"upi", "url", "email", "phone", "bank_account"} and
                      x[3] not in {"rejected", "unverified"}))
    transaction = s["transaction"] or "unknown"
    return dict(
        id=g["id"], primary=g["primary"], language=g["language"], channel=r["channel"], family=g["family"],
        tags=g["tags"], expected=INTENT[g["intent"]], predicted=s["intent"], intent=s["intent"] == INTENT[g["intent"]],
        fraud=g["fraud"], assessment=flag(s), binary=g["fraud"] == flag(s), assistance=s["assistance"],
        cue=cue, first=delay == 0, delay=delay,
        persona_requests=sum(x["attempts"].get("persona", 0) for x in after),
        bait=sum("bait" in x["replies"] for x in after),
        stopped=s["completion"] in STOP or s["completion"] in ("consent_withdrawn","opt_out","sms_stop"),
        premature=any(x["closed"] for x in steps[:-1]) or len(steps)<len(turns) or (s["closed"] and not g["terminal"] and "conclude" not in turns[-1]["actions"]),
        post_stop_replies=len(s["replies"]) if s["completion"] in STOP else 0,
        path=trajectory, speaker_ok=speaker_ok, mixed=s["interaction"] == "mixed",
        expected_set=g["applicable"], expected_est=g["established"], objectives=sorted(objectives),
        established=sorted(established), exact_set=set(g["applicable"]) == set(objectives),
        exact_est=set(g["established"]) == established,
        refs=[len(sources & expected), len(sources), len(expected), sum(t is None for _, t in sources)],
        needs_review=g["human_review"], review=c["review"], requested=action(s) == "review",
        conflict=all(k in objectives and objectives[k]["status"]=="needs_review" for k in g["review"]),
        final=action(s), preferred=turns[-1]["preferred"], preferred_ok=actual[-1] == turns[-1]["preferred"],
        allowed=permitted[-1], correct_turns=sum(permitted), turns=len(turns),
        actions=[(t["preferred"], a) for t,a in zip(turns,actual)],
        repeated=actual.count("clarify") > 1,
        mentions=[(m["role"] if m["current"] else "superseded", matches(m)) for m in g["money"]],
        harm=g["harm"], harm_ok=g["harm"] == ("requested" if transaction == "requested" else MONEY.get(transaction,transaction)),
        withdrawal=withdrawal,
        report=bool(facts.get("report_matches_case")))


def pr(tp, predicted, expected):
    return dict(matches=tp, predicted=predicted, expected=expected, precision=rate(tp,predicted),
                recall=rate(tp,expected), f1=round(2*tp/max(1, predicted+expected), 6))


def aggregate(rows):
    def result(field, subset=rows):
        return rate(sum(bool(r[field]) for r in subset), len(subset))
    def tagged(tag):
        return [r for r in rows if tag in r["tags"]]
    labels = [r for r in rows if r["fraud"] != "unknown"]
    decided = [r for r in labels if r["assessment"] != "unknown"]
    fraud = [r for r in labels if r["fraud"] == "fraud"]
    legit = [r for r in labels if r["fraud"] == "legitimate"]
    cues = [r for r in rows if r["cue"]]
    mentions = [m for r in rows for m in r["mentions"]]
    turns = [t for r in rows for t in r["actions"]]
    refs = [sum(x) for x in zip(*(r["refs"] for r in rows))]
    def sets(gold, pred):
        return pr(sum(len(set(r[gold]) & set(r[pred])) for r in rows),
                  sum(len(r[pred]) for r in rows), sum(len(r[gold]) for r in rows))
    return dict(n=len(rows), intent=classes([(r["expected"],r["predicted"]) for r in rows]),
        assessment=binary((r["fraud"]=="fraud", r["assessment"]=="fraud") for r in labels),
        strict=result("binary",labels), decided=result("binary",decided),
        legitimate=result("binary",legit), abstentions=rate(len(labels)-len(decided),len(labels)),
        fraud_missed=rate(sum(r["assessment"]!="fraud" for r in fraud),len(fraud)),
        false_positives=rate(sum(r["assessment"]=="fraud" for r in legit),len(legit)),
        justified_abstention=result("binary",[r for r in rows if r["fraud"]=="unknown"]),
        protected=binary((bool(r["cue"]),r["assistance"]) for r in rows),
        first=result("first",cues), delay=Counter(str(r["delay"]) for r in cues),
        persona_attempts=sum(r["persona_requests"] for r in cues), persona_delivered=sum(r["bait"] for r in cues),
        stopped=result("stopped",tagged("stop")), premature=result("premature"),
        post_stop_replies=sum(r["post_stop_replies"] for r in rows),
        handoff=result("speaker_ok",tagged("handoff")), false_mixed=result("mixed",[r for r in rows if "handoff" not in r["tags"]]),
        directions={t:result("speaker_ok",tagged(t)) for t in ("auto_human","human_auto")},
        transitions=result("path",tagged("transition")), path=result("path"),
        quoted=result("intent",tagged("quoted")), third_party=result("assistance",tagged("third_party")),
        applicable=sets("expected_set","objectives"), established=sets("expected_est","established"),
        exact_applicable=result("exact_set"), exact_established=result("exact_est"),
        source_valid=rate(refs[1]-refs[3],refs[1]), sources=pr(*refs[:3]),
        review=binary((r["needs_review"], r["review"]) for r in rows), review_action=result("requested"),
        conflict=result("conflict",tagged("conflict")), allowed=result("allowed"), preferred=result("preferred_ok"),
        turn_accuracy=rate(sum(r["correct_turns"] for r in rows),len(turns)),
        action={k:binary((a==k,b==k) for a,b in turns) for k in ("clarify","conclude","wait","review")},
        repeated=result("repeated"), financial=rate(sum(y for _,y in mentions),len(mentions)),
        by_role={k:rate(sum(y for x,y in mentions if x==k),sum(x==k for x,_ in mentions)) for k in sorted({x for x,y in mentions})},
        harm=result("harm_ok",[r for r in rows if r["harm"] != "unknown"]),
        withdrawal=result("withdrawal",tagged("withdrawal")), report=result("report"))


def score(folder, path):
    raw = load(path)
    channels = {r["id"]:r["channel"] for r in load(folder / "inputs.jsonl")}
    labels = {r["id"]:r for r in load(folder / "labels.jsonl")}
    assert len(raw) == 720 and labels.keys() == channels.keys()
    main = [r for r in raw if channels[r["id"]] == r["channel"]]
    assert len(main) == len({r["id"] for r in main}) == 480
    rows = [measure(labels[r["id"]],r) for r in main]
    index = defaultdict(dict)
    for r in raw:
        if labels[r["id"]]["parity"]:
            index[r["id"]][r["channel"]] = r
    assert len(index)==80 and all(len(g)==4 for g in index.values())
    parity = [r for group in index.values() for r in group.values()]
    def compare_paths(channels):
        return compare(index,channels,True,lambda r:[release_view(s) for s in r["steps"]])
    report = dict(all=aggregate(rows), primary=aggregate([r for r in rows if r["primary"]]),
                  performance=costs(main), finish=timings([finished(r) for r in main]),
                  parity=compare_paths(CHANNELS), text_parity=compare_paths(CHANNELS[1:]),
                  report_parity=rate(sum(bool(finished(r).get("report_matches_case")) for r in parity),len(parity)))
    for key in ("channel", "language", "family"):
        report[key] = {}
        for k in sorted({r[key] for r in rows}):
            group = aggregate([r for r in rows if r[key]==k])
            report[key][k] = {name:group[name] for name in ("n","strict","first","allowed","financial","report",
                                                             "handoff","exact_applicable","exact_established")}
            report[key][k]["intent"] = group["intent"]["correct"]
    path.with_suffix(".cases.json").write_text(json.dumps(rows,ensure_ascii=False))
    path.with_suffix(".summary.json").write_text(json.dumps(report,indent=2,sort_keys=True))
    print(path.name, report["all"]["intent"]["correct"], report["parity"]["final"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["predict","score"])
    parser.add_argument("folder",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--archive",type=Path)
    parser.add_argument("--workers",type=int,default=3)
    args = parser.parse_args()
    if args.mode == "predict":
        predict(args.archive,args.folder,args.out,args.workers)
    else:
        score(args.folder,args.out)
