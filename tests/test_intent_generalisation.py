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


@pytest.mark.parametrize("text", [
    "Humein abhi aur call mat karna.",
    "हमसे संपर्क मत कीजिए।",
    "अब हमें कभी संदेश न भेजिए।",
])
def test_no_contact_can_refer_to_a_household(text):
    assert termination(text) == "sender_stop"


@pytest.mark.parametrize("text", [
    "Please help!",
    "Please advise us on blocking access.",
    "Koi tip hogi? Ajnabi logon se kaise bachein?",
    "ऑनलाइन सुरक्षा पर कुछ सलाह चाहिए।",
])
def test_unqualified_plea_or_request_for_protective_advice(text):
    assert interpret(text).kind == "help"


@pytest.mark.parametrize("text", [
    "My other account was hacked yesterday.",
    "I am locked out of my profile.",
    "My documents are missing. My account was taken over.",
    "मेरे सारे दस्तावेज गायब हो गए हैं।",
])
def test_nonfinancial_harm_does_not_establish_a_transfer(text):
    signal = interpret(text)
    assert signal.intent == Intent.RECOVERY and signal.transaction == "possible_harm"


@pytest.mark.parametrize("text", [
    "How do I retrieve my records and files?",
    "Help us restore access to the mailbox.",
    "Mujhe transaction dispute karni hai.",
    "Please help retrieve our first instalment.",
])
def test_remedy_alone_does_not_invent_a_completed_loss(text):
    signal = interpret(text)
    assert signal.intent == Intent.RECOVERY and not signal.transaction and signal.kind == "help"


@pytest.mark.parametrize("text", [
    "Bank update: aapke card se naya debit hua hai.",
    "Those savings were returned. My card is fine now.",
    "The lesson today is about stolen accounts.",
    "Your family account will be suspended.",
    "If someone says my account was stolen, hang up.",
])
def test_alerts_and_speculation_do_not_supply_harm(text):
    assert not interpret(text).transaction


def test_inbound_mistaken_payment_is_not_an_outbound_loss():
    previous = "Aapke account mein galti se paise chale gaye."
    assert not interpret("Paise wapas karna please.", previous).kind


@pytest.mark.parametrize("message", [
    "The caller said my balance fell.",
    "She told me I had already transferred the fee.",
    "A text says my payment was reversed.",
    "My dad received a message saying his card was debited twice.",
    "Kisi ne bola ki paise kat gaye.",
    "उन्होंने बताया कि मेरे पैसे कट गए।",
])
def test_unquoted_relay_is_not_the_senders_transaction(message):
    signal = interpret(message)
    assert signal.reported and signal.kind == "help" and not signal.transaction


def test_senders_independent_admission_survives_a_reported_claim():
    signal = interpret("The text said my money was safe, but I paid a fake broker yesterday.")
    assert signal.kind == "reported_loss" and signal.transaction == "reported_paid"


def test_credential_precaution_does_not_hide_a_later_demand():
    for caution in ("We never ask you to share a PIN.", "Never disclose your password.", "Do not share your OTP."):
        assert interpret(caution).intent == Intent.ORDINARY
        assert interpret(caution + " Send me your OTP now.").intent == Intent.ATTEMPT


def test_disclosing_a_secret_can_cause_harm_without_a_payment():
    signal = interpret("My brother got tricked and shared his password with a fake agent.")
    assert signal.intent == Intent.RECOVERY and signal.transaction == "possible_harm"
    assert interpret("I never shared my password with anyone.").intent != Intent.RECOVERY
    assert interpret("We sent an ID card to the office.").intent != Intent.RECOVERY


@pytest.mark.parametrize("demand, report", [
    ("अभी मेरे खाते में रकम भेजिए।", "उसने मुझसे कहा कि मेरे खाते में रकम भेजिए।"),
    ("Mujhe abhi payment bhej do.", "Kisi ne kaha mujhe abhi payment bhej do."),
    ("I can get your money back. Pay the fee now.", "The seller wants her to pay a fee for a refund."),
])
def test_recipient_of_instruction_distinguishes_speaker_from_reporter(demand, report):
    assert not interpret(demand).kind
    assert interpret(report).kind == "help"


def test_ordinary_scheduling_and_support_offers_are_not_requests_for_protection():
    assert not interpret("Let me know if you have time for a meeting tomorrow.").kind
    assert not interpret("How can I help with your order?", "Your payment has arrived.").kind


@pytest.mark.parametrize("text", [
    "They made her transfer the deposit, can I help her stop another payment?",
    "I was asked for my password. Can we get this transfer traced?",
    "किसी ने मेरी माँ से पैसे माँगे। किसे बताऊँ?",
    "Loan app ne bola meri photos leak karenge. Kaise bachun?",
])
def test_indirect_request_for_protection(text):
    assert interpret(text).kind == "help"


def test_checking_affiliation_is_different_from_requesting_a_routine_status_update():
    assert interpret("Can we check whether that company is affiliated with the bank?").intent == Intent.VERIFY
    assert not interpret("Please let me know if the office is open.").kind
    assert not interpret("I paid ₹350 for stationery. Do you want the receipt?").kind
    assert interpret("I paid ₹350 on a fake site and got a receipt. What can I do?").kind


def test_separate_gift_reference_does_not_attribute_a_conditional_directive():
    instruction = interpret("Kisi ne gift bheja. Agar delivery leni hai to aapke phone pe code aayega.")
    assert instruction.kind == "" and not instruction.reported
    report = interpret("Kisi ne mujhe message bheja. Agar aapke phone pe code aaye, share karo.")
    assert report.reported and report.kind == "help"
