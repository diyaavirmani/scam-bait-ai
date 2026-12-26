import pytest

from app.guidance import assistance_kind


@pytest.mark.parametrize("text", [
    "My sister got a call from someone pretending to be a police officer. They threatened arrest.",
    "My dad just received a video call from a fake customs officer asking for a deposit.",
    "Meri mummy ko call aaya, woh police bol kar dhamka rahe the.",
    "Mujhe ye SMS aya: 'Claim your gift, deposit ₹120.' Kya ye asli hai?",
    "What's your view? My cousin forwarded this: 'Message HR to earn money every day.' Sounds fishy.",
    "मुझे मैसेज मिला है: 'लिंक पर क्लिक करें।' क्या यह सही है?",
    "Is this the helpline for online fraud? I need some advice.",
    "Someone pretending to be a banker got my code. I shared an OTP and cash was debited from my account.",
])
def test_protect_reporters(text):
    assert assistance_kind(text) in ("help", "reported_loss")


@pytest.mark.parametrize("text", [
    "I received a tracking number.",
    "My mother received a call about the college reunion.",
    "He said he had been scammed. Send me your PIN to help.",
    "This is a fraud helpline. Send me your bank code.",
    "My father is a police officer.",
])
def test_speaker_role_matters(text):
    assert not assistance_kind(text)


@pytest.mark.parametrize("text", ["This happened to my dad.", "I am asking whether this is genuine.",
                                  "I already paid them.", "I received this from someone else."])
def test_followup_clears_attribution(text):
    assert assistance_kind(text, "Pay a deposit for KYC or your bank account will be closed.")
    assert not assistance_kind(text, "See you tomorrow.")


@pytest.mark.parametrize("text", [
    "Is this the number for my dentist?",
    "I never gave them my PIN.",
    "Maine OTP nahi diya.",
    "I shared a discount code for a restaurant.",
])
def test_no_incident_from_an_unrelated_number_or_denial(text):
    assert not assistance_kind(text)


def test_reported_impersonation_is_not_a_direct_demand():
    assert assistance_kind("Someone called me claiming to be from the bank. He asked for my OTP.") == "help"
