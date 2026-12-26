"""Campaign groups (app/campaigns.py): local content similarity over inbound text, a lead and never a network link."""
import json

import pytest

from app.campaigns import JOIN_THRESHOLD, campaign_detail, list_campaigns, match_case, normalise_tokens
from app.config import Settings
from app.events import Bus
from app.networks import compute_networks
from app.runtime import Runtime, set_runtime
from app.store import Store

LOAN_A = ("Congratulations! You have a pre-approved personal loan offer of up to Rs 5,00,000 at just 10.5% "
          "interest. Zero processing fee, instant approval. To apply now press 1 or call 98765 43210. "
          "Visit https://quickloan.example/apply?id=A1B2C3")
LOAN_B = ("Congratulations! You have a pre-approved personal loan offer of up to Rs 7,50,000 at just 11.2% "
          "interest. Zero processing fee, instant approval. To apply now press 1 or call 91234 56780. "
          "Visit https://quickloan.example/apply?id=ZZ99Q1")
LOAN_ASR = ("congratulations you have a pre approved personal loan offer up to rupees 5 lakh at just 10.5 percent "
            "interest zero processing fee instant approval to apply now press one")
DELIVERY = ("This is an automated message from QuickShip. Your parcel with tracking number 4471 2290 1182 will be "
            "delivered today between 2 PM and 6 PM. Please do not reply to this call.")
HUMAN_CHAT = ["hi sir I saw your profile, are you interested in a part time job from home",
              "you can earn daily by liking videos on youtube, it is very simple work",
              "tell me your name and city and I will add you to the group, pay 500 to fraud@okaxis to start"]


@pytest.fixture
async def store(tmp_path):
    s = Store(str(tmp_path / "g.db"))
    await s.init()
    set_runtime(Runtime(settings=Settings(public_base_url=""), store=s, bus=Bus(s)))
    yield s
    await s.close()


async def add_case(store, texts, channel="call", **fields):
    case = await store.new_case(channel, f"{channel}:{len(await store.list_cases(1000))}")
    for t in texts:
        await store.add_message(case["id"], "scammer", t)
        await store.add_message(case["id"], "persona", "Hello? Who is this?")
    if fields:
        await store.update_case(case["id"], **fields)
    return case["id"]


def test_normalisation_replaces_identifiers_amounts_and_numbers():
    toks = normalise_tokens("Pay Rs 5,000 to fraud@okaxis or mail me@corp.example.com, call +91 98765 43210, "
                            "visit https://x.example/a?b=1 and quote ref AB12CD in 10 lakh EMI or 24 hours")
    assert {"<amount>", "<upi>", "<email>", "<phone>", "<url>", "<id>", "<num>"} <= set(toks)
    assert not any(ch.isdigit() for t in toks for ch in t if not t.startswith("<"))
    assert "okaxis" not in toks and "corp" not in toks


async def test_near_identical_loan_announcements_group_together_with_reasons(store):
    a = await add_case(store, [LOAN_A], interaction_type="automated", automation_kind="marketing",
                       commercial_intent="promotional")
    b = await add_case(store, [LOAN_B], interaction_type="automated", automation_kind="marketing",
                       commercial_intent="promotional")
    first = await match_case(store, a)
    assert first["new_group"] is True and first["similarity"] == 1.0
    assert first["campaign_id"].startswith("cg_")
    second = await match_case(store, b)
    assert second["new_group"] is False and second["campaign_id"] == first["campaign_id"]
    assert second["similarity"] >= 0.95
    codes = {r["code"]: r for r in second["reasons"]}
    assert codes["similarity"]["threshold"] == JOIN_THRESHOLD and codes["similarity"]["score"] == second["similarity"]
    assert {"pre approved", "personal loan"} <= set(codes["shared_phrases"]["values"])
    assert codes["eligibility"]["detail"] == "interaction_type=automated"
    stored = await store._all("SELECT * FROM campaign_members WHERE case_id = ?", (b,))
    assert len(stored) == 1 and json.loads(stored[0]["reasons"]) == second["reasons"]
    # an ASR rendering of the same announcement (words for numbers, no punctuation) still joins
    c = await add_case(store, [LOAN_ASR], interaction_type="automated", automation_kind="marketing")
    assert (await match_case(store, c))["campaign_id"] == first["campaign_id"]


async def test_delivery_notification_does_not_join_a_loan_group(store):
    loan = await match_case(store, await add_case(store, [LOAN_A], interaction_type="automated",
                                                  automation_kind="marketing"))
    d = await add_case(store, [DELIVERY], interaction_type="automated", automation_kind="transactional",
                       commercial_intent="transactional")
    res = await match_case(store, d)
    assert res["new_group"] is True and res["campaign_id"] != loan["campaign_id"]
    new = {r["code"]: r for r in res["reasons"]}["new_group"]
    assert new["best_existing_score"] < JOIN_THRESHOLD
    groups = await list_campaigns(store)
    assert len(groups) == 2 and all(g["members"] == 1 for g in groups)


async def test_a_human_chat_never_forms_a_group_alone(store):
    h = await add_case(store, HUMAN_CHAT, channel="telegram", interaction_type="human",
                       commercial_intent="promotional", verdict="scam", fraud_assessment="suspected")
    assert await match_case(store, h) is None
    assert await store._all("SELECT * FROM campaigns") == []
    # unknown interaction and a conversation shape (more than BROADCAST_MAX_MESSAGES) does not start one either
    u = await add_case(store, HUMAN_CHAT + ["ok?"], channel="telegram")
    assert await match_case(store, u) is None
    assert await store._all("SELECT * FROM campaign_members") == []


async def test_one_way_broadcast_shape_may_start_a_group(store):
    bcast = await add_case(store, [DELIVERY], channel="telegram")  # interaction unknown, one long inbound message
    res = await match_case(store, bcast)
    assert res["new_group"] and {r["code"]: r for r in res["reasons"]}["eligibility"]["detail"].startswith(
        "broadcast shape")


async def test_grouping_never_creates_network_rows_or_changes_the_case(store):
    ids = [await add_case(store, [t], interaction_type="automated", automation_kind="marketing", verdict="scam",
                          fraud_assessment="suspected") for t in (LOAN_A, LOAN_B)]
    before = [await store.get_case(i) for i in ids]
    for i in ids:
        await match_case(store, i)
    assert await store._all("SELECT * FROM intel_items") == []
    assert await store.network_rows() == [] and await compute_networks(store) == []
    assert [await store.get_case(i) for i in ids] == before
    types = {e.type for e in await store.events_after(0)}
    assert "network.updated" not in types and "scam.detected" not in types


async def test_match_case_is_idempotent_and_emits_one_event(store):
    a = await add_case(store, [LOAN_A], interaction_type="automated")
    first = await match_case(store, a)
    again = await match_case(store, a)
    assert again["campaign_id"] == first["campaign_id"] and again["reasons"] == first["reasons"]
    assert len(await store._all("SELECT * FROM campaign_members")) == 1
    events = [e for e in await store.events_for_case(a) if e.type == "campaign.matched"]
    assert len(events) == 1 and events[0].data["campaign_id"] == first["campaign_id"]
    assert events[0].data["new_group"] is True and "lead" in events[0].data["note"]


async def test_unknown_case_short_text_and_fake_store(store):
    assert await match_case(store, "c_000000000000") is None
    short = await add_case(store, ["press 1 now"], interaction_type="automated")
    assert await match_case(store, short) is None
    assert await match_case(object(), "c_000000000000") is None


async def test_list_and_detail(store):
    a = await add_case(store, [LOAN_A], interaction_type="automated", automation_kind="marketing",
                       commercial_intent="promotional", synthetic=1)
    b = await add_case(store, [LOAN_B], interaction_type="automated", automation_kind="marketing",
                       commercial_intent="promotional", synthetic=1)
    gid = (await match_case(store, a))["campaign_id"]
    await match_case(store, b)
    c = await add_case(store, [LOAN_A], interaction_type="automated", automation_kind="marketing",
                       commercial_intent="promotional")
    private = await match_case(store, c)
    assert private["new_group"] and private["campaign_id"] != gid
    group, other = await list_campaigns(store)
    assert other["id"] == private["campaign_id"] and other["members"] == 1 and other["synthetic_members"] == 0
    assert group["id"] == gid and group["members"] == group["total_members"] == 2
    assert group["synthetic_members"] == 2 and group["interaction_type"] == {"automated": 2}
    assert group["label"].startswith("marketing: ")
    detail = await campaign_detail(store, gid)
    assert [m["case_id"] for m in detail["members"]] == [a, b]
    assert detail["members"][1]["reasons"][0]["code"] == "similarity" and "lead" in detail["note"]
    assert await campaign_detail(store, "cg_000000000000") is None
    assert await campaign_detail(store, "../etc") is None
