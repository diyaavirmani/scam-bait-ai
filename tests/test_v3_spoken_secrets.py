"""A one-time code read aloud on a call is masked before it is stored, like a written one (privacy, Defect 12)."""
import pytest

from app.persona.safety import REDACTED, redact_secrets


@pytest.mark.parametrize("text,gone", [
    ("my OTP is four five six one", "four five six one"),
    ("the otp is 4 five 6 one two", "4 five 6 one two"),
    ("OTP hai char paanch chhe ek", "char paanch chhe ek"),
    ("ओटीपी चार पांच छह एक है", "चार पांच छह एक"),
    ("pin is double seven three nine", "double seven three nine"),
    ("nine eight one two is the verification code", "nine eight one two"),
])
def test_spoken_code_next_to_a_secret_word_is_masked(text, gone):
    out, n = redact_secrets(text)
    assert n >= 1 and REDACTED in out
    assert gone not in out


@pytest.mark.parametrize("text", [
    "call me on nine eight seven six five four three two one zero",  # a phone number with no secret word: evidence
    "I have one two three questions about the parcel",
    "the otp will come later, call nine eight seven six five four three two one zero tomorrow at noon please ok",
])
def test_spoken_numbers_without_a_nearby_secret_word_are_kept(text):
    out, _ = redact_secrets(text)
    if "otp" not in text:
        assert out == text
    else:  # the number is far from the secret word
        assert "nine eight seven six five four three two one zero" in out


@pytest.mark.parametrize("text,gone", [
    ("You will get an SMS like: Your eSIM activation code is 302785. Do not share.", "302785"),
    ("I have sent a reversal code 448812 to your mobile", "448812"),
    ("I can see the code on my screen also, it is four eight two nine one three. Just read it back to me from your SMS",
     "four eight two nine one three"),
    ("Code mere screen pe bhi dikh raha hai, four eight two nine one three. Bas apne SMS se padh ke bata dijiye",
     "four eight two nine one three"),
])
def test_codes_named_by_purpose_or_sent_by_sms_are_masked(text, gone):
    out, n = redact_secrets(text)
    assert n >= 1 and gone not in out


@pytest.mark.parametrize("text", [
    "My pin code is 110001, near the post office",
    "Your reference code is 482913 for the complaint",
    "Use promo code 4455 at checkout",
])
def test_postal_reference_and_promo_codes_stay_as_evidence(text):
    assert redact_secrets(text) == (text, 0)
