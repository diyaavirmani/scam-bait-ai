"""Every GPT-Live and Twilio Media Streams protocol constant used by the voice bridge, in one place.

Sources (fetched 1 Nov 2026, OpenAI and Twilio protocols re-checked 27 Dec 2026):
- [OAI-WS]   https://developers.openai.com/api/docs/guides/voice-websockets
             URL with no query parameters, Authorization: Bearer header, session.start first, "Wait for
             session.started before sending audio or application commands", session.input_audio.append {audio}
             (no acknowledgment), session.output_audio.delta {delta}: the socket "sends output audio without
             timing fields or an output-audio-done event"; no item, response or turn id is documented.
             session.close, session.closed {usage, reason}, error {error.client_event_id, ...}. One audio format
             for both directions, fixed at startup, incl. {"type": "audio/pcmu", "rate": 8000} (G.711 mu-law).
- [OAI-LIVE] https://developers.openai.com/api/docs/guides/live-conversations
             session.instructions.append / session.commentary.append {type, event_id, delegation_id (null for
             session-wide), content up to 500 tokens}; an instruction sent mid-conversation "can interrupt speech
             in progress". Transcript deltas {type, event_id, delta, start_ms, end_ms}: milliseconds from the
             start of the session, approximate, "no item ID or event that marks a completed conversational turn".
             GPT-Live is full duplex. No speech-started, barge-in, response-done or output-audio-done event.
             session.usage.updated {usage.seconds} (cumulative snapshots, never add them up).
             session.closed: "Read the final usage.seconds, reason ...": the only usage shape shown is
             {"seconds": N}; reasons close_requested | expired | content | remote_hangup | connection_lost.
- [OAI-CTRL] https://developers.openai.com/api/docs/guides/voice-server-controls
             No cancel or truncate event for GPT-Live. To stop audio reaching the caller, act "at the client or
             media relay": drop the output, discard locally queued audio. Associate audio, transcript and playback
             state "with an application-generated ID"; "Discarded speech remains in the model's conversation
             context". GPT-Live has no output VAD.
- [OAI-PROMPT] https://developers.openai.com/api/docs/guides/live-prompting
             Prompts alone cannot guarantee silence: "Enforce required silence with application-controlled
             playback." Greeting: tell the model to speak first and then listen; the caller has the next turn.
- [TW-NODE]  https://www.twilio.com/en-us/blog/developers/tutorials/integrations/outbound-calls-openai-gpt-live-1-node
             session.start {model, instructions, audio: {format: {type: audio/pcmu, rate: 8000}, output: {voice}}},
             session.started carries session.id, greeting = session.instructions.append followed by
             session.commentary.append, User-Agent header, Twilio media payload passed through unchanged.
- [TAC]      https://twilio.github.io/twilio-agent-connect-python/2.5.0/api/media_streams/
             TWILIO_AUDIO_FORMAT_FOR_GPT_LIVE = {"type": "audio/pcmu", "rate": 8000}.
- [TW-WS]    https://www.twilio.com/docs/voice/media-streams/websocket-messages
             From Twilio: connected {protocol, version}; start {sequenceNumber, streamSid, start: {streamSid,
             accountSid, callSid, tracks, customParameters, mediaFormat: audio/x-mulaw 8000 1}} sent once;
             media {media: {track, chunk, timestamp, payload}}; stop {stop: {accountSid, callSid}}; dtmf {dtmf:
             {track, digit}}; mark {mark: {name}}. To Twilio (bidirectional only): media {streamSid, media:
             {payload}} (raw mu-law 8000 base64, no file header, any size, buffered and played in order), mark
             {streamSid, mark: {name}}, clear {streamSid}. Twilio sends a mark back "when playback ends (or if
             nothing is buffered)". On clear it discards buffered audio and "causes any mark messages to be sent
             back": the echoed marks after a clear mean dropped audio, not played audio. No chunk cadence given.
- [TW-STREAM] https://www.twilio.com/docs/voice/twiml/stream
             statusCallback StreamEvent stream-started | stream-stopped | stream-error (StreamError), with
             AccountSid, CallSid, StreamSid, StreamName, Timestamp. With <Connect><Stream> Twilio runs the next
             TwiML verb only after the server closes the WebSocket.

Not documented anywhere we found (so not used):
- An interruption or speech-started event: barge-in is decided by the bridge (app/voice/playback.py) from caller
  transcript deltas, and optionally a local energy VAD (app/voice/vad.py).
- An id on output audio: responses are numbered by the bridge (gap or clear starts a new one). After a clear there
  is no way to tell a stale tail of the interrupted speech from new speech, so post-clear audio is forwarded as a
  new response; while the caller keeps talking it is cleared again.
- Separate input and output audio seconds in usage: only usage.seconds is read.
"""
from __future__ import annotations

import binascii
import sys
from typing import Any, Optional

# ---------- GPT-Live connection [OAI-WS], [TW-NODE] ----------
LIVE_URL = "wss://api.openai.com/v1/live/sessions"  # tests monkeypatch this to a local fake server
USER_AGENT = "scambait/2.0"  # [TW-NODE] asks apps to identify themselves in User-Agent
AUDIO_FORMAT = {"type": "audio/pcmu", "rate": 8000}  # [OAI-WS], [TAC]: Twilio mu-law 8 kHz, passed through
VOICE = "marin"  # [OAI-LIVE] default voice
MULAW_BYTES_PER_MS = 8  # 8000 one-byte samples per second

# ---------- client -> GPT-Live event types ----------
SESSION_START = "session.start"
INPUT_AUDIO_APPEND = "session.input_audio.append"
INSTRUCTIONS_APPEND = "session.instructions.append"
COMMENTARY_APPEND = "session.commentary.append"
SESSION_CLOSE = "session.close"

# ---------- GPT-Live -> client event types ----------
SESSION_STARTED = "session.started"
OUTPUT_AUDIO_DELTA = "session.output_audio.delta"
INPUT_TRANSCRIPT_DELTA = "session.input_transcript.delta"
OUTPUT_TRANSCRIPT_DELTA = "session.output_transcript.delta"
USAGE_UPDATED = "session.usage.updated"
SESSION_CLOSED = "session.closed"
ERROR = "error"
SPEECH_STARTED_EVENTS: frozenset[str] = frozenset()  # none documented for GPT-Live; add here if one appears

APPEND_MAX_CHARS = 1500  # [OAI-LIVE] append content is capped at 500 tokens; stay well under it


def headers(api_key: str) -> dict[str, str]:
    """Extra handshake headers. The key value is never logged."""
    return {"Authorization": f"Bearer {api_key}"}


def session_start(model: str, instructions: str, voice: str = VOICE, event_id: str = "evt_start") -> dict:
    return {
        "type": SESSION_START,
        "event_id": event_id,
        "session": {
            "model": model,
            "store": False,
            "instructions": instructions,
            "audio": {"format": dict(AUDIO_FORMAT), "output": {"voice": voice}},
        },
    }


def input_audio_append(b64_audio: str) -> dict:
    return {"type": INPUT_AUDIO_APPEND, "audio": b64_audio}


def instructions_append(content: str, event_id: Optional[str] = None) -> dict:
    msg = {"type": INSTRUCTIONS_APPEND, "delegation_id": None, "content": content[:APPEND_MAX_CHARS]}
    if event_id:
        msg["event_id"] = event_id
    return msg


def commentary_append(content: str, event_id: Optional[str] = None) -> dict:
    msg = {"type": COMMENTARY_APPEND, "delegation_id": None, "content": content[:APPEND_MAX_CHARS]}
    if event_id:
        msg["event_id"] = event_id
    return msg


def session_close() -> dict:
    return {"type": SESSION_CLOSE}


# Keep diagnostics useful without reflecting provider-controlled text in logs or events.
CLOSE_REASONS = {"close_requested", "expired", "content", "remote_hangup", "connection_lost"}
ERROR_CATEGORIES = {
    "invalid_request_error", "authentication_error", "invalid_api_key", "permission_denied", "model_not_found",
    "moderation_blocked", "rate_limit_exceeded", "insufficient_quota", "server_error", "bad_request",
}


def error_category(ev: dict) -> str:
    err = ev.get("error")
    if isinstance(err, dict):
        for field in ("code", "type"):
            category = err.get(field)
            if isinstance(category, str) and category in ERROR_CATEGORIES:
                return category
    return "unknown"


def compatible_session(session: Any) -> bool:
    """Inspect the resolved format if supplied. Never stream PCMU under a conflicting format."""
    if not isinstance(session, dict) or not isinstance(session.get("id"), str) or not session["id"].strip():
        return False
    if session.get("store", False) is not False:
        return False
    audio = session.get("audio", {})
    if not isinstance(audio, dict):
        return False
    fmt = audio.get("format", AUDIO_FORMAT)
    return isinstance(fmt, dict) and all(fmt.get(k) == v for k, v in AUDIO_FORMAT.items())


def usage_seconds(ev: dict) -> Optional[float]:
    """usage.seconds from session.closed or session.usage.updated; None when the provider did not send it."""
    usage = ev.get("usage")
    if not isinstance(usage, dict):
        return None
    sec = usage.get("seconds")
    if isinstance(sec, bool) or not isinstance(sec, (int, float)) or not 0 <= sec <= sys.float_info.max:
        return None
    return float(sec)


def b64_len(payload: str) -> int:
    """Decoded byte length of a base64 string without decoding it (mu-law: 8 bytes per millisecond)."""
    n = len(payload)
    if n == 0:
        return 0
    return n * 3 // 4 - (2 if payload.endswith("==") else 1 if payload.endswith("=") else 0)


def b64_decode(payload: str) -> bytes:
    """Raw mu-law bytes, or b"" for a malformed payload (only the local VAD decodes audio)."""
    try:
        return binascii.a2b_base64(payload)
    except (binascii.Error, ValueError):
        return b""


def is_b64(payload: str) -> bool:
    """Strict base64: only the base64 alphabet, correct padding, nothing after it (about 1 us for a 20 ms frame)."""
    try:
        binascii.a2b_base64(payload, strict_mode=True)
    except (binascii.Error, ValueError):  # ValueError: characters outside ASCII
        return False
    return True


# ---------- Twilio Media Streams messages (bidirectional <Connect><Stream>) [TW-WS] ----------
def is_twilio_format(fmt: Any) -> bool:
    """The relay passes mono G.711 mu-law bytes directly to GPT-Live."""
    return (isinstance(fmt, dict) and fmt.get("encoding") == "audio/x-mulaw"
            and fmt.get("sampleRate") == AUDIO_FORMAT["rate"] and fmt.get("channels") == 1)


def twilio_media(stream_sid: str, payload: str) -> dict:
    return {"event": "media", "streamSid": stream_sid, "media": {"payload": payload}}


def twilio_mark(stream_sid: str, name: str) -> dict:
    return {"event": "mark", "streamSid": stream_sid, "mark": {"name": name}}


def twilio_clear(stream_sid: str) -> dict:
    return {"event": "clear", "streamSid": stream_sid}


def twilio_mark_name(msg: dict[str, Any]) -> Optional[str]:
    """The echoed mark's name, or None for a malformed mark message (no mark object, or no non-empty string name).
    Never raises: one bad frame must not end the call."""
    mark = msg.get("mark")
    if not isinstance(mark, dict):
        return None
    name = mark.get("name")
    return name if isinstance(name, str) and name else None


def twilio_media_payload(msg: dict[str, Any]) -> Optional[str]:
    """The inbound audio payload; "" for a frame of another track (skipped), None for a malformed media message
    (no media object, or no non-empty string payload that is valid base64, so it is never passed to GPT-Live).
    Never raises."""
    media = msg.get("media")
    if not isinstance(media, dict):
        return None
    if media.get("track") not in (None, "inbound"):  # <Connect><Stream> only carries inbound_track
        return ""
    payload = media.get("payload")
    return payload if isinstance(payload, str) and payload and is_b64(payload) else None


# ---------- start-of-call texts (defined in app/voice/modes.py) ----------
# These compatibility aliases always refer to the neutral, disclosed
# assistant mode; the Meena decoy is only sent after the orchestrator commits the "persona" mode.
from app.voice.modes import GREETING, GREETING_COMMENTARY, GREETING_INSTRUCTION  # noqa: E402
from app.voice.modes import NEUTRAL_INSTRUCTIONS as PERSONA_INSTRUCTIONS  # noqa: E402
