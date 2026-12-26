"""P0-1 / P0-2: the transition table, the resolver's precedence and versioning, and the commit (one transaction,
events only after it, nothing on a failed write). Real Store on a tmp database."""
from __future__ import annotations

import logging
import sqlite3

import pytest

import app.orchestrator as orch
from app.orchestrator import policy, session
from app.orchestrator import state as orch_state
from app.orchestrator.policy import DetectorResult, Plan
from app.orchestrator.session import Change, Snapshot
from app.persona.memory import memory
from test_v3_orch_support import (Listener, assert_agree, caller, drain, fraud_path, new_case, state_events,  # noqa: F401
                                  v3)


# ---------- the table ----------
@pytest.mark.parametrize("snap,change,source,ok", [
    (Snapshot(mode="closed"), Change("mode", "neutral", "x"), "orchestrator", False),  # closed is terminal
    (Snapshot(mode="assistance", victim=True), Change("mode", "persona", "x"), "orchestrator", False),  # sticky
    (Snapshot(mode="assistance", victim=True), Change("mode", "closed", "x"), "orchestrator", True),
    (Snapshot(fraud="unknown"), Change("mode", "persona", "x"), "orchestrator", False),  # no fraud suspicion
    (Snapshot(fraud="suspected"), Change("mode", "persona", "x"), "orchestrator", True),
    (Snapshot(fraud="suspected", mode="automated_observation", current_interaction="human"),
     Change("mode", "persona", "x"), "orchestrator", False),  # persona only from neutral or clarification
    (Snapshot(fraud="suspected", current_interaction="automated"), Change("mode", "persona", "x"), "orchestrator",
     False),
    (Snapshot(fraud="suspected", review="rejected_by_reviewer"), Change("mode", "persona", "x"), "orchestrator",
     False),
    (Snapshot(mode="persona", fraud="suspected"), Change("mode", "assistance", "x"), "orchestrator", True),
    (Snapshot(fraud="legitimate"), Change("fraud", "suspected", "provisional_scam"), "detector", False),
    (Snapshot(fraud="legitimate"), Change("fraud", "suspected", "detector_final_scam"), "detector", True),
    (Snapshot(fraud="legitimate", review="rejected_by_reviewer"), Change("fraud", "suspected",
                                                                          "detector_final_scam"), "detector", False),
    (Snapshot(fraud="unknown"), Change("fraud", "confirmed", "x"), "detector", False),  # reviewer only
    (Snapshot(fraud="confirmed", review="confirmed_by_reviewer"), Change("fraud", "legitimate", "x"), "detector",
     False),
    (Snapshot(fraud="suspected"), Change("fraud", "unknown", "x"), "detector", False),  # never back to unknown
    (Snapshot(victim=True), Change("fraud", "suspected", "detector_final_scam"), "detector", False),
    (Snapshot(), Change("review", "confirmed_by_reviewer", "x"), "detector", False),
    (Snapshot(review="confirmed_by_reviewer"), Change("review", "unreviewed", "x"), "reviewer", False),
    (Snapshot(interaction="mixed"), Change("interaction", "human", "x"), "classifier", False),
    (Snapshot(interaction="automated"), Change("interaction", "mixed", "x"), "classifier", True),
    (Snapshot(transport="ended"), Change("transport", "live", "x"), "transport", False),
])
def test_transition_table(snap, change, source, ok):
    assert (session.check(change, snap, source) is None) is ok


def test_legacy_columns_follow_the_dimensions():
    assert session.columns(Snapshot(fraud="suspected", mode="persona"))["status"] == "engaged"
    assert session.columns(Snapshot(fraud="needs_review", mode="neutral"))["verdict"] == "unknown"
    assert session.columns(Snapshot(fraud="legitimate", mode="closed"))["status"] == "closed"
    assert session.columns(Snapshot(fraud="confirmed", review="confirmed_by_reviewer"))["review_status"] == \
        "confirmed_scam"


# ---------- the resolver ----------
S, P, F, X = "scam", "provisional", "final", "failure"


@pytest.mark.parametrize("fraud,basis,kind,v,want", [
    ("unknown", "none", P, S, "suspected"),
    ("unknown", "none", P, "not_scam", None),  # a provisional "safe" decides nothing
    ("unknown", "none", F, "not_scam", "legitimate"),
    ("unknown", "none", X, "unknown", "needs_review"),
    ("needs_review", "failure", F, S, "suspected"),  # a detector answers after an outage
    ("needs_review", "failure", F, "not_scam", "legitimate"),
    ("suspected", "provisional", F, "not_scam", "legitimate"),  # the final overturns the provisional
    ("suspected", "final", F, "not_scam", "needs_review"),  # conflicting final verdicts
    ("suspected", "final", P, "not_scam", None),
    ("suspected", "final", X, "unknown", None),  # a failure never changes an answer
    ("legitimate", "final", P, S, "needs_review"),  # Decisions says scam after the batch said legitimate
    ("legitimate", "final", F, S, "suspected"),
    ("needs_review", "conflict", F, S, "suspected"),
    ("needs_review", "conflict", F, "not_scam", None),
    ("needs_review", "hard_conflict", F, S, None),  # a person decides
])
def test_resolver_tiers(fraud, basis, kind, v, want):
    plan = policy.resolve_detector(Snapshot(fraud=fraud), basis, 0, None, DetectorResult(kind, 1, "t", v))
    got = next((c.to for c in plan.changes if c.dimension == "fraud"), None)
    assert got == want


@pytest.mark.parametrize("snap,discarded", [
    (Snapshot(review="rejected_by_reviewer", fraud="legitimate"), "reviewer_final"),
    (Snapshot(review="confirmed_by_reviewer", fraud="confirmed"), "reviewer_final"),
    (Snapshot(victim=True, mode="assistance"), "assistance"),
])
def test_resolver_precedence(snap, discarded):
    assert policy.resolve_detector(snap, "none", 0, None, DetectorResult(F, 9, "t", S)).discarded == discarded


def test_stale_results_are_discarded_and_reviews_win_in_any_order():
    assert policy.resolve_detector(Snapshot(), "none", 5, None, DetectorResult(F, 4, "t", S)).discarded == \
        "stale_result"
    assert policy.resolve_detector(Snapshot(), "none", 5, None, DetectorResult(F, 5, "t", S)).changes
    late = policy.resolve_detector(Snapshot(mode="closed"), "none", 0, 3, DetectorResult(F, 4, "t", S))
    assert late.discarded == "closed"  # nothing dispatched after the close applies
    early = policy.resolve_detector(Snapshot(mode="closed"), "none", 0, 3, DetectorResult(F, 3, "t", S))
    assert [c.to for c in early.changes] == ["suspected"]  # a late verdict on work from before the close


# ---------- the commit ----------
async def test_commit_writes_dimensions_legacy_and_history_together(v3):
    rt, _sc = v3
    cid = await new_case(rt, "api", "api:m1")
    st = await orch._state(cid, "api")
    rows = await orch_state.commit(st, Plan(changes=[Change("fraud", "suspected", "detector_final_scam", "t")]),
                                   "detector")
    assert [(r["dimension"], r["to_value"]) for r in rows] == [("fraud", "suspected"), ("mode", "persona")]
    case = await rt.store.get_case(cid)
    assert (case["fraud_assessment"], case["verdict"], case["conversation_mode"], case["status"],
            case["decision_revision"]) == ("suspected", "scam", "persona", "engaged", 2)
    ev = await state_events(rt, cid)
    assert [e.data["dimension"] for e in ev] == ["fraud", "mode"]
    assert ev[0].data["state"]["fraud"] == "suspected" and ev[0].data["reason_code"] == "detector_final_scam"
    assert {"revision", "from", "to", "explanation", "source", "state"} <= set(ev[0].data)
    await assert_agree(rt, cid)


async def test_invalid_transition_is_rejected_logged_and_never_applied(v3, caplog):
    rt, _sc = v3
    cid = await new_case(rt, "api", "api:m2")
    st = await orch._state(cid, "api")
    before = orch.resource_counts()["invalid_transitions"]
    with caplog.at_level(logging.WARNING, logger="app.orchestrator"):
        rows = await orch_state.commit(st, Plan(changes=[Change("mode", "persona", "test"),
                                                         Change("fraud", "confirmed", "test")]), "detector",
                                       reconcile=False)
    assert rows == [] and "invalid_transition" in caplog.text
    assert orch.resource_counts()["invalid_transitions"] == before + 2
    case = await rt.store.get_case(cid)
    assert (case["conversation_mode"], case["fraud_assessment"], case["decision_revision"]) == ("neutral", "unknown", 0)
    assert await state_events(rt, cid) == [] and await rt.store.list_transitions(cid) == []


async def test_database_failure_emits_no_success_event_and_changes_nothing(v3, monkeypatch):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:dbfail")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)

    real, down = rt.store.commit_state, {"on": True}

    async def broken(*a, **kw):
        if down["on"]:
            raise sqlite3.OperationalError("disk I/O error")
        return await real(*a, **kw)

    monkeypatch.setattr(rt.store, "commit_state", broken)
    sc.decision = "scam"
    await caller(cid, "Pay the fine now or the police will arrest you today.")
    st = orch._states[cid]
    assert st.snap.fraud == "unknown" and st.snap.mode == "neutral" and st.snap.revision == 0
    assert await state_events(rt, cid) == [] and listener.seen == []
    assert orch.resource_counts()["commit_failures"] >= 1
    down["on"] = False  # the database is back: the next decision commits normally
    await caller(cid, "Send the money to the officer UPI right now.")
    assert listener.modes == ["persona"] and listener.seen[0][2] == "persona"  # told after the commit
    await assert_agree(rt, cid)
    orch.unregister_call_listener(cid, listener)


async def test_restart_rebuilds_dimensions_revision_and_basis(v3):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:restart")
    sc.opening = "scam"
    await orch.handle_message(cid, "api", "Your SBI KYC expired, share the OTP to avoid account block.")
    sc.decision = "not_scam"  # a later final recheck disagrees: conflicting final verdicts
    st = orch._states[cid]
    orch._schedule_recheck(st)
    await drain()
    before = st.snap
    assert (before.fraud, before.mode) == ("needs_review", "neutral")
    orch.reset_state()
    memory._cases.clear()  # a new process
    st2 = await orch._state(cid, "api")
    assert st2.snap.as_dict() == before.with_(current_interaction="unknown").as_dict()
    assert st2.basis == "hard_conflict"
    detects = sc.calls["detect"]
    r = await orch.handle_message(cid, "api", "Hello? Did you share it?")
    assert r.mode == "neutral" and r.verdict == "unknown" and sc.calls["detect"] == detects  # a person decides
    await assert_agree(rt, cid)


async def test_listener_is_told_only_after_the_store_holds_the_mode(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:order")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    sc.decision = "scam"
    await caller(cid, "This is the cyber police, your SIM will be blocked, pay the fine to clear your name.")
    await orch.apply_review(cid, "not_scam", "real police number", "analyst")
    await drain()
    assert listener.modes == ["persona", "closed"]
    assert all(mode == stored for mode, _reason, stored in listener.seen)
    assert listener.seen[-1][1] == "reviewer_rejected"
    assert orch.current_mode(cid) == "closed"
    orch.unregister_call_listener(cid, listener)
    assert orch.resource_counts()["listeners"] == 0
