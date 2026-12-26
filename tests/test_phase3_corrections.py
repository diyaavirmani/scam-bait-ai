import pytest

import app.orchestrator as orch
from app.evidence import build_records
from app.persona.memory import memory
from test_v3_orch_support import drain, new_case, v3  # noqa: F401
from test_report import rt  # noqa: F401


@pytest.mark.parametrize("amendment", ["Sorry, I meant ₹2.5 lakh.", "Correction: ₹2.5 lakh instead of ₹50,000.",
                                       "₹50,000 nahi, ₹2.5 lakh.", "The correct amount is ₹2.5 lakh."])
async def test_amount_revision_survives_restart(v3, amendment):
    rt, sc = v3
    cid = await new_case(rt, "api", "api:amount")
    await orch.handle_message(cid, "api", "Pay ₹50,000 today.")
    await orch.handle_message(cid, "api", amendment)
    await drain()
    for restart in (False, True):
        if restart:
            memory._cases.clear()
            orch.reset_state()
        msgs = await rt.store.list_messages(cid)
        records = build_records(await rt.store.get_case(cid), msgs, await rt.store.list_intel(cid))
        old, new = sorted((r for r in records if r["kind"] == "amount"), key=lambda r: r["message_id"])
        assert old["category"] == "rejected" and old["superseded_by"] == "INR 250000" and not old["suspect"]
        assert new["category"] == "corrected" and new["suspect"] and new["role"] == old["role"]
        assert new["history"][-1]["message_id"] == msgs[2]["id"]
        facts = str((await memory.get(cid))["key_facts"])
        assert "INR 50000" not in facts and "INR 250000" in facts
        items = {m["value"]: m for m in await rt.store.intel_for_cases([cid])}
        assert not items["INR 50000"]["grounded"] and items["INR 250000"]["grounded"]


def test_no_guessing_with_unrelated_or_multiple_amounts():
    from app.extraction.money import amount_corrections
    assert not amount_corrections(["Pay ₹250 as a fee", "Deposit ₹350 too"])
    assert not amount_corrections(["Deposit ₹100 or ₹200", "Correction: ₹300"])
    assert not amount_corrections(["Pay ₹250", "Sorry, another ₹40 for delivery."])


async def test_retracted_amount_cannot_return_in_report_or_current_export(rt, monkeypatch):
    import hashlib
    from pathlib import Path
    from app.report import write_case_report
    from app.web.export import build_pack, evidence_package

    runtime, case = rt
    from app.events import Bus
    runtime.bus = Bus(runtime.store)
    store, cid = runtime.store, case["id"]
    await store.update_case(cid, fraud_assessment="suspected", verdict="scam")
    first = await store.add_message(cid, "scammer", "Deposit ₹500 today.")
    await store.add_intel(cid, "amount", "INR 500", first)
    original = runtime.cerebras.chat_json
    summary = "The requested amount was ₹500."

    async def respond(**kwargs):
        report, metrics = await original(**kwargs)
        report.update(summary=summary, key_points=[])
        return report, metrics

    monkeypatch.setattr(runtime.cerebras, "chat_json", respond)
    assert (await write_case_report(cid))["version"] == 1
    before = await evidence_package(cid)
    second = await store.add_message(cid, "scammer", "Correction: the correct amount is ₹350.")
    await store.add_intel(cid, "amount", "INR 350", second)
    assert (await build_pack(cid))["report_state"]["status"] == "outdated"
    assert await write_case_report(cid) == {}  # provider still asserts the retracted amount
    summary = "The requested amount was ₹350."
    revised = await write_case_report(cid)
    assert revised["version"] == 2
    assert [(i["value"], i["message_id"]) for i in revised["identifier_roles"]
            if i["kind"] == "amount"] == [("INR 350", second)]
    after = await evidence_package(cid)
    assert before["package_id"] != after["package_id"] and after["report_version"] == 2
    for fmt in ("pdf", "csv"):
        old = before["files"][fmt]
        assert hashlib.sha256(Path(old["path"]).read_bytes()).hexdigest() == old["sha256"]
    csv = Path(after["files"]["csv"]["path"]).read_text()
    assert "INR 350" in csv and "rejected" in csv and "INR 500" in csv
