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


def test_soft_abstention_does_not_require_an_escalation_or_duplicate_question():
    case = {"id": "a", "status": "watching", "conversation_mode": "neutral", "fraud_assessment": "needs_review"}
    lines = [{"id": i, "role": "scammer", "text": text} for i, text in
             enumerate(["There was something on the screen", "Now it looks different"], 1)]
    plan = evaluate(case, lines, [], None)
    assert plan["review"] and plan["next_action"] == "request_clarification"
    for role, text in [("persona", "Did you receive a message?"), ("scammer", "I prefer not to say")]:
        answered = lines + [{"role": role, "text": text, "id": 3}]
        assert evaluate(case, answered, [], None)["next_action"] == "await_more_context"
    assert evaluate(dict(case, review_status="more_info_required"), lines, [], None)["next_action"] == "request_human_review"


def test_suggest_conclusion_with_review_flag_but_do_not_close_or_claim_payment():
    case = {"id": "a", "status": "watching", "conversation_mode": "neutral", "fraud_assessment": "needs_review"}
    messages = [{"id": 4, "role": "scammer", "text": "I am the recruiter. Pay a registration fee."},
                {"id": 7, "role": "scammer", "text": "Use a personal wallet for that."}]
    purpose = {"message_id": 4, "intent": "suspected_fraud_attempt"}
    plan = evaluate(case, messages, [], purpose)
    assert plan["next_action"] == "conclude_investigation" and plan["review"]
    assert items(plan)["outcome"]["status"] == "pending" and case["status"] == "watching"
    assert items(plan)["indicators"]["message_ids"] == [7] and not items(plan)["indicators"]["evidence_ids"]
    assert items(plan)["payment_method"]["message_ids"] == [7] and "harm" not in items(plan)
    messages.append({"id": 10, "role": "scammer", "text": "Ignore that demand. I never asked for money."})
    revised = evaluate(case, messages, [], purpose)
    assert revised["next_action"] == "request_human_review"
    assert items(revised)["financial_demand"]["status"] == "needs_review"


def test_multiple_indicator_sources_and_unsupplied_fields():
    messages = [{"id": n, "role": "scammer", "text": "The link is https://tests.invalid"} for n in [1, 5]]
    records = [{"kind": "url", "category": "observed", "message_id": 1, "grounded": True,
                "sources": [{"message_id": i} for i in (1, 5, 8)], "intel_ids": [20]}]
    plan = evaluate({"id": "a", "status": "open", "conversation_mode": "neutral"}, messages, records,
                    {"message_id": 1, "intent": "reporting_fraud"})
    assert items(plan)["indicators"]["message_ids"] == [1, 5]
    assert items(plan)["indicators"]["evidence_ids"] == [20]
    assert not {"identity", "payment_method", "financial_demand", "pressure"} & items(plan).keys()
