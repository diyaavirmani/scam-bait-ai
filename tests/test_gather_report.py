"""A signed six-turn call through the ASGI app. Only provider responses are fixtures."""
import hashlib
from xml.etree import ElementTree

import httpx
import pytest

from app import orchestrator, runtime, stats
from app.config import Settings
from app.events import Bus
from app.main import create_app
from app.privacy import install_store_hooks
from app.store import Store
from app.voice import state
from test_a2_fakes import FakeCerebras, FakeOpenAI
from test_v3_orch_support import drain
from test_v3_voice_channels import BASE, FORM, INCOMING, STATUS, post


SPEECH = (
    "You've been selected for a remote job. Pay a refundable registration fee of ₹2,500 now.",
    "I am Maya from Northbridge Careers and your placement begins on 12 January.",
    "Our offer desk email is hiring@example.com.",
    "You can see the joining form at https://careers.example/apply.",
    "Use the UPI ID northbridge.demo@okaxis for the deposit.",
    "Today is the deadline. Otherwise your offer will expire.",
)


class Decisions(FakeOpenAI):
    async def decisions(self, **kwargs):
        return {"answers": [{"name": "is_scam", "type": "predicate", "probability": .96},
                            {"name": "scam_type", "type": "choice", "choice": "job_task"}]}


def model(step, _request):
    if step == "flag":
        return {"is_scam": True, "p_scam": .97, "scam_type": "job_task", "risk": "high"}
    if step == "persona":
        # A model suggestion has no supporting caller statement and must stay unverified.
        return {"reply": "What is this registration for?", "summary": "", "still_scam": True,
                "confidence": .92, "intel": [{"kind": "email", "value": "invented@example.org"}]}
    if step == "report":
        return {"summary": "Possible advance fee request for a remote job.", "scam_type": "job_task",
                "modus_operandi": "Registration before placement", "key_points": ["Upfront fee"],
                "risk": "high", "recommended_action": "Review the source messages.", "suspect_identifiers": []}
    raise AssertionError(step)


@pytest.fixture
async def practice(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = Settings(app_mode="live", voice_enabled=True, voice_transport="gather",
                        twilio_auth_token="voice-fixture", twilio_account_sid=FORM["AccountSid"],
                        twilio_phone_number=FORM["To"], voice_demo_caller=FORM["From"], public_base_url=BASE,
                        consent_required=True, consent_notice_version="v1", dashboard_token="operator-fixture",
                        db_path=str(tmp_path / "voice.db"), report_dir="reports", export_dir="exports")
    store = Store(settings.db_path)
    await store.init()
    install_store_hooks(store)
    rt = runtime.Runtime(settings=settings, store=store, bus=Bus(store), cerebras=FakeCerebras(model),
                         openai=Decisions())
    monkeypatch.setattr(runtime, "_runtime", rt)
    state.reset()
    orchestrator.reset_state()
    queue = rt.bus.subscribe()
    try:
        app = create_app(settings, run_startup=False)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as client:
            yield client, rt, queue
    finally:
        await drain()
        rt.bus.unsubscribe(queue)
        state.reset()
        orchestrator.reset_state()
        await store.close()


def action(response, kind):
    assert response.status_code == 200
    root = ElementTree.fromstring(response.content)
    node = root.find("Gather")
    assert node is not None and node.attrib["method"] == "POST" and node.attrib["input"] == kind
    assert node.findtext("Say")
    assert node.attrib["action"].startswith(BASE + "/voice/")
    return node.attrib["action"].removeprefix(BASE)


async def test_practice_transcript_dashboard_report_and_exports(practice):
    client, rt, queue = practice
    consent = action(await post(client, INCOMING), "dtmf")
    response = await post(client, consent, Digits="2")
    case, = await rt.store.list_cases()
    cid = case["id"]
    assert case["channel"] == "call" and case["synthetic"] == 1
    path = f"/api/v1/cases/{cid}"
    assert (await client.get(path)).status_code == 401
    headers = {"Authorization": "Bearer " + rt.settings.dashboard_token}
    for index, speech in enumerate(SPEECH, 1):
        callback = action(response, "speech")
        assert callback == f"/voice/gather?turn={index}"
        response = await post(client, callback, SpeechResult=speech, Confidence="0.94")
        if index == 1:
            active = (await client.get(path, headers=headers)).json()
            assert active["case"]["transport_status"] == "live"
            assert active["case"]["fraud_assessment"] == "suspected"
            assert active["case"]["conversation_mode"] == "persona"
            assert active["turns"] == 1
    assert response.status_code == 200
    end = ElementTree.fromstring(response.content)
    assert end.find("Hangup") is not None and end.find("Gather") is None
    for _ in range(2):
        assert (await post(client, STATUS, CallStatus="completed", CallDuration="93")).status_code == 204
    await drain()
    detail = (await client.get(path, headers=headers)).json()
    assert detail["case"]["status"] == "closed" and detail["case"]["transport_status"] == "ended"
    assert detail["turns"] == len(SPEECH)
    assert detail["case"]["scam_type"] == "job_task"
    assert all(c["case_id"] == cid for c in rt.cerebras.calls)
    personas = [c for c in rt.cerebras.calls if c["step"] == "persona"]
    assert personas and "Meena" in personas[0]["messages"][0]["content"]
    overview = (await client.get("/api/v1/dashboard", headers=headers)).json()
    assert overview["total_cases"] == 1 and overview["cases"][0]["id"] == cid
    assert overview["totals"]["cases"] == overview["totals"]["identifiers_from_sender"] == 0
    assert overview["totals"]["available_reports"] == 0
    assert not overview["scammer_times"] and not overview["state_counts"]["fraud"]
    month = stats.parse_utc(case["created_at"]).astimezone(stats.IST).strftime("%Y-%m")
    counts = (await client.get("/api/v1/insights/monthly", params={"month": month}, headers=headers)).json()
    assert counts["synthetic"]["count"] == 1 and counts["totals"]["observed"] == 0

    events = [queue.get_nowait() for _ in range(queue.qsize())]
    report = assert_report(detail, events, cid)
    await check_exports(client, path, headers, report)


def assert_report(detail, events, cid):
    callers = [m for m in detail["messages"] if m["role"] == "scammer"]
    replies = [m for m in detail["messages"] if m["role"] == "persona"]
    assert [m["text"] for m in callers] == list(SPEECH)
    assert len(replies) == 6 and all(m["delivery"] == "returned" for m in replies)
    assert all(m["case_id"] == cid for m in detail["messages"] + detail["intel"])
    grounded = [i for i in detail["intel"] if i["grounded"]]
    sender_ids = {m["id"] for m in callers}
    assert all(i["message_id"] in sender_ids for i in grounded)
    suggestion, = [i for i in detail["intel"] if i["value"] == "invented@example.org"]
    assert suggestion["message_id"] is None and not suggestion["grounded"]
    sources = {(i["kind"], i["message_id"]) for i in grounded}
    assert {(kind, m["id"]) for kind, m in zip(("amount", "name", "email", "url", "upi"), callers)} <= sources

    types = [e.type for e in events if e.case_id == cid]
    assert types.count("message.received") == 6 and types.count("persona.reply") == 6
    assert types.count("message.delivery") == len(SPEECH)
    assert {"scam.detected", "intel.extracted", "call.status", "case.state", "case.summary"} <= set(types)
    assert sum(e.type == "call.status" and e.data.get("status") == "ended" for e in events) == 1
    assert any(e.type == "call.status" and e.data.get("duration_seconds") == 93 for e in events)

    assert detail["report_state"]["status"] == "available"
    report, = [e.data["report"] for e in events if e.type == "case.summary" and e.data.get("report")]
    assert report == detail["report_state"]["report"]
    assert report["case_id"] == cid and report["channel"] == "call" and report["version"] == 1
    assert report["completion_reason"] and report["completion_reason"] == detail["case"]["completion_reason"]
    established = [obj for obj in report["checklist"]["objectives"] if obj["status"] == "established"]
    assert {"request", "financial_demand", "payment_method", "indicators"} <= {obj["id"] for obj in established}
    assert all(set(obj["message_ids"]) <= sender_ids for obj in established)
    assert report["communication_stats"]["played"] == 0
    assert report["communication_stats"]["voice_transport"] == "gather"
    assert report["communication_stats"]["practice"] is True
    assert report["completion_reason"] == "trial_turn_limit"
    assert "invented@example.org" not in str(report["suspect_identifiers"])
    assert all(r["role"] == "requested" for r in report["analytics"]["financial"])
    demand, = [r for r in report["analytics"]["financial"] if r["value"]]
    assert (demand["role"], demand["value"], demand["message_id"]) == ("requested", "INR 2500", callers[0]["id"])
    return report


async def check_exports(client, path, headers, report):
    assert (await client.get(path + "/export.json", headers=headers)).json()["report"] == report
    manifest = (await client.get(path + "/evidence-package", headers=headers)).json()
    assert manifest["case_id"] == report["case_id"] and manifest["channel"] == "call"
    assert manifest["report"]["versions"] == [1]
    receipts = manifest["communication_stats"]
    assert (receipts["duration_seconds"], receipts["duration_source"]) == (93, "call.status")
    assert receipts["played"] == 0 and receipts["delivery"] == {"returned": 6}
    for kind in ("csv", "pdf"):
        data = await client.get(path + "/export." + kind, headers=headers)
        assert data.status_code == 200
        assert hashlib.sha256(data.content).hexdigest() == manifest["files"][kind]["sha256"]
        if kind == "pdf":
            assert data.content.startswith(b"%PDF")
        else:
            assert b"hiring@example.com" in data.content
