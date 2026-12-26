"""No Telegram network, real message processing, SQLite and synthetic user ids."""
import asyncio
from unittest.mock import AsyncMock

import pytest

from app import orchestrator as orch
from app.channels import telegram
from app.store import Store
from test_b_telegram import _update
from test_v3_orch_support import drain, v3  # noqa: F401


@pytest.fixture
def sink(monkeypatch):
    api = AsyncMock()
    api.deliver_message.return_value = "sent"
    monkeypatch.setattr(telegram, "_api", api)
    return api


async def send(n, text, chat=42):
    await telegram.process_update(_update(n, chat_id=chat, text=text))


async def test_reset_never_resumes_and_history_survives(v3, sink):
    rt, sc = v3
    sc.opening = "scam"
    await send(1, "Pay to old.demo@okaxis")
    a, = await rt.store.list_cases()
    await send(2, "/start")
    await send(3, "Send a fee")
    b = next(c for c in await rt.store.list_cases() if c["id"] != a["id"])
    await orch.apply_review(b["id"], "not_scam")
    await drain()
    orch.reset_state()
    await send(4, "New investigation")
    rows = await rt.store.list_cases()
    assert len(rows) == 3
    assert (await rt.store.get_case(a["id"]))["status"] == "closed"
    assert await rt.store.list_intel(a["id"])
    c = next(r for r in rows if r["status"] != "closed")
    assert not await rt.store.list_reviews(c["id"])
    assert not await rt.store.list_intel(c["id"])
    assert [m["text"] for m in await rt.store.list_messages(c["id"]) if m["role"] == "scammer"] == ["New investigation"]


async def test_no_empty_sessions_even_across_resets(v3, sink):
    rt, sc = v3
    await send(1, "/start")
    await send(2, "/start")
    assert (await rt.store.dashboard_totals(600))["cases"] == 0
    assert not sc.reports
    await send(3, "Hello")
    a, = await rt.store.list_cases()
    await orch.apply_review(a["id"], "not_scam")
    await send(4, "/start")
    await send(5, "/start")
    assert len(await rt.store.list_cases()) == 1
    await send(6, "Fresh")
    assert len(await rt.store.list_cases()) == 2


async def test_parallel_delivery_and_recovery(v3, sink):
    rt, _ = v3
    await asyncio.gather(send(1, "One"), send(2, "Two"), send(3, "Different chat", 43))
    rows = await rt.store.list_cases()
    assert len(rows) == 2
    a = next(c["id"] for c in rows if c["external_id"] == "tg:42")
    assert await rt.store.count_messages(a, "scammer") == 2
    assert 2 <= sink.deliver_message.await_count <= 3
    await drain()
    orch.reset_state()
    await send(4, "Three")
    assert await rt.store.count_messages(a, "scammer") == 3


async def test_preexisting_multiple_open_cases_and_duplicate_after_restart(tmp_path):
    path = str(tmp_path / "old.db")
    store = Store(path)
    await store.init()
    a = await store.new_case("telegram", "tg:9")
    b = await store.new_case("telegram", "tg:9")
    await store.update_case(b["id"], status="closed")
    assert await store.mark_seen("tg:101")
    await store.close()
    store = Store(path)
    await store.init()
    try:
        assert not await store.mark_seen("tg:101")
        c = await store.get_or_create_case("telegram", "tg:9")
        assert c["id"] not in (a["id"], b["id"])
        assert await store.get_case(a["id"])
    finally:
        await store.close()


async def test_stop_during_model_work_closes_once_without_a_reply(v3, sink):
    from test_v3_voice_fakes import until

    rt, sc = v3
    gate = sc.gates["detect_fast"] = asyncio.Event()
    first = asyncio.create_task(send(1, "Please pay a registration fee of INR 500."))
    try:
        await until(lambda: sc.calls["detect"] == 1)
        await asyncio.wait_for(send(2, "/stop"), 2)
        await send(3, "/stop")
        original, = await rt.store.list_cases()
        assert original["status"] == "closed"
        assert await rt.store.count_messages(original["id"], "scammer") == 1
        assert (await rt.store.last_transition(original["id"], "mode"))["reason_code"] == "telegram_stop"
    finally:
        gate.set()
        await first
    await drain()
    assert sc.calls["report"] == 1 and not sink.deliver_message.called and not sink.send_message.called
    await send(4, "A completely different question")
    assert len(await rt.store.list_cases()) == 2


async def test_reset_separates_cases_and_never_imports_unsupported_content(v3, sink):
    rt, sc = v3
    await send(1, "Pay to first.demo@okaxis")
    await drain()
    before = sc.calls.copy()
    await telegram.process_update(_update(2, document={"file_id": "fake"}, caption="Pay INR 500"))
    await telegram.process_update(_update(3, voice={"file_id": "fake"}))
    await send(4, "/help")
    assert sc.calls == before
    previous, = await rt.store.list_cases()
    assert await rt.store.count_messages(previous["id"], "scammer") == 1
    await send(5, "/reset")
    await send(6, "What does this mean?")
    await drain()
    current = await rt.store.current_case("telegram", "tg:42")
    assert current["id"] != previous["id"]
    assert not await rt.store.list_intel(current["id"])
    assert (await rt.store.last_transition(previous["id"], "mode"))["reason_code"] == "telegram_reset"
    assert sc.calls["report"] == 1


async def test_versioned_consent_requires_notice_and_withdrawal(v3, sink):
    from dataclasses import replace
    from app.channels.identity import conversation_ref, has_consent

    rt, sc = v3
    rt.settings = replace(rt.settings, app_mode="live", telegram_webhook_secret="synthetic",
                          consent_required=True, consent_notice_version="v1")
    ref = conversation_ref("telegram", "42", "synthetic")
    sink.deliver_message.return_value = "unknown"
    await send(1, "My password is PRIVATE")
    assert not await has_consent(rt.store, ref, "notice:v1")
    sink.deliver_message.return_value = "accepted"
    await send(2, "/agree")
    assert await has_consent(rt.store, ref, "notice:v1")
    assert not await rt.store.list_cases() and not any(sc.calls.values())
    await send(3, "/agree")
    assert await has_consent(rt.store, ref, "v1")
    await send(4, "Hello")
    case, = await rt.store.list_cases()
    assert case["external_id"] == ref
    assert "PRIVATE" not in str(await rt.store.list_messages(case["id"]))
    rt.settings = replace(rt.settings, consent_notice_version="v2")
    await send(5, "This is private")
    assert await has_consent(rt.store, ref, "notice:v2")
    assert await rt.store.count_messages(case["id"], "scammer") == 1
    await send(6, "/agree")
    await send(7, "/stop")
    await drain()
    assert (await rt.store.get_case(case["id"]))["status"] == "closed"
    assert not await has_consent(rt.store, ref, "v2")
    await send(8, "This should need consent again")
    assert len(await rt.store.list_cases()) == 1


async def test_live_reference_preserves_current_legacy_private_chat(v3, sink):
    from dataclasses import replace
    from app.channels.identity import conversation_ref

    rt, _ = v3
    await send(1, "Hello")
    case, = await rt.store.list_cases()
    await drain()
    rt.settings = replace(rt.settings, app_mode="live", telegram_webhook_secret="synthetic")
    await send(2, "Hello again")
    same, = await rt.store.list_cases()
    assert same["id"] == case["id"]
    assert same["external_id"] == conversation_ref("telegram", "42", "synthetic")
    assert await rt.store.count_messages(case["id"], "scammer") == 2


async def test_webhook_redelivery_survives_restart_and_does_not_dedup_by_body(v3, sink):
    from dataclasses import replace
    import httpx
    from fastapi import FastAPI
    from app.events import Bus

    rt, sc = v3
    rt.settings = replace(rt.settings, telegram_bot_token="fake", telegram_webhook_secret="synthetic")
    app = FastAPI()
    app.include_router(telegram.router)
    sink.deliver_message.return_value = "accepted"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        async def post(i):
            response = await client.post("/telegram/webhook", json=_update(i, text="Pay INR 500 today"),
                                         headers={"X-Telegram-Bot-Api-Secret-Token": "synthetic"})
            assert response.status_code == 200
            await telegram.drain()
            await drain()

        await post(1)
        case, = await rt.store.list_cases()
        before = sc.calls.copy()
        orch.reset_state()
        await rt.store.close()
        await rt.store.init()
        rt.bus = Bus(rt.store)
        await post(1)
        assert before == sc.calls and sink.deliver_message.await_count == 1
        await post(2)
        assert not telegram._tasks
        same, = await rt.store.list_cases()
        assert same["id"] == case["id"]
        assert await rt.store.count_messages(case["id"], "scammer") == 2
        assert sink.deliver_message.await_count == 2
        assert [m["delivery"] for m in await rt.store.list_messages(case["id"])
                if m["role"] == "persona"] == ["accepted", "accepted"]


@pytest.fixture
async def webhook(v3, sink):
    from dataclasses import replace

    import httpx
    from fastapi import FastAPI

    rt, _ = v3
    rt.settings = replace(rt.settings, telegram_bot_token="fake", telegram_webhook_secret="synthetic")
    app = FastAPI()
    app.include_router(telegram.router)
    sink.deliver_message.return_value = "accepted"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                 headers={"X-Telegram-Bot-Api-Secret-Token": "synthetic"}) as client:
        async def receive(i, text):
            return await client.post("/telegram/webhook", json=_update(i, text=text))

        yield receive
        await telegram.drain()


async def restart_store(rt):
    from app.events import Bus

    await telegram.drain()
    await drain()
    orch.reset_state()
    await rt.store.close()
    await rt.store.init()
    rt.bus = Bus(rt.store)


async def test_stop_ack_waits_for_committed_withdrawal_and_closure(v3, sink, webhook, monkeypatch):
    from dataclasses import replace

    from app.channels.identity import conversation_ref, has_consent, set_consent

    rt, sc = v3
    rt.settings = replace(rt.settings, app_mode="live", consent_required=True, consent_notice_version="v1")
    ref = conversation_ref("telegram", "42", "synthetic")
    await set_consent(rt.store, ref, "v1")
    await send(1, "Hello")
    case = await rt.store.current_case("telegram", ref)
    closing, gate = asyncio.Event(), asyncio.Event()
    original = orch.finish_text

    async def delayed(*args):
        closing.set()
        await gate.wait()
        await original(*args)

    monkeypatch.setattr(orch, "finish_text", delayed)
    first = asyncio.create_task(webhook(2, "/stop"))
    duplicate = asyncio.create_task(webhook(2, "/stop"))
    try:
        await asyncio.wait_for(closing.wait(), 2)
        assert not first.done() and not duplicate.done()
        assert not await has_consent(rt.store, ref, "v1")
        assert not await rt.store._one("SELECT key FROM seen_keys WHERE key='tg:2'")
    finally:
        gate.set()
    assert all(r.status_code == 200 for r in await asyncio.gather(first, duplicate))
    assert (await rt.store.get_case(case["id"]))["completion_reason"] == "telegram_stop"
    await restart_store(rt)
    assert not await has_consent(rt.store, ref, "v1")
    assert sc.calls["report"] == 1
    # Replaying an acknowledged stop must never cancel a newer conversation.
    await set_consent(rt.store, ref, "v1")
    await send(3, "A new investigation")
    assert (await webhook(2, "/stop")).status_code == 200
    assert await has_consent(rt.store, ref, "v1")
    assert (await rt.store.current_case("telegram", ref))["id"] != case["id"]


async def test_failed_stop_is_retryable_after_restart(v3, sink, webhook, monkeypatch):
    rt, sc = v3
    await send(1, "Hello")
    case, = await rt.store.list_cases()
    original = orch.finish_text

    async def unavailable(*args):
        raise RuntimeError("interrupted close")

    monkeypatch.setattr(orch, "finish_text", unavailable)
    failed = await webhook(2, "/stop")
    assert failed.status_code == 503 and "interrupted close" not in failed.text
    await restart_store(rt)
    monkeypatch.setattr(orch, "finish_text", original)
    assert (await webhook(2, "/stop")).status_code == 200
    assert (await rt.store.get_case(case["id"]))["status"] == "closed"
    await drain()
    assert sc.calls["report"] == 1


async def test_webhook_waits_only_for_masked_sender_and_orders_stop(v3, sink, webhook, monkeypatch):
    rt, sc = v3
    entered, gate = asyncio.Event(), asyncio.Event()
    model = sc.gates["detect_fast"] = asyncio.Event()
    original = rt.store.add_message

    async def paused(*args, **kwargs):
        entered.set()
        await gate.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(rt.store, "add_message", paused)
    first = asyncio.create_task(webhook(1, "Pay ₹450 now. My OTP is 678442."))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert not first.done()
        control = asyncio.create_task(webhook(2, "/stop"))
        gate.set()
        async with asyncio.timeout(3):
            assert (await first).status_code == 200
            assert (await control).status_code == 200
            case, = await rt.store.list_cases()
            assert case["status"] == "closed"
            sender, = await rt.store.list_messages(case["id"])
            assert sender["role"] == "scammer" and "[redacted]" in sender["text"]
            assert "678442" not in sender["text"]
    finally:
        gate.set()
        model.set()
        await telegram.drain()
    assert not sink.deliver_message.called and not sink.send_message.called


@pytest.mark.parametrize("sender_committed", [False, True], ids=["before-sender", "after-sender"])
async def test_retry_handles_interrupted_observation_without_duplicate_reply(
        v3, sink, webhook, monkeypatch, sender_committed):
    rt, _ = v3
    original_seen = rt.store.mark_seen
    original_write = rt.store.add_message

    async def interrupted_receipt(key):
        if key == "tg:7":
            raise RuntimeError("interrupted receipt")
        return await original_seen(key)

    async def interrupted_sender(*args, **kwargs):
        raise RuntimeError("interrupted sender")

    if sender_committed:
        monkeypatch.setattr(rt.store, "mark_seen", interrupted_receipt)
    else:
        monkeypatch.setattr(rt.store, "add_message", interrupted_sender)
    text = "Transfer ₹345 immediately. My PIN is 3571."
    assert (await webhook(7, text)).status_code == 503
    await restart_store(rt)
    receipts = await rt.store._all("SELECT key FROM seen_keys")
    case, = await rt.store.list_cases()
    assert receipts == [{"key": f"tg:7:pending:{case['id']}:0"}]
    monkeypatch.setattr(rt.store, "mark_seen", original_seen)
    monkeypatch.setattr(rt.store, "add_message", original_write)
    assert (await webhook(7, text)).status_code == 200
    await telegram.drain()
    case, = await rt.store.list_cases()
    assert await rt.store.count_messages(case["id"], "scammer") == 1
    assert sink.deliver_message.await_count == 1 and not sink.send_message.called
    assert await rt.store._all("SELECT key FROM seen_keys") == [{"key": "tg:7"}]


async def test_interrupted_stop_receipt_does_not_close_a_later_session(v3, webhook, monkeypatch):
    rt, sc = v3
    await send(1, "First conversation")
    seen = rt.store.mark_seen

    async def interrupted(key):
        if key == "tg:2":
            raise RuntimeError("interrupted after closing")
        return await seen(key)

    monkeypatch.setattr(rt.store, "mark_seen", interrupted)
    assert (await webhook(2, "/stop")).status_code == 503
    await restart_store(rt)
    monkeypatch.setattr(rt.store, "mark_seen", seen)
    assert not await rt.store.current_case("telegram", "tg:42")
    assert (await webhook(3, "New conversation")).status_code == 200
    current = await rt.store.current_case("telegram", "tg:42")
    assert (await webhook(2, "/stop")).status_code == 200
    assert (await rt.store.current_case("telegram", "tg:42"))["id"] == current["id"]
    assert sc.calls["report"] == 1


def test_contended_chat_lock_is_local_to_application_loop():
    async def contend():
        chat = telegram._chat_for("same-chat")
        assert chat is telegram._chat_for("same-chat")
        async with chat.lock:
            waiting = asyncio.create_task(chat.lock.acquire())
            await asyncio.sleep(0)
        await waiting
        chat.lock.release()
        return chat

    retained = asyncio.run(contend())
    assert asyncio.run(contend()) is not retained
