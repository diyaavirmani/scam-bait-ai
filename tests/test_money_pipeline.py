"""Synthetic INR demand through the real orchestrator, SQLite, report and exports."""
import json

from app.report import write_case_report
from app.web.export import build_pack
from test_v3_evidence_integrity import _latin_pdf_text, chat, csv_rows, env, persona_with  # noqa: F401


async def test_money_across_the_investigation(env, monkeypatch):
    runtime, client, _, holder = env
    text = "Transfer ₹2.5 lakh."
    holder["handler"] = persona_with(("amount", "INR 2"), ("amount", "INR 250000"))
    cid = await chat(runtime, "tg:money", text)
    rows = await runtime.store.list_intel(cid)
    assert {r["value"] for r in rows if r["grounded"]} == {"INR 250000"}
    case = (await client.get(f"/api/v1/cases/{cid}")).json()
    assert case["case"]["fraud_assessment"] == "suspected"
    money, = [r for r in case["intel"] if r["grounded"]]
    assert money["value"] == "INR 250000" and money["role"] == "requested_amount"
    assert money["message_id"] == case["messages"][0]["id"]
    event, = [e["data"] for e in case["events"] if e["type"] == "intel.extracted" and e["data"]["grounded"]]
    assert event["value"] == money["value"] and event["span"] == [9, 18]
    dashboard = (await client.get("/api/v1/dashboard")).json()
    assert [r["value"] for r in dashboard["intel"] if r["grounded"]] == ["INR 250000"]

    def fake_report(step, kw):
        assert step == "report"
        identifiers = json.loads(kw["messages"][-1]["content"])["validated_identifiers"]
        assert [i["value"] for i in identifiers] == ["INR 250000"]
        return {"summary": "Payment requested.", "suspect_identifiers": [
            {"kind": "amount", "value": "INR 2"}, {"kind": "amount", "value": "INR 250000"}]}

    holder["handler"] = fake_report
    report = await write_case_report(cid)
    assert [i["value"] for i in report["identifier_roles"]] == ["INR 250000"]
    assert [i["value"] for i in report["suspect_identifiers"]] == ["INR 250000"]
    pack = await build_pack(cid)
    record, = [r for r in pack["records"] if r["grounded"]]
    assert record["value"] == "INR 250000" and record["message_id"] == money["message_id"]
    assert record["sources"][0]["span"] == [9, 18]
    rows = await csv_rows(client, cid)
    assert [r["intel_value"] for r in rows if r["evidence_category"] == "observed"] == ["INR 250000"]
    assert "INR 250000" in await _latin_pdf_text(monkeypatch, cid)
