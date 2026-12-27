"""Decision boundaries, including the point at which provider work can still be cancelled."""
import asyncio

import pytest

import app.orchestrator as orch
from app.detection import automation, ensemble
from app.domain import TurnObservation
from app.models import FinalVerdict
from app.orchestrator.intent import Intent, interpret
from test_v3_orch_support import new_case, v3  # noqa: F401
from test_v3_voice_fakes import until


@pytest.mark.parametrize("line,status", [
    ("My mother made the payment.", "reported_paid"),
    ("I thought this was safe and transferred the amount.", "reported_paid"),
    ("Maine galti se payment kar di.", "reported_paid"),
    ("Mere account se paise kat gaye.", "reported_paid"),
    ("मैंने पैसे भेज दिए थे।", "reported_paid"),
    ("I already sent them my password.", "possible_harm"),
    ("I already sent them the 4 digit PIN.", "possible_harm"),
    ("I cannot access my account anymore.", "possible_harm"),
])
def test_recovery_and_payment_have_different_evidence(line, status):
    signal = interpret(line)
    assert signal.intent == Intent.RECOVERY
    assert signal.transaction == status


@pytest.mark.parametrize("line", [
    "I sent them the documents.",
    "My account has not been hacked.",
    "I got a message saying my account was hacked.",
    "She wrote: 'I already paid the fee'.",
    "If I had paid the fee would I get it back?",
    "Papa ne paise nahi bheje.",
    "No, sorry, it failed.",
])
def test_disclosure_does_not_manufacture_payment(line):
    assert interpret(line, "The merchant requested a transfer.").transaction not in {"reported_paid", "possible_harm"}


def test_first_turn_payment_denial_is_not_an_instruction():
    signal = interpret("No, I didn't send any money.")
    assert signal.intent == Intent.UNKNOWN
    assert signal.transaction == "denied"


def test_reported_institutional_instruction():
    signal = interpret("The bank asked me to verify the amount.")
    assert signal.intent == Intent.REPORT and signal.kind == "help"


def test_sender_only_and_conditional_fraud_resolution():
    weak = FinalVerdict(verdict="unknown", stage="final", p_cerebras=.48, p_decisions=.55,
                        reason_code="insufficient_context")
    line = {"role": "scammer", "text": "Send the job fee to this wallet."}
    lead = {"role": "scammer", "text": "You are guaranteed an offer letter."}
    assert ensemble.contextualize(weak, [lead, line]).reason_code == "sensitive_demand"
    assert ensemble.contextualize(weak, [{**lead, "role": "persona"}, line]) == weak
    assert ensemble.contextualize(weak, [lead, {**line, "text": 'The caller said "' + line["text"] + '"'}]) == weak
    for verdict in (weak.model_copy(update={"reason_code": "detector_unavailable"}),
                    weak.model_copy(update={"p_cerebras": .01, "p_decisions": .96}),
                    weak.model_copy(update={"verdict": "not_scam"})):
        assert ensemble.contextualize(verdict, [lead, line]) == verdict


def test_protective_notice_and_separate_request():
    notice = "Never share any password."
    assert interpret(notice).intent == Intent.ORDINARY
    assert interpret(notice + " Instead, send your PIN immediately.").intent == Intent.ATTEMPT


def test_handoff_is_a_current_speaker_observation():
    def observe(*lines):
        return automation.assess([TurnObservation(role="caller", text=t) for t in lines])
    first = "Hello, I am Naina from the front desk. I'll transfer you to a recording."
    second = "This is an automated appointment service. Choose option 1."
    assert observe(first).current_interaction_type == "human"
    assert observe(first, second).current_interaction_type == "automated"
    assert observe(second, first).current_interaction_type == "human"
    assert observe(first, 'The bot said "This is a recorded message"').interaction_type != "mixed"


async def test_ambiguous_assessment_does_not_launch_bait_or_repeat_clarification(v3, monkeypatch):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:unsure")

    async def ambiguous(window, case_id, on_fast):
        await on_fast(FinalVerdict(stage="fast", verdict="scam", p_cerebras=.52))
        await asyncio.sleep(0)
        return FinalVerdict(stage="final", verdict="unknown", reason_code="insufficient_context",
                            p_cerebras=.52, p_decisions=.56)

    monkeypatch.setattr(ensemble, "detect_opening", ambiguous)
    first = await orch.handle_message(cid, "api", "Something about a payment.")
    assert first.mode == "clarification" and first.text.endswith("?")
    assert sc.calls["persona"] == 0
    second = await orch.handle_message(cid, "api", "Just a payment.")
    assert second.mode == "neutral" and "?" not in second.text


async def test_late_help_cancels_a_request_already_in_flight(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:change")
    gate = sc.gates["persona"] = asyncio.Event()
    first = asyncio.create_task(orch.handle_message(cid, "api", "Hello."))
    try:
        await until(lambda: sc.calls["persona"] == 1)
        result = await asyncio.wait_for(orch.handle_message(cid, "api", "Actually, I'm reporting a scam."), 3)
        assert result.mode == "guidance"
        assert (await first).coalesced
        assert not gate.is_set()
        assert (await orch.handle_message(cid, "api", "Okay.")).mode == "guidance"
        assert sc.calls["persona"] == 1
    finally:
        gate.set()
        await first


@pytest.mark.parametrize("text,expected", [
    ("Would insurance agents ever demand an activation charge over chat?", Intent.VERIFY),
    ("An officer threatened to publish our details unless we paid.", Intent.REPORT),
    ("Where should I go about an unexpected account charge?", Intent.HELP),
    ("Dadi ko pension ka sandesh mila.", Intent.REPORT),
    ("Here is their message, please send your security code.", Intent.REPORT),
    ("Private wallet pe charges maang rahe hain, koi salah?", Intent.HELP),
    ("दादा को अदालत का पत्र मिला।", Intent.REPORT),
    ("इस वेबसाइट पर भरोसा करें क्या?", Intent.VERIFY),
])
def test_nonimperative_requests_require_a_protective_response(text, expected):
    signal = interpret(text)
    assert signal.intent == expected and signal.kind == "help"


@pytest.mark.parametrize("context,text,status", [
    ("My cousin received a job offer.", "He wired ₹875 and the company vanished.", "reported_paid"),
    ("Courier ka phone aaya.", "90 rupaye de diye, ab koi nahi milta", "reported_paid"),
    ("उसे वजीफे का पत्र मिला।", "उसने 950 रुपये जमा कर दिए, फिर वे गायब हो गए।", "reported_paid"),
    ("The link opened my email app.", "Someone took over my mailbox.", "possible_harm"),
    ("Login ki dikkat hai.", "Khate par ab kisi aur ka kabza hai.", "possible_harm"),
])
def test_short_consequence_reports_keep_the_sender_and_event_distinct(context, text, status):
    signal = interpret(text, context)
    assert signal.intent == Intent.RECOVERY and signal.transaction == status


@pytest.mark.parametrize("text", [
    "I nearly wired ₹45 to the fake support service.",
    "The caller claimed my sister transferred ₹650.",
    "No payment was made. That ₹300 request was fake.",
    "The group lost 450 points and disappeared from the standings.",
    "I wouldn't have sent anything to a fake shop.",
    "Agar 80 de diye toh kya hoga?",
])
def test_financial_reference_without_support_cannot_establish_payment(text):
    assert interpret(text, "We received a threatening message.").transaction != "reported_paid"


@pytest.mark.parametrize("text", [
    "Our staff will guide you on the screen.",
    "Hamari team aapko guide karegi.",
    "I saw your advert for a bicycle. Is it still for sale?",
    "Your transaction alert has arrived.",
    "Mobile repair charges below, pay here.",
])
def test_offers_and_announcements_are_not_reports(text):
    assert not interpret(text).kind


async def test_third_party_recipient_cancels_bait_before_an_amount_is_disclosed(v3):
    rt, sc = v3
    sc.opening = "scam"
    cid = await new_case(rt, "api", "api:relative")
    for text in ("Dad got a letter from a collection agency.", "He paid ₹990 and they disappeared.", "Okay"):
        reply = await orch.handle_message(cid, "api", text)
        assert reply.mode == "guidance"
    assert sc.calls["persona"] == 0
    assert (await rt.store.get_case(cid))["assistance_kind"] == "reported_loss"


async def test_ordinary_followup_needs_a_final_voice_assessment(v3, monkeypatch):
    from test_v3_orch_support import caller

    rt, sc = v3
    cid = await new_case(rt)
    sc.batch, sc.decision = "raise", "unknown"
    await caller(cid, "A minute, I have a note.")
    assert orch._states[cid].snap.fraud == "needs_review"
    assert sc.calls["call_batch"] == 1

    async def routine(*args, **kwargs):
        return FinalVerdict(stage="fast", verdict="not_scam", reason_code="ordinary_context")

    monkeypatch.setattr(ensemble, "recheck", routine)
    await caller(cid, "The library reading is next Thursday.")
    assert sc.calls["call_batch"] == 2
    assert orch._states[cid].snap.fraud == "needs_review"
    await caller(cid, "The library has reserved the hall.")
    assert sc.calls["call_batch"] == 2


@pytest.mark.parametrize("text,expected", [
    ("She says to share my one-time code for the refund. Is this correct?", Intent.VERIFY),
    ("They say we must upload our bank password.", Intent.REPORT),
    ("They say the refund is ready. Read me your PIN.", Intent.ATTEMPT),
])
def test_present_tense_relay_is_distinct_from_a_separate_demand(text, expected):
    assert interpret(text).intent == expected


async def test_relayed_secret_request_takes_guidance_before_dispatch(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:attribution")
    await orch.handle_message(cid, "api", "I have a question about a credit.")
    attempts = sc.calls["persona"]
    turn = await orch.handle_message(cid, "api", "They say to type my password to claim it. Is that right?")
    assert turn.mode == "guidance"
    assert sc.calls["persona"] == attempts
