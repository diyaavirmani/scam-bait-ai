"""Mixed-language withdrawal must apply to contact or the investigation itself."""
import pytest

import app.orchestrator as orch
from app.orchestrator.completion import termination
from test_v3_orch_support import drain, new_case, v3  # noqa: F401


@pytest.mark.parametrize("message", [
    "कृपया अब रुक जाइए।",
    "बस कीजिए, अलविदा।",
    "ठीक है, हमसे सम्पर्क समाप्त कर दीजिए।",
    "हमें फिर मत बुलाइए।",
    "Mujhe phir mat bulaana",
    "Please humse contact band kar dijiye.",
    "Kripya mujhse ab sampark na karein.",
    "Humse kabhi mat baat karna.",
    "Chaliye, yahin pe rok dijiye.",
    "Stop kijiye abhi please",
    "Can you close this chat अभी?",
])
def test_direct_cessation(message):
    assert termination(message) == "sender_stop"


@pytest.mark.parametrize("message", [
    "रुक जाओ, क्या यह सच है?",
    "बस करें, लेकिन पहले रकम की जाँच करें।",
    "रुक जाइए दो मिनट।",
    "अब मत रुक जाओ।",
    "Stop karo, can I explain the other charge?",
    "Unhone kaha, humse sampark mat karo.",
    "उन्होंने लिखा, हमसे सम्पर्क बंद करें।",
    "The message reads 'please stop karo abhi'.",
    "Mujhe meeting mein phir mat bulana.",
    "Unhe dobara mat bulana.",
    "Yahin par payment rok do.",
    "Please close this account abhi.",
])
def test_pause_quote_or_unrelated_action(message):
    assert not termination(message)


async def test_no_dispatch_after_mixed_script_withdrawal(v3):
    rt, scripted = v3
    case_id = await new_case(rt, "telegram")
    result = await orch.handle_message(case_id, "telegram", "मुझसे दोबारा मत contact करना।")
    await drain()
    assert result.closed and not result.text
    assert (await rt.store.get_case(case_id))["completion_reason"] == "sender_stop"
    assert (await orch.handle_message(case_id, "telegram", "Ji")).closed
    assert not any(scripted.calls[step] for step in ("persona", "detect", "recheck"))
    assert len(scripted.reports) == 1
