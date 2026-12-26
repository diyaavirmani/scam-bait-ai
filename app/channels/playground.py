"""Isolated, cookie-owned synthetic investigations. The service runs one worker.

All writes for one visitor are serialized. Retries use a durable request ID, while reset
can revoke access and interrupt an outstanding provider call without waiting for a reply.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
import weakref
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, model_validator

import app.orchestrator as orch
from app import privacy, report as reports
from app.channels import transcript
from app.channels.playground_view import case_snapshot, masked, provider, public_report, summary
from app.channels.scenarios import SCENARIOS
from app.events.sse import KEEPALIVE_S
from app.models import MAX_TEXT_CHARS
from app.runtime import get_runtime
from app.web import export

BASE = "/api/v1/playground"
COOKIE = "playground_session"
MAX_BODY = 256 * 1024  # includes escaped Unicode and JSON structure for a 20,000 character transcript
_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
_active: dict[str, asyncio.Task] = {}


class PlaygroundRoute(APIRoute):
    """Check the browser request before parsing JSON, including chunked requests."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request: Request):
            # Case data and operator events must be private before sharing a visitor surface.
            if not request.app.state.settings.dashboard_token:
                raise HTTPException(503, "The host must secure the dashboard before enabling public sessions")
            if request.method == "POST":
                headers = request.headers
                origin = headers.get("origin")
                if (headers.get("x-playground") != "1" or headers.get("sec-fetch-site") == "cross-site"
                        or origin and origin != f"{request.url.scheme}://{request.url.netloc}"):
                    raise HTTPException(403, "Same-origin JSON request required")
                if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                    raise HTTPException(415, "JSON required")
                receive, size = request.receive, 0

                async def limited():
                    nonlocal size
                    part = await receive()
                    size += len(part.get("body", b""))
                    if size > MAX_BODY:
                        raise HTTPException(413, "Request too large")
                    return part

                request = Request(request.scope, limited)
            try:
                response = await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "Invalid playground request") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return guarded


router = APIRouter(prefix=BASE, route_class=PlaygroundRoute)


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Command(Empty):
    client_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class Start(Command):
    mode: Literal["guided", "interactive"]
    scenario: str | None = Field(None, max_length=40)

    @model_validator(mode="after")
    def valid_scenario(self):
        if ((self.mode == "guided" and self.scenario not in SCENARIOS)
                or (self.mode == "interactive" and self.scenario is not None)):
            raise ValueError("Choose a scenario for guided mode only")
        return self


class Import(transcript.Transcript, Command):
    pass


class VisitorReview(Command):
    item_id: int = Field(gt=0)
    decision: Literal["confirmed", "rejected", "corrected", "cleared"]
    expected_revision: int = Field(ge=0)
    replacement_id: int | None = Field(default=None, gt=0)


async def _review(cid: str, body: VisitorReview):
    from app.web.api import EvidenceReviewIn, case_detail, review_evidence_item
    records = (await case_detail(cid))["evidence_records"]
    by_id = {item: r for r in records for item in r["intel_ids"]}
    if body.item_id not in by_id or (body.replacement_id is not None and body.replacement_id not in by_id):
        raise HTTPException(404, "Observation unavailable")
    item = by_id[body.item_id]
    replacement = by_id.get(body.replacement_id)
    if replacement and replacement["kind"] != item["kind"]:
        raise HTTPException(422, "Choose a matching field")
    await review_evidence_item(cid, EvidenceReviewIn(
        kind=item["kind"], value=item["value"], decision=body.decision, expected_revision=body.expected_revision,
        corrected_value=replacement["value"] if replacement else None, reviewer="Playground visitor"))


class Message(Command):
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS, pattern=r"\S")


class Next(Command):
    step: int = Field(strict=True, ge=0)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _key(request: Request) -> str:
    return _hash(request.cookies.get(COOKIE, ""))


def _limits() -> dict:
    settings = get_runtime().settings
    return {"cases": settings.playground_max_cases, "attempts": settings.playground_max_attempts,
            "messages": min(settings.playground_max_messages, settings.max_turns)}


def _expired() -> HTTPException:
    return HTTPException(401, "Session expired")


async def _session(key: str) -> dict:
    row = await get_runtime().store._one("SELECT * FROM playground_sessions WHERE digest=?", (key,))
    if not row or row["expires"] <= time.time():
        raise _expired()
    return row


_CASES = """
SELECT c.id,c.status,c.created_at,c.fraud_assessment,c.victim_report,p.mode,p.scenario,p.step,
       (SELECT COUNT(*) FROM messages WHERE case_id=c.id AND role='scammer') AS turns
FROM playground_cases p JOIN cases c ON c.id=p.case_id
WHERE p.digest=? AND c.channel='playground' AND c.synthetic=1
"""


async def _owned(key: str, case_id: str) -> dict:
    row = await get_runtime().store._one(_CASES + " AND c.id=?", (key, case_id))
    if not row:
        raise HTTPException(404, "Investigation not found")
    return row


async def _history(key: str) -> dict:
    rt = get_runtime()
    cases = await rt.store._all(_CASES + " ORDER BY c.updated_at DESC, c.rowid DESC", (key,))
    session = await _session(key)
    limits = _limits()
    return {"cases": [summary(c) for c in cases], "limits": limits, "provider": provider(),
            "expires_at": datetime.fromtimestamp(session["expires"], timezone.utc).isoformat(),
            "remaining_attempts": max(0, limits["attempts"] - session["attempts"]),
            "scenarios": [{"id": sid, "title": s.title, "description": s.description, "steps": len(s.turns)}
                          for sid, s in SCENARIOS.items()]}


async def _revoke(key: str) -> None:
    store = get_runtime().store
    await store._write("UPDATE playground_sessions SET expires=0 WHERE digest=?", (key,))
    if task := _active.get(key):
        task.cancel()
    async with _locks.setdefault(key, asyncio.Lock()):
        await privacy.delete_playground_session(store, key)


async def expire_sessions() -> None:
    rows = await get_runtime().store._all("SELECT digest FROM playground_sessions WHERE expires<=?",
                                           (int(time.time()),))
    for row in rows:
        await _revoke(row["digest"])


async def _create(request: Request, response: Response) -> dict:
    rt = get_runtime()
    token = secrets.token_urlsafe(32)
    key = _hash(token)
    ttl = rt.settings.playground_session_seconds
    async with rt.store.snapshot():
        active = await rt.store._one("SELECT COUNT(*) AS n FROM playground_sessions WHERE expires>?",
                                     (int(time.time()),))
        if active["n"] >= rt.settings.playground_max_sessions:
            raise HTTPException(429, "The demo is busy. Please try again later.")
        await rt.store.db.execute("INSERT INTO playground_sessions(digest,expires) VALUES(?,?)",
                                 (key, int(time.time()) + ttl))
        await rt.store.db.commit()
    response.set_cookie(COOKIE, token, path=BASE, max_age=ttl, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https" or rt.settings.is_live)
    return await _history(key)


@router.get("/session")
async def current(request: Request):
    return await _history(_key(request))


@router.post("/session")
async def start(request: Request, response: Response, body: Empty):
    try:
        return await current(request)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
    return await _create(request, response)


@router.post("/reset")
async def reset(request: Request, response: Response, body: Empty):
    await _session(_key(request))
    await orch.state.run_shielded(_revoke(_key(request)))
    return await _create(request, response)


@router.get("/cases/{case_id}")
async def get_case(request: Request, case_id: str):
    key = _key(request)
    await _session(key)
    result = await case_snapshot(await _owned(key, case_id))
    await _session(key)
    return result


@router.post("/preview")
async def preview(request: Request, body: transcript.Transcript):
    await _session(_key(request))
    lines, _ = transcript._prepare(body, mask=masked)
    return {"messages": [{**m.model_dump(exclude_none=True), "text": line["text"]}
                         for m, line in zip(body.messages, lines)]}


def _conflict() -> HTTPException:
    return HTTPException(409, "Investigation changed")


async def _reserve(key: str, action: str, body: Command, case_id: str | None) -> dict:
    store = get_runtime().store
    session = await _session(key)
    # Store only a fingerprint of the command, never a second copy of submitted text.
    client_id = _hash(body.client_id)
    fingerprint = _hash(json.dumps([key, case_id, action, body.model_dump()], sort_keys=True))
    prior = await store._one("SELECT * FROM playground_requests WHERE digest=? AND client_id=?", (key, client_id))
    if prior:
        if prior["fingerprint"] != fingerprint:
            raise _conflict()
        return prior
    limits = _limits()
    mode, scenario, turns = "", "", 0
    if case_id:
        row = await _owned(key, case_id)
        turns = row["turns"]
        if action in ("messages", "next"):
            if row["status"] == "closed" or row["mode"] == "imported":
                raise _conflict()
            if action == "next" and (row["mode"] != "guided" or row["step"] != body.step
                                      or body.step >= len(SCENARIOS[row["scenario"]].turns)):
                raise _conflict()
            if turns >= limits["messages"]:
                raise HTTPException(429, "Message limit reached")
        elif action == "report" and row["status"] != "closed":
            raise _conflict()
        elif action == "finish":
            if row["status"] == "closed":
                return {"case_id": case_id, "complete": True}
            if row["mode"] == "imported":
                raise _conflict()
    else:
        count = await store._one("SELECT COUNT(*) AS n FROM playground_cases WHERE digest=?", (key,))
        if count["n"] >= limits["cases"]:
            raise HTTPException(429, "Case limit reached")
        mode, scenario = (body.mode, body.scenario or "") if isinstance(body, Start) else ("imported", "")
    charge = action in ("review", "messages", "next", "import", "report")
    if charge and session["attempts"] >= limits["attempts"]:
        raise HTTPException(429, "Processing limit reached")
    case_id = await store.reserve_playground_request(key, client_id, fingerprint, case_id, mode, scenario, turns, charge)
    return {"case_id": case_id, "client_id": client_id, "complete": False, "before_turns": turns}


async def _turn(key: str, row: dict, body: Message | Next, before: int) -> None:
    store = get_runtime().store
    cid = row["id"]
    guided = isinstance(body, Next)
    if guided:
        scenario = SCENARIOS[row["scenario"]]
        text = scenario.turns[body.step]
    else:
        text = masked(body.text)
    # A disconnect can leave a durable sender turn before the command's completion marker.
    if row["turns"] == before:
        if row["status"] == "closed":
            raise _conflict()
        reply = await orch.handle_message(cid, "playground", text)
        await _session(key)
        if await store.count_messages(cid, "scammer") <= before:
            raise HTTPException(503, "Message did not commit")
        if reply.message_id:
            outcome = "failed" if orch.reply_superseded(reply) else "returned"
            await orch.record_delivery(cid, "playground", reply.message_id, outcome)
    if guided:
        await store._write("UPDATE playground_cases SET step=? WHERE case_id=? AND step=?",
                           (body.step + 1, cid, body.step))
        if body.step + 1 == len(scenario.turns):
            await orch.finish_investigation(cid, guided=True)
    elif row["mode"] == "guided":
        await store._write("UPDATE playground_cases SET mode='interactive' WHERE case_id=?", (cid,))


async def _run(key: str, action: str, body: Command, case_id: str | None) -> dict:
    async with _locks.setdefault(key, asyncio.Lock()):
        saved = await _reserve(key, action, body, case_id)
        cid = saved["case_id"]
        row = await _owned(key, cid)
        if not saved["complete"]:
            await _session(key)
            _active[key] = asyncio.current_task()
            try:
                if action == "import":
                    await transcript._import(*transcript._prepare(body, mask=masked), case_id=cid)
                elif action in ("next", "messages"):
                    await _turn(key, row, body, saved["before_turns"])
                elif action == "review":
                    await _review(cid, body)
                elif action == "finish":
                    await orch.finish_investigation(cid)
                elif action == "report" and cid not in reports._running:
                    await reports.write_case_report(cid)
                await get_runtime().store._write(
                    "UPDATE playground_requests SET complete=1 WHERE digest=? AND client_id=?",
                    (key, saved["client_id"]))
            except asyncio.CancelledError:
                await _session(key)  # reset cancels the provider call and invalidates the old request
                raise
            finally:
                _active.pop(key, None)
            row = await _owned(key, cid)
        result = await case_snapshot(row)
        await _session(key)
        return result


async def _command(request: Request, action: str, body: Command, case_id: str | None = None):
    return await orch.state.run_shielded(_run(_key(request), action, body, case_id))


@router.post("/cases")
async def new_case(request: Request, body: Start):
    return await _command(request, "cases", body)


@router.post("/import")
async def imported(request: Request, body: Import):
    return await _command(request, "import", body)


@router.post("/cases/{case_id}/messages")
async def message(request: Request, case_id: str, body: Message):
    return await _command(request, "messages", body, case_id)


@router.post("/cases/{case_id}/next")
async def advance(request: Request, case_id: str, body: Next):
    return await _command(request, "next", body, case_id)


@router.post("/cases/{case_id}/review")
async def review(request: Request, case_id: str, body: VisitorReview):
    return await _command(request, "review", body, case_id)


@router.post("/cases/{case_id}/finish")
async def finish(request: Request, case_id: str, body: Command):
    return await _command(request, "finish", body, case_id)


@router.post("/cases/{case_id}/report")
async def report(request: Request, case_id: str, body: Command):
    return await _command(request, "report", body, case_id)


@router.get("/cases/{case_id}/export.{kind}")
async def download(request: Request, case_id: str, kind: Literal["csv", "pdf", "json"], version: int | None = None):
    key = _key(request)
    async with _locks.setdefault(key, asyncio.Lock()):
        await _session(key)
        row = await _owned(key, case_id)
        if row["status"] != "closed":
            raise _conflict()
        pack = await export.build_pack(case_id)
        state = pack["report_state"]
        if kind == "json":
            await _session(key)
            return export.report_json(case_id, public_report(state), version)
        if version is not None:
            raise HTTPException(422, "Select a report version only for JSON.")
        if state["status"] != "available":
            raise _conflict()
        # No public package directory or manifest. Tie both downloads to the same report timestamp,
        # so the PDF's CSV digest still matches a later download of this revision.
        pack.update(network=None, reviews=[], report_files=[], review_status="unreviewed",
                    generated_at=export.to_ist(state["generated_at"]))
        pack["report"] = {**public_report(state)["report"], "generated_by": pack["report"].get("generated_by")}
        pack["case"]["summary"] = pack["report"]["summary"]
        pack["transcript"] = masked(pack["transcript"])
        pack["ncrp"] = {k: masked(v) for k, v in pack["ncrp"].items()}
        for record in pack["records"]:
            record.update(review=None, values=[masked(v) for v in record["values"]],
                          source_message=masked(record["source_message"]), reason=masked(record["reason"]))
            for correction in record["history"]:
                for field in ("previous", "new"):
                    correction[field] = masked(correction[field])
        csv = export.render_csv(pack)
        transcript_sha = _hash(pack["transcript"])
        headers = {"X-Report-Version": str(pack["report"]["version"]), "X-Report-Status": "available",
                   "X-Case-Revision": state["revision"], "X-Transcript-SHA256": transcript_sha}
        if kind == "pdf":
            headers["X-CSV-SHA256"] = export.sha256_bytes(csv)
            data = await asyncio.to_thread(export.render_pdf, pack, headers["X-CSV-SHA256"], transcript_sha)
        else:
            data = csv
        media = "application/pdf" if kind == "pdf" else "text/csv; charset=utf-8"
        result = export._download(data, media, f"{case_id}.{kind}", export.sha256_bytes(data), headers)
        await _session(key)
        return result


async def event_stream(key: str):
    rt = get_runtime()
    queue = rt.bus.subscribe()
    try:
        yield "retry: 2000\n\n"
        while not queue.dropped:
            try:
                event = await asyncio.wait_for(queue.get(), KEEPALIVE_S)
            except asyncio.TimeoutError:
                event = None
            owner = await rt.store._one("SELECT expires FROM playground_sessions WHERE digest=?", (key,))
            if not owner or owner["expires"] <= time.time() or queue.dropped:
                return
            if event is None:
                yield ": keepalive\n\n"
            elif event.channel == "playground" and event.id and event.case_id:
                owned = await rt.store._one("SELECT case_id FROM playground_cases WHERE digest=? AND case_id=?",
                                            (key, event.case_id))
                if owned:
                    yield 'data: ' + json.dumps({"case_id": event.case_id}) + '\n\n'
    finally:
        rt.bus.unsubscribe(queue)


@router.get("/events")
async def events(request: Request):
    key = _key(request)
    await _session(key)
    return StreamingResponse(event_stream(key), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
