"""Inspect Telegram routing by default. Registration and replacing a webhook require separate opt-ins."""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from urllib.parse import urlsplit

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.channels.telegram_api import TelegramAPI  # noqa: E402
from app.config import get_settings, valid_origin, valid_telegram_secret  # noqa: E402


async def _ready(origin: str) -> bool:
    """Check this deployment before changing routing. Never forward credentials to the public host."""
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            ready = await client.get(origin + "/health/ready")
            if ready.status_code != 200 or ready.json().get("status") != "ready":
                return False
            health = await client.get(origin + "/health")
            body = health.json()
            return (health.status_code == 200 and body.get("mode") == "live" and body.get("status") == "ok"
                    and body.get("channel_status", {}).get("telegram", {}).get("state") in {"configured", "awaiting_first_event", "verified", "stale"})
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


async def _inspect(api: TelegramAPI, target: str) -> str:
    outcome, body = await api.post("getWebhookInfo", {})
    info = body.get("result") if outcome == "accepted" and body else None
    if not isinstance(info, dict) or not isinstance(info.get("url"), str):
        print("Telegram webhook inspection failed. Check bot access and connectivity.")
        return "unknown"
    # A previous webhook URL or provider error can contain credentials. Never print either.
    state = "unset" if not info["url"] else "matches" if info["url"] == target else "different"
    count = info.get("pending_update_count")
    pending = count if type(count) is int and count >= 0 else "unknown"
    matches = info.get("allowed_updates") == ["message"] and info.get("max_connections") == 1
    print(f"Destination {state}. Pending updates {pending}. "
          f"Message update settings match {matches}. Last error recorded {'last_error_date' in info}.")
    return "settings_differ" if state == "matches" and not matches else state


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--apply", action="store_true", help="Register the webhook on a ready live backend")
    parser.add_argument("--replace-existing", action="store_true",
                        help="With --apply, authorize replacing an existing destination or rotating its secret")
    args = parser.parse_args(argv)
    if args.replace_existing and not args.apply:
        parser.error("--replace-existing requires --apply")
    s = get_settings()
    if not s.is_live or s.offline_demo or s.demo_mode or not s.telegram_bot_token.strip():
        print("Live mode and TELEGRAM_BOT_TOKEN are required.")
        return 1
    if not valid_origin(s.public_base_url):
        print("A valid HTTPS backend origin is required.")
        return 1
    if args.apply and urlsplit(s.public_base_url).port not in (None, 443, 80, 88, 8443):
        print("Unsupported Telegram webhook port. Use the public HTTPS origin.")
        return 1
    if args.apply and not valid_telegram_secret(s.telegram_webhook_secret):
        print("A valid TELEGRAM_WEBHOOK_SECRET is required to register.")
        return 1

    target = s.public_base_url + "/telegram/webhook"
    api = TelegramAPI(s.telegram_bot_token)
    try:
        state = await _inspect(api, target)
        if state == "unknown":
            return 1
        if not args.apply:
            return 0
        if state != "unset" and not args.replace_existing:
            print("Existing webhook preserved. Confirm rollback settings and obtain permission before replacement.")
            return 1
        if not await _ready(s.public_base_url):
            print("Registration blocked. Check /health/ready and /health on the live backend.")
            return 1
        body = await api.set_webhook(target, s.telegram_webhook_secret,
                                     drop_pending_updates=False, allowed_updates=["message"])
        if not body or body.get("ok") is not True or body.get("result") is not True:
            print("Registration unconfirmed. Inspect the webhook before retrying.")
            return 1
        if await _inspect(api, target) != "matches":
            print("Registration unconfirmed. Verify the destination and delivery settings.")
            return 1
        print("Registration confirmed. Live delivery remains unverified.")
        return 0
    finally:
        await api.aclose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
