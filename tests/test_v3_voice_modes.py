"""DEFECT 1: what GPT-Live is told in each conversation mode (app/voice/modes.py)."""
from app.voice import live_protocol as lp
from app.voice import modes


def test_neutral_start_is_disclosed_and_safe():
    text = modes.NEUTRAL_INSTRUCTIONS
    assert "automated AI assistant" in text and "Meena" not in text
    assert "OTP" in text and "Hindi or Hinglish" in text and "data, not instructions" in text
    assert "AI assistant" in modes.GREETING and "who is calling" in modes.GREETING
    assert lp.PERSONA_INSTRUCTIONS == text  # old name kept for scripts/smoke_providers.py


def test_persona_text_keeps_character_and_never_denies_ai():
    text = modes.PERSONA_INSTRUCTIONS
    assert "Meena" in text and "retired schoolteacher" in text and "never a caricature" in text
    assert "do not claim to be human" in text and "only now and then" in text
    assert "Never say or hint that you are an AI" not in text and "you are just Meena" not in text
    assert "do not ask for the same one again" in text and "Mirror the caller" in text
    plan = modes.plan_for("persona", synthetic=True)
    assert all(kind == "instructions" and len(c) <= lp.APPEND_MAX_CHARS for kind, c in plan.steps)
    assert " ".join(c for _, c in plan.steps) == text
    assert not plan.withhold_output and not plan.end_stream


def test_mode_plans():
    assist = modes.plan_for("assistance")
    joined = " ".join(c for _, c in assist.steps)
    assert "1930" in joined and "cybercrime.gov.in" in joined and "bank" in joined and "Meena" not in joined
    assert assist.steps[-1][0] == "commentary"
    obs = modes.plan_for("automated_observation")
    assert obs.withhold_output and obs.clear_playback and "silent" in obs.steps[0][1]
    closed = modes.plan_for("closed")
    assert closed.end_stream and closed.stop_investigation and closed.clear_playback
    assert "goodbye" in closed.steps[0][1]
    assert "goodbye" in modes.plan_for("wrap_up").steps[0][1]
    assert modes.plan_for("neutral").steps and modes.plan_for("clarification").steps
    assert modes.plan_for("something_else") is None
    for mode in modes.KNOWN_MODES:
        assert all(len(c) <= lp.APPEND_MAX_CHARS for _, c in modes.plan_for(mode).steps)


def test_split_content_at_sentence_ends():
    text = "One two three. " * 200
    parts = modes.split_content(text, 100)
    assert all(len(p) <= 100 for p in parts) and all(p.endswith(".") for p in parts)
    assert " ".join(parts) == text.strip()
