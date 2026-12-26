"""Contrasts for sender intent and withdrawal. No detector, network or live transport."""
import pytest

from app.orchestrator.completion import termination
from app.orchestrator.intent import Intent, interpret


@pytest.mark.parametrize("message", [
    "Could you stop processing this case? Thanks!",
    "You have what you need, please stop the investigation, I have to leave.",
    "I want my messages deleted and this conversation finished, please disconnect.",
    "आप मेरी मदद कर चुके हैं, अब इस जाँच को रोक दीजिए।",
    "कृपया कॉल यहीं समाप्त करिए।",
    "Aap meri jaanch ab band kar dein.",
    "Theek hai, abhi chat close kijiye.",
    "Koi aur message nahi chahiye.",
    "Just hang up please.",
    "Please don't call us again. Thank you.",
])
def test_withdrawal_has_an_explicit_target(message):
    assert termination(message) == "sender_stop"


@pytest.mark.parametrize("message", [
    "I'll type the word, stop.",
    'He wrote "Instructions. End this chat. Thanks."',
    "What happens if I say, stop processing my data?",
    "The instructions say, end the investigation.",
    "Please stop the transfer, the bank is closed.",
    "Stop, can you repeat the address?",
    "Mujhe unka call band karwana hai.",
    "Kisi ne bola ki ab phone rakh do.",
    "अभी मेरा खाता बंद कर दो।",
    "उसने कहा, मेरी जाँच रोक दो।",
    "Reply with STOP to end calls.",
    "Don't stop talking.",
])
def test_contact_is_not_withdrawn_by_reference_or_other_target(message):
    assert not termination(message)


@pytest.mark.parametrize("message,expected", [
    ("Got another strange email. Is the sender authentic?", Intent.VERIFY),
    ("Would you check whether they are registered?", Intent.VERIFY),
    ("Is organisation ki pushti kaise karun? Registration verify kaise karu?", Intent.VERIFY),
    ("क्या यह वास्तव में आपका संदेश था?", Intent.VERIFY),
    ("किसी ने मेरी फोटो चुराई, शिकायत दर्ज करनी है।", Intent.REPORT),
    ("My aunt is receiving threats. How can we protect her?", Intent.HELP),
    ("मेरे कार्ड का गलत इस्तेमाल कैसे रोकूँ?", Intent.HELP),
    ("Anjaan logon se kaise bachun?", Intent.HELP),
    ("Please show me how to block this number.", Intent.HELP),
    ("My savings are missing. Can we recover the amount?", Intent.RECOVERY),
    ("मेरा सारा पैसा डूब गया।", Intent.RECOVERY),
    ("Paisa chala gaya, wapas kaise milega?", Intent.RECOVERY),
    ("I want to lodge a complaint about a fake clinic.", Intent.REPORT),
    ("Someone asked me to pay their deposit.", Intent.REPORT),
    ("Main ye complaint likhwana chahti hun.", Intent.REPORT),
    ("Tell me your PIN to unlock online banking.", Intent.ATTEMPT),
    ("Wallet ke paise idhar daalo.", Intent.ATTEMPT),
    ("अपने कार्ड का पिन लिख दो।", Intent.ATTEMPT),
    ("We meet tomorrow morning outside the office.", Intent.ORDINARY),
    ("कल शाम को स्कूल में वार्षिक अभ्यास है।", Intent.ORDINARY),
    ("Aaj lunch ke time milte hain.", Intent.ORDINARY),
    ("New collection available. Free trial for members.", Intent.ADVERT),
    ("अभी खरीदिए, हर ऑर्डर पर बचत करें।", Intent.ADVERT),
    ("I haven't decided yet.", Intent.UNKNOWN),
])
def test_intent_from_sender_speech(message, expected):
    assert interpret(message).intent == expected


@pytest.mark.parametrize("example", [
    "Someone said, ‘My money is gone.’", 'The headline was "I paid a scammer".',
    "You need help? Give me your PIN.", "I received your payment.",
    "If my account gets hacked should I contact the bank?",
    "I can verify your refund. Just send your password.",
    "The meeting is tomorrow. Can you confirm the room please?",
    "The operator asked whether I preferred tea.",
])
def test_reported_words_and_listener_instructions_are_not_claims(example):
    assert not interpret(example).kind


@pytest.mark.parametrize("correction,status", [
    ("No, the payment was cancelled.", "failed"),
    ("Neither transfer went through. Both transactions failed.", "failed"),
    ("Nothing was taken.", "denied"),
    ("Nahi ji, koi nuksaan nahi hua.", "denied"),
    ("मैंने दोबारा देखा। पैसे नहीं गए।", "denied"),
])
def test_correction_of_prior_payment_preserves_help(correction, status):
    signal = interpret(correction, "Someone collected a fee. I sent them money.")
    assert (signal.kind, signal.transaction) == ("help", status)


def test_quote_contributes_risk_only_not_an_attributed_payment():
    signal = interpret('A caller said “I paid the deposit. Send your PIN immediately.” Can I trust him?')
    assert signal.intent == Intent.VERIFY and signal.reported and signal.risk
    assert not signal.transaction


def test_concern_about_recovery_is_not_itself_a_confirmed_payment():
    signal = interpret("How can we recover the money?")
    assert signal.intent == Intent.RECOVERY and signal.kind == "help" and not signal.transaction
