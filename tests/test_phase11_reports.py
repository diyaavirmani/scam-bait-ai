"""SQLite, persisted events and immutable report files. Only model calls are scripted."""
import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from app import orchestrator as orch, report
from app.events import Bus
from app.models import Event
from app.providers import ProviderError
from app.report.analytics import assess
from app.report import write_case_report
from app.web.api import EvidenceReviewIn, case_detail, review_evidence_item
from test_phase9 import seed
from test_v3_orch_support import drain, new_case, v3  # noqa: F401


@pytest.fixture
async def reports(v3, monkeypatch):
    monkeypatch.setattr(report, "write_case_report", write_case_report)
    return v3


async def saved(cid):
    detail = await case_detail(cid)
    state = detail["report_state"]
    assert state["status"] == "available"
    item = state["report"]
    assert item["input_revision"] == state["revision"]
    assert item["analytics"] == detail["analytics"]
    assert item["checklist"] == detail["checklist"] and item["participant"] == detail["participant"]
    file = [e for e in detail["evidence"] if e["kind"] == "report"][-1]
    body = Path(file["path"]).read_bytes()
    assert hashlib.sha256(body).hexdigest() == file["sha256"]
    assert json.loads(body) == item
    return item


def test_financial_roles_are_per_mention_with_sender_spans():
    case = dict(id="a", status="closed", conversation_mode="closed", victim_report=True)
    text = ("Balance ₹10,000. Pay ₹499 as a fee to win ₹5 lakh. Promised return ₹2,500. "
            "I tried to send ₹150. I paid Rs. 80.55. I never sent ₹90. ₹100 transfer failed. "
            "They said 'I paid ₹820'.")
    sender = dict(case_id="a", id=3, role="scammer", text=text)
    messages = [sender, dict(sender, id=4, role="persona", text="I sent ₹800."),
                dict(sender, id=5, case_id="other", text="Pay ₹700.")]
    _, facts = assess(case, messages, [], None, [{"case_id": "other"}])
    assert not facts["related"]
    rows = facts["financial"]
    assert [(r["role"], text[slice(*r["span"])]) for r in rows] == [
        ("balance", "₹10,000"), ("requested", "₹499"), ("reward", "₹5 lakh"),
        ("return", "₹2,500"), ("attempted", "₹150"), ("reported_paid", "Rs. 80.55"),
        ("negated", "₹90"), ("failed", "₹100"), ("unverified", "₹820")]
    assert all(r["message_id"] == 3 and not r["corrected"] for r in rows)
    assert "total" not in facts


@pytest.mark.parametrize(("text", "role"), [
    ("I tried to pay ₹500 but the transfer failed.", "failed"),
    ("I might have paid ₹500.", "unverified"),
    ("I did not pay ₹500.", "negated"),
    ("Maine ₹500 nahi bheje.", "negated"),
    ("मैंने ₹500 भेज दिए।", "reported_paid"),
    ("मुझे ₹500 भेजने के लिए कहा गया।", "requested"),
])
def test_financial_context(text, role):
    case = dict(id="a", status="closed", conversation_mode="closed")
    messages = [dict(id=1, role="scammer", text=text)]
    plan, facts = assess(case, messages, [], {"intent": "suspected_fraud_attempt", "message_id": 1}, [])
    row, = facts["financial"]
    assert row["role"] == role
    objective = next(o for o in plan["objectives"] if o["id"] == "financial_demand")
    assert (objective["status"] == "established") is (role == "requested")


async def test_assistance_keeps_request_and_corrects_payment_without_attribution(reports):
    rt, sc = reports
    cid = await new_case(rt, "api", "local:help")
    for line in ("I received a suspicious job offer.", "They want a registration fee of ₹5,000.",
                 "Actually it was ₹500.", "Is this genuine?", "I already paid ₹500.",
                 "No, the payment failed."):
        await orch.handle_message(cid, "api", line)
    await orch.finish_investigation(cid)
    await drain()
    item = await saved(cid)
    assert not sc.calls["report"] and item["victim_assistance"]
    assert not item["identifier_roles"] and not item["suspect_identifiers"]
    facts = item["analytics"]
    assert len(facts["intent_history"]) >= 3 and not facts["related"]
    request, failed = facts["financial"]
    assert (request["role"], request["value"], request["corrected"]) == ("requested", "INR 500", True)
    assert (failed["role"], failed["value"], failed["corrected"]) == ("failed", "INR 500", True)
    assert failed["correction_message_ids"] == [item["participant"]["transaction_message_id"]]
    assert "INR 5000" not in str(item)


async def test_closed_review_refreshes_each_side_of_a_split_once(reports):
    rt, sc = reports
    a, _ = await seed(rt.store, "api", "Pay now.", "first@okaxis")
    b, _ = await seed(rt.store, "sms", "The fee is due.", "first@okaxis", "last@okaxis")
    c, _ = await seed(rt.store, "telegram", "Renew.", "last@okaxis")
    other, _ = await seed(rt.store, "api", "Hello.", "another@okaxis")
    for cid in (a, b, c, other):
        await rt.store.update_case(cid, status="closed")
        await write_case_report(cid)
    assert len((await saved(a))["analytics"]["related"]) == 2
    decision = EvidenceReviewIn(kind="upi", value="first@okaxis", decision="rejected")
    await asyncio.gather(*(review_evidence_item(b, decision) for _ in range(3)))
    await drain()
    for cid, expected in ((a, []), (b, [c]), (c, [b]), (other, [])):
        item = await saved(cid)
        assert item["version"] == (1 if cid == other else 2)
        assert [r["case_id"] for r in item["analytics"]["related"]] == expected
    item = await saved(b)
    assert "first@okaxis" not in str(item)
    assert item["analytics"]["evidence"]["rejected"] == 1
    await review_evidence_item(b, decision.model_copy(update={"decision": "confirmed"}))
    await drain()
    assert (await saved(b))["analytics"]["evidence"]["human_reviewed"] == 1
    assert (await saved(a))["version"] == (await saved(c))["version"] == 3
    assert sc.calls["report"] == 4


async def test_script_change_is_a_lead_and_review_removes_it_without_a_model(reports):
    rt, sc = reports
    script = "Complete the remote employment screening by sending a refundable deposit to activate your application."
    first, _ = await seed(rt.store, "api", script)
    await rt.store.update_case(first, status="closed")
    await write_case_report(first)
    other, mid = await seed(rt.store, "sms", script)
    await rt.bus.emit(Event(type="message.received", case_id=other, channel="sms",
                            data={"role": "scammer", "message_id": mid}))
    await drain()
    second = await saved(first)
    lead, = second["analytics"]["related"]
    assert second["version"] == 2 and lead["relationship"] == "similar" and not lead["network"]
    assert "identity" in str(second["key_points"])
    await orch.apply_review(other, "not_scam")
    await drain()
    third = await saved(first)
    assert third["version"] == 3 and not third["analytics"]["related"]
    await orch.apply_review(first, "needs_more_info")
    await drain()
    assert (await saved(first))["version"] == 4 and sc.calls["report"] == 1


async def test_restart_recovers_interrupted_generation_without_provider_or_duplicate(reports):
    rt, sc = reports
    cid, _ = await seed(rt.store, "api", "Pay ₹700.")
    await rt.store.update_case(cid, status="closed")
    await rt.bus.emit(Event(type="case.summary", case_id=cid, channel="api", data={"report_status": "generating"}))
    await rt.store.close()
    await rt.store.init()
    rt.bus = Bus(rt.store)
    for _ in range(2):
        rt.bus.report_refresh.recover()
        await drain()
        item = await saved(cid)
        assert item["version"] == 1 and item["generated_by"] == "deterministic"
    assert not sc.calls["report"]


@pytest.mark.parametrize("mode", ["cold", "unavailable", "outage", "timeout", "secondary_missing"])
async def test_closed_provider_failure_saves_local_facts(reports, monkeypatch, mode):
    rt, _ = reports
    cid, _ = await seed(rt.store, "api", "Pay ₹700.")
    await rt.store.update_case(cid, status="closed")

    async def unavailable(**kwargs):
        if mode == "timeout":
            raise TimeoutError("sensitive provider detail")
        raise ProviderError("outage" if mode == "secondary_missing" else mode, "sensitive provider detail")

    if mode == "cold":
        rt.cerebras = None
    else:
        monkeypatch.setattr(rt.cerebras, "chat_json", unavailable)
        if mode != "secondary_missing":
            monkeypatch.setattr(rt.openai, "responses_json", unavailable, raising=False)
    await write_case_report(cid)
    item = await saved(cid)
    assert item["generated_by"] == "deterministic" and item["fallback_reason"]
    assert item["analytics"]["financial"][0]["value"] == "INR 700"
    assert "sensitive provider" not in str(item)


async def test_real_file_failure_remains_retryable(reports):
    rt, _ = reports
    cid, _ = await seed(rt.store, "api", "Pay ₹700.")
    await rt.store.update_case(cid, status="closed")
    path = Path("out/reports") / cid
    path.parent.mkdir(parents=True)
    path.write_text("occupied")
    assert await write_case_report(cid) == {}
    state = (await case_detail(cid))["report_state"]
    assert state["status"] == "failed" and not state["report"] and not state["fallback"]
    path.unlink()
    await write_case_report(cid)
    assert (await saved(cid))["version"] == 1


async def test_reviewer_correction_changes_revision_but_timing_and_replays_do_not(reports, monkeypatch):
    from app.web import export
    from test_v3_evidence_integrity import _pdf_text

    rt, sc = reports
    cid, mid = await seed(rt.store, "api", "Pay ₹500. The fee is ₹350.")
    for value in ("INR 500", "INR 350"):
        await rt.store.add_intel(cid, "amount", value, mid, role="requested_amount")
    await rt.store.update_case(cid, status="closed")
    await write_case_report(cid)
    await review_evidence_item(cid, EvidenceReviewIn(
        kind="amount", value="INR 500", decision="corrected", corrected_value="INR 350"))
    await drain()
    item = await saved(cid)
    current, = item["analytics"]["financial"]
    assert current["value"] == "INR 350" and current["correction_message_ids"] == [mid]
    assert "INR 500" not in str(item)
    monkeypatch.setattr(export, "_find_font", lambda: None)
    pack = await export.build_pack(cid)
    pdf = _pdf_text(export.render_pdf(pack, "a" * 64, "b" * 64))
    assert "Corrections made by a reviewer" in pdf and "Corrections made by the sender" not in pdf
    assert any("reviewer selected" in export.history_text(row) for row in pack["records"])
    await rt.bus.emit(Event(type="metrics.speed", case_id=cid, channel="api", data={"ms": 78}))
    await rt.bus.emit(Event(type="network.invalidated", case_id=cid, channel="api"))
    await drain()
    assert (await saved(cid))["version"] == 2 and sc.calls["report"] == 1


async def test_inflight_model_cannot_restore_a_rejected_identifier(reports):
    rt, sc = reports
    cid, _ = await seed(rt.store, "api", "Pay now.", "first@okaxis")
    await rt.store.update_case(cid, status="closed")
    gate = sc.gates["report"] = asyncio.Event()
    pending = asyncio.create_task(write_case_report(cid))
    try:
        async with asyncio.timeout(5):
            while not sc.calls["report"]:
                await asyncio.sleep(0.01)
        await review_evidence_item(cid, EvidenceReviewIn(kind="upi", value="first@okaxis", decision="rejected"))
        await drain()
    finally:
        gate.set()
        await pending
    item = await saved(cid)
    assert item["version"] == sc.calls["report"] == 1
    assert item["generated_by"] == "deterministic" and "first@okaxis" not in str(item)

def test_possible_account_compromise_is_not_a_reported_financial_loss():
    from app.report import deterministic_report
    from app.web.export import incident_details

    case = dict(id="account", victim_report=True, assistance_kind="reported_loss")
    for text in (deterministic_report(case, [])["summary"], incident_details(case, [], 1)):
        assert "possible harm" in text and "reported a loss" not in text
