"""The transcript, model validator and direct evidence must agree on whole INR expressions."""
import pytest

from app.evidence import build_records, find_source_detail, infer_role, literal_span, supports
from app.extraction import extract, validate
from app.models import IntelCandidate, MAX_TEXT_CHARS


def money(text):
    return [c.value for c in extract(text) if c.kind == "amount"]


@pytest.mark.parametrize(("expression", "amount"), [
    ("₹500", "500"), ("₹ 500", "500"), ("Rs 500", "500"), ("Rs. 500", "500"), ("INR 500", "500"),
    ("500 rupees", "500"), ("500 rupaye", "500"), ("499/-", "499"), ("₹499.99", "499.99"),
    ("₹0.99", "0.99"), ("₹1,234.56", "1234.56"), ("₹1,00,000", "100000"), ("₹1,50,000.50", "150000.50"),
    ("₹2.5 lakh", "250000"), ("2.5 lakhs", "250000"), ("1 lac", "100000"), ("10 lakh rupees", "1000000"),
    ("₹10 crore", "100000000"), ("1.25 crore", "12500000"), ("₹5k", "5000"), ("Rs 15K", "15000"),
    ("₹2 thousand", "2000"), ("INR 1 lakh", "100000"), ("₹1.25 crore", "12500000"),
    ("rS.  23.1", "23.10"), ("0.29 lakh", "29000"), ("₹99,99,99,999.99", "999999999.99"),
    ("२.५ लाख रुपये", "250000"), ("दो लाख रुपये", "200000"), ("paanch hazaar rupaye", "5000"),
    ("two lakh rupees", "200000"), ("five hundred rupees", "500"),
])
def test_whole_amount_from_sender_and_model(expression, amount):
    expected = "INR " + amount
    text = f"Transfer {expression}."
    assert money(text) == [expected]
    assert [c.value for c in validate([IntelCandidate(kind="amount", value=expression, source="persona")])] == [expected]
    assert literal_span("amount", expected, text) == (9, 9 + len(expression))
    assert supports("amount", expected, text)


@pytest.mark.parametrize("text", [
    "Call +91 90000 00001. Account 123456789012", "On 10/12/2024 order #499, ref ID AB-200, postcode 110001",
    "500 messages, 20%, 10 km, 12 kg", "Payment reference 1234", "10 lakh people", "5k followers",
    "₹500%", "₹500-₹700", "₹500 to ₹700", "500-600 rupees", "₹15,00", "₹3.999", "₹0.00",
    "₹12.34.56", "₹100abc", "100.1234 rupees", "₹" + "9" * 120, "₹2 lakh 50 thousand",
])
def test_ambiguous_or_non_financial(text):
    assert money(text) == []


def test_amount_at_input_limit_is_never_truncated():
    assert money(" " * (MAX_TEXT_CHARS - 2) + "₹2.5 lakh") == []


def test_distinct_mentions_keep_roles_and_do_not_sum():
    text = "The registration fee is ₹499 and the refundable deposit is ₹2,500. Pay Rs. 499.00 to win ₹5 lakh."
    assert money(text) == ["INR 499", "INR 2500", "INR 500000"]
    assert infer_role("amount", "INR 499", text) == "requested_amount"
    assert infer_role("amount", "INR 2500", text) == "requested_amount"
    assert infer_role("amount", "INR 500000", text) != "requested_amount"
    assert infer_role("amount", "INR 499", "Pay Rs. 499 now.") == "requested_amount"
    assert infer_role("amount", "INR 499", "I transferred ₹499 yesterday.") != "requested_amount"
    assert infer_role("amount", "INR 499", "Balance ₹499, pay ₹99 now.") != "requested_amount"


def test_only_whole_expressions_in_sender_messages_verify():
    messages = [
        {"role": "scammer", "id": 1, "text": "My reference code is 250000."},
        {"role": "persona", "id": 2, "text": "Is that ₹250000?"},
        {"role": "scammer", "id": 3, "text": "Transfer ₹2.5 lakh."},
    ]
    for wrong in ["INR 2", "INR 5", "INR 2.50"]:
        assert not supports("amount", wrong, messages[-1]["text"])
        assert literal_span("amount", wrong, messages[-1]["text"]) is None
        assert find_source_detail("amount", wrong, messages) is None
    assert not supports("amount", "INR 499", "Pay ₹499.99")
    detail = find_source_detail("amount", "INR 250000", messages)
    assert detail.message_id == 3 and detail.span == (9, 18)
    intel = [{"kind": "amount", "value": "INR 250000", "message_id": 3, "source": "persona", "grounded": 1}]
    rec, = build_records({"id": "synthetic"}, messages, intel)
    assert rec["category"] == "supported_by_transcript"
    assert rec["sources"] == [{"case_id": "synthetic", "message_id": 3, "span": [9, 18], "method": "literal"}]


def test_old_partial_claim_cannot_become_direct_evidence_or_borrow_another_source():
    messages = [{"role": "scammer", "id": 1, "text": "Transfer ₹2.5 lakh."},
                {"role": "scammer", "id": 2, "text": "Balance ₹2."}]
    intel = [{"kind": "amount", "value": "INR 2", "message_id": 1, "source": "regex", "grounded": 1}]
    case = {"id": "synthetic", "verdict": "scam", "fraud_assessment": "confirmed"}
    rec, = build_records(case, messages, intel)
    assert rec["category"] == "unverified" and not rec["grounded"] and not rec["suspect"]
    assert rec["sources"] == []
    assert intel[0]["grounded"] == 1  # Revalidation must not mutate historical source rows.


@pytest.mark.parametrize("expression", [
    "₹1 000", "₹1, 500.00", "1 234 rupees", "-500 rupees", "between ₹500 and ₹700",
    "₹9 lakh customers", "two lakh fifty thousand rupees", "two hundred and five rupees",
    "1 lakh dollars", "₹2 lakh 30 thousand rupees", "₹1.234.56 lakh",
])
def test_no_partial_expression_when_uncertain(expression):
    assert money(expression) == []


def test_large_explicit_amounts_do_not_turn_into_identifiers():
    candidates = extract("Account balance ₹1000000000. Transfer ₹9000000001 to 9000000002.")
    assert [(c.kind, c.value) for c in candidates] == [
        ("phone", "+919000000002"), ("amount", "INR 1000000000"), ("amount", "INR 9000000001")]


def test_model_suggestions_are_not_promoted_by_display_time_rechecks():
    from app.evidence import check_amounts
    messages = [{"id": 10, "role": "scammer", "text": "Transfer ₹2.5 lakh."}]
    intel = [{"kind": "amount", "value": "INR 250000", "grounded": 0, "message_id": None},
             {"kind": "amount", "value": "INR 2", "grounded": 1, "message_id": 10},
             {"kind": "amount", "value": "INR 250000", "grounded": 1, "message_id": 10}]
    checked = check_amounts(intel, messages)
    assert [(c["grounded"], c["span"]) for c in checked] == [(0, None), (0, None), (1, [9, 18])]
    assert "span" not in intel[2] and intel[1]["grounded"] == 1


def test_recheck_requires_the_exact_cited_message_in_the_same_case():
    from app.evidence import check_amounts
    messages = [{"case_id": "a", "id": 8, "role": "scammer", "text": "Transfer ₹2."}]
    rows = [{"kind": "amount", "case_id": "b", "value": "INR 2", "grounded": 1, "message_id": mid}
            for mid in (None, 8)]
    assert all(not row["grounded"] for row in check_amounts(rows, messages))
