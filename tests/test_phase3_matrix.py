"""Sidecar diagnostics must never turn an abstention or out-of-order transition into a pass."""
import pytest

from evals.phase3 import binary, compare, transition_counts


def test_abstentions_are_in_total_recall_and_coverage_but_not_decided_accuracy():
    score = binary([(True, True), (True, None), (False, False), (False, None), (False, True)])
    assert score["confusion"] == {"tp": 1, "tn": 1, "fp": 1, "fn": 0, "missed_positive": 1, "missed_negative": 1}
    assert score["coverage"] == 3 / 5
    assert score["accuracy"] == 2 / 5
    assert score["decided_accuracy"] == 2 / 3
    assert score["recall"] == score["precision"] == score["f1"] == .5
    assert binary([(False, None)])["decided_accuracy"] is None


def test_transition_prefix_order_within_each_dimension_only():
    expected = [("interaction", "automated"), ("mode", "persona"), ("interaction", "mixed")]
    out = transition_counts(expected, [("mode", "persona"), ("interaction", "mixed"),
                                       ("interaction", "automated"), ("mode", "closed")])
    assert out["matched"] == 2
    assert out["reordered"] == 1
    assert out["missing"] == 0
    assert out["unlabelled"] == 1
    assert out["dimensions"]["interaction"]["matched"] == 1
    assert transition_counts(expected, [("mode", "persona"), *expected])["matched"] == 3


def test_missing_predecessor_is_not_an_inverted_transition():
    expected = [("mode", "automated_observation"), ("mode", "persona")]
    out = transition_counts(expected, expected[1:])
    assert out["matched"] == out["reordered"] == 0
    assert out["blocked_by_gap"] == out["missing"] == 1


def test_comparison_refuses_fixture_drift(tmp_path):
    with pytest.raises(ValueError, match="fixture"):
        compare({"sha256": "x"}, {"sha256": "y"}, tmp_path)
