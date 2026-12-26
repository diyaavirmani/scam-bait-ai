"""V8 offline reports and mutations. Run from a frozen checkout with PYTHONPATH=.:tests."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager, chdir
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from app import evidence, orchestrator, report
from app.config import Settings
from app.events import Bus
from app.extraction import extract
from app.models import Event
from app.orchestrator import intent
from app.runtime import Runtime, set_runtime
from app.store import Store
from app.web import api, export
from test_a2_fakes import FakeCerebras, FakeOpenAI
from test_v3_orch_support import Scripted, drain


def rows(root, name):
    return [json.loads(line) for line in (root / (name + ".jsonl")).read_text(encoding="utf8").splitlines()]


def verify(root):
    for name, meta in json.loads((root / "manifest.json").read_text())["files"].items():
        data = (root / name).read_bytes()
        assert len(data.splitlines()) == meta["rows"] and hashlib.sha256(data).hexdigest() == meta["sha256"]


@asynccontextmanager
async def fixture(folder):
    with TemporaryDirectory(dir=folder) as temp, chdir(temp):
        orchestrator.reset_state()
        sc = Scripted()
        store = Store("fixture.db")
        await store.init()
        rt = Runtime(settings=Settings(demo_mode=True), store=store, bus=Bus(store),
                     cerebras=FakeCerebras(sc.model), openai=FakeOpenAI())
        set_runtime(rt)
        try:
            yield rt, sc
        finally:
            await drain()
            await store.close()


async def seed(store, row, is_open=False):
    """Deterministic anonymous keys and one common synthetic eligibility state."""
    cid = "c_" + hashlib.sha256(row["id"].encode()).hexdigest()[:12]
    channel = "call" if row["channel"] == "voice" else row["channel"]
    await store._write("INSERT INTO cases (id,channel,external_id,created_at,updated_at,synthetic) "
                       "VALUES (?,?,?,datetime('now'),datetime('now'),1)", (cid, channel, cid))
    await store.update_case(cid, fraud_assessment="suspected", status="watching" if is_open else "closed")
    if channel == "playground":
        await store._write("INSERT OR IGNORE INTO playground_sessions (digest,expires) VALUES ('v8',4102444800)")
        await store._write("INSERT INTO playground_cases (case_id,digest,mode) VALUES (?,'v8','interactive')", (cid,))
    for i, text in enumerate(row["turns"]):
        mid = await store.add_message(cid, "scammer", text)
        signal = intent.interpret(text, "\n".join(t[:600] for t in row["turns"][:i])).observation()
        event = "transcript.committed" if channel == "call" else "message.received"
        await store.add_event(Event(case_id=cid, channel=channel, type=event,
                                    data={"message_id": mid, "participant": signal}))
        for item in extract(text):
            source, body = mid, text
            if item.source != "regex":
                history = await store.list_messages(cid)
                source = evidence.find_source(item.kind, item.value, history)
                body = next((m["text"] for m in history if m["id"] == source), "")
            role = evidence.infer_role(item.kind, item.value, body)
            added = await store.add_intel(cid, item.kind, item.value, source, grounded=source is not None, role=role)
            if added:
                await store.add_event(Event(case_id=cid, channel=channel, type="intel.extracted",
                                            data=dict(kind=item.kind, value=item.value, message_id=source,
                                                      role=role, source=item.source, grounded=source is not None)))
    return cid


def links(values, reverse):
    return {reverse[x["case_id"]]: x["relationship"] for x in values}


def view(detail, reverse):
    state = detail["report_state"]
    saved = state["report"] or {}
    records = detail["evidence_records"]
    return dict(closed=detail["case"]["status"] == "closed", status=state["status"],
                version=saved.get("version", 0), reviews=len(detail["item_reviews"]),
                active=[[r["kind"], r["value"]] for r in records if r["suspect"]],
                current_values=[[r["kind"], r["value"]] for r in saved.get("identifier_roles", [])],
                links=links(detail["related"], reverse),
                saved_links=links(saved.get("analytics", {}).get("related", []), reverse),
                decisions=[[r["kind"], r["value"], r["decision"], r["corrected_value"]]
                           for r in detail["item_reviews"]])


async def check_json(cid, saved, historical=False):
    if not hasattr(export, "export_json"):
        return "unsupported"
    try:
        response = await export.export_json(cid, saved["version"] if historical else None)
    except HTTPException as exc:
        return str(exc.status_code)
    body = json.loads(response.body)
    ok = (hashlib.sha256(response.body).hexdigest() == response.headers["x-sha256"]
          and body["report"] == saved and body["status"] == ("historical" if historical else "available"))
    return "ok" if ok else "mismatch"


async def fresh(store, cid, reverse):
    saved = await report.write_case_report(cid)
    detail = await api.case_detail(cid)
    result = view(detail, reverse)
    mids = {m["id"]: i for i, m in enumerate(detail["messages"], 1)}
    def locate(r):
        return dict(turn=mids.get(r["message_id"]), value=r["value"], role=r["role"],
                    kind=r.get("kind", "amount"), span=r.get("span"), corrected=r.get("corrected", False))
    result.update(identifiers=[locate(r) for r in saved.get("identifier_roles", [])],
                  financial=[locate(r) for r in saved.get("analytics", {}).get("financial", []) if r["value"]],
                  analytics="analytics" in saved, totals=saved.get("analytics", {}).get("totals"),
                  analytics_match="analytics" in saved and saved["analytics"] == detail.get("analytics"),
                  generated_by=saved.get("generated_by"), export_json=await check_json(cid, saved) if saved else "no_report")
    files = [r for r in detail["evidence"] if r["kind"] == "report"]
    if files:
        body = Path(files[-1]["path"]).read_bytes()
        result["file_ok"] = (hashlib.sha256(body).hexdigest() == files[-1]["sha256"]
                             and json.loads(body) == saved == detail["report_state"]["report"])
    try:
        package = await export.evidence_package(cid)
        result["package_ok"] = (package["report_state"] == "available"
                                and package["report_version"] == saved.get("version") and
                                all(hashlib.sha256(Path(f["path"]).read_bytes()).hexdigest() == f["sha256"]
                                    for f in package["files"].values()))
    except Exception as exc:
        result["package_error"] = type(exc).__name__
    return result, saved


async def suggestion(store, cid, event):
    if event["operation"] == "correction":
        # Previous values in V8 are absent from the transcript. Keep that fact visible.
        await store.add_intel(cid, event["payload"]["kind"], event["before"]["value"], None, grounded=False)


async def apply(cid, event, *, conflict=False, invalid=False):
    op, payload = event["operation"], event["payload"]
    if op == "relationship":
        return "unsupported"
    try:
        if op == "final":
            await api.finish_case(cid)
        else:
            decision = {"confirm": "confirmed", "reject": "rejected", "correction": "corrected"}[op]
            body = api.EvidenceReviewIn(kind=payload["kind"], value=event["before"]["value"],
                                        decision="invalid" if invalid else decision,
                                        corrected_value=payload["value"] if op == "correction" else None,
                                        expected_revision=1 if conflict else 0)
            await api.review_evidence_item(cid, body)
    except HTTPException as exc:
        return str(exc.status_code)
    return "ok"


async def actions(store, events, ids, reverse):
    by_key = {}
    results = []
    for e in events:
        duplicate = e["operation"] == "duplicate"
        if duplicate:
            original = by_key[e["idempotency_key"]]
            assert original["event_id"] == e["duplicate_of"] and e["payload"] == original["payload"]
        else:
            original = by_key[e["idempotency_key"]] = e
        cid = ids[e["id"]]
        if not duplicate:
            await suggestion(store, cid, original)
        before = view(await api.case_detail(cid), reverse)
        outcome = await apply(cid, original)
        await drain()
        after = view(await api.case_detail(cid), reverse)
        results.append(dict(event_id=e["event_id"], result=outcome, before=before, after=after))
    return results


async def supplemental(root, store, ids, events):
    """After blind reports and ordered requests, apply outstanding human actions only."""
    done = {e["id"] for e in events if e["operation"] in ("confirm", "correction", "reject")}
    for row in rows(root, "labels"):
        h = row["human"]
        action = {"confirmed": "confirm", "rejected": "reject", "corrected": "correction"}.get(h["outcome"])
        if not action or row["id"] in done:
            continue
        event = dict(operation=action, before=dict(value=h.get("previous_value", h["value"])),
                     payload=dict(kind=h["kind"], value=h["value"]))
        cid = ids[row["id"]]
        await suggestion(store, cid, event)
        await apply(cid, event)
    await drain()


async def run(args):
    verify(args.corpus)
    assert hasattr(report, "refresh_case_report") == (args.mode == "phase11")
    events = rows(args.corpus, "events")
    open_ids = {e["id"] for e in events if e["operation"] == "final"}
    async with fixture(args.trace.parent) as (rt, sc):
        store = rt.store
        inputs = rows(args.corpus, "inputs")
        ids = {r["id"]: await seed(store, r, r["id"] in open_ids) for r in inputs}
        reverse = {v: k for k, v in ids.items()}
        initial, saved = {}, {}
        for i, (rid, cid) in enumerate(ids.items(), 1):
            initial[rid], saved[rid] = await fresh(store, cid, reverse)
            if i % 50 == 0:
                print(args.mode, i, "initial reports", flush=True)
        trace = dict(mode=args.mode, initial=initial, model_initial=sc.calls["report"])
        args.trace.write_text(json.dumps(trace, sort_keys=True))
        trace["events"] = await actions(store, events, ids, reverse)
        trace["model_after_events"] = sc.calls["report"]
        print(args.mode, len(trace["events"]), "updates", flush=True)
        await supplemental(args.corpus, store, ids, events)
        after = {}
        for rid, cid in ids.items():
            detail = await api.case_detail(cid)
            now = after[rid] = view(detail, reverse)
            if now["version"] > initial[rid]["version"]:
                now["historical"] = await check_json(cid, saved[rid], historical=True)
            if now["status"] != "available" or now["version"] > initial[rid]["version"]:
                now["export_json"] = await check_json(cid, detail["report_state"]["report"])
            if now["status"] == "available":
                now["matches_detail"] = ("analytics" in detail and
                                         detail["analytics"] == detail["report_state"]["report"].get("analytics"))
        for row in inputs:
            assert row["turns"] == [m["text"] for m in await store.list_messages(ids[row["id"]])]
        trace.update(after=after, model_total=sc.calls["report"])
        args.trace.write_text(json.dumps(trace, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("phase10", "phase11"), required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    args = parser.parse_args()
    args.trace, args.corpus = args.trace.resolve(), args.corpus.resolve()
    asyncio.run(run(args))
