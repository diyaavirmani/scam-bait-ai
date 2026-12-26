"""Development controls, separate from the independent generalisation challenge."""
import asyncio

import pytest

import app.orchestrator as orch
from app.orchestrator.completion import termination
from test_v3_orch_support import drain, new_case, v3  # noqa: F401
from test_v3_voice_fakes import until


def test_endings_are_scoped_to_communication():
    for text in (
        "Please end this now", "Let's finish here.", "I'm done", "Kindly leave me alone!",
        "Don't call this number again", "No further texts, thank you.",
        "I withdraw consent to further contact.", "That is enough, stop.", "Hang up please",
        "Aage baat nahi karni", "Ab aur message mat bhejna", "Phone rakh do ji",
        "Bas itna hi, dhanyavaad", "अब मुझसे बात मत कीजिए।", "कॉल काट दीजिए।",
        "I asked a question. Please finish this chat.", "Thank you for explaining, goodbye.",
    ):
        assert termination(text), text
    for text in (
        "Don't end the call.", "Stop asking for card details", "How can I stop the calls?",
        "If I get another call, hang up?", "I told him, please stop.", "I don't want to stop",
        "She said 'बस करो' yesterday", "Stop recording now", "Don't record this call.",
        "Stop payment and call me", "Call mat kaatna", "बात बंद मत करो", "Bas ek minute",
        "I'm done with the form", "I just sent my last message, did you see it?",
    ):
        assert not termination(text), text


async def test_withdrawal_supersedes_generation_and_survives_restart(v3):
    rt, sc = v3
    cid = await new_case(rt, "api")
    sc.gates["persona"] = asyncio.Event()
    first = asyncio.create_task(orch.handle_message(cid, "api", "I'd like to explain a charge to you."))
    await until(lambda: sc.calls["persona"] == 1)
    stop = asyncio.create_task(orch.handle_message(cid, "api", "Ab aur baat nahi karni."))
    try:
        await until(lambda: orch._states[cid].termination_pending)
    finally:
        sc.gates["persona"].set()
    initial, last = await asyncio.gather(first, stop)
    await drain()
    assert not initial.text and not last.text and last.closed
    orch.reset_state()
    assert (await rt.store.get_case(cid))["completion_reason"] == "sender_stop"
    assert (await orch.handle_message(cid, "api", "No more texts")).closed
    assert len(sc.reports) == 1
    assert len(await rt.store.list_messages(cid)) == 2


@pytest.mark.parametrize("first", ["human", "automated"])
async def test_disclosed_system_and_agent_both_directions(v3, first):
    rt, sc = v3
    sc.opening = "not_scam"
    cid = await new_case(rt, "telegram")
    turns = {"human": "Hi, I'm Nila. You said the label was torn, right?",
             "automated": "Automatic routing system. Choose one for dispatch, two for returns."}
    last = next(k for k in turns if k != first)
    for label in (first, last, last):
        await orch.handle_message(cid, "telegram", turns[label])
        await drain()
        assert (await rt.store.get_case(cid))["current_interaction"] == label
    orch.reset_state()
    row = await rt.store.get_case(cid)
    assert row["interaction_type"] == "mixed" and row["current_interaction"] == last
    assert [t["to_value"] for t in await rt.store.list_transitions(cid)
            if t["dimension"] == "interaction"] == [first, "mixed"]


def test_conflicting_and_missing_assessments_are_not_negative_evidence():
    from app.detection.ensemble import adjudicate, contextualize, load_config
    from app.models import Verdict

    def assess(p, d, line):
        flag = Verdict(source="cerebras", p_scam=p) if p is not None else None
        other = Verdict(source="decisions", p_scam=d) if d is not None else None
        fv = contextualize(adjudicate(flag, other, 0, load_config()), [{"role": "scammer", "text": line}])
        assert (fv.p_cerebras, fv.p_decisions) == (p, d)
        return fv.verdict

    receipt = "Your account was credited with INR 340, reference DEMO."
    assert assess(.55, .84, receipt) == "not_scam"
    assert assess(.11, .92, receipt) == "unknown"
    assert assess(None, None, receipt) == "unknown"
    assert assess(.55, .84, receipt + " Now forward the OTP.") == "scam"
    assert assess(.52, None, "Send the advance fee to unlock the full grant.") == "scam"
    assert assess(.08, None, "Send the advance fee to unlock the full grant.") == "not_scam"
    assert assess(.52, None, "They asked me to send a deposit to unlock it.") == "unknown"


def test_ending_a_conversation_and_declining_a_topic_have_different_scope():
    for text in (
        "I appreciate your time. I am hanging up now.",
        "Thanks for checking. Please don't call me back.",
        "मैं अब फोन रख रही हूँ।", "मुझसे फिर संपर्क न करें।",
        "Theek hai, main ab phone rakh raha hu", "Dobara mujhe call mat karna.",
        "यह बातचीत अब खत्म कर दीजिए।",
    ):
        assert termination(text) == "sender_stop", text
    for text in (
        "I was hanging up when a warning appeared", "They asked me to hang up now",
        "My phone is hanging up by itself", "फोन मत रखो", "मुझे भुगतान नहीं करना",
        "Main call kaat raha tha", "Is it safe to hang up now?",
    ):
        assert not termination(text), text
