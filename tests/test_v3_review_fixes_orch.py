"""Regression tests for the orchestrator defects an independent review found after the v3 foundation work: a loss
claim that switched fraud handling off, a final verdict discarded as stale, end_call cancellation, the reviewer's
not_scam, the export's verdict history, untracked final batches, duplicate campaign events, and commits interrupted
by a cancellation. Real Store, faked models, no network. (reports_loss cases: tests/test_victim_guidance.py; the
closed victim case migration: tests/test_v3_migration.py.)"""
from __future__ import annotations

import asyncio

import pytest

import app.orchestrator as orch
from app.guidance import GUIDANCE, reports_loss
from app.models import Event
from app.orchestrator import policy
from app.orchestrator import state as orch_state
from app.orchestrator.policy import DetectorResult, Plan
from app.orchestrator.session import Change, Snapshot
from app.report import is_suspect
from app.web import export
from test_v3_orch_support import (LEGIT_LINE, SCAM_LINE, Listener, assert_agree, caller, client, drain,  # noqa: F401
                                  fraud_path, mode_path, new_case, state_events, v3)

REFUND_OPENER = "Hello, I sent you Rs 5,000 by mistake on UPI, it was for my landlord. Please check your account."
LOSS_CLAIM = "I have lost my rent money because of this, I am crying here."
PAY_LINE = "Send the 5000 to rentmoney.return@okaxis today or I will go to the police."


def _transitions(rows: list[dict]) -> list[tuple]:
    return [(t["dimension"], t["from_value"], t["to_value"], t["reason_code"]) for t in rows]


# ---------- 1. a loss claim must not switch fraud handling off ----------
def test_scam_signal_and_the_dispute_plan():
    assert policy.scam_signal(Snapshot(fraud="suspected"), "provisional")
    assert policy.scam_signal(Snapshot(fraud="confirmed"), "reviewer")
    assert policy.scam_signal(Snapshot(fraud="needs_review"), "hard_conflict")
    assert not policy.scam_signal(Snapshot(fraud="needs_review"), "failure")  # no detector answered: no signal
    assert not policy.scam_signal(Snapshot(fraud="unknown"), "none")
    assert not policy.scam_signal(Snapshot(fraud="legitimate"), "final")
    plan = policy.resolve_loss_dispute(Snapshot(fraud="suspected", mode="persona"))
    assert [(c.dimension, c.to, c.reason_code) for c in plan.changes] == [
        ("fraud", "needs_review", "loss_claim_disputed")] and plan.basis == "disputed" and not plan.updates
    assert policy.resolve_loss_dispute(Snapshot(fraud="confirmed")).changes == []  # a reviewer decided
    # after the dispute a final verdict decides; a provisional one does not
    s = Snapshot(fraud="needs_review")
    final = DetectorResult("final", 5, "t", "scam")
    assert [c.to for c in policy.resolve_detector(s, "disputed", 0, None, final).changes] == ["suspected"]
    legit = DetectorResult("final", 5, "t", "not_scam")
    assert [c.to for c in policy.resolve_detector(s, "disputed", 0, None, legit).changes] == ["legitimate"]
    assert policy.resolve_detector(s, "disputed", 0, None, DetectorResult("provisional", 5, "t", "scam")).changes == []


async def test_scammer_loss_claim_in_chat_is_disputed_and_the_investigation_continues(v3):
    """Review scenario: a refund-scam opener is detected and the persona engages; the sender then claims a loss.
    Before, the case latched victim_report, fraud went to needs_review for good, the next UPI was never extracted
    and detection stopped."""
    rt, sc = v3
    cid = await new_case(rt, "api", "api:refund1")
    assert (await orch.handle_message(cid, "api", REFUND_OPENER)).mode == "bait"
    assert reports_loss(LOSS_CLAIM)
    detects = sc.calls["detect"]
    r2 = await orch.handle_message(cid, "api", LOSS_CLAIM)
    await drain()
    assert r2.mode == "guidance" and r2.text == GUIDANCE["en"]  # a safe reply: harmless to a scammer
    case = await assert_agree(rt, cid)
    assert (case["victim_report"], case["fraud_assessment"], case["conversation_mode"]) == (
        0, "needs_review", "neutral")  # not a victim; the persona paused
    assert (await rt.store.last_transition(cid, "fraud"))["reason_code"] == "loss_claim_disputed"
    r3 = await orch.handle_message(cid, "api", PAY_LINE)
    await drain()
    assert sc.calls["detect"] > detects  # detection keeps running ...
    assert "rentmoney.return@okaxis" in {i["value"] for i in await rt.store.list_intel(cid)}  # ... and extraction
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"], r3.mode) == ("suspected", "persona", "bait")
    assert (await rt.store.last_transition(cid, "fraud"))["reason_code"] == "conflict_resolved"
    await orch.apply_review(cid, "confirmed_scam", "refund scam", "analyst")
    case = await assert_agree(rt, cid)
    assert is_suspect(case)
    async with client() as c:
        assert (await c.get(f"/api/v1/cases/{cid}/evidence-package")).json()["suspect_report"] is True


async def test_scammer_loss_claim_on_a_call_is_settled_by_the_final_batch(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:refund")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    sc.decision, sc.batch = "scam", "raise"
    await caller(cid, SCAM_LINE)
    nudge = (await caller(cid, "I have lost my rent money because of this, madam."))[0]
    assert nudge and GUIDANCE["en"] in nudge
    assert listener.modes == ["persona", "neutral"]
    case = await assert_agree(rt, cid)
    assert (case["victim_report"], case["fraud_assessment"]) == (0, "needs_review")
    sc.batch = True  # the final verdict on the call so far
    await orch._call_batch(orch._states[cid])
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"]) == ("suspected", "persona")
    assert listener.modes == ["persona", "neutral", "persona"]
    orch.unregister_call_listener(cid, listener)


async def test_reviewer_confirmation_clears_a_victim_report(v3):
    """Only a reviewer who says the loss claim was the sender's own trick clears the victim report (review N1: a
    plain confirmed_scam keeps a victim a victim, tests/test_v3_verification_round2.py)."""
    rt, sc = v3
    cid = await new_case(rt, "api", "api:claimed-victim")
    r1 = await orch.handle_message(cid, "api", "I have been cheated, I lost Rs 5000 yesterday.")
    assert r1.mode == "guidance"  # no suspicion yet: a victim report, as before
    await orch.handle_message(cid, "api", "Now pay the recovery fee to UPI recover.fee@okaxis and I will help you.")
    await drain()
    assert "recover.fee@okaxis" not in {i["value"] for i in await rt.store.list_intel(cid)}
    assert (await rt.store.get_case(cid))["victim_report"] == 1
    await orch.apply_review(cid, "confirmed_scam", "the loss claim was part of the script", "analyst",
                            loss_claim_by_sender=True)
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["victim_report"], case["fraud_assessment"], case["conversation_mode"]) == (0, "confirmed", "persona")
    assert is_suspect(case) and not orch._states[cid].assist_latch
    rows = _transitions(await rt.store.list_transitions(cid))
    assert ("mode", "assistance", "neutral", "reviewer_loss_claim_by_sender") in rows
    assert ("mode", "neutral", "persona", "reviewer_loss_claim_by_sender") in rows
    assert "recover.fee@okaxis" in {i["value"] for i in await rt.store.list_intel(cid)}  # extracted now
    assert (await orch.handle_message(cid, "api", "Did you pay the fee?")).mode == "bait"
    async with client() as c:
        r = await c.get(f"/api/v1/cases/{cid}/export.csv")
    assert "recover.fee@okaxis" in r.text.split("\n")[1]  # suspect_upi is filled


# ---------- 2. a final verdict is stale only against a newer final ----------
def test_final_and_provisional_sequences_are_separate():
    s = Snapshot(fraud="suspected")
    legit = DetectorResult("final", 2, "call_batch", "not_scam")
    plan = policy.resolve_detector(s, "provisional", 0, None, legit, applied_provisional=1)
    assert [c.to for c in plan.changes] == ["legitimate"] and (plan.applied_seq, plan.applied_kind) == (2, "final")
    # but never against the newer provisional scam that made the case suspected (review N3): it is discarded, not
    # stale, and the call path judges the newer words in a fresh batch
    assert policy.resolve_detector(s, "provisional", 0, None, legit,
                                   applied_provisional=3).discarded == "older_than_provisional"
    assert policy.resolve_detector(s, "final", 3, None, legit).discarded == "stale_result"
    prov = DetectorResult("provisional", 2, "call_decisions", "scam")
    assert policy.resolve_detector(Snapshot(), "none", 3, None, prov).discarded == "stale_result"
    assert policy.resolve_detector(Snapshot(), "none", 0, None, prov, applied_provisional=3).discarded == "stale_result"
    noop = policy.resolve_detector(s, "provisional", 0, None, DetectorResult("provisional", 4, "t", "scam"))
    assert noop.changes == [] and noop.applied_seq is None  # a no-op never advances the sequence


async def test_final_batch_is_not_discarded_by_a_newer_noop_provisional_check(v3):
    """Line 1 dispatches Decisions (seq 1) and a batch (seq 2); line 2's Decisions (seq 3) says scam again and
    changes nothing. The batch's final "not a scam" (seq 2) must still apply: a legitimate caller is not left
    suspected and baited."""
    rt, sc = v3
    object.__setattr__(rt.settings, "call_batch_seconds", 0)
    cid = await new_case(rt, "call", "call:stale1")
    sc.decision, sc.batch = "scam", False
    sc.gates["call_batch"] = asyncio.Event()
    await orch.handle_call_transcript(cid, "caller", LEGIT_LINE, True)
    await asyncio.sleep(0.05)
    st = orch._states[cid]
    assert st.snap.fraud == "suspected"
    await orch.handle_call_transcript(cid, "caller", "Please keep the empty cylinder ready near the door, sir.", True)
    await asyncio.sleep(0.05)
    assert st.dispatch_seq == 3  # Decisions 1, batch 2, Decisions 3
    sc.gates["call_batch"].set()
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"]) == ("legitimate", "neutral")
    assert await fraud_path(rt, cid) == [("unknown", "suspected"), ("suspected", "legitimate")]
    assert (st.applied_final_seq, st.applied_provisional_seq) == (2, 1)


# ---------- 3. end_call is cancellation safe ----------
async def _call_with_pending_decision(rt, sc, ext: str) -> str:
    cid = await new_case(rt, "call", ext)
    sc.decision, sc.batch = "scam", True
    await caller(cid, SCAM_LINE)
    sc.gates["recheck"] = asyncio.Event()
    await orch.handle_call_transcript(cid, "caller", "Pay the fine now by UPI or you will be arrested today itself",
                                      True)
    await asyncio.sleep(0.02)
    return cid


async def test_end_call_cancelled_mid_wait_still_closes_the_case(v3):
    rt, sc = v3
    cid = await _call_with_pending_decision(rt, sc, "call:cancel1")
    t = asyncio.create_task(orch.end_call(cid))
    await asyncio.sleep(0.05)
    t.cancel()  # the bridge task is torn down while end_call waits for the decision
    with pytest.raises(asyncio.CancelledError):
        await t
    sc.gates["recheck"].set()
    await drain()
    await orch.end_call(cid)  # a status callback retries
    case = await assert_agree(rt, cid)
    assert (case["conversation_mode"], case["transport_status"], case["status"]) == ("closed", "ended", "closed")


async def test_end_call_work_cancelled_before_the_close_is_started_again(v3):
    rt, sc = v3
    cid = await _call_with_pending_decision(rt, sc, "call:cancel2")
    t = asyncio.create_task(orch.end_call(cid))
    await asyncio.sleep(0.05)
    st = orch._states[cid]
    assert st.call_ended and orch_state.busy(st)
    st.end_task.cancel()  # the closing work itself (for example a shutdown)
    with pytest.raises(asyncio.CancelledError):
        await t
    assert not st.call_ended and not st.closed  # not sealed: the next end_call does the job
    sc.gates["recheck"].set()
    await drain()
    await orch.end_call(cid)
    case = await assert_agree(rt, cid)
    assert (case["conversation_mode"], case["transport_status"]) == ("closed", "ended")


async def test_end_call_from_a_listener_inside_its_own_close_returns_at_once(v3):
    """end_call's work runs in its own task; a listener that awaits end_call when told "closed" must not wait for
    the close that is notifying it."""
    rt, sc = v3
    cid = await new_case(rt, "call", "call:reentry")
    await caller(cid, SCAM_LINE)
    seen = []

    async def listener(mode, reason):
        seen.append(mode)
        if mode == "closed":
            await orch.end_call(cid)
    orch.register_call_listener(cid, listener)
    await asyncio.wait_for(orch.end_call(cid), 5)
    assert seen == ["closed"] and orch._states[cid].call_end_done
    orch.unregister_call_listener(cid, listener)


# ---------- 5. reviewer not_scam and the export's verdict history ----------
async def test_reviewer_not_scam_resets_the_scam_type(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:type")
    await orch.handle_message(cid, "api", SCAM_LINE)
    assert (await rt.store.get_case(cid))["scam_type"] == "digital_arrest"
    await orch.apply_review(cid, "not_scam", "a real police officer", "analyst")
    case = await assert_agree(rt, cid)
    assert case["scam_type"] == "unknown" and orch._states[cid].scam_type == "unknown"
    # the dashboard takes the scam type from the committed state, not from detector events
    events = await state_events(rt, cid)
    first_fraud = next(i for i, e in enumerate(events) if e.data["dimension"] == "fraud")
    assert all(e.data["state"]["scam_type"] == "unknown" for e in events[:first_fraud])
    assert events[first_fraud].data["state"]["scam_type"] == "digital_arrest"
    assert events[-1].data["state"]["scam_type"] == "unknown"


async def test_export_verdict_history_lists_committed_decisions_only(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:hist")
    sc.decision, sc.batch = "scam", "raise"
    # Order the outage before the provisional response explicitly. Both are asynchronous.
    sc.gates["recheck"] = asyncio.Event()
    await orch.handle_call_transcript(cid, "caller", SCAM_LINE, True)
    await asyncio.wait_for(orch._states[cid].call_batch_task, 5)
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "needs_review"
    sc.gates["recheck"].set()
    await drain()
    await orch.apply_review(cid, "not_scam", "legitimate", "analyst")
    # a detector opinion that was never applied (a stale result, or one after the review) is only an event
    await rt.bus.emit(Event(case_id=cid, channel="call", type="scam.detected", data={
        "stage": "final", "verdict": "scam", "scam_type": "digital_arrest", "decided_by": "cerebras"}))
    pack = await export.build_pack(cid)
    fraud_rows = [t for t in await rt.store.list_transitions(cid) if t["dimension"] == "fraud"]
    assert [d["id"] for d in pack["decisions"]] == [t["id"] for t in fraud_rows]
    assert ("needs_review", "suspected", "provisional_scam") in [
        (d["from_value"], d["to_value"], d["reason_code"]) for d in pack["decisions"]]
    assert pack["decisions"][-1]["reason_code"] == "reviewer_rejected"
    assert pack["legacy_verdicts"] == []
    async with client() as c:
        assert (await c.get(f"/api/v1/cases/{cid}/export.pdf")).status_code == 200
    # a case recorded before decisions were logged keeps its detector results, labelled as such
    old = (await rt.store.new_case("api", "api:legacy"))["id"]
    await rt.store.update_case(old, verdict="scam")
    await rt.bus.emit(Event(case_id=old, channel="api", type="scam.detected", data={"stage": "final",
                                                                                   "verdict": "scam"}))
    legacy = await export.build_pack(old)
    assert legacy["decisions"] == [] and [e.type for e in legacy["legacy_verdicts"]] == ["scam.detected"]


# ---------- 6. end_call's final batch is tracked; no detector events after a rejection ----------
async def test_final_batch_is_tracked_and_says_nothing_after_a_rejection(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:final-batch")
    sc.decision, sc.batch = "scam", True
    await caller(cid, SCAM_LINE)
    await caller(cid, "Stay on the line, madam, I am checking your file now.")
    sc.gates["call_batch"] = asyncio.Event()
    end = asyncio.create_task(orch.end_call(cid))
    await asyncio.sleep(0.05)
    st = orch._states[cid]
    assert st.call_batch_task is not None and not st.call_batch_task.done()  # the final batch, tracked
    assert orch_state.busy(st)
    await orch.apply_review(cid, "not_scam", "a real officer", "analyst")  # cancels pending work
    await asyncio.wait_for(end, 5)  # end_call does not wait out the batch
    sc.gates["call_batch"].set()
    await drain()
    events = await rt.store.events_for_case(cid)
    reviewed = next(i for i, e in enumerate(events) if e.type == "case.reviewed")
    after = [e for e in events[reviewed:]]
    assert not [e for e in after if e.type == "scam.detected"]
    assert not [e for e in after if e.type == "case.summary" and not e.data.get("final")]
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"], case["transport_status"]) == (
        "legitimate", "closed", "ended")


async def test_no_detector_event_after_a_review_for_a_result_still_in_flight(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:late-detect")
    sc.gates["detect"] = asyncio.Event()
    turn = asyncio.create_task(orch.handle_message(cid, "api", SCAM_LINE))
    await asyncio.sleep(0.05)
    await orch.apply_review(cid, "not_scam", "known sender", "analyst")
    sc.gates["detect"].set()
    await turn
    await drain()
    events = await rt.store.events_for_case(cid)
    reviewed = next(i for i, e in enumerate(events) if e.type == "case.reviewed")
    assert not [e for e in events[reviewed:] if e.type == "scam.detected"]


# ---------- 7. one campaign.matched per new membership ----------
async def test_campaign_match_is_announced_once_at_call_close(v3):
    rt, _sc = v3
    cid = await new_case(rt, "call", "call:broadcast")
    await rt.store.add_message(cid, "scammer", (
        "Congratulations! You have a pre-approved personal loan offer of up to Rs 5,00,000 at just 10.5% interest. "
        "Zero processing fee, instant approval. To apply now press 1 or call 98765 43210."))
    await rt.store.update_case(cid, interaction_type="automated", automation_kind="marketing",
                               commercial_intent="promotional")
    await orch.end_call(cid)
    await drain()
    events = [e for e in await rt.store.events_for_case(cid) if e.type == "campaign.matched"]
    assert len(events) == 1 and events[0].data["new_group"] is True and "note" in events[0].data


# ---------- 8. commits interrupted by a cancellation; reviews recorded only when applied ----------
async def test_cancelled_commit_still_updates_memory_events_and_listeners(v3, monkeypatch):
    rt, _sc = v3
    cid = await new_case(rt, "call", "call:cancel-commit")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    st = await orch._state(cid, "call")
    gate = asyncio.Event()
    real = rt.store.commit_state

    async def slow(*a, **kw):
        await gate.wait()
        return await real(*a, **kw)
    monkeypatch.setattr(rt.store, "commit_state", slow)
    plan = Plan(changes=[Change("fraud", "suspected", "provisional_scam", "t")], basis="provisional",
                fields={"scam_type": "kyc_phishing"})
    t = asyncio.create_task(orch_state.commit(st, plan, "detector"))
    await asyncio.sleep(0.02)
    t.cancel()
    gate.set()
    with pytest.raises(asyncio.CancelledError):
        await t
    await drain()
    assert (st.snap.fraud, st.snap.mode, st.basis, st.scam_type, st.mode_rev) == (
        "suspected", "persona", "provisional", "kyc_phishing", 2)
    assert [e.data["dimension"] for e in await state_events(rt, cid)] == ["fraud", "mode"]
    assert listener.modes == ["persona"]
    await assert_agree(rt, cid)
    orch.unregister_call_listener(cid, listener)


async def test_review_is_not_recorded_when_its_state_commit_fails(v3, monkeypatch):
    rt, _sc = v3
    cid = await new_case(rt, "api", "api:review-fail")

    async def broken(*a, **kw):
        raise RuntimeError("disk full")
    monkeypatch.setattr(rt.store, "commit_state", broken)
    with pytest.raises(RuntimeError):
        await orch.apply_review(cid, "confirmed_scam", "x", "analyst")
    assert await rt.store.list_reviews(cid) == []
    case = await rt.store.get_case(cid)
    assert case["review_status"] == "" and case["fraud_assessment"] == "unknown"
