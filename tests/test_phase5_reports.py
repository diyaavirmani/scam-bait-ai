"""Channel facts in immutable reports and up-to-date evidence packages. Real SQLite, synthetic traffic."""
import csv
import json
from pathlib import Path

import pytest

from app import orchestrator as orch, report
from app.channels import sms
from app.models import Event
from app.report import write_case_report
from app.web import export
from test_phase5_sms import SENDER, URL, messaging, sid  # noqa: F401
from test_v3_evidence_integrity import _pdf_text
from test_v3_orch_support import drain, new_case, v3  # noqa: F401


@pytest.fixture(autouse=True)
def reporting(v3, monkeypatch):
    # Use the real background report pipeline with the scripted model. Read the generated PDF's text.
    monkeypatch.setattr(report, "write_case_report", write_case_report)
    monkeypatch.setattr(export, "_find_font", lambda: None)


async def exported(cid):
    manifest = await export.evidence_package(cid)
    files = manifest["files"]
    rows = list(csv.DictReader(Path(files["csv"]["path"]).read_text("utf8").splitlines(keepends=True)))
    assert rows and all(r["package_id"] == manifest["package_id"] for r in rows)
    text = _pdf_text(Path(files["pdf"]["path"]).read_bytes())
    assert manifest["package_id"] in text
    return manifest, rows[0], text


async def test_sms_callback_after_restart_changes_package_once_without_regenerating(messaging):
    rt, sc, receive, sent, _ = messaging
    for i, text in enumerate(("Pay to UPI demo.sender@okaxis", "Please reply", "Bye."), 1):
        assert (await receive(i, text)).status_code == 200
        await sms.drain()
    await drain()
    case, = await rt.store.list_cases()
    cid = case["id"]
    first, row, pdf = await exported(cid)
    assert first["report_state"] == "available" and first["report_version"] == 1
    assert (row["incoming"], row["outgoing"], row["accepted"], row["delivered"]) == ("3", "2", "2", "0")
    assert row["estimated_segments"] == row["reported_segments"] == "2"
    assert "SMS accepted by provider 2" in pdf and "Delivery confirmed 0" in pdf
    path = Path("out/reports") / cid / "report_v1.json"
    saved = json.loads(path.read_text())
    assert saved["case_id"] == cid and saved["channel"] == "sms"
    assert saved["completion_reason"] == row["completion_reason"] == case["completion_reason"]
    assert saved["created_at"] == case["created_at"] and saved["completed_at"] == case["completed_at"]
    assert saved["communication_stats"] == first["communication_stats"]
    assert saved["identifier_roles"][0]["source"] == "regex"
    assert row["report_risk"] == saved["risk"] and row["report_summary"] == saved["summary"]

    orch.reset_state()
    await rt.store.close()
    await rt.store.init()
    await sms.recover()
    await orch.finish_text(cid, "sms", "sms_opt_out")
    for i, status in enumerate(("delivered", "undelivered"), 1):
        callback = sent[i - 1][2].removeprefix(URL)
        response = await receive(1000 + i, path=callback, MessageStatus=status, NumSegments=str(i))
        assert response.status_code == 204
    await drain()
    latest, row, pdf = await exported(cid)
    assert latest["package_id"] != first["package_id"] and latest["revision"] == first["revision"]
    assert (row["accepted"], row["delivered"], row["failed"]) == ("2", "1", "1")
    assert row["estimated_segments"] == "2" and row["reported_segments"] == "3"
    assert "Provider-reported SMS segments 3" in pdf and "provider reported non-delivery" in pdf
    assert all(value not in pdf + str(row) + str(saved) for value in (SENDER, sid(1001), callback))
    await receive(1002, path=callback, MessageStatus="undelivered", NumSegments="2")
    assert latest == await export.evidence_package(cid)
    assert json.loads(path.read_text()) == saved and sc.calls["report"] == 1
    assert latest["report_state"] == "available" and latest["report"]["versions"] == [1]


async def test_telegram_counts_submissions_only_once_and_preserves_assistance(v3):
    rt, sc = v3
    cid = await new_case(rt, "telegram", "tg:example")
    await rt.store.update_case(cid, victim_report=1, assistance_kind="reported_loss")
    await rt.store.add_message(cid, "scammer", "I lost money")
    for status in ("accepted", "failed", "unknown", "sent"):
        mid = await rt.store.add_message(cid, "persona", "Guidance", delivery="pending")
        await orch.record_delivery(cid, "telegram", mid, "submitted")
        await orch.record_delivery(cid, "telegram", mid, status)
    await orch.finish_text(cid, "telegram", "telegram_stop")
    await drain()
    manifest, row, pdf = await exported(cid)
    assert (row["incoming"], row["outgoing"], row["accepted"], row["failed"], row["unknown"]) == (
        "1", "4", "2", "1", "1")
    assert row["delivered"] == row["reported_segments"] == ""
    assert "Telegram accepted 2" in pdf and "No delivery or read receipts" in pdf
    assert "was given" not in pdf and not manifest["suspect_report"] and not sc.calls["report"]


async def test_voice_duration_and_playback_come_from_provider_observations(v3):
    rt, sc = v3
    cid = await new_case(rt)
    await rt.store.add_message(cid, "scammer", "Hello")
    await rt.store.add_message(cid, "persona", "Can you repeat that?", delivery="interrupted")
    await rt.bus.emit(Event(case_id=cid, channel="call", type="transcript.partial", data={"speaker": "caller"}))
    for seq, state in ((1, "queued"), (1, "played"), (1, "played"), (2, "interrupted"), (3, "cleared")):
        await rt.bus.emit(Event(case_id=cid, channel="call", type="persona.playback",
                                data={"response_seq": seq, "state": state}))
    await orch.end_call(cid)
    await drain()
    first, row, pdf = await exported(cid)
    assert row["duration_seconds"] == "" and "Call duration unavailable" in pdf
    assert (row["final_transcript_segments"], row["played"], row["interrupted"], row["cleared"]) == ("2", "1", "1", "1")
    assert row["playback_source"] == "persona.playback" and "playback interrupted" in pdf
    for _ in range(2):
        await rt.bus.emit(Event(case_id=cid, channel="call", type="call.status",
                                data={"status": "completed", "duration_seconds": 37}))
        await orch.end_call(cid)
    await drain()
    updated, row, pdf = await exported(cid)
    assert first["revision"] == updated["revision"] and first["package_id"] != updated["package_id"]
    assert row["duration_seconds"] == "37" and row["duration_source"] == "call.status"
    assert "Provider-reported call duration 37 s" in pdf and sc.calls["report"] == 1


async def test_imported_roles_do_not_imply_messages_were_sent(v3):
    rt, _ = v3
    cid = await new_case(rt, "api", "import:example")
    await rt.store.update_case(cid, imported=1)
    for role in ("scammer", "persona"):
        await rt.store.add_message(cid, role, "Example", provenance="imported")
    manifest, row, pdf = await exported(cid)
    assert row["incoming"] == row["outgoing"] == "0"
    assert row["imported_sender"] == row["imported_assistant"] == "1"
    assert row["returned"] == "" and "No messages exchanged" in pdf
    assert "delivery" not in manifest["communication_stats"]


async def test_sms_segment_receipt_alone_updates_the_package(messaging, monkeypatch):
    rt, sc, receive, sent, _ = messaging

    async def queued(destination, text, callback):
        sent.append((destination, text, callback))
        return {"status": "queued", "sid": sid(1001), "num_segments": "0"}, ""

    monkeypatch.setattr(sms, "_send", queued)
    await receive(1)
    await sms.drain()
    case, = await rt.store.list_cases()
    cid = case["id"]
    first, row, pdf = await exported(cid)
    assert row["reported_segments"] == "" and row["estimated_segments"] == "1"
    assert "Provider-reported SMS segments unavailable" in pdf
    await receive(1001, path=sent[0][2].removeprefix(URL), MessageStatus="queued", NumSegments="2")
    second, row, pdf = await exported(cid)
    assert first["package_id"] != second["package_id"] and first["revision"] == second["revision"]
    assert row["reported_segments"] == "2" and "Provider-reported SMS segments 2" in pdf
    assert row["delivered"] == "0" and not sc.calls["report"]


async def test_report_uses_latest_returned_reply_if_outcome_arrives_during_generation(v3):
    import asyncio
    from test_v3_voice_fakes import until
    rt, sc = v3
    cid = await new_case(rt, "api", "api:test")
    await rt.store.add_message(cid, "scammer", "Hello")
    mid = await rt.store.add_message(cid, "persona", "Hello there", delivery="pending")
    gate = sc.gates["report"] = asyncio.Event()
    await orch.finish_investigation(cid)
    try:
        await until(lambda: sc.calls["report"] == 1)
        await orch.record_delivery(cid, "api", mid, "returned")
    finally:
        gate.set()
    await drain()
    pack = await export.build_pack(cid)
    assert pack["report"]["communication_stats"] == pack["communication_stats"]
    assert pack["communication_stats"]["returned"] == 1 and not pack["communication_stats"]["pending"]
    assert pack["report_status"] == "available" and sc.calls["report"] == 1


def test_incident_does_not_assert_payment_or_identity_without_evidence():
    from app.web.export import incident_details
    details = incident_details({"id": "c_example", "channel": "sms", "verdict": "scam",
                                "fraud_assessment": "suspected"}, [], 2)
    assert "Provisional" in details and len(details) >= 200
    assert "decoy" not in details and "No money was paid" not in details
