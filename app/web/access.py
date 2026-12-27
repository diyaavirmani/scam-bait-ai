"""Optional access control for case data (review P0 7).

The hackathon demo runs with an open dashboard on purpose (docs/CHANGES.md A-03), so it must only ever hold
synthetic data. Setting DASHBOARD_TOKEN closes everything that shows case data: the operator dashboard pages, the
case and network APIs, the SSE stream, the exports and the API docs. Browsers get an HTTP Basic prompt (any user
name, the token as the password; the browser then sends it with every same-origin request, the SSE stream
included); scripts can send "Authorization: Bearer <token>".

The routes that already carry their own check stay as they are (PUBLIC_PATHS, PUBLIC_PREFIXES): /health,
/health/live, /health/ready and /health/voice (names and booleans only), the Telegram webhook (secret header), the
Twilio voice routes under /voice/ (signature; the stream socket takes a single-use token) and POST /api/v1/honeypot
(API_KEY). Matching is exact for paths, so a new route next to a public one (for example /health/diagnostics or
/api/v1/honeypot/x) is protected. In APP_MODE=live startup refuses an empty DASHBOARD_TOKEN (app.config).

A pure ASGI middleware, so streaming responses (SSE) and WebSockets pass through untouched.
"""
from __future__ import annotations

import base64
import binascii
import hmac

from fastapi.concurrency import run_in_threadpool
from fastapi.routing import iter_route_contexts

from app.web.pages import ASSET_RE, FILES, PUBLIC_PAGES, page

PUBLIC_PATHS = frozenset({*PUBLIC_PAGES, *FILES, "/robots.txt", "/sitemap.xml", "/health", "/health/live", "/health/ready", "/health/voice", "/telegram/webhook",
                          "/api/v1/honeypot", "/sms/incoming", "/sms/status"})
PUBLIC_PREFIXES = ("/voice/", "/api/v1/playground/")
REALM = 'Basic realm="SCAM-BAIT case data", charset="UTF-8"'


def is_public(path: str) -> bool:
    if path.startswith("/assets/"):
        return ASSET_RE.fullmatch(path.removeprefix("/assets/")) is not None
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


def authorised(header: str, token: str) -> bool:
    """True when the Authorization header carries the token (Bearer, or Basic with any user name)."""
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
        if not self.token or scope["type"] not in ("http", "websocket") or is_public(scope.get("path", "")):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        if authorised(headers.get("authorization", ""), self.token):
            return await self.app(scope, receive, send)
        # Render a static 404 only for missing browser pages. Never pass an
        # unauthenticated request through to an unknown or future route.
        if (scope["type"] == "http" and scope["method"] == "GET" and "text/html" in headers.get("accept", "")
                and not any(route.path_regex.fullmatch(scope["path"].rstrip("/") or "/")
                            for route in iter_route_contexts(scope["app"].routes))):
            missing = await run_in_threadpool(page, "", "", 404)
            return await missing(scope, receive, send)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await send({"type": "http.response.start", "status": 401,
                    "headers": [(b"www-authenticate", REALM.encode()), (b"content-type", b"application/json"),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": b'{"detail":"case data requires DASHBOARD_TOKEN"}'})
