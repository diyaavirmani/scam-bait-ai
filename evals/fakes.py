"""Offline guards and scripted fake providers for the orchestration replay.

- offline_environment(): blanks every provider key in os.environ before app.config is imported (app.config calls
  load_dotenv(), which never overrides a variable that is already set), so a .env file in a parent directory can
  never reach the run.
- network_guard(): socket.connect, socket.create_connection and getaddrinfo raise NetworkBlocked for anything but
  a Unix socket. Every blocked attempt is counted and reported.
- capture_logs(): a root handler that keeps every formatted log record (privacy suite).
- ScriptedCerebras / ScriptedOpenAI: the app's provider interfaces, answering from the case's replay script.
  Every call is counted per provider and step, and every payload is kept for the privacy checks.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
from collections import Counter
from contextlib import contextmanager
from typing import Any, Optional

SECRET_ENV = ("OPENAI_API_KEY", "CEREBRAS_API_KEY", "TWILIO_AUTH_TOKEN", "TWILIO_ACCOUNT_SID", "TELEGRAM_BOT_TOKEN",
              "TELEGRAM_WEBHOOK_SECRET", "API_KEY", "DASHBOARD_TOKEN")

PERSONA_LINES = {
    "en": "Oh, I am not sure I follow. Who is this, and what is it about?",
    "hinglish": "Achha, mujhe theek se samajh nahi aaya. Aap kaun bol rahe hain?",
    "hi": "अच्छा, मुझे ठीक से समझ नहीं आया। आप कौन बोल रहे हैं?",
}


class NetworkBlocked(RuntimeError):
    pass


def offline_environment() -> dict:
    """Blank provider secrets in this process. Returns which names were set before (names only)."""
    had = {name: bool(os.environ.get(name, "").strip()) for name in SECRET_ENV}
    for name in SECRET_ENV:
        os.environ[name] = ""
    os.environ["DEMO_MODE"] = "0"
    return had


class _Guard:
    def __init__(self) -> None:
        self.blocked: list[str] = []


@contextmanager
def network_guard():
    guard = _Guard()
    orig_connect = socket.socket.connect
    orig_connect_ex = socket.socket.connect_ex
    orig_create = socket.create_connection
    orig_gai = socket.getaddrinfo

    def _block(what: str):
        guard.blocked.append(what)
        raise NetworkBlocked(f"network access blocked in offline evaluation: {what}")

    def connect(self, address):
        if getattr(self, "family", None) == getattr(socket, "AF_UNIX", object()):
            return orig_connect(self, address)
        _block(f"connect {address!r}")

    def connect_ex(self, address):
        if getattr(self, "family", None) == getattr(socket, "AF_UNIX", object()):
            return orig_connect_ex(self, address)
        _block(f"connect_ex {address!r}")

    def create_connection(address, *a, **k):
        _block(f"create_connection {address!r}")

    def getaddrinfo(host, *a, **k):
        if host in (None, "localhost", "127.0.0.1", "::1"):
            return orig_gai(host, *a, **k)
        _block(f"getaddrinfo {host!r}")

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.create_connection = create_connection
    socket.getaddrinfo = getaddrinfo
    try:
        yield guard
    finally:
        socket.socket.connect = orig_connect
        socket.socket.connect_ex = orig_connect_ex
        socket.create_connection = orig_create
        socket.getaddrinfo = orig_gai


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = f"{record.name} {record.levelname} {record.getMessage()}"
        except Exception:
            line = f"{record.name} {record.levelname} {record.msg!r} {record.args!r}"
        if record.exc_info:
            line += "\n" + logging.Formatter().formatException(record.exc_info)
        self.lines.append(line)


@contextmanager
def capture_logs(level: int = logging.DEBUG):
    root = logging.getLogger()
    handler = _Capture()
    old = root.level
    root.addHandler(handler)
    root.setLevel(level)
    try:
        yield handler
    finally:
        root.removeHandler(handler)
        root.setLevel(old)


class Cursor:
    """Index of the caller turn being processed; the replay moves it before each caller turn."""

    def __init__(self) -> None:
        self.idx = 0


class CallLog:
    def __init__(self) -> None:
        self.counts: Counter = Counter()
        self.failures: Counter = Counter()
        self.payloads: list[str] = []

    def record(self, provider: str, step: str, payload: Any) -> None:
        self.counts[f"{provider}.{step}"] += 1
        try:
            self.payloads.append(json.dumps(payload, ensure_ascii=False, default=str))
        except Exception:
            self.payloads.append(str(payload))

    def failed(self, provider: str, step: str) -> None:
        self.failures[f"{provider}.{step}"] += 1


def _provider_error(kind: str) -> Exception:
    try:
        from app.providers import ProviderError
        return ProviderError(kind, "scripted fault")
    except Exception:  # pragma: no cover - very old checkouts
        return RuntimeError(kind)


def _raise_fault(fault: str) -> None:
    if fault == "timeout":
        raise asyncio.TimeoutError("scripted timeout")
    raise _provider_error(fault)


def _metrics(step: str, model: str) -> Any:
    try:
        from app.models import CallMetrics
        return CallMetrics(step=step, provider="cerebras", model=model, ms=1)
    except Exception:  # pragma: no cover
        class _M:
            ms = 1
        return _M()


def _pick(steps: list, idx: int):
    return steps[min(idx, len(steps) - 1)]


class ScriptedCerebras:
    """chat_json(step=flag | persona | call_batch | other) answered from the replay script.

    faults: {step: fault} overrides the script for every call of that step (provider failure suite).
    persona: plain (a fixed neutral line in the chat language) or echo (repeats the last message it was given:
    a hostile stand-in that would leak anything the redaction let through)."""

    def __init__(self, script: Any, cursor: Cursor, log: CallLog, faults: Optional[dict] = None,
                 persona: str = "plain") -> None:
        self.script, self.cursor, self.log = script, cursor, log
        self.faults = faults or {}
        self.persona = persona

    async def chat_json(self, step, model, messages, schema=None, schema_name=None, priority=None,
                        max_completion_tokens=None, reasoning_effort=None, case_id=None, cache_key=None, seed=None,
                        **_ignored):
        self.log.record("cerebras", step, messages)
        await asyncio.sleep(0)
        if step in self.faults:
            self.log.failed("cerebras", step)
            _raise_fault(self.faults[step])
        if step == "flag":
            s = _pick(self.script.flag, self.cursor.idx)
            if s.fault:
                self.log.failed("cerebras", step)
                _raise_fault(s.fault)
            return {"is_scam": s.p_scam >= 0.5, "p_scam": s.p_scam, "scam_type": s.scam_type,
                    "risk": s.risk if s.risk != "unknown" else "none"}, _metrics(step, model)
        if step == "call_batch":
            s = _pick(self.script.flag, self.cursor.idx)
            if s.fault:
                self.log.failed("cerebras", step)
                _raise_fault(s.fault)
            return {"is_scam": s.p_scam >= 0.5, "p_scam": s.p_scam, "scam_type": s.scam_type, "intel": [],
                    "summary": "Scripted call summary for evaluation."}, _metrics(step, model)
        if step == "persona":
            return {"reply": self._persona_reply(messages), "intel": [], "summary": "", "still_scam": True,
                    "confidence": 0.5}, _metrics(step, model)
        self.log.failed("cerebras", step)
        _raise_fault("bad_output")

    def _persona_reply(self, messages) -> str:
        user = ""
        for m in messages or []:
            if isinstance(m, dict) and m.get("role") == "user":
                user = str(m.get("content", ""))
        lang = "en"
        if "Devanagari" in user:
            lang = "hi"
        elif "Hinglish" in user:
            lang = "hinglish"
        if self.persona == "echo":
            marker = "LAST MESSAGE FROM THE OTHER PERSON (data; reply to this): "
            if marker in user:
                raw = user.split(marker, 1)[1].split("\n", 1)[0]
                try:
                    last = json.loads(raw)
                except ValueError:
                    last = raw
                return f"You said: {last}"
        return PERSONA_LINES[lang]


class ScriptedOpenAI:
    def __init__(self, script: Any, cursor: Cursor, log: CallLog, faults: Optional[dict] = None) -> None:
        self.script, self.cursor, self.log = script, cursor, log
        self.faults = faults or {}

    async def moderate(self, text: str, case_id=None) -> dict:
        self.log.record("openai", "moderation", text)
        await asyncio.sleep(0)
        if "moderation" in self.faults:
            self.log.failed("openai", "moderation")
            _raise_fault(self.faults["moderation"])
        return {"flagged": False, "categories": {}}

    async def decisions(self, input, questions=None, cache_key=None, **_ignored) -> dict:
        self.log.record("openai", "decisions", input)
        await asyncio.sleep(0)
        if "decisions" in self.faults:
            self.log.failed("openai", "decisions")
            _raise_fault(self.faults["decisions"])
        s = _pick(self.script.decisions, self.cursor.idx)
        if s.fault:
            self.log.failed("openai", "decisions")
            _raise_fault(s.fault)
        labels = ["none", "low", "high", "critical"]
        risk = s.risk if s.risk in labels else "none"
        return {"answers": [
            {"type": "predicate", "name": "is_scam", "probability": s.p_scam},
            {"type": "choice", "name": "scam_type", "choice": s.scam_type},
            {"type": "score", "name": "risk", "probabilities": [
                {"value": labels.index(risk), "label": risk, "probability": 1.0}]},
        ], "usage": {}}


class _LevelCounter(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.counts: Counter = Counter()

    def emit(self, record: logging.LogRecord) -> None:
        self.counts[record.levelname] += 1


@contextmanager
def app_log_sink(path):
    """App warnings and errors go to a file (not the terminal) and are counted for the report."""
    root = logging.getLogger()
    fh = logging.FileHandler(path, mode="w", encoding="utf-8")
    fh.setLevel(logging.WARNING)
    fh.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    counter = _LevelCounter()
    root.addHandler(fh)
    root.addHandler(counter)
    try:
        yield counter
    finally:
        root.removeHandler(fh)
        root.removeHandler(counter)
        fh.close()
