"""Six concurrent investigations, synthetic signed webhooks, final voice transcripts and scripted providers."""
import asyncio
import json
from dataclasses import replace
from time import perf_counter

import httpx
import pytest
from twilio.request_validator import RequestValidator

from app import orchestrator as orch, report
from app.channels import sms, telegram
from app.channels.telegram_api import TelegramAPI
from app.guidance import GUIDANCE
from app.networks import compute_networks
from app.persona.memory import memory
from app.report import write_case_report
from app.voice import state
from app.web.api import case_detail
from test_b_telegram import SECRET, TOKEN, _update
from test_phase5_sms import ACCOUNT, SENDER, TO, URL, messaging  # noqa: F401
from test_v3_orch_support import drain, v3  # noqa: F401
from test_v3_voice_fakes import until

SHARED = "joint.demo@okaxis"
HELP = f'I received "Pay to UPI {SHARED} immediately." Is it safe?'
OPENINGS = {
    "sms": f"Pay INR 321 to UPI {SHARED} for the courier fee.",
    "telegram": f"Pay INR 654 to UPI {SHARED} to unlock your card.",
    "call": "Pay INR 987 to UPI separate.demo@okaxis for the fine.",
}
HELP_PHONE = "+12025550113"


@pytest.fixture
async def bot(messaging, monkeypatch):
    rt = messaging[0]
    rt.settings = replace(rt.settings, telegram_webhook_secret=SECRET, telegram_bot_token=TOKEN,
                          voice_enabled=True, twilio_phone_number=TO)
    monkeypatch.setattr(report, "write_case_report", write_case_report)
    state.reset()
    sent = []

    def reply(request):
        if request.url.path.endswith("/sendMessage"):
            sent.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": len(sent)}})
        return httpx.Response(200, json={"ok": True, "result": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        monkeypatch.setattr(telegram, "_api", TelegramAPI(TOKEN, client=client))
        try:
            yield sent
        finally:
            await telegram.drain()
            state.reset()


async def test_parallel_six_cases_isolation_closure_restart_and_rejection(messaging, bot):
    rt, sc, receive, sent, client = messaging
    measurements = {}

    async def timed(name, work):
        start = perf_counter()
        result = await work
        measurements[name] = round(1000 * (perf_counter() - start), 2)
        return result

    async def tg(update_id, chat, text):
        response = await client.post("/telegram/webhook", json=_update(update_id, chat_id=chat, text=text),
                                     headers={"X-Telegram-Bot-Api-Secret-Token": SECRET})
        assert response.status_code == 200

    async def voice(i, text=None):
        call_sid = f"CA{i:032x}"
        data = {"AccountSid": ACCOUNT, "CallSid": call_sid, "From": SENDER if i == 1 else HELP_PHONE, "To": TO}
        path = "/voice/incoming" if text else "/voice/status"
        if not text:
            data.update(CallStatus="completed", CallDuration="39")
        signature = RequestValidator(rt.settings.twilio_auth_token).compute_signature(URL + path, data)
        response = await client.post(path, data=data, headers={"X-Twilio-Signature": signature})
        if not text:
            assert response.status_code == 204
            return
        assert response.status_code == 200 and "<Connect>" in response.text
        cid = state.get_call(call_sid).case_id
        await orch.handle_call_transcript(cid, "caller", "partial words", False)
        nudge = await orch.handle_call_transcript(cid, "caller", text, True)
        if text == HELP:
            assert GUIDANCE["en"] in nudge
            await orch.handle_call_transcript(cid, "persona", GUIDANCE["en"], True, delivery="played")

    async def settle():
        await asyncio.gather(sms.drain(), telegram.drain())
        await drain()

    # Hold all three investigations at the scripted providers. The other three must still receive guidance.
    gate = sc.gates["detect_fast"] = sc.gates["recheck"] = sc.gates["call_batch"] = asyncio.Event()
    start = perf_counter()
    try:
        async with asyncio.timeout(10):
            await asyncio.gather(
                timed("sms_ack", receive(1, OPENINGS["sms"])), timed("sms_help_ack", receive(2, HELP, From=HELP_PHONE)),
                timed("telegram_ack", tg(1, 101, OPENINGS["telegram"])), timed("telegram_help_ack", tg(2, 102, HELP)),
                timed("voice_setup_and_final_line", voice(1, OPENINGS["call"])),
                timed("voice_help_setup_and_final_lines", voice(2, HELP)))
            await until(lambda: sc.calls["detect"] == 2 and sc.calls["call_batch"] and sent and bot, timeout=5)
            assert [m["text"] for m in bot] == [GUIDANCE["en"]] == [m[1] for m in sent]
            assert len(await rt.store.list_cases()) == 6
    finally:
        gate.set()
    await timed("release_to_replies", settle())
    assert len(sent) == len(bot) == 2 and sc.calls["persona"] == 2
    cases = {}
    for case in await rt.store.list_cases():
        channel, cid, help_case = case["channel"], case["id"], bool(case["victim_report"])
        cases[channel, help_case] = cid
        history = (await memory.get(cid))["history"]
        assert [m["text"] for m in history if m["role"] == "scammer"] == [HELP if help_case else OPENINGS[channel]]
        facts = await rt.store.list_intel(cid)
        if help_case:
            assert case["assistance_kind"] == "help" and not facts
            assert not any(call["case_id"] == cid for call in rt.cerebras.calls)
        else:
            assert case["fraud_assessment"] == "suspected"
            amount = {"sms": "INR 321", "telegram": "INR 654", "call": "INR 987"}[channel]
            assert {f["value"] for f in facts if f["kind"] == "amount"} == {amount}
    assert len(cases) == 6
    linked = {cases["sms", False], cases["telegram", False]}
    network, = await compute_networks(rt.store)
    assert set(network["case_ids"]) == linked
    item, = network["shared"]
    assert item["value"] == SHARED and item["field"] == "upi"
    assert {s["case_id"] for s in item["evidence"] if s["message_id"]} == linked

    async def finish():
        await asyncio.gather(voice(1), voice(2), tg(3, 101, "/stop"), tg(4, 102, "/stop"),
                             receive(3, "Bye."), receive(4, "Bye.", From=HELP_PHONE))
        await settle()

    await timed("close_to_six_reports", finish())
    assert sc.calls["report"] == 3
    prior = {}
    for (channel, help_case), cid in cases.items():
        detail = await case_detail(cid)
        case, saved = detail["case"], detail["report_state"]
        assert case["status"] == "closed" and case["completed_at"]
        assert saved["status"] == "available" and saved["report"]["version"] == 1
        assert saved["report"]["channel"] == channel
        assert saved["report"]["completion_reason"] == case["completion_reason"]
        assert saved["report"]["generated_by"] == ("deterministic" if help_case else "cerebras")
        assert case["communication_stats"] == saved["report"]["communication_stats"]
        prior[cid] = saved
    measurements["open_to_verified_reports"] = round(1000 * (perf_counter() - start), 2)

    # An actual evidence review removes the link. A restart and replay of terminal callbacks must preserve it.
    reviewed = cases["sms", False]
    response = await client.post(f"/api/v1/cases/{reviewed}/evidence/review",
                                 headers={"Authorization": "Bearer " + rt.settings.dashboard_token},
                                 json={"kind": "upi", "value": SHARED, "decision": "rejected"})
    assert response.status_code == 200 and not await compute_networks(rt.store)
    before = sc.calls.copy()
    orch.reset_state()
    state.reset()
    memory._cases.clear()
    await rt.store.close()
    await rt.store.init()
    await sms.recover()
    await finish()
    assert len(await rt.store.list_cases()) == 6 and not await compute_networks(rt.store)
    for cid, previous in prior.items():
        current = (await case_detail(cid))["report_state"]
        assert current["status"] == ("outdated" if cid in linked else "available")
        assert current["versions"] == previous["versions"]
    assert sc.calls == before and len(sent) == len(bot) == 2
    print(json.dumps({"scope": "one local ASGI run with synthetic transcripts and scripted providers",
                      "case_counts": {"sms": 2, "telegram": 2, "voice": 2}, "reports": len(prior),
                      "shared_identifiers_before_review": 1, "shared_identifiers_after_review": 0,
                      "scripted_calls": before, "moderation_calls": len(rt.openai.moderated),
                      "sms_sends": len(sent), "telegram_sends": len(bot), "elapsed_ms": measurements}, sort_keys=True))


async def test_external_sender_does_not_get_a_roleplay_prompt(tmp_path):
    from types import SimpleNamespace
    from test_a2_fakes import install
    from test_a2_persona import _ok_handler

    rt = await install(tmp_path, _ok_handler)
    try:
        result, error = await orch._run_persona(
            SimpleNamespace(case_id="external"), [{"role": "scammer", "text": "I am calling about a bill."}],
            [], "en", "bait", ["phone", "bank_account", "upi"])
        assert result and not error
        system, data = rt.cerebras.calls[0]["messages"]
        assert "STRATEGY (neutral)" in system["content"]
        assert "STRATEGY (bait)" not in system["content"] and "may_ask" not in data["content"]
    finally:
        await rt.store.close()


async def test_graceful_shutdown_finishes_reports_started_by_delivery(monkeypatch):
    from app.main import drain_channels
    from app.orchestrator import state as jobs
    completed = []

    async def report_job():
        await asyncio.sleep(0)
        completed.append("written")

    async def delivery():
        jobs.spawn(report_job())

    monkeypatch.setattr(sms, "drain", delivery)
    await drain_channels()
    assert completed == ["written"] and not jobs._tasks
