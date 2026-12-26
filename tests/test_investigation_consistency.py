"""Real SQLite, event stream, report service and downloads. Only model responses are faked."""
import asyncio
import csv
import hashlib
import io
from pathlib import Path

import pytest

from app import orchestrator as orch
from app.events import Bus
from app.models import Event
from app.networks import compute_networks
from app.providers import ProviderError
from app.report import write_case_report
from app.web import export
from app.web.api import case_detail
from app.web.summary import dashboard
from test_report import Cerebras, rt  # noqa: F401
from test_v3_evidence_integrity import _pdf_text, chat, env  # noqa: F401
from test_v3_orch_support import caller, client, drain, new_case, v3  # noqa: F401

UPI = "fakeinvest.demo@okaxis"


@pytest.fixture
async def case_env(rt, monkeypatch, tmp_path):
    runtime, case = rt
    monkeypatch.setenv("EXPORT_DIR", str(tmp_path / "exports"))
    monkeypatch.setattr(export, "_find_font", lambda: None)
    runtime.bus = Bus(runtime.store)
    await runtime.store.update_case(case["id"], verdict="scam")
    orch.reset_state()
    async with client() as http:
        yield runtime, http, case["id"]
    await drain()


async def share(store, key):
    cid = (await store.new_case("api", key))["id"]
    mid = await store.add_message(cid, "scammer", "Send it to " + UPI)
    await store.add_intel(cid, "upi", UPI, mid)
    await store.update_case(cid, verdict="scam")
    return cid


async def decide(http, cid, decision, kind="upi", value=UPI):
    return await http.post(f"/api/v1/cases/{cid}/evidence/review",
                           json=dict(kind=kind, value=value, decision=decision, note="checked", reviewer="QA"))


async def test_membership_changes_without_new_extraction(case_env):
    rt, http, a = case_env
    b, c = [await share(rt.store, key) for key in ("b", "c")]

    async def members():
        return [set(n["case_ids"]) for n in await compute_networks(rt.store)]

    assert await members() == [{a, b, c}]
    await orch.apply_review(b, "not_scam")
    await drain()
    assert await members() == [{a, c}]
    assert any(e.type == "network.invalidated" for e in await rt.store.events_for_case(b))
    await orch.apply_review(b, "confirmed_scam")
    await drain()
    assert await members() == [{a, b, c}]
    assert (await decide(http, b, "rejected")).status_code == 200
    assert await members() == [{a, c}]
    assert any(e.type == "evidence.reviewed" for e in await rt.store.events_for_case(b))
    assert (await decide(http, b, "confirmed")).status_code == 200
    assert await members() == [{a, b, c}]
    await orch.handle_message(c, "api", "I received this as a suspicious message. Can you help me?")
    assert await members() == [{a, b}]
    assert any(e.type == "network.invalidated" for e in await rt.store.events_for_case(c))


async def test_rejection_changes_counts_links_and_freshness_preserving_history(case_env):
    rt, http, cid = case_env
    other = await share(rt.store, "second")
    before = await rt.store.list_messages(cid)
    await write_case_report(cid)
    results = await asyncio.gather(*(decide(http, cid, "rejected") for _ in range(3)))
    assert all(r.status_code == 200 for r in results)
    assert len({r.json()["review"]["id"] for r in results}) == 1
    d = await case_detail(cid)
    assert len(d["item_reviews"]) == 1 and d["evidence_records"][0]["category"] == "rejected"
    assert d["messages"] == before and d["report_state"]["status"] == "outdated"
    assert not await compute_networks(rt.store)
    summary = await dashboard()
    assert summary["totals"]["identifiers_from_sender"] == 1
    assert {i["case_id"]: i["category"] for i in summary["intel"]} == {cid: "rejected", other: "observed"}
    assert next(c for c in summary["cases"] if c["id"] == cid)["intel_count"] == 0
    regenerated = await write_case_report(cid)
    assert not regenerated["identifier_roles"] and not regenerated["suspect_identifiers"]
    assert (await decide(http, cid, "confirmed")).status_code == 200
    assert len((await case_detail(cid))["item_reviews"]) == 2


async def test_unverified_suggestion_never_becomes_original_evidence(case_env):
    rt, http, cid = case_env
    await rt.store.add_intel(cid, "email", "suggestion@example.org", None, grounded=False)
    res = await decide(http, cid, "confirmed", "email", "suggestion@example.org")
    assert res.status_code == 422
    assert (await decide(http, cid, "rejected", "email", "suggestion@example.org")).status_code == 200
    detail = await case_detail(cid)
    assert detail["evidence_records"][-1]["sources"] == [] and not detail["evidence_records"][-1]["suspect"]
    assert detail["case"]["fraud_assessment"] == "suspected"


async def test_manual_generation_retry_history_and_failure(case_env):
    rt, http, cid = case_env
    url = f"/api/v1/cases/{cid}/report/regenerate"
    initial = await http.post(url)
    assert initial.status_code == 200
    state = initial.json()["report_state"]
    assert state["status"] == "available"
    await rt.store.add_message(cid, "scammer", "Transfer ₹2.5 lakh")
    assert (await http.post(url, json={"revision": state["revision"]})).status_code == 409
    rt.cerebras = Cerebras(ProviderError("rate_limit_quota", "private failure"))
    failed = (await http.post(url)).json()["report_state"]
    assert failed["status"] == "outdated" and failed["report"]["version"] == 1
    assert "private failure" not in str(failed)
    rt.cerebras = Cerebras()
    recovered = (await http.post(url)).json()["report_state"]
    assert recovered["status"] == "available" and not recovered["error"]
    assert [v["report"]["version"] for v in recovered["versions"]] == [1, 2]
    assert recovered["report"]["input_revision"] == recovered["revision"]


async def test_report_requests_share_provider_and_discard_changed_input(case_env, monkeypatch):
    rt, http, cid = case_env
    started, release = asyncio.Event(), asyncio.Event()
    provider = rt.cerebras.chat_json

    async def delayed(**kwargs):
        started.set()
        await release.wait()
        return await provider(**kwargs)

    monkeypatch.setattr(rt.cerebras, "chat_json", delayed)
    url = f"/api/v1/cases/{cid}/report/regenerate"
    first = asyncio.create_task(http.post(url))
    try:
        await asyncio.wait_for(started.wait(), 2)
        others = [asyncio.create_task(http.post(url)) for _ in range(3)]
        stale = asyncio.create_task(http.post(url, json={"revision": "x" * 64}))
        await asyncio.sleep(0)
        assert (await case_detail(cid))["report_state"]["status"] == "generating"
        await decide(http, cid, "rejected")
    finally:
        release.set()
        await first
    await asyncio.gather(*others)
    assert (await stale).status_code == 409
    assert len(rt.cerebras.calls) == 1
    assert not await rt.store.list_evidence(cid)
    assert (await case_detail(cid))["report_state"]["status"] == "failed"


async def test_related_change_invalidates_report_and_health_does_not(case_env):
    rt, _, cid = case_env
    await write_case_report(cid)
    await rt.bus.emit(Event(type="metrics.speed", channel="telegram", case_id=cid, data={"ms": 12}))
    assert (await case_detail(cid))["report_state"]["status"] == "available"
    await share(rt.store, "linked")
    assert (await case_detail(cid))["report_state"]["status"] == "outdated"


async def test_pdf_csv_and_history_are_one_snapshot(case_env):
    rt, http, cid = case_env
    root = f"/api/v1/cases/{cid}"
    mid = await rt.store.add_message(cid, "scammer", "Transfer ₹2.5 lakh")
    await rt.store.add_intel(cid, "amount", "INR 250000", mid)
    await write_case_report(cid)
    first = await export.evidence_package(cid)
    await decide(http, cid, "rejected")
    old = await export.evidence_package(cid)
    assert old["report_state"] == "outdated"
    await write_case_report(cid)
    pdf, download, manifest = await asyncio.gather(http.get(root + "/export.pdf"), http.get(root + "/export.csv"),
                                                  export.evidence_package(cid))
    pkg = manifest["package_id"]
    assert len({pkg, first["package_id"], old["package_id"]}) == 3
    for res, key in [(pdf, "pdf"), (download, "csv")]:
        assert res.headers["x-package-id"] == pkg
        assert res.headers["x-report-version"] == "2" and res.headers["x-report-status"] == "available"
        assert res.headers["x-case-revision"] == manifest["revision"]
        assert hashlib.sha256(res.content).hexdigest() == manifest["files"][key]["sha256"]
    rows = list(csv.DictReader(io.StringIO(download.text)))
    assert {r["package_id"] for r in rows} == {pkg}
    assert {r["report_version"] for r in rows} == {"2"}
    assert {r["intel_value"] for r in rows} == {UPI, "INR 250000"}
    assert not any(r["suspect_upi"] for r in rows)
    text = _pdf_text(pdf.content)
    assert pkg in text and "INR 250000" in text and "Rejected values" in text and "suspected" in text
    for file in first["files"].values():
        assert hashlib.sha256(Path(file["path"]).read_bytes()).hexdigest() == file["sha256"]


async def test_spoken_confirmation_reaches_report_counts_and_network(env):
    rt, http, _, holder = env
    spoken = "Transfer to account number five zero two zero zero zero one two three four five six."
    value = "502000123456"
    cases = []
    for user in ("one", "two"):
        cid = await chat(rt, user, spoken)
        cases.append(cid)
        assert (await decide(http, cid, "confirmed", "bank_account", value)).status_code == 200
    holder["handler"] = lambda *_: {"summary": "Checked", "suspect_identifiers": [{"value": value}]}
    report = await write_case_report(cid)
    detail = await case_detail(cid)
    mid = detail["messages"][0]["id"]
    assert detail["intel"][0]["message_id"] == mid
    assert report["identifier_roles"][0]["message_id"] == mid
    assert report["suspect_identifiers"] == [{"value": value}]
    assert (await export.build_pack(cid))["ncrp"]["suspect_bank_account"] == value
    assert (await dashboard())["totals"]["identifiers_from_sender"] == 2
    assert set((await compute_networks(rt.store))[0]["case_ids"]) == set(cases)
    await decide(http, cid, "rejected", "bank_account", value)
    assert not await compute_networks(rt.store)


async def test_correction_without_fresh_intel_invalidates_membership(env):
    rt, _, _, _ = env
    for user in ("one", "two"):
        cid = await chat(rt, user, "Call 98765 43210 for the refund.")
    assert len(await compute_networks(rt.store)) == 1
    cursor = (await rt.store.events_for_case(cid))[-1].id
    await orch.handle_message(cid, "telegram", "Sorry, last digit is 4.")
    assert not await compute_networks(rt.store)
    assert "network.invalidated" in {e.type for e in await rt.store.events_after(cursor)}


async def test_interrupted_generation_survives_restart_and_can_retry(case_env, monkeypatch):
    rt, http, cid = case_env
    started = asyncio.Event()
    provider = rt.cerebras.chat_json

    async def hang(**kwargs):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(rt.cerebras, "chat_json", hang)
    task = asyncio.create_task(write_case_report(cid))
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await rt.store.close()
    await rt.store.init()
    state = (await case_detail(cid))["report_state"]
    assert state["status"] == "failed" and state["error_code"] == "interrupted"
    monkeypatch.setattr(rt.cerebras, "chat_json", provider)
    response = await http.post(f"/api/v1/cases/{cid}/report/regenerate")
    assert response.json()["report_state"]["status"] == "available"


async def test_deterministic_export_labels(case_env):
    rt, http, cid = case_env
    await rt.store.update_case(cid, victim_report=1, assistance_kind="help")
    assert (await write_case_report(cid))["generated_by"] == "deterministic"
    text = _pdf_text((await http.get(f"/api/v1/cases/{cid}/export.pdf")).content)
    assert "model-written" not in text and "Written by a language model" not in text
    assert "Case record" in text


async def test_late_voice_review_and_export(v3, monkeypatch):
    from app import report
    rt, _ = v3
    monkeypatch.setattr(report, "write_case_report", write_case_report)
    monkeypatch.setattr(orch, "LATE_REPORT_DELAY_S", 0)
    monkeypatch.setattr(export, "_find_font", lambda: None)
    cid = await new_case(rt)
    await caller(cid, "Your account is locked. Pay to UPI " + UPI)
    await orch.end_call(cid)
    await orch.end_call(cid)
    await drain()
    first = (await case_detail(cid))["report_state"]
    assert first["status"] == "available" and len(first["versions"]) == 1
    await caller(cid, "Transfer ₹2.5 lakh.")
    d = await case_detail(cid)
    assert d["case"]["completion_reason"] == "call_ended"
    assert len(d["report_state"]["versions"]) == 2
    assert d["report_state"]["revision"] != first["revision"]
    async with client() as http:
        assert (await decide(http, cid, "rejected")).status_code == 200
        assert (await case_detail(cid))["report_state"]["status"] == "outdated"
        await write_case_report(cid)
        pdf = await http.get(f"/api/v1/cases/{cid}/export.pdf")
        csv_file = await http.get(f"/api/v1/cases/{cid}/export.csv")
    assert pdf.headers["x-package-id"] == csv_file.headers["x-package-id"]
    assert pdf.headers["x-report-version"] == "3"
    assert "INR 250000" in _pdf_text(pdf.content) and "INR 250000" in csv_file.text
    assert not any(r["suspect_upi"] for r in csv.DictReader(io.StringIO(csv_file.text)))


async def test_review_during_render_does_not_mix_packages(case_env, monkeypatch):
    import threading
    rt, http, cid = case_env
    await write_case_report(cid)
    original = export.render_pdf
    started, release = threading.Event(), threading.Event()

    def delayed(*args):
        started.set()
        assert release.wait(10)
        return original(*args)

    monkeypatch.setattr(export, "render_pdf", delayed)
    task = asyncio.create_task(export.evidence_package(cid))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        await decide(http, cid, "rejected")
    finally:
        release.set()
    old = await task
    current = await export.evidence_package(cid)
    assert current["package_id"] != old["package_id"]
    assert current["report_state"] == "outdated" and old["report_state"] == "available"
    for package, expected in ((old, UPI), (current, "")):
        files = package["files"]
        assert package["package_id"] in _pdf_text(Path(files["pdf"]["path"]).read_bytes())
        rows = csv.DictReader(io.StringIO(Path(files["csv"]["path"]).read_text(encoding="utf-8-sig")))
        assert {r["suspect_upi"] for r in rows} == {expected}


async def test_voice_correction_refreshes_after_storage(v3):
    rt, _ = v3
    cid = await new_case(rt)
    await caller(cid, "Call 98765 43210 for the refund.")
    previous = (await rt.store.events_for_case(cid))[-1].id
    await caller(cid, "Sorry, last digit is 4.")
    mid = (await rt.store.list_messages(cid))[-1]["id"]
    events = await rt.store.events_after(previous)
    committed = next((e for e in events if e.type == "transcript.committed"), None)
    assert committed and committed.data["message_id"] == mid
    assert any(e.type == "network.invalidated" and e.data["event_id"] == committed.id for e in events)
