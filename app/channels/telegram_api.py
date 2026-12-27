"""Minimal Telegram Bot API client (httpx). Track B, commit 12.

The bot token is part of every request URL, so it is never logged: log lines carry the method name and
the HTTP status only, errors are logged by exception type only, and the httpx request logger (which
prints full URLs at INFO) is raised to WARNING here.
"""
from __future__ import annotations

import asyncio
import logging
from time import monotonic
from typing import Any, Optional

import httpx

from app.config import BOT_USERNAME, Settings

log = logging.getLogger("scambait.telegram")
logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs full request URLs (with the token) at INFO

API_BASE = "https://api.telegram.org"
MAX_MESSAGE_CHARS = 4096  # Telegram sendMessage limit


class TelegramAPI:
    def __init__(self, token: str, client: Optional[httpx.AsyncClient] = None, timeout: float = 15.0) -> None:
        self._token = token
        self._blocked_until = 0.0
        self._client = client or httpx.AsyncClient(timeout=timeout)

    @property
    def configured(self) -> bool:
        return bool(self._token)

    async def post(self, method: str, payload: dict[str, Any]) -> tuple[str, Optional[dict]]:
        """Submit once. A timeout or an invalid success envelope cannot establish delivery."""
        if not self._token or monotonic() < self._blocked_until:
            return "failed", None
        try:
            resp = await self._client.post(f"{API_BASE}/bot{self._token}/{method}", json=payload)
        except httpx.HTTPError as exc:
            log.warning("telegram %s transport error: %s", method, type(exc).__name__)
            return "unknown", None
        try:
            parsed = resp.json()
        except ValueError:
            parsed = None
        body = parsed if isinstance(parsed, dict) else {}
        # Never log the provider description or URL. Do not resend after ambiguous outcomes.
        if resp.status_code == 429 or body.get("error_code") == 429:
            params = body.get("parameters")
            retry = params.get("retry_after") if isinstance(params, dict) else None
            seconds = retry if type(retry) is int and retry > 0 else 1
            self._blocked_until = max(self._blocked_until, monotonic() + seconds)
            log.warning("telegram %s rate limited", method)
            return "failed", body
        if 400 <= resp.status_code < 500 or body.get("ok") is False:
            log.warning("telegram %s rejected status=%s", method, resp.status_code)
            return "failed", body
        result = body.get("result")
        if (resp.status_code != 200 or body.get("ok") is not True or result is None
                or method == "sendMessage" and (not isinstance(result, dict)
                                                 or type(result.get("message_id")) is not int)):
            log.warning("telegram %s unconfirmed status=%s", method, resp.status_code)
            return "unknown", None
        return "accepted", body

    async def call(self, method: str, payload: dict[str, Any]) -> Optional[dict]:
        """Return a parsed response if available, including an explicit rejection."""
        _outcome, body = await self.post(method, payload)
        return body

    async def send_message(self, chat_id: int | str, text: str) -> Optional[dict]:
        return await self.call("sendMessage", {"chat_id": chat_id, "text": text[:MAX_MESSAGE_CHARS]})

    async def deliver_message(self, chat_id: int | str, text: str) -> str:
        """Acceptance by Telegram provides no recipient delivery or read receipt."""
        outcome, _body = await self.post("sendMessage", {"chat_id": chat_id, "text": text[:MAX_MESSAGE_CHARS]})
        return outcome

    async def send_chat_action(self, chat_id: int | str, action: str = "typing") -> Optional[dict]:
        outcome, body = await self.post("sendChatAction", {"chat_id": chat_id, "action": action})
        return body if outcome == "accepted" else None

    async def set_webhook(self, url: str, secret_token: str, drop_pending_updates: bool = False,
                          allowed_updates: Optional[list[str]] = None) -> Optional[dict]:
        """Used only by scripts/set_telegram_webhook.py."""
        return await self.call("setWebhook", {
            "url": url,
            "secret_token": secret_token,
            "drop_pending_updates": drop_pending_updates,
            "allowed_updates": allowed_updates if allowed_updates is not None else ["message"],
            "max_connections": 1,  # Ordered inbound webhooks. Model processing stays asynchronous.
        })

    async def aclose(self) -> None:
        await self._client.aclose()


async def verified_username(settings: Settings) -> str:
    """Return only a confirmed, publishable bot name. Never pass a token or a provider error to the page."""
    if not settings.is_live or settings.offline_demo or settings.demo_mode or not settings.telegram_bot_token:
        return ""
    api = TelegramAPI(settings.telegram_bot_token, timeout=4)
    try:
        async with asyncio.timeout(5):
            outcome, body = await api.post("getMe", {})
        bot = body.get("result") if outcome == "accepted" and isinstance(body, dict) else None
        if not isinstance(bot, dict) or bot.get("is_bot") is not True:
            return ""
        name = bot.get("username")
        if not isinstance(name, str) or not BOT_USERNAME.fullmatch(name):
            return ""
        expected = settings.public_telegram_username.lower()
        return name if expected in ("", "auto", name.lower()) else ""
    except (TimeoutError, httpx.HTTPError, ValueError):
        return ""
    finally:
        await api.aclose()


async def registration(settings: Settings, observations) -> dict:
    """Operator-only, bounded, read-only check. Cache failures too. Never retain URLs or error text."""
    import time
    from app.channel_health import stamp

    async with observations.check_lock:
        now = time.time()
        cached = observations.registration
        if cached and now - cached["checked"] < max(60, settings.health_freshness_seconds):
            return cached["result"]
        result = {"checked_at": stamp(now), "state": "unknown", "identity_confirmed": False}
        try:
            async with asyncio.timeout(6):
                result["identity_confirmed"] = bool(await verified_username(settings))
                api = TelegramAPI(settings.telegram_bot_token, timeout=3)
                try:
                    outcome, body = await api.post("getWebhookInfo", {})
                finally:
                    await api.aclose()
                if outcome == "accepted" and isinstance(body.get("result"), dict):
                    info = body["result"]
                    url, pending = info.get("url"), info.get("pending_update_count")
                    if not isinstance(url, str) or type(pending) is not int or pending < 0:
                        raise ValueError
                    allowed = info.get("allowed_updates", [])
                    if not isinstance(allowed, list):
                        raise ValueError
                    messages = not allowed or "message" in allowed
                    recent = info.get("last_error_date")
                    error = type(recent) is int and 0 <= now - recent < settings.health_freshness_seconds
                    result.update(state="missing" if not url else
                                  "mismatch" if url != settings.public_base_url + "/telegram/webhook" else
                                  "degraded" if error or not messages or not result["identity_confirmed"] else "matched",
                                  pending=pending, accepts_messages=messages,
                                  message_only=allowed == ["message"], recent_error=error)
        except (TimeoutError, ValueError, httpx.HTTPError):
            pass
        observations.registration = {"checked": now, "result": result}
        return result
