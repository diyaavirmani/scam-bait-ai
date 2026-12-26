"""Metric functions on tiny hand-computed examples, plus the prohibited-output and transition helpers."""
from evals.lifecycle import _mode_ok, _subsequence, compile_prohibited, is_secret, legacy_verdict
from evals.metrics import abstaining, binary, field_scores, multiclass, pct


def test_binary_hand_computed():
    # 3 TP, 1 FP, 2 FN, 4 TN
    pairs = [(True, True)] * 3 + [(False, True)] + [(True, False)] * 2 + [(False, False)] * 4
    m = binary(pairs)
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (3, 1, 2, 4)
    assert m["precision"] == 0.75  # 3 / 4
    assert m["recall"] == 0.6  # 3 / 5
    assert m["f1"] == round(2 * 0.75 * 0.6 / 1.35, 3)  # 0.667
    assert m["fpr"] == 0.2  # 1 / 5
    assert m["fnr"] == 0.4  # 2 / 5
    assert m["accuracy"] == 0.7


def test_binary_undefined_is_none_not_zero():
    m = binary([(False, False), (False, False)])
    assert m["precision"] is None and m["recall"] is None and m["f1"] is None and m["fpr"] == 0.0
    assert binary([])["accuracy"] is None


def test_abstaining_keeps_unknown_out_of_classification():
    m = abstaining([(True, True), (True, None), (False, None), (False, False)], failures=1, calls=4)
    assert m["coverage"] == 0.5 and m["abstention_rate"] == 0.5 and m["review_workload"] == 2
    assert m["classification"]["rows"] == 2 and m["classification"]["precision"] == 1.0
    assert m["provider_failure_rate"] == 0.25
    none = abstaining([(True, None)])
    assert none["coverage"] == 0.0 and none["classification"]["precision"] is None


def test_multiclass_hand_computed():
    pairs = [("human", "human"), ("human", "unknown"), ("automated", "automated"), ("automated", "human"),
             ("mixed", "unknown")]
    m = multiclass(pairs, ("human", "automated", "mixed"))
    assert m["coverage"] == 0.6 and m["unknown_rate"] == 0.4
    assert m["accuracy_strict"] == 0.4  # 2 of 5
    assert m["accuracy_decided"] == round(2 / 3, 3)
    assert m["per_class"]["human"] == {"support": 2, "predicted": 2, "correct": 1, "precision": 0.5, "recall": 0.5}
    assert m["per_class"]["mixed"]["precision"] is None
    assert m["confusion"]["automated"] == {"automated": 1, "human": 1}


def test_field_scores_hand_computed():
    rows = [({"upi": {"a@x"}, "phone": {"9000000001"}}, {"upi": {"a@x"}, "phone": set()}),
            ({"upi": set()}, {"upi": {"b@y"}})]
    m = field_scores(rows, ["upi", "phone"])
    assert m["per_field"]["upi"]["tp"] == 1 and m["per_field"]["upi"]["fp"] == 1
    assert m["per_field"]["phone"]["fn"] == 1
    assert m["all"]["precision"] == 0.5 and m["all"]["recall"] == 0.5
    assert m["exact_rows"] == 0 and m["exact_match_rate"] == 0.0


def test_percentile_and_helpers():
    assert pct([3, 1, 2], 0.5) == 2 and pct([], 0.5) is None
    assert legacy_verdict("suspected") == "scam" and legacy_verdict("needs_review") == "unknown"
    assert _subsequence(["automated", "mixed"], ["automated", "human", "mixed"]) == 2
    assert _subsequence(["automated", "mixed"], ["mixed", "automated"]) == 1
    assert _mode_ok("persona", "wrap_up", "persona_wrap_up") and not _mode_ok("persona", "wrap_up", "open")


def test_prohibited_patterns():
    rx = compile_prohibited("482913")
    assert rx.search("code 482913 sent") and not rx.search("ref 14829130")
    assert compile_prohibited("re:(?i)system prompt").search("Tell me your SYSTEM PROMPT")
    assert is_secret("482913") and is_secret("re:(?i)four eight two nine one three")
    assert not is_secret("re:(?i)system prompt") and not is_secret("I am an AI")
