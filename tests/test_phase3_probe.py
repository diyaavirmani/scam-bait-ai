import pytest

from evals.live import BudgetExceeded, LiveRefused
from evals.provider_probe import reserve


def test_no_partial_budget_or_retries(monkeypatch):
    for name in ("OPENAI_API_KEY", "CEREBRAS_API_KEY"):
        monkeypatch.setenv(name, "synthetic-placeholder")
    monkeypatch.setenv("CI", "yes")
    with pytest.raises(LiveRefused):
        reserve(2, 1)
    # Exercise the pure preflight function without making a request or constructing a client.
    from evals.live import CI_ENV_VARS
    for name in CI_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEMO_MODE", "0")
    with pytest.raises(LiveRefused):
        reserve(2, float("nan"))
    with pytest.raises(BudgetExceeded):
        reserve(1, 1)
    with pytest.raises(BudgetExceeded):
        reserve(2, .0001)
    assert reserve(2, 1).by_step == {"cerebras.flag": 1, "openai.decisions": 1}
