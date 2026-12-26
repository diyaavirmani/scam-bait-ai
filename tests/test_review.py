"""Review P1: human review workflow. A person's decision is recorded, applied to the case, beats later automatic
verdicts, and changes the evidence package (which names the reviewer and the decision)."""
from __future__ import annotations

import csv
import io
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

import app.detection.ensemble as ensemble
import app.orchestrator as orch
import app.web as web
from app.models import FinalVerdict
from test_a2_fakes import a2_cleanup, install  # noqa: F401
from test_a2_orchestrator import _drain, _new_case, fakes, persona_handler  # noqa: F401

pytestmark = pytest.mark.usefixtures("a2_cleanup")

OPENING = ["Hello sir, I am from the SEBI desk, you won a trading bonus.", "Pay the fee to claim it today."]


@pytest.fixture
def unknown_detector(monkeypatch):
    async def detect(window, case_id, on_fast=None):
        return FinalVerdict(verdict="unknown", stage="final", decided_by="none")
    monkeypatch.setattr(ensemble, "detect_opening", detect)


def _client():
    a = FastAPI()
    a.include_router(web.router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=a), base_url="http://test")


async def test_confirming_an_undecided_case_starts_the_persona(tmp_path, fakes, unknown_detector, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    r = await orch.handle_message(cid, "api", OPENING[0])
    assert r.mode == "neutral" and (await rt.store.get_case(cid))["verdict"] == "unknown"
    async with _client() as c:
        before = (await c.get(f"/api/v1/cases/{cid}/evidence-package")).json()
        assert before["review_status"] == "unreviewed"
        res = await c.post(f"/api/v1/cases/{cid}/review",
                           json={"decision": "confirmed_scam", "note": "fee for a prize", "reviewer": "analyst 1"})
        assert res.status_code == 200 and res.json()["case"]["verdict"] == "scam"
        assert res.json()["case"]["review_status"] == "confirmed_scam"
        r = await orch.handle_message(cid, "api", OPENING[1])
        assert r.mode == "bait" and r.verdict == "scam"
        after = (await c.get(f"/api/v1/cases/{cid}/evidence-package")).json()
        assert after["package_id"] != before["package_id"] and after["review_status"] == "confirmed_scam"
        assert "analyst 1" in after["review"]
        detail = (await c.get(f"/api/v1/cases/{cid}")).json()
        assert [x["decision"] for x in detail["reviews"]] == ["confirmed_scam"]
        csv_text = (await c.get(f"/api/v1/cases/{cid}/export.csv")).text
        row = next(csv.DictReader(io.StringIO(csv_text)))
        assert row["human_review"].startswith("confirmed scam by analyst 1")
    events = [e for e in rt.bus.events if e.type == "case.reviewed"]
    assert events and events[0].data["decision"] == "confirmed_scam" and events[0].data["reviewer"] == "analyst 1"


async def test_not_scam_review_closes_and_no_detector_overturns_it(tmp_path, fakes, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    for t in OPENING:
        await orch.handle_message(cid, "api", t)
    assert (await rt.store.get_case(cid))["verdict"] == "scam"
    await orch.apply_review(cid, "not_scam", "my own bank's real offer", "analyst 2")
    await _drain()
    case = await rt.store.get_case(cid)
    assert case["verdict"] == "not_scam" and case["status"] == "closed" and case["review_status"] == "not_scam"
    assert fakes["report"] == [cid]
    # a late automatic scam verdict (a call batch, a slow Decisions check) does not turn it back
    st = await orch._state(cid, "api")
    await orch._confirm(st, FinalVerdict(verdict="scam", stage="final", scam_type="investment_trading"))
    assert (await rt.store.get_case(cid))["verdict"] == "not_scam"
    async with _client() as c:
        m = (await c.get(f"/api/v1/cases/{cid}/evidence-package")).json()
        assert m["suspect_report"] is False and m["review_status"] == "not_scam"
        pdf = Path(next(e["path"] for e in await rt.store.list_evidence(cid) if e["kind"] == "pdf")).read_bytes()
        assert pdf.startswith(b"%PDF")


async def test_confirmed_scam_is_not_closed_as_legitimate_by_a_recheck(tmp_path, fakes, monkeypatch):
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    for t in OPENING:
        await orch.handle_message(cid, "api", t)
    await orch.apply_review(cid, "confirmed_scam", "", "")

    async def legit_recheck(window, case_id):
        return FinalVerdict(verdict="not_scam", stage="final", decided_by="decisions")
    monkeypatch.setattr(ensemble, "recheck", legit_recheck)
    st = await orch._state(cid, "api")
    st.still_scam_false = True
    orch._schedule_recheck(st)
    await _drain()
    assert st.legit_close is False
    await orch.handle_message(cid, "api", "Did you pay yet?")
    assert (await rt.store.get_case(cid))["status"] == "engaged"


async def test_needs_more_info_only_records(tmp_path, fakes, unknown_detector):
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    await orch.handle_message(cid, "api", OPENING[0])
    await orch.apply_review(cid, "needs_more_info", "wait for the next message", "")
    case = await rt.store.get_case(cid)
    assert case["verdict"] == "unknown" and case["status"] != "closed" and case["review_status"] == "needs_more_info"


async def test_review_input_is_checked(tmp_path, fakes):
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    async with _client() as c:
        assert (await c.post(f"/api/v1/cases/{cid}/review", json={"decision": "maybe"})).status_code == 422
        assert (await c.post("/api/v1/cases/c_ffffffffffff/review", json={"decision": "not_scam"})).status_code == 404
        long_note = {"decision": "not_scam", "note": "x" * 2001}
        assert (await c.post(f"/api/v1/cases/{cid}/review", json=long_note)).status_code == 422
    assert await rt.store.list_reviews(cid) == []


async def test_one_identifier_can_be_rejected_over_http(tmp_path, fakes, monkeypatch):
    """POST /api/v1/cases/{id}/evidence/review: a rejected identifier leaves the suspect fields of the next package;
    an identifier the case does not have, or an unknown decision, is refused."""
    monkeypatch.chdir(tmp_path)
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    mid = await rt.store.add_message(cid, "scammer", "Pay the fee to fraud.ring@okaxis or call +919000000001")
    await rt.store.add_intel(cid, "upi", "fraud.ring@okaxis", mid)
    await rt.store.add_intel(cid, "phone", "+919000000001", mid)
    await rt.store.update_case(cid, verdict="scam", fraud_assessment="suspected")
    async with _client() as c:
        bad = await c.post(f"/api/v1/cases/{cid}/evidence/review",
                           json={"kind": "upi", "value": "fraud.ring@okaxis", "decision": "maybe"})
        assert bad.status_code == 422
        missing = await c.post(f"/api/v1/cases/{cid}/evidence/review",
                               json={"kind": "upi", "value": "other@okaxis", "decision": "rejected"})
        assert missing.status_code == 404
        res = await c.post(f"/api/v1/cases/{cid}/evidence/review",
                           json={"kind": "phone", "value": "+91 90000 00001", "decision": "rejected",
                                 "reviewer": "analyst 2", "note": "the victim's own number"})
        assert res.status_code == 200 and res.json()["review"]["decision"] == "rejected"
        csv_text = (await c.get(f"/api/v1/cases/{cid}/export.csv")).text
        row = next(csv.DictReader(io.StringIO(csv_text)))
        assert row["suspect_upi"] == "fraud.ring@okaxis" and row["suspect_mobile"] == ""


async def test_an_identifier_review_writes_an_audit_record(tmp_path, fakes, monkeypatch):
    """Like a case review, a decision on one identifier leaves an audit_log record: who, which case, the decision and
    the kind; never the identifier value or the note (the audit log outlives the case)."""
    import json

    from app.privacy import list_audit
    monkeypatch.chdir(tmp_path)
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    mid = await rt.store.add_message(cid, "scammer", "Pay the fee or call +919000000001")
    await rt.store.add_intel(cid, "phone", "+919000000001", mid)
    async with _client() as c:
        res = await c.post(f"/api/v1/cases/{cid}/evidence/review",
                           json={"kind": "phone", "value": "+91 90000 00001", "decision": "rejected",
                                 "reviewer": "analyst 2", "note": "the victim's own number"})
        assert res.status_code == 200
        refused = await c.post(f"/api/v1/cases/{cid}/evidence/review",
                               json={"kind": "phone", "value": "+919000000002", "decision": "rejected"})
        assert refused.status_code == 404
    [row] = await list_audit(rt.store, cid)
    assert row["action"] == "evidence.reviewed" and row["actor"] == "analyst 2" and row["case_id"] == cid
    assert row["detail"] == {"decision": "rejected", "kind": "phone", "note_given": True,
                             "review_id": res.json()["review"]["id"]}
    dumped = json.dumps(row)
    assert "9000000001" not in dumped and "victim" not in dumped
