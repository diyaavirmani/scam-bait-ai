"""Contrast the speaker's account of a financial incident with advice, quotations and ordinary activity."""
import pytest

from app.guidance import assistance_kind


@pytest.mark.parametrize("text", [
    "They conned my younger sister into transferring her savings.",
    "My uncle's bank account was emptied yesterday.",
    "₹850 was deducted from my grandmother's account without permission.",
    "That fake courier tricked me into paying twice.",
    "The investment group stole my savings and stopped replying.",
    "Our son has been duped by a fake recruiter.",
    "Meri behen ke saath online fraud hua hai.",
    "Mere papa ne fake broker ko paise bhej diye.",
    "मेरी बहन के साथ ऑनलाइन ठगी हुई है।",
    "मेरे पापा ने फर्जी एजेंट को पैसे भेज दिए।",
    "मेरी माँ के खाते से ८०० रुपये निकल गए।",
])
def test_completed_harm_to_sender_or_relative(text):
    assert assistance_kind(text) == "reported_loss"


@pytest.mark.parametrize("text", [
    "Someone is threatening my aunt with arrest unless she pays.",
    "An impostor on a video call is asking my parents for money.",
    "Mere bhai se koi OTP maang raha hai.",
    "मेरी माँ से कोई ओटीपी मांग रहा है।",
    "A caller made me read out my bank OTP.",
    "Should I share my OTP with the person on the call?",
    "Someone asked me to share a verification code. Should I do it?",
    "A stranger is threatening me with arrest.",
    "They want us to pay a deposit. Is this safe?",
    "She is asking for my UPI PIN. What should I do?",
    "Is this link safe to click?",
    "Can you help me understand this scam message I received?",
    "Mujhe phone par OTP dene ko bol rahe hain.",
    "मैंने अपना ओटीपी बता दिया है।",
    "How can I lodge a complaint about an online scam?",
    "I want to file a complaint against a fake broker.",
    "Mujhe online fraud ki complaint karni hai.",
    "मुझे यूपीआई फ्रॉड की शिकायत करनी है।",
    "I was sent ‘verify your card now’. Should I trust this?",
    "“Deposit the fee today.” Should I pay them?",
    "I got a text saying send your PIN. Is it safe?",
    "‘Pay to unlock UPI.’ Kya mujhe paise bhejne chahiye?",
    "‘खाता बंद हो जाएगा।’ क्या ये नकली है?",
    "Someone said 'I lost ₹900'. Is this for real?",
    "I never shared my PIN. Someone is asking for it, what should I do?",
])
def test_advice_or_exposure_without_loss(text):
    assert assistance_kind(text) == "help"


@pytest.mark.parametrize("text", [
    "No money was taken from my account.",
    "There was no unauthorised payment on my card.",
    "My money wasn't stolen.",
    "Nobody stole my savings.",
    "They never stole my savings.",
    "Call us today for your KYC update.",
    "Call me for details about the deposit.",
    "I never shared the OTP with my sister on a call.",
    "No one asked me for the OTP.",
    "My brother hasn't received any suspicious emails.",
    "If someone asks me for my password, what should I do?",
    "My father told me that OTP stands for one time password.",
    "Can I pay my rent by UPI?",
    "What does it mean if I get a scam call?",
    "Is this a safe place to park my bike?",
    "I did not get scammed.",
    "Mere saath fraud nahi hua.",
    "मेरे साथ धोखाधड़ी नहीं हुई है।",
    "मैंने ओटीपी नहीं बताया है।",
    "We never shared a password.",
    "I might not have paid the fee.",
    "I got a new office key and shared the door code.",
    "I received a payment from my sister by UPI.",
    "My dad sent me the UPI receipt for our electricity bill.",
    "What is an OTP scam?",
    "Can you help explain how UPI works?",
    "What should I do if I get a phishing message?",
    "Is this a safe way to store potatoes?",
    "Your account was emptied. Send me your password.",
    "He told me 'my sister was scammed'.",
    "If someone scammed my daughter I would be angry.",
])
def test_no_personal_incident(text):
    assert assistance_kind(text) == ""


@pytest.mark.parametrize("text", [
    "I may have sent money to a fraudster.",
    "I'm not sure whether my dad was scammed.",
    "Shayad mere papa ke saath fraud hua hai.",
])
def test_uncertain_disclosure(text):
    assert assistance_kind(text) == "possible_loss"


@pytest.mark.parametrize("text", [
    "Should we trust it?",
    "My mum received that message.",
    "That is what the caller told me.",
    "Ye message mujhe mila tha.",
    "क्या यह असली है?",
])
def test_prior_request_supplies_context_only(text):
    assert assistance_kind(text, "Transfer ₹220 now to prevent card suspension.") == "help"
    assert assistance_kind(text, "We will be there soon.") == ""


@pytest.mark.parametrize("text,previous", [
    ("My aunt lives nearby. She received a text asking about her KYC.", ""),
    ("They threatened him with arrest over the telephone.", "My brother has a question."),
    ("Someone phoned saying my account would be frozen unless I did as instructed.", ""),
    ("Ek call aya, bola card turant block kar denge.", ""),
    ("Could I ask about an email I got? I am worried about fraud.", ""),
    ("It was sent to me by a stranger, I am checking it with you.", "Transfer the deposit immediately."),
    ("Mujhe ek message mila: 'Pay the fee now or we will suspend your card.'", ""),
    ("They've forwarded me this: 'Enter your PIN immediately to reactivate your account.'", ""),
])
def test_contact_direction_across_clauses_and_turns(text, previous):
    assert assistance_kind(text, previous) == "help"


@pytest.mark.parametrize("text", [
    "My aunt is a bank manager. She got a letter inviting her to a conference.",
    "If they threatened my father with arrest, what would that mean?",
    "My uncle called his bank to block his old card.",
    "She received a verification code for my order.",
    "We have frozen your account. Transfer funds to me for verification.",
    "A colleague phoned saying our meeting would be postponed.",
    "My bank sent me this: 'Payment of your bill is due next week.'",
])
def test_no_harm_inferred_from_arbitrary_third_party_context(text):
    assert not assistance_kind(text)
