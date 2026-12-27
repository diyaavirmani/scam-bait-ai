"""Signed, text-only Twilio Messaging ingress. One durable FIFO per pseudonymous sender.

A receipt is claimed before processing. A crash after submission is ambiguous, so only
untouched queued work is replayed. No automatic resends, including on network timeout.
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from twilio.request_validator import RequestValidator

from app import orchestrator as orch
from app.channels.identity import conversation_ref
from app.config import Settings
from app.models import Reply, utc_now
from app.orchestrator.completion import termination
from app.persona.safety import chain_context, redact_secrets
from app.runtime import get_runtime

router = APIRouter(prefix="/sms")
log = logging.getLogger("scambait.sms")
_workers: dict[str, asyncio.Task] = {}
_receipts = asyncio.Lock()
_ADDRESS = re.compile(r"\+[1-9][0-9]{6,14}")
_MESSAGE = re.compile(r"(?:SM|MM)[0-9A-Fa-f]{32}")
_GSM = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
           "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")
_EXTENDED = set("\f^{}\\[~]|€")
_ORDER = {"submitted": 0, "accepted": 1, "scheduled": 1, "queued": 2, "sending": 3, "sent": 4,
          "delivered": 5, "undelivered": 5, "failed": 5, "canceled": 5}
_ACCEPTED = {"accepted", "scheduled", "queued", "sending", "sent", "delivered"}


def configured(s: Settings) -> bool:
    return bool(s.twilio_sms_enabled and s.app_mode != "synthetic_demo"
                and re.fullmatch(r"AC[\da-fA-F]{32}", s.twilio_account_sid)
                and s.twilio_auth_token and s.public_base_url.startswith("https://")
                and (re.fullmatch(r"MG[\da-fA-F]{32}", s.twilio_messaging_service_sid)
                     if s.twilio_messaging_service_sid else _ADDRESS.fullmatch(s.twilio_sms_number or s.twilio_phone_number)))


def _sender_ref(s: Settings, sender: str) -> str:
    route = s.twilio_messaging_service_sid or s.twilio_sms_number or s.twilio_phone_number
    return conversation_ref("sms", f"{route}:{sender}", s.twilio_auth_token)


def _conversation(s: Settings, sender_ref: str, receiver: str) -> str:
    """Keep consent and opt-out service-wide, but never mix texts sent to different pool numbers."""
    if not s.twilio_messaging_service_sid:
        return sender_ref  # Preserve fixed-number conversations and their existing receipt keys.
    return sender_ref + "/" + conversation_ref("sms", receiver, s.twilio_auth_token)


def _eligible(row: dict, s: Settings) -> bool:
    """Recheck the current route and preferences before claiming work, including after restart."""
    if row["action"] == "STOP":
        return True  # Local closure has no destination and never submits a reply.
    route, _, thread = row["ref"].partition("/")
    if row["action"] == "text" and bool(thread) != bool(s.twilio_messaging_service_sid):
        return False  # A legacy pooled receipt cannot establish its original To number.
    if (row["blocked"] or not configured(s) or not _ADDRESS.fullmatch(row["destination"])
            or _sender_ref(s, row["destination"]) != route):
        return False
    if not s.consent_required:
        return row["action"] == "text"
    version = s.consent_notice_version
    return bool(version and row["action"] == ("text" if row["consent"] == version else "notice"))


def segments(text: str) -> int:
    """Estimate concatenated SMS, counting GSM escapes and UTF-16 surrogate pairs."""
    gsm = set(text) <= _GSM | _EXTENDED
    units = [1 + int(c in _EXTENDED) if gsm else len(c.encode("utf-16-le")) // 2 for c in text]
    if sum(units) <= (160 if gsm else 70):
        return int(bool(text))
    size = 153 if gsm else 67
    count, used = 1, 0
    for n in units:
        if used + n > size:
            count, used = count + 1, 0
        used += n
    return count


async def _form(request: Request) -> dict[str, str]:
    s = get_runtime().settings
    if not configured(s):
        raise HTTPException(503, "SMS unavailable")
    if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Expected a form")
    form = await request.form()
    url = s.public_base_url + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature or not RequestValidator(s.twilio_auth_token).validate(url, form, signature):
        raise HTTPException(403, "Invalid signature")
    data = dict(form)
    if data.get("AccountSid") != s.twilio_account_sid:
        raise HTTPException(403, "Wrong account")
    if not _MESSAGE.fullmatch(data.get("MessageSid", "")):
        raise HTTPException(400, "Invalid message reference")
    return data


def _command(payload: dict, body: str) -> str:
    # Advanced Opt-Out takes precedence over any local keywords, including translated ones.
    managed = payload.get("OptOutType", "").upper()
    if managed:
        return managed if managed in {"STOP", "HELP", "START"} else "HELP"
    word = body.strip().upper()
    if word in {"STOP", "STOPALL", "CANCEL", "UNSUBSCRIBE", "END", "QUIT", "REVOKE", "OPTOUT"}:
        return "STOP"
    if word in {"START", "UNSTOP"}:
        return "START"
    return "HELP" if word in {"HELP", "INFO"} else "text"


def _ack() -> Response:
    return Response("<Response/>", media_type="application/xml")


@router.post("/incoming")
async def incoming(request: Request) -> Response:
    data = await _form(request)
    rt = get_runtime()
    s, store = rt.settings, rt.store
    sender, receiver = data.get("From", ""), data.get("To", "")
    service = s.twilio_messaging_service_sid
    if not _ADDRESS.fullmatch(sender) or not _ADDRESS.fullmatch(receiver):
        raise HTTPException(400, "Expected SMS phone numbers")
    if (data.get("MessagingServiceSid") != service if service
            else receiver != (s.twilio_sms_number or s.twilio_phone_number)):
        raise HTTPException(403, "Wrong destination")
    if any(data.get(field, "") not in ("", "received", "receiving") for field in ("SmsStatus", "MessageStatus")):
        return _ack()  # A misrouted delivery callback must not become participant text.
    ref = _sender_ref(s, sender)
    thread = _conversation(s, ref, receiver)
    body = data.get("Body", "").strip()
    cmd = _command(data, body)
    if cmd == "text" and not body:
        return _ack()  # No MMS downloads. Only an accompanying text body can be investigated.
    if len(body) > 1600:
        raise HTTPException(413, "SMS body too long")
    # Bound the critical section to local reads and a single durable write. Never await a model here.
    async with store.snapshot():
        if await store._one("SELECT 1 FROM sms_inbox WHERE sid=?", (data["MessageSid"],)):
            return _ack()
        pref = await store._one("SELECT blocked, consent FROM channel_preferences WHERE ref=?", (ref,)) or {}
        if cmd == "text" and pref.get("blocked"):
            cmd = "blocked"
        version = s.consent_notice_version
        if cmd == "text" and s.consent_required and (not version or pref.get("consent") != version):
            # Older deployments marked notices on receipt. Require an accepted submission too,
            # including when a later callback has already reported non-delivery.
            last = await store._one(
                "SELECT action,state,outcome,outbound_sid FROM sms_inbox WHERE ref=? "
                "AND action IN ('notice','STOP','START') ORDER BY id DESC LIMIT 1", (ref,)) or {}
            if (version and body.upper() == "AGREE" and pref.get("consent") == "notice:" + version
                    and last.get("outbound_sid") and last.get("outcome") in _ACCEPTED):
                cmd = "agree"
            elif last.get("action") == "notice" and last["state"] in {"queued", "processing"}:
                cmd = "awaiting_notice"  # Discard early replies. Consent must be explicit after acceptance.
            else:
                cmd = "notice"
        if cmd == "text":
            case = await store.current_case("sms", thread)
            recent = await store._all("SELECT body FROM sms_inbox WHERE ref=? AND action='text' "
                                      "AND state IN ('queued','processing') ORDER BY id DESC LIMIT 5", (thread,))
            context = chain_context([r["body"] for r in reversed(recent)])
            body, _ = redact_secrets(body, context or (await orch._sender_context(case["id"]) if case else ""))
        else:
            body = ""
        queued = cmd in {"text", "notice", "STOP"}
        try:
            if cmd in {"STOP", "START", "agree"}:
                await store.db.execute(
                    "INSERT INTO channel_preferences(ref,blocked,consent,updated_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(ref) DO UPDATE SET blocked=excluded.blocked,consent=excluded.consent,"
                    "updated_at=excluded.updated_at", (ref, int(cmd == "STOP"), version if cmd == "agree" else "", utc_now()))
            if cmd == "STOP":
                await store.db.execute("UPDATE sms_inbox SET destination='',body='',state='canceled' "
                                       "WHERE (ref=? OR ref GLOB ?) AND state='queued' AND action!='STOP'",
                                       (ref, ref + "/*"))
            await store.db.execute("INSERT INTO sms_inbox(sid, ref, created_at, body, destination, action, state) "
                                   "VALUES(?,?,?,?,?,?,?)",
                                   (data["MessageSid"], thread if cmd == "text" else ref, utc_now(), body,
                                    sender if cmd in {"text", "notice"} else "", cmd, "queued" if queued else "done"))
            await store.db.commit()
        except BaseException:
            await store.db.rollback()
            raise
    if queued:
        _wake(ref)
    return _ack()


def _wake(ref: str) -> None:
    if ref not in _workers:
        _workers[ref] = asyncio.create_task(_process(ref))


async def drain() -> None:
    while _workers:
        await asyncio.gather(*tuple(_workers.values()))


async def recover() -> None:
    """Never resubmit after an ambiguous crash. Retain the case and any committed sender turn."""
    store = get_runtime().store
    await store._write("UPDATE messages SET delivery='unknown' WHERE delivery IN ('submitted','pending') "
                       "AND case_id IN (SELECT id FROM cases WHERE channel IN ('sms','telegram'))")
    await store._write("UPDATE sms_inbox SET state='interrupted', destination='', body='', "
                       "outcome=CASE WHEN outcome='submitted' THEN 'unknown' ELSE outcome END "
                       "WHERE state='processing' AND action!='STOP'")
    await store._write("UPDATE sms_inbox SET state='queued' WHERE state='processing' AND action='STOP'")
    if configured(get_runtime().settings):
        for row in await store._all("SELECT DISTINCT ref FROM sms_inbox WHERE state='queued'"):
            _wake(row["ref"].partition("/")[0])


async def _process(ref: str) -> None:
    store = get_runtime().store
    try:
        while True:
            async with store.snapshot():
                row = await store._one(
                    "SELECT i.*,p.blocked,p.consent FROM sms_inbox i LEFT JOIN channel_preferences p ON p.ref=? "
                    "WHERE (i.ref=? OR i.ref GLOB ?) AND i.state='queued' ORDER BY i.id LIMIT 1",
                    (ref, ref, ref + "/*"))
                if not row:
                    return
                if not _eligible(row, get_runtime().settings):
                    await store.db.execute("UPDATE sms_inbox SET state='canceled',body='',destination='' WHERE id=?",
                                           (row["id"],))
                    await store.db.commit()
                    continue
                await store.db.execute("UPDATE sms_inbox SET state='processing',destination='' WHERE id=?", (row["id"],))
                await store.db.commit()
            state = "done"
            try:
                await _turn(row)
            except Exception as exc:
                state = "interrupted"
                log.error("SMS processing interrupted (%s)", type(exc).__name__)
            await store._write("UPDATE sms_inbox SET body='',state=? WHERE id=?", (state, row["id"]))
    finally:
        _workers.pop(ref, None)


async def _turn(row: dict) -> None:
    rt = get_runtime()
    s, store = rt.settings, rt.store
    ref = row["ref"]
    if row["action"] == "STOP":
        active = await store._all(
            "SELECT id FROM cases WHERE channel='sms' AND status!='closed' AND (external_id=? OR external_id GLOB ?)",
            (ref, ref + "/*"))
        for case in active:
            await orch.finish_text(case["id"], "sms", "sms_opt_out")
        return
    if row["action"] == "notice":
        text = ("This automated assistant processes text for fraud investigation. Use redacted examples. "
                f"Reply AGREE to consent, then resend your message. {s.consent_notice_url}").strip()
        if await _submit(row, text):
            # A delayed acceptance must never undo a concurrent STOP, START or agreement.
            await store._write(
                "INSERT INTO channel_preferences(ref,consent,updated_at) SELECT ?,?,? "
                "WHERE NOT EXISTS (SELECT 1 FROM sms_inbox WHERE ref=? AND id>? AND action IN ('STOP','START','agree')) "
                "ON CONFLICT(ref) DO UPDATE SET consent=excluded.consent,updated_at=excluded.updated_at "
                "WHERE channel_preferences.blocked=0",
                (ref, "notice:" + s.consent_notice_version, utc_now(), ref, row["id"]))
        return
    case = await store.get_or_create_case("sms", ref)
    cid = case["id"]
    await store._write("UPDATE sms_inbox SET case_id=? WHERE id=?", (cid, row["id"]))
    reply = await orch.handle_message(cid, "sms", row["body"])
    inbound = await store._one("SELECT MAX(id) AS mid FROM messages WHERE case_id=? AND role='scammer'", (cid,))
    await store._write("UPDATE sms_inbox SET inbound_id=?,reply_id=? WHERE id=?", (inbound["mid"],reply.message_id,row["id"]))
    if reply.coalesced or not reply.text.strip():
        return
    row.update(case_id=cid, reply_id=reply.message_id)
    await _submit(row, reply.text, reply)


async def _send(destination: str, body: str, callback: str) -> tuple[dict, str]:
    """One REST attempt only. A failed connection may follow provider acceptance."""
    s = get_runtime().settings
    if not s.is_live:
        return {}, "disabled"
    data = {"To": destination, "Body": body, "StatusCallback": callback}
    if s.twilio_messaging_service_sid:
        data["MessagingServiceSid"] = s.twilio_messaging_service_sid
    else:
        data["From"] = s.twilio_sms_number or s.twilio_phone_number
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            result = await client.post(f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Messages.json",
                                       auth=(s.twilio_account_sid, s.twilio_auth_token), data=data)
        if result.status_code == 429:
            return {}, "rate_limit"
        if 400 <= result.status_code < 500:
            return {}, "rejected"
        if result.status_code != 201:
            return {}, "uncertain"
        obj = result.json()
        if not isinstance(obj, dict) or not _MESSAGE.fullmatch(str(obj.get("sid"))):
            return {}, "uncertain"
        return obj, ""
    except (httpx.HTTPError, ValueError):
        return {}, "uncertain"


async def _submit(row: dict, text: str, reply: Reply | None = None) -> bool:
    s = get_runtime().settings
    store = get_runtime().store
    guidance = reply is not None and reply.mode == "guidance"
    estimate = segments(text)
    if len(text) > 1600 or (estimate > s.sms_max_segments and not guidance):
        await _record(row, "failed", error="length_limit")
        return False
    token = secrets.token_urlsafe(24)
    await store._write("UPDATE sms_inbox SET receipt=?,estimated_segments=? WHERE id=?", (token,estimate,row["id"]))
    await _record(row, "submitted")
    group = row["ref"].partition("/")[0]
    # A stop or help cue can arrive while the delivery record is committing. Check at dispatch.
    blocked = await store._one("SELECT 1 FROM channel_preferences WHERE ref=? AND blocked=1", (group,))
    later = await store._all(
        "SELECT action,body FROM sms_inbox WHERE id>? AND ((ref=? AND action='STOP') "
        "OR (ref=? AND action='text' AND state='queued'))", (row["id"], group, row["ref"]))
    if blocked or (reply and orch.reply_superseded(reply)) or any(
            m["action"] == "STOP" or termination(m["body"]) or orch.intent.interpret(m["body"], row["body"]).kind
            for m in later):
        await _record(row, "canceled")
        return False
    obj, error = await _send(row["destination"], text, s.public_base_url + "/sms/status?ref=" + token)
    status = obj.get("status", "accepted")
    if error:
        status = "unknown" if error == "uncertain" else "failed"
    elif status not in _ORDER:
        status = "unknown"
    await _record(row, status, obj.get("sid"), obj.get("num_segments"), error)
    return bool(obj.get("sid") and status in _ACCEPTED)


async def _record(row: dict, status: str, sid: str | None = None, count: Any = None, error: str = "") -> None:
    store = get_runtime().store
    async with _receipts:
        latest = await store._one("SELECT outcome,outbound_sid,reported_segments FROM sms_inbox WHERE id=?", (row["id"],))
        if not latest or (sid and latest["outbound_sid"] and latest["outbound_sid"] != sid):
            return
        n = int(count) if str(count).isascii() and str(count).isdigit() and 0 < len(str(count)) < 5 and int(count) else None
        previous = latest["outcome"]
        change = (_ORDER.get(status, 0) > _ORDER.get(previous, -1) or
                  (status == "unknown" and previous == "submitted"))
        if not change and latest["reported_segments"]:
            n = None  # a delayed earlier status cannot undo a later count
        async with store.snapshot():
            try:
                await store.db.execute(
                    "UPDATE sms_inbox SET outbound_sid=COALESCE(outbound_sid,?),outcome=?,"
                    "reported_segments=COALESCE(?,reported_segments),error=CASE WHEN ? THEN ? ELSE error END "
                    "WHERE id=?", (sid, status if change else previous, n, change, error, row["id"]))
                if change and row["reply_id"]:
                    await store.db.execute("UPDATE messages SET delivery=? WHERE case_id=? AND id=?",
                                           (status, row["case_id"], row["reply_id"]))
                await store.db.commit()
            except BaseException:
                await store.db.rollback()
                raise
        if change and row["reply_id"]:
            await orch.announce_delivery(row["case_id"], "sms", row["reply_id"], status)


@router.post("/status")
async def status(request: Request) -> Response:
    data = await _form(request)
    outcome, sid = data.get("MessageStatus", ""), data["MessageSid"]
    ref = request.query_params.get("ref", "")
    # An explicit receipt must match. A SID-only callback is for provider-level defaults.
    store = get_runtime().store
    if ref:
        row = await store._one("SELECT * FROM sms_inbox WHERE receipt=?", (ref,))
    else:
        row = await store._one("SELECT * FROM sms_inbox WHERE outbound_sid=?", (sid,))
    if row and outcome in _ORDER and outcome != "submitted":
        await _record(row, outcome, sid, data.get("NumSegments"))
    return Response(status_code=204)
