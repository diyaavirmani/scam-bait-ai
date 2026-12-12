"""Optional access control for case data (review P0 7).

The hackathon demo runs with an open dashboard on purpose (docs/CHANGES.md A-03), so it must only ever hold
synthetic data. Setting DASHBOARD_TOKEN closes everything that shows case data: the dashboard pages and assets, the
case and network APIs, the SSE stream, the exports and the API docs. Browsers get an HTTP Basic prompt (any user
name, the token as the password; the browser then sends it with every same-origin request, the SSE stream
included); scripts can send "Authorization: Bearer <token>".

The routes that already carry their own check stay as they are: /health, the Telegram webhook (secret header),
the Twilio voice routes (signature) and POST /api/v1/honeypot (API_KEY).

A pure ASGI middleware, so streaming responses (SSE) and WebSockets pass through untouched.
"""
from __future__ import annotations

import base64
import binascii
import hmac

OPEN_PREFIXES = ("/health", "/telegram/", "/voice/", "/api/v1/honeypot")
REALM = 'Basic realm="SCAM-BAIT case data", charset="UTF-8"'


def _authorised(header: str, token: str) -> bool:
    if not header:
        return False
    scheme, _, value = header.partition(" ")
    value = value.strip()
    if scheme.lower() == "bearer":
        given = value
    elif scheme.lower() == "basic":
        try:
            given = base64.b64decode(value, validate=True).decode("utf-8").partition(":")[2]
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return False
    else:
        return False
    return hmac.compare_digest(given.encode("utf-8"), token.encode("utf-8"))


class DashboardAccess:
    def __init__(self, app, token: str) -> None:
        self.app = app
        self.token = token or ""

    async def __call__(self, scope, receive, send):
        if (not self.token or scope["type"] not in ("http", "websocket")
                or scope.get("path", "").startswith(OPEN_PREFIXES)):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        if _authorised(headers.get("authorization", ""), self.token):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await send({"type": "http.response.start", "status": 401,
                    "headers": [(b"www-authenticate", REALM.encode()), (b"content-type", b"application/json"),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": b'{"detail":"case data requires DASHBOARD_TOKEN"}'})
