"""Twilio-signed synthetic forms, no external network and the normal text pipeline."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
import pytest
from twilio.request_validator import RequestValidator

from app import orchestrator as orch
from app.channels import sms
from app.main import create_app
from app.store import Store
from test_v3_orch_support import drain, v3  # noqa: F401

ACCOUNT = "AC" + "a" * 32
TO = "+12025550111"
SENDER = "+12025550112"
URL = "https://example.invalid"


def sid(n):
    return f"SM{n:032x}"


@pytest.fixture
async def messaging(v3, monkeypatch):
    rt, sc = v3
    rt.settings = replace(rt.settings, public_base_url=URL, twilio_account_sid=ACCOUNT,
                          twilio_auth_token="test-signature-secret", twilio_sms_enabled=True,
                          twilio_sms_number=TO, dashboard_token="example")
    app = create_app(rt.settings, run_startup=False)
    sent = []

    async def mock_send(destination, text, callback):
        sent.append((destination, text, callback))
        return {"sid": sid(1000+len(sent)), "status": "queued", "num_segments": "1"}, ""

    monkeypatch.setattr(sms, "_send", mock_send)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=URL) as client:
        async def receive(n, body="Hello", *, path="/sms/incoming", valid=True, **params):
            form = {"AccountSid": ACCOUNT, "MessageSid": sid(n), "From": SENDER, "To": TO,
                    "Body": body, "NumMedia": "0", "NewProviderField": "extra", **params}
            signature = RequestValidator(rt.settings.twilio_auth_token).compute_signature(URL+path, form)
            return await client.post(path, data=form, headers={"X-Twilio-Signature": signature if valid else "bad"})
        yield rt, sc, receive, sent, client
        await sms.drain()
        await drain()


def test_estimated_segments():
    assert [sms.segments(x) for x in ("a"*160, "a"*161, "^"*80, "^"*81, "ह"*70, "ह"*71,
                                        "\U0001f600"*35, "\U0001f600"*36, "a"*152+"^"*78)] == [1,2,1,2,1,2,1,2,3]


async def test_signed_only_text_only_and_independent_settings(messaging):
    rt, sc, receive, sent, _ = messaging
    assert (await receive(1, valid=False)).status_code == 403
    assert (await receive(2, AccountSid="other")).status_code == 403
    assert (await receive(3, To=SENDER)).status_code == 403
    assert (await receive(4, From="whatsapp:"+SENDER)).status_code == 400
    assert (await receive(5, "", NumMedia="1", MediaUrl0=URL)).status_code == 200
    for change in ({"app_mode":"synthetic_demo"}, {"twilio_sms_enabled":False}, {"public_base_url":"http://example.invalid"}):
        old = rt.settings
        rt.settings = replace(old, **change)
        assert (await receive(6)).status_code == 503
        rt.settings = old
    assert not sent and not await rt.store.list_cases() and not any(sc.calls.values())
    service = "MG"+"c"*32
    rt.settings = replace(rt.settings, twilio_messaging_service_sid=service)
    assert (await receive(7)).status_code == 403
    r = await receive(7, "Pay a fee of ₹499.99", MessagingServiceSid=service, NumMedia="1", MediaUrl0=URL)
    assert r.text == "<Response/>"
    await sms.drain()
    assert len(sent) == 1 and sent[0][0] == SENDER
    case, = await rt.store.list_cases()
    assert "499.99" in str(await rt.store.list_intel(case["id"]))


async def test_continuity_dedupe_order_delivery_and_restart(messaging):
    rt, sc, receive, sent, client = messaging
    sc.gates["detect"] = asyncio.Event()
    await asyncio.gather(*(receive(1,"Pay ₹2.5 lakh") for _ in range(5)))
    assert not sent
    sc.gates["detect"].set()
    await sms.drain()
    assert sc.calls["detect"] == 1 and len(sent) == 1
    case, = await rt.store.list_cases()
    cid = case["id"]
    assert case["channel"] == "sms" and SENDER not in case["external_id"]
    assert (await rt.store.list_messages(cid))[-1]["delivery"] == "queued"
    path = sent[0][2].removeprefix(URL)
    assert (await receive(1001, path=path, MessageStatus="failed", valid=False)).status_code == 403
    for status in ("sent","delivered","sent","delivered","undelivered"):
        assert (await receive(1001, path=path, MessageStatus=status, NumSegments="2")).status_code == 204
    assert (await rt.store.list_messages(cid))[-1]["delivery"] == "delivered"
    events = await rt.store.events_for_case(cid, 100)
    assert [e.data["delivery"] for e in events if e.type=="message.delivery"] == ["submitted","queued","sent","delivered"]
    headers={"Authorization":"Bearer example"}
    detail=(await client.get("/api/v1/cases/"+cid,headers=headers)).json()
    assert detail["case"]["communication_stats"]["reported_segments"] == 2
    assert "250000" in str(detail["evidence_records"])
    await drain()
    orch.reset_state()
    await rt.store.close()
    await rt.store.init()
    await sms.recover()
    await receive(1,"Pay ₹2.5 lakh")
    await asyncio.gather(receive(2,"Follow up"), receive(3,"Follow up"))
    await sms.drain()
    assert len(sent) == 3 and len(await rt.store.list_cases()) == 1
    assert await rt.store.count_messages(cid,"scammer") == 3
    assert all(not row["body"] and not row["destination"] for row in await rt.store._all("SELECT * FROM sms_inbox"))
    await receive(4,"Bye.")
    await sms.drain()
    await drain()
    assert (await rt.store.get_case(cid))["status"] == "closed" and sc.calls["report"]==1
    await receive(5,"Hi again")
    await sms.drain()
    assert len(await rt.store.list_cases()) == 2
    totals=(await client.get("/api/v1/dashboard",headers=headers)).json()["totals"]
    assert totals["incoming_sms"] == 5 and totals["channel_counts"]["sms"] == 2


async def test_opt_out_preempts_pending_and_start_does_not_reopen(messaging):
    rt, sc, receive, sent, _ = messaging
    sc.gates["detect"] = asyncio.Event()
    await receive(1)
    try:
        async with asyncio.timeout(4):
            while not sc.calls["detect"]:
                await asyncio.sleep(.001)
        await receive(2, "custom keyword", OptOutType="STOP")
        await receive(3, "Hi")
    finally:
        sc.gates["detect"].set()
    await sms.drain()
    case, = await rt.store.list_cases()
    assert case["completion_reason"] == "sms_opt_out" and not sent
    await receive(4,"HELP")
    await receive(5,"START")
    await receive(2,"STOP")
    await receive(6,"Please don't stop explaining")
    await sms.drain()
    assert len(sent) == 1 and len(await rt.store.list_cases()) == 2


async def test_consent_and_redaction_then_idle_close(messaging):
    rt, sc, receive, sent, _ = messaging
    rt.settings=replace(rt.settings,consent_required=True,consent_notice_version="v1")
    await receive(1,"my OTP is 473829")
    await sms.drain()
    assert len(sent)==1 and "AGREE" in sent[0][1] and not await rt.store.list_cases()
    await receive(2,"AGREE")
    await receive(3,"my OTP is 473829")
    await sms.drain()
    case, = await rt.store.list_cases()
    assert "473829" not in str(await rt.store.list_messages(case["id"]))
    assert await orch.close_quiet_cases(datetime.now(timezone.utc)+timedelta(days=2)) == [(case["id"],"inactive")]


@pytest.mark.parametrize("error,expected",[("uncertain","unknown"),("rate_limit","failed"),("rejected","failed")])
async def test_never_resend_after_ambiguous_result(messaging,monkeypatch,error,expected):
    rt, sc, receive, sent, _ = messaging
    async def fail(*args):
        sent.append(args)
        return {}, error
    monkeypatch.setattr(sms,"_send",fail)
    await receive(1)
    await sms.drain()
    await sms.recover()
    await receive(1)
    await sms.drain()
    case, = await rt.store.list_cases()
    assert len(sent)==1 and (await rt.store.list_messages(case["id"]))[-1]["delivery"]==expected


async def test_persisted_queue_resumes_only_unattempted_work(messaging,monkeypatch):
    rt, sc, receive, sent, _ = messaging
    with monkeypatch.context() as m:
        m.setattr(sms,"_wake",lambda ref:None)
        await receive(1,"Hello")
        await receive(2,"Another message")
        await rt.store._write("UPDATE sms_inbox SET state='processing' WHERE id=1")
    await rt.store.close()
    await rt.store.init()
    await sms.recover()
    await sms.drain()
    assert len(sent)==1
    assert [r["state"] for r in await rt.store._all("SELECT state FROM sms_inbox ORDER BY id")]==["interrupted","done"]


@pytest.mark.parametrize("failure", ["rejected", "uncertain", "rate_limit", "failed", "undelivered", "canceled"])
async def test_failed_notice_cannot_authorize_agreement(messaging, monkeypatch, failure):
    rt, sc, receive, sent, _ = messaging
    rt.settings = replace(rt.settings, consent_required=True, consent_notice_version="v1")

    async def reject(*args):
        if failure in {"rejected", "uncertain", "rate_limit"}:
            return {}, failure
        return {"sid": sid(999), "status": failure}, ""

    with monkeypatch.context() as patch:
        patch.setattr(sms, "_send", reject)
        await receive(1, "First request")
        await sms.drain()
    assert not await rt.store._one("SELECT 1 FROM channel_preferences WHERE consent <> ''")
    await receive(2, "AGREE")
    await sms.drain()
    assert len(sent) == 1 and "AGREE" in sent[0][1]
    assert not await rt.store.list_cases() and not any(sc.calls.values())
    await receive(3, "AGREE")
    await receive(4, "New request")
    await sms.drain()
    assert len(await rt.store.list_cases()) == 1 and sc.calls["detect"] == 1


async def test_failed_delivery_callback_before_agree_requires_a_new_notice(messaging):
    rt, sc, receive, sent, _ = messaging
    rt.settings = replace(rt.settings, consent_required=True, consent_notice_version="v1")
    await receive(1, "First request")
    await sms.drain()
    path = sent[0][2].removeprefix(URL)
    assert (await receive(1001, path=path, MessageStatus="undelivered")).status_code == 204
    await receive(2, "AGREE")
    await sms.drain()
    assert len(sent) == 2 and "AGREE" in sent[1][1]
    assert not await rt.store.list_cases() and not any(sc.calls.values())


async def test_current_consent_allows_queued_text_once_after_restart(messaging, monkeypatch):
    rt, sc, receive, sent, _ = messaging
    rt.settings = replace(rt.settings, consent_required=True, consent_notice_version="v1")
    await receive(1, "First request")
    await sms.drain()
    await receive(2, "AGREE")
    with monkeypatch.context() as patch:
        patch.setattr(sms, "_wake", lambda ref: None)
        await receive(3, "Consented request")
    await rt.store.close()
    await rt.store.init()
    await sms.recover()
    await sms.drain()
    await sms.recover()
    await sms.drain()
    assert len(sent) == 2 and sc.calls["detect"] == 1
    case, = await rt.store.list_cases()
    assert await rt.store.count_messages(case["id"], "scammer") == 1


@pytest.mark.parametrize("interrupt", ["AGREE", "STOP"])
async def test_consent_while_notice_submission_is_pending(messaging, monkeypatch, interrupt):
    rt, sc, receive, sent, _ = messaging
    rt.settings = replace(rt.settings, consent_required=True, consent_notice_version="v1")
    started, release = asyncio.Event(), asyncio.Event()
    submit = sms._send

    async def pending(*args):
        started.set()
        await release.wait()
        return await submit(*args)

    monkeypatch.setattr(sms, "_send", pending)
    try:
        await receive(1, "First request")
        await asyncio.wait_for(started.wait(), 3)
        await receive(2, interrupt)
        if interrupt == "STOP":
            await receive(3, "START")
        else:
            await receive(3, "Should not reach a model")
    finally:
        release.set()
    await sms.drain()
    assert not await rt.store.list_cases() and not any(sc.calls.values())
    assert len(sent) == 1
    pref = await rt.store._one("SELECT consent FROM channel_preferences")
    assert pref["consent"] == ("notice:v1" if interrupt == "AGREE" else "")


@pytest.mark.parametrize("change", ["notice_version", "require_consent", "number", "service", "token",
                                     "destination", "blocked", "notice_number"])
async def test_recovery_scrubs_ineligible_work_before_model_or_send(messaging, monkeypatch, change):
    rt, sc, receive, sent, _ = messaging
    if change in {"notice_version", "notice_number"}:
        rt.settings = replace(rt.settings, consent_required=True, consent_notice_version="v1")
    if change == "notice_version":
        await receive(1, "Request")
        await sms.drain()
        await receive(2, "AGREE")
        sent.clear()
    if change == "blocked":
        await receive(1, "START")
    with monkeypatch.context() as patch:
        patch.setattr(sms, "_wake", lambda ref: None)
        await receive(3, "Private queued text")
    if change == "blocked":
        await rt.store._write("UPDATE channel_preferences SET blocked=1")
    elif change == "destination":
        await rt.store._write("UPDATE sms_inbox SET destination=? WHERE sid=?", ("+12025550129", sid(3)))
    else:
        changes = {
            "notice_version": dict(consent_notice_version="v2"),
            "require_consent": dict(consent_required=True, consent_notice_version="v1"),
            "number": dict(twilio_sms_number="+12025550123"),
            "notice_number": dict(twilio_sms_number="+12025550123"),
            "service": dict(twilio_messaging_service_sid="MG" + "d" * 32),
            "token": dict(twilio_auth_token="rotated-fixture"),
        }
        rt.settings = replace(rt.settings, **changes[change])
    await rt.store.close()
    await rt.store.init()
    await sms.recover()
    await sms.drain()
    row = await rt.store._one("SELECT * FROM sms_inbox WHERE sid=?", (sid(3),))
    assert row["state"] == "canceled" and row["body"] == row["destination"] == ""
    assert not row["case_id"] and not row["receipt"]
    assert not sent and not await rt.store.list_cases() and not any(sc.calls.values())
