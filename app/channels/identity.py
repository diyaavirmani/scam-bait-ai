"""Opaque conversation keys and versioned channel consent, separate from fraud state."""
from __future__ import annotations

import hmac

from app.models import utc_now
from app.store import Store


def conversation_ref(channel: str, address: str, secret: str) -> str:
    key = hmac.digest(secret.encode(), f"{channel}:{address}".encode(), "sha256")
    return f"{channel}:{key.hex()}"


async def set_consent(store: Store, ref: str, version: str) -> None:
    await store._write(
        "INSERT INTO channel_preferences(ref, consent, updated_at) VALUES(?,?,?) "
        "ON CONFLICT(ref) DO UPDATE SET consent=excluded.consent, updated_at=excluded.updated_at",
        (ref, version, utc_now()))


async def has_consent(store: Store, ref: str, version: str) -> bool:
    return bool(version and await store._one(
        "SELECT 1 FROM channel_preferences WHERE ref=? AND consent=?", (ref, version)))
