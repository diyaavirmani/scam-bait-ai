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
