"""Shared fakes for the v3 voice tests and scripts/sim_calls.py: a fake GPT-Live WebSocket server on 127.0.0.1 and a
fake Twilio Media Streams socket. No real network, no paid API. The GPT-Live fake speaks only documented event names
(app/voice/live_protocol.py); the Twilio fake echoes marks after a simulated playback delay and, like Twilio, sends
every pending mark back when it receives a clear."""
from __future__ import annotations

import asyncio
import base64
import json
from typing import Any, Callable, Optional

import websockets
from starlette.websockets import WebSocketDisconnect

from app.voice import live_protocol as lp


async def until(pred: Callable[[], bool], timeout: float = 3.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not pred():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


def mulaw_b64(nbytes: int, byte: int = 0xFF) -> str:
    """base64 of nbytes of one mu-law value (0xFF is silence, 0x00 and 0x80 are full scale)."""
    return base64.b64encode(bytes([byte]) * nbytes).decode()


class FakeBus:
    def __init__(self) -> None:
        self.events: list = []

    async def emit(self, event):
        self.events.append(event)
        return event

    def of(self, t: str) -> list:
        return [e for e in self.events if e.type == t]


class LiveConn:
    """One GPT-Live session on the fake server."""

    def __init__(self, server: "FakeLiveServer", ws: Any) -> None:
        self.server = server
        self.ws = ws
        self.received: list[dict] = []
        self.closed_by_server = False
        self.first_audio = asyncio.Event()
        self.close_events: Optional[list[dict]] = None  # per session; None uses the server's close_events

    async def send(self, msg: dict) -> None:
        await self.ws.send(json.dumps(msg))

    def of(self, t: str) -> list[dict]:
        return [m for m in self.received if m.get("type") == t]


class FakeLiveServer:
    """GPT-Live stand-in. Options (per server): auto_started, start_delay, answer_close, close_events (sent after
    session.close and before session.closed), close_usage, on_connect / on_audio hooks for scripted sessions."""

    def __init__(self) -> None:
        self.conns: list[LiveConn] = []
        self.auto_started = True
        self.start_delay = 0.0
        self.answer_close = True
        self.close_events: list[dict] = []
        self.close_delay = 0.0
        self.close_usage: Optional[dict] = {"seconds": 3}
        self.on_first_audio: Optional[Callable[[LiveConn, str], Any]] = None
        self.server: Any = None
        self.port = 0

    async def start(self) -> "FakeLiveServer":
        self.server = await websockets.serve(self.handler, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}"

    async def stop(self) -> None:
        self.server.close()
        await self.server.wait_closed()

    @property
    def conn(self) -> LiveConn:
        return self.conns[-1]

    async def handler(self, ws) -> None:
        conn = LiveConn(self, ws)
        conn.headers = ws.request.headers
        self.conns.append(conn)
        script: Optional[asyncio.Task] = None
        try:
            async for raw in ws:
                msg = json.loads(raw)
                conn.received.append(msg)
                kind = msg.get("type")
                if kind == lp.SESSION_START and self.auto_started:
                    if self.start_delay:
                        await asyncio.sleep(self.start_delay)
                    await conn.send({"type": "session.started", "session": {"id": f"live_{len(self.conns)}"}})
                elif kind == lp.INPUT_AUDIO_APPEND and not conn.first_audio.is_set():
                    conn.first_audio.set()
                    if self.on_first_audio is not None:
                        script = asyncio.create_task(self.on_first_audio(conn, msg["audio"]))
                elif kind == lp.SESSION_CLOSE and self.answer_close:
                    if script is not None and not script.done():
                        script.cancel()
                    for ev in (conn.close_events if conn.close_events is not None else self.close_events):
                        await conn.send(ev)
                    if self.close_delay:
                        await asyncio.sleep(self.close_delay)
                    closed = {"type": "session.closed", "reason": "close_requested"}
                    if self.close_usage is not None:
                        closed["usage"] = self.close_usage
                    await conn.send(closed)
                    conn.closed_by_server = True
                    await ws.close()
                    return
        except websockets.ConnectionClosed:
            pass
        finally:
            if script is not None and not script.done():
                script.cancel()


class FakeTwilio:
    """Stands in for the Starlette WebSocket that Twilio Media Streams opens.

    auto_ack: echo each mark ack_delay seconds after it is sent (simulated playback). On clear, every mark not yet
    echoed is sent back at once and the buffered audio is dropped, as Twilio documents."""

    def __init__(self, auto_ack: bool = False, ack_delay: float = 0.02) -> None:
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.closed: Optional[int] = None
        self.accepted = False
        self.auto_ack = auto_ack
        self.ack_delay = ack_delay
        self.stream_sid = None
        self.hold_acks = False  # keep marks pending (audio still playing) until released or cleared
        self._pending: dict[str, Optional[asyncio.TimerHandle]] = {}

    async def accept(self) -> None:
        self.accepted = True

    async def receive_text(self) -> str:
        if self.closed is not None and self.inbox.empty():
            raise WebSocketDisconnect(1000)
        item = await self.inbox.get()
        if item is None:
            raise WebSocketDisconnect(1000)
        return json.dumps(item)

    async def send_text(self, text: str) -> None:
        if self.closed is not None:
            raise RuntimeError('Cannot call "send" once a close message has been sent.')
        msg = json.loads(text)
        self.sent.append(msg)
        event = msg.get("event")
        if event == "mark" and self.auto_ack:
            name = msg["mark"]["name"]
            self.stream_sid = msg["streamSid"]
            handle = None
            if not self.hold_acks:
                handle = asyncio.get_running_loop().call_later(self.ack_delay, self._ack, name)
            self._pending[name] = handle
        elif event == "clear":
            for name, handle in list(self._pending.items()):
                if handle is not None:
                    handle.cancel()
                self._ack(name)

    def _ack(self, name: str) -> None:
        if self._pending.pop(name, "gone") == "gone":
            return
        self.push({"event": "mark", "streamSid": self.stream_sid, "mark": {"name": name}})

    def release_acks(self) -> None:
        for name, handle in list(self._pending.items()):
            if handle is None:
                self._ack(name)

    async def close(self, code: int = 1000) -> None:
        self.closed = code
        for handle in self._pending.values():
            if handle is not None:
                handle.cancel()
        self._pending.clear()
        self.inbox.put_nowait(None)

    def push(self, msg: Optional[dict]) -> None:
        self.inbox.put_nowait(msg)

    def events(self, name: str) -> list[dict]:
        return [m for m in self.sent if m.get("event") == name]


def start_messages(stream_sid: str, call_sid: str, token: str, case_id: str) -> list[dict]:
    return [
        {"event": "connected", "protocol": "Call", "version": "1.0.0"},
        {"event": "start", "sequenceNumber": "1", "streamSid": stream_sid, "start": {
            "streamSid": stream_sid, "callSid": call_sid, "accountSid": "AC_TEST", "tracks": ["inbound"],
            "customParameters": {"token": token, "case_id": case_id},
            "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}}},
    ]


def stop_message(stream_sid: str, call_sid: str) -> dict:
    return {"event": "stop", "sequenceNumber": "99", "streamSid": stream_sid,
            "stop": {"accountSid": "AC_TEST", "callSid": call_sid}}


def media_message(stream_sid: str, payload: str) -> dict:
    return {"event": "media", "streamSid": stream_sid,
            "media": {"track": "inbound", "chunk": "1", "timestamp": "5", "payload": payload}}
