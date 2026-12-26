"""Logging to stdout only, with redaction (LOG-01) and correlation fields. No per-session log files (P-01, P-02).

Redaction (app.privacy.redact_text, last 2 digits kept): credentials (Authorization headers, bearer tokens, API keys,
Twilio auth tokens, Telegram bot tokens in URLs), OTP/PIN/CVV/password values, emails and UPI IDs, phone numbers and
other long digit runs. It applies to the message and to exception and stack text. Case ids and dates are kept.

Correlation: log_context(case_id=..., channel=..., operation=...) sets fields for every record logged inside it
(contextvars, so tasks created inside inherit them); extra={"error_category": ...} or log_failure() adds the
category. Fields that are set are appended to the line as key=value.
"""
from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional

LOG_KEEP_DIGITS = 2

CORRELATION_FIELDS = ("case_id", "channel", "operation", "error_category")
ERROR_CATEGORIES = (
    "invalid_configuration", "provider_unavailable", "provider_rate_limited", "provider_timeout",
    "malformed_provider_response", "audio_protocol_failure", "database_failure", "session_cancelled",
    "session_deadline_exceeded", "classification_unavailable", "invalid_state_transition",
)
# app.providers.ProviderError.kind -> category (outage and unavailable are refined in error_category())
PROVIDER_KIND_CATEGORY = {
    "rate_limit": "provider_rate_limited",
    "rate_limit_quota": "provider_rate_limited",
    "outage": "provider_unavailable",
    "unavailable": "provider_unavailable",
    "bad_output": "malformed_provider_response",
    "bad_request": "invalid_configuration",
}

_ctx: ContextVar[dict] = ContextVar("scambait_log_context", default={})
_FIELD_VALUE_RE = re.compile(r"[^\w.:@-]")
_HTTP_AUTH_RE = re.compile(r"HTTP 40[13]\b")


def redact(text: str) -> str:
    from app.privacy import redact_text
    return redact_text(text, keep_last=LOG_KEEP_DIGITS)


def _clean(value) -> str:
    """One short token: no spaces or newlines, so a field value cannot forge another log line."""
    return _FIELD_VALUE_RE.sub("_", str(value))[:64]


@contextmanager
def log_context(**fields):
    """Correlation fields for every record logged inside the block (None values are ignored)."""
    merged = {**_ctx.get(), **{k: _clean(v) for k, v in fields.items() if k in CORRELATION_FIELDS and v is not None}}
    token = _ctx.set(merged)
    try:
        yield
    finally:
        _ctx.reset(token)


def error_category(exc: BaseException) -> str:
    """The error category of an exception. An exception may name its own with an error_category attribute
    (for example an invalid state transition raised by the orchestrator)."""
    own = getattr(exc, "error_category", None)
    if own in ERROR_CATEGORIES:
        return own
    kind = getattr(exc, "kind", None)
    if kind in PROVIDER_KIND_CATEGORY:
        text = str(exc)
        if kind == "outage" and "timeout" in text.lower():
            return "provider_timeout"
        if kind == "unavailable" and _HTTP_AUTH_RE.search(text):
            return "invalid_configuration"
        return PROVIDER_KIND_CATEGORY[kind]
    if isinstance(exc, asyncio.CancelledError):
        return "session_cancelled"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "session_deadline_exceeded"
    if isinstance(exc, sqlite3.Error):
        return "database_failure"
    if _is_socket_error(exc):
        return "audio_protocol_failure"
    return "unclassified"


def _is_socket_error(exc: BaseException) -> bool:
    try:
        from starlette.websockets import WebSocketDisconnect
        from websockets.exceptions import WebSocketException
    except ImportError:
        return False
    return isinstance(exc, (WebSocketDisconnect, WebSocketException))


def log_failure(logger: logging.Logger, exc: BaseException, message: str, *args, level: int = logging.ERROR,
                **fields) -> str:
    """Log an exception with its category and correlation fields; returns the category. The traceback is kept
    (redacted by the formatter) only at ERROR level and above."""
    category = error_category(exc)
    extra = {k: _clean(v) for k, v in fields.items() if k in CORRELATION_FIELDS and v is not None}
    extra["error_category"] = category
    logger.log(level, message + " (%s)", *args, type(exc).__name__, extra=extra,
               exc_info=exc if level >= logging.ERROR else None)
    return category


def watch_task(task: "asyncio.Task", name: str, logger: Optional[logging.Logger] = None) -> "asyncio.Task":
    """Log the exception of a background task when it ends with one (otherwise asyncio only reports it when the
    task is garbage collected)."""
    lg = logger or logging.getLogger("scambait.tasks")

    def _done(t: asyncio.Task) -> None:
        if t.cancelled():
            return
        exc = t.exception()
        if exc is not None:
            log_failure(lg, exc, "background task %s failed", name, operation=name)

    task.add_done_callback(_done)
    return task


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = None
        except Exception:
            pass
        return True


class CorrelationFilter(logging.Filter):
    """Copies the log_context() fields onto the record (explicit extra= values win)."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _ctx.get()
        for name in CORRELATION_FIELDS:
            if getattr(record, name, None) is None and name in ctx:
                setattr(record, name, ctx[name])
        return True


class RedactingFormatter(logging.Formatter):
    """Appends the correlation fields that are set and redacts exception and stack text."""

    def format(self, record: logging.LogRecord) -> str:
        parts = [f"{n}={_clean(getattr(record, n))}" for n in CORRELATION_FIELDS if getattr(record, n, None)]
        record.correlation = (" " + " ".join(parts)) if parts else ""
        return super().format(record)

    def formatException(self, ei) -> str:
        return redact(super().formatException(ei))

    def formatStack(self, stack_info: str) -> str:
        return redact(super().formatStack(stack_info))


def setup_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s%(correlation)s"))
    handler.addFilter(CorrelationFilter())
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
