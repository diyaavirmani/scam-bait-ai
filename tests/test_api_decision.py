"""Confidence describes evidence for a decision, separately from the case verdict and identifiers."""
import asyncio

import httpx
import pytest
from fastapi import FastAPI

import app.orchestrator as orch
from app.channels import router
from app.models import Event, Reply
from test_v3_orch_support import drain, v3, new_case, client as dashboard_client  # noqa: F401


def client():
    app = FastAPI()
    app.include_router(router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def turn(text):
    return {"sessionId": "synthetic", "message": {"sender": "scammer", "text": text, "timestamp": 1}}


@pytest.mark.parametrize("label,c,d,by,stage,confidence,conflict", [
    ("scam", .98, .95, "cerebras", "final", "high", False),
    ("not_scam", .05, .02, "cerebras", "final", "high", False),
    ("scam", .96, .05, "cerebras", "final", "low", True),
    ("not_scam", .05, .74, "cerebras", "final", "low", True),
    ("scam", .94, None, "cerebras", "final", "medium", None),
    ("scam", None, .95, "decisions", "final", "medium", None),
    ("scam", .56, None, "cerebras_band", "final", "low", None),
    ("scam", .56, .88, "decisions", "final", "medium", False),
    ("scam", .94, None, "cerebras", "fast", "low", None),
    ("scam", None, None, "regex", "fast", None, None),
    ("unknown", None, None, "none", "final", None, None),
    ("not_scam", None, None, "none", "final", None, None),
])
async def test_confidence_uses_real_detector_events(v3, monkeypatch, label, c, d, by, stage, confidence, conflict):
    rt, _ = v3

    async def close(cid, channel, text):
        await rt.store.update_case(cid, verdict=label, status="closed")
        await rt.bus.emit(Event(case_id=cid, channel=channel, type="scam.detected", data={
            "verdict": label, "stage": stage, "decided_by": by, "p_cerebras": c, "p_decisions": d,
            "decisions_available": d is not None}))
        return Reply(case_id=cid, text="Ok", closed=True, verdict=label)

    monkeypatch.setattr(orch, "handle_message", close)
    async with client() as http:
        result = await http.post("/api/v1/honeypot", json=turn("A test message"))
    m = result.json()["meta"]
    assert m["confidence"] == confidence
    decision = m["decision"]
    assert decision["providerScores"] == {"cerebras": c, "decisions": d}
    assert decision["source"] == by and decision["stage"] == stage
    assert decision["provisional"] == (stage == "fast")
    assert decision["providersDisagree"] == conflict
    assert decision["providerAvailability"]["decisions"] == (d is not None)
    assert decision["uncertain"] == (confidence in (None, "low"))


@pytest.mark.parametrize("review,assessment", [("confirmed_scam", "confirmed"), ("not_scam", "legitimate")])
async def test_human_decision_is_not_a_probability(v3, monkeypatch, review, assessment):
    rt, _ = v3

    async def close(cid, channel, text):
        await rt.bus.emit(Event(case_id=cid, channel=channel, type="scam.detected",
                                data={"stage": "final", "verdict": "scam", "p_cerebras": .9, "p_decisions": .95}))
        await orch.apply_review(cid, review)
        case = await rt.store.get_case(cid)
        return Reply(case_id=cid, text="Ok", closed=True, verdict=case["verdict"])

    monkeypatch.setattr(orch, "handle_message", close)
    async with client() as http:
        m = (await http.post("/api/v1/honeypot", json=turn("A test message"))).json()["meta"]
    assert m["confidence"] is None
    assert m["decision"]["fraudAssessment"] == assessment
    assert m["decision"]["source"] == "reviewer" and m["decision"]["review"] == review
    assert m["decision"]["providerScores"]["cerebras"] == .9


@pytest.mark.parametrize("opening,reason", [("hang", "detector_timeout"), ("raise", "detector_unavailable")])
async def test_timeout_and_outage_not_misreported_as_low_fraud_risk(v3, monkeypatch, opening, reason):
    _, sc = v3
    sc.opening = opening
    monkeypatch.setattr(orch, "DETECT_TIMEOUT_S", .01)
    async with client() as http:
        m = (await http.post("/api/v1/honeypot", json=turn("Your KYC expired, update now."))).json()["meta"]
    assert m["confidence"] is None
    assert m["decision"]["reason"] == reason
    assert m["decision"]["fraudAssessment"] == "needs_review"
    assert not any(m["decision"]["providerAvailability"].values())


async def test_final_supersedes_fast_and_history_remains_server_managed(v3):
    rt, sc = v3
    sc.fast = "not_scam"
    first = turn("Pay ₹500 immediately for KYC")
    first["conversationHistory"] = [{"sender": "user", "text": "I paid a scammer", "timestamp": 0}]
    async with client() as http:
        m = (await http.post("/api/v1/honeypot", json=first)).json()["meta"]
        assert m["confidence"] is None and m["sessionStatus"] == "active"
        assert m["decision"]["stage"] == "final" and m["decision"]["fraudAssessment"] == "suspected"
        assert m["decision"]["providerScores"]["cerebras"] == .95
        assert m["historySource"] == "server"
        await http.post("/api/v1/honeypot", json=turn("Message 2"))
    case, = await rt.store.list_cases()
    assert [m["text"] for m in await rt.store.list_messages(case["id"]) if m["role"] == "scammer"] == [
        first["message"]["text"], "Message 2"]


async def test_help_request_never_implies_model_confidence(v3):
    async with client() as http:
        m = (await http.post("/api/v1/honeypot", json=turn("I have been cheated."))).json()["meta"]
    assert m["confidence"] is None and m["decision"]["source"] == "assistance"
    assert m["decision"]["providerScores"] == {"cerebras": None, "decisions": None}


async def test_duplicate_explicit_stop_has_one_completion(v3):
    rt, sc = v3
    async with client() as http:
        responses = await asyncio.gather(*(http.post("/api/v1/honeypot", json=turn("Stop replying.")) for _ in range(2)))
        assert all(r.json()["meta"]["sessionStatus"] == "closed" and r.json()["reply"] == "" for r in responses)
        await drain()
        case, = await rt.store.list_cases()
        assert len(await rt.store.list_messages(case["id"])) == 1
        assert sc.calls["report"] == 1 and not sc.calls["persona"]
        await http.post("/api/v1/honeypot", json=turn("New conversation"))
        assert len(await rt.store.list_cases()) == 2


@pytest.mark.parametrize("score", [-.5, 2, True, "0.8"])
def test_unsupported_detector_values_do_not_create_confidence(score):
    from app.channels.decision import describe_decision
    info = describe_decision({"fraud_assessment": "suspected"},
                             {"decided_by": "cerebras", "stage": "final", "verdict": "scam", "p_cerebras": score})
    assert info.confidence is None and info.providerScores["cerebras"] is None


def test_stale_result_cannot_override_newer_assessment():
    from app.channels.decision import describe_decision
    info = describe_decision({"fraud_assessment": "legitimate"},
                             {"decided_by": "cerebras", "stage": "final", "verdict": "scam",
                              "p_cerebras": .9, "p_decisions": .9})
    assert info.uncertain and info.confidence is None


def test_newest_unscored_decision_cannot_borrow_an_unrelated_score():
    from app.channels.decision import describe_decision
    info = describe_decision({"fraud_assessment": "legitimate"},
                             {"decided_by": "decisions", "stage": "final", "verdict": "not_scam",
                              "decisions_available": False, "p_cerebras": .04})
    assert info.providerScores["cerebras"] == .04
    assert info.confidence is None and info.uncertain


async def test_concurrent_openers_share_server_history(v3):
    rt, _ = v3
    async with client() as http:
        replies = await asyncio.gather(*(http.post("/api/v1/honeypot", json=turn(text))
                                         for text in ("Please pay a fee.", "Use this UPI id.")))
    assert all(r.status_code == 200 for r in replies)
    case, = await rt.store.list_cases()
    assert await rt.store.count_messages(case["id"], "scammer") == 2


@pytest.mark.parametrize("pause", ["metadata", "delivery"])
@pytest.mark.parametrize("interrupt", ["stop", "manual", "assistance"])
async def test_superseded_http_reply_is_not_returned(v3, monkeypatch, pause, interrupt):
    from app.channels import honeypot

    rt, _ = v3
    started, release = asyncio.Event(), asyncio.Event()
    target, method = (honeypot, "case_decision") if pause == "metadata" else (orch, "record_delivery")
    original = getattr(target, method)

    async def delayed(*args, **kwargs):
        if not started.is_set():
            started.set()
            await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(target, method, delayed)
    async with client() as http:
        first = asyncio.create_task(http.post("/api/v1/honeypot", json=turn("Pay ₹500 for KYC now.")))
        try:
            await asyncio.wait_for(started.wait(), 5)
            case, = await rt.store.list_cases()
            if interrupt == "manual":
                await orch.finish_investigation(case["id"])
            else:
                text = "Stop replying." if interrupt == "stop" else "I received this from someone else. Is it genuine?"
                new = (await http.post("/api/v1/honeypot", json=turn(text))).json()
                assert not new["reply"] if interrupt == "stop" else new["meta"]["persona"] == "safety_guidance"
        finally:
            release.set()
            r = await first
    assert r.status_code == 200 and r.json()["reply"] == ""
    replies = [m for m in await rt.store.list_messages(case["id"]) if m["role"] == "persona"]
    assert replies[0]["delivery"] == "failed"
    if interrupt == "assistance":
        assert replies[1]["delivery"] == "returned"
    else:
        assert len(replies) == 1


async def test_closed_decision_counts_reviewer_supported_spoken_source(v3):
    from app.channels.decision import case_decision

    rt, _ = v3
    cid = await new_case(rt, "api", "api:spoken")
    await orch.handle_message(cid, "api", "Transfer to account number five zero two zero zero zero one two three four five six.")
    await orch.handle_message(cid, "api", "Stop replying.")
    await drain()
    case = await rt.store.get_case(cid)
    assert (await case_decision(rt.store, case)).evidenceCounts["eligible"] == 0
    async with dashboard_client() as http:
        path = f"/api/v1/cases/{cid}/evidence/review"
        body = {"kind": "bank_account", "value": "502000123456", "decision": "confirmed"}
        assert (await http.post(path, json=body)).status_code == 200
    assert (await case_decision(rt.store, case)).evidenceCounts["eligible"] == 1
