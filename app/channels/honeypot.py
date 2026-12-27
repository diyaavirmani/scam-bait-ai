"""POST /api/v1/honeypot: the kept contract of the old app (HoneypotRequest -> JudgeResponse). Track B, commit 12.

- x-api-key is compared in constant time with API_KEY when API_KEY is set; only non-live demos may omit it.
- sessionId must match SESSION_ID_RE (400 otherwise); it is only used as a lookup key, never in a path (P-01).
- message.sender must be exactly "scammer" (server-assigned roles, PI-02). conversationHistory is accepted
  for compatibility and ignored: the server owns the history.
- Errors are not hidden: a fallback reply has meta.degraded=true and status "degraded", and an exception
  in the orchestrator gives HTTP 500 with a JSON error (A-04).
- Coalesced replies: a Telegram burst can be answered by one reply, but an API client cannot wait for it,
  so a coalesced reply (empty text) is returned as is. API clients send one message at a time and wait
  for the answer, so in practice this does not happen.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import weakref
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse

import app.orchestrator as orchestrator
from app.channels.decision import case_decision
from app.models import SESSION_ID_RE, DecisionInfo, HoneypotRequest, JudgeResponse, Reply, ResponseMeta
from app.orchestrator.completion import termination
from app.runtime import get_runtime

log = logging.getLogger("scambait.api")
router = APIRouter()

NOTES = {"scam": "Detection: SCAM", "not_scam": "Detection: LEGITIMATE", "unknown": "Detection: UNKNOWN"}
_session_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def require_api_key(x_api_key: Optional[str] = Header(default=None, alias="x-api-key")) -> None:
    try:
        settings = get_runtime().settings
        expected = settings.api_key
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Service starting")
    if not (expected or "").strip():
        if settings.app_mode == "live":
            raise HTTPException(status_code=503, detail="API unavailable")
        return
    if not x_api_key or not hmac.compare_digest(x_api_key.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid API key")


def persona_label(reply: Reply) -> str:
    """The persona the reply was actually written in: bait mode is the confused customer, neutral mode (not
    confirmed, or unknown) the polite responder. Without a mode (coalesced or failed turns) the verdict decides."""
    if reply.mode == "bait":
        return "confused_customer"
    if reply.mode == "neutral":
        return "polite_responder"
    if reply.mode == "guidance":
        return "safety_guidance"  # the sender reported a loss: official reporting guidance, no persona
    return "confused_customer" if reply.verdict == "scam" else "polite_responder"


def build_response(reply: Reply, decision: Optional[DecisionInfo] = None) -> JudgeResponse:
    closed = reply.closed
    scam_type = (reply.scam_type or "unknown").strip()
    return JudgeResponse(
        status="degraded" if reply.degraded else "success",
        reply=reply.text,
        meta=ResponseMeta(
            agentState="completed" if closed else "engaging",
            sessionStatus="closed" if closed else "active",
            persona=persona_label(reply),
            turn=reply.turn,
            confidence=decision.confidence if closed and decision else None,
            decision=decision,
            scamType=scam_type.upper() if scam_type and scam_type.lower() != "unknown" else "UNKNOWN",
            agentNotes=NOTES.get(reply.verdict, "Detection: UNKNOWN"),
            degraded=reply.degraded,
        ),
    )


async def _receive(store, session: str, text: str) -> Reply:
    external_id = f"api:{session}"
    reason = termination(text)
    # Assign the case atomically. Release before model work so a later stop can interrupt a pending reply.
    async with _session_locks.setdefault(session, asyncio.Lock()):
        if reason:
            last = await store.latest_case("api", external_id)
            if last and last["status"] == "closed" and last["completion_reason"] == reason:
                cid = last["id"]
                return Reply(case_id=cid, closed=True, text="", turn=await store.count_messages(cid, "scammer"),
                             verdict=last["verdict"], scam_type=last["scam_type"])
        case = await store.get_or_create_case("api", external_id)
        if reason:  # another terminal request must observe the committed closure
            return await orchestrator.handle_message(case["id"], "api", text)
    return await orchestrator.handle_message(case["id"], "api", text)


@router.post("/api/v1/honeypot", response_model=JudgeResponse, dependencies=[Depends(require_api_key)])
async def honeypot(body: HoneypotRequest):
    if not SESSION_ID_RE.match(body.sessionId):
        raise HTTPException(status_code=400, detail="Invalid sessionId (allowed: A-Z a-z 0-9 _ -, 1 to 64 chars)")
    if body.message.sender != "scammer":
        raise HTTPException(status_code=400, detail="message.sender must be 'scammer'")
    try:
        store = get_runtime().store
        reply = await _receive(store, body.sessionId, body.message.text)
        decision = await case_decision(store, await store.get_case(reply.case_id))
    except Exception:
        log.exception("honeypot turn failed")
        return JSONResponse({"status": "error", "error": "internal error"}, status_code=500)
    if reply.degraded:
        log.error("honeypot reply degraded for case %s", reply.case_id)
    # Reading decision data or recording delivery can race with stop, review or assistance.
    # Check again after the last await before returning any generated text.
    if reply.message_id:
        try:
            if not orchestrator.reply_superseded(reply):
                await orchestrator.record_delivery(reply.case_id, "api", reply.message_id, "returned")
            if orchestrator.reply_superseded(reply):
                await orchestrator.record_delivery(reply.case_id, "api", reply.message_id, "failed")
        except Exception:
            log.exception("record_delivery failed")
    if reply.text and orchestrator.reply_superseded(reply):
        case = await store.get_case(reply.case_id)
        decision = await case_decision(store, case)
        reply = Reply(case_id=reply.case_id, text="", turn=reply.turn, closed=case["status"] == "closed",
                      coalesced=True, verdict=case["verdict"], scam_type=case["scam_type"],
                      mode="guidance" if case["victim_report"] else "wrap_up")
    return build_response(reply, decision)
