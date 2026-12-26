"""GET /api/v1/dashboard: one request for the whole dashboard, totals over every case, and an engagement figure that
does not count the time a sender was away (review P2: 201 requests per load, "Scammer Minutes Wasted")."""
import httpx
import pytest
from fastapi import FastAPI

import app.web as web
from app.config import Settings
from app.events import Bus
from app.runtime import Runtime, set_runtime
from app.store import Store
from app.web.summary import REPLY_GAP_LIMIT_S


@pytest.fixture
async def env(tmp_path):
    store = Store(str(tmp_path / "d.db"))
    await store.init()
    set_runtime(Runtime(settings=Settings(), store=store, bus=Bus(store)))
    a = FastAPI()
    a.include_router(web.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=a), base_url="http://test") as client:
        yield store, client
    await store.close()


async def _msg(store, cid, role, ts, delivery=""):
    mid = await store.add_message(cid, role, role + " text", delivery=delivery)
    await store.db.execute("UPDATE messages SET ts=? WHERE id=?", (ts, mid))
    await store.db.commit()
    return mid


def _t(minute: int, second: int = 0) -> str:
    return f"2026-12-01T10:{minute:02d}:{second:02d}+00:00"


async def test_engagement_counts_answers_and_leaves_out_long_waits(env):
    store, client = env
    scam = (await store.new_case("telegram", "tg:1"))["id"]
    await store.update_case(scam, verdict="scam", status="engaged")
    await _msg(store, scam, "scammer", _t(0))
    await _msg(store, scam, "persona", _t(0, 10), "sent")
    await _msg(store, scam, "scammer", _t(1, 10))  # answered after 60 s: counted
    await _msg(store, scam, "persona", _t(1, 20), "sent")
    await _msg(store, scam, "scammer", _t(59))  # answered after about 58 min: a reply, but the wait is left out
    await _msg(store, scam, "persona", _t(59, 5), "failed")
    await _msg(store, scam, "scammer", _t(59, 30))  # the sender never saw the failed reply: not an answer
    legit = (await store.new_case("telegram", "tg:2"))["id"]
    await store.update_case(legit, verdict="not_scam")
    await _msg(store, legit, "scammer", _t(0))
    await _msg(store, legit, "persona", _t(0, 5), "sent")
    await _msg(store, legit, "scammer", _t(0, 50))  # legitimate conversations never count
    victim = (await store.new_case("telegram", "tg:3"))["id"]
    await store.update_case(victim, verdict="scam", victim_report=1)
    await _msg(store, victim, "scammer", _t(0))
    await _msg(store, victim, "persona", _t(0, 5), "sent")
    await _msg(store, victim, "scammer", _t(0, 45))  # guidance for a victim is not baiting

    d = (await client.get("/api/v1/dashboard")).json()
    t = d["totals"]
    assert t["sender_replies"] == 2 and t["long_gaps"] == 1
    assert t["reply_minutes"] == 1.0  # the old figure (first to last message) would be 59.5 minutes here
    assert t["confirmed_scams"] == 0 and t["suspected_scams"] == 1 and t["not_scam"] == 1 and t["victim_reports"] == 1
    assert t["undelivered_replies"] == 1
    assert REPLY_GAP_LIMIT_S == 600 and "lower bound" in d["definitions"]["reply_minutes"]


async def test_one_request_carries_list_counts_intel_and_feed(env):
    store, client = env
    ids = []
    for n in range(7):
        cid = (await store.new_case("telegram", f"tg:{n}"))["id"]
        ids.append(cid)
        mid = await store.add_message(cid, "scammer", f"pay to x{n}.y@okhdfc")
        await store.add_intel(cid, "upi", f"x{n}.y@okhdfc", mid)
    await store.update_case(ids[0], verdict="scam")
    await store.add_intel(ids[0], "email", "made.up@example.com", None, grounded=False)
    await store.new_case("call", "call:CA9")  # no messages yet: not counted as needing review

    d = (await client.get("/api/v1/dashboard", params={"limit": 5})).json()
    assert d["total_cases"] == 8 and len(d["cases"]) == 5
    assert d["totals"]["needs_review"] == 6 and d["totals"]["confirmed_scams"] == 0
    assert d["totals"]["suspected_scams"] == 1
    assert d["totals"]["identifiers_from_sender"] == 1 and d["totals"]["model_only_suggestions"] == 1
    row = next(c for c in d["cases"] if c["id"] == ids[0])
    assert row["turns"] == 1 and row["message_count"] == 1 and row["intel_count"] == 1
    listed = {c["id"] for c in d["cases"]}
    assert {i["case_id"] for i in d["intel"]} <= listed
    made_up = [i for i in d["intel"] if i["kind"] == "email"]
    assert len(made_up) == 1 and made_up[0]["grounded"] == 0 and made_up[0]["verdict"] == "scam"
    assert next(i for i in d["intel"] if i["case_id"] == ids[0] and i["kind"] == "upi")["source"] is None
    assert len(d["feed"]) == 7 and d["feed"][0]["id"] < d["feed"][-1]["id"]
    assert len(d["scammer_times"]) == 7

    assert d["has_more"] is True
    last = d["cases"][-1]
    unlisted = next(i for i in ids if i not in listed)
    await store.update_case(unlisted, status="engaged")  # an older case gets news and moves to the first page
    nxt = (await client.get("/api/v1/dashboard", params={"limit": 5, "before": last["updated_at"],
                                                          "before_id": last["id"]})).json()
    later = {c["id"] for c in nxt["cases"]}
    assert not listed & later and unlisted not in later and nxt["has_more"] is False
    first = {c["id"] for c in (await client.get("/api/v1/dashboard", params={"limit": 5})).json()["cases"]}
    assert unlisted in first and len(listed | first | later) == 8  # nothing skipped


async def test_dashboard_query_count_does_not_grow_with_cases(env):
    store, client = env
    calls = []
    real = store._all

    async def counting(sql, params=()):
        calls.append(sql)
        return await real(sql, params)

    store._all = counting
    for n in range(30):
        cid = (await store.new_case("telegram", f"tg:{n}"))["id"]
        await store.add_message(cid, "scammer", "hello")
    calls.clear()
    assert (await client.get("/api/v1/dashboard", params={"limit": 30})).status_code == 200
    few = len(calls)
    for n in range(30, 90):
        await store.new_case("telegram", f"tg:{n}")
    calls.clear()
    assert (await client.get("/api/v1/dashboard", params={"limit": 90})).status_code == 200
    assert len(calls) == few <= 6


async def test_dashboard_reads_the_event_keys_the_server_sends(env, monkeypatch):
    """The dashboard store and the server must agree on event payload keys (a mismatch fails silently in the UI)."""
    import re
    from pathlib import Path

    import app.orchestrator as orch
    sent = []

    async def capture(ev):
        sent.append(ev)
    monkeypatch.setattr("app.events.emit", capture)
    await orch.record_delivery("c_000000000001", "telegram", 7, "failed")
    keys = set(sent[0].data)
    src = (Path(__file__).resolve().parent.parent / "dashboard/src/lib/store.ts").read_text(encoding="utf-8")
    used = set(re.findall(r"message\.delivery[\s\S]{0,200}?delivery: d\.(\w+)", src))
    assert used and used <= keys, (used, keys)
