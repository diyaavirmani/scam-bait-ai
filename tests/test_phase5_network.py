"""Partition links by data origin, even for identical identifiers or broadcasts."""
import pytest

from app.campaigns import campaign_detail, list_campaigns, match_case
from app.networks import compute_networks
from test_v3_campaigns import LOAN_A, add_case, store  # noqa: F401


async def test_shared_identifier_stays_within_its_population(store):
    async def add(channel, synthetic):
        cid = await add_case(store, ["Pay to UPI joint.demo@okaxis"], channel=channel,
                             synthetic=synthetic, fraud_assessment="suspected")
        mid = (await store.list_messages(cid))[0]["id"]
        await store.add_intel(cid, "upi", "joint.demo@okaxis", mid)
        return cid

    private = await add("call", 0)
    demo = await add("telegram", 1)
    await add("playground", 0)
    await add("playground", 1)
    assert not await store.network_rows() and not await compute_networks(store)
    private_peer = await add("sms", 0)
    demo_peer = await add("call", 1)
    groups = await compute_networks(store)
    assert {frozenset(g["case_ids"]) for g in groups} == {
        frozenset((private, private_peer)), frozenset((demo, demo_peer))}
    for group in groups:
        item, = group["shared"]
        assert {e["case_id"] for e in item["evidence"]} == set(group["case_ids"])


@pytest.mark.parametrize("origin", ["synthetic", "playground"])
async def test_campaigns_exclude_playground_and_do_not_reuse_legacy_mixed_groups(store, origin):
    async def add(channel="sms", synthetic=0):
        return await add_case(store, [LOAN_A], channel=channel, interaction_type="automated", synthetic=synthetic)

    original = await add()
    gid = (await match_case(store, original))["campaign_id"]
    assert await match_case(store, await add("playground")) is None
    assert await match_case(store, await add("playground", 1)) is None
    # Simulate an old campaign whose labels and scores were calculated across a now-forbidden boundary.
    peer = await add("telegram")
    assert (await match_case(store, peer))["campaign_id"] == gid
    await store.update_case(peer, **({"synthetic": 1} if origin == "synthetic" else {"channel": "playground"}))
    assert not await list_campaigns(store)
    assert await campaign_detail(store, gid) is None
    assert await match_case(store, original) is None
    fresh = await match_case(store, await add())
    assert fresh["new_group"] and fresh["campaign_id"] != gid
    assert fresh["reasons"][0]["best_existing_score"] is None
