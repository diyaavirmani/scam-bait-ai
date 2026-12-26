"""A stop, manual finish, assistance or reset can supersede a reply at a channel boundary."""
import asyncio
from unittest.mock import AsyncMock

import pytest

from app import orchestrator as orch
from app.channels import telegram
from test_b_telegram import _update
from test_v3_orch_support import drain, new_case, v3  # noqa: F401
from test_v3_voice_fakes import until


@pytest.mark.parametrize("subsequent", ["Stop replying.", "I received this from someone else. Is it genuine?",
                                        "/start", "manual"])
async def test_delayed_telegram_typing(v3, monkeypatch, subsequent):
    rt, _ = v3
    api = AsyncMock()
    api.deliver_message.return_value = "sent"
    monkeypatch.setattr(telegram, "_api", api)
    paused, release = asyncio.Event(), asyncio.Event()

    async def delayed(api, chat, stop):
        if not paused.is_set():
            await stop.wait()
            paused.set()
            await release.wait()

    monkeypatch.setattr(telegram, "_keep_typing", delayed)
    first = asyncio.create_task(telegram.process_update(_update(1, text="Pay ₹500 to charity.sample@okaxis now.")))
    await asyncio.wait_for(paused.wait(), 4)
    cid = (await rt.store.list_cases())[0]["id"]
    try:
        if subsequent == "manual":
            await orch.finish_investigation(cid)
        else:
            await telegram.process_update(_update(2, text=subsequent))
    finally:
        release.set()
        await first
    await drain()
    rows = await rt.store.list_messages(cid)
    assert api.deliver_message.await_count == int(subsequent.startswith("I received"))
    assert all(m["delivery"] != "pending" for m in rows)


@pytest.mark.parametrize("subsequent", ["Stop replying.", "manual"])
async def test_guidance_pending(v3, monkeypatch, subsequent):
    rt, _ = v3
    cid = await new_case(rt, "api")
    paused, release = asyncio.Event(), asyncio.Event()
    save = orch._remember

    async def delayed(st, role, *args, **kw):
        if role == "persona" and not paused.is_set():
            paused.set()
            await release.wait()
        return await save(st, role, *args, **kw)

    monkeypatch.setattr(orch, "_remember", delayed)
    first = asyncio.create_task(orch.handle_message(cid, "api", "I lost my money to a scammer."))
    await asyncio.wait_for(paused.wait(), 4)
    second = None
    try:
        if subsequent == "manual":
            await orch.finish_investigation(cid)
        else:
            second = asyncio.create_task(orch.handle_message(cid, "api", subsequent))
            await until(lambda: orch._states[cid].scammer_count == 2)
    finally:
        release.set()
        reply = await first
        if second:
            await second
    assert not reply.text
    assert not any(e.type == "persona.reply" for e in await rt.store.events_for_case(cid))


async def test_stop_write_failure(v3, monkeypatch):
    rt, _ = v3
    cid = await new_case(rt, "api")

    async def fail(*args, **kw):
        raise RuntimeError("Database unavailable")

    monkeypatch.setattr(rt.store, "add_message", fail)
    reply = await orch.handle_message(cid, "api", "Stop replying.")
    assert reply.degraded and not reply.text
