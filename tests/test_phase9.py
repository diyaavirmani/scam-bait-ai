"""Related leads share eligible sender sources, never visitor identities."""
from app.evidence import review_evidence
from app.related import related
from app.web.api import case_detail
from test_phase6_playground import client, post
from test_v3_orch_support import drain, new_case, v3  # noqa: F401


async def seed(store, channel, body, *handles, victim=False, fraud="suspected"):
    cid = (await store.new_case(channel, "synthetic:" + body))["id"]
    await store.update_case(cid, fraud_assessment=fraud, victim_report=int(victim))
    mid = await store.add_message(cid, "scammer", body + " " + " ".join(handles))
    for handle in handles:
        await store.add_intel(cid, "upi", handle, mid)
    return cid, mid


async def test_exact_script_indirect_and_review_split(v3):
    rt, sc = v3
    store = rt.store
    text = "Complete the remote employment screening by sending a refundable deposit to activate your application."
    first, mid = await seed(store, "sms", text, "alpha@okaxis")
    bridge, other = await seed(store, "call", "The customs fee is due.", "alpha@okaxis", "bravo@okaxis")
    end, _ = await seed(store, "telegram", "Bank update.", "bravo@okaxis")
    script, _ = await seed(store, "api", text, "charlie@okaxis")
    both, _ = await seed(store, "sms", text, "alpha@okaxis")
    await seed(store, "sms", text, "alpha@okaxis", victim=True)
    await seed(store, "telegram", text, "alpha@okaxis", fraud="legitimate")
    leads = {r["case_id"]: r for r in (await case_detail(first))["related"]}
    assert {k: v["relationship"] for k, v in leads.items()} == {
        bridge: "shared", end: "indirect", script: "similar", both: "both"}
    assert leads[bridge]["shared"] == [{"kind": "upi", "here": mid, "there": other}]
    assert leads[script]["script"]["sources"][0] == [mid]
    await review_evidence(store, bridge, "upi", "alpha@okaxis", "rejected")
    assert {r["case_id"] for r in (await case_detail(first))["related"]} == {both, script}
    assert {r["case_id"] for r in (await case_detail(end))["related"]} == {bridge}
    await store.update_case(first, victim_report=1)
    assert not await related(store, await store.get_case(first))


async def test_related_playground_is_one_visitor_only(v3):
    rt, sc = v3
    sc.opening = "scam"
    async with client(rt) as alice, client(rt) as bob:
        async def example(http, n):
            await post(http, "/session")
            cid = (await post(http, "/cases", mode="interactive", client_id=f"open-{n}"))["case"]["id"]
            result = await post(http, f"/cases/{cid}/messages", client_id=f"send-{n}",
                                text="Pay ₹800 now at https://paper-kite.invalid/start")
            await drain()
            return cid, result["related"]

        a, empty = await example(alice, 1)
        b, private = await example(bob, 2)
        c, matches = await example(alice, 3)
        assert not empty and not private and [r["case_id"] for r in matches] == [a]
        assert matches[0]["shared"][0]["kind"] == "url"
        assert (await bob.get("/cases/" + c)).status_code == 404
        assert not (await case_detail(b))["related"]


async def test_reordered_content_bridge_survives_without_identifier_ownership(v3):
    rt, _ = v3
    store = rt.store
    left, _ = await seed(store, "api", "The contractor desk.", "first@okaxis")
    middle, _ = await seed(store, "sms", "Your amber locker delivery requires a second postal insurance receipt.",
                           "first@okaxis")
    relay, _ = await seed(store, "telegram", "A second postal insurance receipt is required for your amber locker delivery.",
                          "second@okaxis")
    right, _ = await seed(store, "call", "Activate shipment.", "second@okaxis")
    leads = {r["case_id"]: r for r in (await case_detail(left))["related"]}
    assert leads[right]["relationship"] == "indirect" and leads[right]["via"] == middle
    assert not leads[right]["network"] and not leads[right]["shared"] and not leads[right]["script"]
    await review_evidence(store, relay, "upi", "second@okaxis", "rejected")
    assert {r["case_id"] for r in (await case_detail(left))["related"]} == {middle, relay}
    assert not (await case_detail(right))["related"]


def test_common_landing_page_does_not_bridge_distinct_payment_groups():
    from app.networks import build_networks
    rows = [dict(case_id=cid, kind="url", norm="portal.invalid/login", first_seen="2026-01-01")
            for cid in ("a", "b", "c")]
    assert not build_networks(rows)
    rows.extend(dict(row, norm="portal.invalid/merchant/fictional") for row in rows[:2])
    groups = build_networks(rows)
    assert [group["case_ids"] for group in groups] == [["a", "b"]]
