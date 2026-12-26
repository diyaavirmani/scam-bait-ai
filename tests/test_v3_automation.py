"""Automated-interaction classifier (app/detection/automation.py): local, explainable, independent of fraud."""
import json
import time

import pytest

from app.detection import automation
from app.detection.automation import DECIDE, assess
from app.domain import InteractionAssessment, TurnObservation


def caller(text, **kw):
    return TurnObservation(text=text, role="caller", **kw)


def persona(text, **kw):
    return TurnObservation(text=text, role="persona", **kw)


DELIVERY_EN = ("This is an automated message from QuickShip. Your parcel with tracking number 4471 2290 will be "
               "delivered today between 2 PM and 6 PM. Please do not reply to this call.")
BANK_ALERT_EN = ("Dear customer, this is an automated call from your bank. Rs 2,450 has been debited from your "
                 "account ending 1234 on 12 December. If this transaction was not made by you, please call the "
                 "number on the back of your card. Thank you.")
DELIVERY_HINGLISH = ("Namaste, yeh ek swachalit call hai. Aapka order aaj shaam 6 baje tak deliver kiya jayega. "
                     "Kripya is call ka jawab na dein. Dhanyavaad.")
BANK_ALERT_HINDI = ("प्रिय ग्राहक, यह एक स्वचालित कॉल है। आपके खाते से 2450 रुपये डेबिट किए गए हैं। अधिक जानकारी के "
                    "लिए अपनी शाखा से संपर्क करें। धन्यवाद।")
LOAN = ("Congratulations! You have a pre-approved personal loan offer of up to 5 lakh rupees at the lowest "
        "interest rate. Zero processing fee, instant approval. To apply now, press 1.")
LOAN_HINGLISH = ("Namaskar! Aapke liye pre approved personal loan offer, 10 lakh tak, sabse kam byaaj dar par. "
                 "Loan ke liye abhi 1 dabayein.")
PROPERTY = ("Welcome to Green Valley Homes. Book your 2 BHK and 3 BHK flats starting at just 45 lakh. Limited "
            "period offer with no cost EMI. Bookings open this weekend only. To speak to our property advisor, "
            "press 1. To unsubscribe, press 9.")
CREDIT_CARD = ("Dear customer, you are eligible for a lifetime free credit card with exclusive offer cashback on "
               "every purchase. This is a limited time offer. Press 1 to apply now, or press 2 to hear this "
               "message again.")
IVR_MENU = ("Thank you for calling Sunrise Bank. For English, press 1. Hindi ke liye 2 dabayein. To check your "
            "account balance, press 3. To speak to a customer service executive, press 9. To repeat this menu, "
            "press star.")
HUMAN_SCAMMER = [
    persona("Hello?"),
    caller("Hello sir, I am calling from SBI head office. Can you hear me?"),
    persona("Yes, which branch are you calling from?"),
    caller("Sir I am calling from the Mumbai branch, KYC department. Your KYC is pending and your account will "
           "be blocked today."),
    persona("Blocked? Why?"),
    caller("Sir please listen to me, tell me the OTP you received, otherwise account will be blocked. "
           "Do you understand?"),
]
AGENT = [
    caller("Hello sir? Hello? Can you hear me? My name is Amit, I am calling from the loan department.",
           response_gap_ms=900, overlapped_persona=False),
    caller("Yes sir, tell me, what loan amount do you need?", response_gap_ms=700, overlapped_persona=False),
]


def names(a: InteractionAssessment) -> set[str]:
    return {s.name for s in a.signals}


@pytest.mark.parametrize("text", [DELIVERY_EN, BANK_ALERT_EN, DELIVERY_HINGLISH, BANK_ALERT_HINDI],
                         ids=["delivery_en", "bank_alert_en", "delivery_hinglish", "bank_alert_hindi"])
def test_legitimate_notification_is_automated_transactional(text):
    a = assess([caller(text)])
    assert a.interaction_type == a.initial_interaction_type == a.current_interaction_type == "automated"
    assert a.automation_kind == "transactional" and a.commercial_intent == "transactional"
    assert a.confidence >= 0.6 and a.classification_version == 1 and not a.transition_detected
    assert "scripted_announcement" in names(a)
    assert len([s for s in a.signals if s.weight > 0]) >= 2  # never one deciding feature


@pytest.mark.parametrize("text", [LOAN, LOAN_HINGLISH], ids=["english", "hinglish"])
def test_repeated_loan_announcement_is_marketing(text):
    a = assess([caller(text), persona("Hello? Who is this?"), caller(text)])
    assert (a.interaction_type, a.automation_kind, a.commercial_intent) == ("automated", "marketing", "promotional")
    assert {"repeated_phrases", "ivr_instructions"} <= names(a)
    vocab = next(s for s in a.signals if s.name == "commercial_vocabulary")
    assert vocab.weight == 0.0 and "promotional" in vocab.value  # intent only, never a vote on automation


@pytest.mark.parametrize("text", [PROPERTY, CREDIT_CARD], ids=["property", "credit_card"])
def test_property_and_credit_card_promotions(text):
    a = assess([caller(text)])
    assert (a.interaction_type, a.automation_kind, a.commercial_intent) == ("automated", "marketing", "promotional")


def test_ivr_menu_english_and_hindi():
    a = assess([caller(IVR_MENU)])
    assert a.interaction_type == "automated" and a.automation_kind == "ivr"
    ivr = next(s for s in a.signals if s.name == "ivr_instructions")
    assert {"press 1", "2 dabayein", "press star"} <= set(ivr.value) and len(ivr.value) <= automation.MAX_LISTED
    split = assess([caller("Welcome to City Hospital."), caller("For appointments, press 1."),
                    caller("Hindi mein jankari ke liye do dabayein."), caller("To repeat this menu, press 9."),
                    caller("मुख्य मेनू के लिए 0 दबाएं।")])
    assert split.interaction_type == "automated" and split.automation_kind == "ivr"
    assert "0 दबाएं" in next(s for s in split.signals if s.name == "ivr_instructions").value


def test_mixed_transition_with_previous_keeps_history():
    first = assess([caller(LOAN), caller(LOAN)])
    assert first.interaction_type == "automated" and first.classification_version == 1
    later = assess(AGENT, first)
    assert later.interaction_type == "mixed" and later.transition_detected
    assert later.initial_interaction_type == "automated" and later.current_interaction_type == "human"
    assert later.classification_version == 2
    assert later.automation_kind == "marketing" and later.commercial_intent == "promotional"
    history = next(s for s in later.signals if s.name == "history").value
    assert history == [{"version": 1, "interaction_type": "automated", "current_interaction_type": "automated",
                        "automation_kind": "marketing", "commercial_intent": "promotional",
                        "confidence": first.confidence}]
    # a mixed session stays mixed: more human lines update current, history is carried
    again = assess([caller("Okay sir, tell me your city and monthly salary, theek hai?")], later)
    assert again.interaction_type == "mixed" and again.initial_interaction_type == "automated"
    assert again.classification_version == 2
    assert next(s for s in again.signals if s.name == "history").value == history


def test_mixed_transition_found_inside_one_session():
    obs = [caller(LOAN), persona("Hello?"), caller(LOAN), persona("Hello? Who is this?"), *AGENT]
    a = assess(obs)
    assert (a.interaction_type, a.initial_interaction_type, a.current_interaction_type) == (
        "mixed", "automated", "human")
    assert a.transition_detected and a.classification_version == 1
    t = next(s for s in a.signals if s.name == "segment_transition")
    assert t.value == {"from": "automated", "to": "human", "at_line": 3}
    # the orchestrator passes the whole session each time: same answer with the previous assessment
    b = assess(obs, assess(obs[:3]))
    assert b.interaction_type == "mixed" and b.initial_interaction_type == "automated"
    assert b.classification_version == 2


def test_human_then_ivr_transfer_is_mixed():
    obs = [caller("Hello sir, I am calling from the bank about your card. Can you hear me?"), persona("Yes."),
           caller("Okay sir, one minute, I am transferring you, theek hai?"), caller(IVR_MENU)]
    a = assess(obs)
    assert (a.interaction_type, a.initial_interaction_type, a.current_interaction_type) == (
        "mixed", "human", "automated")
    assert a.automation_kind == "ivr"


def test_plain_human_conversation():
    a = assess([persona("Hello, who is this?"), caller("Hello? Hi, it's me, Ravi. Can you hear me?"),
                persona("Yes Ravi, I can hear you now."),
                caller("Achha good. Listen, are you coming for dinner tonight?"), persona("Yes, what time?"),
                caller("Around eight. Theek hai?")])
    assert (a.interaction_type, a.automation_kind, a.commercial_intent) == ("human", "none", "none")
    assert "live_conversation_markers" in names(a)
    assert all(s.weight <= 0 for s in a.signals)


def test_timings_alone_can_separate_a_recording_from_a_person():
    text = ("We are reaching out regarding the new scheme in your area for households and residents, details "
            "will follow shortly in this message from the office")
    rec = assess([caller(text, start_ms=0, end_ms=24000, overlapped_persona=True), persona("Hello?"),
                  caller(text, start_ms=25000, end_ms=39000, overlapped_persona=True)])
    assert rec.interaction_type == "automated" and rec.automation_kind == "prerecorded"
    assert rec.commercial_intent == "other"
    assert {"long_uninterrupted_speech", "talks_over_persona"} <= names(rec)
    live = assess([caller("Hello, is this Meera?", start_ms=0, end_ms=1500), persona("Yes, who is this?"),
                   caller("It is Kavya from the clinic, about tomorrow", start_ms=4000, end_ms=6500,
                          response_gap_ms=800, overlapped_persona=False),
                   persona("Oh hi, what about it?"),
                   caller("Your slot moved to eleven, is that fine?", start_ms=9000, end_ms=11000,
                          response_gap_ms=700, overlapped_persona=False)])
    assert live.interaction_type == "human" and "responsive_timing" in names(live)


@pytest.mark.parametrize("obs", [[], [caller("Hello?")], [persona("Hello, who is calling?")],
                                 [caller("Your order has been shipped.")]],
                         ids=["empty", "one_word", "persona_only", "one_short_line"])
def test_unknown_on_insufficient_evidence(obs):
    a = assess(obs)
    assert a.interaction_type == a.current_interaction_type == "unknown"
    assert a.automation_kind == "unknown" and a.commercial_intent == "unknown"
    assert a.confidence <= 0.25 and a.classification_version == 0 and not a.transition_detected


def test_previous_label_is_kept_when_new_lines_say_nothing():
    first = assess([caller(LOAN), caller(LOAN)])
    same = assess([caller("ok")], first)
    assert same == first
    vague = assess([caller("the weather is nice and the market is open today")], first)
    assert vague.interaction_type == "automated" and vague.classification_version == 1
    assert "previous_label_kept" in names(vague)


def test_human_scammer_is_human_and_there_is_no_fraud_output():
    a = assess(HUMAN_SCAMMER)
    assert a.interaction_type == "human" and a.automation_kind == "none"
    dumped = json.dumps(a.model_dump()).lower()
    assert "fraud" not in dumped and "scam" not in dumped
    assert not any(k for k in InteractionAssessment.model_fields if "fraud" in k or "scam" in k)
    # fraud vocabulary does not move the automation score: same label with and without it
    plain = [o if o.role == "persona" else caller(o.text.replace("OTP", "code").replace("KYC", "form")
                                                  .replace("blocked", "closed")) for o in HUMAN_SCAMMER]
    assert assess(plain).interaction_type == "human"


def test_no_single_signal_reaches_the_decision_threshold():
    cases = [[caller(t)] for t in (DELIVERY_EN, BANK_ALERT_HINDI, LOAN, PROPERTY, IVR_MENU)] + [HUMAN_SCAMMER]
    for obs in cases:
        for s in assess(obs).signals:
            assert abs(s.weight) < DECIDE, s


def test_bounded_runtime_on_long_input():
    big = ("press 1 hello sir loan offer can you hear me " * 200)[:4000]
    assert len(big) == 4000
    start = time.perf_counter()
    for _ in range(10):
        assess([caller(big)])
    assess([caller("a" * 4000)])
    assess([caller(big * 3)])  # longer than one line may be: capped at MAX_TEXT_CHARS
    assess([caller(big) for _ in range(1000)])  # capped at MAX_OBSERVATIONS and MAX_TOTAL_CHARS
    assert time.perf_counter() - start < 2.0
