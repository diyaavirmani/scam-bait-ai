"""Committed participant purpose remains separate from fraud and speaker type."""
import pytest

from app import orchestrator as orch
from app.orchestrator.intent import Intent, interpret, project
from app.web.api import case_detail
from test_v3_orch_support import caller, drain, new_case, v3  # noqa: F401


@pytest.mark.parametrize("message,expected", [
    ("Your account will be suspended unless you update your KYC.", Intent.ATTEMPT),
    ("I received a message saying my account will be suspended unless I update my KYC.", Intent.REPORT),
    ("My mother received this message.", Intent.REPORT),
    ("My father has already transferred money.", Intent.RECOVERY),
    ("They asked me to transfer money yesterday.", Intent.REPORT),
    ("I already sent them money yesterday.", Intent.RECOVERY),
    ("They are asking me to send more money now. What should I do?", Intent.HELP),
    ("Forwarded message: Your account has been blocked.", Intent.REPORT),
    ("He told me 'send the payment immediately'.", Intent.REPORT),
    ("Meri mummy ko kisi bank se call aaya tha", Intent.REPORT),
    ("Mere papa ke account se paise kat gaye", Intent.RECOVERY),
    ("Kisi ne mujhe bank se call kiya tha", Intent.REPORT),
    ("Ye genuine hai kya", Intent.VERIFY),
    ("Maine paise bhej diye ab kya karu?", Intent.RECOVERY),
    ("मुझे किसी ने बैंक से फोन किया था।", Intent.REPORT),
    ("क्या यह मैसेज असली है?", Intent.VERIFY),
    ("मेरे पैसे कट गए हैं।", Intent.RECOVERY),
    ("Bhai mujhe samajh nahi aa raha", Intent.HELP),
    ("Mujhe laga genuine hai but now I am confused.", Intent.HELP),
    ("No action required. This is a payment reminder.", Intent.ORDINARY),
    ("Use our discount coupon. Unsubscribe anytime.", Intent.ADVERT),
    ("Hello", Intent.UNKNOWN),
])
def test_participant_role(message, expected):
    assert interpret(message).intent == expected


async def test_progression_and_explicit_correction(v3):
    rt, sc = v3
    cid = await new_case(rt, "api")
    for line, expected in [
        ("Hello", Intent.UNKNOWN), ("I need to ask something.", Intent.HELP),
        ("I got a call from someone claiming to be from my bank", Intent.REPORT),
        ("Is this genuine?", Intent.VERIFY), ("What should I do?", Intent.HELP),
        ("I already transferred it.", Intent.RECOVERY), ("Ji", Intent.RECOVERY),
        ("No, the transaction failed.", Intent.REPORT),
    ]:
        reply = await orch.handle_message(cid, "api", line)
        await drain()
        detail = await case_detail(cid)
        observation = detail["participant"]
        assert observation["intent"] == expected
        assert observation["message_id"] in [m["id"] for m in detail["messages"] if m["role"] == "scammer"]
        if expected != Intent.UNKNOWN:
            assert reply.mode == "guidance"
    assert observation["transaction"] == "failed" and detail["case"]["assistance_kind"] == "help"
    assert len(observation["history"]) == 7
    assert not project(detail["case"], [], await rt.store.events_for_case(cid, 100))
    orch.reset_state()
    assert (await case_detail(cid))["participant"] == observation


async def test_correction_beats_prior_suspicion_and_ignores_late_voice(v3):
    rt, sc = v3
    sc.opening = "scam"
    cid = await new_case(rt)
    await orch.handle_call_transcript(cid, "caller", "I lost money", False)
    assert not (await case_detail(cid))["participant"]
    await caller(cid, "Pay ₹600 now", "Actually, I was quoting the message.", "Haan", "Stop")
    before = await case_detail(cid)
    assert before["participant"]["intent"] == Intent.REPORT
    assert before["case"]["victim_report"] and before["case"]["status"] == "closed"
    await caller(cid, "I paid yesterday")
    assert (await case_detail(cid))["participant"] == before["participant"]


@pytest.mark.parametrize("correction", [
    "I didn't send any money", "I haven't paid", "Nahi maine payment nahi ki", "Maine payment nahi kari abhi",
])
def test_negation(correction):
    assert interpret(correction, "I sent the fee").transaction == "denied"
