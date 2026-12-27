"""Scoped practice sessions. Never take an operator case ID from the client."""
import asyncio
import json
import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.privacy import redact_text
from app.runtime import get_runtime

router = APIRouter()


def response(body, status=200):
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "private, no-store"})


def display(value):
    # Preserve only the reserved example address from the practice script.
    return "jobs@demo" if value == "jobs@demo" else redact_text(str(value or ""), keep_last=0)


async def snapshot(store, grant):
    cid = grant.case_id
    async with store.snapshot():
        case = await store.get_case(cid)
        if not case or not case["synthetic"] or case["channel"] != ("call" if grant.channel == "browser" else grant.channel):
            return None
        messages = [m for m in await store.list_messages(cid) if m["role"] in ("scammer", "persona")]
        items = await store.list_intel(cid)
        end = await store._one(
            "SELECT created_at FROM case_transitions WHERE case_id=? AND to_value='closed' ORDER BY id DESC LIMIT 1",
            (cid,)) if case["status"] == "closed" else None
        report = await store._one(
            "SELECT json_extract(data,'$.report.summary') AS summary FROM events "
            "WHERE case_id=? AND type='case.summary' AND json_type(data,'$.report.summary')='text' "
            "ORDER BY id DESC LIMIT 1", (cid,))
    sources = {m["id"]: i for i, m in enumerate(messages, 1) if m["role"] == "scammer"}
    return {
        "started": case["created_at"], "ended": end["created_at"] if end else None, "updated": case["updated_at"],
        "closed": case["status"] == "closed", "mode": case["conversation_mode"],
        "assessment": case["fraud_assessment"], "pattern": display(case["scam_type"]),
        "summary": display((report or {}).get("summary") or case["summary"]),
        "messages": [{"sender": m["role"] == "scammer", "text": display(m["text"]),
                      "time": m["ts"], "failed": m["delivery"] == "failed"} for m in messages],
        "items": [{"kind": display(i["kind"]), "value": display(i["value"]),
                   "turn": sources[i["message_id"]], "time": i["first_seen"]}
                  for i in items if i["grounded"] and i["message_id"] in sources],
    }


async def browser_action(rt, request, action, grant):
    from app import orchestrator

    if action not in ("start", "turn", "end") or request.headers.get("content-type") != "application/json":
        return response({}, 400)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 2048:
            return response({}, 413)
        body.extend(chunk)
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        return response({}, 400)
    if not isinstance(payload, dict):
        return response({}, 400)
    viewers = rt.viewers
    identity = "web:" + (request.client.host if request.client else "local")
    if action == "start":
        if (not rt.settings.consent_required or not rt.settings.consent_notice_version
                or set(payload) != {"consent"} or payload["consent"] is not True):
            return response({}, 403)
        if not viewers.allow(identity, start=True):
            return response({}, 429)
        cid = await orchestrator.start_browser()
        # Close abandoned calls even if the participant closes the tab.
        async def expire():
            case = await rt.store.get_case(cid)
            if case and case["status"] != "closed":
                await orchestrator.end_call(cid, reason="practice_timeout")
        asyncio.get_running_loop().call_later(600, lambda: orchestrator.state.spawn(expire()))
        return response({"token": viewers.browser(cid)})
    if not grant or grant.channel != "browser":
        return response({}, 403)
    cid = grant.case_id
    if action == "end":
        if payload:
            return response({}, 400)
        case = await rt.store.get_case(cid)
        if not case or not case["synthetic"] or case["channel"] != "call" or not case["external_id"].startswith("browser:"):
            return response({}, 403)
        viewers.withdrawn.add(cid)
        await orchestrator.end_call(cid, reason="sender_stop")
        return response({"closed": True})
    if cid in viewers.withdrawn:
        return response({"closed": True})
    if cid in viewers.busy:
        return response({}, 409)
    viewers.busy.add(cid)
    try:
        case = await rt.store.get_case(cid)
        if not case or not case["synthetic"] or case["channel"] != "call" or not case["external_id"].startswith("browser:"):
            return response({}, 403)
        if case["status"] == "closed":
            return response({"closed": True})
        text = payload.get("text")
        if (set(payload) != {"text", "turn"} or not isinstance(text, str) or not text.strip()
                or len(text) > 400 or type(payload["turn"]) is not int):
            return response({}, 400)
        count = await rt.store.count_messages(cid, "scammer")
        if count >= 8 or payload["turn"] != count + 1:
            return response({}, 409)
        if cid in viewers.withdrawn:
            return response({"closed": True})
        if not viewers.allow(identity):
            return response({}, 429)
        reply = await orchestrator.handle_message(cid, "call", text.strip())

        def suppressed():
            return (cid in viewers.withdrawn or orchestrator.reply_superseded(reply) or
                    reply.mode == "bait" and orchestrator.current_mode(cid) != "persona")

        unsafe = bool(re.search(r"[{}]|\b(?:c_[a-f0-9]{12}|traceback|[a-z]+_[a-z_]+|HTTP [45]\d\d)\b",
                                reply.text, re.I))
        if reply.message_id is not None:
            await orchestrator.record_delivery(cid, "call", reply.message_id,
                                               "failed" if unsafe or suppressed() else "returned")
        if cid in viewers.withdrawn:
            return response({"closed": True})
        spoken = "" if unsafe or suppressed() else display(reply.text)
        closed = reply.closed or reply.coalesced or not spoken or count >= 7
        if closed:
            await orchestrator.end_call(cid, failed=unsafe)
        return response({"speech": spoken, "closed": closed})
    finally:
        viewers.busy.discard(cid)


@router.post("/practice/view", include_in_schema=False)
async def view(request: Request):
    rt = get_runtime()
    channel = request.headers.get("x-practice-channel")
    if not rt.settings.is_live or channel not in ("call", "telegram", "browser"):
        return response({}, 403)
    viewers = rt.viewers
    code = request.headers.get("x-practice-code")
    if code and channel != "browser":
        try:
            token = viewers.exchange(channel, code)
        except OverflowError:
            return response({}, 429)
        return response({"token": token}) if token else response({}, 403)
    viewers.prune()
    token = request.headers.get("x-practice-view", "")
    grant = viewers.sessions.get(token)
    action = request.headers.get("x-practice-action")
    if action and channel == "browser":
        return await browser_action(rt, request, action, grant)
    if not grant or grant.channel != channel:
        return response({}, 403)
    if request.headers.get("x-practice-close") == "1":
        viewers.sessions.pop(token, None)
        return response({})
    data = await snapshot(rt.store, grant)
    if data and request.headers.get("x-practice-export") == "pdf":
        if not data["closed"]:
            return response({}, 409)
        from fastapi.concurrency import run_in_threadpool
        from fastapi.responses import Response
        content = await run_in_threadpool(practice_pdf, channel, data)
        return Response(content, media_type="application/pdf", headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f'attachment; filename="practice-{channel}.pdf"',
        })
    return response(data) if data else response({}, 403)


def practice_pdf(channel, data):
    """Use the same masked projection as the viewer, never the operator pack."""
    from fpdf import FPDF
    from app.web.export import _find_font, pdf_cleaner

    pdf = FPDF()
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(True, 16)
    font = _find_font()
    clean, shaping = pdf_cleaner(font)
    if font:
        pdf.add_font("Practice", "", font)
        if shaping:
            pdf.set_text_shaping(True)
    pdf.add_page()

    def line(value, title=False):
        pdf.set_font("Practice" if font else "helvetica", size=14 if title else 10)
        pdf.set_text_color(*((31, 82, 186) if title else (23, 39, 66)))
        pdf.multi_cell(0, 8 if title else 6, clean(str(value).replace("₹", "INR ")),
                       new_x="LMARGIN", new_y="NEXT")

    line("ScamBait AI / Practice report", True)
    line("Browser voice" if channel == "browser" else "Twilio call" if channel == "call" else "Telegram messages")
    line("Start: " + data["started"])
    line("End: " + (data["ended"] or "Not recorded"))
    line(f"Assessment: {data['assessment']} / {data['pattern']}")
    if data["summary"]:
        line(data["summary"])
    line("Evidence", True)
    if not data["items"]:
        line("No source-linked findings.")
    for item in data["items"]:
        line(f"{item['time']} / Turn {item['turn']} / {item['kind']}: {item['value']}")
    line("Transcript", True)
    for i, m in enumerate(data["messages"], 1):
        who = "Participant" if m["sender"] else "ScamBait AI"
        status = " (delivery failed)" if m["failed"] else ""
        line(f"{i}. {m['time']} / {who}{status}")
        line(m["text"])
    return bytes(pdf.output())
