"""Private Telegram text messages. Commands and unsupported content bypass the investigation pipeline."""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
import weakref
from collections import OrderedDict
from time import monotonic
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import app.orchestrator as orchestrator
from app.channels.identity import conversation_ref, has_consent, set_consent
from app.channels.telegram_api import TelegramAPI
from app.runtime import get_runtime

log = logging.getLogger("scambait.telegram")
router = APIRouter()

TEXT_ONLY = "I can only check text messages. Please type or paste the message without private codes."
START_REPLY = "I'm an automated assistant. Send a text message to start a new check. Never share PINs or passwords."
HELP_REPLY = START_REPLY + " Use /stop to end this check, /reset to start fresh or /privacy for data handling."
PRIVACY_REPLY = (
    "This automated assistant checks private text messages only. Text may be sent to AI providers and stored "
    "for investigation and human review. Never send passwords, payment details or private codes. "
    "Use /stop to end this check and withdraw consent. This does not delete earlier messages."
)
PRACTICE_NOTICE = (
    "Fictional practice with an AI character. We save your text and use AI to assess it for human review. "
    "Use invented details only. Never send money, passwords or private codes. "
    "Reply /agree to start a separate practice investigation or /stop to decline. "
    "Use /stop to finish and withdraw consent."
)
PRACTICE_HELP = " Use /practice to request a fictional exercise."
FALLBACK_REPLY = "I couldn't process that message. Please try again later."
TYPING_INTERVAL = 4.0
COMMAND = re.compile(r"^/(\w+)(?:@\w+)?(?:\s|$)")
MEDIA = frozenset(
    "animation audio contact dice document game location paid_media photo poll sticker video video_note voice venue".split()
)

_api: Optional[TelegramAPI] = None
_tasks: set[asyncio.Task] = set()
_receipts: weakref.WeakValueDictionary[tuple[asyncio.AbstractEventLoop, str], asyncio.Lock] = weakref.WeakValueDictionary()
_notices: OrderedDict[str, float] = OrderedDict()


def get_api() -> TelegramAPI:
    global _api
    if _api is None:
        settings = get_runtime().settings
        _api = TelegramAPI("" if settings.app_mode == "synthetic_demo" else settings.telegram_bot_token)
    return _api


def set_api(api: Optional[TelegramAPI]) -> None:
    """Tests install a TelegramAPI backed by httpx.MockTransport."""
    global _api
    _api = api
    _notices.clear()


async def close_api() -> None:
    """Optional, for the app lifespan shutdown."""
    if _api is not None:
        await _api.aclose()
        set_api(None)


def pending() -> int:
    return len(_tasks)


async def drain() -> None:
    """Wait for all in-flight update tasks (tests and graceful shutdown)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


@router.post("/telegram/webhook")
async def telegram_webhook(request: Request) -> JSONResponse:
    try:
        rt = get_runtime()
    except RuntimeError:
        return JSONResponse({"ok": False, "error": "service starting"}, status_code=503)
    secret = rt.settings.telegram_webhook_secret or ""
    got = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not secret or not hmac.compare_digest(got.encode("utf-8"), secret.encode("utf-8")):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    if rt.settings.app_mode == "synthetic_demo" or not rt.settings.telegram_bot_token:
        return JSONResponse({"ok": False, "error": "telegram disabled"}, status_code=503)
    try:
        update = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "invalid json"}, status_code=400)
    update_id = update.get("update_id") if isinstance(update, dict) else None
    if type(update_id) is not int or update_id < 0:
        return JSONResponse({"ok": False, "error": "invalid update_id"}, status_code=400)

    key = f"tg:{update_id}"
    try:
        await orchestrator.state.run_shielded(_receive(update, key))
    except Exception as exc:
        rt.channels.telegram.fail("receipt")
        log.error("Telegram receipt failed (%s)", type(exc).__name__)
        return JSONResponse({"ok": False, "error": "try again later"}, status_code=503)
    return JSONResponse({"ok": True})


def _background(work) -> asyncio.Task:
    task = asyncio.create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def _receive(update: dict, key: str) -> None:
    """Only acknowledge committed work. Concurrent redelivery waits for the same update ID."""
    store = get_runtime().store
    async with _receipts.setdefault((asyncio.get_running_loop(), key), asyncio.Lock()):
        if not hasattr(store, "_one"):  # simple non-persistent adapters support only mark_seen
            if await store.mark_seen(key):
                _background(process_update(update))
            return
        if await store._one("SELECT 1 FROM seen_keys WHERE key=?", (key,)):
            return
        await _accept(update, key)
        await store.mark_seen(key)
        await store._write("DELETE FROM seen_keys WHERE key GLOB ?", (key + ":pending:*",))


async def _keep_typing(api: TelegramAPI, chat_id: int, stop: asyncio.Event) -> None:
    """Typing actions last about five seconds. Never retry a failed action in a loop."""
    while True:
        if not await api.send_chat_action(chat_id, "typing"):
            break
        try:
            await asyncio.wait_for(stop.wait(), timeout=TYPING_INTERVAL)
            return
        except asyncio.TimeoutError:
            continue


class _Chat:
    """Serialise assignment and reset per chat, while allowing the orchestrator to coalesce a burst."""
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.epoch = 0
        self.pending: dict[asyncio.Event, asyncio.Event] = {}


_chats: weakref.WeakValueDictionary[tuple[asyncio.AbstractEventLoop, str], _Chat] = weakref.WeakValueDictionary()


def _chat_for(ref: str) -> _Chat:
    # A traceback can retain the previous lifespan's contended lock after its loop closes.
    return _chats.setdefault((asyncio.get_running_loop(), ref), _Chat())


async def _close(chat: _Chat, ref: str, reason: str) -> None:
    chat.epoch += 1
    pending = tuple(chat.pending.items())
    for _, stop in pending:
        stop.set()
    store = get_runtime().store
    current = await store.current_case("telegram", ref)
    if current:
        await orchestrator.finish_text(current["id"], "telegram", reason)
    # Only wait if the first observation is not stored yet. Once closed, the epoch
    # guard suppresses obsolete replies without blocking /stop on a slow detector.
    if pending and (current := await store.current_case("telegram", ref)):
        for done, _ in pending:
            await done.wait()
        await orchestrator.finish_text(current["id"], "telegram", reason)


async def _control(chat: _Chat, api: TelegramAPI, chat_id: int, ref: str, text: str, *,
                   eligible: bool = False, case: dict | None = None) -> bool:
    """Return True if a command or consent check consumed this message."""
    rt = get_runtime()
    settings, store = rt.settings, rt.store
    version = settings.consent_notice_version if settings.consent_required else ""
    match = COMMAND.match(text.strip())
    command = match.group(1).lower() if match else ""
    # Keep practice consent separate from ordinary participation. A grant covers
    # one new case only, even after a restart or a later change to the allowlist.
    if command == "track":
        if (eligible and case and case.get("synthetic") and
                await has_consent(store, ref + ":practice", case["id"] + ":" + version)):
            code = rt.viewers.issue("telegram", case["id"])
            await api.send_message(chat_id, f"Private practice page code: {code}. Use once within 3 minutes. Do not share.")
        else:
            await api.send_message(chat_id, "Start a /demo exercise and send the first fictional line before /track.")
        return True
    if command == "practice":
        if not eligible:
            await api.send_message(chat_id, "Practice is restricted to authorised testers. Use /help for options.")
        elif case:
            await api.send_message(chat_id, "Use /stop to finish this investigation first, then /practice.")
        elif await api.deliver_message(chat_id, PRACTICE_NOTICE + " " + settings.consent_notice_url) == "accepted":
            await set_consent(store, ref + ":practice", "notice:" + version)
        return True
    if command == "privacy":
        await api.send_message(chat_id, PRIVACY_REPLY)
        return True
    if command in ("start", "reset", "stop"):
        if settings.is_live:
            await set_consent(store, ref + ":practice", "")
            await set_consent(store, ref + ":demo", "")
        if command == "stop" and settings.consent_required:
            await set_consent(store, ref, "")
        await _close(chat, ref, "telegram_" + command)
        if command == "stop":
            return True
    elif eligible:
        grant = ref + ":practice"
        if not case and await has_consent(store, grant, "notice:" + version):
            if text.strip().lower() == "/agree":
                if await api.deliver_message(chat_id, "Practice confirmed. Send a fictional scenario. Use /stop to finish.") == "accepted":
                    await set_consent(store, grant, "ready:" + version)
            else:
                await api.send_message(chat_id, "Reply /agree for fictional practice or /stop to decline.")
            return True
        if ((not case and await has_consent(store, grant, "ready:" + version))
                or (case and case.get("synthetic") and await has_consent(store, grant, case["id"] + ":" + version))):
            if command:
                await api.send_message(chat_id, "Fictional practice. Use made-up details only. Use /stop to finish.")
            return bool(command)
    if settings.consent_required:
        if not version:
            await api.send_message(chat_id, "This service is unavailable until its privacy notice is configured.")
            return True
        if command == "agree" and await has_consent(store, ref, "notice:" + version):
            await set_consent(store, ref, version)
            await api.send_message(chat_id, "Consent recorded. Send text to begin. Use /stop to withdraw consent.")
            return True
        if not await has_consent(store, ref, version):
            notice = (f"I am an automated assistant. I store text and use AI to assess it for possible fraud. "
                      f"Privacy notice {version} {settings.consent_notice_url or ''}\n"
                      "Reply /agree to consent or /stop to decline. Never send private codes.")
            if await api.deliver_message(chat_id, notice) == "accepted":
                await set_consent(store, ref, "notice:" + version)
            return True
    if command:
        info = START_REPLY if command in ("start", "reset") else HELP_REPLY
        await api.send_message(chat_id, info + (PRACTICE_HELP if eligible else ""))
        return True
    return False


async def process_update(update: dict[str, Any]) -> None:
    """Synchronous entry point for replay and local adapters."""
    try:
        if task := await _accept(update):
            await task
    except Exception as exc:
        log.error("Telegram update failed (%s)", type(exc).__name__)


async def _accept(update: dict[str, Any], key: str = "") -> Optional[asyncio.Task]:
    msg = update.get("message")
    if not isinstance(msg, dict):
        return
    chat_info = msg.get("chat")
    sender = msg.get("from")
    if (not isinstance(chat_info, dict) or chat_info.get("type") != "private"
            or isinstance(sender, dict) and sender.get("is_bot")):
        return
    chat_id = chat_info.get("id")
    if type(chat_id) is not int or chat_id <= 0:
        return
    rt, api = get_runtime(), get_api()
    sender_id = sender.get("id") if isinstance(sender, dict) else None
    settings = rt.settings
    eligible = bool(settings.is_live and settings.consent_required and settings.consent_notice_version
                    and type(sender_id) is int and sender_id == chat_id and sender_id in settings.telegram_testers)
    store = rt.store
    legacy = f"tg:{chat_id}"
    ref = (conversation_ref("telegram", str(chat_id), rt.settings.telegram_webhook_secret)
           if rt.settings.is_live else legacy)
    if MEDIA.intersection(msg):
        # Suppress bursts of attachments and never inspect filenames, captions or contact details.
        now = monotonic()
        if ref not in _notices or now - _notices[ref] >= 60:
            _notices[ref] = now
            _notices.move_to_end(ref)
            if len(_notices) > 512:
                _notices.popitem(last=False)
            await api.send_message(chat_id, TEXT_ONLY)
        return
    text = msg.get("text")
    if not isinstance(text, str) or not text.strip():
        return
    if key:
        rt.channels.telegram.record("inbound")
    chat = _chat_for(ref)
    async with chat.lock:
        if ref != legacy and not await store.latest_case("telegram", ref):
            # Migrate only a still-active legacy conversation, never resume a superseded one.
            previous = await store.current_case("telegram", legacy)
            if previous and not previous.get("synthetic"):
                await store.update_case(previous["id"], external_id=ref)
        case = await store.current_case("telegram", ref)
        if key:
            # Bind recovery to the original investigation. Replaying a stop after it closed
            # but before the final receipt committed must never end a newer conversation.
            pending = await store._one("SELECT key FROM seen_keys WHERE key GLOB ?", (key + ":pending:*",))
            target = case["id"] if case else "none"
            prefix = f"{key}:pending:{target}:"
            if pending and not pending["key"].startswith(prefix):
                return
            command = COMMAND.match(text.strip())
            if command and command.group(1).lower() in ("start", "reset", "stop"):
                await store.mark_seen(prefix + "control")
        # Public exercises require an authenticated private webhook and their own
        # notice. Never grant the registered tester command to a new sender.
        version = settings.consent_notice_version
        can_demo = bool(key and settings.is_live and settings.consent_required and version
                        and type(sender_id) is int and sender_id == chat_id)
        command_text = text.strip().lower()
        if command_text in ("/demo", "/start demo"):
            if not can_demo:
                await api.send_message(chat_id, "Practice needs a private chat and a configured privacy notice.")
            elif case:
                await api.send_message(chat_id, "Send /stop first, then /demo.")
            elif not rt.viewers.allow(ref, start=True):
                await api.send_message(chat_id, "Please wait ten minutes before starting another exercise.")
            elif await api.deliver_message(chat_id, PRACTICE_NOTICE + " " + settings.consent_notice_url) == "accepted":
                await set_consent(store, ref + ":demo", version)
                await set_consent(store, ref + ":practice", "notice:" + version)
            return
        public = can_demo and await has_consent(store, ref + ":demo", version)
        match = COMMAND.match(text.strip())
        if public and (not match or match.group(1).lower() != "practice"):
            eligible = True
        if await _control(chat, api, chat_id, ref, text, eligible=eligible, case=case):
            return
        version = settings.consent_notice_version
        grant = ref + ":practice"
        if public and (case and case.get("synthetic") or
                       not case and await has_consent(store, grant, "ready:" + version)):
            if len(text) > 400 or not rt.viewers.allow(ref):
                await api.send_message(chat_id, "Use up to 400 characters per line and wait for each reply.")
                return
            if case and await store.count_messages(case["id"], "scammer") >= 8:
                await _close(chat, ref, "practice_limit")
                await api.send_message(chat_id, "Exercise complete. Use /demo to try again.")
                return
        practice = False
        if case and settings.is_live and case.get("synthetic"):
            if not eligible or not await has_consent(store, grant, case["id"] + ":" + version):
                await _close(chat, ref, "practice_revoked")
                return
            practice = True
        elif not case and eligible and await has_consent(store, grant, "ready:" + version):
            case = await store.new_case("telegram", ref, synthetic=True)
            await set_consent(store, grant, case["id"] + ":" + version)
            practice = True
        case = case or await store.new_case("telegram", ref)
        if practice:
            st = await orchestrator.state.get_state(case["id"], "telegram")
            st.fictional_practice = True
        cid = case["id"]
        if key:
            # No text in the receipt. If the count advanced, never append or resubmit again.
            before = await store.count_messages(cid, "scammer")
            marker = f"{key}:pending:{cid}:{before}"
            if pending and pending["key"] != marker:
                return
            await store.mark_seen(marker)
        done, stop = asyncio.Event(), asyncio.Event()
        chat.pending[done] = stop
        task = _background(_respond(chat, cid, chat_id, text, api, done, stop, chat.epoch, bool(key), public and practice))
        if key:
            # The orchestrator persists the masked sender before any detector or persona call.
            # Hold assignment order only until that commit, not until model work finishes.
            while True:
                async with store.snapshot():
                    if await store.count_messages(cid, "scammer") > before:
                        break
                if done.is_set() or task.done():
                    task.cancel()  # suppress fallback after a failed write, let Telegram retry
                    raise RuntimeError("sender turn did not commit")
                await asyncio.wait({task}, timeout=.01)
        return task


async def _respond(chat: _Chat, cid: str, chat_id: int, text: str, api: TelegramAPI,
                   done: asyncio.Event, stop: asyncio.Event, epoch: int, webhook: bool, public: bool = False) -> None:
    observed = get_runtime().channels.telegram if webhook else None
    try:
        typing = asyncio.create_task(_keep_typing(api, chat_id, stop))
        try:
            reply = await orchestrator.handle_message(cid, "telegram", text)
        except Exception as exc:
            log.error("Telegram processing failed for %s (%s)", cid, type(exc).__name__)
            reply = None
        finally:
            done.set()
            chat.pending.pop(done)
            stop.set()
            await asyncio.gather(typing, return_exceptions=True)

        async with chat.lock:
            if chat.epoch != epoch or (reply is not None and orchestrator.reply_superseded(reply)):
                if reply and reply.message_id:
                    await orchestrator.record_delivery(reply.case_id, "telegram", reply.message_id, "failed")
                return
            if reply is None:
                if observed:
                    observed.fail("processing")
                if not orchestrator.assistance_pending(cid) and not orchestrator.is_goodbye(text):
                    await api.send_message(chat_id, FALLBACK_REPLY)
                return
            if reply.coalesced or not reply.text.strip():
                return
            if reply.message_id:
                await orchestrator.record_delivery(reply.case_id, "telegram", reply.message_id, "submitted")
            outcome = "failed" if orchestrator.reply_superseded(reply) else await api.deliver_message(chat_id, reply.text)
            if reply.message_id:
                await orchestrator.record_delivery(reply.case_id, "telegram", reply.message_id, outcome)
            if public and reply.turn >= 8:
                await _close(chat, (await get_runtime().store.get_case(cid))["external_id"], "practice_limit")
            if observed:
                observed.record("processed")
                if outcome == "accepted":
                    observed.record("outbound_accepted")
                    if reply.message_id and not reply.degraded:
                        observed.complete()
                    else:
                        observed.fail("degraded_reply")
                else:
                    observed.fail("delivery_unknown" if outcome == "unknown" else "delivery_failed")
    except Exception as exc:
        if observed:
            observed.fail("processing")
        log.error("Telegram update failed (%s)", type(exc).__name__)
