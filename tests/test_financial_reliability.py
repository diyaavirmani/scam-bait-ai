"""Effective evidence, financial roles and report publication after corrections."""
import pytest
from fastapi import HTTPException

from app.evidence import build_records
from app.extraction import extract
from app.report import write_case_report
from app.report.analytics import assess
from app.web.api import EvidenceReviewIn, case_detail, review_evidence_item
from test_phase9 import seed
from test_phase11_reports import reports, saved  # noqa: F401
from test_v3_orch_support import drain, v3  # noqa: F401


def facts(*turns):
    case = dict(id="one", status="closed", conversation_mode="closed", fraud_assessment="suspected")
    messages = [dict(case_id="one", id=i, role="scammer", text=t) for i, t in enumerate(turns, 1)]
    intel = [dict(case_id="one", kind=c.kind, value=c.value, source=c.source, message_id=m["id"])
             for m in messages for c in extract(m["text"])]
    records = build_records(case, messages, intel)
    return assess(case, messages, records, None, [])[1]


@pytest.mark.parametrize("line, expected", [
    ("They demanded ₹2,500 and promised ₹70,000.", ["requested", "reward"]),
    ("I paid ₹295 and they asked for another ₹500.", ["reported_paid", "requested"]),
    ("They sent me ₹500.", ["unverified"]),
    ("I sent an invoice for ₹290.", ["unverified"]),
    ("I sent EUR 14 and ₹190.", ["reported_paid", "reported_paid"]),
    ("I paid ₹490 and the transfer was reversed.", ["reversed"]),
    ("I tried to send ₹680 but it failed.", ["failed"]),
    ("Maine ₹200 nahi bheje.", ["negated"]),
    ("मेरे खाते से ₹950 कट गए।", ["reported_paid"]),
])
def test_role_on_each_expression(line, expected):
    rows = facts(line)["financial"]
    assert [r["role"] for r in rows] == expected
    assert all(r["message_id"] == 1 and line[slice(*r["span"])] for r in rows)


def test_correction_preserves_provenance_without_republishing_old_amount():
    data = facts("They asked for ₹5,000.", "Actually, the fee was ₹500.")
    assert data["totals"] == {"requested": {"INR": 500}}
    assert "5000" not in str(data)
    assert data["financial_history"] == [
        {"message_id": 1, "span": [15, 21], "role": "superseded", "correction_message_ids": [2]}]
    assert facts("Pay ₹510.", "Ignore the previous amount, use ₹150.")["totals"] == {"requested": {"INR": 150}}
    assert facts("Pay ₹510.", "I withdraw that fee.")["totals"] == {}


def test_status_correction_without_amount_does_not_assert_loss():
    data = facts("I transferred ₹2,000.", "No, sorry, it failed.")
    assert data["totals"] == {}
    row, = data["financial"]
    assert (row["role"], row["message_id"], row["correction_message_ids"]) == ("failed", 1, [2])
    assert facts("I paid ₹570.", "Correction, ₹750.")["totals"] == {}


async def test_written_alternative_attestation_never_revives_discarded_address(reports):
    rt, _ = reports
    old, active = "demolilac@upi", "demoelm@upi"
    cid, mid = await seed(rt.store, "sms", f"I typed {old} by mistake, use {active} instead.")
    for value in (old, active):
        await rt.store.add_intel(cid, "upi", value, mid)
    peer, _ = await seed(rt.store, "api", "Fee.", old)
    for decision in ("confirmed", "rejected", "corrected", "cleared"):
        action = EvidenceReviewIn(kind="upi", value=old, decision=decision,
                                  corrected_value=active if decision == "corrected" else None)
        await review_evidence_item(cid, action)
        state = await case_detail(cid)
        earlier = next(r for r in state["evidence_records"] if r["value"] == old)
        assert earlier["transcription_only"] and earlier["category"] == "rejected" and not earlier["suspect"]
        assert not state["related"] and not (await case_detail(peer))["related"]
    assert len(state["item_reviews"]) == 4
    await rt.store.update_case(cid, status="closed")
    await write_case_report(cid)
    item = await saved(cid)
    assert old not in str(item) and active in str(item)


async def test_new_source_is_independent_of_previous_confirmation(reports):
    rt, _ = reports
    address = "demohazel@upi"
    cid, first = await seed(rt.store, "sms", "Pay.", address)
    action = EvidenceReviewIn(kind="upi", value=address, decision="confirmed")
    await review_evidence_item(cid, action)
    await rt.store.add_message(cid, "persona", "Ignore the handle.")
    await rt.store.add_message(cid, "scammer", "The note said 'Ignore the handle.'")
    rec, = (await case_detail(cid))["evidence_records"]
    assert rec["category"] == "human_reviewed"
    await rt.store.add_message(cid, "scammer", "Ignore that UPI ID.")
    with pytest.raises(HTTPException) as exc:
        await review_evidence_item(cid, action)
    assert exc.value.status_code == 422
    last = await rt.store.add_message(cid, "scammer", "I checked, use " + address)
    rec, = (await case_detail(cid))["evidence_records"]
    assert rec["message_id"] == last and rec["category"] == "observed" and not rec["review"]
    result = await review_evidence_item(cid, action.model_copy(update={"source_message_id": last}))
    assert [r["source_message_id"] for r in result["item_reviews"]] == [first, last]


async def test_summary_persistence_failure_has_no_sse_success_and_recovers(reports, monkeypatch):
    rt, _ = reports
    cid, _ = await seed(rt.store, "api", "Pay ₹730.")
    await rt.store.update_case(cid, status="closed")
    original = rt.store.add_event
    queue = rt.bus.subscribe()

    async def drop_summary(event):
        if event.type == "case.summary" and event.data.get("report"):
            raise OSError("simulated report write failure")
        return await original(event)

    with monkeypatch.context() as patch:
        patch.setattr(rt.store, "add_event", drop_summary)
        assert not await write_case_report(cid)
    while not queue.empty():
        event = queue.get_nowait()
        assert event.type != "case.summary" or not event.data.get("report")
    assert (await case_detail(cid))["report_state"]["status"] != "available"
    rt.bus.report_refresh.recover()
    await drain()
    assert (await saved(cid))["generated_by"] == "deterministic"


async def test_missing_network_event_does_not_drop_committed_review_refresh(reports, monkeypatch):
    rt, _ = reports
    cid, _ = await seed(rt.store, "api", "Fee.", "demoacorn@upi")
    await rt.store.update_case(cid, status="closed")
    await write_case_report(cid)
    original = rt.store.add_event

    async def drop_invalidation(event):
        if event.type == "network.invalidated":
            raise OSError("simulated secondary event write failure")
        return await original(event)

    monkeypatch.setattr(rt.store, "add_event", drop_invalidation)
    await review_evidence_item(cid, EvidenceReviewIn(kind="upi", value="demoacorn@upi", decision="rejected"))
    await drain()
    current = await saved(cid)
    assert current["version"] == 2 and "demoacorn@upi" not in str(current)


def test_withdrawn_fee_does_not_return_when_building_persona_memory():
    from app.persona.conversation import build_state, rolling_summary
    messages = [{"role": "scammer", "text": line}
                for line in ["Pay ₹207.", "I withdraw the fee.", "Yes."]]
    state = build_state(messages, ["amount: INR 207"])
    assert "INR 207" not in state.known["amount"]
    assert "amount: INR 207" not in (rolling_summary(messages, window=1) or {}).get("details_given", [])


async def test_first_person_link_retraction_removes_both_directions_after_confirmation(reports):
    rt, _ = reports
    url = "https://mango.example/tea"
    first, mid = await seed(rt.store, "sms", f"Visit {url}")
    other, peer = await seed(rt.store, "api", f"Look here {url}")
    for cid, source in [(first, mid), (other, peer)]:
        await rt.store.add_intel(cid, "url", url, source)
    await review_evidence_item(first, EvidenceReviewIn(kind="url", value=url, decision="confirmed"))
    assert (await case_detail(first))["related"]
    await rt.store.add_message(first, "scammer", "He said 'लिंक वापस लेता हूँ।'")
    assert (await case_detail(other))["related"]
    await rt.store.add_message(first, "scammer", "वह कड़ी गलती से दी थी, उसे वापस ले रहा हूँ।")
    rec, = (await case_detail(first))["evidence_records"]
    assert rec["category"] == "rejected" and rec["message_id"] == mid
    assert not rec["suspect"] and not rec["confirmable"]
    assert not (await case_detail(first))["related"] and not (await case_detail(other))["related"]
    await rt.store.update_case(first, status="closed")
    await write_case_report(first)
    assert url not in str(await saved(first))


def test_address_withdrawal_needs_a_unique_referent_and_own_voice():
    from app.extraction.spoken import analyse_transcript

    def states(*messages):
        return [item.status for item in analyse_transcript(
            [dict(text=text, id=n) for n, text in enumerate(messages)])]

    url = "https://peach.example/b"
    assert states(url, "Jo pata diya tha use waapas leta hoon") == ["rejected"]
    assert states(url, "पहला पता वापस लेती हूँ।") == ["rejected"]
    for line in ("Mujhe pata hai main paise wapas leti hu.", "मुझे पता है पैसे वापस लेने हैं।",
                 "He said 'लिंक वापस लेता हूँ।'", "पिछली कड़ी के पन्ने पर गलती है।", "Link wapas nahi le raha hun"):
        assert states(url, line) == ["observed"]
    assert states(url + " https://kiwi.example/aa", "पता वापस लेता हूँ") == ["observed", "observed"]
