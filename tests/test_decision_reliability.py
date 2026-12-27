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
