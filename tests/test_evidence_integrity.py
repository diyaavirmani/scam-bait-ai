"""Evidence integrity (review section 3): what a legitimate chat or a model guess can and cannot become.

Runs the real orchestrator, extraction, SQLite store, event bus, network computation and export. Only the model
calls are faked (detector verdicts and persona JSON)."""
from __future__ import annotations

import csv
import io

import httpx
import pytest
from fastapi import FastAPI

import app.detection.ensemble as ensemble
import app.networks as networks
import app.orchestrator as orch
import app.report as report
import app.web as web
from app.config import Settings
from app.events import Bus
from app.models import FinalVerdict
from app.persona.memory import memory
from app.runtime import Runtime, set_runtime
from app.store import Store
from test_a2_fakes import FakeCerebras, FakeOpenAI

REAL_WRITE_REPORT = report.write_case_report  # the env fixture stubs it for chats that close

INVITES = [
    "Hi Priya, the team sync moved to 4pm today. Join here: https://calendar.example.com/invite?room=alpha",
    "Reminder: design review tomorrow at 11. Room link https://calendar.example.com/invite?room=beta",
]


def quiet_persona(step, kw):
    return {"reply": "Okay, thank you.", "intel": [], "summary": "A meeting reminder.", "still_scam": False,
            "confidence": 0.9}


@pytest.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPORT_DIR", str(tmp_path / "exports"))
    orch.reset_state()
    memory._cases.clear()
    networks._last_sent.clear()
    verdicts: dict[str, str] = {}

    async def fake_detect(window, case_id, on_fast=None):
        v = verdicts.get(case_id, "not_scam")
        return FinalVerdict(verdict=v, stage="final", p_cerebras=0.95 if v == "scam" else 0.03,
                            scam_type="investment_trading" if v == "scam" else "not_a_scam", decided_by="cerebras")

    async def no_report(case_id):
        return {}

    monkeypatch.setattr(ensemble, "detect_opening", fake_detect)
    monkeypatch.setattr(report, "write_case_report", no_report)
    store = Store(str(tmp_path / "e.db"))
    await store.init()
    holder = {"handler": quiet_persona}
    rt = Runtime(settings=Settings(public_base_url=""), store=store, bus=Bus(store),
                 cerebras=FakeCerebras(lambda step, kw: holder["handler"](step, kw)), openai=FakeOpenAI())
    set_runtime(rt)
    a = FastAPI()
    a.include_router(web.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=a), base_url="http://test") as client:
        yield rt, client, verdicts, holder
    await store.close()


async def _csv(client, cid):
    r = await client.get(f"/api/v1/cases/{cid}/export.csv")
    assert r.status_code == 200
    return list(csv.DictReader(io.StringIO(r.text)))


async def test_two_legitimate_invites_never_form_a_scammer_network(env):
    """Review P0 2, the reviewer's experiment: two ordinary meeting invitations, both correctly classified
    not_scam, used to form a two-case scammer network and export their senders as suspects."""
    rt, client, _verdicts, _holder = env
    cids = []
    for i, text in enumerate(INVITES):
        case = await rt.store.new_case("telegram", f"tg:{100 + i}")
        r = await orch.handle_message(case["id"], "telegram", text)
        assert r.verdict == "not_scam"
        cids.append(case["id"])
    # the links were observed (they are in the chat) ...
    for cid in cids:
        assert [i["kind"] for i in await rt.store.list_intel(cid)] == ["url"]
    # ... but no network, no network.updated event, no suspect field, no "Scammer" label
    assert await networks.compute_networks(rt.store) == []
    assert (await client.get("/api/networks")).json() == []
    assert not [e for e in await rt.store.events_after(0) if e.type == "network.updated"]
    for cid in cids:
        rows = await _csv(client, cid)
        assert rows and all(row["network_id"] == "" for row in rows)
        assert all(row["suspect_urls"] == "" and row["suspect_mobile"] == "" for row in rows)
        assert "not a confirmed scam" in rows[0]["incident_details"]
        assert "suspect contacted" not in rows[0]["incident_details"].lower()
        pack = await __import__("app.web.export", fromlist=["build_pack"]).build_pack(cid)
        assert "Scammer" not in pack["transcript"] and "Sender:" in pack["transcript"]
        assert (await client.get(f"/api/v1/cases/{cid}/export.pdf")).status_code == 200


async def test_confirmed_scams_sharing_a_upi_still_link(env):
    """The network feature still works for what it is for: two confirmed scam cases sharing a UPI ID."""
    rt, client, verdicts, _holder = env
    cids = []
    for i in range(2):
        case = await rt.store.new_case("telegram", f"tg:{200 + i}")
        verdicts[case["id"]] = "scam"
        await orch.handle_message(case["id"], "telegram", "Pay the fee to UPI ring.demo@okaxis now")
        cids.append(case["id"])
    nets = await networks.compute_networks(rt.store)
    assert len(nets) == 1 and set(nets[0]["case_ids"]) == set(cids) and nets[0]["status"] == "lead"
    rows = await _csv(client, cids[0])
    assert rows[0]["suspect_upi"] == "ring.demo@okaxis" and rows[0]["network_id"] == nets[0]["network_id"]


def persona_with_intel(*items):
    def handler(step, kw):
        return {"reply": "Sorry, who is this?", "intel": [{"kind": k, "value": v} for k, v in items],
                "summary": "", "still_scam": True, "confidence": 0.8}
    return handler


async def test_invented_email_never_becomes_evidence(env):
    """Review P0 3, the reviewer's experiment: the only sender message is "Good morning" and the model returns a
    valid-looking email nobody sent. It used to be saved, linked to "Good morning" and exported as a suspect email."""
    rt, client, verdicts, holder = env
    invented = "invented.person@example.com"
    holder["handler"] = persona_with_intel(("email", invented))
    cids = []
    for i in range(2):
        case = await rt.store.new_case("telegram", f"tg:{300 + i}")
        verdicts[case["id"]] = "scam"  # even on a confirmed scam the guess is not evidence
        await orch.handle_message(case["id"], "telegram", "Good morning")
        cids.append(case["id"])
    row = (await rt.store.list_intel(cids[0]))[0]
    assert (row["kind"], row["value"], row["grounded"], row["message_id"]) == ("email", invented, 0, None)
    ev = [e for e in await rt.store.events_for_case(cids[0]) if e.type == "intel.extracted"]
    assert ev and ev[0].data["grounded"] is False and ev[0].data["message_id"] is None
    assert not any(invented in f for f in (await memory.get(cids[0]))["key_facts"])
    assert await networks.compute_networks(rt.store) == []  # the same guess in two cases links nothing
    rows = await _csv(client, cids[0])
    assert rows[0]["suspect_email"] == ""
    assert rows[0]["intel_support"] == "model_only" and rows[0]["intel_source_message"] == ""
    pdf = await client.get(f"/api/v1/cases/{cids[0]}/export.pdf")
    assert pdf.status_code == 200


async def test_model_value_found_in_sender_text_is_grounded_to_that_message(env):
    rt, client, verdicts, holder = env
    case = await rt.store.new_case("telegram", "tg:400")
    cid = case["id"]
    verdicts[cid] = "scam"
    await orch.handle_message(cid, "telegram", "Sir your SIM will be blocked today.")
    holder["handler"] = persona_with_intel(("name", "Vikram Rao"))
    await orch.handle_message(cid, "telegram", "Speak to our senior officer Vikram Rao for KYC now.")
    msgs = await rt.store.list_messages(cid)
    source = next(m for m in msgs if "Vikram Rao" in m["text"])
    row = next(i for i in await rt.store.list_intel(cid) if i["kind"] == "name")
    assert row["grounded"] == 1 and row["message_id"] == source["id"]
    rows = await _csv(client, cid)
    assert next(r for r in rows if r["intel_kind"] == "name")["intel_source_message"] == source["text"]


async def test_spelled_out_value_is_unverified_until_the_sender_writes_it(env):
    rt, client, verdicts, holder = env
    case = await rt.store.new_case("telegram", "tg:500")
    cid = case["id"]
    verdicts[cid] = "scam"
    holder["handler"] = persona_with_intel(("upi", "fakeinvest.demo@okaxis"))
    # Defect 9: "fakeinvest dot demo at okaxis" now reads as the ID (tests/test_v3_spoken_grounding.py). Without the
    # "dot" the words do not say where the ID starts or that a dot belongs in it, so the model's value stays
    # unverified until the sender writes it.
    await orch.handle_message(cid, "telegram", "Pay on UPI fakeinvest demo at okaxis")
    row = (await rt.store.list_intel(cid))[0]
    assert row["grounded"] == 0
    assert (await _csv(client, cid))[0]["suspect_upi"] == ""
    holder["handler"] = quiet_persona
    await orch.handle_message(cid, "telegram", "Exactly: fakeinvest.demo@okaxis")
    row = (await rt.store.list_intel(cid))[0]
    assert row["grounded"] == 1 and row["message_id"] is not None
    ups = [e for e in await rt.store.events_for_case(cid) if e.type == "intel.extracted"]
    assert [e.data["grounded"] for e in ups] == [False, True]
    assert (await _csv(client, cid))[0]["suspect_upi"] == "fakeinvest.demo@okaxis"


def test_report_identifiers_must_be_found_in_sender_messages():
    from app.report import keep_supported
    intel = [{"kind": "phone", "value": "+919000000001", "grounded": 1},
             {"kind": "email", "value": "guess@example.com", "grounded": 0}]
    rep = {"suspect_identifiers": [{"kind": "phone", "value": "+91 90000 00001"},
                                   {"kind": "email", "value": "guess@example.com"},
                                   {"kind": "upi", "value": "never.said@okaxis"}]}
    assert keep_supported(rep, intel) == 2
    assert rep["suspect_identifiers"] == [{"kind": "phone", "value": "+91 90000 00001"}]


# ---------- roles (review P0 4) ----------
ROLE_CASES = [
    ("phone", "+919000000001", "If UPI not working, call me on +91 90000 00001.", "contact"),
    ("phone", "+919000000002", "Send money to 90000 00002 on PhonePe.", "payment_destination"),
    ("phone", "+919000000001", "My number is 9000000001.", "unspecified"),
    ("upi", "fakeinvest.demo@okaxis", "Pay to UPI fakeinvest.demo@okaxis and send screenshot.", "payment_destination"),
    ("bank_account", "000123456789", "Or do bank transfer: account 000123456789, IFSC ABCD0001234, name StockPro "
     "Ventures.", "payment_destination"),
    ("name", "StockPro Ventures", "Or do bank transfer: account 000123456789, IFSC ABCD0001234, name StockPro "
     "Ventures.", "account_holder"),
    ("name", "Rahul Mehta", "Hello sir, I am Rahul Mehta from Mumbai, SEBI registered advisor.", "claimed_identity"),
    ("name", "Priya", "Our group admin is Priya, she will add you on WhatsApp.", "other_person"),
    ("url", "https://stockpro-demo.example/StockPro.apk", "Download link: https://stockpro-demo.example/StockPro.apk",
     "app_download"),
    ("url", "https://vip-trading-demo.example/join", "Join here also: https://vip-trading-demo.example/join",
     "link_to_open"),
    ("amount", "INR 10000", "Minimum investment only 10,000 rupees, first profit in 2 days guaranteed.",
     "requested_amount"),
    ("email", "help.desk@fake.example", "For refund write to help.desk@fake.example today.", "contact"),
]


@pytest.mark.parametrize("kind,value,text,role", ROLE_CASES)
def test_role_is_read_from_the_senders_words(kind, value, text, role):
    from app.evidence import infer_role
    assert infer_role(kind, value, text) == role


@pytest.mark.parametrize("written", ["+91 90000 00001", "919000000001", "09000000001", "(+91) 90000-00001"])
def test_phone_with_trunk_prefix_is_grounded(written):
    from app.evidence import supports
    assert supports("phone", "+919000000001", f"call me on {written} now")
    assert not supports("phone", "+919000000001", "ref 1919000000001")


DEMO_SCAM = [
    "Hello sir, I am Rahul Mehta from Mumbai, SEBI registered advisor. Your referral code is GOLD77.",
    "Download link: https://stockpro-demo.example/StockPro.apk",
    "Pay to UPI fakeinvest.demo@okaxis and send screenshot.",
    "If UPI not working, call me on +91 90000 00001.",
    "Or do bank transfer: account 000123456789, IFSC ABCD0001234, name StockPro Ventures.",
]


async def test_demo_callback_number_is_a_contact_not_a_payment_destination(env):
    """docs/images/live/dash-05-cases-export.png showed the demo callback number as a "phone payment" target.
    The checked record keeps it a contact, and the report model is told so and told not to say otherwise."""
    rt, client, verdicts, holder = env
    case = await rt.store.new_case("telegram", "tg:600")
    cid = case["id"]
    verdicts[cid] = "scam"
    holder["handler"] = persona_with_intel(("phone", "+919000000001"))  # the model also reports the phone
    for text in DEMO_SCAM:
        await orch.handle_message(cid, "telegram", text)
    roles = {(i["kind"], i["value"]): (i["role"], i["grounded"]) for i in await rt.store.list_intel(cid)}
    assert roles[("phone", "+919000000001")] == ("contact", 1)
    assert roles[("upi", "fakeinvest.demo@okaxis")] == ("payment_destination", 1)
    assert roles[("bank_account", "000123456789")] == ("payment_destination", 1)
    assert roles[("name", "StockPro Ventures")] == ("account_holder", 1)
    assert roles[("name", "Rahul Mehta")] == ("claimed_identity", 1)
    assert roles[("apk", "https://stockpro-demo.example/StockPro.apk")] == ("app_download", 1)
    rows = {r["intel_kind"] + ":" + r["intel_value"]: r for r in await _csv(client, cid)}
    assert rows["phone:+919000000001"]["intel_role"] == "contact"
    assert rows["phone:+919000000001"]["intel_source_message"] == "If UPI not working, call me on +91 90000 00001."

    # the case report: the model sees the roles and the rule; invented identifiers are dropped
    seen = {}

    def report_model(step, kw):
        if step == "report":
            seen["system"] = kw["messages"][0]["content"]
            seen["payload"] = kw["messages"][1]["content"]
            return {"summary": "Investment scam.", "scam_type": "investment_trading", "modus_operandi": "x",
                    "key_points": [], "risk": "high", "recommended_action": "Report on 1930",
                    "suspect_identifiers": [{"kind": "phone", "value": "+91 90000 00001"},
                                            {"kind": "upi", "value": "made.up@okaxis"}]}
        return quiet_persona(step, kw)
    holder["handler"] = report_model
    rep = await REAL_WRITE_REPORT(cid)
    assert "never call a contact number a payment destination" in seen["system"]
    assert '"value": "+919000000001", "role": "contact"' in seen["payload"]
    assert rep["suspect_identifiers"] == [{"kind": "phone", "value": "+91 90000 00001"}]
    assert rep["identifiers_removed"] == 1
    assert {"kind": "phone", "value": "+919000000001", "role": "contact"}.items() <= next(
        x for x in rep["identifier_roles"] if x["kind"] == "phone").items()


async def test_report_for_a_case_that_is_not_a_scam_has_no_suspects(env):
    rt, _client, _verdicts, holder = env
    case = await rt.store.new_case("telegram", "tg:700")
    cid = case["id"]
    await orch.handle_message(cid, "telegram", INVITES[0])
    seen = {}

    def report_model(step, kw):
        seen["system"] = kw["messages"][0]["content"]
        return {"summary": "The fraudster sent a link.", "scam_type": "phishing", "modus_operandi": "x",
                "key_points": [], "risk": "high", "recommended_action": "x",
                "suspect_identifiers": [{"kind": "url", "value": "https://calendar.example.com/invite?room=alpha"}]}
    holder["handler"] = report_model
    rep = await REAL_WRITE_REPORT(cid)
    assert "NOT confirmed as a scam" in seen["system"]
    assert rep["suspect_identifiers"] == [] and rep["identifiers_removed"] == 1


# ---------- long messages (review P0 12) ----------
async def test_long_message_is_kept_whole_and_the_analysis_limit_is_stated(env):
    """The reviewer's experiment: the API accepts 10,000 characters, the orchestrator kept 4,000, and a 4,108
    character message lost its ending from the "full transcript" without a word."""
    from app.models import MAX_TEXT_CHARS
    rt, client, _verdicts, _holder = env
    ending = "END-MARKER pay to late.tail@okaxis"
    text = ("Please read this carefully. " * 200)[:4108 - len(ending) - 1] + " " + ending
    assert len(text) == 4108
    case = await rt.store.new_case("api", "api:long")
    await orch.handle_message(case["id"], "api", text)
    stored = (await rt.store.list_messages(case["id"]))[0]
    assert stored["text"] == text and stored["received_chars"] == 4108
    # detection, extraction and the persona still read MAX_TEXT_CHARS: the UPI after it is not extracted ...
    assert not [i for i in await rt.store.list_intel(case["id"]) if i["kind"] == "upi"]
    assert all(len(m["text"]) <= MAX_TEXT_CHARS for m in (await memory.get(case["id"]))["history"])
    # ... and the transcript says so instead of hiding it
    from app.web.export import build_pack
    transcript = (await build_pack(case["id"]))["transcript"]
    assert ending in transcript
    assert f"4108 characters; detection and extraction read the first {MAX_TEXT_CHARS}" in transcript
    assert "TRUNCATED" not in transcript


async def test_text_beyond_the_record_limit_is_marked_truncated(env):
    from app.models import MAX_STORED_CHARS
    rt, _client, _verdicts, _holder = env
    case = await rt.store.new_case("api", "api:huge")
    await orch.handle_message(case["id"], "api", "x" * (MAX_STORED_CHARS + 500))
    stored = (await rt.store.list_messages(case["id"]))[0]
    assert len(stored["text"]) == MAX_STORED_CHARS and stored["received_chars"] == MAX_STORED_CHARS + 500
    from app.web.export import build_pack
    transcript = (await build_pack(case["id"]))["transcript"]
    assert f"TRUNCATED: {MAX_STORED_CHARS} of {MAX_STORED_CHARS + 500} characters received are stored" in transcript


# ---------- delivery (review P0 10) ----------
@pytest.mark.parametrize("answer,outcome", [("ok", "accepted"), ("http503", "unknown"), ("rejected", "failed"), ("network", "unknown")])
async def test_telegram_reply_records_what_telegram_said(env, answer, outcome):
    """The reviewer's experiment: HTTP 200 and HTTP 503 from Telegram left the same transcript. Now the stored
    reply carries the outcome and the exported transcript marks a reply that was not delivered."""
    import app.channels.telegram as tg
    from app.channels.telegram_api import TelegramAPI

    rt, _client, _verdicts, _holder = env

    def transport(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/sendChatAction"):
            return httpx.Response(200, json={"ok": True, "result": True})
        if answer == "network":
            raise httpx.ConnectError("boom", request=request)
        if answer == "rejected":
            return httpx.Response(403, json={"ok": False, "error_code": 403})
        if answer == "http503":
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    tg.set_api(TelegramAPI("123:fake", client=httpx.AsyncClient(transport=httpx.MockTransport(transport))))
    try:
        await tg.process_update({"update_id": 1, "message": {"chat": {"id": 77, "type": "private"}, "text": "Hello, who is this?"}})
    finally:
        tg.set_api(None)
    case = await rt.store.get_or_create_case("telegram", "tg:77")
    persona = [m for m in await rt.store.list_messages(case["id"]) if m["role"] == "persona"]
    assert len(persona) == 1 and persona[0]["delivery"] == outcome
    ev = [e for e in await rt.store.events_for_case(case["id"]) if e.type == "message.delivery"]
    assert [e.data["delivery"] for e in ev] == ["submitted", outcome]
    assert {e.data["message_id"] for e in ev} == {persona[0]["id"]}
    from app.web.export import build_pack
    transcript = (await build_pack(case["id"]))["transcript"]
    if outcome == "accepted":
        assert "NOT DELIVERED" not in transcript and "delivery unknown" not in transcript
    elif outcome == "failed":
        assert "[NOT DELIVERED: the channel rejected this reply]" in transcript
    else:
        assert "[delivery unknown: no answer from the channel]" in transcript
