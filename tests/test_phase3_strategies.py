"""Counterfactual measurements must never use expected labels as provider input."""
import pytest

from evals.dataset import SCENARIOS_PATH
from evals.schema import load_cases
from evals.strategies import compare, measure


async def test_same_scores_different_labels_have_identical_routes():
    case = load_cases(SCENARIOS_PATH)[0]
    relabelled = case.model_copy(update={"fraud_label": "legitimate"})
    for strategy in "ABCDE":
        left = await measure(case, strategy)
        right = await measure(relabelled, strategy)
        assert left["verdict"] == right["verdict"]
        assert left["calls"] == right["calls"]


async def test_comparison_uses_last_sender_scores_and_all_denominators():
    cases = load_cases(SCENARIOS_PATH)
    case = next(c for c in cases if c.replay.flag[0].p_scam < .5 and c.replay.flag[-1].p_scam > .5)
    assert (await measure(case, "B"))["verdict"] == "scam"
    output = await compare(cases)
    for name, row in output["arms"].items():
        c = row["binary_fraud"]
        assert c["n"] == 134 and sum(c["confusion"].values()) == 134
        assert sum(row["assistance"].values()) == 24
        assert sum(row["ambiguous"].values()) == 9
        assert row["rows"] == 167 and row["no_sender"] == 1
        assert row["requests"] == sum(row["calls"].values())
        assert row["local_dispatch_us"]["p95"] >= row["local_dispatch_us"]["median"]
    assert output["arms"]["A"]["requests"] == 332
    assert output["arms"]["B"]["calls"] == {"cerebras": 166}
    assert output["arms"]["C"]["calls"] == {"decisions": 166}
    assert output["arms"]["E"]["requests"] < output["arms"]["A"]["requests"]


@pytest.mark.parametrize("first,second,want", [(.99, .01, "unknown"), (None, .9, "scam"), (None, None, "unknown")])
async def test_conflicts_and_failures_keep_actual_request_counts(first, second, want):
    case = load_cases(SCENARIOS_PATH)[0]
    for steps, score in ((case.replay.flag, first), (case.replay.decisions, second)):
        for step in steps:
            step.p_scam, step.fault = score, "timeout" if score is None else None
    result = await measure(case, "E")
    assert result["verdict"] == want
    assert result["calls"] == {"cerebras": 1, "decisions": 1}
    assert result["failures"] == (first is None) + (second is None)
