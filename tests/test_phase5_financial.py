"""Equivalent monetary evidence via signed webhooks, final voice text and scripted providers."""
import asyncio
import csv
from pathlib import Path

from twilio.request_validator import RequestValidator

from app import orchestrator
from app.channels import sms, telegram
from app.voice import state
from app.web import export
from app.web.api import case_detail
from test_b_telegram import SECRET, _update
from test_phase5_integrated import bot  # noqa: F401
from test_phase5_sms import ACCOUNT, SENDER, TO, URL, messaging  # noqa: F401
from test_v3_evidence_integrity import _pdf_text
from test_v3_orch_support import drain, v3  # noqa: F401


async def test_corrected_fee_matches_source_report_csv_and_pdf_on_all_channels(messaging, bot, monkeypatch):
    rt, sc, receive, sent, client = messaging
    monkeypatch.setattr(export, "_find_font", lambda: None)  # read the actual PDF page streams
    call_sid = "CA" + "5" * 32

    async def voice(path, **fields):
        form = {"AccountSid": ACCOUNT, "CallSid": call_sid, "From": SENDER, "To": TO, **fields}
        signature = RequestValidator(rt.settings.twilio_auth_token).compute_signature(URL + path, form)
        return await client.post(path, data=form, headers={"X-Twilio-Signature": signature})

    async def telegram_text(index, text):
        response = await client.post("/telegram/webhook", json=_update(index, chat_id=77, text=text),
                                     headers={"X-Telegram-Bot-Api-Secret-Token": SECRET})
        assert response.status_code == 200
        await telegram.drain()

    assert "<Connect>" in (await voice("/voice/incoming")).text
    call_id = state.get_call(call_sid).case_id
    await telegram_text(1, "/start")
    inputs = {
        "sms": ("₹2,50,000", "Rs. 849.50"),
        "telegram": ("२.५ लाख रुपये", "₹849.50"),
        "call": ("2.5 lakh rupees", "849.50 rupees"),
    }
    for i, template in enumerate(("Pay {} as a processing fee.", "Correction: pay {} as the fee.")):
        text = {channel: template.format(forms[i]) for channel, forms in inputs.items()}
        assert (await receive(i + 1, text["sms"])).status_code == 200
        await telegram_text(i + 2, text["telegram"])
        await orchestrator.handle_call_transcript(call_id, "caller", text["call"], True)
        await sms.drain()
        await drain()
    assert (await receive(3, "STOP")).status_code == 200
    await asyncio.gather(telegram_text(4, "/stop"), sms.drain())
    assert (await voice("/voice/status", CallStatus="completed")).status_code == 204
    await drain()

    cases = await rt.store.list_cases()
    assert len(cases) == sc.calls["report"] == 3 and {case["channel"] for case in cases} == set(inputs)
    assert len(sent) == 2 and len(bot) == 3  # /start and two replies, no /stop follow-up
    for case in cases:
        cid, channel = case["id"], case["channel"]
        detail = await case_detail(cid)
        assert case["status"] == "closed" and case["fraud_assessment"] == "suspected"
        messages = [m for m in detail["messages"] if m["role"] == "scammer"]
        old, current = [r for r in detail["evidence_records"] if r["kind"] == "amount"]
        assert old["category"] == "rejected" and not old["suspect"]
        assert current["category"] == "corrected" and current["suspect"]
        assert old["superseded_by"] == "INR 849.50"
        for record, message, expression in zip((old, current), messages, inputs[channel], strict=True):
            source, = record["sources"]
            assert source["case_id"] == cid and source["message_id"] == message["id"]
            assert message["text"][slice(*source["span"])] == expression
            assert record["role"] == "requested_amount"

        report = detail["report_state"]["report"]
        amount, = [i for i in report["identifier_roles"] if i["kind"] == "amount"]
        assert (amount["value"], amount["role"], amount["message_id"]) == (
            "INR 849.50", "requested_amount", messages[1]["id"])
        package = await export.evidence_package(cid)
        assert package["report_state"] == "available" and package["report_version"] == 1
        assert package["revision"] == report["input_revision"]
        with Path(package["files"]["csv"]["path"]).open(encoding="utf8", newline="") as stream:
            rows = [r for r in csv.DictReader(stream) if r["intel_kind"] == "amount"]
        assert [(r["intel_value"], r["evidence_category"]) for r in rows] == [
            ("INR 250000", "rejected"), ("INR 849.50", "corrected")]
        for row, message in zip(rows, messages, strict=True):
            assert row["case_id"] == cid and row["channel"] == channel
            assert row["intel_source_message"] == message["text"] and row["intel_role"] == "requested_amount"
            assert f"case {cid} message {message['id']} " in row["evidence_reference"]
            assert row["package_id"] == package["package_id"]
        pdf = _pdf_text(Path(package["files"]["pdf"]["path"]).read_bytes())
        assert package["package_id"] in pdf and cid in pdf
        assert "Corrections made by the sender" in pdf and f"message {messages[1]['id']}" in pdf
        assert "INR 250000" in pdf and "INR 849.50" in pdf and "amount asked for" in pdf
