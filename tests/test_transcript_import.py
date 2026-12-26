"""Redacted history is assessed once, independently of live sessions. All detector and report calls are fakes."""
import asyncio

import httpx
import pytest

import app.detection.ensemble as ensemble
import app.orchestrator as orch
from app.config import Settings
from app.main import create_app
from app.report import write_case_report as real_report
from app.events import Bus
from app.store import Store
from test_v3_orch_support import drain, v3, verdict  # noqa: F401

PATH = "/api/v1/investigations/analyse-transcript"
SENDER = {"role": "sender", "text": "Transfer ₹2.5 lakh to demo.sample@okaxis.",
          "timestamp": "2025-10-11T14:30:00+05:30"}
ASSISTANT = {"role": "assistant", "text": "How about ₹100 to other.demo@okaxis?"}


def client(token=""):
    app = create_app(Settings(dashboard_token=token), run_startup=False)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.parametrize("messages", [
    [], [ASSISTANT], [dict(SENDER, role="system")], [dict(SENDER, text=" ")],
    [dict(SENDER, timestamp="not-a-timestamp")], [dict(SENDER, timestamp="2025-01-01T12:30")],
    [dict(SENDER, timestamp=1)], [dict(SENDER, text="x" * 4001)], [SENDER] * 101,
    [dict(SENDER, text="x" * 4000)] * 6,
])
async def test_invalid_transcripts_write_nothing(v3, messages):
    rt, sc = v3
    async with client() as http:
        r = await http.post(PATH, json={"messages": messages})
        assert r.status_code == 422
        assert SENDER["text"] not in r.text and ASSISTANT["text"] not in r.text
    assert await rt.store.list_cases() == [] and not any(sc.calls.values())


async def test_import_is_not_an_open_honeypot_alias(v3):
    async with client("test") as http:
        assert (await http.post(PATH, json={"messages": [SENDER]})).status_code == 401
        r = await http.post(PATH, headers={"Authorization": "Bearer test"}, json={"messages": [SENDER]})
        assert r.status_code == 200


async def test_multi_turn_source_order_isolation_and_no_generated_replies(v3, monkeypatch):
    rt, sc = v3
    live = await rt.store.new_case("api", "api:unrelated")
    await rt.store.add_message(live["id"], "scammer", "Existing session")
    windows = []

    async def detect(window, case_id, on_fast=None):
        windows.append(window)
        return verdict("scam")

    monkeypatch.setattr(ensemble, "detect_opening", detect)
    messages = [SENDER, ASSISTANT, {"role": "sender", "text": "Use the [redacted] bank account instead."}]
    async with client() as http:
        response = await http.post(PATH, json={"messages": messages})
        assert response.status_code == 200
        result = response.json()
    await drain()
    assert result["status"] == "closed" and result["fraud_assessment"] == "suspected"
    assert result["confidence"] == "high" and result["imported"] and not result["duplicate"]
    assert result["message_count"] == 3 and result["case_id"] != live["id"]
    case = await rt.store.get_case(result["case_id"])
    assert case["imported"] and case["synthetic"] and case["completion_reason"] == "transcript_imported"
    stored = await rt.store.list_messages(case["id"])
    assert [r["role"] for r in stored] == ["scammer", "persona", "scammer"]
    assert all(r["provenance"] == "imported" and r["delivery"] not in ("sent", "returned", "spoken") for r in stored)
    assert stored[0]["source_timestamp"] == "2025-10-11T09:00:00+00:00"
    assert stored[1]["source_timestamp"] is None
    assert [r["text"] for r in stored] == [r["text"] for r in messages]
    assert windows == [[{"role": r["role"], "text": r["text"]} for r in stored]]
    assert not sc.calls["persona"] and sc.calls["report"] == 1
    assert result["decision"]["evidenceCounts"] == {"records": 2, "eligible": 2, "rejected": 0}
    assert not any(t["dimension"] == "mode" and t["to_value"] == "persona"
                   for t in await rt.store.list_transitions(case["id"]))
    intel = await rt.store.list_intel(case["id"])
    assert {r["value"] for r in intel} == {"INR 250000", "demo.sample@okaxis"}
    assert all(r["message_id"] == stored[0]["id"] for r in intel)
    assert not any(e.type in ("persona.reply", "message.delivery") for e in await rt.store.events_for_case(case["id"]))
    assert len(await rt.store.list_messages(live["id"])) == 1
    assert (await rt.store.get_case(live["id"]))["status"] == "watching"


@pytest.mark.parametrize("texts,kind", [
    (["I shared sensitive information by mistake. What should I do?"], "help"),
    (["I received this message saying pay ₹500 immediately. Is this a scam?"], "help"),
    (["Pay ₹500 immediately.", "I received this from someone else. Is this genuine?"], "help"),
    (["My mother sent money to a scammer."], "reported_loss"),
    (["I may have lost money to an online fraud."], "possible_loss"),
])
async def test_non_offender_transcripts(v3, texts, kind):
    rt, sc = v3
    async with client() as http:
        r = await http.post(PATH, json={"messages": [{"role": "sender", "text": t} for t in texts]})
        assert r.status_code == 200
        result = r.json()
    assert result["assistance_kind"] == kind and result["confidence"] is None
    assert not await rt.store.list_intel(result["case_id"])
    assert not sc.calls["detect"] and not sc.calls["persona"]
    assert (await rt.store.get_case(result["case_id"]))["victim_report"]


async def test_coherent_redaction_and_detector_timeout(v3, monkeypatch):
    rt, sc = v3
    sc.opening = "hang"
    monkeypatch.setattr(orch, "DETECT_TIMEOUT_S", .01)
    messages = [{"role": "sender", "text": "My OTP is"}, ASSISTANT, {"role": "sender", "text": "932158"}]
    async with client() as http:
        r = await http.post(PATH, json={"messages": messages})
        assert r.status_code == 200
    assert r.json()["fraud_assessment"] == "needs_review" and r.json()["confidence"] is None
    assert "932158" not in str(await rt.store.list_messages(r.json()["case_id"]))
    assert sc.calls["detect"] == 1 and not sc.calls["persona"]


async def test_duplicate_submission_concurrent_and_after_restart(v3, tmp_path):
    rt, sc = v3
    async with client() as http:
        results = await asyncio.gather(*(http.post(PATH, json={"messages": [SENDER]}) for _ in range(3)))
        assert all(r.status_code == 200 for r in results)
        first, = {r.json()["case_id"] for r in results}
        assert [r.json()["duplicate"] for r in results].count(False) == 1
        await drain()
        orch.reset_state()
        original = rt.store
        reopened = Store(str(tmp_path / "v3.db"))
        await reopened.init()
        rt.store, rt.bus = reopened, Bus(reopened)
        try:
            result = (await http.post(PATH, json={"messages": [SENDER]})).json()
            assert result["case_id"] == first and result["duplicate"]
            assert len(await reopened.list_cases()) == len(await reopened.list_messages(first)) == 1
            assert sc.calls["detect"] == sc.calls["report"] == 1 and not sc.calls["persona"]
        finally:
            rt.store, rt.bus = original, Bus(original)
            await reopened.close()


async def test_retry_after_interrupted_message_write_preserves_durable_prefix(v3, monkeypatch):
    rt, sc = v3
    save = rt.store.add_message

    async def interrupted(cid, **kwargs):
        if kwargs["role"] == "persona":
            raise RuntimeError("simulated interruption")
        return await save(cid, **kwargs)

    body = {"messages": [SENDER, ASSISTANT]}
    async with client() as http:
        monkeypatch.setattr(rt.store, "add_message", interrupted)
        assert (await http.post(PATH, json=body)).status_code == 500
        first, = await rt.store.list_cases()
        original, = await rt.store.list_messages(first["id"])
        monkeypatch.setattr(rt.store, "add_message", save)
        result = (await http.post(PATH, json=body)).json()
    await drain()
    assert result["case_id"] == first["id"]
    initial, other = await rt.store.list_messages(first["id"])
    assert initial == original and other["role"] == "persona"
    assert sc.calls["detect"] == 1 and sc.calls["report"] == 1


async def test_import_reuses_report_service_and_has_no_external_delivery(v3, monkeypatch):
    import app.report as report

    rt, sc = v3
    monkeypatch.setattr(report, "write_case_report", real_report)
    async with client() as http:
        body = {"messages": [SENDER, ASSISTANT]}
        result = (await http.post(PATH, json=body)).json()
        await drain()
        detail = (await http.get("/api/v1/cases/" + result["case_id"])).json()
    assert detail["report_state"]["status"] == "available"
    assert detail["report_state"]["report"]["version"] == 1
    assert sc.calls["report"] == 1 and not sc.calls["persona"]
