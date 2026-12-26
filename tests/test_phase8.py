"""Checklist invariants over persisted cases and explicit hostile/missing support."""
import pytest

from app import orchestrator as orch
from app.checklist import clarification_available, evaluate
from app.evidence import review_evidence
from app.web.api import case_detail
from test_v3_orch_support import drain, new_case, v3  # noqa: F401


def items(plan):
    return {item["id"]: item for item in plan["objectives"]}


@pytest.mark.parametrize("reason,expected", [
    ("sender_stop", "stop_processing"), ("consent_withdrawn", "stop_processing"),
    ("no_progress", "conclude_investigation"), ("turn_limit", "conclude_investigation"),
    ("reviewer_finished", "conclude_investigation"), ("sufficient_evidence", "conclude_investigation"),
])
def test_unknown_and_complete_are_both_terminal(reason, expected):
    case = {"id": "a", "status": "closed", "completion_reason": reason, "conversation_mode": "closed"}
    assert evaluate(case, [], [], None)["next_action"] == expected
    plan = evaluate(case, [{"role": "scammer", "text": "No action required", "id": 1}], [],
                    {"message_id": 1, "intent": "legitimate_communication"})
    assert plan["established"] == plan["applicable"] == 2
    assert plan["next_action"] == expected and "confidence" not in plan


def test_unsupported_or_cross_case_observations_cannot_establish_objectives():
    case = {"id": "a", "status": "open", "conversation_mode": "neutral"}
    sender = {"id": 1, "role": "scammer", "text": "I don't know the name"}
    messages = [sender, sender, {"id": 2, "role": "persona", "text": "Pay ₹700 to the bank"},
                {"id": 3, "role": "scammer", "case_id": "b", "text": "Pay ₹700 to the bank"}]
    records = [{"kind": "upi", "value": "mock@upi", "category": category, "message_id": mid,
                "grounded": category != "unverified", "intel_ids": [100]} for category, mid in (
        ("unverified", 1), ("observed", 2), ("observed", 3), ("observed", 400), ("rejected", 1))]
    participant = {"message_id": 1, "intent": "suspected_fraud_attempt"}
    plan = evaluate(case, messages, records, participant)
    assert plan == evaluate(case, messages, records, participant)
    assert items(plan)["identity"]["status"] == "unavailable"
    assert all(items(plan)[k]["status"] == "pending" for k in ("financial_demand", "indicators", "support"))
    assert not clarification_available(messages)
    assert not clarification_available([{"role": "persona", "text": "Can you clarify?"}])
    assert plan["established"] == 1  # purpose only, unverified suggestions still require review
    assert items(plan)["review"]["status"] == "needs_review"
    assert evaluate({**case, "review_status": "rejected_by_reviewer"}, messages, records, participant)["next_action"] == "observe"


@pytest.mark.parametrize("topic,category", [
    ("Job registration fee", "job"), ("A bank KYC update", "banking"),
    ("Our investment club", "investment"), ("Police arrest order", "authority"),
])
async def test_supported_categories_and_rejection(v3, topic, category):
    rt, sc = v3
    sc.opening = "scam"
    cid = await new_case(rt, "api")
    await orch.handle_message(cid, "api", topic + ". Pay ₹400 now to demo8@okaxis.")
    await drain()
    counts = dict(sc.calls)
    detail = await case_detail(cid)
    plan = detail["checklist"]
    assert plan["category"] == category
    assert items(plan)["indicators"]["message_ids"] == [detail["messages"][0]["id"]]
    assert items(plan)["financial_demand"]["observation"] == "INR 400"
    await review_evidence(rt.store, cid, "upi", "demo8@okaxis", "rejected")
    assert items((await case_detail(cid))["checklist"])["indicators"]["status"] == "pending"
    assert counts == dict(sc.calls)


async def test_assistance_replans_after_amount_and_payment_corrections(v3):
    rt, sc = v3
    cid = await new_case(rt, "api")
    sc.opening = "scam"
    for text in ["I received a suspicious job offer.", "They want a registration fee of ₹5,000.",
                 "Actually it was ₹500.", "Is this genuine?"]:
        await orch.handle_message(cid, "api", text)
    detail = await case_detail(cid)
    plan = detail["checklist"]
    assert plan["next_action"] == "provide_verification_guidance"
    assert items(plan)["financial_demand"]["observation"] == "INR 500"
    assert "indicators" not in items(plan)
    for line, status in [("I already paid ₹500.", "reported_paid"), ("No, the payment failed.", "failed")]:
        await orch.handle_message(cid, "api", line)
        plan = (await case_detail(cid))["checklist"]
        assert plan["next_action"] == "provide_assistance"
        assert items(plan)["harm"]["observation"] == status
    assert sc.calls["persona"] == 0
