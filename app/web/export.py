"""Evidence pack export: GET /api/v1/cases/{id}/export.csv, /export.pdf and /evidence-package. Track C, commit 19.

The CSV has one row per intel item plus the NCRP / 1930 fields. The PDF holds the case facts, the NCRP
field table, the intel table, the summary and report, the verdict history, the full transcript, the
generated time (IST) and the SHA-256 of the CSV and of the transcript.

One immutable package per version of the case (review P0 11): the transcript, CSV, PDF and a manifest.json with
every file hash are written together once, under out/exports/<case_id>/<package_id>/ (EXPORT_DIR overrides
out/exports), and each file is recorded once with store.add_evidence. The package id is a hash of the case content
(messages, intel, verdicts, report, network), so while the case does not change every download of the CSV or the
PDF comes from the same package and the PDF names the hash of the very CSV that was downloaded. A new message, a new
identifier or a new verdict makes a new package.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import Response

from app.web.api import case_events, intel_with_source, load_case

router = APIRouter()

IST = timezone(timedelta(hours=5, minutes=30))
NCRP_BANNED = set("#$@^*`'~|!") | {"‘", "’"}
MIN_DETAILS = 200
SUSPECT_FIELDS = [  # (CSV column, label, intel kinds)
    ("suspect_mobile", "Suspect mobile", ("phone",)),
    ("suspect_email", "Suspect email", ("email",)),
    ("suspect_bank_account", "Suspect bank account", ("bank_account",)),
    ("suspect_ifsc", "Suspect IFSC", ("ifsc",)),
    ("suspect_urls", "Suspect URLs", ("url", "apk")),
    ("suspect_upi", "Suspect UPI IDs", ("upi",)),
    ("suspect_social_handles", "Suspect social handles", ("social_handle",)),
]
CSV_COLUMNS = (["case_id", "channel", "generated_at_ist", "incident_datetime_ist", "incident_details"]
               + [c for c, _, _ in SUSPECT_FIELDS]
               + ["intel_kind", "intel_value", "intel_source", "intel_first_seen_ist", "intel_source_message",
                  "network_id", "intel_support", "intel_role", "human_review"])
DELIVERY_NOTES = {  # persona replies the channel did not confirm (sent, returned and spoken need no note)
    "failed": "NOT DELIVERED: the channel rejected this reply",
    "unknown": "delivery unknown: no answer from the channel",
    "pending": "delivery not confirmed",
}
SUPPORT_SENDER = "sender_message"  # found in the sender's own message (intel_source_message)
SUPPORT_MODEL = "model_only"  # a model suggestion that no sender message contains: not evidence
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
]


def export_root() -> Path:
    return Path(os.getenv("EXPORT_DIR", "out/exports"))


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def to_ist(ts: Optional[str]) -> str:
    if not ts:
        return ""
    try:
        d = datetime.fromisoformat(str(ts))
    except ValueError:
        return str(ts)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def strip_banned(text: str) -> str:
    return re.sub(r"\s+", " ", "".join(ch for ch in (text or "") if ch not in NCRP_BANNED)).strip()


def is_suspect_case(case: dict) -> bool:
    """Only a case with a confirmed scam verdict is a suspect report. A legitimate or undecided chat may still hold
    identifiers (a meeting link, a bank's own number), but its sender is not a suspect and it fills no suspect
    field (review P0 2)."""
    return (case.get("verdict") or "") == "scam"


def incident_details(case: dict, intel: list[dict], scammer_turns: int) -> str:
    """Case summary for the NCRP 'incident details' field: banned symbols stripped, at least 200 characters.
    For a case that is not a confirmed scam it says so plainly instead (and is not padded)."""
    if not is_suspect_case(case):
        return strip_banned(
            f"Case {case.get('id')} over {case.get('channel')} is not a confirmed scam "
            f"(verdict: {case.get('verdict') or 'unknown'}). It is not a suspect report: the sender is not "
            f"described as a suspect and no suspect identifiers are listed. Messages from the sender: {scammer_turns}.")
    text = strip_banned(case.get("summary") or "")
    kinds = sorted({i["kind"] for i in intel})
    extra = [
        f"The suspect contacted a SCAM-BAIT decoy over {case.get('channel')} (case {case.get('id')}).",
        f"Scam type: {case.get('scam_type') or 'unknown'}. Verdict: {case.get('verdict') or 'unknown'}.",
        f"Scammer messages recorded: {scammer_turns}.",
        f"Suspect identifiers collected: {len(intel)}" + (f" ({', '.join(kinds)})." if kinds else "."),
        "No money was paid by the decoy. The attached CSV and PDF evidence pack hold the full transcript and identifiers.",
    ]
    for sentence in extra:
        if len(text) >= MIN_DETAILS:
            break
        text = (text + " " + strip_banned(sentence)).strip()
    while len(text) < MIN_DETAILS:
        text += " Reported from a honeypot conversation."
    return text


def incident_time(messages: list[dict], events: list, case: dict) -> str:
    """Timestamp of the first scam turn: the last scammer message at or before the first scam verdict."""
    scammer = [m for m in messages if m.get("role") == "scammer"]
    first_scam = next((e.ts for e in events if e.type == "scam.detected" and (e.data or {}).get("verdict") == "scam"), None)
    if first_scam and scammer:
        before = [m for m in scammer if str(m.get("ts")) <= str(first_scam)]
        if before:
            return before[-1]["ts"]
    if scammer:
        return scammer[0]["ts"]
    return case.get("created_at") or ""


def transcript_text(case: dict, messages: list[dict], events: list) -> str:
    lines = [f"Transcript of case {case['id']} ({case.get('channel')})"]
    if messages:
        from app.models import MAX_TEXT_CHARS
        for m in messages:
            who = "Sender" if m.get("role") == "scammer" else "Persona"  # the record never pre-judges the sender
            body = m.get("text", "") or ""
            notes = []
            received = int(m.get("received_chars") or 0)
            if received > len(body):
                notes.append(f"TRUNCATED: {len(body)} of {received} characters received are stored")
            if m.get("role") == "scammer" and len(body) > MAX_TEXT_CHARS:
                notes.append(f"{len(body)} characters; detection and extraction read the first {MAX_TEXT_CHARS}")
            delivery = m.get("delivery") or ""
            if m.get("role") == "persona" and delivery in DELIVERY_NOTES:
                notes.append(DELIVERY_NOTES[delivery])
            suffix = "".join(f" [{n}]" for n in notes)
            lines.append(f"[{to_ist(m.get('ts'))}] {who}: {body}{suffix}")
    else:
        for e in events:
            if e.type == "transcript.final":
                who = "Caller" if e.data.get("speaker") == "caller" else "Persona"
                lines.append(f"[{to_ist(e.ts)}] {who}: {e.data.get('text', '')}")
    if len(lines) == 1:
        lines.append("(no messages recorded)")
    return "\n".join(lines) + "\n"


def _csv_cell(v) -> str:
    s = "" if v is None else str(v)
    if s[:1] in ("=", "@", "\t", "\r") or (s[:1] in ("+", "-") and not re.fullmatch(r"[+-][0-9 ]+", s)):
        return "'" + s  # spreadsheet formula injection guard
    return s


async def build_pack(case_id: str) -> dict:
    from app.runtime import get_runtime
    store = get_runtime().store
    case = await load_case(case_id)
    events = await case_events(case_id)
    messages = await store.list_messages(case_id)
    intel = intel_with_source(await store.list_intel(case_id), events)
    msg_by_id = {m["id"]: m for m in messages}
    for i in intel:
        src = msg_by_id.get(i.get("message_id"))
        i["source_message"] = src["text"] if src else ""
    scammer_turns = sum(1 for m in messages if m.get("role") == "scammer")
    report = None
    for e in events:
        if e.type == "case.summary" and (e.data or {}).get("report"):
            report = e.data["report"]
    suspect = is_suspect_case(case)
    ncrp = {
        "incident_datetime_ist": to_ist(incident_time(messages, events, case)),
        "incident_details": incident_details(case, intel, scammer_turns),
    }
    for i in intel:
        i["support"] = SUPPORT_SENDER if i.get("grounded", 1) else SUPPORT_MODEL
    for col, _, kinds in SUSPECT_FIELDS:  # only values the sender actually wrote, only for confirmed scams
        ncrp[col] = "; ".join(i["value"] for i in intel
                              if i["kind"] in kinds and i["support"] == SUPPORT_SENDER) if suspect else ""
    verdicts = [e for e in events if e.type == "scam.detected"]
    reviews = await store.list_reviews(case_id) if hasattr(store, "list_reviews") else []
    network = None
    if suspect:
        from app.networks import compute_networks, network_for_case
        network = network_for_case(await compute_networks(store), case_id)
    return {"suspect": suspect, "network": network, "case": case, "events": events, "messages": messages, "intel": intel, "report": report, "ncrp": ncrp,
            "reviews": reviews, "review_status": review_label(reviews),
            "verdicts": verdicts, "generated_at": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
            "stamp": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"),
            "transcript": transcript_text(case, messages, events)}


REVIEW_LABELS = {"confirmed_scam": "confirmed scam", "not_scam": "not a scam", "needs_more_info": "needs more information"}


def review_label(reviews: list[dict]) -> str:
    """The latest human review as one line, or "unreviewed"."""
    if not reviews:
        return "unreviewed"
    r = reviews[-1]
    who = f" by {r['reviewer']}" if r.get("reviewer") else ""
    return f"{REVIEW_LABELS.get(r['decision'], r['decision'])}{who} at {to_ist(r.get('created_at'))}"


def render_csv(pack: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    c, n = pack["case"], pack["ncrp"]
    base = [c["id"], c.get("channel"), pack["generated_at"], n["incident_datetime_ist"], n["incident_details"]]
    base += [n[col] for col, _, _ in SUSPECT_FIELDS]
    rows = pack["intel"] or [None]
    for i in rows:
        tail = ["", "", "", "", ""] if i is None else [i["kind"], i["value"], i.get("source") or "",
                                                         to_ist(i.get("first_seen")), i.get("source_message", "")]
        net_id = pack["network"]["network_id"] if pack.get("network") else ""
        support = "" if i is None else i.get("support", SUPPORT_SENDER)
        role = "" if i is None else (i.get("role") or "unspecified")
        w.writerow([_csv_cell(v) for v in base + tail + [net_id, support, role, pack.get("review_status", "unreviewed")]])
    return buf.getvalue().encode("utf-8")


def _find_font() -> Optional[str]:
    for p in [os.getenv("PDF_FONT_PATH", "")] + FONT_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    return None


def _latin1(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch if ord(ch) < 256 else ("" if unicodedata.combining(ch) else "?") for ch in norm)


def render_pdf(pack: dict, csv_sha: str, transcript_sha: str) -> bytes:
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.set_margins(15, 15, 15)
    font = _find_font()
    if font:
        pdf.add_font("U", "", font)
        family, clean = "U", (lambda s: s)
    else:
        family, clean = "helvetica", _latin1
    pdf.add_page()

    def heading(text: str) -> None:
        pdf.ln(3)
        pdf.set_font(family, size=13)
        pdf.multi_cell(0, 7, clean(text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(family, size=9)

    def para(text: str) -> None:
        pdf.multi_cell(0, 5, clean(text or ""), new_x="LMARGIN", new_y="NEXT")

    def table(rows: list[list[str]], widths: tuple) -> None:
        head = FontFace(emphasis="", fill_color=(230, 230, 230))  # no bold face is loaded for the Unicode font
        with pdf.table(col_widths=widths, text_align="LEFT", line_height=5, headings_style=head) as t:
            for r in rows:
                row = t.row()
                for cell in r:
                    row.cell(clean("" if cell is None else str(cell)))

    c, n = pack["case"], pack["ncrp"]
    pdf.set_font(family, size=16)
    pdf.multi_cell(0, 9, clean(f"SCAM-BAIT evidence pack: case {c['id']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, size=9)
    para(f"Generated {pack['generated_at']}. For filing on cybercrime.gov.in (NCRP) or with 1930.")
    if not font:
        para("Note: no Unicode font was found, so non Latin-1 characters are transliterated or shown as '?'. "
             "The CSV and the transcript (see the SHA-256 values below) hold the exact text.")
    else:
        para("The CSV and the transcript (see the SHA-256 values below) hold the exact text of every item.")

    heading("Case facts")
    table([["Field", "Value"], ["Case id", c["id"]], ["Channel", c.get("channel")], ["Status", c.get("status")],
           ["Scam type", c.get("scam_type")], ["Verdict", c.get("verdict")], ["Opened", to_ist(c.get("created_at"))],
           ["Last update", to_ist(c.get("updated_at"))]], (35, 145))

    suspect = pack.get("suspect", True)
    heading("NCRP / 1930 fields")
    if not suspect:
        para(f"This case is not a confirmed scam (verdict: {c.get('verdict') or 'unknown'}). It is not a suspect "
             "report and should not be filed as one. No suspect fields are filled.")
    rows = [["Field", "Value"], ["Incident date and time", n["incident_datetime_ist"]],
            ["Incident details", n["incident_details"]]]
    from app.evidence import ROLE_LABELS

    def with_roles(col: str, kinds: tuple) -> str:
        """The NCRP value, each identifier followed by its role as the sender used it (PDF only)."""
        if not n[col]:
            return "none collected" if suspect else "not a suspect case"
        items = [i for i in pack["intel"] if i["kind"] in kinds and i.get("support", SUPPORT_SENDER) == SUPPORT_SENDER]
        return "; ".join(f"{i['value']} ({ROLE_LABELS.get(i.get('role') or 'unspecified', 'role not stated')})"
                         for i in items)

    rows += [[label, with_roles(col, kinds)] for col, label, kinds in SUSPECT_FIELDS]
    table(rows, (45, 135))

    found = [i for i in pack["intel"] if i.get("support", SUPPORT_SENDER) == SUPPORT_SENDER]
    unverified = [i for i in pack["intel"] if i.get("support") == SUPPORT_MODEL]
    heading("Extracted intel" if suspect else "Identifiers seen in the chat (not suspects)")
    if found:
        para("Every item below appears in the quoted sender message. The role is read from the sender's own words "
             "(for example a number to call back is a contact, not a payment destination); 'role not stated' means "
             "the message does not say.")
        table([["Kind", "Value", "Role", "First seen", "Source message"]] +
              [[i["kind"], i["value"], ROLE_LABELS.get(i.get("role") or "unspecified", "role not stated"),
                to_ist(i.get("first_seen")), (i.get("source_message") or "")[:300]]
               for i in found], (22, 42, 30, 30, 56))
    else:
        para("No intel items were extracted.")
    if unverified:
        heading("Unverified model suggestions (not evidence)")
        para("A model reported these values, but no message from the sender contains them. They are not listed as "
             "suspect identifiers and do not link cases. Check the transcript before using any of them.")
        table([["Kind", "Value", "Reported by", "First seen"]] +
              [[i["kind"], i["value"], i.get("source") or "", to_ist(i.get("first_seen"))] for i in unverified],
              (30, 70, 35, 45))

    heading("Scammer networks")
    net = pack.get("network")
    if not suspect:
        para("Not a confirmed scam case, so it is never part of a scammer network.")
    elif net:
        para(f"Network {net['network_id']} (a lead for review, not a finding): {len(net['case_ids'])} confirmed scam "
             f"cases share at least one identical identifier "
             f"(exact match on normalised values). Cases: {', '.join(net['case_ids'])}. "
             f"Scam types: {', '.join(net['scam_types']) or 'not set'}. "
             f"First seen {to_ist(net['first_seen'])}, last seen {to_ist(net['last_seen'])}.")
        table([["Field", "Shared value", "Cases"]] + [[x["field"], x["value"], str(x["case_count"])] for x in net["shared"]],
              (35, 115, 30))
    else:
        para("This case shares no identifier with any other case.")

    heading("Human review")
    if pack.get("reviews"):
        para("Decisions recorded by a person on the dashboard. The verdict above already reflects the latest one.")
        table([["Time", "Decision", "Reviewer", "Note"]] +
              [[to_ist(r.get("created_at")), REVIEW_LABELS.get(r["decision"], r["decision"]), r.get("reviewer") or "",
                r.get("note") or ""] for r in pack["reviews"]], (35, 35, 30, 80))
    else:
        para("Not reviewed by a person yet. The verdict is the automatic one.")

    heading("Summary (model-written)")
    para(c.get("summary") or "No summary yet.")
    if pack["report"] is not None:
        heading("Case report (model-written)")
        para("Written by a language model from the transcript. Where it differs from the identifier table and "
             "the transcript, the table and the transcript are the record.")
        rep = pack["report"]
        para(rep if isinstance(rep, str) else json.dumps(rep, ensure_ascii=False, indent=2))

    heading("Verdict history")
    if pack["verdicts"]:
        table([["Time", "Stage", "qwen (Cerebras)", "Decisions", "Verdict", "Decided by"]] +
              [[to_ist(e.ts), e.data.get("stage", "") + (" re-check" if e.data.get("recheck") else ""),
                _p(e.data.get("p_cerebras")), "unavailable" if e.data.get("decisions_available") is False else _p(e.data.get("p_decisions")),
                e.data.get("verdict", ""), e.data.get("decided_by", "")] for e in pack["verdicts"]],
              (40, 25, 28, 27, 25, 35))
    else:
        para("No detection results recorded.")

    heading("Full transcript")
    para(pack["transcript"])

    heading("Integrity")
    if pack.get("package_id"):
        para(f"Evidence package {pack['package_id']}: this PDF, the CSV and the transcript were generated together "
             "from one snapshot of the case. Every download of this package returns the same files.")
    para(f"SHA-256 of the CSV export: {csv_sha}")
    para(f"SHA-256 of the transcript text (UTF-8): {transcript_sha}")
    para(f"Generated {pack['generated_at']}. The SHA-256 of this PDF is recorded in the package manifest and the "
         "case evidence log.")
    return bytes(pdf.output())


def _p(v) -> str:
    try:
        return f"{round(float(v) * 100)}%"
    except (TypeError, ValueError):
        return "n/a"


MANIFEST = "manifest.json"
_case_locks: dict[str, asyncio.Lock] = {}


def content_fingerprint(pack: dict) -> str:
    """SHA-256 of everything the evidence says, and nothing about when it was generated."""
    c = pack["case"]
    body = {
        "case": {k: c.get(k) for k in ("id", "channel", "external_id", "status", "scam_type", "verdict", "summary",
                                       "created_at")},
        "messages": [{k: m.get(k) for k in ("id", "role", "text", "ts", "received_chars", "delivery")}
                     for m in pack["messages"]],
        "intel": [{k: i.get(k) for k in ("kind", "value", "message_id", "first_seen", "grounded", "role", "source")}
                  for i in pack["intel"]],
        "verdicts": [e.id for e in pack["verdicts"]],
        "report": pack.get("report"),
        "network": pack.get("network"),
        "reviews": [{k: r.get(k) for k in ("id", "decision", "note", "reviewer", "created_at")}
                    for r in pack.get("reviews") or []],
        "transcript_events": [e.id for e in pack["events"] if e.type == "transcript.final"],
    }
    return sha256_bytes(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8"))


def _write_file(folder: Path, name: str, data: bytes) -> dict:
    path = folder / name
    tmp = folder / (name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)  # never a half-written file under the final name
    return {"name": name, "path": str(path), "sha256": sha256_bytes(data), "bytes": len(data)}


def _read_package(folder: Path) -> Optional[dict]:
    try:
        manifest = json.loads((folder / MANIFEST).read_text("utf-8"))
        for f in manifest["files"].values():  # a package with a missing or changed file is rebuilt
            if sha256_bytes(Path(f["path"]).read_bytes()) != f["sha256"]:
                return None
        return manifest
    except (OSError, ValueError, KeyError, TypeError):
        return None


async def evidence_package(case_id: str) -> dict:
    """The manifest of the case's current package, building it (all files at once) if this version is new."""
    from app.runtime import get_runtime
    lock = _case_locks.setdefault(case_id, asyncio.Lock())
    async with lock:
        pack = await build_pack(case_id)
        fingerprint = content_fingerprint(pack)
        package_id = "pkg_" + fingerprint[:16]
        folder = export_root() / case_id / package_id
        manifest = _read_package(folder)
        if manifest is not None:
            return manifest
        folder.mkdir(parents=True, exist_ok=True)
        base = f"{case_id}_{pack['stamp']}"
        transcript = _write_file(folder, base + "_transcript.txt", pack["transcript"].encode("utf-8"))
        csv_file = _write_file(folder, base + ".csv", render_csv(pack))
        pack["package_id"] = package_id
        pdf_bytes = await asyncio.to_thread(render_pdf, pack, csv_file["sha256"], transcript["sha256"])
        pdf_file = _write_file(folder, base + ".pdf", pdf_bytes)
        manifest = {
            "package_id": package_id, "case_id": case_id, "content_sha256": fingerprint,
            "generated_at_ist": pack["generated_at"], "verdict": pack["case"].get("verdict") or "unknown",
            "suspect_report": pack["suspect"],
            "review_status": pack["reviews"][-1]["decision"] if pack["reviews"] else "unreviewed",
            "review": pack["review_status"],
            "files": {"transcript": transcript, "csv": csv_file, "pdf": pdf_file},
        }
        _write_file(folder, MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        store = get_runtime().store
        for kind in ("transcript", "csv", "pdf"):
            await store.add_evidence(case_id, kind, manifest["files"][kind]["path"], manifest["files"][kind]["sha256"])
        return manifest


async def export_case(case_id: str, with_pdf: bool) -> dict:
    """Files of the current package: the same bytes and hashes on every download until the case changes."""
    m = await evidence_package(case_id)
    files = m["files"]
    out = {"package_id": m["package_id"], "transcript": files["transcript"], "csv": files["csv"],
           "csv_bytes": Path(files["csv"]["path"]).read_bytes(), "name": files["csv"]["name"].removesuffix(".csv")}
    if with_pdf:
        out["pdf"] = files["pdf"]
        out["pdf_bytes"] = Path(files["pdf"]["path"]).read_bytes()
    return out


def _download(data: bytes, media: str, filename: str, digest: str, extra: dict) -> Response:
    headers = {"Content-Disposition": f'attachment; filename="{filename}"', "X-SHA256": digest,
               "Cache-Control": "no-store"}
    headers.update(extra)
    return Response(content=data, media_type=media, headers=headers)


@router.get("/api/v1/cases/{case_id}/export.csv")
async def export_csv(case_id: str) -> Response:
    out = await export_case(case_id, with_pdf=False)
    return _download(out["csv_bytes"], "text/csv; charset=utf-8", out["name"] + ".csv", out["csv"]["sha256"],
                     {"X-Transcript-SHA256": out["transcript"]["sha256"], "X-Package-Id": out["package_id"]})


@router.get("/api/v1/cases/{case_id}/export.pdf")
async def export_pdf(case_id: str) -> Response:
    out = await export_case(case_id, with_pdf=True)
    return _download(out["pdf_bytes"], "application/pdf", out["name"] + ".pdf", out["pdf"]["sha256"],
                     {"X-CSV-SHA256": out["csv"]["sha256"], "X-Transcript-SHA256": out["transcript"]["sha256"],
                      "X-Package-Id": out["package_id"]})


@router.get("/api/v1/cases/{case_id}/evidence-package")
async def evidence_package_manifest(case_id: str) -> dict:
    """The manifest of the current evidence package: package id, content hash, generation time, verdict, review
    status and the name and SHA-256 of the transcript, CSV and PDF (paths are server-side and left out)."""
    m = await evidence_package(case_id)
    return {**m, "files": {k: {"name": f["name"], "sha256": f["sha256"], "bytes": f["bytes"]}
                           for k, f in m["files"].items()}}
