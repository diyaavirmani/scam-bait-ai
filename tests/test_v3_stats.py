"""Monthly and range statistics (app/stats.py) in India time, and the insights API (app/web/insights.py)."""
import base64
from datetime import datetime, timezone

import httpx
import pytest

from app import stats
from app.campaigns import match_case
from app.config import Settings
from app.events import Bus
from app.main import create_app
from app.runtime import Runtime, set_runtime
from app.store import Store

TOKEN = "insights-token"


@pytest.fixture
async def store(tmp_path):
    s = Store(str(tmp_path / "s.db"))
    await s.init()
    set_runtime(Runtime(settings=Settings(public_base_url=""), store=s, bus=Bus(s)))
    yield s
    await s.close()


async def add_case(store, created_at, channel="call", text="", **fields):
    case = await store.new_case(channel, f"{channel}:{created_at}:{len(await store.list_cases(1000))}")
    if text:
        await store.add_message(case["id"], "scammer", text)
    if fields:
        await store.update_case(case["id"], **fields)
    await store._write("UPDATE cases SET created_at = ? WHERE id = ?", (created_at, case["id"]))
    return case["id"]


def test_month_window_uses_india_midnight():
    start, end = stats.month_window("2026-12")
    assert start == datetime(2026, 11, 30, 18, 30, tzinfo=timezone.utc)
    assert end == datetime(2026, 12, 31, 18, 30, tzinfo=timezone.utc)
    assert stats.month_window("2026-01")[0] == datetime(2025, 12, 31, 18, 30, tzinfo=timezone.utc)
    assert stats.previous_month("2026-01") == "2025-12"
    for bad in ("2026-13", "2026-00", "2026-1", "26-11", "abcd-ef", "", "1999-12"):
        with pytest.raises(ValueError):
            stats.month_window(bad)
    with pytest.raises(ValueError):
        stats.date_window("2026-02-30", "2026-03-01")
    with pytest.raises(ValueError):
        stats.date_window("2026-03-02", "2026-03-01")
    with pytest.raises(ValueError):
        stats.date_window("2025-01-01", "2026-01-02")  # 367 days


async def test_ist_month_boundary_both_sides(store):
    await add_case(store, "2026-11-30T18:29:59+00:00")  # 30 Nov 23:59:59 IST
    await add_case(store, "2026-11-30T18:29:59.999999+00:00")
    await add_case(store, "2026-11-30T18:30:00+00:00")  # 1 Dec 00:00:00 IST
    await add_case(store, "2026-11-30T19:00:00Z")  # 1 Dec 00:30 IST
    await add_case(store, "2026-12-31T18:29:59+00:00")  # 31 Dec 23:59:59 IST
    await add_case(store, "2026-12-31T18:30:00+00:00")  # 1 Jan IST
    nov = await stats.monthly(store, "2026-11")
    dec = await stats.monthly(store, "2026-12")
    assert nov["totals"]["observed"] == 2 and dec["totals"]["observed"] == 3
    assert dec["period"]["start_local"] == "2026-12-01" and dec["period"]["end_local"] == "2026-12-31"
    assert dec["month_over_month"]["observed"] == {"current": 3, "previous": 2, "change": 1, "change_pct": 50.0}
    one_day = await stats.date_range(store, "2026-12-01", "2026-12-01")
    assert one_day["totals"]["observed"] == 2
    assert one_day["timezone"] == "Asia/Kolkata" and "not population statistics" in one_day["scope"]


async def test_empty_month(store):
    body = await stats.monthly(store, "2027-02")
    assert body["totals"] == dict.fromkeys(body["totals"], 0) and body["top_campaigns"] == []
    assert body["month_over_month"]["observed"] == {"current": 0, "previous": 0, "change": 0, "change_pct": None}
    assert "processed" in body["scope"] and body["synthetic"]["count"] == 0


async def test_counts_by_dimension_and_channel(store):
    day = "2026-11-10T06:00:00+00:00"
    await add_case(store, day, interaction_type="human", fraud_assessment="suspected", commercial_intent="none")
    await add_case(store, day, interaction_type="automated", automation_kind="marketing",
                   commercial_intent="promotional", fraud_assessment="legitimate")
    await add_case(store, day, interaction_type="automated", automation_kind="transactional",
                   commercial_intent="transactional", fraud_assessment="confirmed")
    await add_case(store, day, interaction_type="mixed", commercial_intent="promotional",
                   fraud_assessment="needs_review")
    await add_case(store, day)  # unknown everything
    await add_case(store, day, channel="telegram", interaction_type="human")
    body = await stats.monthly(store, "2026-11")
    assert body["totals"] == {"observed": 5, "human": 1, "automated": 2, "mixed": 1, "unknown_interaction": 1,
                              "promotional": 2, "transactional": 1, "suspected_fraud": 2, "legitimate": 1,
                              "needs_review": 1}
    assert body["breakdown"]["automation_kind"]["marketing"] == 1
    assert (await stats.monthly(store, "2026-11", channel="all"))["totals"]["observed"] == 6
    assert (await stats.monthly(store, "2026-11", channel="telegram"))["totals"]["human"] == 1
    assert (await stats.monthly(store, "2026-11", channel="sms"))["totals"]["observed"] == 0
    with pytest.raises(ValueError):
        await stats.monthly(store, "2026-11", channel="mms")


async def test_synthetic_cases_are_left_out_unless_asked(store):
    day = "2026-11-10T06:00:00+00:00"
    await add_case(store, day, interaction_type="automated")
    await add_case(store, day, interaction_type="automated", synthetic=1)
    await add_case(store, day, interaction_type="human", synthetic=1)
    body = await stats.monthly(store, "2026-11")
    assert body["totals"]["observed"] == 1 and body["synthetic"] == {
        "included": False, "count": 2, "note": stats.SYNTHETIC_NOTE + " Left out of the totals."}
    full = await stats.monthly(store, "2026-11", include_synthetic=True)
    assert full["totals"]["observed"] == 3 and full["totals"]["human"] == 1 and full["synthetic"]["included"]


async def test_top_campaigns(store):
    loan = ("Congratulations! You have a pre-approved personal loan offer of up to Rs 5,00,000 at just 10.5% "
            "interest. Zero processing fee, instant approval. To apply now press 1.")
    ids = [await add_case(store, f"2026-11-1{i}T06:00:00+00:00", text=loan.replace("5,00,000", f"{i},00,000"),
                          interaction_type="automated", automation_kind="marketing") for i in range(3)]
    for i in ids:
        await match_case(store, i)
    [top] = (await stats.monthly(store, "2026-11"))["top_campaigns"]
    assert top["calls"] == 3 and top["label"].startswith("marketing")


def basic(password):
    return {"Authorization": "Basic " + base64.b64encode(f"u:{password}".encode()).decode()}


@pytest.fixture
async def api(tmp_path):
    async def make(token=""):
        s = Store(str(tmp_path / f"api{token}.db"))
        await s.init()
        settings = Settings(public_base_url="", dashboard_token=token)
        set_runtime(Runtime(settings=settings, store=s, bus=Bus(s)))
        app = create_app(settings, run_startup=False)
        opened.append(s)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test"), s
    opened: list = []
    yield make
    for s in opened:
        await s.close()


@pytest.mark.parametrize("path", [
    "/api/v1/insights/monthly?month=2026-13", "/api/v1/insights/monthly?month=nov", "/api/v1/insights/range",
    "/api/v1/insights/range?start=2026-11-01", "/api/v1/insights/range?start=2026-11-31&end=2026-12-01",
    "/api/v1/insights/range?start=2026-12-02&end=2026-12-01", "/api/v1/insights/range?start=1/11/2026&end=x",
    "/api/v1/insights/range?start=2025-01-01&end=2026-06-01", "/api/v1/insights/monthly?month=2026-11&channel=x",
    "/api/v1/campaigns?start=2026-11-01", "/api/v1/campaigns?start=2026-11-01&end=bad"])
async def test_api_rejects_bad_input_with_400(api, path):
    client, _ = await api()
    async with client as c:
        r = await c.get(path)
    assert r.status_code == 400, r.text


async def test_api_answers(api):
    client, s = await api()
    await add_case(s, "2026-11-30T18:30:00+00:00", interaction_type="automated")
    async with client as c:
        dec = (await c.get("/api/v1/insights/monthly?month=2026-12")).json()
        assert dec["totals"]["automated"] == 1 and dec["previous_month"] == "2026-11" and dec["scope"]
        rng = await c.get("/api/v1/insights/range?start=2026-11-01&end=2026-11-30")
        assert rng.status_code == 200 and rng.json()["totals"]["observed"] == 0
        assert (await c.get("/api/v1/insights/monthly")).status_code == 200  # current month by default
        listing = (await c.get("/api/v1/campaigns?start=2026-11-01&end=2026-12-31")).json()
        assert listing["campaigns"] == [] and "lead" in listing["note"]
        assert (await c.get("/api/v1/campaigns/cg_000000000000")).status_code == 404
        assert (await c.get("/api/v1/campaigns/nope")).status_code == 404


INSIGHT_PATHS = ["/api/v1/insights/monthly?month=2026-11", "/api/v1/insights/range?start=2026-11-01&end=2026-11-30",
                 "/api/v1/campaigns", "/api/v1/campaigns/cg_000000000000"]


async def test_insight_routes_need_the_dashboard_token(api):
    client, _ = await api(TOKEN)
    async with client as c:
        for path in INSIGHT_PATHS:
            r = await c.get(path)
            assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic"), path
            assert (await c.get(path, headers=basic("wrong"))).status_code == 401
            assert (await c.get(path, headers=basic(TOKEN))).status_code in (200, 404), path
            assert (await c.get(path, headers={"Authorization": f"Bearer {TOKEN}"})).status_code in (200, 404)
