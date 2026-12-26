"""Source-bounded corrections, independent revision checks and visitor isolation."""
import asyncio

import pytest
from fastapi import HTTPException

from app.web.api import EvidenceReviewIn, case_detail, review_evidence_item
from test_phase6_playground import client, post
from test_phase9 import seed
from test_v3_orch_support import drain, v3  # noqa: F401


async def test_review_history_revises_effective_evidence_and_links(v3):
    rt, _ = v3
    a, b = "alpha@okaxis", "beta@okaxis"
    cid, mid = await seed(rt.store, "sms", "Use the second address", a, b)
    other, _ = await seed(rt.store, "telegram", "Payment pending.", a)
    assert (await case_detail(other))["related"][0]["case_id"] == cid

    async def save(decision, revision, **kw):
        return await review_evidence_item(cid, EvidenceReviewIn(
            kind="upi", value=a, decision=decision, expected_revision=revision, **kw))

    with pytest.raises(HTTPException) as bad:
        await save("corrected", 0, corrected_value="unknown@okaxis")
    assert bad.value.status_code == 422
    with pytest.raises(HTTPException) as source:
        await save("corrected", 0, corrected_value=b, source_message_id=mid + 1)
    assert source.value.status_code == 422

    first = await save("confirmed", 0)
    assert first["review"]["source_message_id"] == mid
    change = dict(corrected_value=b, source_message_id=mid)
    result = await save("corrected", 1, **change)
    assert result == await save("corrected", 1, **change)
    assert len(result["item_reviews"]) == 2
    assert not (await case_detail(other))["related"]
    rows = {r["value"]: r for r in (await case_detail(cid))["evidence_records"]}
    assert rows[a]["category"] == "rejected" and rows[a]["superseded_by"] == b
    assert rows[b]["history"][-1]["message_id"] == mid
    # The paged dashboard rebuilds records separately from case detail.
    page = {r["value"]: r for r in await rt.store.intel_for_cases([cid])}
    assert page[a]["category"] == "rejected"
    assert rows[b]["category"] != "human_reviewed"
    with pytest.raises(HTTPException) as stale:
        await save("rejected", 1)
    assert stale.value.status_code == 409
    assert len((await save("cleared", 2))["item_reviews"]) == 3
    assert (await case_detail(other))["related"][0]["case_id"] == cid


async def test_simultaneous_review_of_one_observation(v3):
    rt, _ = v3
    cid, _ = await seed(rt.store, "sms", "Use", "alpha@okaxis")
    responses = await asyncio.gather(*(review_evidence_item(cid, EvidenceReviewIn(
        kind="upi", value="alpha@okaxis", decision=d, expected_revision=0))
        for d in ("rejected", "confirmed")), return_exceptions=True)
    conflict, = [r for r in responses if isinstance(r, HTTPException)]
    assert conflict.status_code == 409
    assert len((await case_detail(cid))["item_reviews"]) == 1


async def test_visitor_correction_deduplication_and_isolation(v3):
    rt, sc = v3
    sc.opening = "scam"
    async with client(rt) as alice, client(rt) as bob:
        for visitor in (alice, bob):
            await post(visitor, "/session")
        cid = (await post(alice, "/cases", mode="interactive", client_id="open"))["case"]["id"]
        view = await post(alice, f"/cases/{cid}/messages", client_id="turn",
                          text="Pay ₹600 as a fee and pay a deposit of ₹800.")
        await drain()
        amounts = {r["value"]: r for r in view["evidence"] if r["kind"] == "amount"}
        path = f"/cases/{cid}/review"
        change = dict(item_id=amounts["INR 600"]["item_id"], decision="corrected",
                      expected_revision=0, replacement_id=amounts["INR 800"]["item_id"], client_id="replace")
        assert (await bob.post(path, json=change)).status_code == 404
        for _ in range(2):
            after = await post(alice, path, **change)
            original = next(r for r in after["evidence"] if r["value"] == "INR 600")
            assert original["decision"] == "corrected" and original["revision"] == 1
            assert original["category"] == "rejected" and original["superseded_by"] == "INR 800"
            assert "INR 600" not in str(after["checklist"])
            assert "reviewer" not in str(original["reviews"])
