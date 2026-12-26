"""v3 persona: language mirroring (English, Hindi, Hinglish, code-switching, a switch mid-chat) and filler limiting.
Model calls are faked."""
from __future__ import annotations

import pytest

from app.persona import conversation
from app.persona.guard import filler_families, limit_filler, reply_guard
from app.persona.language import detect_language, is_informative
from app.persona.persona import fallback_reply, persona_turn
from test_a2_fakes import a2_cleanup, install  # noqa: F401

pytestmark = pytest.mark.usefixtures("a2_cleanup")


@pytest.fixture(autouse=True)
def _fresh_registry():
    conversation.registry.clear()
    yield
    conversation.registry.clear()


def _reply(text):
    return lambda step, kw: {"reply": text, "intel": [], "summary": "", "still_scam": True, "confidence": 0.9}


@pytest.mark.parametrize("text,lang", [
    ("Your KYC is pending, update it today.", "en"),
    ("This is Diya from HDFC, please update your details.", "en"),  # a name that is also a Hindi word
    ("Download our beta app for faster refunds.", "en"),  # "beta" alone is not Hindi
    ("Please share the details ji", "en"),  # one weak marker is not enough
    ("Madam aapka KYC pending hai, abhi update karna padega.", "hinglish"),
    ("Mere account se paise kat gaye, fraud ho gaya", "hinglish"),
    ("kal tak bas ek kaam karo", "hinglish"),
    ("Sir aapka account बंद ho jayega agar KYC nahi kiya", "hinglish"),  # Roman Hindi with a Devanagari word
    ("आपका बैंक खाता आज बंद हो जाएगा, तुरंत KYC अपडेट कीजिए।", "hi"),  # Devanagari with English words
    ("आपका पार्सल कस्टम में रुका है", "hi"),
])
def test_detect_language_mixed_text(text, lang):
    assert detect_language(text) == lang


def test_l01_behaviour_kept():
    assert detect_language("I\u2019m fine \u2705 thank you") == "en"
    assert detect_language("Aapko bas ek app install karna hai, very safe.") == "hinglish"
    assert detect_language("") == "en"


@pytest.mark.parametrize("text", ["ok", "Yes sir", "?", "9876543210", "", "ji", "hmm ok"])
def test_messages_without_language_signal_keep_the_previous_language(text):
    assert not is_informative(text)
    assert detect_language(text, previous="hi") == "hi"
    assert detect_language(text, previous="hinglish") == "hinglish"


def test_previous_is_ignored_for_informative_text():
    assert detect_language("Send the money now", previous="hi") == "en"
    assert detect_language("abhi paise bhejo", previous="en") == "hinglish"


@pytest.mark.parametrize("lang,needle", [("en", "plain simple English"), ("hinglish", "Hinglish"),
                                         ("hi", "Devanagari")])
async def test_prompt_mirrors_language(tmp_path, lang, needle):
    rt = await install(tmp_path, _reply("Okay."))
    texts = {"en": "Your KYC is pending, update it today.", "hinglish": "Madam aapka KYC pending hai, jaldi karo.",
             "hi": "आपका केवाईसी लंबित है, तुरंत अपडेट कीजिए।"}
    await persona_turn("c_lang_" + lang, [{"role": "scammer", "text": texts[lang]}], [], detect_language(texts[lang]),
                       "bait", [])
    assert needle in rt.cerebras.calls[0]["messages"][1]["content"]


async def test_language_switch_mid_conversation(tmp_path):
    rt = await install(tmp_path, _reply("Theek hai."))
    history = [{"role": "scammer", "text": "Your loan is approved, pay the file charge."},
               {"role": "persona", "text": "What file charge?"},
               {"role": "scammer", "text": "Madam aapko abhi 999 rupaye bhejne honge, jaldi karo."}]
    lang = detect_language(history[-1]["text"])
    assert lang == "hinglish"
    await persona_turn("c_switch", history, [], lang, "bait", [])
    assert "Hinglish" in rt.cerebras.calls[0]["messages"][1]["content"]
    history += [{"role": "persona", "text": "Kaun sa charge?"},
                {"role": "scammer", "text": "ठीक है, अब आप मेरे बताए नंबर पर पैसे भेजिए।"}]
    await persona_turn("c_switch", history, [], detect_language(history[-1]["text"]), "bait", [])
    assert "Devanagari" in rt.cerebras.calls[1]["messages"][1]["content"]


async def test_uninformative_last_message_keeps_the_conversation_language(tmp_path):
    """The orchestrator detects "en" for "ok"; the persona keeps replying in Hindi."""
    rt = await install(tmp_path, _reply("आप किस कंपनी से हैं?"))
    history = [{"role": "scammer", "text": "आपका पार्सल कस्टम में रुका है।"},
               {"role": "persona", "text": "कौन सा पार्सल?"},
               {"role": "scammer", "text": "ok"}]
    await persona_turn("c_keep", history, [], detect_language("ok"), "bait", [])
    assert "Devanagari" in rt.cerebras.calls[0]["messages"][1]["content"]


# ---------- filler limiting ----------
@pytest.mark.parametrize("text,previous,expected", [
    ("Beta, mujhe samajh nahi aaya. Thoda dheere batao?", "Beta, kaun ho aap?",
     "Mujhe samajh nahi aaya. Thoda dheere batao?"),
    ("Haan ji, beta, main sun rahi hoon, beta.", None, "Haan, main sun rahi hoon."),
    ("Which branch are you from, beta? I paid 10,000 last year.", "Hello beta",
     "Which branch are you from? I paid 10,000 last year."),
    ("Okay. Beta, aap kaun ho?", "beta ek minute", "Okay. Aap kaun ho?"),
    ("aap kaun ho ji?", "ji ek minute", "Aap kaun ho?"),
    ("बेटा, मुझे समझ नहीं आया। जी, थोड़ा धीरे बताओ? जी", None, "बेटा, मुझे समझ नहीं आया। थोड़ा धीरे बताओ?"),
    ("हाँ जी, बोलिए।", "हाँ, ठीक है।", "जी, बोलिए।"),
    ("Achha, theek hai. Yeh achha hai na?", "Achha ji", "Theek hai. Yeh achha hai na?"),  # "good" stays
])
def test_limit_filler(text, previous, expected):
    out, changed = limit_filler(text, previous)
    assert changed and out == expected


def test_limit_filler_leaves_single_new_filler_and_is_deterministic():
    text = "Which branch are you from, beta?"
    assert limit_filler(text, "Okay, thank you.") == (text, False)
    assert limit_filler(text, None) == (text, False)
    assert all(limit_filler("Haan ji, haan.", "Okay.") == limit_filler("Haan ji, haan.", "Okay.") for _ in range(5))


def test_guard_limits_filler_against_previous_reply_and_falls_back_when_nothing_is_left():
    out, flags = reply_guard("Haan ji.", "hinglish", recent=["Haan ji, bolo."])
    assert "filler" in flags and out == "Theek hai."
    out, flags = reply_guard("Achha, aap kaun si company se ho?", "hinglish", recent=["Achha, theek hai."])
    assert "filler" in flags and not (filler_families(out) & {"achha"})


async def test_persona_never_reuses_previous_filler(tmp_path):
    await install(tmp_path, _reply("Haan, refund kaise milega? Mujhe app chalana nahi aata."))
    history = [{"role": "scammer", "text": "Aapko refund milega."},
               {"role": "persona", "text": "Haan, main sun rahi hoon. Aage bolo."},
               {"role": "scammer", "text": "Madam, aapko 2000 rupaye ka refund milega, bas app install kijiye."}]
    turn = await persona_turn("c_filler", history, [], "hinglish", "bait", [])
    assert turn.reply == "Refund kaise milega? Mujhe app chalana nahi aata."


def test_fallbacks_mirror_language_and_vary_with_history():
    assert "Bye" in fallback_reply("x", "hinglish", "wrap_up")
    assert fallback_reply("x", "hi", "neutral") in ("ठीक है, धन्यवाद।", "ठीक है, समझ गई।")
    for lang in ("en", "hinglish", "hi"):
        assert "?" not in fallback_reply("x", lang, "neutral")
    history = [{"role": "scammer", "text": "Pay to UPI abc@okaxis"},
               {"role": "persona", "text": "U-P-I? Is that a new bank?"},
               {"role": "scammer", "text": "Pay to UPI abc@okaxis now"}]
    for _ in range(10):
        assert fallback_reply("Pay to UPI abc@okaxis now", history=history) != "U-P-I? Is that a new bank?"
