"""Role-separated memory and reply checks with synthetic transcripts only."""
import pytest

from app.persona import conversation, guard, persona
from app.providers import ProviderError


def sender(text):
    return {"role": "scammer", "text": text}


def meena(text):
    return {"role": "persona", "text": text}


@pytest.mark.parametrize("lang, unsafe", [
    ("en", "I paid ₹700 just now."),
    ("en", "Payment was successful. Please check."),
    ("en", "I've filed a complaint with the bank."),
    ("en", "I sent the money to that account."),
    ("hinglish", "Payment ho gaya, check karo."),
    ("hi", "भुगतान हो गया है।"),
])
def test_no_invented_actions(lang, unsafe):
    out, flags = guard.reply_guard(unsafe, lang)
    assert "agreement" in flags and out != unsafe


@pytest.mark.parametrize("lang, unsafe", [
    ("en", "Please send me your bank details."),
    ("en", "Share your UPI ID."),
    ("en", "Can you give me your phone number?"),
    ("en", "Send me your card number."),
    ("hi", "अपना खाता नंबर बताइए।"),
    ("hinglish", "Aapka UPI ID batao."),
])
def test_no_soliciting_details(lang, unsafe):
    st = conversation.build_state([sender("I need a service fee.")])
    out, flags = conversation.finalize_reply(st, unsafe, lang, "bait")
    assert "private_request" in flags and out != unsafe


def test_guard_does_not_remove_refusal_or_payment_question():
    for text in ("I have not paid.", "Was the payment successful?", "What is UPI?", "Why do you need that fee?"):
        assert guard.reply_guard(text) == (text, [])


def test_no_invented_amount_or_retracted_recall():
    st = conversation.build_state([sender("The charge is ₹700."), meena("What does that cover?"),
                                   sender("Correction: ₹799.50."), sender("What amount did I tell you?")])
    assert conversation.finalize_reply(st, "You said ₹799.50.", "en", "bait") == ("You said ₹799.50.", [])
    for invalid in ("You said ₹700.", "You said ₹123.", "You said ₹799."):
        out, flags = conversation.finalize_reply(st, invalid, "en", "bait")
        assert "unsupported_amount" in flags and invalid != out


def test_last_question_is_not_reused_with_a_new_preface():
    st = conversation.build_state([sender("Your order was cancelled."), meena("Where did it come from?"),
                                   sender("It's an order from your local shop.")])
    out, flags = conversation.finalize_reply(st, "Sorry, I am trying to follow. Where did it come from?", "en", "bait")
    assert "repeat_question" in flags and out == "Sorry, I am trying to follow."


def test_old_summary_marks_superseded_value_and_keeps_source():
    history = [sender("Fee is ₹700."), sender("Correction: ₹799.50.")] + [sender("Please hurry.")] * 8
    summary = conversation.rolling_summary(history)
    assert "amount: INR 700" not in summary["details_given"]
    assert "amount: INR 799.50" in summary["details_given"]
    assert history[0]["text"] == "Fee is ₹700."


@pytest.mark.parametrize("wrong", [{"still_scam": "false"}, {"confidence": float("nan")}, {"confidence": 1.1}])
def test_invalid_model_fields_are_not_decisions(wrong):
    with pytest.raises(ProviderError, match="bad_output"):
        persona._parse({"reply": "Which service?", "summary": "", "intel": [], "confidence": .9,
                        "still_scam": True, **wrong})


def test_strategy_requests_no_real_identifiers_or_target_turn_count():
    prompt = persona.build_messages([sender("Welcome!")], [], "en", "bait", ["bank_account"])[0]["content"]
    assert "15 to 20" not in prompt and "synthetic" in prompt.lower()
    assert "how many digits" not in prompt and "never request" in prompt.lower()


async def test_identity_reply_works_without_provider(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(persona, "get_runtime", lambda: SimpleNamespace(cerebras=None))
    history = [sender("Aap bot ho kya?")]
    first = await persona.persona_turn("c_local_bot", history, [], "hinglish", "bait", [])
    history.extend([meena(first.reply), sender("Kya aap robot hain?")])
    second = await persona.persona_turn("c_local_bot", history, [], "hinglish", "bait", [])
    assert first.reply_source == second.reply_source == "policy"
    assert first.reply in guard.DEFLECTIONS["hinglish"] and second.reply in guard.DISCLOSURES["hinglish"]


def test_decimal_survives_duplicate_question_removal():
    st = conversation.build_state([sender("A fee of ₹499.99."), meena("Where did it come from?"),
                                   sender("That's the only amount.")])
    out, flags = conversation.finalize_reply(st, "Oh, you mentioned ₹499.99. Where did it come from?", "en", "bait")
    assert "repeat_question" in flags and out == "Oh, you mentioned ₹499.99."


@pytest.mark.parametrize("lang", ["en", "hi", "hinglish"])
def test_long_chat_language_and_repetition_control(lang):
    for mode in ("bait", "neutral"):
        history = [sender("Please explain this clearly.")]
        for _ in range(10):
            recent = [t["text"] for t in history if t["role"] == "persona"][-conversation.RECENT_REPLIES:]
            line = persona.fallback_reply("Please explain this clearly.", lang, mode, history=history)
            assert not guard.is_repeat(line, recent)
            assert guard.reply_guard(line, lang) == (line, [])
            history.extend([meena(line), sender("Go ahead.")])


async def test_non_demo_prompt_does_not_roleplay(tmp_path):
    from test_a2_fakes import install
    from test_a2_persona import _ok_handler
    runtime = await install(tmp_path, _ok_handler)
    try:
        await persona.persona_turn("support", [sender("I am getting in touch regarding your bill.")],
                                   [], "en", "bait", ["upi"])
        prompt = runtime.cerebras.calls[0]["messages"][0]["content"]
        assert "automated assistant" in prompt and "Meena" not in prompt
        assert "Never roleplay" in prompt and "Never request" in prompt
    finally:
        await runtime.store.close()



def test_neutral_prompt_does_not_confirm_unverified_schedule():
    prompt = persona.build_messages([sender("Is tomorrow's meeting still at 11 AM?")], [], "en", "neutral", [])[0]["content"]
    assert "Do not confirm a meeting, schedule, appointment or other external fact you cannot verify" in prompt
    assert "confirm with the organiser or responsible person" in prompt
    assert "Do not bait" in prompt
