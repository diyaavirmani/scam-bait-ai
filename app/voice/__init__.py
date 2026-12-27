"""Voice track (Track D): Twilio webhooks and the Media Streams to GPT-Live bridge.

Routes (full paths, include with app.include_router(app.voice.router)):
- GET  /voice/incoming       plain readiness text
- POST /voice/incoming       signed Twilio Voice webhook, selects stream or speech input
- POST /voice/gather         signed final speech result (turn-based calls only)
- POST /voice/status         signed call status callback (set on the number in the Twilio console)
- POST /voice/stream-status  signed <Stream statusCallback>
- WS   /voice/stream         Media Streams bridge (app/voice/bridge.py)
"""
from __future__ import annotations

import asyncio
import logging
import weakref
from urllib.parse import urlencode, urlsplit
from xml.sax.saxutils import quoteattr

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from twilio.request_validator import RequestValidator

from app import orchestrator
from app.privacy import redact_text
from app.runtime import get_runtime
from app.voice import gather, state
from app.voice.bridge import ACTIVE, router as _bridge_router

log = logging.getLogger("scambait.voice")

router = APIRouter()
router.include_router(_bridge_router)

READY_TEXT = "SCAM-BAIT voice webhook ready. Configure Twilio to POST to this URL."


async def _validated_form(request: Request, path: str) -> dict[str, str]:
    """403 unless X-Twilio-Signature matches PUBLIC_BASE_URL + path (never the Host header, V-09)."""
    settings = get_runtime().settings
    if not settings.voice_enabled or settings.app_mode == "synthetic_demo":
        raise HTTPException(status_code=403, detail="voice unavailable")
    if not settings.twilio_auth_token or not settings.public_base_url:
        log.warning("voice webhook rejected: TWILIO_AUTH_TOKEN or PUBLIC_BASE_URL is not set")
        raise HTTPException(status_code=403, detail="forbidden")
    form = await request.form()
    if any(not isinstance(v, str) for _, v in form.multi_items()):
        raise HTTPException(status_code=400, detail="invalid voice form")
    url = settings.public_base_url + path
    if request.url.query:
        url += "?" + request.url.query
    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature or not RequestValidator(settings.twilio_auth_token).validate(url, form, signature):
        log.warning("voice webhook rejected: bad X-Twilio-Signature on %s", path)
        raise HTTPException(status_code=403, detail="forbidden")
    if settings.voice_transport == "gather" and len(form) != len(form.multi_items()):
        raise HTTPException(status_code=400, detail="duplicate voice fields")
    if settings.twilio_account_sid and form.get("AccountSid") != settings.twilio_account_sid:
        raise HTTPException(status_code=403, detail="forbidden")
    return dict(form)


def stream_twiml(public_base_url: str, token: str, case_id: str) -> str:
    parts = urlsplit(public_base_url)
    ws_url = f"wss://{parts.netloc}{parts.path.rstrip('/')}/voice/stream"
    status_cb = f"{public_base_url}/voice/stream-status"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response><Connect>"
        f'<Stream url={quoteattr(ws_url)} statusCallback={quoteattr(status_cb)} statusCallbackMethod="POST">'
        f'<Parameter name="token" value={quoteattr(token)}/>'
        f'<Parameter name="case_id" value={quoteattr(case_id)}/>'
        "</Stream></Connect></Response>"
    )


@router.get("/voice/incoming")
async def voice_ready() -> PlainTextResponse:
    return PlainTextResponse(READY_TEXT)


# Twilio can retry a webhook before the first request finishes creating its case.
# Serialize only callbacks for the same CallSid on this service's single worker.
_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def _twiml(content: str) -> Response:
    return Response(content=f"<Response>{content}</Response>", media_type="application/xml",
                    headers={"Cache-Control": "no-store"})


@router.post("/voice/incoming")
async def voice_incoming(request: Request) -> Response:
    form = await _validated_form(request, "/voice/incoming")
    call_sid = form.get("CallSid", "").strip()
    if not call_sid:
        raise HTTPException(status_code=400, detail="CallSid missing")
    rt = get_runtime()
    settings = rt.settings
    if settings.twilio_phone_number and form.get("To") != settings.twilio_phone_number:
        raise HTTPException(status_code=403, detail="forbidden")
    if form.get("CallStatus") in state.TERMINAL_CALL_STATUSES:
        async with _locks.setdefault(call_sid, asyncio.Lock()):
            await _apply_callback(call_sid, "/voice/status", form)
        return _twiml("<Hangup/>")
    notice = {}
    turns = settings.voice_transport == "gather"
    if turns and not all(settings.gather_checks().values()):
        return _twiml(gather.HANGUP)
    digit = form.get("Digits")
    practice = turns and digit in ("2", "4") and gather.practice_allowed(settings, form)
    if settings.consent_required:
        version = settings.consent_notice_version
        if not version:
            return _twiml("<Hangup/>")
        if "consent" not in request.query_params:
            if not state.get_call(call_sid) and state.ended_case(call_sid) is None:
                rt.channels.call(call_sid, "inbound")
            if turns:
                return _twiml(gather.disclosure(settings, form))
            action = settings.public_base_url + "/voice/incoming?" + urlencode({"consent": version})
            return _twiml(
                f'<Gather input="dtmf" numDigits="1" action={quoteattr(action)} method="POST">'
                '<Say>This is an automated AI assistant. We use AI to check for fraud and save a transcript. '
                'This service does not store call audio. Press one to agree or hang up.</Say></Gather><Hangup/>')
        accepted = digit == "1" or (turns and digit == "3") or practice
        if request.query_params["consent"] != version or not accepted:
            if turns and request.query_params["consent"] == version:
                async with _locks.setdefault(call_sid, asyncio.Lock()):
                    if not state.get_call(call_sid):
                        state.remember_ended(call_sid)
            return _twiml("<Hangup/>")
        rt.channels.call(call_sid, "consent")
        notice = {"consent": "granted", "consent_notice_version": version}

    async with _locks.setdefault(call_sid, asyncio.Lock()):
        # A CallSid denotes one physical call, including after a restart. Unlike
        # chat IDs it must never start another investigation after closure.
        if state.ended_case(call_sid) is not None:
            return _twiml("<Hangup/>")
        previous = await rt.store.latest_case("call", f"call:{call_sid}")
        if turns:
            language = "hi-IN" if digit in ("3", "4") else "en-IN"
            if previous:
                entry = state.get_call(call_sid)
                if (previous["status"] != "closed" and entry and not entry.ended and entry.gather
                        and not entry.gather.stopped and entry.gather.hops_used == 1 and not entry.gather.pending
                        and (entry.gather.language, entry.gather.practice) == (language, practice)):
                    return _twiml(gather.greeting(entry.gather))
                return _twiml(gather.HANGUP)
            case = await rt.store.new_case("call", f"call:{call_sid}", synthetic=practice)
            entry = state.register_call(call_sid, case["id"], state.mask_number(form.get("From")))
            entry.gather = gather.Session(practice, language)
            if practice and settings.publish_voice and settings.consent_required:
                entry.gather.viewer_code = rt.viewers.issue("call", entry.case_id)
            entry.gather.start_expiry(entry)
            notice.update(voice_transport="gather", practice=practice, language=language,
                          hops_used=1, hops_remaining=gather.MAX_HOPS - 1)
            await state.emit_status(call_sid, "ringing", extra=notice)
            await orchestrator.start_gather(entry.case_id, practice=practice, limit=gather.MAX_TURNS)
            await state.emit_status(call_sid, "live")
            return _twiml(gather.greeting(entry.gather))
        if previous and (previous["status"] == "closed" or previous.get("synthetic")):
            return _twiml("<Hangup/>")
        case = previous or await rt.store.get_or_create_case("call", f"call:{call_sid}")
        entry = state.register_call(call_sid, case["id"], state.mask_number(form.get("From")))
        if entry.ended or entry.bridge_active or entry.gather:
            return _twiml("<Hangup/>")
        if not previous:
            await state.emit_status(call_sid, "ringing", extra={**notice, "voice_transport": "stream"})
        token = state.issue_token(call_sid)
        return Response(content=stream_twiml(settings.public_base_url, token, case["id"]),
                        media_type="application/xml")


@router.post("/voice/gather")
async def voice_gather(request: Request) -> Response:
    form = await _validated_form(request, "/voice/gather")
    settings = get_runtime().settings
    if settings.voice_transport != "gather" or form.get("To") != settings.twilio_phone_number:
        raise HTTPException(status_code=403, detail="forbidden")
    sid = form.get("CallSid", "").strip()
    entry = state.get_call(sid)
    if not entry or not entry.gather or entry.ended:
        return _twiml(gather.HANGUP)
    if entry.gather.practice and not gather.practice_allowed(settings, form):
        raise HTTPException(status_code=403, detail="forbidden")
    if form.get("CallStatus") in state.TERMINAL_CALL_STATUSES:
        async with _locks.setdefault(sid, asyncio.Lock()):
            await _apply_callback(sid, "/voice/status", form)
        return _twiml(gather.HANGUP)
    if len(request.query_params.getlist("turn")) != 1:
        return _twiml(gather.HANGUP)
    return _twiml(await gather.turn(entry, request.query_params["turn"], form.get("SpeechResult", ""),
                                    form.get("Confidence"), request.headers["X-Twilio-Signature"]))


async def _status_callback(request: Request, path: str) -> Response:
    form = await _validated_form(request, path)
    settings = get_runtime().settings
    if settings.voice_transport == "gather" and form.get("To") and form["To"] != settings.twilio_phone_number:
        raise HTTPException(status_code=403, detail="forbidden")
    call_sid = form.get("CallSid", "").strip()
    if call_sid:
        async with _locks.setdefault(call_sid, asyncio.Lock()):
            await _apply_callback(call_sid, path, form)
            if path == "/voice/status" and form.get("CallStatus") in state.TERMINAL_CALL_STATUSES:
                get_runtime().channels.call(call_sid, "completed" if form["CallStatus"] == "completed" else "failed")
    return Response(status_code=204)


async def _apply_callback(call_sid: str, path: str, form: dict[str, str]) -> None:
    entry = state.get_call(call_sid)
    case_id = state.ended_case(call_sid)
    if entry is None:
        # A never-bridged call can be swept before its terminal callback.
        # The persisted case decides whether there is work left to close.
        case = await get_runtime().store.latest_case("call", f"call:{call_sid}")
        if case and not case.get("synthetic"):
            case_id = case["id"]
            if case["status"] != "closed":
                entry = state.register_call(call_sid, case_id, state.mask_number(form.get("From")))
        elif not case_id:
            # A signed terminal callback can win the race with the initial incoming webhook.
            # Remember it in the bounded call cache without storing a pre-consent case.
            if (form.get("CallStatus") in state.TERMINAL_CALL_STATUSES
                    or form.get("StreamEvent") in {"stream-stopped", "stream-error"}):
                state.remember_ended(call_sid)
            return

    ended = not entry or entry.ended
    if path == "/voice/stream-status":
        if entry and entry.gather:
            return
        stream_sid = form.get("StreamSid")
        status = form.get("StreamEvent")
        if ended or status not in ("stream-started", "stream-stopped", "stream-error"):
            return
        if stream_sid:
            if entry.stream_sid and entry.stream_sid != stream_sid:
                return
            entry.stream_sid = stream_sid
        terminal = status != "stream-started"
        if not terminal and entry.bridge_active:
            return  # delayed connecting event must not replace live
        failed = status == "stream-error"
        if failed:
            state.mark_failed(call_sid)
        await state.emit_status(call_sid, "error" if failed else status,
                                detail=redact_text(form.get("StreamError") or "")[:160] or None,
                                transport="failed" if failed else None)
    else:
        status = form.get("CallStatus", "")
        terminal = status in state.TERMINAL_CALL_STATUSES
        if terminal and entry and entry.gather:
            entry.gather.stop()
        if not terminal and (ended or entry.bridge_active or entry.gather or status not in ("ringing", "in-progress", "queued", "initiated")):
            return
        if status in ("failed", "busy", "no-answer"):
            state.mark_failed(call_sid)
        extra = {}
        raw = form.get("CallDuration", "")
        if terminal and raw.isascii() and raw.isdigit() and len(raw) <= 9:
            extra["duration_seconds"] = int(raw)
            if entry:
                entry.duration_seconds = int(raw)
        await state.emit_status(call_sid, status, case_id=case_id, extra=extra,
                                from_masked=None if entry else state.mask_number(form.get("From")))
    if terminal and not ended:
        bridge = ACTIVE.get(call_sid)
        if bridge:
            # Wake the existing reader if Twilio's stop frame never made it.
            # Its cleanup drains the transcript before finalising the case.
            bridge.provider_disconnected(status)
        elif not entry.bridge_active:
            await state.finish_call(call_sid)


@router.post("/voice/status")
async def voice_status(request: Request) -> Response:
    return await _status_callback(request, "/voice/status")


@router.post("/voice/stream-status")
async def voice_stream_status(request: Request) -> Response:
    return await _status_callback(request, "/voice/stream-status")


__all__ = ["router", "stream_twiml"]
