"""Review P1: a sender who says goodbye before message 15, or stops writing, no longer leaves the case engaged for
ever. close_quiet_cases closes it (sender_left after GOODBYE_CLOSE_MINUTES, inactive after IDLE_CLOSE_HOURS) and
the report is written."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import app.orchestrator as orch
from test_a2_fakes import a2_cleanup, install  # noqa: F401
from test_a2_orchestrator import _drain, _new_case, fakes, persona_handler  # noqa: F401

pytestmark = pytest.mark.usefixtures("a2_cleanup")


async def _age(rt, cid, minutes):
    """Pretend the case's messages were written this many minutes ago."""
    ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    await rt.store.db.execute("UPDATE messages SET ts=? WHERE case_id=?", (ts, cid))
    await rt.store.db.commit()


async def _chat(rt, cid, texts):
    for t in texts:
        await orch.handle_message(cid, "api", t)
    await _drain()


OPENING = ["Hello sir, I am from the SEBI desk, you won a trading bonus.", "Pay the fee to claim it today."]


async def test_early_goodbye_closes_after_the_wait(tmp_path, fakes):
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    await _chat(rt, cid, OPENING)
    # Model a legacy row where the process exited between storing the goodbye and closing.
    await rt.store.add_message(cid, "scammer", "ok bye, busy now")
    assert (await rt.store.get_case(cid))["status"] == "engaged"
    await _age(rt, cid, 30)
    assert await orch.close_quiet_cases() == []  # 30 minutes: the sender may come back
    await _age(rt, cid, 61)
    assert await orch.close_quiet_cases() == [(cid, "sender_left")]
    await _drain()
    assert (await rt.store.get_case(cid))["status"] == "closed"
    assert fakes["report"] == [cid]
    ev = [e for e in rt.bus.events if e.type == "case.summary" and e.data.get("final")]
    assert ev[-1].data["close_reason"] == "sender_left"
    assert await orch.close_quiet_cases() == []  # closed once


async def test_silence_closes_after_a_day_and_a_returning_sender_gets_a_new_case(tmp_path, fakes):
    rt = await install(tmp_path, persona_handler)
    cid = (await rt.store.get_or_create_case("telegram", "tg:quiet"))["id"]
    await _chat(rt, cid, OPENING)
    await _age(rt, cid, 23 * 60)
    assert await orch.close_quiet_cases() == []
    await _age(rt, cid, 24 * 60 + 1)
    assert await orch.close_quiet_cases() == [(cid, "inactive")]
    assert (await rt.store.get_or_create_case("telegram", "tg:quiet"))["id"] != cid


async def test_a_new_message_keeps_the_case_open(tmp_path, fakes, monkeypatch):
    rt = await install(tmp_path, persona_handler)
    cid = await _new_case(rt)
    await _chat(rt, cid, OPENING)
    await rt.store.add_message(cid, "scammer", "bye")
    await _age(rt, cid, 90)
    real = rt.store.quiet_open_cases

    async def stale(before):  # the sender writes again between the query and the close
        rows = await real(before)
        await rt.store.add_message(cid, "scammer", "wait, are you there?")
        return rows

    monkeypatch.setattr(rt.store, "quiet_open_cases", stale)
    assert await orch.close_quiet_cases() == []
    assert (await rt.store.get_case(cid))["status"] == "engaged"


async def test_case_with_no_sender_message_is_left_alone(tmp_path, fakes):
    rt = await install(tmp_path, persona_handler)
    await _new_case(rt)
    assert await orch.close_quiet_cases(datetime.now(timezone.utc) + timedelta(days=30)) == []
