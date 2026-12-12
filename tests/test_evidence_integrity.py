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
    await orch.handle_message(cid, "telegram", "Pay on UPI fakeinvest dot demo at okaxis")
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
