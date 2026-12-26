"""Isolated V8 failure fixtures. No production services or persistent database."""
import argparse
import asyncio
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

from app import orchestrator, report
from app.events import Bus
from app.web import api
from test_v3_orch_support import drain
from v8_replay import apply, fixture, rows, seed, suggestion, verify, view


async def restart(rt):
    """Clean reopen in a single process, like the project's restart test."""
    await drain()
    await rt.store.close()
    await rt.store.init()
    rt.bus = Bus(rt.store)
    orchestrator.reset_state()
    if hasattr(rt.bus, "report_refresh"):
        rt.bus.report_refresh.recover()
        await drain()


async def one(args, row, event, records):
    operation, failure = event["operation"], row["failure"]
    if operation == "relationship" or (operation == "final" and failure in (
            "validation_error", "stale_version", "cache_invalidation_failure")):
        return {"unsupported": True}
    async with fixture(args.trace.parent) as (rt, _):
        store = rt.store
        target = event["id"]
        peer = event["before"].get("direct_with")
        # One unchanged, unrelated case with no overlapping identifier.
        unrelated = next(k for k, r in records.items() if k not in (target, peer) and
                         not any("@" in t or "://" in t for t in r["turns"]))
        ids = {}
        for key in (target, peer, unrelated):
            if key:
                ids[key] = await seed(store, records[key], is_open=key == target and operation == "final")
        reverse = {v: k for k, v in ids.items()}
        cid = ids[target]
        await suggestion(store, cid, event)
        for key, case_id in ids.items():
            if key != target or operation != "final":
                await report.write_case_report(case_id)
        original = await api.case_detail(ids[unrelated])

        async def read():
            return view(await api.case_detail(cid), reverse)

        initial = await read()
        injected = False
        if row["phase"] == "pre_commit":
            if failure in ("commit_failure", "write_timeout"):
                error = sqlite3.OperationalError("test rollback") if failure == "commit_failure" else TimeoutError()
                with patch.object(store.db, "commit", side_effect=error) as fault:
                    try:
                        await apply(cid, event)
                    except (sqlite3.OperationalError, TimeoutError, RuntimeError):
                        pass
                    injected = fault.await_count > 0
                await store.db.rollback()  # the caller explicitly rolls back before retry
            elif failure == "worker_restart":
                await restart(rt)
                injected = True
            elif failure == "stale_version":
                injected = await apply(cid, event, conflict=True) == "409"
            elif failure == "validation_error":
                injected = await apply(cid, event, invalid=True) == "422"
            await drain()
            immediate = await read()
            outcome = await apply(cid, event)
        else:
            if failure == "cache_invalidation_failure":
                emit = rt.bus.emit

                async def drop_notification(notification):
                    nonlocal injected
                    if notification.type == "network.invalidated":
                        injected = True
                        return notification
                    return await emit(notification)

                with patch.object(rt.bus, "emit", side_effect=drop_notification):
                    outcome = await apply(cid, event)
            else:
                outcome = await apply(cid, event)
            await drain()
            if failure == "projection_timeout":
                with patch.object(store, "list_messages", side_effect=TimeoutError()):
                    try:
                        await api.case_detail(cid)
                    except TimeoutError:
                        injected = True
            immediate = await read()
            if failure == "reader_restart":
                await restart(rt)
                injected = True
            elif failure in ("lost_ack", "duplicate_delivery"):
                # Ignore the first response, redeliver the identical request.
                for _ in range(1 if failure == "lost_ack" else 2):
                    outcome = await apply(cid, event)
                    await drain()
                injected = True
            elif failure == "cache_invalidation_failure":
                if hasattr(rt.bus, "report_refresh"):
                    rt.bus.report_refresh.recover()
        await drain()
        recovered = await read()
        preserved = original == await api.case_detail(ids[unrelated])
        if operation == "final":
            writes = sum(r["dimension"] == "mode" and r["to_value"] == "closed"
                         for r in await store.list_transitions(cid))
        else:
            writes = recovered["reviews"] - initial["reviews"]
        return dict(injected=injected, outcome=outcome, initial=initial, immediate=immediate, recovered=recovered,
                    writes=writes, unrelated_unchanged=preserved)


async def run(args):
    verify(args.corpus)
    assert hasattr(report, "refresh_case_report") == (args.mode == "phase11")
    inputs = {x["id"]: x for x in rows(args.corpus, "inputs")}
    events = {x["event_id"]: x for x in rows(args.corpus, "events")}
    output = {}
    for row in rows(args.corpus, "recovery"):
        output[row["test_id"]] = await one(args, row, events[row["event_id"]], inputs)
    args.trace.write_text(json.dumps(output, sort_keys=True))
    print(args.mode, len(output), "recovery entries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("phase10", "phase11"), required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    args = parser.parse_args()
    args.trace, args.corpus = args.trace.resolve(), args.corpus.resolve()
    asyncio.run(run(args))
