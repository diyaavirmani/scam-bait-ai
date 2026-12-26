"""P0-4 to P0-9: observable behaviour of chat and call sessions on the real Store with faked models. Each test
also checks that the database, the case.state events, the API JSON and the export eligibility agree."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone

import pytest

import app.orchestrator as orch
from app.detection import automation
from app.domain import InteractionAssessment
from app.guidance import GUIDANCE
from app.orchestrator import state as orch_state
from test_v3_orch_support import (LEGIT_LINE, SCAM_LINE, Listener, assert_agree, caller, drain, fraud_path,  # noqa: F401
                                  mode_path, new_case, state_events, v3)

LOSS_LINES = ["I lost money to a scam. Can you help me?", "Mere paise kat gaye hain.",
              "Maine galti se paise transfer kar diye."]


# ---------- fraud assessment paths ----------
async def test_unknown_to_legitimate_chat(v3):
    rt, sc = v3
    sc.opening = "not_scam"
    cid = await new_case(rt, "api", "api:f1")
    r = await orch.handle_message(cid, "api", "Hi, kal meeting 4 baje hai na? Please confirm the room.")
    assert r.verdict == "not_scam" and r.mode == "neutral"
    assert await fraud_path(rt, cid) == [("unknown", "legitimate")]
    case = await assert_agree(rt, cid)
    assert case["status"] == "watching" and case["conversation_mode"] == "neutral"


async def test_unknown_to_suspected_chat_engages_only_after_the_final(v3):
    rt, sc = v3
    sc.gates["detect"] = asyncio.Event()  # the final verdict waits; the fast stage already said scam
    cid = await new_case(rt, "api", "api:f2")
    turn = asyncio.create_task(orch.handle_message(cid, "api", "Your KYC expired, update now via this link."))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if sc.calls["persona"]:
            break
    assert sc.calls["persona"] == 1  # the head start is running
    assert (await rt.store.get_case(cid))["conversation_mode"] == "neutral"  # but nothing is committed yet
    sc.gates["detect"].set()
    r = await turn
    assert r.mode == "bait" and r.verdict == "scam" and sc.calls["persona"] == 1
    assert await mode_path(rt, cid) == ["persona"]
    case = await assert_agree(rt, cid)
    assert case["status"] == "engaged"


async def test_suspected_to_legitimate_by_a_final_overturn_on_a_call(v3):
    rt, sc = v3
    listener = Listener(rt.store, cid := await new_case(rt, "call", "call:f3"))
    orch.register_call_listener(cid, listener)
    sc.decision, sc.batch = "scam", False
    sc.gates["call_batch"] = asyncio.Event()
    await orch.handle_call_transcript(cid, "caller", LEGIT_LINE, True)
    for _ in range(50):
        await asyncio.sleep(0.01)
        if orch._states[cid].snap.fraud == "suspected":
            break
    sc.gates["call_batch"].set()
    await drain()
    assert await fraud_path(rt, cid) == [("unknown", "suspected"), ("suspected", "legitimate")]
    assert listener.modes == ["persona", "neutral"]  # engagement allowed, then withdrawn
    await assert_agree(rt, cid)
    orch.unregister_call_listener(cid, listener)


async def test_suspected_to_needs_review_on_conflicting_final_verdicts(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:f4")
    await orch.handle_message(cid, "api", "Sir I am from SEBI desk, you won a trading bonus, pay the fee.")
    sc.decision = "not_scam"
    orch._schedule_recheck(orch._states[cid])
    await drain()
    assert await fraud_path(rt, cid) == [("unknown", "suspected"), ("suspected", "needs_review")]
    assert await mode_path(rt, cid) == ["persona", "neutral"]
    r = await orch.handle_message(cid, "api", "Did you pay the fee?")
    assert r.mode == "neutral" and r.verdict == "unknown"
    case = await assert_agree(rt, cid)
    assert case["verdict"] == "unknown" and case["status"] == "watching"
    sc.decision = "scam"  # no flip-flop: only a person settles conflicting final verdicts
    orch._schedule_recheck(orch._states[cid])
    await drain()
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "needs_review"


async def test_call_starts_neutral_and_legitimate_stays_neutral(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:f5")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    assert orch.current_mode(cid) == "neutral"
    sc.decision, sc.batch = "not_scam", False
    nudges = await caller(cid, LEGIT_LINE, "Please keep the empty cylinder near the door.")
    assert nudges == [None, None] and listener.modes == []
    await orch.end_call(cid)
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"], case["transport_status"]) == (
        "legitimate", "closed", "ended")
    assert listener.modes == ["closed"]
    orch.unregister_call_listener(cid, listener)


# ---------- outages and timeouts ----------
async def test_detector_timeout_is_needs_review_and_restricted(v3, monkeypatch):
    rt, sc = v3
    monkeypatch.setattr(orch, "DETECT_TIMEOUT_S", 0.05)
    sc.opening = "hang"
    cid = await new_case(rt, "api", "api:t1")
    r = await orch.handle_message(cid, "api", "Your parcel is held at customs, pay the duty now.")
    assert r.mode == "neutral" and r.verdict == "unknown"
    rows = [t for t in await rt.store.list_transitions(cid) if t["dimension"] == "fraud"]
    assert [(t["to_value"], t["reason_code"]) for t in rows] == [("needs_review", "detector_timeout")]
    await assert_agree(rt, cid)
    sc.opening = "scam"  # the detector answers again: the next message is judged
    r2 = await orch.handle_message(cid, "api", "Pay the customs duty to this UPI now.")
    assert r2.mode == "bait" and r2.verdict == "scam"


async def test_provider_outage_on_a_call_never_authorises_the_persona(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:t2")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    sc.decision, sc.batch = "raise", "raise"
    await caller(cid, SCAM_LINE, "Transfer the money to the RBI safe account now.")
    await orch.end_call(cid)
    await drain()
    case = await assert_agree(rt, cid)
    assert case["fraud_assessment"] == "needs_review" and case["verdict"] == "unknown"
    assert "persona" not in listener.modes and "persona" not in await mode_path(rt, cid)
    orch.unregister_call_listener(cid, listener)


# ---------- automated interactions ----------
def _scripted_assess(final_overall: str):
    """Lines with "press 1" are automated; others human. After a human line the overall label is final_overall."""
    def assess(observations, previous=None):
        kinds = ["automated" if "press 1" in o.text.lower() else "human" for o in observations]
        mixed = len(set(kinds)) > 1
        return InteractionAssessment(
            interaction_type=(final_overall if mixed else kinds[0]), initial_interaction_type=kinds[0],
            current_interaction_type=kinds[-1], automation_kind="ivr" if "automated" in kinds else "none",
            commercial_intent="transactional", transition_detected=mixed, confidence=0.8, classification_version=1)
    return assess


@pytest.mark.parametrize("overall", ["mixed", "human"])
async def test_automated_then_a_person_re_evaluates_engagement(v3, monkeypatch, overall):
    rt, sc = v3
    monkeypatch.setattr(automation, "assess", _scripted_assess(overall))
    cid = await new_case(rt, "call", f"call:a-{overall}")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    sc.decision, sc.batch = "scam", True
    await caller(cid, "Your account will be blocked today, press 1 to speak to an officer.")
    st = orch._states[cid]
    assert st.snap.fraud == "suspected" and st.snap.mode == "automated_observation"  # never persona to a recording
    assert st.snap.interaction == "automated"
    await caller(cid, "Hello madam, officer here, tell me your account number to stop the block.")
    assert listener.modes == ["automated_observation", "persona"]
    assert await mode_path(rt, cid) == ["automated_observation", "neutral", "persona"]
    inter = [(t["from_value"], t["to_value"]) for t in await rt.store.list_transitions(cid)
             if t["dimension"] == "interaction"]
    assert inter == [("unknown", "automated"), ("automated", overall)]
    assert all(t["source"] != "classifier" for t in await rt.store.list_transitions(cid) if t["dimension"] == "fraud")
    classified = [e for e in await rt.store.events_for_case(cid) if e.type == "interaction.classified"]
    assert [e.data["current_interaction_type"] for e in classified] == ["automated", "human"]
    case = await assert_agree(rt, cid)
    assert case["commercial_intent"] == "transactional" and case["automation_kind"] == "ivr"
    orch.unregister_call_listener(cid, listener)


async def test_automated_legitimate_notification_gets_no_persona_and_a_fixed_report(v3, monkeypatch):
    rt, sc = v3
    import app.report as report
    from test_v3_orch_support import Scripted  # noqa: F401
    monkeypatch.setattr(automation, "assess", _scripted_assess("mixed"))
    cid = await new_case(rt, "call", "call:a-legit")
    sc.decision, sc.batch = "not_scam", False
    await caller(cid, "This is your bank. Your card bill is due on the fifth. Press 1 to repeat this message.")
    await orch.end_call(cid)
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["interaction_type"], case["fraud_assessment"]) == ("automated", "legitimate")
    assert "persona" not in await mode_path(rt, cid)
    rep = report.deterministic_report(case, await rt.store.list_messages(cid))
    assert rep is not None and rep["suspect_identifiers"] == []


# ---------- assistance (victims) ----------
@pytest.mark.parametrize("line", LOSS_LINES)
async def test_assistance_on_a_call_without_a_fraud_suspicion(v3, line):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:as")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    sc.decision, sc.batch = "not_scam", False
    await caller(cid, LEGIT_LINE)
    assert listener.modes == []
    used = dict(sc.calls)
    nudge = (await caller(cid, line))[0]
    assert nudge is None  # the listener got it; no second instruction
    assert listener.modes == ["assistance"] and listener.seen[-1][1] == "victim_report"
    more = await caller(cid, "They said the money will come back if I pay the fee to UPI help.desk@okaxis.")
    assert more == [None]
    assert sc.calls["recheck"] == used["recheck"] and sc.calls["call_batch"] == used["call_batch"]
    # no suspect records from the person reporting a loss
    assert "help.desk@okaxis" not in {i["value"] for i in await rt.store.list_intel(cid)}
    case = await assert_agree(rt, cid)
    assert (case["victim_report"], case["conversation_mode"]) == (1, "assistance")
    orch.unregister_call_listener(cid, listener)


@pytest.mark.parametrize("line", LOSS_LINES)
async def test_loss_claim_during_an_active_persona_call_is_disputed(v3, line):
    """A caller already suspected of fraud cannot switch fraud handling off by claiming a loss: the claim gets the
    vetted guidance as a safe reply, the persona pauses (needs_review) and the investigation goes on."""
    rt, sc = v3
    cid = await new_case(rt, "call", "call:as")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    sc.decision = "scam"
    await caller(cid, SCAM_LINE)
    assert listener.modes == ["persona"]
    sc.batch = "raise"  # no final verdict yet: the dispute stays open for this test
    used = dict(sc.calls)
    nudge = (await caller(cid, line))[0]
    assert nudge and (GUIDANCE["en"] in nudge or GUIDANCE["hinglish"] in nudge)  # the safe reply
    assert listener.modes == ["persona", "neutral"] and listener.seen[-1][1] == "loss_claim_disputed"
    await caller(cid, "They said the money will come back if I pay the fee to UPI help.desk@okaxis.")
    assert sc.calls["recheck"] > used["recheck"]  # detection keeps running
    assert [i["value"] for i in await rt.store.list_intel(cid)] == ["help.desk@okaxis"]  # and extraction
    case = await assert_agree(rt, cid)
    assert (case["victim_report"], case["conversation_mode"], case["fraud_assessment"]) == (
        0, "neutral", "needs_review")
    assert ("suspected", "needs_review") in await fraud_path(rt, cid)
    orch.unregister_call_listener(cid, listener)


async def test_disputed_recovery_followup_keeps_review_until_an_explicit_correction(v3):
    rt, sc = v3
    sc.opening = "scam"
    cid = await new_case(rt, "api", "api:dispute")
    await orch.handle_message(cid, "api", SCAM_LINE)
    await orch.handle_message(cid, "api", LOSS_LINES[0])
    reply = await orch.handle_message(cid, "api", "How can I get my money back?")
    assert reply.mode == "guidance"
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"], case["victim_report"]) == (
        "needs_review", "neutral", 0)
    reply = await orch.handle_message(cid, "api", "Actually, I was quoting the message. I haven't paid.")
    assert reply.mode == "guidance"
    assert (await assert_agree(rt, cid))["conversation_mode"] == "assistance"


async def test_assistance_on_a_call_without_a_listener_gets_the_vetted_guidance(v3):
    rt, _sc = v3
    cid = await new_case(rt, "call", "call:as2")
    nudge = (await caller(cid, "I lost money to a scam. Can you help me?"))[0]
    assert nudge and GUIDANCE["en"] in nudge and "1930" in nudge


@pytest.mark.parametrize("line", LOSS_LINES)
@pytest.mark.parametrize("first,mode,victim", [(SCAM_LINE, "neutral", 0), (LEGIT_LINE, "assistance", 1)])
async def test_chat_and_call_loss_claims_end_in_the_same_state(v3, line, first, mode, victim):
    rt, sc = v3
    sc.decision = sc.opening = "scam" if first == SCAM_LINE else "not_scam"
    sc.batch = first == SCAM_LINE
    chat = await new_case(rt, "api", "api:same")
    await orch.handle_message(chat, "api", first)
    r = await orch.handle_message(chat, "api", line)
    assert r.mode == "guidance"
    call = await new_case(rt, "call", "call:same")
    await caller(call, first, line)
    keys = ("fraud_assessment", "conversation_mode", "victim_report", "verdict", "status")
    a, b = await assert_agree(rt, chat), await assert_agree(rt, call)
    assert {k: a[k] for k in keys} == {k: b[k] for k in keys}
    assert (a["conversation_mode"], a["victim_report"]) == (mode, victim)


# ---------- reviews, termination and late work ----------
async def test_review_while_chat_detection_is_pending(v3):
    rt, sc = v3
    sc.gates["detect"] = asyncio.Event()
    cid = await new_case(rt, "api", "api:rv1")
    turn = asyncio.create_task(orch.handle_message(cid, "api", "Pay the electricity bill now or power is cut."))
    await asyncio.sleep(0.05)
    await orch.apply_review(cid, "not_scam", "real utility notice", "analyst")
    sc.gates["detect"].set()  # the scam verdict lands after the reviewer's decision
    r = await turn
    await drain()
    assert r.closed and r.mode == "wrap_up" and r.verdict == "not_scam"
    assert all(e.data.get("mode") != "bait" for e in await rt.store.events_for_case(cid) if e.type == "persona.reply")
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"], case["review_status"]) == (
        "legitimate", "closed", "not_scam")
    assert sc.reports == ["not_scam"]


async def test_review_ends_a_live_call_and_cancels_pending_work(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:rv2")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    sc.decision = "scam"
    await caller(cid, SCAM_LINE)
    sc.gates["recheck"] = asyncio.Event()  # the next per-utterance check hangs
    await orch.handle_call_transcript(cid, "caller", "Pay the fine to UPI cyber.cell@okaxis right now.", True)
    st = orch._states[cid]
    assert any(not t.done() for t in st.decision_tasks)
    await orch.apply_review(cid, "not_scam", "", "analyst")
    await asyncio.sleep(0.01)
    assert not any(not t.done() for t in st.decision_tasks)  # cancelled, not left to land
    assert listener.modes == ["persona", "closed"]
    used = dict(sc.calls)
    after = await caller(cid, "Hello? Madam? Pay the fine to UPI cyber.cell@okaxis.")
    assert after == [None] and sc.calls == used  # stored, nothing investigated
    msgs = await rt.store.list_messages(cid)
    assert msgs[-1]["text"].startswith("Hello? Madam?")
    late = [e for e in await rt.store.events_for_case(cid) if e.type == "message.received" and e.data.get("late")]
    assert late and late[-1].data["late_reason"] == "after_close"
    await orch.end_call(cid)
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["transport_status"], case["status"]) == ("legitimate", "ended", "closed")
    orch.unregister_call_listener(cid, listener)


async def test_duplicate_termination_events_are_idempotent(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:dup")
    sc.decision = "scam"
    await caller(cid, SCAM_LINE)
    await asyncio.gather(orch.end_call(cid), orch.end_call(cid), orch.end_call(cid))  # stop, close, status
    await orch.apply_review(cid, "not_scam", "", "a")
    await orch.apply_review(cid, "not_scam", "", "a")  # the same decision again
    await orch.end_call(cid)
    await drain()
    rows = await rt.store.list_transitions(cid)
    assert [r["to_value"] for r in rows if r["dimension"] == "mode"].count("closed") == 1
    assert [r["to_value"] for r in rows if r["dimension"] == "transport"] == ["live", "ended"]
    assert [r["to_value"] for r in rows if r["dimension"] == "review"] == ["rejected_by_reviewer"]
    finals = [e for e in await rt.store.events_for_case(cid) if e.type == "case.summary" and e.data.get("final")]
    assert len([e for e in finals if not e.data.get("late_verdict")]) == 1
    assert sc.reports == ["scam", "not_scam"]  # the close, then the review rewrite; never more
    await assert_agree(rt, cid)


async def test_late_verdict_and_late_line_after_hang_up(v3, monkeypatch):
    rt, sc = v3
    monkeypatch.setattr(orch, "CALL_DECISION_WAIT_S", 0.05)
    monkeypatch.setattr(orch, "LATE_REPORT_DELAY_S", 0.01)
    sc.gates["recheck"] = asyncio.Event()
    sc.batch = "raise"
    cid = await new_case(rt, "call", "call:late")
    await orch.handle_call_transcript(cid, "caller", SCAM_LINE, True)
    await orch.end_call(cid)
    assert (await rt.store.get_case(cid))["status"] == "closed"
    used = dict(sc.calls)
    await orch.handle_call_transcript(cid, "caller", "Hello? Are you still there? Pay now.", True)
    assert sc.calls == used  # the late line started no work
    sc.gates["recheck"].set()  # the verdict dispatched before the hang-up lands now
    await drain()
    await asyncio.sleep(0.05)
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["status"], case["verdict"]) == ("closed", "scam")
    assert sc.reports[0] == "unknown" and sc.reports[-1] == "scam" and len(sc.reports) <= 3
    assert (await rt.store.list_messages(cid))[-1]["text"].startswith("Hello? Are you")
    late = [e for e in await rt.store.events_for_case(cid) if e.type == "message.received" and e.data.get("late")]
    assert late and late[0].data["late_reason"] == "after_call_end"


async def test_end_call_waits_for_a_transcript_line_in_flight(v3, monkeypatch):
    rt, sc = v3
    import app.extraction as extraction
    real = extraction.extract

    def slow(text):
        time.sleep(0.2)
        return real(text)

    monkeypatch.setattr(extraction, "extract", slow)
    sc.batch = False
    sc.decision = "not_scam"
    cid = await new_case(rt, "call", "call:inflight")
    line = asyncio.create_task(orch.handle_call_transcript(cid, "caller", "My number is +91 90000 00001.", True))
    await asyncio.sleep(0.05)
    await orch.end_call(cid)  # the line is still being extracted
    await line
    await drain()
    assert ("phone", "+919000000001") in {(i["kind"], i["value"]) for i in await rt.store.list_intel(cid)}
    assert sc.calls["call_batch"] >= 1  # the final batch covered the line
    await assert_agree(rt, cid)


async def test_cancelled_persona_generation_is_never_sent(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:cp")
    await orch.handle_message(cid, "api", SCAM_LINE)
    sc.gates["persona"] = asyncio.Event()
    turn = asyncio.create_task(orch.handle_message(cid, "api", "Send the fine to UPI officer.raj@okaxis now."))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if sc.calls["persona"] == 2:
            break
    await orch.apply_review(cid, "not_scam", "", "analyst")
    sc.gates["persona"].set()
    r = await turn
    await drain()
    assert r.mode == "wrap_up" and r.closed and "who is this" not in r.text.lower()
    replies = [e.data for e in await rt.store.events_for_case(cid) if e.type == "persona.reply"]
    # No new event, even a fallback goodbye, may follow a reviewer closure.
    assert not r.text and not r.degraded and r.coalesced
    assert len(replies) == 1 and replies[0]["turn"] == 1
    await assert_agree(rt, cid)


async def test_case_closed_before_pending_extraction_finishes(v3, monkeypatch):
    rt, sc = v3
    import app.extraction as extraction
    real = extraction.extract

    def slow(text):
        time.sleep(0.2)
        return real(text)

    cid = await new_case(rt, "api", "api:ex")
    await orch.handle_message(cid, "api", SCAM_LINE)
    monkeypatch.setattr(extraction, "extract", slow)
    turn = asyncio.create_task(orch.handle_message(cid, "api", "Pay to UPI officer.raj@okaxis now."))
    await asyncio.sleep(0.05)
    await orch.apply_review(cid, "not_scam", "", "analyst")
    r = await turn
    await drain()
    assert r.closed and await rt.store.list_intel(cid) == []
    await assert_agree(rt, cid)


async def test_concurrent_review_and_classification(v3, monkeypatch):
    rt, sc = v3
    monkeypatch.setattr(automation, "assess", _scripted_assess("mixed"))
    sc.decision = "scam"
    cid = await new_case(rt, "call", "call:cc")
    await caller(cid, "Hello madam, I am the bank officer, your card is blocked.")
    await asyncio.gather(
        orch.apply_review(cid, "confirmed_scam", "", "analyst"),
        orch.handle_call_transcript(cid, "caller", "Press 1 to talk to the officer again.", True))
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["interaction_type"], case["conversation_mode"]) == (
        "confirmed", "mixed", "automated_observation")


async def test_repeated_status_callbacks_on_an_evicted_case(v3, monkeypatch):
    rt, sc = v3
    monkeypatch.setattr(orch_state, "STATE_GRACE_S", 0.0)
    cid = await new_case(rt, "call", "call:rep")
    sc.decision = "scam"
    await caller(cid, SCAM_LINE)
    await orch.end_call(cid)
    await drain()
    assert cid in orch.evict_states() and orch.current_mode(cid) == "closed"
    revision = (await rt.store.get_case(cid))["decision_revision"]
    await orch.end_call(cid)  # a status callback long after: rebuilt from the store, nothing happens
    await orch.handle_call_transcript(cid, "caller", "hello?", True)
    await drain()
    case = await assert_agree(rt, cid)
    assert case["decision_revision"] == revision and case["status"] == "closed"


# ---------- expiry and resources ----------
async def _age(rt, cid, minutes):
    ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    await rt.store.db.execute("UPDATE messages SET ts=? WHERE case_id=?", (ts, cid))
    await rt.store.db.commit()


async def test_session_expiry_closes_ends_transport_and_frees_state(v3, monkeypatch):
    rt, sc = v3
    monkeypatch.setattr(orch_state, "STATE_GRACE_S", 0.0)
    sc.decision = "scam"
    call = await new_case(rt, "call", "call:exp")
    await caller(call, SCAM_LINE)  # the bridge died: no end_call ever came
    chat = await new_case(rt, "api", "api:exp")
    await orch.handle_message(chat, "api", SCAM_LINE)
    for cid in (call, chat):
        await _age(rt, cid, 25 * 60)
    closed = dict(await orch.close_quiet_cases())
    assert closed == {call: "inactive", chat: "inactive"}
    await drain()
    for cid in (call, chat):
        case = await assert_agree(rt, cid)
        assert case["conversation_mode"] == "closed"
    assert (await rt.store.get_case(call))["transport_status"] == "ended"
    orch.evict_states()
    assert orch.resource_counts()["states"] == 0


async def test_no_orphaned_state_tasks_or_listeners_after_many_sessions(v3, monkeypatch):
    rt, sc = v3
    monkeypatch.setattr(orch_state, "STATE_GRACE_S", 0.0)
    sc.decision, sc.batch = "scam", True
    for n in range(12):
        cid = await new_case(rt, "call", f"call:many{n}")
        listener = Listener(rt.store, cid)
        orch.register_call_listener(cid, listener)
        await caller(cid, SCAM_LINE, "Pay the fine now.")
        await orch.end_call(cid)
        if n % 2:
            orch.unregister_call_listener(cid, listener)  # the other half forget to unregister
        chat = await new_case(rt, "api", f"api:many{n}")
        await orch.handle_message(chat, "api", SCAM_LINE)
        await orch.apply_review(chat, "not_scam", "", "a")
    await drain()
    orch.evict_states()
    counts = orch.resource_counts()
    assert counts["states"] == 0 and counts["tasks"] == 0 and counts["decision_tasks"] == 0
    assert counts["listeners"] == 0 and counts["listener_cases"] == 0 and counts["persona_memory"] == 0


async def test_state_dict_is_bounded(v3, monkeypatch):
    rt, sc = v3
    monkeypatch.setattr(orch_state, "MAX_STATES", 5)
    monkeypatch.setattr(orch_state, "IDLE_EVICT_S", 0.0)
    sc.opening = "not_scam"
    ids = []
    for n in range(12):
        ids.append(cid := await new_case(rt, "api", f"api:b{n}"))
        await orch.handle_message(cid, "api", "Hello, is the meeting still at 4?")
    await drain()
    orch.evict_states()
    assert orch.resource_counts()["states"] <= 5
    r = await orch.handle_message(ids[0], "api", "Thanks, see you there with the slides.")  # rebuilt from the store
    assert r.turn == 2 and r.verdict == "not_scam"


# ---------- campaign grouping at call close ----------
async def test_campaign_match_runs_in_the_background_at_call_close(v3, monkeypatch):
    rt, sc = v3
    import app.campaigns as campaigns
    seen = []

    async def match(store, case_id):  # like the real match_case: a new membership is announced there, once
        seen.append(case_id)
        if len(seen) == 2:
            raise RuntimeError("grouping failed")
        res = {"campaign_id": "cmp_1", "similarity": 0.91, "reasons": ["same script"], "new_group": True}
        await campaigns._emit(await store.get_case(case_id), res)
        return res

    monkeypatch.setattr(campaigns, "match_case", match)
    first = await new_case(rt, "call", "call:cmp1")
    await caller(first, SCAM_LINE)
    await orch.end_call(first)
    second = await new_case(rt, "call", "call:cmp2")
    await caller(second, SCAM_LINE)
    await orch.end_call(second)  # a failing match never breaks the close
    await drain()
    assert seen == [first, second]
    got = [e.data for e in await rt.store.events_for_case(first) if e.type == "campaign.matched"]
    assert len(got) == 1 and got[0]["campaign_id"] == "cmp_1" and got[0]["new_group"] is True
    assert not [e for e in await rt.store.events_for_case(second) if e.type == "campaign.matched"]
    assert (await rt.store.get_case(second))["status"] == "closed"


# ---------- request savings (P1-12) ----------
async def test_fillers_and_the_budget_save_checks_but_a_prefilter_jump_is_judged_at_once(v3):
    rt, sc = v3
    sc.decision, sc.batch = "not_scam", False
    cid = await new_case(rt, "call", "call:budget")
    await caller(cid, LEGIT_LINE, "haan", "ok ji", "hmm", LEGIT_LINE)  # fillers and a repeat: one check
    assert sc.calls["recheck"] == 1 and sc.calls["call_batch"] == 1
    await caller(cid, *[f"Your delivery slot {n} is confirmed for tomorrow." for n in range(12)])
    assert sc.calls["recheck"] == orch.CALL_DECISION_BUDGET  # the per-call budget
    batches = sc.calls["call_batch"]
    sc.decision, sc.batch = "scam", True
    await caller(cid, "Share the OTP now or your account will be blocked and police will arrest you, pay the fine.")
    assert sc.calls["recheck"] == orch.CALL_DECISION_BUDGET + 1  # the jump is judged despite the budget
    assert sc.calls["call_batch"] == batches + 1  # and a batch runs at once
    case = await assert_agree(rt, cid)
    assert case["fraud_assessment"] == "suspected"
    await orch.end_call(cid)
    await drain()
    assert sc.calls["call_batch"] == batches + 1  # nothing new from the caller: no final batch


async def test_call_that_turns_into_a_scam_gets_a_final_verdict_at_once(v3):
    """An opening that looks harmless gets a final "legitimate" from the first batch. When later caller words look
    like a scam, the per-utterance check (provisional) conflicts with that final verdict: the case goes to
    needs_review and a final batch runs on the new words at once instead of after CALL_BATCH_SECONDS, so engagement
    is not held back for the rest of the interval."""
    rt, sc = v3
    listener = Listener(rt.store, cid := await new_case(rt, "call", "call:esc"))
    orch.register_call_listener(cid, listener)
    sc.decision, sc.batch = "not_scam", False
    await orch.handle_call_transcript(cid, "caller", LEGIT_LINE, True)
    await drain()
    assert orch._states[cid].snap.fraud == "legitimate"
    batches_before = sc.calls.get("call_batch", 0)
    sc.decision, sc.batch = "scam", True
    await orch.handle_call_transcript(cid, "caller", SCAM_LINE, True)
    await drain()
    assert sc.calls.get("call_batch", 0) == batches_before + 1  # forced, although the batch interval is an hour
    assert await fraud_path(rt, cid) == [("unknown", "legitimate"), ("legitimate", "needs_review"),
                                         ("needs_review", "suspected")]
    assert listener.modes[-1] == "persona"
    await assert_agree(rt, cid)
    orch.unregister_call_listener(cid, listener)
