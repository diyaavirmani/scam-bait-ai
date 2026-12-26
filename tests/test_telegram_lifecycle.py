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
