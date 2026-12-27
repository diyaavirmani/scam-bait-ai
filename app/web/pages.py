"""Serve the React build with initial public metadata. Only fixed public paths bypass operator auth."""
from __future__ import annotations

import re
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response

router = APIRouter()

DIST = Path(__file__).parent / "dist"
PUBLIC_PAGES = {
    "/": ("ScamBait AI | Review suspicious calls and messages",
          "Trace suspicious requests to their source, compare cases and review the evidence in a synthetic playground."),
    "/playground": ("Investigation Playground | ScamBait AI", "Explore a fictional conversation step by step."),
    "/contact": ("Contact | ScamBait AI", "Find the project maintainer and learn how to share feedback safely."),
    "/privacy": ("Privacy | ScamBait AI", "How messages, session storage and case records are handled."),
    "/terms": ("Terms of use | ScamBait AI", "Responsible use and limits of automated investigation findings."),
}
FILES = {"/icon.svg": "image/svg+xml", "/preview.png": "image/png", "/jakarta.woff2": "font/woff2"}
OPERATOR = ("/dashboard", "/overview", "/chats", "/calls", "/intel", "/networks", "/cases", "/export", "/system")
ASSET_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}\.(js|css)$")
NO_STORE = {"Cache-Control": "no-store"}


def _origin(request: Request) -> str:
    # Never use a visitor-supplied Host header to build a canonical URL.
    base = getattr(getattr(request.app.state, "settings", None), "public_base_url", "")
    if re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", base) and urlsplit(base).hostname:
        return base
    return ""


def page(path: str, origin: str, status: int = 200) -> Response:
    index = DIST / "index.html"
    if not index.is_file():
        return PlainTextResponse("Dashboard not built. Run: cd dashboard && npm ci && npm run build", status_code=503)
    fallback = "Page not found" if status == 404 else "Operator dashboard"
    title, description = PUBLIC_PAGES.get(path, (fallback + " | ScamBait AI", fallback))
    tags = [f"<title>{escape(title)}</title>", f'<meta name="description" content="{escape(description)}">']
    if path in PUBLIC_PAGES:
        tags.extend([f'<meta property="og:title" content="{escape(title)}">',
                     f'<meta property="og:description" content="{escape(description)}">',
                     '<meta property="og:type" content="website">',
                     f'<meta property="og:image" content="{origin}/preview.png">',
                     '<meta property="og:image:alt" content="ScamBait AI example investigation of a job offer">',
                     '<meta name="twitter:card" content="summary_large_image">'])
        if origin:
            tags.extend([f'<link rel="canonical" href="{origin}{path}">',
                         f'<meta property="og:url" content="{origin}{path}">'])
    else:
        tags.append('<meta name="robots" content="noindex,nofollow">')
    html = index.read_text(encoding="utf-8").replace("<title>ScamBait AI</title>", "\n".join(tags))
    return HTMLResponse(html, status_code=status, headers=NO_STORE)


def spa_index(request: Request) -> Response:
    return page(request.url.path, _origin(request))


def public_file(request: Request) -> Response:
    path = request.url.path
    return FileResponse(DIST / path[1:], media_type=FILES[path], headers={"Cache-Control": "public, max-age=3600"})


for _path in (*PUBLIC_PAGES, *OPERATOR, *FILES):
    router.add_api_route(_path, public_file if _path in FILES else spa_index, methods=["GET"], include_in_schema=False,
                         name="spa_" + (_path.strip("/") or "root"))


@router.get("/robots.txt", include_in_schema=False)
def robots(request: Request):
    origin = _origin(request)
    lines = ["User-agent: *", "Disallow: /"]
    if origin:
        lines.extend(f"Allow: {path}$" for path in PUBLIC_PAGES)
        lines.extend(["Allow: /assets/", *[f"Allow: {p}" for p in FILES], f"Sitemap: {origin}/sitemap.xml"])
    return PlainTextResponse("\n".join(lines) + "\n")


@router.get("/sitemap.xml", include_in_schema=False)
def sitemap(request: Request):
    origin = _origin(request)
    urls = "".join(f"<url><loc>{origin}{path}</loc></url>" for path in PUBLIC_PAGES) if origin else ""
    return Response(f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
                    media_type="application/xml")


@router.get("/assets/{name}", include_in_schema=False)
async def asset(name: str) -> Response:
    """Hashed build assets; names are checked so nothing outside dist/assets can be read."""
    path = DIST / "assets" / name
    if not ASSET_RE.match(name) or not path.is_file():
        raise HTTPException(status_code=404)
    media = "text/javascript" if name.endswith(".js") else "text/css"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=31536000, immutable"})
