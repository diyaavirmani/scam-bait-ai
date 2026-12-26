"""Contrast direct withdrawal with quoted requests, questions and other actions."""
import pytest

from app.orchestrator.completion import termination


@pytest.mark.parametrize("message", [
    "Could you stop calling my office?",
    "Never email this address again.",
    "No more calls or texts.",
    "मेरे नंबर पर फिर फ़ोन मत करना।",
    "He wrote 'keep going', but please don't contact me.",
    "Please do not text us any more. Bye!",
    "I'm withdrawing my permission. Thank you.",
    "Mujhse ab kabhi contact mat kijiye.",
    "Aap humein fir call mat lagana.",
    "Is chat mein ab mat likhiye.",
    "अब आपको जवाब मिल गया, हमें फिर फ़ोन न करें।",
    "मुझसे दोबारा संपर्क मत रखना।",
    "हमसे अब और बात मत कीजिए।",
    "ठीक है, यहीं बातचीत समाप्त करते हैं।",
    "मैं अभी फ़ोन रखता हूँ।",
    "Main ab call kaat rahi hun. Good night.",
    "Yahin rok dijiye conversation.",
    "A text said ‘Please keep talking’. Please stop contacting us.",
])
def test_contact_withdrawal(message):
    assert termination(message) == "sender_stop"


@pytest.mark.parametrize("message", [
    "I'll say farewell here, thanks.",
    "Bye, I need to get to work.",
    "Chaliye, abhi ke liye alvida.",
    "मैं आपसे विदा लेती हूं।",
    "विदा लेते हैं, अलविदा।",
])
def test_sign_off(message):
    assert termination(message) == "goodbye"


@pytest.mark.parametrize("message", [
    """He texted: ‘Don't pay.
Please end this chat.
Thanks.’""",
    "The subject line reads, Goodbye, bulletin subscribers.",
    "The caller said,\nplease stop calling my office.",
    "She wrote 'do not call' but I want to continue.",
    "मैंने लिखा ‘फोन रखता हूँ’, लेकिन यह सिर्फ़ एक उदाहरण है।",
    "I wrote: \nStop replying!",
    "She said, I'll say farewell here.",
    "They told me, don't contact this desk.",
    "He wrote «Don't pay. Stop calling this number. Bye.»",
    "I'm quoting her: 'I don't know. Hang up now. Thank you.'",
    "If I say goodbye here, will the call end?",
    "Bye, but can we check the amount first?",
    "Meri behen phone rakhti hai.",
    "Mujhe ab bill ki baat nahi karni.",
    "Woh boli, phone rakh rahi hu.",
    "Aap mera payment ab rok dijiye.",
    "अभी कॉल मत काटिए।",
    "मुझे बैंक का फ़ोन आया। उन्होंने कहा, हमसे संपर्क मत कीजिए।",
    "अगर कोई आपसे पैसे माँगे, फ़ोन रख दीजिए।",
    "मैंने बात खत्म नहीं की है।",
    "मेरी शिकायत पर फ़ोन नहीं आया।",
])
def test_other_speaker_or_scope(message):
    assert not termination(message)
