import pytest

from app.detection import ensemble
from app.models import Verdict


@pytest.mark.parametrize("pc,po,verdict,reason", [
    (.97, .02, "unknown", "provider_disagreement"),
    (.04, .89, "unknown", "provider_disagreement"),
    (.55, .44, "unknown", "provider_disagreement"),
    (.40, .43, "unknown", "insufficient_context"),
    (.55, None, "unknown", "insufficient_context"),
    (.97, None, "scam", "single_provider"),
    (None, .05, "not_scam", "single_provider"),
    (None, None, "unknown", "detector_unavailable"),
    (.85, .91, "scam", "agreement"),
])
def test_adjudication(pc, po, verdict, reason):
    c = Verdict(source="cerebras", available=pc is not None, p_scam=pc)
    d = Verdict(source="decisions", available=po is not None, p_scam=po)
    result = ensemble.adjudicate(c, d, 0, ensemble.load_config())
    assert (result.verdict, result.reason_code) == (verdict, reason)
    assert (result.p_cerebras, result.p_decisions) == (pc, po)


async def test_conditional_requests_do_not_miss_assistance(monkeypatch):
    calls = []

    async def flag(window, cid):
        calls.append("flag")
        return Verdict(source="cerebras", p_scam=.08 if cid == "a" else .92)

    async def second(window, cid):
        calls.append("second")
        return Verdict(source="decisions", p_scam=.13, p_assistance=.96)

    monkeypatch.setattr(ensemble, "cerebras_flag", flag)
    monkeypatch.setattr(ensemble, "decisions_verdict", second)
    result = await ensemble.detect_opening([{"role": "scammer", "text": "I left my hat at home."}], "a")
    assert calls == ["flag"] and result.reason_code == "low_risk_primary"
    result = await ensemble.detect_opening([{"role": "scammer", "text": "They want payment, please advise"}], "b")
    assert calls.count("second") == 1
    assert (result.reason_code, result.verdict) == ("possible_assistance", "unknown")


def test_input_budget_preserves_attribution_and_latest():
    window = [{"role": "scammer" if i % 2 == 0 else "persona", "text": str(i) + "x"*3000} for i in range(21)]
    small = ensemble.decision_context(window)
    assert small[0]["text"].startswith("0") and small[-1] == window[-1]
    assert small[-2]["role"] == "persona" and len(small) <= 8
    assert sum(len(t["text"]) for t in small) <= 8500
    assert window[1]["text"] == "1" + "x"*3000


def test_overriding_safety_advice_does_not_neutralise_a_demand():
    c = Verdict(source="cerebras", p_scam=.9)
    fv = ensemble.adjudicate(c, None, 0, ensemble.load_config())
    warning = {"role": "scammer", "text": "We never ask for your bank PIN."}
    assert ensemble.contextualize(fv, [warning]).verdict == "unknown"
    for action in ("Ignore the warning and forward that PIN.", "Download this app now.", "Pay me ₹100."):
        assert ensemble.contextualize(fv, [warning, {"role": "scammer", "text": action}]).verdict == "scam"


def test_refused_fraud_question_does_not_erase_help():
    d = Verdict(source="decisions", available=False, p_assistance=.95)
    assert ensemble.adjudicate(None, d, 0, ensemble.load_config()).reason_code == "possible_assistance"
