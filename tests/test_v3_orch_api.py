"""P0-5 detector phrases and P0-10 API: the loss-report rule, GET /api/v1/cases/{id}/state,
GET /api/v1/sessions/active, and the dashboard totals against the authoritative fields."""
from __future__ import annotations

import pytest

import app.orchestrator as orch
from app.guidance import reports_loss
from test_v3_orch_support import SCAM_LINE, assert_agree, caller, client, drain, new_case, v3  # noqa: F401

FIRES = [
    "I lost money to a scam. Can you help me?",
    "Mere paise kat gaye hain.",
    "Maine galti se paise transfer kar diye.",
    "I transferred 5000 to the wrong UPI ID yesterday",
    "मैंने गलती से पैसे ट्रांसफर कर दिए",
    "Sir, I lost 20000 to a fake loan app",
]
DOES_NOT_FIRE = [
    'he told me "I lost money"',
    "He said: I lost money",
    "They wrote \u201cI got scammed\u201d on the form",
    "what if I lose money",
    "if you lost money",
    "If I lost money to a scam, who do I call?",
    "agar mere paise kat gaye to kya hoga",
    "you will lose money",
    "your account will be debited",
    "maine galti se aapko paise bhej diye",
    "I sent you Rs 5000 by mistake",
    "मैंने गलती से आपको पैसे भेज दिए",
]


@pytest.mark.parametrize("text", FIRES)
def test_loss_reports_fire(text):
    assert reports_loss(text)


@pytest.mark.parametrize("text", DOES_NOT_FIRE)
def test_quotes_hypotheticals_threats_and_refund_openers_do_not_fire(text):
    assert not reports_loss(text)


async def test_state_endpoint_and_active_sessions(v3):
    rt, sc = v3
    sc.decision = "scam"
    call = await new_case(rt, "call", "call:api1")
    await caller(call, SCAM_LINE)
    chat = await new_case(rt, "api", "api:api1")
    sc.opening = "not_scam"
    await orch.handle_message(chat, "api", "Is the meeting at 4?")
    done = await new_case(rt, "api", "api:api2")
    await orch.handle_message(done, "api", "Is the meeting at 5?")
    await orch.apply_review(done, "not_scam", "", "a")
    await drain()
    async with client() as c:
        st = (await c.get(f"/api/v1/cases/{call}/state")).json()
        assert st["state"]["fraud"] == "suspected" and st["state"]["mode"] == "persona"
        assert st["state"]["transport"] == "live" and st["live"] is True
        # The local observation now commits before the asynchronous detector returns.
        assert [t["dimension"] for t in st["transitions"]] == ["transport", "interaction", "commercial", "fraud", "mode"]
        assert st["state"]["interaction"] == "human"
        assert st["revision"] == st["transitions"][-1]["revision"]
        assert (await c.get("/api/v1/cases/c_ffffffffffff/state")).status_code == 404
        active = (await c.get("/api/v1/sessions/active")).json()
        ids = {s["case_id"]: s for s in active["sessions"]}
        assert set(ids) == {call, chat} and done not in ids
        assert ids[chat]["state"]["fraud"] == "legitimate" and ids[call]["state"]["status"] == "engaged"
        orch.reset_state()  # a new process: nothing is live in memory
        assert (await c.get("/api/v1/sessions/active", params={"live_only": True})).json()["count"] == 0
        listed = (await c.get("/api/v1/cases")).json()["cases"]
        row = next(r for r in listed if r["id"] == call)
        assert row["fraud_assessment"] == "suspected" and row["decision_revision"] == st["revision"]


async def test_dashboard_totals_follow_the_assessment(v3):
    rt, sc = v3
    sc.opening = "raise"  # outage: needs_review
    a = await new_case(rt, "api", "api:d1")
    await orch.handle_message(a, "api", "Your KYC expired, update now.")
    sc.opening = "scam"
    b = await new_case(rt, "api", "api:d2")
    await orch.handle_message(b, "api", SCAM_LINE)
    v = await new_case(rt, "api", "api:d3")
    await orch.handle_message(v, "api", "I lost money to a scam. Can you help me?")
    await drain()
    async with client() as c:
        d = (await c.get("/api/v1/dashboard")).json()
    assert d["totals"]["needs_review"] == 1 and d["totals"]["confirmed_scams"] == 0
    assert d["totals"]["suspected_scams"] == 1
    assert d["totals"]["victim_reports"] == 1 and d["totals"]["active_engagements"] == 1
    assert d["state_counts"]["fraud"] == {"needs_review": 1, "suspected": 1, "unknown": 1}
    assert d["state_counts"]["mode"] == {"neutral": 1, "persona": 1, "assistance": 1}
    for cid in (a, b, v):
        await assert_agree(rt, cid)
