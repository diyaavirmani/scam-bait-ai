"""Regression tests for the defects a second verification review reproduced: a reviewer's confirmation that turned
a victim into the suspect (N1), an older final verdict that overturned a newer provisional scam (N3), the export's
empty verdict-history time (N8), late call lines that were never extracted (N9), a cancelled review that committed
the state but recorded no review (N12), and three smaller ones (end_call work cancelled under finish_call, a
"stop playing a character" nudge on a reviewer-confirmed call, a disputed loss claim left pending by burst
coalescing). Real Store, faked models, no network. (reports_loss phrasings: tests/test_loss_report_holdout.py.)"""
from __future__ import annotations

import asyncio

import pytest

import app.orchestrator as orch
from app.guidance import GUIDANCE
from app.orchestrator import policy
from app.orchestrator.policy import DetectorResult
from app.orchestrator.session import Snapshot
from app.report import is_suspect
from test_v3_orch_support import (LEGIT_LINE, SCAM_LINE, Listener, assert_agree, caller, client, drain,  # noqa: F401
                                  fraud_path, mode_path, new_case, v3)

VICTIM_REPORT = ("I lost Rs 40,000. Money was debited from my account 123456789012 and sent to "
                 "helpdesk.refund@okaxis. My number is 9811122233.")


def _transitions(rows: list[dict]) -> list[tuple]:
    return [(t["dimension"], t["from_value"], t["to_value"], t["reason_code"]) for t in rows]


# ---------- N1: a reviewer's confirmed_scam keeps a victim a victim ----------
def test_confirmed_scam_on_a_victim_report_keeps_the_victim_unless_the_claim_was_the_senders():
    victim = Snapshot(fraud="unknown", mode="assistance", victim=True)
    plain = policy.resolve_review(victim, "confirmed_scam")
    assert [(c.dimension, c.to) for c in plain.changes] == [("review", "confirmed_by_reviewer"),
                                                           ("fraud", "confirmed")]
    assert "victim" not in plain.updates  # the person stays a victim; the fraud they reported is confirmed
    trick = policy.resolve_review(victim, "confirmed_scam", loss_claim_by_sender=True)
    assert trick.updates == {"victim": False}
    assert ("mode", "neutral", "reviewer_loss_claim_by_sender") in [(c.dimension, c.to, c.reason_code)
                                                                    for c in trick.changes]


async def test_reviewer_confirming_a_victims_fraud_does_not_make_them_the_suspect(v3):
    """Review repro: a victim reports a loss with their own account and phone number; the reviewer confirms the
    scam because the fraud was real. Before, the victim flag was cleared, their own account and phone became
    suspect identifiers, the export was a suspect report and the next message got a bait reply."""
    rt, sc = v3
    cid = await new_case(rt, "api", "api:n1-victim")
    r1 = await orch.handle_message(cid, "api", VICTIM_REPORT)
    assert r1.mode == "guidance"
    await orch.apply_review(cid, "confirmed_scam", "the fraud is real", "analyst")
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["victim_report"], case["fraud_assessment"], case["conversation_mode"], case["review_status"]) == (
        1, "confirmed", "assistance", "confirmed_scam")
    assert not is_suspect(case)
    assert await rt.store.list_intel(cid) == []  # the victim's own account and number are not suspect intel
    assert ("fraud", "unknown", "confirmed", "reviewer_confirmed") in _transitions(
        await rt.store.list_transitions(cid))
    assert await mode_path(rt, cid) == ["assistance"]
    r2 = await orch.handle_message(cid, "api", "Thank you. What should I do next? Will I get my money back?")
    assert r2.mode == "guidance" and sc.calls["persona"] == 0
    async with client() as c:
        pkg = (await c.get(f"/api/v1/cases/{cid}/evidence-package")).json()
        assert pkg["suspect_report"] is False
        csv = (await c.get(f"/api/v1/cases/{cid}/export.csv")).text
    assert "9811122233" not in csv.split("\n")[1]  # no suspect field holds the victim's number


async def test_reviewer_confirmation_on_a_call_victim_keeps_assistance(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:n1-victim")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    await caller(cid, "Madam I lost 20000, it was debited from my account after a fake KYC call.")
    assert listener.modes == ["assistance"]
    await orch.apply_review(cid, "confirmed_scam", "real fraud", "analyst")
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["victim_report"], case["conversation_mode"]) == (1, "assistance")
    assert listener.modes == ["assistance"]  # the bridge is never told "persona"
    orch.unregister_call_listener(cid, listener)


async def test_api_loss_claim_by_sender_needs_confirmed_scam(v3):
    rt, _sc = v3
    cid = await new_case(rt, "api", "api:n1-api")
    await orch.handle_message(cid, "api", VICTIM_REPORT)
    async with client() as c:
        bad = await c.post(f"/api/v1/cases/{cid}/review", json={"decision": "not_scam",
                                                                 "loss_claim_by_sender": True})
        assert bad.status_code == 422
        assert await rt.store.list_reviews(cid) == []
        ok = await c.post(f"/api/v1/cases/{cid}/review", json={"decision": "confirmed_scam", "reviewer": "a",
                                                                "loss_claim_by_sender": True})
        assert ok.status_code == 200 and ok.json()["case"]["victim_report"] == 0
    with pytest.raises(ValueError):
        await orch.apply_review(cid, "needs_more_info", loss_claim_by_sender=True)
    reviewed = [e for e in await rt.store.events_for_case(cid) if e.type == "case.reviewed"]
    assert reviewed[-1].data["loss_claim_by_sender"] is True


# ---------- N12: a cancelled review request records the review it committed ----------
async def test_review_request_cancelled_mid_commit_still_records_the_review(v3, monkeypatch):
    """Review repro: the request was cancelled while the state commit was in flight. The state was committed
    (shielded) but the review row, case.reviewed, the final summary and the report never followed."""
    rt, sc = v3
    cid = await new_case(rt, "api", "api:n12")
    await orch.handle_message(cid, "api", SCAM_LINE)
    await drain()
    gate = asyncio.Event()
    real = rt.store.commit_state

    async def slow(*a, **kw):
        await gate.wait()
        return await real(*a, **kw)
    monkeypatch.setattr(rt.store, "commit_state", slow)
    request = asyncio.create_task(orch.apply_review(cid, "not_scam", "a real officer", "analyst"))
    await asyncio.sleep(0.05)
    request.cancel()
    gate.set()
    with pytest.raises(asyncio.CancelledError):
        await request
    await drain()
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"], case["review_status"]) == (
        "legitimate", "closed", "not_scam")
    reviews = await rt.store.list_reviews(cid)
    assert [(r["decision"], r["reviewer"]) for r in reviews] == [("not_scam", "analyst")]
    events = await rt.store.events_for_case(cid)
    assert [e.data["review_id"] for e in events if e.type == "case.reviewed"] == [reviews[0]["id"]]
    assert [e for e in events if e.type == "case.summary" and e.data.get("final")]
    assert sc.calls["report"] == 1


# ---------- N3: an older final "not a scam" does not overturn a newer provisional scam ----------
GAS_SCAM = "Madam your gas KYC is pending, pay 10 rupees on this link now or connection is cut today, tell me the OTP."


def test_a_final_legit_older_than_the_provisional_scam_is_discarded():
    s = Snapshot(fraud="suspected", mode="persona")
    old_legit = DetectorResult("final", 2, "call_batch", "not_scam")
    assert policy.resolve_detector(s, "provisional", 0, None, old_legit,
                                   applied_provisional=3).discarded == "older_than_provisional"
    new_legit = DetectorResult("final", 4, "call_batch", "not_scam")
    plan = policy.resolve_detector(s, "provisional", 0, None, new_legit, applied_provisional=3)
    assert [(c.to, c.reason_code) for c in plan.changes] == [("legitimate", "final_overturns_provisional")]
    old_scam = DetectorResult("final", 2, "call_batch", "scam")  # an older final scam still confirms the suspicion
    assert policy.resolve_detector(s, "provisional", 0, None, old_scam, applied_provisional=3).basis == "final"


async def _older_batch_then_newer_provisional(rt, sc, ext: str, second_batch: bool):
    """Line 1 (benign) dispatches Decisions (seq 1) and a batch (seq 2, held). Line 2 is a scam: its Decisions
    check (seq 3) makes the case suspected and engages the persona. Then the held batch over line 1 says "not a
    scam"; the next batch says second_batch."""
    object.__setattr__(rt.settings, "call_batch_seconds", 0)
    cid = await new_case(rt, "call", ext)
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    answers = iter([False, second_batch])

    async def handler(step, kw):
        if step == "call_batch":
            await sc.gate("call_batch")
            sc.batch = next(answers)
        return await sc.model(step, kw)
    rt.cerebras.handler = handler
    sc.decision = "not_scam"
    sc.gates["call_batch"] = asyncio.Event()
    await orch.handle_call_transcript(cid, "caller", LEGIT_LINE, True)
    await asyncio.sleep(0.05)
    sc.decision = "scam"
    await orch.handle_call_transcript(cid, "caller", GAS_SCAM, True)
    await asyncio.sleep(0.05)
    st = orch._states[cid]
    assert (st.snap.fraud, st.snap.mode, st.applied_provisional_seq) == ("suspected", "persona", 3)
    sc.gates["call_batch"].set()
    await drain()
    batches = [c["messages"][1]["content"] for c in rt.cerebras.calls if c["step"] == "call_batch"]
    orch.unregister_call_listener(cid, listener)
    return cid, listener, batches


async def test_older_final_legit_does_not_withdraw_the_persona_and_a_fresh_batch_judges_the_new_words(v3):
    rt, sc = v3
    cid, listener, batches = await _older_batch_then_newer_provisional(rt, sc, "call:n3-scam", True)
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"]) == ("suspected", "persona")
    assert await fraud_path(rt, cid) == [("unknown", "suspected")]  # never legitimate in between
    assert listener.modes == ["persona"]  # the persona was not withdrawn
    assert len(batches) == 2 and LEGIT_LINE in batches[0] and GAS_SCAM not in batches[0]
    assert GAS_SCAM in batches[1] and LEGIT_LINE not in batches[1]  # the fresh batch covers the newer line
    assert orch._states[cid].basis == "final"


async def test_the_fresh_batch_decides_when_it_also_says_not_a_scam(v3):
    rt, sc = v3
    cid, listener, batches = await _older_batch_then_newer_provisional(rt, sc, "call:n3-legit", False)
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"]) == ("legitimate", "neutral")
    assert (await rt.store.last_transition(cid, "fraud"))["reason_code"] == "final_overturns_provisional"
    assert len(batches) == 2 and GAS_SCAM in batches[1]


# ---------- N8: the evidence PDF's verdict history shows when each decision was made ----------
async def test_export_verdict_history_has_the_decision_time(v3, monkeypatch):
    """case_transitions rows carry created_at; the PDF read a "ts" key they do not have, so every time was empty."""
    from app.web import export
    rt, _sc = v3
    cid = await new_case(rt, "api", "api:n8")
    await orch.handle_message(cid, "api", SCAM_LINE)
    await orch.apply_review(cid, "not_scam", "a real officer", "analyst")
    pack = await export.build_pack(cid)
    assert len(pack["decisions"]) == 2 and all(d.get("created_at") for d in pack["decisions"])
    rendered: list[tuple] = []
    real = export.to_ist

    def spy(ts):
        out = real(ts)
        rendered.append((ts, out))
        return out
    monkeypatch.setattr(export, "to_ist", spy)
    export.render_pdf(pack, "0" * 64, "1" * 64)
    times = {ts: out for ts, out in rendered}
    for d in pack["decisions"]:
        assert times.get(d["created_at"]), "each verdict-history row shows its time"


# ---------- N9: a caller line handed over late at hang-up is still extracted ----------
async def test_late_caller_line_is_extracted_without_any_model_call(v3, monkeypatch):
    """Review repro (real bridge): the UPI ID in the last caller line, handed over after end_call sealed the call,
    was stored as text but never extracted, so the case had no intel."""
    rt, sc = v3
    monkeypatch.setattr(orch, "LATE_REPORT_DELAY_S", 0.01)
    cid = await new_case(rt, "call", "call:n9")
    await caller(cid, SCAM_LINE)
    await orch.end_call(cid)
    await drain()
    used = dict(sc.calls)
    reports = sc.calls["report"]
    await orch.handle_call_transcript(cid, "caller", "send the money to fraudster@okaxis now", True)
    await orch.handle_call_transcript(cid, "persona", "Which UPI was it, persona.line@okaxis?", True)
    await asyncio.sleep(0.05)
    await drain()
    assert {k: v for k, v in sc.calls.items() if k != "report"} == {k: v for k, v in used.items() if k != "report"}
    intel = await rt.store.list_intel(cid)
    late_mid = [m for m in await rt.store.list_messages(cid) if m["role"] == "scammer"][-1]["id"]
    assert [(i["kind"], i["value"], i["message_id"], i["grounded"]) for i in intel] == [
        ("upi", "fraudster@okaxis", late_mid, 1)]  # from the caller's own late line; never from a persona line
    assert sc.calls["report"] > reports  # the report is written again to cover it


async def test_late_line_of_a_victim_report_is_not_extracted(v3):
    rt, _sc = v3
    cid = await new_case(rt, "call", "call:n9-victim")
    await caller(cid, "I lost 20000 to a fake KYC call, it was debited from my account.")
    await orch.end_call(cid)
    await orch.handle_call_transcript(cid, "caller", "My own UPI is my.own@okaxis if you need it.", True)
    await drain()
    assert await rt.store.list_intel(cid) == []


# ---------- suspicion (a): end_call's work cancelled under finish_call ----------
async def test_finish_call_completes_when_the_end_call_work_is_cancelled(v3):
    """end_call runs its closing work in its own task. If that task is cancelled (shutdown cancels background
    tasks) the awaiting end_call raises CancelledError in a caller that was not itself cancelled; finish_call
    caught only Exception, so the bridge's clean-up after it (call.status ended, sweep) was skipped."""
    from app.voice import state as voice_state
    rt, sc = v3
    voice_state.reset()
    cid = await new_case(rt, "call", "call:a-cancel")
    voice_state.register_call("CA_A_CANCEL", cid, "***0000")
    sc.decision, sc.batch = "scam", True
    await caller(cid, SCAM_LINE)
    sc.gates["recheck"] = asyncio.Event()
    await orch.handle_call_transcript(cid, "caller", "Pay the fine now by UPI or you will be arrested today itself",
                                      True)
    await asyncio.sleep(0.02)
    finishing = asyncio.create_task(voice_state.finish_call("CA_A_CANCEL"))
    await asyncio.sleep(0.05)
    st = orch._states[cid]
    assert st.end_task is not None and not st.end_task.done()
    st.end_task.cancel()  # the closing work is cancelled, not the bridge task that awaits it
    assert await asyncio.wait_for(finishing, 5) is True
    statuses = [e.data["status"] for e in await rt.store.events_for_case(cid) if e.type == "call.status"]
    assert statuses[-2:] == ["error", "ended"]
    sc.gates["recheck"].set()
    voice_state.reset()


# ---------- suspicion (b): no nudge that contradicts the committed mode ----------
async def test_loss_claim_on_a_reviewer_confirmed_call_sends_no_stop_the_character_nudge(v3):
    """A loss claim on a call whose fraud a reviewer confirmed changes nothing (confirmed stays, the persona keeps
    going), so nothing would send the persona instructions again after a "Stop playing any character" nudge."""
    rt, sc = v3
    cid = await new_case(rt, "call", "call:b-confirmed")
    listener = Listener(rt.store, cid)
    orch.register_call_listener(cid, listener)
    sc.decision, sc.batch = "scam", True
    await caller(cid, SCAM_LINE)
    await orch.apply_review(cid, "confirmed_scam", "digital arrest", "analyst")
    nudge = (await caller(cid, "I have lost my rent money because of this, madam."))[0]
    case = await assert_agree(rt, cid)
    assert (case["fraud_assessment"], case["conversation_mode"]) == ("confirmed", "persona")
    assert listener.modes == ["persona"]
    assert not (nudge and (orch.ASSIST_NUDGE in nudge or GUIDANCE["en"] in nudge))
    orch.unregister_call_listener(cid, listener)


async def test_disputed_loss_claim_on_a_suspected_call_still_gets_the_guidance_nudge(v3):
    rt, sc = v3
    cid = await new_case(rt, "call", "call:b-suspected")
    sc.decision, sc.batch = "scam", "raise"
    await caller(cid, SCAM_LINE)
    nudge = (await caller(cid, "I have lost my rent money because of this, madam."))[0]
    assert (await rt.store.get_case(cid))["conversation_mode"] == "neutral"  # the persona paused
    assert nudge and nudge.startswith(orch.ASSIST_NUDGE) and GUIDANCE["en"] in nudge


# ---------- suspicion (c): a loss claim coalesced into an earlier turn is answered by that turn ----------
LOSS_CLAIM = "I have lost my rent money because of this, I am crying here."


async def _coalesced_loss_claim(rt, sc, monkeypatch, ext: str, suspected: bool):
    """Turn X holds the case lock (its persona reply is slow). A arrives and waits; then B, a loss claim, arrives and
    is still being extracted when X ends, so A's turn covers B (B is coalesced into it)."""
    cid = await new_case(rt, "api", ext)
    if suspected:
        assert (await orch.handle_message(cid, "api", SCAM_LINE)).mode == "bait"
    else:
        sc.opening = "not_scam"
        await orch.handle_message(cid, "api", "Hello, is this Mrs Meena? I have a question about my order.")
    sc.gates["persona"] = asyncio.Event()
    hold_b = asyncio.Event()
    real = orch._extract_and_store

    async def extract(st, text, mid):
        if text == LOSS_CLAIM:
            await hold_b.wait()
        return await real(st, text, mid)
    monkeypatch.setattr(orch, "_extract_and_store", extract)
    tx = asyncio.create_task(orch.handle_message(cid, "api", "Ok madam, tell me what happened next."))
    await asyncio.sleep(0.05)
    ta = asyncio.create_task(orch.handle_message(cid, "api", "Are you there?"))
    await asyncio.sleep(0.05)
    tb = asyncio.create_task(orch.handle_message(cid, "api", LOSS_CLAIM))
    await asyncio.sleep(0.05)
    sc.gates["persona"].set()
    await tx
    ra = await ta
    hold_b.set()
    rb = await tb
    assert rb.coalesced
    return cid, ra


async def test_disputed_loss_claim_coalesced_into_an_earlier_turn_is_answered_there(v3, monkeypatch):
    """Before, B set loss_claim_pending only after its extraction, so A's turn (which covered B) missed it; B was
    coalesced and the flag stayed set: the next, unrelated message got the guidance reply and the dispute."""
    rt, sc = v3
    cid, ra = await _coalesced_loss_claim(rt, sc, monkeypatch, "api:c-disputed", suspected=True)
    assert ra.mode == "guidance" and ra.text == GUIDANCE["en"]  # A's turn answered the claim it covered
    assert (await rt.store.last_transition(cid, "fraud"))["reason_code"] == "loss_claim_disputed"
    assert not orch._states[cid].loss_claim_pending
    rc = await orch.handle_message(cid, "api", "Ok fine. Did you note the case number?")
    assert rc.mode != "guidance"  # no stale claim answered on an unrelated message


async def test_victim_loss_claim_coalesced_into_an_earlier_turn_still_gets_guidance(v3, monkeypatch):
    """The same race on a case with no suspicion: the coalesced loss claim was never answered and the case never
    became a victim report; A's turn could even run detection and bait the person."""
    rt, sc = v3
    cid, ra = await _coalesced_loss_claim(rt, sc, monkeypatch, "api:c-victim", suspected=False)
    assert ra.mode == "guidance"
    case = await assert_agree(rt, cid)
    assert (case["victim_report"], case["conversation_mode"]) == (1, "assistance")
