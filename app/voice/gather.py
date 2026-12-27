"""Signed, turn-based Twilio Voice. Only final speech enters the shared investigation."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode
from xml.sax.saxutils import escape, quoteattr

from app import orchestrator
from app.config import Settings
from app.orchestrator import completion
from app.runtime import get_runtime
from app.voice import state

log = logging.getLogger("scambait.voice.gather")

# Trial allows ten chained actions. Consent + six turns + one empty retry = eight.
MAX_HOPS = 8
MAX_TURNS = MAX_HOPS - 2
CALL_SECONDS = 10 * 60  # clean up if the trial does not deliver its final status
TURN_SECONDS = 3.6  # leave room inside the five-second TwiML fetch limit
HANGUP = "<Hangup/>"


@dataclass
class Session:
    practice: bool
    language: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    hops_used: int = 1  # accepted DTMF action, also the next speech index
    turns: int = 0
    retried: bool = False
    stopped: bool = False
    pending: asyncio.Task | None = None
    previous: str = ""
    previous_mode: str = ""
    previous_request: bytes = b""
    reason: str = ""
    expiry: asyncio.TimerHandle | None = None
    viewer_code: str = field(default="", repr=False)

    def start_expiry(self, entry: state.CallEntry) -> None:
        def expire():
            if not self.stopped and state.get_call(entry.call_sid) is entry:
                orchestrator.state.spawn(_end(entry, failed=True, reason="voice_status_missing"))

        self.expiry = asyncio.get_running_loop().call_later(CALL_SECONDS, expire)

    def stop(self) -> None:
        if self.stopped:
            return
        self.stopped = True
        if self.expiry:
            self.expiry.cancel()
            self.expiry = None
        self.previous = ""
        self.previous_request = b""
        if self.pending and self.pending is not asyncio.current_task() and not self.pending.done():
            self.pending.cancel()


def practice_allowed(settings: Settings, form: dict) -> bool:
    return bool(settings.is_live and settings.voice_demo_caller and
                form.get("From") == settings.voice_demo_caller and form.get("To") == settings.twilio_phone_number)


def say(text: str) -> str:
    """Only escaped text, never provider markup. Pronounce the vetted guidance as speech."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text)
    text = text.replace("cybercrime.gov.in", "cyber crime dot gov dot in")
    text = re.sub(r"\b1930\b", "1 9 3 0", text)
    text = re.sub(r"[*_~`#]", "", text)
    text = re.sub(r"(?i)\b(?:https?://|www\.)\S+", "", text).strip()
    if not text:
        return ""
    lang = "hi-IN" if re.search(r"[\u0900-\u097f]", text) else "en-IN"
    return f'<Say voice="Polly.Aditi" language="{lang}">{escape(text)}</Say>'


def disclosure(settings: Settings, form: dict) -> str:
    action = settings.public_base_url + "/voice/incoming?" + urlencode({"consent": settings.consent_notice_version})
    prompt = ("This is ScamBait AI. We check for fraud and save a transcript, but do not save audio. "
              "To agree, press one for English or three for Hindi. Otherwise, hang up.")
    if practice_allowed(settings, form):
        prompt += (" For fictional practice with an AI role-playing a character, use made-up details only. "
                   "To agree to practice and transcription, press two for English or four for Hindi.")
    return (f'<Gather input="dtmf" numDigits="1" action={quoteattr(action)} method="POST">'
            f'{say(prompt)}</Gather>{HANGUP}')


def listen(session: Session, prompt: str) -> str:
    action = f"{get_runtime().settings.public_base_url}/voice/gather?turn={session.hops_used}"
    return (f'<Gather input="speech" language="{session.language}" action={quoteattr(action)} method="POST" '
            'speechModel="experimental_conversations" actionOnEmptyResult="true" timeout="5" speechTimeout="2">'
            f'{say(prompt)}</Gather>{HANGUP}')


def greeting(session: Session) -> str:
    intro = ""
    if session.practice and session.viewer_code:
        digits = ", ".join(session.viewer_code)
        intro = say(f"To follow on the practice page, type {digits}. Again, {digits}. Keep this private.")
    if session.language == "hi-IN":
        prompt = "कृपया काल्पनिक स्थिति से शुरू करें।" if session.practice else "नमस्ते। बताइए, आपने किस लिए कॉल किया है?"
        return intro + listen(session, prompt + " कोई पासवर्ड या गुप्त कोड न बताएं।")
    prompt = "Please start your fictional scenario." if session.practice else "Hello. What are you calling about?"
    return intro + listen(session, prompt + " Leave out passwords and private codes.")


async def _end(entry: state.CallEntry, text: str = "", *, failed: bool = False, reason: str = "") -> str:
    """Stop intake now. The usual single finalizer can outlive the TwiML request."""
    session = entry.gather
    if entry.ended or session.stopped:
        return HANGUP
    if failed or reason == "speech_unavailable":
        get_runtime().channels.call(entry.call_sid, "failed")
    session.reason = reason
    session.stop()
    entry.failed |= failed
    task = orchestrator.state.spawn(state.finish_call(entry.call_sid))
    await asyncio.wait({task}, timeout=0.2)
    return say(text) + HANGUP


def recognition(speech: str, raw: str | None) -> tuple[str, float | None]:
    """Twilio can omit Confidence. A weak transcription is not evidence. Always honor termination."""
    if not speech:
        return "empty", None
    if raw is None:
        return "accepted", None
    try:
        score = float(raw)
    except ValueError:
        score = None
    if score is not None and not 0 <= score <= 1:
        score = None
    if (score is not None and score >= 0.5) or completion.termination(speech):
        return "accepted", score
    return "uncertain", score


async def _respond(entry: state.CallEntry, speech: str, confidence: str | None) -> str:
    session = entry.gather
    cid = entry.case_id
    session.hops_used += 1
    result, score = recognition(speech, confidence)
    await state.emit_status(entry.call_sid, "live", extra={
        "speech_result": result, "speech_confidence": score,
        "hops_used": session.hops_used, "hops_remaining": MAX_HOPS - session.hops_used,
    })
    if entry.ended or session.stopped:
        return HANGUP
    if result != "accepted":
        if session.retried or session.hops_used >= MAX_HOPS:
            message = "ठीक से सुनाई नहीं दिया। नमस्ते।" if session.language == "hi-IN" else "I couldn't hear you. Goodbye."
            return await _end(entry, message, reason="speech_unavailable")
        session.retried = True
        prompt = "कृपया फिर से कहें।" if session.language == "hi-IN" else "I didn't catch that. Please say it again."
    else:
        session.turns += 1
        reply = await orchestrator.handle_message(cid, "call", speech)
        observations = get_runtime().channels
        observations.call(entry.call_sid, "speech")
        if reply.degraded:
            observations.call(entry.call_sid, "failed")

        def suppressed() -> bool:
            return (entry.ended or session.stopped or orchestrator.reply_superseded(reply)
                    or reply.mode == "bait" and orchestrator.current_mode(cid) != "persona")

        # Never read structured provider data, implementation details or raw diagnostics aloud.
        unsafe = bool(re.search(r"[{}]|\b(?:c_[a-f0-9]{12}|traceback|[a-z]+_[a-z_]+|HTTP [45]\d\d)\b",
                                reply.text, re.I))
        if reply.message_id is not None:
            # TwiML handoff is not a playback acknowledgement.
            outcome = "failed" if unsafe or suppressed() else "returned"
            await orchestrator.record_delivery(cid, "call", reply.message_id, outcome)
        if suppressed():
            return await _end(entry)
        if unsafe:
            return await _end(entry, "Sorry, I couldn't give a safe reply. Goodbye.",
                              failed=True, reason="voice_reply_invalid")
        if reply.text and say(reply.text) and not reply.degraded:
            observations.call(entry.call_sid, "response")
        limited = session.turns >= MAX_TURNS or session.hops_used >= MAX_HOPS
        if reply.closed or reply.coalesced or not reply.text or limited:
            return await _end(entry, reply.text, reason="trial_turn_limit" if limited else "")
        prompt = reply.text
    session.previous_mode = orchestrator.current_mode(cid)
    session.previous = listen(session, prompt)
    return session.previous


async def turn(entry: state.CallEntry, index: str, speech: str, confidence: str | None, signature: str) -> str:
    session = entry.gather
    # The validated signature binds this action URL and its full form. Never cache raw speech for retries.
    request_id = hashlib.sha256(signature.encode()).digest()
    if (session.pending or index != str(session.hops_used)) and completion.termination(speech) == "sender_stop":
        return await _end(entry, reason="sender_stop")
    # The status webhook never waits for this lock. It can interrupt a slow model immediately.
    async with session.lock:
        if entry.ended or session.stopped:
            return HANGUP
        if orchestrator.current_mode(entry.case_id) == "closed":
            return await _end(entry)
        if session.hops_used >= MAX_HOPS:
            return await _end(entry, reason="trial_turn_limit")
        if index != str(session.hops_used):
            if (index == str(session.hops_used - 1) and session.previous
                    and session.previous_request == request_id
                    and orchestrator.current_mode(entry.case_id) == session.previous_mode):
                return session.previous
            return HANGUP
        session.previous_request = request_id
        session.pending = asyncio.create_task(_respond(entry, speech.strip(), confidence))
        reason = "voice_turn_timeout"
        try:
            done, _ = await asyncio.wait({session.pending}, timeout=TURN_SECONDS)
            if done:
                return session.pending.result()
            log.warning("voice turn deadline exceeded")
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                session.pending.cancel()
                session.reason = "voice_request_cancelled"
                session.stop()
                entry.failed = True
                orchestrator.state.spawn(state.finish_call(entry.call_sid))
                raise
            return HANGUP
        except Exception as exc:
            reason = "voice_turn_error"
            log.warning("voice turn failed: %s", type(exc).__name__)
        finally:
            if session.pending and not session.pending.done():
                session.pending.cancel()
            session.pending = None
        message = ("क्षमा करें, अभी जवाब नहीं दे सकती।" if session.language == "hi-IN"
                   else "Sorry, I couldn't finish checking that. Please try again later.")
        return await _end(entry, message, failed=True, reason=reason)
