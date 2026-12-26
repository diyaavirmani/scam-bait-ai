"""Current reports and historical JSON must refer to one committed revision each."""
import hashlib
import json

import pytest
from fastapi import HTTPException

from app import report
from app.report import write_case_report
from app.web.export import export_json
from test_phase6_playground import START, TURN, client, post
from test_phase9 import seed
from test_v3_orch_support import drain, v3  # noqa: F401


async def test_structured_export_requires_fresh_report(v3):
    rt, _ = v3
    cid, _ = await seed(rt.store, "sms", "Transfer ₹500 to", "alpha@okaxis")
    with pytest.raises(HTTPException) as unavailable:
        await export_json(cid)
    assert unavailable.value.status_code == 409
    first = await write_case_report(cid)
    downloaded = await export_json(cid)
    assert downloaded.headers["x-sha256"] == hashlib.sha256(downloaded.body).hexdigest()
    assert json.loads(downloaded.body)["report"] == first
    await rt.store.add_message(cid, "scammer", "The payment failed.")
    with pytest.raises(HTTPException) as stale:
        await export_json(cid)
    assert stale.value.status_code == 409
    await write_case_report(cid)
    old = json.loads((await export_json(cid, 1)).body)
    assert old["status"] == "historical" and old["report"] == first
    assert json.loads((await export_json(cid)).body)["report"]["version"] == 2


async def test_visitor_download_and_review_refresh(v3, monkeypatch):
    rt, _ = v3
    monkeypatch.setattr(report, "write_case_report", write_case_report)
    async with client(rt) as alice, client(rt) as bob:
        for visitor in (alice, bob):
            await post(visitor, "/session")
        cid = (await post(alice, "/cases", **START))["case"]["id"]
        path = f"/cases/{cid}"
        url = path + "/export.json"
        view = await post(alice, path + "/messages", **TURN)
        await post(alice, path + "/finish", client_id="finish")
        await drain()
        assert (await bob.get(url)).status_code == 404
        assert (await alice.get(url + "?version=100")).status_code == 404
        first = (await alice.get(url)).json()
        assert first["report"]["analytics"]["financial"][0]["value"] == "INR 499.99"
        assert "input_revision" not in str(first)
        amount = next(e for e in view["evidence"] if e["kind"] == "amount")
        await post(alice, path + "/review", client_id="reject", expected_revision=0,
                   item_id=amount["item_id"], decision="rejected")
        await drain()
        current = (await alice.get(url)).json()
        assert current["report"]["version"] == 2
        assert not current["report"]["analytics"]["financial"]
        versions = (await alice.get(path)).json()["report_state"]["versions"]
        assert len(versions) == 2 and versions[1]["report"] == current["report"]
        past = (await alice.get(url + "?version=1")).json()
        assert past["report"] == first["report"] and past["status"] == "historical"
        await post(alice, "/reset")
        assert (await alice.get(url)).status_code in (401, 404)
