"""WS /voice/stream: Twilio Media Streams <-> GPT-Live bridge. One CallBridge per call.

Everything runs on the server's event loop with async I/O only (no threads, no blocking SDK iterators:
V-01, V-06). Audio passes through untouched (Twilio mu-law 8 kHz == GPT-Live audio/pcmu 8000). The media loop does
no model calls and no database writes per frame. Protocol constants and their doc sources live in
app/voice/live_protocol.py; the design and its limits are in docs/foundation/VOICE_RELIABILITY.md.

Life of a call:
- Twilio "start" -> CallBridge.run: reads Twilio at once (caller audio before GPT-Live is ready goes to a bounded
  PreStartBuffer), connects to GPT-Live and sends session.start with the neutral, disclosed assistant instructions.
- session.started -> the buffer is flushed once, in order, then the greeting. LIVE_START_TIMEOUT_S bounds the wait.
- Mode changes come from the orchestrator (register_call_listener) and become instructions (app/voice/modes.py).
- Persona audio is tracked per response with numbered marks (app/voice/playback.py); a caller barge-in that is not
  a backchannel sends one clear. Only complete caller words are judged; a trailing word with no boundary yet is
  judged after WORD_HOLD_S without a new delta. Transcript lines go to the orchestrator in order through one outbox
  worker; a persona line waits (bounded) until its playback is known and is passed with delivery
  played|interrupted|unknown.
- Every send to either socket is bounded by SEND_TIMEOUT_S, so a stalled peer cannot block stop and mark handling;
  a stalled GPT-Live socket counts as a failed live side. A Twilio send that times out or fails on the socket ends
  the call at once (GPT-Live is closed, transport failed unless Twilio's stop explains it, unplayed persona speech
  is delivered unknown). Nothing is sent to GPT-Live once shutdown has begun except session.close. A malformed
  Twilio frame (including a media payload that is not base64) is ignored and counted.
- Shutdown: stop media -> cancel timers -> session.close -> read until session.closed (CLOSE_WAIT_S) -> close
  GPT-Live -> flush every open utterance -> settle playback -> drain the outbox (SIDE_TASK_WAIT_S; a line inside the
  orchestrator is never cancelled, queued lines are set aside) -> side tasks -> unregister the listener -> usage ->
  close Twilio -> finish_call (end_call seals the call) -> the set-aside lines go to the orchestrator after the
  seal, which stores them masked and flagged late without judging them.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

import websockets
from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

from app import orchestrator
from app.persona.safety import SecretContext, awaits_secret_word
from app.runtime import get_runtime
from app.voice import live_protocol as lp
from app.voice import modes, state
from app.voice import vad as vad_mod
from app.voice.audio_buffer import PreStartBuffer
from app.voice.captions import CaptionStream
from app.voice.playback import PlaybackTracker, Response, delivery_for

log = logging.getLogger("scambait.voice")

router = APIRouter()
ACTIVE: dict[str, "CallBridge"] = {}  # call_sid -> live bridge (debugging and tests)
_LINGERING: set[asyncio.Task] = set()  # orchestrator work a finished bridge left running (never cancelled)
LINGER_STATS = {"dropped": 0}  # lingering tasks let go after LINGER_MAX_S while still running


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


UTTERANCE_PAUSE_S = 0.5  # close an utterance after this long without a new transcript delta (old endpointing: 500 ms)
START_WAIT_S = 15.0  # how long to wait for Twilio's "start" after the socket opens
LIVE_CONNECT_TIMEOUT_S = 10.0  # WebSocket handshake with GPT-Live
LIVE_START_TIMEOUT_S = _env_float("VOICE_LIVE_START_TIMEOUT_S", 12.0)  # stream start -> session.started, at most
SILENCE_PROMPT_S = 25.0  # one check-in per caller pause
SILENCE_END_S = 60.0  # continuous caller inactivity, not a limit on call duration
CLOSE_WAIT_S = 2.0  # how long to keep reading for session.closed after session.close
SIDE_TASK_WAIT_S = 5.0  # how long cleanup waits for the outbox (and, after the seal, for late lines)
SEND_TIMEOUT_S = _env_float("VOICE_SEND_TIMEOUT_S", 5.0)  # one send (lock wait included) to GPT-Live or Twilio
WORD_HOLD_S = _env_float("VOICE_WORD_HOLD_S", 0.3)  # a trailing caller word with no boundary is judged after this
RESPONSE_GAP_S = _env_float("VOICE_RESPONSE_GAP_S", 0.8)  # output audio silence that starts a new response
SETTLE_GRACE_S = 2.0  # extra wait for Twilio's last mark beyond the queued audio duration
MAX_SETTLE_S = 60.0
CLOSED_GRACE_S = _env_float("VOICE_CLOSED_GRACE_S", 8.0)  # goodbye time after the case is closed mid-call
OUTBOX_MAX = 500  # transcript lines waiting for the orchestrator
MAX_UTTERANCE_CHARS = 8000  # a longer utterance is cut into several lines
CODE_PAUSE_FACTOR = 4  # a caller line that ends in an unnamed code waits this many pauses ("482913" ... "the OTP")
TWILIO_DRAIN_S = 0.2  # after a failed Twilio send: how long the reader may still read what Twilio sent (a stop)
LINGER_MAX_S = _env_float("VOICE_LINGER_MAX_S", 900.0)  # orchestrator work left running is referenced this long
MAX_LATENCIES = 200
POLICY_VIOLATION = 1008


@dataclass(eq=False)
class _Utterance:
    parts: list[str] = field(default_factory=list)
    chars: int = 0
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    first_at: Optional[float] = None
    responses: list[Response] = field(default_factory=list)
    caption: CaptionStream = field(default_factory=CaptionStream)
    secrets: SecretContext = field(default_factory=SecretContext)  # the speaker's previous line, for masking
    held: bool = False  # a caller line ending in a bare code, waiting CODE_PAUSE_FACTOR pauses for its name

    def add(self, resp: Optional[Response]) -> None:
        if resp is not None and resp not in self.responses:
            self.responses.append(resp)


@dataclass(eq=False)
class _Line:
    speaker: str
    text: str
    start_ms: Optional[int]
    end_ms: Optional[int]
    responses: list[Response]


def _int_ms(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _linger(task: asyncio.Task) -> None:
    """Keep a reference to work that outlives its bridge, so it finishes instead of being garbage collected. Work
    still running after LINGER_MAX_S is let go (never cancelled) and counted, so hung orchestrator calls cannot
    grow the set without limit on a long-running server."""
    if task.done() or task in _LINGERING:
        return
    _LINGERING.add(task)
    handle = task.get_loop().call_later(LINGER_MAX_S, _let_go, task)

    def finished(t: asyncio.Task) -> None:
        _LINGERING.discard(t)
        handle.cancel()
    task.add_done_callback(finished)


def _let_go(task: asyncio.Task) -> None:
    if task in _LINGERING and not task.done():
        _LINGERING.discard(task)
        LINGER_STATS["dropped"] += 1
        log.warning("orchestrator work still running %.0f s after its call ended: reference dropped (%d so far)",
                    LINGER_MAX_S, LINGER_STATS["dropped"])


def _summary(values: deque) -> dict:
    if not values:
        return {"count": 0, "p50": None, "max": None}
    ordered = sorted(values)
    return {"count": len(ordered), "p50": ordered[len(ordered) // 2], "max": ordered[-1]}


class CallBridge:
    def __init__(self, twilio_ws: Any, stream_sid: str, call_sid: str, case_id: str,
                 settings: Any, pause_s: Optional[float] = None) -> None:
        self.twilio = twilio_ws
        self.stream_sid = stream_sid
        self.call_sid = call_sid
        self.case_id = case_id
        self.settings = settings
        self.pause_s = UTTERANCE_PAUSE_S if pause_s is None else pause_s
        self.live: Any = None
        self.close_reason: Optional[str] = None
        self.live_started = asyncio.Event()
        self.live_closed = asyncio.Event()
        self.tracker = PlaybackTracker(RESPONSE_GAP_S, WORD_HOLD_S)
        self.prestart = PreStartBuffer()
        self.vad = vad_mod.EnergyVAD() if vad_mod.enabled() else None
        self.mode = "neutral"
        self.end_reason: Optional[str] = None
        self._evt = 0
        self._transcript_ids: dict[str, None] = {}
        self._utt: dict[str, _Utterance] = {"caller": _Utterance(), "persona": _Utterance()}
        self._timers: dict[str, asyncio.Task] = {}
        self._side: set[asyncio.Task] = set()
        self._tasks: dict[str, asyncio.Task] = {}
        self._twilio_lock = asyncio.Lock()
        self._live_lock = asyncio.Lock()
        self._mode_lock = asyncio.Lock()
        self._end = asyncio.Event()
        self._outbox: deque[_Line] = deque()
        self._outbox_wake = asyncio.Event()
        self._outbox_closed = False
        self._settle_handle: Optional[asyncio.TimerHandle] = None
        self._mode_seq = 0
        self._pending_plan: Optional[modes.ModePlan] = None
        self._listening = False
        self._audio_ready = False
        self._accepting_media = True
        self._withhold = False
        self._drain_until = 0.0  # discard old speech before requesting assistance audio
        self._investigating = True
        self._twilio_gone = False  # nothing more is sent to Twilio (the socket closed or failed)
        self._twilio_error: Optional[str] = None  # a send failed on the socket: failed unless Twilio's stop explains it
        self._live_dead = False  # a send to GPT-Live stalled: nothing more is sent, the socket is aborted
        self._stopping = False
        self._closing = False
        self._cleaned = False
        self._orch_error_reported = False
        # metrics (no transcript text, no phone numbers)
        self._t0 = 0.0  # set when run() starts (event loop clock)
        self._started_at: Optional[float] = None
        self._first_audio_at: Optional[float] = None
        self._caller_activity = 0.0  # speech for inactivity checks, independent of response latency
        self._last_caller_at: Optional[float] = None
        self._turn_caller_at: Optional[float] = None
        self._usage_seconds: Optional[float] = None
        self._closed_received = False
        self._close_sent = False
        self.turn_latencies: deque = deque(maxlen=MAX_LATENCIES)
        self.interruption_latencies: deque = deque(maxlen=MAX_LATENCIES)
        self.first_response_latency_ms: Optional[int] = None
        self.audio_in_bytes = 0
        self.audio_out_bytes = 0
        self.withheld_bytes = 0
        self.after_close_bytes = 0
        self.unsent_bytes = 0  # output audio that arrived after the Twilio socket had gone
        self._unsent: Optional[Response] = None  # stands for that audio, so a persona line over it is unknown
        self.flushed_bytes = 0
        self.outcomes = {"played": 0, "interrupted": 0, "cleared": 0, "unknown": 0}
        self.late_deltas = 0
        self.lines_submitted = 0
        self.lines_failed = 0
        self.lines_dropped = 0
        self.lines_late = 0
        self.lines_running_at_end = 0
        self.lines_withheld = 0
        self.deltas_withheld = 0
        self.outbox_peak = 0
        self.dtmf_events = 0
        self.twilio_malformed = 0
        self.send_timeouts = 0
        self.twilio_send_errors = 0

    # ---------- compatibility views ----------
    @property
    def pending_marks(self) -> set[str]:
        return self.tracker.pending_marks

    @property
    def marks_sent(self) -> int:
        return self.tracker.marks_sent

    @property
    def clears_sent(self) -> int:
        return self.tracker.clears

    # ---------- small helpers ----------
    def _now(self) -> float:
        return asyncio.get_running_loop().time()

    def _event_id(self, prefix: str) -> str:
        self._evt += 1
        return f"{prefix}_{self._evt}"

    async def _send_live(self, msg: dict) -> bool:
        """One event to GPT-Live. Once shutdown has begun only session.close goes out, so a stop during the pre-start
        flush is never followed by audio or the greeting. The lock wait and the send together are bounded by
        SEND_TIMEOUT_S: a peer that stopped reading marks the live side failed instead of blocking the Twilio
        reader (stop and mark handling) until the WebSocket ping timeout."""
        closing = msg.get("type") == lp.SESSION_CLOSE
        if self.live is None or self._live_dead or ((self._stopping or self._closing) and not closing):
            return False
        try:
            async with asyncio.timeout(SEND_TIMEOUT_S):
                async with self._live_lock:
                    if self._live_dead or ((self._stopping or self._closing) and not closing):
                        return False  # shutdown began while this send waited for the lock
                    await self.live.send(json.dumps(msg))
            return True
        except websockets.ConnectionClosed:
            return False
        except TimeoutError:
            await self._live_stalled()
            return False

    async def _live_stalled(self) -> None:
        if self._live_dead:
            return
        self._live_dead = True
        self.send_timeouts += 1
        log.warning("call %s: a GPT-Live send stalled for %.1f s", self.call_sid, SEND_TIMEOUT_S)
        self._abort_live()  # the reader ends now instead of at the ping timeout
        if not self._closing:
            await self._fail(f"GPT-Live send timed out after {SEND_TIMEOUT_S:g} s")

    def _abort_live(self) -> None:
        transport = getattr(self.live, "transport", None)
        if transport is not None:
            transport.abort()

    async def _send_twilio(self, msg: dict) -> bool:
        """One message to Twilio, bounded by SEND_TIMEOUT_S (lock wait included). A send that times out or fails on
        the socket means no persona audio can reach the caller any more: _twilio_failed ends the call."""
        if self._twilio_gone:
            return False
        try:
            async with asyncio.timeout(SEND_TIMEOUT_S):
                async with self._twilio_lock:
                    if self._twilio_gone:
                        return False  # the socket failed while this send waited for the lock
                    if self._withhold and msg.get("event") != "clear":
                        return False  # the caller withdrew while playback waited for the lock
                    await self.twilio.send_text(json.dumps(msg))
            return True
        except TimeoutError:
            self.send_timeouts += 1
            await self._twilio_failed(f"Twilio send timed out after {SEND_TIMEOUT_S:g} s", "twilio_send_timeout")
            return False
        except Exception as exc:  # Starlette raises a disconnect or RuntimeError once the socket is closed
            self.twilio_send_errors += 1
            await self._twilio_failed(f"Twilio socket failed on send: {type(exc).__name__}", "twilio_send_error")
            return False

    async def _twilio_failed(self, detail: str, reason: str) -> None:
        """No persona audio can reach the caller any more. Nothing more is sent to Twilio, playback tracking stops
        (responses with marks pending become unknown, never played or interrupted) and, unless the call is already
        ending, it ends at once: cleanup closes GPT-Live and the call ends with transport failed. A timeout fails the
        call here. A socket error can race a hang-up (Twilio sends stop, then closes the socket, and a persona send
        fails before the reader has read the stop), so cleanup first lets the reader take what Twilio already sent
        (TWILIO_DRAIN_S) and fails the call only if no stop was among it."""
        if self._twilio_gone:
            return
        self._twilio_gone = True
        log.warning("call %s: %s", self.call_sid, detail)
        self._end_playback()
        if self._closing or self._stopping:
            return  # the call is already ending: nothing failed
        if reason == "twilio_send_timeout":
            await self._fail(detail, reason)
        else:
            self._twilio_error = detail
            self._request_end(reason)

    async def _settle_twilio_error(self) -> None:
        reader = self._tasks.get("twilio")
        if reader is not None and not reader.done() and not self._stopping:
            await asyncio.wait({reader}, timeout=TWILIO_DRAIN_S)
        if self._stopping:  # Twilio had sent stop: the caller hung up while a persona send was under way
            self.end_reason = "twilio_stop"
            return
        await self._fail(self._twilio_error or "Twilio socket failed", self.end_reason or "twilio_send_error")

    def _end_playback(self) -> None:
        """Twilio is gone, so no mark comes back: drained responses are played, those with marks pending unknown."""
        if self._settle_handle is not None:
            self._settle_handle.cancel()
            self._settle_handle = None
        for resp in self.tracker.finalize(self._now()):
            self._playback_event(resp)

    async def _status(self, status: str, detail: Optional[str] = None, transport: Optional[str] = None,
                      extra: Optional[dict] = None) -> None:
        await state.emit_status(self.call_sid, status, detail=detail, case_id=self.case_id, transport=transport,
                                extra=extra)

    async def _error(self, detail: str) -> None:
        """A problem the call survives (a GPT-Live error event, an orchestrator failure)."""
        log.warning("call %s error: %s", self.call_sid, detail)
        await self._status("error", detail)

    async def _fail(self, detail: str, reason: str = "failed") -> None:
        """The transport cannot go on: error status with transport failed, then the call ends."""
        log.warning("call %s failed: %s", self.call_sid, detail)
        state.mark_failed(self.call_sid)
        await self._status("error", detail, transport="failed")
        self._request_end(reason)

    def provider_disconnected(self, status: str) -> None:
        """A signed terminal callback can precede or replace the final stop frame."""
        self._stopping = True
        self._accepting_media = False
        self._withhold = True
        self._request_end(status)

    def _request_end(self, reason: str) -> None:
        if not self._end.is_set():
            self.end_reason = reason
            self._end.set()

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._side.add(task)
        task.add_done_callback(self._side.discard)
        return task

    def _start_task(self, name: str, coro, ends_call: bool) -> None:
        async def guarded() -> None:
            try:
                await coro
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("bridge task %s failed for call %s", name, self.call_sid)
                await self._fail(f"bridge failed: {type(exc).__name__}")
            finally:
                if ends_call:
                    self._request_end(name)
        self._tasks[name] = asyncio.create_task(guarded())

    async def _stop_task(self, name: str) -> None:
        task = self._tasks.get(name)
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass

    # ---------- main ----------
    async def run(self) -> None:
        entry = state.get_call(self.call_sid)
        if entry is not None:
            entry.bridge_active = True
        ACTIVE[self.call_sid] = self
        self._t0 = self._now()
        try:
            orchestrator.register_call_listener(self.case_id, self.on_mode)
            self._listening = True
        except Exception:
            log.exception("could not register the mode listener for call %s", self.call_sid)
        try:
            await self._status("connecting")
            if not self.settings.openai_api_key:
                await self._fail("OPENAI_API_KEY is not set")
                return
            self._start_task("twilio", self._twilio_loop(), ends_call=True)
            self._start_task("live", self._live_main(), ends_call=True)
            self._start_task("outbox", self._outbox_worker(), ends_call=False)
            self._start_task("watchdog", self._start_watchdog(), ends_call=False)
            await self._end.wait()
        except Exception as exc:  # never end a call silently
            log.exception("bridge crashed for call %s", self.call_sid)
            await self._fail(f"bridge failed: {type(exc).__name__}")
        finally:
            await self.cleanup()

    async def _start_watchdog(self) -> None:
        try:
            await asyncio.wait_for(self.live_started.wait(), LIVE_START_TIMEOUT_S)
        except asyncio.TimeoutError:
            if not self._end.is_set():
                await self._fail(f"GPT-Live did not start within {LIVE_START_TIMEOUT_S:g} s")
            return

        # Twilio can keep delivering silence frames indefinitely. Only observed caller speech
        # resets the timer. Never speak over a recording or restart a closed interaction.
        reminded = None
        while not self._end.is_set() and self._investigating:
            last = self._caller_activity
            delay = SILENCE_END_S if last == reminded else SILENCE_PROMPT_S
            await asyncio.sleep(max(0, last + delay - self._now()))
            if self._end.is_set() or not self._investigating or self._stopping:
                return
            if last != self._caller_activity:
                continue
            if self._now() - last >= SILENCE_END_S:
                self.provider_disconnected("caller_silence")
                return
            reminded = last
            if (self.mode in {"neutral", "clarification", "persona"} and not self._withhold
                    and not self.tracker.playing() and not self._live_lock.locked()
                    and not orchestrator.assistance_pending(self.case_id)):
                await self._send_live(lp.commentary_append(modes.SILENCE_COMMENTARY, self._event_id("silence")))

    async def cleanup(self, tw: Optional[asyncio.Task] = None, lv: Optional[asyncio.Task] = None) -> None:
        """Deterministic, idempotent shutdown (runs once even if stop, socket close and the status callback all
        fire, V-08). tw and lv are accepted for older callers and ignored."""
        if self._cleaned:
            return
        self._cleaned = True
        self._closing = True
        self._accepting_media = False
        self._request_end("cleanup")
        if self._twilio_error is not None:
            await self._settle_twilio_error()
        await self._status("disconnecting")
        await self._stop_task("twilio")
        await self._stop_task("watchdog")
        await self._stop_task("grace")
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()
        if self._settle_handle is not None:
            self._settle_handle.cancel()
            self._settle_handle = None
        if not self._audio_ready:
            self.prestart.discard()
        if (self.live is not None and self.live_started.is_set() and not self.live_closed.is_set()
                and not self._live_dead):
            self._close_sent = await self._send_live(lp.session_close())
            if self._close_sent:
                try:  # transcript deltas that arrive before session.closed are still collected
                    await asyncio.wait_for(self.live_closed.wait(), CLOSE_WAIT_S)
                except asyncio.TimeoutError:
                    log.info("call %s: no session.closed within %.1f s", self.call_sid, CLOSE_WAIT_S)
        await self._stop_task("live")
        await self._close_live()
        for speaker in ("caller", "persona"):
            await self._commit(self._take_line(speaker))
        for resp in self.tracker.finalize(self._now()):
            self._playback_event(resp)
        self._outbox_closed = True
        self._outbox_wake.set()
        late = await self._drain_outbox()
        if self._side:
            await asyncio.wait(set(self._side), timeout=SIDE_TASK_WAIT_S)
            for task in list(self._side):
                task.cancel()
        if self._listening:
            try:
                orchestrator.unregister_call_listener(self.case_id, self.on_mode)
            except Exception:
                log.exception("could not unregister the mode listener for call %s", self.call_sid)
            self._listening = False
        await self._record_usage()
        try:
            async with asyncio.timeout(SEND_TIMEOUT_S):
                await self.twilio.close()
        except Exception:
            pass
        metrics = self.metrics()
        log.info("call %s ended: %s", self.call_sid, json.dumps(metrics, sort_keys=True))
        await state.finish_call(self.call_sid, metrics)  # end_call seals the call
        if late:
            await self._hand_over_late(late)
        entry = state.get_call(self.call_sid)
        if entry is not None:
            entry.bridge_active = False
        ACTIVE.pop(self.call_sid, None)

    async def _close_live(self) -> None:
        if self.live is None:
            return
        try:
            async with asyncio.timeout(SEND_TIMEOUT_S):
                await self.live.close()
        except Exception:  # a peer that stopped reading never completes the closing handshake
            self._abort_live()

    async def _drain_outbox(self) -> list[_Line]:
        """Wait at most SIDE_TASK_WAIT_S for the outbox worker. A line already inside handle_call_transcript is never
        cancelled (that would lose it): it keeps running and end_call waits for it. Lines still queued are set aside
        and returned for _hand_over_late."""
        outbox = self._tasks.get("outbox")
        if outbox is not None and not outbox.done():
            done, _ = await asyncio.wait({outbox}, timeout=SIDE_TASK_WAIT_S)
            if not done:
                self.lines_running_at_end = 1
                _linger(outbox)
        late = list(self._outbox)
        self._outbox.clear()
        self.lines_late = len(late)
        if self.lines_running_at_end or late:
            log.warning("call %s: orchestrator still busy after %.1f s: %d line(s) left running, %d line(s) to be "
                        "stored late", self.call_sid, SIDE_TASK_WAIT_S, self.lines_running_at_end, len(late))
        return late

    async def _hand_over_late(self, lines: list[_Line]) -> None:
        """Lines the orchestrator had no time for before hang-up. finish_call has run end_call, which sealed the call,
        so handle_call_transcript stores each line masked and flagged late and judges none of them (no detection,
        extraction or batch). The wait is bounded; the work is never cancelled."""
        async def send_all() -> None:
            for line in lines:
                delivery = delivery_for(line.responses) if line.speaker == "persona" else None
                try:
                    await orchestrator.handle_call_transcript(
                        self.case_id, line.speaker, line.text, True, start_ms=line.start_ms, end_ms=line.end_ms,
                        delivery=delivery)
                except Exception as exc:
                    log.warning("late line failed for call %s: %s", self.call_sid, type(exc).__name__)
        task = asyncio.create_task(send_all())
        _linger(task)
        await asyncio.wait({task}, timeout=SIDE_TASK_WAIT_S)

    # ---------- Twilio -> GPT-Live ----------
    async def _twilio_loop(self) -> None:
        while True:
            try:
                raw = await self.twilio.receive_text()
            except (WebSocketDisconnect, RuntimeError):
                self._twilio_gone = True
                self._request_end("twilio_disconnect")
                return
            except KeyError:  # a binary frame: Starlette's receive_text finds no "text"
                self._malformed()
                continue
            try:
                msg = json.loads(raw)
            except (ValueError, TypeError):  # TypeError: a binary frame whose "text" is None
                msg = None
            if not isinstance(msg, dict):
                self._malformed()
                continue
            event = msg.get("event")
            if msg.get("streamSid", self.stream_sid) != self.stream_sid:
                self._malformed()
                continue
            if event == "media":
                payload = lp.twilio_media_payload(msg)
                if payload is None:
                    self._malformed()
                elif payload:
                    await self._on_media(payload)
            elif event == "mark":
                name = lp.twilio_mark_name(msg)
                if name is None:
                    self._malformed()
                else:
                    self._on_mark(name)
            elif event == "stop":
                self._stopping = True
                self._request_end("twilio_stop")
                return
            elif event == "dtmf":
                self.dtmf_events += 1

    def _malformed(self) -> None:
        """A frame that does not parse as a Twilio message: ignored and counted, never a reason to end the call."""
        self.twilio_malformed += 1
        if self.twilio_malformed == 1:
            log.warning("call %s: ignoring a malformed Twilio frame (further ones are only counted)", self.call_sid)

    async def _on_media(self, payload: str) -> None:
        if not payload or not self._accepting_media:
            return
        if self.vad is not None and self.vad.feed(lp.b64_decode(payload)):
            await self._on_vad_speech()
        if not self._audio_ready:  # docs: no audio before session.started; keep it, bounded, for the flush
            self.prestart.append(payload)
            return
        if await self._send_live(lp.input_audio_append(payload)):
            self.audio_in_bytes += lp.b64_len(payload)

    def _on_mark(self, name: str) -> None:
        resp = self.tracker.ack(name, self._now())
        if resp is not None:
            self._playback_event(resp)
        else:
            self._schedule_settle()

    async def _on_vad_speech(self) -> None:
        self._caller_activity = self._now()
        resp = self.tracker.playing()
        if resp is None:
            return
        onset = self._now() - self.vad.min_speech_ms / 1000 if self.vad else self._now()
        if resp.caller_first_at is None:
            resp.caller_first_at = max(onset, resp.first_sent_at or onset)
        await self._clear("barge_in")

    # ---------- GPT-Live ----------
    async def _live_main(self) -> None:
        try:
            self.live = await websockets.connect(
                lp.LIVE_URL, additional_headers=lp.headers(self.settings.openai_api_key),
                user_agent_header=lp.USER_AGENT, open_timeout=LIVE_CONNECT_TIMEOUT_S)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)  # e.g. 401/403: no GPT-Live access
            await self._fail(f"GPT-Live connect failed: {type(exc).__name__}" + (f" HTTP {code}" if code else ""))
            return
        if self._closing:
            return
        await self._send_live(lp.session_start(self.settings.live_model, modes.NEUTRAL_INSTRUCTIONS))
        await self._live_loop()
        if not self._closing and not self._stopping and not self._end.is_set():
            await self._fail(f"GPT-Live session ended ({self.close_reason or 'connection closed'})")

    async def _live_loop(self) -> None:
        try:
            async for raw in self.live:
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                kind = ev.get("type")
                if not isinstance(kind, str):
                    continue
                if not self.live_started.is_set():
                    if kind == lp.SESSION_STARTED:
                        if not lp.compatible_session(ev.get("session")):
                            await self._fail("GPT-Live session or audio format is incompatible")
                            return
                    elif kind == lp.ERROR:
                        await self._fail(f"GPT-Live startup rejected: {lp.error_category(ev)}")
                        return
                    elif kind != lp.SESSION_CLOSED:
                        continue  # No playback or transcript work before session confirmation.
                if kind == lp.SESSION_STARTED:
                    await self._on_started(ev)
                elif kind == lp.OUTPUT_AUDIO_DELTA:
                    await self._on_audio(ev.get("delta"))
                elif kind == lp.INPUT_TRANSCRIPT_DELTA:
                    await self._on_transcript("caller", ev)
                elif kind == lp.OUTPUT_TRANSCRIPT_DELTA:
                    await self._on_transcript("persona", ev)
                elif kind in lp.SPEECH_STARTED_EVENTS:
                    self._caller_activity = self._now()
                    await self._clear("barge_in")
                elif kind == lp.USAGE_UPDATED:
                    self._usage_seconds = lp.usage_seconds(ev) or self._usage_seconds
                elif kind == lp.SESSION_CLOSED:
                    reason = ev.get("reason")
                    self.close_reason = reason if isinstance(reason, str) and reason in lp.CLOSE_REASONS else "unknown"
                    self._closed_received = True
                    sec = lp.usage_seconds(ev)
                    if sec is not None:
                        self._usage_seconds = sec
                    return
                elif kind == lp.ERROR:
                    await self._error(f"GPT-Live error: {lp.error_category(ev)}")
        except websockets.ConnectionClosed:
            return
        finally:
            self.live_closed.set()

    async def _on_started(self, ev: dict) -> None:
        if self.live_started.is_set():
            return
        self._started_at = self._now()
        self._caller_activity = self._started_at
        self.live_started.set()
        if not self._accepting_media:
            return
        await self._status("live")
        # Caller audio that arrived early goes first, in order, exactly once. Frames that arrive during the flush
        # join the same buffer; the flag flips only when it is empty, with no await in between. A stop during the
        # flush ends it: cleanup discards what is left, and nothing follows session.close.
        while self._accepting_media:
            payload = self.prestart.pop()
            if payload is None:
                break
            n = lp.b64_len(payload)
            if await self._send_live(lp.input_audio_append(payload)):
                self.flushed_bytes += n
                self.audio_in_bytes += n
            else:
                self.prestart.dropped_bytes += n
        if not self._accepting_media:
            return
        self.prestart.close()
        self._audio_ready = True
        # Greeting, as in Twilio's GPT-Live tutorial: a verbatim first line, then commentary to speak now.
        for build, text in ((lp.instructions_append, modes.GREETING_INSTRUCTION),
                            (lp.commentary_append, modes.GREETING_COMMENTARY)):
            if self._closing:
                return
            await self._send_live(build(text, self._event_id("greeting")))
        if self._closing:
            return
        plan = self._pending_plan
        self._pending_plan = None
        if plan is None:
            try:
                current = orchestrator.current_mode(self.case_id)
            except Exception:
                current = "neutral"
            if current != "neutral" and current != self.mode:
                plan = self._set_mode(current)
        if plan is not None:
            await self._apply_plan(plan, self._mode_seq)

    async def _on_audio(self, payload: Any) -> None:
        if not isinstance(payload, str) or not payload or not lp.is_b64(payload):
            return
        n = lp.b64_len(payload)
        self.audio_out_bytes += n
        if self._closing:
            self.after_close_bytes += n
            return
        if self._withhold:
            if self.mode == "assistance":
                self._drain_until = self._now() + RESPONSE_GAP_S
            self.withheld_bytes += n
            return
        if self._twilio_gone:  # it can never reach the caller; playback tracking has stopped
            self.unsent_bytes += n
            unsent = self._unsent_audio()
            unsent.last_audio_at = self._now()
            if self._utt["persona"].parts:
                self._utt["persona"].add(unsent)
            return
        now = self._now()
        if self._first_audio_at is None:
            self._first_audio_at = now
        resp, name, settled = self.tracker.add_audio(n, now)
        for old in settled:
            self._playback_event(old)
        if resp.marks_sent == 1:
            self._on_new_response(resp, now)
        if self._utt["persona"].parts:
            self._utt["persona"].add(resp)
        if await self._send_twilio(lp.twilio_media(self.stream_sid, payload)):
            await self._send_twilio(lp.twilio_mark(self.stream_sid, name))

    def _unsent_audio(self) -> Response:
        """A stand-in response, always unknown, for output audio that never went to Twilio: a persona line that
        overlaps it is never delivered as played."""
        if self._unsent is None:
            self._unsent = Response(seq=0, state="unknown")
            self._unsent.done.set()
        return self._unsent

    def _on_new_response(self, resp: Response, now: float) -> None:
        self._release_held_caller()  # the persona answers: the caller line it answers is stored first
        caller_at = self._last_caller_at
        if caller_at is not None and caller_at != self._turn_caller_at:
            ms = int((now - caller_at) * 1000)
            self.turn_latencies.append(ms)
            if self.first_response_latency_ms is None:
                self.first_response_latency_ms = ms
            self._turn_caller_at = caller_at
        self._playback_event(resp)

    def _playback_event(self, resp: Response) -> None:
        if resp.state in self.outcomes:
            self.outcomes[resp.state] += 1
        self._spawn(state.emit("persona.playback", self.case_id, {"call_sid": self.call_sid, **resp.event()}))

    def _schedule_settle(self) -> None:
        due = self.tracker.needs_settle_check()
        if due is None or self._closing:
            return
        if self._settle_handle is not None:
            self._settle_handle.cancel()
        loop = asyncio.get_running_loop()
        self._settle_handle = loop.call_later(max(0.0, due - loop.time()) + 0.01, self._settle_tick)

    def _settle_tick(self) -> None:
        self._settle_handle = None
        resp = self.tracker.settle_due(self._now())
        if resp is not None:
            self._playback_event(resp)
        else:
            self._schedule_settle()

    async def _clear(self, reason: str) -> None:
        """Drop the audio Twilio still holds, at most once per playing response."""
        if self._twilio_gone:
            return  # no clear reaches Twilio any more; playback tracking has stopped
        now = self._now()
        cut = self.tracker.clear(reason, now)
        if not cut:
            return
        if not await self._send_twilio(lp.twilio_clear(self.stream_sid)):
            self.tracker.clear_failed(cut, self._now())  # the audio may have played or not: unknown
        elif reason == "barge_in":
            first = [r.caller_first_at for r in cut if r.caller_first_at is not None]
            if first:
                self.interruption_latencies.append(int((self._now() - min(first)) * 1000))
        for resp in cut:
            self._playback_event(resp)

    def _hold_word(self) -> None:
        """The caller's last word may still be growing ("Ac" before "cha"): judge it after WORD_HOLD_S with no new
        caller delta. Every delta restarts the hold."""
        old = self._timers.pop("word", None)
        if old is not None:
            old.cancel()
        if self.tracker.word_pending() and not self._closing:
            self._timers["word"] = self._spawn(self._word_timer())

    async def _word_timer(self) -> None:
        try:
            await asyncio.sleep(WORD_HOLD_S)
        except asyncio.CancelledError:
            return
        if self._timers.get("word") is asyncio.current_task():
            del self._timers["word"]
        if not self._closing and self.tracker.caller_pause() is not None:
            await self._clear("barge_in")

    # ---------- conversation modes (orchestrator listener) ----------
    def _set_mode(self, mode: str, reason: str = "") -> Optional[modes.ModePlan]:
        plan = modes.plan_for(mode, synthetic=self.settings.app_mode == "synthetic_demo", reason=reason)
        if plan is None:
            return None
        self._mode_seq += 1
        self.mode = mode
        self._withhold = plan.withhold_output or mode == "assistance"
        if mode == "assistance":
            self._drain_until = self._now() + RESPONSE_GAP_S
        return plan

    async def on_mode(self, mode: str, reason_code: str) -> None:
        """orchestrator listener: called after a committed conversation-mode change. Returns quickly: the
        instructions go out from a bridge task, in order, and a newer mode supersedes one not yet sent."""
        if self._cleaned or self.mode == "closed":
            return
        plan = self._set_mode(mode, reason_code)
        if plan is None:
            log.info("call %s: ignoring unknown mode %r", self.call_sid, mode)
            return
        log.info("call %s mode -> %s (%s)", self.call_sid, mode, reason_code)
        if plan.stop_investigation:  # what was said before the decision still goes to the orchestrator
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()
            for speaker in ("caller", "persona"):
                line = self._take_line(speaker)
                if self._enqueue(line):
                    self._spawn(self._emit_final(line))
            self._investigating = False
        if plan.end_stream and plan.withhold_output:
            # Explicit withdrawal has no goodbye to wait for. Cut both audio
            # directions now, even if the provider is still starting up.
            self._stopping = True
            self._accepting_media = False
            self.prestart.discard()
            self._spawn(self._clear("mode_" + mode))
            self._request_end(reason_code)
            return
        if not self.live_started.is_set():
            self._pending_plan = plan
            if plan.clear_playback:
                self._spawn(self._clear("mode_" + mode))
            return
        self._spawn(self._apply_plan(plan, self._mode_seq))

    async def _apply_plan(self, plan: modes.ModePlan, seq: int) -> None:
        async with self._mode_lock:
            if seq != self._mode_seq or self._closing:
                return  # superseded by a newer mode, or the call is ending
            if plan.clear_playback:
                await self._clear("mode_" + plan.mode)
            for kind, content in plan.steps:
                if kind == "commentary" and plan.mode == "assistance":
                    # GPT-Live has no response IDs or cancel event. Clear buffered media, drop the
                    # old response through its quiet gap, then request the reviewed guidance.
                    while self._now() < self._drain_until and seq == self._mode_seq and not self._closing:
                        await asyncio.sleep(self._drain_until - self._now())
                    if seq != self._mode_seq or self._closing:
                        return
                    self._withhold = False
                build = lp.instructions_append if kind == "instructions" else lp.commentary_append
                await self._send_live(build(content, self._event_id("mode")))
            if plan.end_stream and "grace" not in self._tasks:
                self._start_task("grace", self._closed_grace(), ends_call=False)

    async def _closed_grace(self) -> None:
        """After "closed": let the goodbye play, then end the stream (Twilio runs no further TwiML, so the call ends).
        Ends as soon as a response that started after this point has played, or after CLOSED_GRACE_S."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + CLOSED_GRACE_S
        before = self.tracker.current.seq if self.tracker.current else 0
        while loop.time() < deadline:
            await asyncio.sleep(0.05)
            cur = self.tracker.current
            if cur is not None and cur.seq > before and cur.state == "played" and not self.tracker.pending_marks:
                break
        self._request_end("closed")

    # ---------- transcripts, captions and the utterance grouper ----------
    async def _on_transcript(self, speaker: str, ev: dict) -> None:
        delta = ev.get("delta")
        if not isinstance(delta, str) or not delta:
            return
        # GPT-Live sends deltas, not completed utterances. Deduplicate
        # a replay by the event ID only. Identical words may be intentional.
        event_id = ev.get("event_id")
        if isinstance(event_id, str) and event_id:
            if event_id in self._transcript_ids:
                return
            if len(self._transcript_ids) >= 1024:
                self._transcript_ids.pop(next(iter(self._transcript_ids)))
            self._transcript_ids[event_id] = None
        now = self._now()
        if self._closing:
            self.late_deltas += 1
        if not self._investigating or (speaker == "persona" and self.mode == "assistance" and self._withhold):
            self.deltas_withheld += 1
            return
        utt = self._utt[speaker]
        if speaker == "persona" and not utt.parts:
            self._release_held_caller()  # the persona starts answering: the caller line goes first
        if not utt.parts:
            utt.start_ms = _int_ms(ev.get("start_ms"))
            utt.first_at = now
        utt.parts.append(delta)
        utt.chars += len(delta)
        end_ms = _int_ms(ev.get("end_ms"))
        if end_ms is not None:
            utt.end_ms = end_ms
        if speaker == "caller":
            if delta.strip():
                self._caller_activity = now
            self._last_caller_at = now
            if not self._closing:  # whitespace deltas too: they complete a held word
                if self.tracker.caller_speech(delta, now, evidence_at=utt.first_at) is not None:
                    await self._clear("barge_in")
                self._hold_word()
        else:
            cur = self.tracker.current
            if cur is not None and cur.state != "generated" and now - cur.last_audio_at <= RESPONSE_GAP_S:
                utt.add(cur)
            if self._unsent is not None and now - self._unsent.last_audio_at <= RESPONSE_GAP_S:
                utt.add(self._unsent)
        caption = utt.caption.feed(delta)
        if caption:
            await state.emit("transcript.partial", self.case_id, {
                "call_sid": self.call_sid, "speaker": speaker, "delta": caption, "text": utt.caption.shown})
        if utt.chars >= MAX_UTTERANCE_CHARS:
            timer = self._timers.pop(speaker, None)
            if timer is not None:
                timer.cancel()
            await self._commit(self._take_line(speaker))
            return
        old = self._timers.pop(speaker, None)
        if old is not None:
            old.cancel()
        utt.held = False  # the line goes on: a new timer decides whether it waits again
        if not self._closing:
            self._timers[speaker] = self._spawn(self._utterance_timer(speaker))

    async def _utterance_timer(self, speaker: str) -> None:
        utt: Optional[_Utterance] = None
        try:
            await asyncio.sleep(self.pause_s)
            utt = self._utt[speaker]
            parts = utt.parts
            if speaker == "caller" and awaits_secret_word("".join(parts)):
                # "482913" ... "that is the OTP": a little longer, so the naming lands in the same line and the
                # code is masked before the line is stored. The pause ends a word, as closing the line would. Only
                # a line that ends in a bare code waits, and the persona starting to answer ends the wait.
                if parts and not parts[-1][-1:].isspace():
                    parts.append(" ")
                utt.held = True
                await asyncio.sleep(self.pause_s * (CODE_PAUSE_FACTOR - 1))
        except asyncio.CancelledError:
            if utt is not None:
                utt.held = False
            return
        if self._timers.get(speaker) is asyncio.current_task():
            del self._timers[speaker]  # from here on a new delta starts a new timer instead of cancelling us
        await self._commit(self._take_line(speaker))

    def _release_held_caller(self) -> None:
        """Close a caller line held for a code's name now that the persona starts a new response, so the line is
        stored and judged before the persona line that answers it. Synchronous, so it is queued first."""
        if not self._utt["caller"].held:
            return
        timer = self._timers.pop("caller", None)
        if timer is not None:
            timer.cancel()
        line = self._take_line("caller")
        if self._enqueue(line):
            self._spawn(self._emit_final(line))

    def _take_line(self, speaker: str) -> Optional[_Line]:
        utt = self._utt[speaker]
        self._utt[speaker] = _Utterance(secrets=utt.secrets)
        text = "".join(utt.parts).strip()
        if not text:
            return None
        # OTPs and PINs are masked here, before the line is stored or reaches a model, with the speaker's previous
        # line as context: "my OTP is" ... pause ... "4 8 2 9 1 3" closes as two lines
        text = utt.secrets.redact(text, utt.first_at, self._now())
        return _Line(speaker, text, utt.start_ms, utt.end_ms, list(utt.responses))

    async def _commit(self, line: Optional[_Line]) -> None:
        if self._enqueue(line):
            await self._emit_final(line)

    def _enqueue(self, line: Optional[_Line]) -> bool:
        """Queue a closed line for the orchestrator. Synchronous, so shutdown never misses a line. False when the
        line is withheld (the case was closed mid-call)."""
        if line is None:
            return False
        if not self._investigating:
            self.lines_withheld += 1
            return False
        if len(self._outbox) >= OUTBOX_MAX:
            self.lines_dropped += 1
            log.warning("call %s: outbox full, dropped a %s line", self.call_sid, line.speaker)
        else:
            self._outbox.append(line)
            self.outbox_peak = max(self.outbox_peak, len(self._outbox))
            self._outbox_wake.set()
        return True

    async def _emit_final(self, line: _Line) -> None:
        from app.persona.safety import redact_secrets
        await state.emit("transcript.final", self.case_id, {  # stored: OTPs and PINs are masked first
            "call_sid": self.call_sid, "speaker": line.speaker, "text": redact_secrets(line.text)[0],
            "start_ms": line.start_ms, "end_ms": line.end_ms})

    # ---------- orchestrator outbox ----------
    async def _outbox_worker(self) -> None:
        while True:
            if not self._outbox:
                if self._outbox_closed:
                    return
                self._outbox_wake.clear()
                await self._outbox_wake.wait()
                continue
            line = self._outbox.popleft()
            await self._submit(line)

    async def _delivery(self, line: _Line) -> str:
        """Wait (bounded) until every response this persona line overlapped has a known playback outcome."""
        pending = [r for r in line.responses if not r.terminal]
        if pending:
            left_s = sum(max(0.0, r.audio_ms_sent - r.audio_ms_acked) for r in pending) / 1000
            timeout = min(MAX_SETTLE_S, left_s + RESPONSE_GAP_S + SETTLE_GRACE_S)
            try:
                await asyncio.wait_for(asyncio.gather(*(r.done.wait() for r in pending)), timeout)
            except asyncio.TimeoutError:
                pass
        return delivery_for(line.responses)

    async def _submit(self, line: _Line) -> None:
        delivery = await self._delivery(line) if line.speaker == "persona" else None
        try:
            nudge = await orchestrator.handle_call_transcript(
                self.case_id, line.speaker, line.text, True, start_ms=line.start_ms, end_ms=line.end_ms,
                delivery=delivery)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.lines_failed += 1
            log.warning("handle_call_transcript failed for call %s: %s", self.call_sid, type(exc).__name__)
            if not self._orch_error_reported:
                self._orch_error_reported = True
                await self._error(f"orchestrator failed: {type(exc).__name__}")
            return
        if line.speaker == "caller" or delivery == "played":
            get_runtime().channels.call(self.call_sid, "speech" if line.speaker == "caller" else "response")
        self.lines_submitted += 1
        if nudge and isinstance(nudge, str) and not self._closing and self._investigating:
            await self._send_live(lp.instructions_append(nudge, self._event_id("nudge")))

    # ---------- usage and metrics ----------
    async def _record_usage(self) -> None:
        if not self.live_started.is_set():
            return
        from app.usage import record_usage
        model = self.settings.live_model
        sec = self._usage_seconds
        await record_usage(case_id=self.case_id, provider="openai", model=model, operation="live_session",
                           duration_ms=int(round(sec * 1000)) if sec is not None else None,
                           measurement="actual" if sec is not None else "unavailable")
        if self.audio_in_bytes or self.audio_out_bytes:  # our own frame counts, never presented as provider usage
            await record_usage(case_id=self.case_id, provider="openai", model=model, operation="live_session",
                               audio_input_seconds=round(self.audio_in_bytes / 8000, 2),
                               audio_output_seconds=round(self.audio_out_bytes / 8000, 2), measurement="estimated")

    def metrics(self) -> dict:
        """Numbers only: no transcript text, no phone numbers."""
        def ms(at: Optional[float]) -> Optional[int]:
            return None if at is None else int((at - self._t0) * 1000)
        per_ms = lp.MULAW_BYTES_PER_MS
        return {
            "end_reason": self.end_reason,
            "mode": self.mode,
            "duration_ms": ms(self._now()),
            "session_start_ms": ms(self._started_at),
            "greeting_latency_ms": ms(self._first_audio_at),
            "first_response_latency_ms": self.first_response_latency_ms,
            "turn_latency_ms": _summary(self.turn_latencies),
            "interruption_latency_ms": _summary(self.interruption_latencies),
            "audio_in_ms": self.audio_in_bytes // per_ms,
            "audio_out_ms": self.audio_out_bytes // per_ms,
            "audio_withheld_ms": self.withheld_bytes // per_ms,
            "audio_after_close_ms": self.after_close_bytes // per_ms,
            "audio_unsent_ms": self.unsent_bytes // per_ms,
            "prestart_buffered_ms": self.prestart.buffered_ms,
            "prestart_flushed_ms": self.flushed_bytes // per_ms,
            "prestart_dropped_ms": self.prestart.dropped_ms,
            "responses": dict(self.outcomes, total=self.tracker.started),
            "marks_sent": self.tracker.marks_sent,
            "clears_sent": self.tracker.clears,
            "vad_triggers": self.vad.triggers if self.vad else None,
            "twilio_malformed": self.twilio_malformed,
            "send_timeouts": self.send_timeouts,
            "twilio_send_errors": self.twilio_send_errors,
            "transcript": {
                "closed_cleanly": self._closed_received,
                "close_sent": self._close_sent,
                "late_deltas": self.late_deltas,
                "lines_submitted": self.lines_submitted,
                "lines_failed": self.lines_failed,
                "lines_dropped": self.lines_dropped,
                "lines_late": self.lines_late,
                "lines_running_at_end": self.lines_running_at_end,
                "lines_withheld_after_close": self.lines_withheld,
                "deltas_withheld_after_close": self.deltas_withheld,
                "outbox_peak": self.outbox_peak,
            },
        }


async def _wait_for_start(ws: Any) -> Optional[dict]:
    """Read Twilio messages until "start" (after "connected"). None on stop, disconnect, timeout or a start message
    without a start object. Frames that are not JSON objects are skipped."""
    async def _read() -> Optional[dict]:
        while True:
            try:
                msg = json.loads(await ws.receive_text())
            except (ValueError, TypeError, KeyError):
                continue
            if not isinstance(msg, dict):
                continue
            event = msg.get("event")
            if event == "start":
                start = msg.get("start")
                return start if isinstance(start, dict) else None
            if event == "stop":
                return None
    try:
        return await asyncio.wait_for(_read(), START_WAIT_S)
    except (asyncio.TimeoutError, WebSocketDisconnect, ValueError, RuntimeError, AttributeError):
        return None


async def handle_stream(ws: Any) -> Optional[CallBridge]:
    await ws.accept()
    start = await _wait_for_start(ws)
    if start is None:
        await _close_quietly(ws, POLICY_VIOLATION)
        return None
    def text(value: Any) -> str:
        return value if isinstance(value, str) else ""
    stream_sid = text(start.get("streamSid"))
    call_sid = text(start.get("callSid"))
    params = start.get("customParameters")
    token = text(params.get("token")) if isinstance(params, dict) else ""
    entry = state.get_call(call_sid)
    settings = get_runtime().settings
    fmt = start.get("mediaFormat")
    if (not stream_sid or entry is None or entry.ended or entry.bridge_active
            or (entry.stream_sid and entry.stream_sid != stream_sid)
            or (settings.twilio_account_sid and start.get("accountSid") != settings.twilio_account_sid)
            or (fmt is not None and not lp.is_twilio_format(fmt))
            or not state.consume_token(token, call_sid) or params.get("case_id") != entry.case_id):
        log.warning("stream rejected: invalid association, format or token")
        await _close_quietly(ws, POLICY_VIOLATION)
        return None
    entry.stream_sid = stream_sid
    bridge = CallBridge(ws, stream_sid, call_sid, entry.case_id, settings)
    await bridge.run()
    return bridge


async def _close_quietly(ws: Any, code: int) -> None:
    try:
        await ws.close(code=code)
    except Exception:
        pass


@router.websocket("/voice/stream")
async def voice_stream(websocket: WebSocket) -> None:
    settings = get_runtime().settings
    signature = websocket.headers.get("x-twilio-signature", "")
    if (not settings.uses_stream or settings.app_mode == "synthetic_demo" or not settings.twilio_auth_token
            or not settings.public_base_url or not signature or websocket.url.query):
        await websocket.close(code=POLICY_VIOLATION)
        return
    # The upgrade is an HTTP GET on the configured public stream URL.
    # Twilio documents a trailing slash variation on WebSocket handshakes.
    endpoint = settings.public_base_url + "/voice/stream"
    validator = RequestValidator(settings.twilio_auth_token)
    urls = (endpoint, "wss://" + endpoint.split("://", 1)[-1])
    if not any(validator.validate(url + suffix, {}, signature) for url in urls for suffix in ("", "/")):
        await websocket.close(code=POLICY_VIOLATION)
        return
    await handle_stream(websocket)
