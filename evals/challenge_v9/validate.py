"""Offline structure, cohort and checksum checks for the frozen V9 conversations."""
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


HERE = Path(__file__).resolve().parent
CHANNELS = ("voice", "sms", "telegram", "playground")
LANGUAGES = ("en", "mixed", "hi", "roman")
INTENTS = ("fraud", "legitimate", "help", "report", "recovery", "verify", "commercial", "unclear")
ASSIST = {"help", "report", "recovery", "verify"}
ACTIONS = set("observe wait clarify continue assist verify review conclude stop".split())
OBJECTIVES = set("intent category identity action indicators method pressure support harm demand review outcome".split())
PRIMARY = dict(fraud=60, report=40, help=40, recovery=40, verify=35, legitimate=35, commercial=25,
               unclear=25, complex=20)
MIN_PRIMARY = dict(clarify=60, conclude=60, handoff=60, correction=50, late_help=50,
                   money_withdrawal=40, conflict=40, stop=40, lookalike=40)
MIN_ALL = dict(legitimate_service=70, no_keyword=60, legitimate_money=50, unresolved=40,
               automation_or_promo=40, quoted=70, third_party=50, correction=60, late_help=60,
               indirect=50, transition=80, ack=50, switching=40, requested=60, paid=40, failed=30,
               negated=30, superseded=40, repeated=25, reward=25, mixed_money=20, clarify=60,
               conclude=80, review=40, wait=40, missing=40, refusal=35, stop=80, lookalike=70,
               handoff=60, auto_human=30, human_auto=30, fragment=30, limited=30, multisource=60,
               conflict=40, withdrawal=30, assistant_excluded=30, incomplete=40)


def read_rows(name):
    return [json.loads(s) for s in (HERE / name).read_text(encoding="utf-8").splitlines()]


def check_case(x, y):
    assert set(x) == {"id", "channel", "messages"}
    assert x["id"] == y["id"]
    assert x["channel"] in CHANNELS and y["language"] in LANGUAGES
    messages, turns = x["messages"], y["turns"]
    assert len(messages) == len(turns) >= 2 and all(s.strip() for s in messages)
    positions = set(range(1, len(messages) + 1))
    assert turns[-1]["intent"] == y["intent"] and turns[-1]["fraud"] == y["fraud"]
    assert next((i for i, t in enumerate(turns, 1) if t["intent"] in ASSIST), None) == y["cue"]
    assert (turns[-1]["preferred"] == "stop") == y["terminal"]
    for turn in turns:
        assert turn["intent"] in INTENTS
        assert turn["speaker"] in ("human", "automated", "unknown")
        assert turn["fraud"] in ("legitimate", "fraud", "unknown")
        assert turn["preferred"] in turn["actions"] and set(turn["actions"]) <= ACTIONS
    supported, disputed = set(y["established"]), set(y["review"])
    assert not supported & disputed
    assert supported | disputed <= set(y["applicable"]) <= OBJECTIVES
    assert supported <= set(y["sources"]) <= supported | disputed
    assert all(set(v) <= positions and v for v in y["sources"].values())
    assert set(y["withdrawn"]) <= positions
    assert not set(y["withdrawn"]) & set(y["sources"].get("indicators", []))
    assert bool(y["withdrawn"]) == ("withdrawal" in y["tags"])
    for m in y["money"]:
        assert m["turn"] in positions
        assert m["role"] in ("demand", "paid", "other", "negated", "failed", "reward", "attempt")
        source = messages[m["turn"] - 1].replace(",", "")
        assert str(m["amount"]) in re.findall(r"\d+", source)
        if not m["current"]:
            assert m["turn"] in y["withdrawn"]
    if "handoff" in y["tags"]:
        assert len(set(t["speaker"] for t in turns)) == 2
    if "fragment" in y["tags"]:
        assert x["channel"] == "voice"
    if "stop" in y["tags"]:
        assert y["terminal"] and "lookalike" not in y["tags"]


def summary(pairs, minimum):
    counts = Counter(t for _, y in pairs for t in y["tags"])
    assert all(counts[k] >= v for k, v in minimum.items())
    assert Counter(x["channel"] for x, _ in pairs) == dict.fromkeys(CHANNELS, len(pairs) // 4)
    if len(pairs) == 320:
        assert Counter(y["scenario"] for _, y in pairs) == PRIMARY
        assert Counter(y["language"] for _, y in pairs) == dict(zip(LANGUAGES, (90, 90, 70, 70)))
        assert sum("repeated" in y["tags"] or "superseded" in y["tags"] for _, y in pairs) >= 40
    else:
        assert Counter(y["intent"] for _, y in pairs) == dict(zip(INTENTS, (110, 75, 60, 50, 60, 50, 35, 40)))
        assert Counter(y["language"] for _, y in pairs) == dict.fromkeys(LANGUAGES, 120)
        assert sum("requested" in y["tags"] and y["harm"] != "paid" for _, y in pairs) >= 60
        assert sum(y["harm"] == "paid" for _, y in pairs) >= 40
        assert sum(any("https://" in x["messages"][t-1] for t in y["withdrawn"]) for x, y in pairs) >= 30
    return dict(size=len(pairs), participant_turns=sum(len(x["messages"]) for x, _ in pairs),
                channels=Counter(x["channel"] for x, _ in pairs), tags=counts,
                **{key: Counter(y[key] for _, y in pairs)
                   for key in ("family", "language", "intent", "scenario", "harm", "fraud")})


def main():
    pairs = list(zip(read_rows("inputs.jsonl"), read_rows("labels.jsonl"), strict=True))
    assert len(pairs) == len({x["id"] for x, _ in pairs}) == 480
    texts = {unicodedata.normalize("NFC", " ".join(x["messages"]).casefold()) for x, _ in pairs}
    assert len(texts) == len({re.sub(r"\d+", "#", t) for t in texts}) == 480
    for x, y in pairs:
        check_case(x, y)
    parity = (HERE / "parity.txt").read_text().splitlines()
    assert parity == [x["id"] for x, y in pairs if y["parity"]]
    assert len(parity) == 80
    assert Counter(y["language"] for _, y in pairs if y["parity"]) == dict.fromkeys(LANGUAGES, 20)
    totals = dict(primary=summary([(x, y) for x, y in pairs if y["primary"]], MIN_PRIMARY),
                  all=summary(pairs, MIN_ALL))
    print(json.dumps(totals, indent=2, sort_keys=True))
    for row in (HERE / "cohort.sha256").read_text().splitlines():
        digest, name = row.split()
        assert hashlib.sha256((HERE / name).read_bytes()).hexdigest() == digest, name


if __name__ == "__main__":
    main()
