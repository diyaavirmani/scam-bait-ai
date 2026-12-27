"""Real ASGI, store, orchestrator, event bus and exports. External services are local fakes."""
import asyncio
import hashlib
import json
from dataclasses import replace

import httpx
import pytest

import app.orchestrator as orch
import app.report as report
from app.channels import playground as pg
from app.events import Bus
from app.main import create_app
from app.models import Event
from app.report import write_case_report as real_report
from app.store import Store
from test_v3_orch_support import drain, v3  # noqa: F401

START = {"mode": "interactive", "client_id": "open"}
TURN = {"text": "Pay ₹499.99 before I can release the offer.", "client_id": "one"}
LINES = [{"role": "sender", "text": "Transfer ₹499 to example.recipient@okaxis. My OTP is",
          "timestamp": "2026-02-01T12:30:00+05:30"},
         {"role": "assistant", "text": "I received a call from 9855512929."},
         {"role": "sender", "text": "481920"}]


def client(rt):
    app = create_app(replace(rt.settings, dashboard_token="private"), run_startup=False)
    async def internal(request):
        if request.url.path.startswith(pg.BASE + "/"):
            request.headers["Authorization"] = "Bearer private"

    return httpx.AsyncClient(event_hooks={"request": [internal]}, transport=httpx.ASGITransport(app=app), base_url="https://test" + pg.BASE,
                             headers={"X-Playground": "1"})


async def post(http, path, **payload):
    response = await http.post(path, json=payload)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


@pytest.fixture
async def browser(v3):
    rt, _ = v3
    async with client(rt) as http:
        await post(http, "/session")
        yield http


async def test_session_contract_limits_and_provider_health(v3):
    rt, _ = v3
    async with client(rt) as http:
        assert (await http.get("/session")).status_code == 401
        assert (await http.post("/session", json={}, headers={"X-Playground": ""})).status_code == 403
        assert (await http.post("/session", json={}, headers={"Origin": "https://other"})).status_code == 403
        assert (await http.post("/session", content="{}", headers={"Content-Type": "text/plain"})).status_code == 415
        assert (await http.post("/cases", json={"text": "x" * (pg.MAX_BODY + 1)})).status_code == 413
        first = await http.post("/session", json={})
        assert first.status_code == 200
        cookie = first.headers["set-cookie"].lower()
        assert all(part in cookie for part in ("httponly", "secure", "samesite=strict", "path=" + pg.BASE))
        token = http.cookies[pg.COOKIE]
        saved, = await rt.store._all("SELECT * FROM playground_sessions")
        assert token not in str(saved) and saved["digest"] == hashlib.sha256(token.encode()).hexdigest()
        assert first.json() == await post(http, "/session")
        assert first.json()["provider"] == "limited"
        assert first.json()["remaining_attempts"] == rt.settings.playground_max_attempts
        rt.settings = replace(rt.settings, openai_api_key="fake", cerebras_api_key="fake")
        rt.health.observe("cerebras", "startup", 0)
        assert (await http.get("/session")).json()["provider"] == "limited"
        rt.health.observe("cerebras", "flag", 2)
        rt.health.observe("openai", "decisions", 4)
        assert (await http.get("/session")).json()["provider"] == "live"
        rt.health.observe("openai", "decisions", 10, "timeout")
        assert (await http.get("/session")).json()["provider"] == "limited"
        rt.cerebras.simulated = True
        assert (await http.get("/session")).json()["provider"] == "simulated"


async def test_interactive_uses_the_real_pipeline_and_committed_events(v3, browser):
    rt, sc = v3
    initial = await post(browser, "/cases", **START)
    cid = initial["case"]["id"]
    case = await rt.store.get_case(cid)
    assert case["synthetic"] and case["channel"] == "playground"
    assert not initial["messages"] and not initial["activity"]
    assert initial["report_state"]["status"] == "not_generated"
    assert not any(sc.calls.values())
    data = await post(browser, f"/cases/{cid}/messages", **TURN)
    incoming, reply = data["messages"]
    assert incoming["role"] == "sender" and incoming["text"] == TURN["text"]
    assert reply["role"] == "assistant" and reply["delivery"] == "returned"
    assert all(m["provenance"] == "live" for m in data["messages"])
    assert sc.calls["persona"] == 1 and sc.calls["detect"] == 1
    assert data["decision"]["confidence"] == "high"
    evidence, = data["evidence"]
    assert evidence["message_id"] == incoming["id"] and evidence["value"] == "INR 499.99"
    assert evidence["sources"] == [{"message_id": incoming["id"]}]
    assert not evidence["superseded_by"]
    events = {e.id: e for e in await rt.store.events_for_case(cid)}
    assert {e["type"] for e in data["activity"]} >= {"message.received", "persona.reply", "intel.extracted"}
    for event in data["activity"]:
        assert events[event["id"]].type == event["type"]
    assert not any(field in json.dumps(data) for field in
                   ("external_id", "input_revision", "providerScores", "reviewer", "usage_records"))
    assert (await browser.get(f"/cases/{cid}")).json() == data
    assert (await browser.get("/session")).json()["cases"][0]["turns"] == 1


async def test_parallel_retries_and_reopen_after_restart(v3, browser):
    rt, sc = v3
    cases = await asyncio.gather(*(post(browser, "/cases", **START) for _ in range(3)))
    cid, = {d["case"]["id"] for d in cases}
    path = f"/cases/{cid}/messages"
    first, second = await asyncio.gather(*(post(browser, path, **TURN) for _ in range(2)))
    assert first == second
    assert (await browser.post(path, json={**TURN, "text": "different"})).status_code == 409
    assert (await browser.post(path, json={**TURN, "client_id": "open"})).status_code == 409
    await drain()
    orch.reset_state()
    original = rt.store
    restored = Store(original.path)
    await restored.init()
    rt.store, rt.bus = restored, Bus(restored)
    try:
        assert await post(browser, path, **TURN) == first
        assert (await browser.get("/session")).json()["remaining_attempts"] == rt.settings.playground_max_attempts - 1
        assert sc.calls["persona"] == 1
    finally:
        rt.store, rt.bus = original, Bus(original)
        await restored.close()


async def test_guided_resumes_pauses_and_converts_once(v3, browser):
    root = await post(browser, "/cases", mode="guided", scenario="recruitment", client_id="g")
    path = "/cases/" + root["case"]["id"]
    first = await post(browser, path + "/next", step=0, client_id="step0")
    assert first["case"]["step"] == 1 and first["messages"][0]["text"] == pg.SCENARIOS["recruitment"].turns[0]
    assert (await browser.get(path)).json()["case"]["step"] == 1
    assert (await browser.post(path + "/next", json={"step": 0, "client_id": "again"})).status_code == 409
    manual = await post(browser, path + "/messages", **TURN)
    assert manual["case"]["step"] == 1 and manual["case"]["mode"] == "interactive"
    assert manual["case"]["scenario"] == "recruitment" and manual["case"]["turns"] == 2
    assert (await browser.post(path + "/next", json={"step": 1, "client_id": "step1"})).status_code == 409


@pytest.mark.parametrize("name", list(pg.SCENARIOS))
async def test_guided_uses_only_scenario_text_and_finishes(v3, browser, name):
    rt, sc = v3
    data = await post(browser, "/cases", mode="guided", scenario=name, client_id="g")
    path = "/cases/" + data["case"]["id"]
    turns = pg.SCENARIOS[name].turns
    for index, text in enumerate(turns):
        data = await post(browser, path + "/next", step=index, client_id=f"step{index}")
        assert data["case"]["step"] == index + 1
        assert [m["text"] for m in data["messages"] if m["role"] == "sender"][-1] == text
    assert data["case"]["status"] == "closed"
    assert data["case"]["completed_at"] and data["case"]["duration_seconds"] >= 0
    assert (await browser.post(path + "/messages", json=TURN)).status_code == 409
    if name == "assistance":
        assert data["case"]["victim_report"] and not data["evidence"]
        assert (await browser.get("/session")).json()["cases"][0]["victim_report"] is True
        assert data["messages"][1]["provenance"] == "guidance" and not sc.calls["persona"]
    if name == "investment":
        assert any(r["category"] == "corrected" for r in data["evidence"])
    await drain()
    assert sc.calls["report"] == 1


async def test_preview_and_import_use_identical_masks_and_no_reply(v3, browser):
    rt, sc = v3
    preview = await post(browser, "/preview", messages=LINES)
    assert preview["messages"][0]["timestamp"] == "2026-02-01T07:00:00+00:00"
    assert not await rt.store.list_cases() and not any(sc.calls.values())
    assert await post(browser, "/preview", **preview) == preview
    data = await post(browser, "/import", messages=LINES, client_id="imp")
    cid = data["case"]["id"]
    assert data["case"]["mode"] == "imported" and data["case"]["status"] == "closed"
    assert [m["text"] for m in data["messages"]] == [m["text"] for m in preview["messages"]]
    assert data["messages"][0]["source_timestamp"] == preview["messages"][0]["timestamp"]
    assert all(m["provenance"] == "imported" for m in data["messages"])
    for secret in ("example.recipient", "9855512929", "481920"):
        assert secret not in str(preview) + str(data) + str(await rt.store.list_messages(cid))
    assert sc.calls["detect"] == 1 and not sc.calls["persona"]
    assert (await post(browser, "/import", messages=LINES, client_id="imp"))["case"] == data["case"]
    assert (await browser.post(f"/cases/{cid}/messages", json=TURN)).status_code == 409
    async with client(rt) as other:
        await post(other, "/session")
        assert (await post(other, "/import", **preview, client_id="imp"))["case"]["id"] != cid


async def test_owner_scope_for_all_requests_and_event_notifications(v3, browser):
    rt, _ = v3
    own = (await post(browser, "/cases", **START))["case"]["id"]
    store = rt.store
    private = (await store.new_case("api", "api:private"))["id"]
    async with client(rt) as other:
        await post(other, "/session")
        stranger = (await post(other, "/cases", **START))["case"]["id"]
    for cid in (private, stranger, "c_000000000000"):
        path = "/cases/" + cid
        for suffix in ("", "/export.csv", "/export.pdf"):
            assert (await browser.get(path + suffix)).status_code == 404
        for suffix, fields in (("messages", {"text": "test"}), ("next", {"step": 0}), ("finish", {}), ("report", {})):
            response = await browser.post(path + "/" + suffix, json={"client_id": "try", **fields})
            assert response.status_code == 404 and cid not in response.text
        assert not await store.list_messages(cid)
    assert (await browser.get("https://test/api/v1/cases/" + private)).status_code == 401
    assert (await browser.get("https://test/api/v1/events/stream")).status_code == 401

    feed = await browser.get("/session")
    assert [r["id"] for r in feed.json()["cases"]] == [own]
    stream = pg.event_stream(pg._hash(browser.cookies[pg.COOKIE]))
    try:
        assert "retry" in await anext(stream)
        for cid in (private, stranger, own):
            await rt.bus.emit(Event(type="message.received", channel="api" if cid == private else "playground",
                                    case_id=cid, data={"text": "private content"}))
        frame = await asyncio.wait_for(anext(stream), 1)
        assert frame.startswith("data: ") and json.loads(frame[6:]) == {"case_id": own}
    finally:
        await stream.aclose()
    assert not rt.bus.subscriber_count


async def test_invalid_inputs_and_limits_do_not_spend_attempts(v3, browser):
    rt, sc = v3
    rt.settings = replace(rt.settings, playground_max_messages=1, playground_max_cases=2, playground_max_attempts=2)
    for payload in ({"mode": "guided"}, {"mode": "interactive", "scenario": "kyc"},
                    {"mode": "guided", "scenario": "bad"}, {"mode": "imported"}):
        assert (await browser.post("/cases", json={**payload, "client_id": "start"})).status_code == 422
    for bad in (LINES * 34, [{"role": "sender", "text": "x" * 4000}] * 6,
                [{"role": "sender", "text": "secret input", "timestamp": "bad"}]):
        response = await browser.post("/import", json={"client_id": "import", "messages": bad})
        assert response.status_code == 422 and "secret input" not in response.text
    cid = (await post(browser, "/cases", **START))["case"]["id"]
    path = f"/cases/{cid}/messages"
    for text in ("", "   ", "x" * 4001):
        assert (await browser.post(path, json={"text": text, "client_id": "test"})).status_code == 422
    assert not any(sc.calls.values())
    assert (await browser.get("/session")).json()["remaining_attempts"] == 2
    await post(browser, path, **TURN)
    assert (await browser.post(path, json={**TURN, "client_id": "second"})).status_code == 429
    assert (await browser.get("/session")).json()["remaining_attempts"] == 1
    another = (await post(browser, "/cases", **{**START, "client_id": "again"}))["case"]["id"]
    assert (await browser.post("/cases", json={**START, "client_id": "full"})).status_code == 429
    await post(browser, f"/cases/{another}/messages", **{**TURN, "client_id": "third"})
    assert (await browser.post(f"/cases/{another}/report", json={"client_id": "report"})).status_code == 409
    assert (await browser.get("/session")).json()["remaining_attempts"] == 0
    assert (await post(browser, path, **TURN))["case"]["turns"] == 1
    closed = await post(browser, f"/cases/{cid}/finish", client_id="done")
    assert closed["case"]["status"] == "closed"
    assert (await browser.post(f"/cases/{cid}/report", json={"client_id": "report"})).status_code == 429


async def test_report_and_fresh_exports_are_private_and_in_memory(v3, browser, monkeypatch, tmp_path):
    rt, sc = v3
    monkeypatch.setattr(report, "write_case_report", real_report)
    cid = (await post(browser, "/cases", **START))["case"]["id"]
    path = f"/cases/{cid}"
    await post(browser, path + "/messages", **TURN)
    assert (await browser.get(path + "/export.csv")).status_code == 409
    await post(browser, path + "/finish", client_id="finish")
    await drain()
    live = (await browser.get(path)).json()
    assert live["report_state"]["status"] == "available" and live["report_state"]["report"]["version"] == 1
    csv = await browser.get(path + "/export.csv")
    pdf = await browser.get(path + "/export.pdf")
    assert csv.status_code == pdf.status_code == 200
    assert cid in csv.text and "499.99" in csv.text and pdf.content.startswith(b"%PDF")
    assert pdf.headers["X-CSV-SHA256"] == hashlib.sha256(csv.content).hexdigest()
    assert not (tmp_path / "exports" / cid).exists()
    assert "report_v1.json" not in str(live) and "input_revision" not in str(live)
    await rt.store.add_message(cid, "scammer", "A late correction")
    assert (await browser.get(path + "/export.csv")).status_code == 409
    detail = (await browser.get(path)).json()
    assert detail["report_state"]["status"] == "outdated" and not detail["report_state"].get("report")
    new = await post(browser, path + "/report", client_id="retry")
    assert new["report_state"]["report"]["version"] == 2
    assert (await post(browser, path + "/report", client_id="retry")) == new
    assert sc.calls["report"] == 2
    await post(browser, "/reset")
    assert not (tmp_path / "out" / "reports" / cid).exists()


async def test_expiry_revokes_and_sweeps_only_the_owner(v3, browser):
    rt, _ = v3
    cid = (await post(browser, "/cases", **START))["case"]["id"]
    async with client(rt) as other:
        await post(other, "/session")
        other_id = (await post(other, "/cases", **START))["case"]["id"]
    key = pg._hash(browser.cookies[pg.COOKIE])
    await rt.store._write("UPDATE playground_sessions SET expires=0 WHERE digest=?", (key,))
    for suffix in ("/session", "/events", f"/cases/{cid}", f"/cases/{cid}/export.csv"):
        assert (await browser.get(suffix)).status_code == 401
    assert (await browser.post(f"/cases/{cid}/messages", json=TURN)).status_code == 401
    await pg.expire_sessions()
    assert not await rt.store.get_case(cid) and await rt.store.get_case(other_id)
    assert not await rt.store._all("SELECT * FROM playground_requests WHERE digest=?", (key,))
    assert not (await post(browser, "/session"))["cases"]


async def test_reset_interrupts_a_delayed_reply_and_revokes_old_cookie(v3, browser):
    rt, sc = v3
    old = browser.cookies[pg.COOKIE]
    cid = (await post(browser, "/cases", **START))["case"]["id"]
    gate = sc.gates["persona"] = asyncio.Event()
    pending = asyncio.create_task(browser.post(f"/cases/{cid}/messages", json=TURN))
    try:
        async with asyncio.timeout(4):
            while not sc.calls["persona"]:
                await asyncio.sleep(0.01)
            assert not (await post(browser, "/reset"))["cases"]
            assert browser.cookies[pg.COOKIE] != old
            assert (await pending).status_code == 401
    finally:
        gate.set()
        await pending
    await drain()
    assert not await rt.store.get_case(cid)
    assert not await rt.store.events_for_case(cid)
    assert (await browser.get(f"/cases/{cid}")).status_code == 404
    async with client(rt) as previous:
        previous.cookies.set(pg.COOKIE, old)
        assert (await previous.get("/session")).status_code == 401


async def test_retry_after_send_commit_does_not_advance_twice(v3, browser, monkeypatch):
    rt, sc = v3
    data = await post(browser, "/cases", mode="guided", scenario="recruitment", client_id="g")
    path = "/cases/" + data["case"]["id"] + "/next"
    original = rt.store._write

    async def interrupted(sql, params=()):
        if sql.startswith("UPDATE playground_requests SET complete"):
            raise RuntimeError("simulated interruption after sender commit")
        return await original(sql, params)

    monkeypatch.setattr(rt.store, "_write", interrupted)
    payload = {"client_id": "step", "step": 0}
    assert (await browser.post(path, json=payload)).status_code == 500
    monkeypatch.setattr(rt.store, "_write", original)
    result = await post(browser, path, **payload)
    assert result["case"]["turns"] == result["case"]["step"] == 1
    assert sc.calls["persona"] == sc.calls["detect"] == 1
    assert (await browser.get("/session")).json()["remaining_attempts"] == rt.settings.playground_max_attempts - 1


async def test_failed_sender_persistence_allows_a_safe_retry(v3, browser, monkeypatch):
    rt, sc = v3
    path = "/cases/" + (await post(browser, "/cases", **START))["case"]["id"] + "/messages"
    original = rt.store.add_message

    async def failed(*args, **kwargs):
        raise RuntimeError("simulated interrupted database")

    monkeypatch.setattr(rt.store, "add_message", failed)
    assert (await browser.post(path, json=TURN)).status_code == 503
    assert not any(sc.calls.values())
    monkeypatch.setattr(rt.store, "add_message", original)
    result = await post(browser, path, **TURN)
    assert result["case"]["turns"] == 1 and sc.calls["persona"] == 1


async def test_failed_report_can_retry_without_reopening_or_leaking_provider_data(v3, browser, monkeypatch):
    rt, sc = v3
    monkeypatch.setattr(report, "write_case_report", real_report)
    original = report._model_report

    async def failed(*args):
        raise TimeoutError("private provider detail")

    monkeypatch.setattr(report, "_model_report", failed)
    data = await post(browser, "/import", client_id="imp", messages=[{"role": "sender", "text": TURN["text"]}])
    path = "/cases/" + data["case"]["id"]
    await drain()
    failed_case = (await browser.get(path)).json()
    assert failed_case["case"]["status"] == "closed"
    assert failed_case["report_state"]["status"] == "failed"
    assert "private provider detail" not in str(failed_case)
    assert (await browser.get(path + "/export.pdf")).status_code == 409
    monkeypatch.setattr(report, "_model_report", original)
    updated = await post(browser, path + "/report", client_id="retry")
    assert updated["report_state"]["status"] == "available"
    assert updated["case"] == data["case"] and sc.calls["detect"] == 1


async def test_interactive_masks_secrets_in_store_and_across_turns(v3, browser):
    rt, _ = v3
    cid = (await post(browser, "/cases", **START))["case"]["id"]
    path = f"/cases/{cid}/messages"
    await post(browser, path, client_id="first", text="Call me at 9866612999 or me@example.org. My OTP is")
    result = await post(browser, path, client_id="second", text="485902")
    artifacts = str(result) + str(await rt.store.list_messages(cid)) + str(await rt.store.events_for_case(cid))
    for secret in ("9866612999", "me@example.org", "485902"):
        assert secret not in artifacts
    assert "[redacted]" in result["messages"][-2]["text"]
    assert not any(i["kind"] in ("phone", "email") for i in result["evidence"])


async def test_public_assets_but_never_operator_data_or_unbounded_sessions(v3):
    from app.privacy import training_reuse_allowed
    rt, sc = v3
    settings = replace(rt.settings, dashboard_token="", training_reuse_enabled=True)
    unprotected = create_app(settings, run_startup=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=unprotected), base_url="https://test") as http:
        blocked = await http.post(pg.BASE + "/session", headers={"X-Playground": "1"}, json={})
        assert blocked.status_code == 503
        assert not await rt.store._all("SELECT * FROM playground_sessions")

    rt.settings = replace(settings, dashboard_token="operator-only", playground_max_sessions=1)
    async with client(rt) as first, client(rt) as second:
        await post(first, "/session")
        assert (await second.post("/session", json={})).status_code == 429
        assert (await first.get("https://test/api/v1/dashboard")).status_code == 401
        assert (await first.get("https://test/api/v1/events/stream")).status_code == 401
        case = (await post(first, "/cases", **START))["case"]
        assert not training_reuse_allowed(await rt.store.get_case(case["id"]), rt.settings)
        assert not any(sc.calls.values())
        await first.post("/reset", json={})
        assert await rt.store.get_case(case["id"]) is None
        assert not await rt.store._all("SELECT * FROM playground_requests")
