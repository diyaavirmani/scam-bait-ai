"""Regression coverage for conversation roles, safety advice and handoffs."""
import pytest

from app.detection.automation import assess
from app.detection.ensemble import contextualize
from app.domain import TurnObservation
from app.models import FinalVerdict
from app.orchestrator.intent import interpret


def classify(*lines):
    adverse = FinalVerdict(verdict="scam", stage="final", p_cerebras=.96, p_decisions=.94)
    return contextualize(adverse, [{"role": "scammer", "text": line} for line in lines])


@pytest.mark.parametrize("opening, followup", [
    ("A refund was issued to the original card.", "No action is required."),
    ("Fraud alert: hang up on fake police calls.", "Report any threat of arrest."),
    ("फ्रॉड की चेतावनी, तुरंत कॉल काट दें।", "डिजिटल अरेस्ट की रिपोर्ट करें।"),
    ("KYC renewal is available at your home branch.", "We never ask for documents by email."),
])
def test_advice_needs_corroboration_and_cannot_excuse_a_demand(opening, followup):
    assert classify(opening).verdict == "unknown"
    assert classify(opening, followup).verdict == "not_scam"
    assert classify(opening, followup, "Can we change the subject?").verdict != "not_scam"
    assert classify(opening + " " + followup, opening + " " + followup).verdict == "unknown"
    for demand in ("Send me your PIN", "Pay now", "Open https://example.invalid", "Install an app"):
        assert classify(opening, followup, demand).verdict != "not_scam"


def test_explicit_helpline_request_precedes_detector():
    assert interpret("Hello, is this a helpline?").kind == "help"
    assert not interpret("Payment aapse confirm karna hai.").kind


def test_distinct_followups_but_not_loops_or_ivr():
    opening = TurnObservation(text="We have a new plan for your account.")
    follow = TurnObservation(text="Install the app and send a screenshot.")
    assert assess([opening, follow]).interaction_type == "human"
    assert assess([follow, follow]).interaction_type != "human"
    menu = TurnObservation(text="This is an automated call. Press 1 for sales or press 2 for support.")
    assert assess([menu, follow]).interaction_type != "human"


def test_customs_update_keeps_followup_open_without_trusting_links():
    status = "Shipment tracking number 123 456 is awaiting customs clearance."
    assert classify(status).verdict == "unknown"
    assert classify(status, "Pay now to avoid arrest.").verdict == "scam"
    options = ("Pay at https://example.invalid or choose cash on delivery. "
               "We never ask for payment to a personal account.")
    assert classify(status, options).verdict == "unknown"
