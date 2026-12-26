"""Invoke through replay.py, which passes an input-only job to an isolated pytest process."""
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

blocked = []

def offline(event, args):
    if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo", "socket.gethostbyname",
                 "socket.gethostbyaddr", "socket.getnameinfo", "socket.bind"}:
        blocked.append(event)
        raise RuntimeError("Network disabled for replay")

sys.addaudithook(offline)

from app import orchestrator as orch
from app.detection.prefilter import prefilter
from app.persona.safety import SecretContext
from test_phase6_parity import bench, SCORES  # noqa: F401
from test_v3_orch_support import v3, drain  # noqa: F401


def capture(detail):
    state = detail["state"]
    case = detail["case"]
    participant = detail.get("participant") or {}
    sender = {m["id"]: idx for idx, m in enumerate(
        (m for m in detail["messages"] if m["role"] == "scammer"), 1)}
    return {
        "supported": "participant" in detail,
        "intent": participant.get("intent"), "source": sender.get(participant.get("message_id")),
        "transaction": participant.get("transaction"), "reason": participant.get("reason"),
        "assistance": bool(case["victim_report"]), "kind": case["assistance_kind"],
        "interaction": case["interaction_type"], "segment": state.get("current_interaction"),
        "mode": case["conversation_mode"], "fraud": case["fraud_assessment"],
        "closed": case["status"] == "closed", "completion": case["completion_reason"],
        "report": detail["report_state"]["status"], "inbound": len(sender),
        "reply_modes": [e["data"]["mode"] for e in detail["events"] if e["type"] == "persona.reply"],
        "handoff": participant.get("handoff") or case.get("handoff") or detail.get("handoff"),
        "checklist": detail.get("checklist", participant.get("checklist")),
        **({"message_turns":sender, "evidence_turns":{str(token):
            [sender.get(source["message_id"]) for source in e["sources"]]
            for e in detail["evidence_records"] for token in
            [e.get("id"), e.get("evidence_id"), *e.get("intel_ids",[])] if token is not None}}
            if "checklist" in detail or "checklist" in participant else {}),
        "evidence": sorted([[e["kind"], e["value"], e["role"], e["category"], bool(e["suspect"]),
                             [sender.get(s["message_id"]) for s in e["sources"]]]
                            for e in detail["evidence_records"]], key=repr),
    }


async def release_fields(store, detail, state, *, finished=False):
    """Map database references to the sender turns and evidence values they support."""
    from app.evidence import is_suspect_case, network_exclusions
    from app.networks import LINK_KINDS
    from app.store import REVIEW_JOIN, SUPPORTED_ITEM

    sender, case = state["message_turns"], detail["case"]
    records = detail["evidence_records"]
    evidence = {i: [r["kind"], r["value"], [sender[s["message_id"]] for s in r["sources"]]]
                for r in records for i in r["intel_ids"]}

    def refs(value, field=""):
        if field in ("message_id", "transaction_message_id"):
            return sender[value] if value is not None else None
        if field in ("message_ids", "correction_message_ids"):
            return sorted(sender[i] for i in value)
        if field == "evidence_ids":
            return sorted([evidence[i] for i in value], key=repr)
        if isinstance(value, list):
            return [refs(item) for item in value]
        if isinstance(value, dict):
            return {k:refs(v,k) for k,v in value.items()}
        return value

    # This fixture contains a single authorised case. Use the store's support predicate
    # and retraction filters before the distinct-case count required for an actual link.
    eligible = is_suspect_case(case)
    candidates = []
    if eligible:
        rows = await store._all(
            f"""SELECT i.case_id,i.kind,i.norm,COALESCE(i.message_id,er.source_message_id) AS message_id
                FROM intel_items i {REVIEW_JOIN}
                WHERE i.case_id=? AND i.norm!='' AND {SUPPORTED_ITEM}""", (case["id"],))
        candidates = sorted([[r["kind"], r["norm"], refs(r["message_id"], "message_id")]
                             for r in await network_exclusions(store, rows) if r["kind"] in LINK_KINDS], key=repr)

    purpose = detail["participant"] or {}
    # Diagnostic traces explain disagreements without scoring transport-specific work.
    state["detector_reasons"] = [e["data"].get("reason_code") for e in detail["events"]
                                 if e["type"] == "scam.detected"]
    state["speaker_signals"] = next(([s["name"] for s in e["data"]["signals"]]
                                     for e in reversed(detail["events"]) if e["type"] == "interaction.classified"), [])
    state["release"] = {
        "action": detail["checklist"]["next_action"],
        "intent_sources": refs({k:purpose.get(k) for k in ("message_id","transaction_message_id","history")}),
        "checklist_sources": refs([{k:o[k] for k in ("id","message_ids","evidence_ids")}
                                   for o in detail["checklist"]["objectives"]]),
        "evidence_sources": sorted([[r["kind"], r["value"], r["grounded"],
                                     [[sender[s["message_id"]], s["span"], s["method"]] for s in r["sources"]]]
                                    for r in records], key=repr),
        "financial": refs(detail["analytics"]["financial"]),
        "review_status": case["review_status"],
        "review_items": sorted([[r["kind"],r["value"],r["confirmable"]] for r in records if r["intel_ids"]]),
        "link_eligible": eligible, "link_keys": candidates, "related": detail["related"],
    }
    if finished:
        report_state = detail["report_state"]
        report = report_state["report"]
        state["report_facts"] = None
        if report is not None:
            keys = ("participant","checklist","analytics","identifier_roles","fraud_assessment","review_status",
                    "victim_assistance","completion_reason","interaction_type","provisional","generated_by")
            state["report_facts"] = refs({k:report[k] for k in keys})
            state["report_matches_case"] = (
                report_state["status"] == "available" and report["input_revision"] == report_state["revision"]
                and report["case_id"] == case["id"] and report["channel"] == case["channel"]
                and all(report[k] == detail[k] for k in ("participant","checklist","analytics"))
                and all(report[k] == case[k] for k in ("fraud_assessment","completion_reason","interaction_type"))
                and report["victim_assistance"] == bool(case["victim_report"])
                and report["review_status"] == (case["review_status"] or "unreviewed"))


async def bridge_turn(bridge, text, i):
    """Exercise the real caption grouper, masking and outbox with no media sockets."""
    start = (i - 1) * 1000
    split = max(1, len(text) // 2)
    for j, part in enumerate((text[:split], text[split:])):
        event = dict(delta=part, event_id=f"segment-{i}-{j}", start_ms=start, end_ms=start + 500)
        await bridge._on_transcript("caller", event)
        await bridge._on_transcript("caller", event)  # retransmitted event, same ID
    assert bridge.lines_submitted == i - 1
    await bridge._timers["caller"]
    assert len(bridge._outbox) == 1
    await bridge._submit(bridge._outbox.popleft())
    assert bridge.lines_failed == 0 and bridge.lines_submitted == i
    if "word" in bridge._timers:
        await bridge._timers["word"]


async def perform(harness, row):
    channel = row["channel"]
    voice = channel == "voice"
    db_channel = "call" if voice else channel
    bridge = None
    if voice:
        cid = (await harness.rt.store.new_case("call", "call:fixture"))["id"]
        if job.get("bridge"):
            from app.voice.bridge import CallBridge
            bridge = CallBridge(None, "stream", "call", cid, harness.rt.settings, pause_s=0)
        else:
            context = SecretContext()
    elif channel == "playground":
        await harness.open_playground(mode="interactive")
    steps, previous, replies = [], Counter(), 0
    reviews = []
    for i, text in enumerate(row["turns"], 1):
        if steps and steps[-1]["closed"]:
            break  # Never submit remaining turns to a different case after an early stop.
        stream = "\n".join(row["turns"][:i])
        profile = "positive" if prefilter(stream)["score"] >= .30 else "ambiguous"
        harness.profile = row.get("profile", profile)
        assert harness.profile in SCORES
        started = time.perf_counter_ns()
        if voice:
            if bridge:
                await bridge_turn(bridge, text, i)
                assert harness.calls[cid]["handle_call_transcript"] == i
            else:
                safe = context.redact(text, started_at=i-1, closed_at=i-.5)
                await orch.handle_call_transcript(cid, "caller", safe, True,
                                                  start_ms=(i-1)*1000, end_ms=i*1000-500)
            await drain()
        else:
            await harness.send(channel, i, text)
        elapsed = (time.perf_counter_ns()-started)/1e6
        detail = await harness.detail(db_channel)
        cid = detail["case"]["id"]
        current = Counter(harness.calls[cid])
        state = capture(detail)
        if job.get("release"):
            await release_fields(harness.rt.store, detail, state)
        modes = state.pop("reply_modes")
        state.update(replies=modes[replies:], profile=harness.profile, attempts=dict(current-previous),
                     ms=round(elapsed, 4))
        steps.append(state)
        previous, replies = current, len(modes)
        if i in row.get("review_turns", []):
            # Explicit opt-in to the archives' reviewer operation. This is a proxy for a request.
            started = time.perf_counter_ns()
            await orch.apply_review(cid, "needs_more_info", reviewer="offline-reviewer")
            await drain()
            elapsed = (time.perf_counter_ns()-started)/1e6
            reviewed = capture(await harness.detail(db_channel))
            reviewed.update(after_turn=i, ms=round(elapsed,4),
                            attempts=dict(Counter(harness.calls[cid])-previous))
            reviews.append(reviewed)
            previous = Counter(harness.calls[cid])
    ended = None
    if voice or job.get("release"):
        started = time.perf_counter_ns()
        if voice:
            await orch.end_call(cid)
        elif not steps[-1]["closed"]:
            await orch.finish_investigation(cid)
        await drain()
        elapsed = (time.perf_counter_ns()-started)/1e6
        detail = await harness.detail(db_channel)
        ended = capture(detail)
        if job.get("release"):
            await release_fields(harness.rt.store, detail, ended, finished=True)
        ended.update(ms=round(elapsed, 4), attempts=dict(Counter(harness.calls[cid])-previous))
    return dict(id=row["id"], channel=channel, language=row["language"], planned=len(row["turns"]),
                steps=steps, after_end=ended if voice else None,
                **({"after_finish": ended} if job.get("release") and not voice else {}),
                **({"reviews":reviews, "planned_reviews":row["review_turns"]} if "review_turns" in row else {}))


job_path = Path(os.environ["REPLAY_JOB"])
job = json.loads(job_path.read_text())

@pytest.mark.parametrize("row", job["rows"], ids=lambda r: r["id"]+"-"+r["channel"])
async def test_replay(bench, row):
    result = await perform(bench, row)
    assert not blocked
    with Path(job["out"]).open("a") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
