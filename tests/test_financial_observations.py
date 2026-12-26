"""Per-mention money roles and conservative summaries of sender claims."""
import pytest

from app.evidence import build_records
from app.extraction import extract
from app.extraction.money import amount_span, amounts, normalise_amount
from app.report.analytics import assess


def observe(*lines):
    case = dict(id="synthetic", status="closed", conversation_mode="closed", fraud_assessment="suspected")
    messages = [dict(case_id=case["id"], id=i, role="scammer", text=s) for i, s in enumerate(lines, 1)]
    intel = []
    for message in messages:
        for item in extract(message["text"]):
            if item.kind == "amount":
                intel.append(dict(id=len(intel) + 1, case_id=case["id"], message_id=message["id"],
                                  kind="amount", value=item.value, grounded=1))
    records = build_records(case, messages, intel)
    return assess(case, messages, records, None, [])[1]


@pytest.mark.parametrize("expression,value", [
    ("$24", "USD 24"), ("USD 35.50", "USD 35.50"), ("13 EUR", "EUR 13"), ("€2,500", "EUR 2500"),
    ("£3.95", "GBP 3.95"), ("gbp 1,200", "GBP 1200"), ("₹350", "INR 350"),
])
def test_currency_and_span(expression, value):
    text = "Pay " + expression + " now"
    assert normalise_amount(expression) == value
    assert list(amounts(text)) == [(value, (4, 4 + len(expression)))]
    assert not amount_span("INR 24", "Pay USD 24")


@pytest.mark.parametrize("bad", ["$25-€35", "USD 30 to USD 45", "£20%", "USD 1,50", "£340 INR", "₹25 EUR",
                                  "£3.459", "USD 500 followers", "1 lakh dollars"])
def test_rejects_ambiguous_currency(bad):
    assert not list(amounts(bad))


@pytest.mark.parametrize(("line", "role"), [
    ("Maine kal ₹260 bheje the.", "reported_paid"),
    ("खाते से ₹250 कट गए।", "reported_paid"),
    ("मैंने ₹650 भेजे थे।", "reported_paid"),
    ("I paid €34 yesterday.", "reported_paid"),
    ("The debit was £21.", "reported_paid"),
    ("Deposit ke liye ₹450 chahiye", "requested"),
    ("कृपया ₹700 जमा कीजिए।", "requested"),
    ("She requested $51 as a handling charge.", "requested"),
    ("Transfer of ₹700 bank ne reject kar diya", "failed"),
    ("₹501 ka bhugtan asafal raha", "failed"),
    ("Aapko ₹400 milenge", "reward"),
    ("नया कूपन ₹450 का मिलेगा।", "reward"),
    ("Earn €52 for every order.", "reward"),
    ("The repair estimate was £120.", "quoted"),
    ("वस्तु का दाम ₹125 है।", "quoted"),
    ("I may have paid ₹120.", "unverified"),
    ("The message said 'I paid ₹400'.", "unverified"),
    ("I didn't pay $40.", "negated"),
])
def test_semantics(line, role):
    report = observe(line)
    assert report["financial"][0]["role"] == role
    if role not in ("requested", "reported_paid", "reward"):
        assert not report["totals"]


def test_totals_are_per_role_and_currency_and_repeat_safe():
    facts = observe("Please send USD 15 and ₹350 for shipping.", "Send INR 350.", "I paid €3.50.",
                    "The reward is ₹950.", "A later transfer of $17 failed.")
    assert facts["totals"] == {"requested": {"USD": 15, "INR": 350}, "paid": {"EUR": 3.5},
                               "reward": {"INR": 950}}
    assert facts["amounts_by_role"]["requested"]["INR"] == [350]
    assert len([r for r in facts["financial"] if r["value"] == "INR 350"]) == 2


def test_distinct_unconnected_amounts_are_listed_but_not_added():
    facts = observe("Pay ₹35 as a fee.", "Pay ₹70 if you choose express delivery.")
    assert facts["amounts_by_role"]["requested"]["INR"] == [35, 70]
    assert "INR" not in facts["totals"].get("requested", {})
    linked = observe("Pay $10.20 plus $2.35 for shipping.")
    assert linked["totals"] == {"requested": {"USD": 12.55}}


def test_correction_replaces_charge_without_exposing_the_old_value():
    facts = observe("Pay USD 90.", "Correction: the fee is USD 45.")
    assert facts["totals"] == {"requested": {"USD": 45}}
    assert "USD 90" not in str(facts)
    assert facts["financial"][0]["correction_message_ids"] == [2]


def test_denied_attempt_and_later_settlement_keep_separate_sources():
    facts = observe("My ₹810 transfer failed.", "I paid ₹810 on my second try.")
    assert [(r["role"], r["message_id"]) for r in facts["financial"]] == [("failed", 1), ("reported_paid", 2)]
    assert facts["totals"] == {"paid": {"INR": 810}}


def test_requested_then_paid_is_not_a_typo():
    facts = observe("They asked for ₹800 but I actually paid ₹490.")
    assert facts["totals"] == {"requested": {"INR": 800}, "paid": {"INR": 490}}
    assert not any(r["corrected"] for r in facts["financial"])


def test_reporting_a_mistaken_payment_keeps_it_as_a_claim():
    facts = observe("I paid £35 by mistake.", "Please send £49.")
    assert facts["totals"] == {"paid": {"GBP": 35}, "requested": {"GBP": 49}}


def test_withdrawn_quote_cannot_appear_as_a_demand():
    assert not observe("The £460 fee was a typo.")["totals"]
    assert not observe('The poster says "Pay $9 to win $1,000".')["totals"]
    assert not observe("I paid £95.", "That payment failed.")["totals"]


def test_role_carry_requires_no_conflict_or_doubt():
    facts = observe("I paid ₹50 and may have paid ₹950.", "Yes, ₹50.")
    assert [r["role"] for r in facts["financial"]] == ["reported_paid", "unverified", "reported_paid"]
    assert facts["totals"] == {"paid": {"INR": 50}}
    facts = observe("Pay ₹36.", "I paid ₹36.", "Yes, ₹36.")
    assert facts["financial"][-1]["role"] == "unverified"


def test_governing_verb_can_follow_several_amounts():
    facts = observe("€80 aur ₹920 maange.")
    assert facts["totals"] == {"requested": {"EUR": 80, "INR": 920}}


def test_quoted_correction_does_not_revise_evidence():
    facts = observe("Please pay $125.", 'The poster said "Correction: pay $35".')
    assert facts["totals"] == {"requested": {"USD": 125}}
    assert not any(r["corrected"] for r in facts["financial"])


def test_wrong_recipient_does_not_retract_amount():
    facts = observe("I paid $120, but the recipient was wrong.", "I paid $40.")
    assert facts["amounts_by_role"] == {"paid": {"USD": [120, 40]}}
    assert facts["totals"] == {}
