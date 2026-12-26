"""Offline V7 replay. Reads inputs and events only. Run from the checkout with PYTHONPATH=.:tests."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
import platform
import time

from app import evidence
from app.config import Settings
from app.events import Bus
from app.extraction import extract
from app.models import Event
from app.orchestrator import intent
from app.report.state import report_state
from app.runtime import Runtime, set_runtime
from app.store import Store
from app.web.api import case_detail, EvidenceReviewIn
from test_phase6_playground import client as playground_client, post
from test_v3_orch_support import client as dashboard_client

DECISIONS = {"confirm": "confirmed", "reject": "rejected", "correct": "corrected", "clear": "cleared"}
KINDS = {"upi", "amount", "url"}


def load(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


async def seed(store, visitor, row, *, participants):
    channel = "call" if row["channel"] == "voice" else row["channel"]
    if channel == "playground":
        opened = await post(visitor, "/cases", mode="interactive", client_id="open-" + row["id"])
        cid = opened["case"]["id"]
    else:
        cid = (await store.new_case(channel, row["id"]))["id"]
    await store.update_case(cid, fraud_assessment="suspected", synthetic=1)
    for i, text in enumerate(row["turns"]):
        mid = await store.add_message(cid, "scammer", text)
        if participants:
            context = "\n".join(t[:600] for t in row["turns"][:i])
            signal = intent.interpret(text, context).observation()
            event = "transcript.committed" if channel == "call" else "message.received"
            await store.add_event(Event(case_id=cid, channel=channel, type=event,
                                        data={"message_id": mid, "participant": signal}))
        for item in extract(text):
            source, body = mid, text
            if item.source != "regex":
                history = await store.list_messages(cid)
                source = evidence.find_source(item.kind, item.value, history)
                body = next((m["text"] for m in history if m["id"] == source), "")
            await store.add_intel(cid, item.kind, item.value, source, grounded=source is not None,
                                  role=evidence.infer_role(item.kind, item.value, body))
    return cid


def items(records, messages, history):
    """Match the record's actual source turn. Keep unaddressable occurrences separate in scoring."""
    indices = {m["id"]: i for i, m in enumerate(messages, 1)}
    revisions = Counter((r["kind"], r["norm"]) for r in history)
    result = []
    for r in records:
        if r["kind"] not in KINDS or not r["intel_ids"]:
            continue
        decision = (r.get("review") or {}).get("decision")
        result.append(dict(kind=r["kind"], value=r["value"], message_index=indices.get(r["message_id"]),
                           item_id=r["intel_ids"][0], category=r["category"], decision=decision,
                           corrected_value=r["superseded_by"] if decision == "corrected" else None,
                           revision=r.get("revision", revisions[r["kind"], r["norm"]]),
                           available=r["category"] in evidence.SUPPORTED and r["grounded"]))
    return result


def view(detail, keys):
    return dict(items=items(detail["evidence_records"], detail["messages"], detail["item_reviews"]),
                history=len(detail["item_reviews"]),
                direct=sorted(keys[x["case_id"]] for x in detail["related"] if x["shared"]),
                checklist=detail["checklist"])


def target_item(items, event, replacement=False):
    value = event["corrected_value"] if replacement else event["value"]
    return next((r for r in items if r["kind"] == event["kind"] and r["value"] == value and
                 (replacement or r["message_index"] == event["message_index"])), None)


async def dispatch(client, visitor, cid, event, before, use_visitor):
    decision = DECISIONS[event["decision"]]
    base = dict(decision=decision, expected_revision=event["expected_revision"])
    if use_visitor:
        # The visitor route accepts only opaque observation IDs. Use a nonexistent
        # ID when the requested value has no matching source observation.
        original = target_item(before["items"], event)
        base.update(item_id=original["item_id"] if original else 1_000_000, client_id=event["event_id"])
        if "corrected_value" in event:
            other = target_item(before["items"], event, True)
            base["replacement_id"] = other["item_id"] if other else 1_000_000
        return await visitor.post(f"/cases/{cid}/review", json=base)
    base.update(kind=event["kind"], value=event["value"])
    if "corrected_value" in event:
        base["corrected_value"] = event["corrected_value"]
    if decision == "confirmed" and before:
        base["source_message_id"] = before["message_ids"][event["message_index"] - 1]
    return await client.post(f"/api/v1/cases/{cid}/evidence/review", json=base)


async def replay(args, store, client, visitor):
    records = load(args.corpus / "inputs.jsonl")
    events = load(args.corpus / "events.jsonl")
    await post(visitor, "/session")
    initial, ids = {}, {}
    for row in records:
        rid = row["id"]
        cid = ids[rid] = await seed(store, visitor, row, participants=not args.reviews_only)
        messages = await store.list_messages(cid)
        records_here = evidence.build_records(await store.get_case(cid), messages, await store.list_intel(cid))
        initial[rid] = items(records_here, messages, [])
    keys = {v: k for k, v in ids.items()}
    channels = {r["id"]: r["channel"] for r in records}
    attempts = []
    for version, e in enumerate(events, 1):
        rid = e["id"]
        cid = ids.get(rid, f"c_{int(rid.split('-')[-1]):012x}")
        before = after = status = None
        use_visitor = channels.get(rid) == "playground" and not args.operator_only
        if rid in ids:
            detail = await case_detail(cid)
            before = view(detail, keys)
            before["message_ids"] = [m["id"] for m in detail["messages"]]
            revision = detail["report_state"]["revision"]
            saved = Event(type="case.summary", case_id=cid, channel=detail["case"]["channel"],
                          data={"report": {"version": version, "input_revision": revision, "summary": "Fixture"}})
            saved.id = await store.add_event(saved)
            assert report_state([saved], revision, False)["status"] == "available"
        start = time.perf_counter()
        response = await dispatch(client, visitor, cid, e, before, use_visitor)
        ms = round((time.perf_counter() - start) * 1000, 3)
        if rid in ids:
            before.pop("message_ids")
            detail = await case_detail(cid)
            after = view(detail, keys)
            status = detail["report_state"]["status"]
            assert detail["report_state"]["report"]["version"] == version
        else:
            assert await store.get_case(cid) is None
        attempts.append(dict(event_id=e["event_id"], id=rid, status=response.status_code, report=status,
                             before=before, after=after, visitor=use_visitor, ms=ms))
        if version % 100 == 0:
            print(args.mode, version, "attempts complete", flush=True)
    for row in records:
        assert row["turns"] == [m["text"] for m in await store.list_messages(ids[row["id"]])]
    audit = await store._one("SELECT COUNT(*) AS n FROM audit_log WHERE action='evidence.reviewed'")
    reviews = await store._one("SELECT COUNT(*) AS n FROM evidence_reviews")
    return dict(mode=args.mode, operator_only=args.operator_only, reviews_only=args.reviews_only,
                python=platform.python_version(),
                initial=initial, attempts=attempts, audit=audit["n"], reviews=reviews["n"])


async def main(args):
    assert ("expected_revision" in EvidenceReviewIn.model_fields) == (args.mode == "phase10")
    settings = Settings(demo_mode=True, playground_max_cases=50, playground_max_attempts=500)
    store = Store(":memory:")
    await store.init()
    rt = Runtime(settings=settings, store=store, bus=Bus(store))
    set_runtime(rt)
    try:
        async with dashboard_client() as client, playground_client(rt) as visitor:
            trace = await replay(args, store, client, visitor)
            args.trace.write_text(json.dumps(trace, ensure_ascii=False, sort_keys=True), encoding="utf8")
    finally:
        await store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("phase9", "phase10"), required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--operator-only", action="store_true")
    parser.add_argument("--reviews-only", action="store_true", help="Omit participant signals")
    asyncio.run(main(parser.parse_args()))
