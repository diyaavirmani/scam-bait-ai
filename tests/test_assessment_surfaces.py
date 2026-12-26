"""Classification belongs to a case, never to a legacy verdict or a shared identifier."""
import csv
import io

import pytest

from app import orchestrator as orch
from app.evidence import is_suspect_case
from app.networks import compute_networks
from app.web import export
from app.web.summary import dashboard
from test_v3_orch_support import drain, new_case, v3  # noqa: F401


async def test_legacy_scam_is_not_confirmation_and_review_survives_reload(v3):
    rt, _ = v3
    cid = await new_case(rt, "api", "first")
    await rt.store.add_message(cid, "scammer", "Pay a fee")
    await rt.store.update_case(cid, verdict="scam")
    t = (await dashboard())["totals"]
    assert t["confirmed_scams"] == 0 and t["suspected_scams"] == 1
    await orch.apply_review(cid, "confirmed_scam", "checked")
    orch.reset_state()
    t = (await dashboard())["totals"]
    assert t["confirmed_scams"] == 1 and t["suspected_scams"] == 0
    assert (await rt.store.get_case(cid))["fraud_assessment"] == "confirmed"
    await orch.apply_review(cid, "not_scam", "correction")
    await drain()
    d = await dashboard()
    assert [d["totals"][k] for k in ("confirmed_scams", "suspected_scams", "not_scam")] == [0, 0, 1]
    assert d["feed"][0]["fraud_assessment"] == "legitimate"
    assert [r["note"] for r in await rt.store.list_reviews(cid)] == ["checked", "correction"]


async def test_exclusive_counts_and_provisional_leads(v3):
    rt, _ = v3
    ids = []
    for i, fraud in enumerate(["unknown", "needs_review", "legitimate", "suspected", "confirmed", "confirmed"]):
        cid = await new_case(rt, "api", str(i))
        ids.append(cid)
        await rt.store.update_case(cid, fraud_assessment=fraud, victim_report=int(i == 5),
                                   status="closed" if i == 2 else "watching")
        mid = await rt.store.add_message(cid, "scammer", "Send to demo.only@okaxis")
        await rt.store.add_intel(cid, "upi", "demo.only@okaxis", mid)
    d = await dashboard()
    t = d["totals"]
    assert [t[k] for k in ("confirmed_scams", "suspected_scams", "not_scam", "victim_reports", "unknown",
                           "needs_review", "active_conversations", "closed_conversations",
                           "identifiers_from_sender")] == [1, 1, 1, 1, 1, 2, 5, 1, 2]
    assert all("fraud_assessment" in i and "victim_report" in i for i in d["intel"])
    lead, = await compute_networks(rt.store)
    assert set(lead["case_ids"]) == set(ids[3:5]) and lead["provisional"]
    for i, cid in enumerate(ids):
        pack = await export.build_pack(cid)
        assert pack["suspect"] == (i in (3, 4))
        row = next(csv.DictReader(io.StringIO(export.render_csv(pack).decode())))
        assert row["fraud_assessment"] == pack["case"]["fraud_assessment"]
        assert row["provisional"] == ("yes" if i == 3 else "no")
    await rt.store.update_case(ids[3], fraud_assessment="confirmed")
    assert not (await compute_networks(rt.store))[0]["provisional"]


@pytest.mark.parametrize("assessment", ["legitimate", "unknown", "needs_review"])
def test_legacy_projection_cannot_override_canonical(assessment):
    assert not is_suspect_case({"fraud_assessment": assessment, "verdict": "scam"})
