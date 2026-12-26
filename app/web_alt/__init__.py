"""Side-by-side dashboard (alternate build) under /alt: /alt/chats, /alt/calls, /alt/cases, /alt/export.

Built in parallel with app/web (Track C) so the integrator can compare both against docs/DEMO_SCRIPT.md.
Reuses the shared contracts only: the SSE stream at GET /api/v1/events/stream, app.models.Event types and the
dashboard (open, no login). It renders only real data from the store and the stream;
there is no mock data anywhere (A-01). All text is inserted with textContent in the browser (no HTML injection).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response


router = APIRouter(prefix="/alt")

STATIC = Path(__file__).parent / "static"
CASE_ID_RE = re.compile(r"^c_[0-9a-f]{12}$")
IST = timezone(timedelta(hours=5, minutes=30))
NCRP_BANNED = "#$@^*`'’~|!"
MAX_TURNS = 20
PAGES = {"chats", "calls", "cases", "export"}
SUSPECT_FIELDS = {  # NCRP suspect field -> intel kinds
    "suspect_mobile_numbers": ("phone",),
    "suspect_emails": ("email",),
    "suspect_bank_accounts": ("bank_account",),
    "suspect_ifsc": ("ifsc",),
    "suspect_upi_ids": ("upi",),
    "suspect_urls": ("url", "apk"),
    "suspect_social_handles": ("social_handle",),
    "suspect_names": ("name",),
}


def _rt():
    from app.runtime import get_runtime
    return get_runtime()


def to_ist(ts: Optional[str]) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromisoformat(ts).astimezone(IST).strftime("%d %b %Y, %H:%M:%S IST")
    except ValueError:
        return ts


def _check_case_id(case_id: str) -> None:
    if not CASE_ID_RE.match(case_id):
        raise HTTPException(status_code=400, detail="bad case id")


# ---------------------------------------------------------------- pages
def _page(request: Request, name: str):
    return HTMLResponse((STATIC / f"{name}.html").read_text(encoding="utf-8"))


@router.get("", include_in_schema=False)
@router.get("/", include_in_schema=False)
async def alt_root(request: Request):
    return _page(request, "chats")


@router.get("/{page}", include_in_schema=False)
async def alt_page(page: str, request: Request):
    if page not in PAGES:
        raise HTTPException(status_code=404)
    return _page(request, page)


@router.get("/static/{name}", include_in_schema=False)
async def alt_static(name: str, request: Request):
    if name not in {"alt.js", "alt.css"}:
        raise HTTPException(status_code=404)
    media = "text/javascript" if name.endswith(".js") else "text/css"
    return Response((STATIC / name).read_text(encoding="utf-8"), media_type=media,
                    headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- JSON snapshot API
async def _case_view(case: dict) -> dict:
    store = _rt().store
    scammer = await store.count_messages(case["id"], "scammer")
    intel = await store.list_intel(case["id"])
    return {**case, "turn": scammer, "max_turns": MAX_TURNS, "intel_count": len(intel),
            "created_ist": to_ist(case["created_at"]), "updated_ist": to_ist(case["updated_at"])}


@router.get("/api/cases")
async def api_cases(channel: Optional[str] = None, limit: int = 100):
    rows = await _rt().store.list_cases(min(max(limit, 1), 500))
    if channel == "chat":
        rows = [r for r in rows if r["channel"] in ("telegram", "sms", "api")]
    elif channel:
        rows = [r for r in rows if r["channel"] == channel]
    return {"cases": [await _case_view(r) for r in rows]}


@router.get("/api/cases/{case_id}")
async def api_case(case_id: str):
    _check_case_id(case_id)
    store = _rt().store
    case = await store.get_case(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    messages = await store.list_messages(case_id)
    by_id = {m["id"]: m for m in messages}
    intel = [{**i, "first_seen_ist": to_ist(i["first_seen"]),
              "source_text": (by_id.get(i["message_id"]) or {}).get("text", "")} for i in await store.list_intel(case_id)]
    events = await store.events_for_case(case_id)
    evidence = await store.list_evidence(case_id)
    last_event_id = max((e.id or 0 for e in events), default=0)
    return {
        "case": await _case_view(case),
        "messages": [{**m, "ts_ist": to_ist(m["ts"])} for m in messages],
        "intel": intel,
        "events": [e.model_dump() for e in events],
        "evidence": [{**e, "created_ist": to_ist(e["created_at"])} for e in evidence],
        "last_event_id": last_event_id,
    }


@router.get("/api/stream-cursor")
async def api_cursor():
    """Highest stored event id, so a page can open the SSE stream with ?last_id= and miss nothing."""
    async with _rt().store.db.execute("SELECT COALESCE(MAX(id), 0) FROM events") as cur:
        return {"last_id": (await cur.fetchone())[0]}


# ---------------------------------------------------------------- export (CSV + PDF, SHA-256, NCRP)
# The alternate pages share the main evidence package (app.web.export): the same immutable files, the same
# rules (only identifiers the sender wrote, suspect fields only for confirmed scams) and one evidence record per
# file. A second exporter with its own rules would hand out a different, weaker evidence pack for the same case.
def _alt_ncrp(manifest: dict, pack_ncrp: dict, records: list[dict]) -> dict:
    """NCRP fields from the same evidence records as the main export: only suspect records (the sender's own words,
    not the victim's, not rejected by a reviewer), and only for a scam case."""
    fields = {"case_id": manifest["case_id"], "verdict": manifest["verdict"],
              "suspect_report": manifest["suspect_report"],
              "incident_datetime_ist": pack_ncrp["incident_datetime_ist"],
              "incident_details": pack_ncrp["incident_details"]}
    suspects = [r for r in records if r.get("suspect")]
    for field, kinds in SUSPECT_FIELDS.items():
        fields[field] = "; ".join(v for r in suspects if r["kind"] in kinds for v in r["values"]) \
            if manifest["suspect_report"] else ""
    return fields


async def _export(case_id: str) -> dict:
    _check_case_id(case_id)
    from app.web.export import build_pack, evidence_package
    if await _rt().store.get_case(case_id) is None:
        raise HTTPException(status_code=404, detail="case not found")
    manifest = await evidence_package(case_id)
    pack = await build_pack(case_id)
    files = manifest["files"]
    return {"package_id": manifest["package_id"], "content_sha256": manifest["content_sha256"],
            "review_status": manifest["review_status"],
            "paths": {k: f["path"] for k, f in files.items()},
            "hashes": {f"{k}_sha256": f["sha256"] for k, f in files.items()},
            "ncrp": _alt_ncrp(manifest, pack["ncrp"], pack["records"])}


@router.post("/api/cases/{case_id}/export")
async def api_export(case_id: str):
    return JSONResponse(await _export(case_id))


@router.get("/api/cases/{case_id}/export.csv")
async def api_export_csv(case_id: str):
    res = await _export(case_id)
    return FileResponse(res["paths"]["csv"], media_type="text/csv", filename=f"{case_id}.csv",
                        headers={"X-SHA256": res["hashes"]["csv_sha256"], "X-Package-Id": res["package_id"]})


@router.get("/api/cases/{case_id}/export.pdf")
async def api_export_pdf(case_id: str):
    res = await _export(case_id)
    return FileResponse(res["paths"]["pdf"], media_type="application/pdf", filename=f"{case_id}.pdf",
                        headers={"X-SHA256": res["hashes"]["pdf_sha256"], "X-Package-Id": res["package_id"]})
