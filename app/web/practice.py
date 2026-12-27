"""Read-only snapshot. Never take an operator case ID from the client."""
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
        if not case or not case["synthetic"] or case["channel"] != grant.channel:
            return None
        messages = [m for m in await store.list_messages(cid) if m["role"] in ("scammer", "persona")]
        items = await store.list_intel(cid)
        report = await store._one(
            "SELECT json_extract(data,'$.report.summary') AS summary FROM events "
            "WHERE case_id=? AND type='case.summary' AND json_type(data,'$.report.summary')='text' "
            "ORDER BY id DESC LIMIT 1", (cid,))
    sources = {m["id"]: i for i, m in enumerate(messages, 1) if m["role"] == "scammer"}
    return {
        "started": case["created_at"], "updated": case["updated_at"],
        "closed": case["status"] == "closed", "mode": case["conversation_mode"],
        "assessment": case["fraud_assessment"], "pattern": display(case["scam_type"]),
        "summary": display((report or {}).get("summary") or case["summary"]),
        "messages": [{"sender": m["role"] == "scammer", "text": display(m["text"]),
                      "time": m["ts"], "failed": m["delivery"] == "failed"} for m in messages],
        "items": [{"kind": display(i["kind"]), "value": display(i["value"]),
                   "turn": sources[i["message_id"]], "time": i["first_seen"]}
                  for i in items if i["grounded"] and i["message_id"] in sources],
    }


@router.post("/practice/view", include_in_schema=False)
async def view(request: Request):
    rt = get_runtime()
    channel = request.headers.get("x-practice-channel")
    if not rt.settings.is_live or channel not in ("call", "telegram"):
        return response({}, 403)
    viewers = rt.viewers
    code = request.headers.get("x-practice-code")
    if code:
        try:
            token = viewers.exchange(channel, code)
        except OverflowError:
            return response({}, 429)
        return response({"token": token}) if token else response({}, 403)
    viewers.prune()
    token = request.headers.get("x-practice-view", "")
    grant = viewers.sessions.get(token)
    if not grant or grant.channel != channel:
        return response({}, 403)
    if request.headers.get("x-practice-close") == "1":
        viewers.sessions.pop(token, None)
        return response({})
    data = await snapshot(rt.store, grant)
    return response(data) if data else response({}, 403)
