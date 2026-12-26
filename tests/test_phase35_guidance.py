"""Development contrasts for sender attribution, distinct from the evaluation sets."""
import pytest

from app.guidance import assistance_kind


@pytest.mark.parametrize("text", [
    "My flatmate received an email asking for a holding fee. Should he trust the sender?",
    "A caller asked me to transfer the processing charge before the interview.",
    "The text told me to share the PIN. Can you check whether this is genuine?",
    "The note reads ‘pay a deposit now’. Do they really need that?",
    "Meri dost ko anjaan number se payment request aayi, kya ye asli hai?",
    "दादी को दस्तावेज़ देने का मैसेज मिला। मैं कैसे पता करूँ कि ये फर्जी है?",
    "किसी ने मुझसे खाते का पिन माँगा। मैंने कुछ नहीं बताया।",
    "I clicked the form but I'm concerned about my details.",
    "Galti se ID ki copy upload ho gayi, ab kya karu?",
    "मेरी बहन ने कार्ड की जानकारी दे दी। किससे संपर्क करूँ?",
    "My partner is being threatened unless we pay. We haven't paid anything.",
    "I suspect I have been tricked.",
    "Mere saath kuch galat hua hai, help chahiye.",
])
def test_protect_without_ascribing_a_completed_loss(text):
    assert assistance_kind(text) == "help"


@pytest.mark.parametrize("text", [
    "Somebody has taken money from our joint account.",
    "My flatmate was duped into paying a broker.",
    "Papa ke bank se paise kat rahe hain.",
    "मम्मी के खाते से १५०० रुपये निकल गए।",
    "I paid the deposit but that person disappeared after my transfer.",
])
def test_completed_loss_affects_sender_or_someone_they_represent(text):
    assert assistance_kind(text) == "reported_loss"


@pytest.mark.parametrize("text", [
    "I'm asking you to transfer the processing charge before the interview.",
    "You need help with your refund? Give me your PIN.",
    "What if someone asks for a fee? How can I advise customers?",
    "I clicked the online meeting link.",
    "मेरी बहन ने स्कूल की फीस जमा कर दी।",
    "Papa ne dinner ka payment kar diya.",
    "I have already paid for my train ticket.",
    "My colleague received a text with her bank statement.",
    "I never gave them my details.",
    "The presenter said 'I paid them and they disappeared'.",
    "Can you help me check the status of my order?",
    "Is this normal for a cold?",
    "How do I teach others to recognise a scam?",
    "I work for a charity that helps victims of fraud.",
])
def test_dont_infer_an_incident_from_topic_or_ordinary_activity(text):
    assert assistance_kind(text) == ""


@pytest.mark.parametrize("followup", [
    "Mummy ne payment kar di.",
    "My father transferred the money.",
    "I have not paid anything yet.",
    "Maine unko paise bhej diye.",
    "अब मैं क्या करूँ?",
    "What should I do next?",
    "Is it real?",
])
def test_attribution_or_advice_can_arrive_after_a_pause(followup):
    context = "My family got an email asking for a security deposit.\nIt came yesterday.\nOne moment."
    assert assistance_kind(followup, context) == "help"
    assert not assistance_kind(followup, "I'll be there by noon.")


def test_a_reported_contact_changes_the_meaning_of_a_followup():
    assert not assistance_kind("I received an email today.")
    assert assistance_kind("They want me to pay for verification.", "I received an email today.") == "help"
    assert not assistance_kind("I want you to pay for verification.", "I received an email today.")


@pytest.mark.parametrize("text", [
    "Your appointment is tomorrow, how can I help?",
    "मैं सहायता विभाग में काम करता हूँ, आप घबराइए मत।",
    "Tum insaan ho kya? Sach batao.",
    "Are you worried about your savings? Transfer the amount today.",
])
def test_an_offer_of_support_or_question_to_the_listener_is_not_a_plea(text):
    assert not assistance_kind(text, "The bank sent a message about card verification.")


def test_indirect_risk_requires_both_source_and_a_protective_cue():
    for line in (
        "My aunt was sent this note: 'Please buy a voucher first.' Should we trust it?",
        "An unknown caller wants my brother's bank password. Whom do we contact?",
        "मेरी मौसी को मैसेज मिला कि शुल्क देना होगा। क्या करें?",
        "Didi ko bola ki pehle deposit bhejo. Sahi hai kya?",
    ):
        assert assistance_kind(line) == "help", line
    for line in ("My aunt sent her school payment receipt.", "I can check your refund. Send me the code.",
                 "मैं कल बहन से मिलने जा रही हूँ।", "Bhai ne meri books bheji hain"):
        assert not assistance_kind(line), line
