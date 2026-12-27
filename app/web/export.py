"""Evidence pack export: GET /api/v1/cases/{id}/export.csv, /export.pdf and /evidence-package. Track C, commit 19.

The CSV has one row per intel item plus the NCRP / 1930 fields. The PDF holds the case facts, the NCRP
field table, the intel table, the summary and report, the verdict history, the full transcript, the
generated time (IST) and the SHA-256 of the CSV and of the transcript.

One immutable package per version of the case (review P0 11): the transcript, CSV, PDF and a manifest.json with
every file hash are written together once, under out/exports/<case_id>/<package_id>/ (EXPORT_DIR overrides
out/exports), and each file is recorded once with store.add_evidence. The package id is a hash of the case content
(messages, intel, verdicts, report, network), so while the case does not change every download of the CSV or the
PDF comes from the same package and the PDF names the hash of the very CSV that was downloaded. A new message, a new
identifier or a new verdict makes a new package. An older package stays on disk and in the evidence log, so a
report version written before a correction or a review is never overwritten.

Every identifier is one evidence record (app.evidence.build_records): observed, normalised, supported by the
transcript, unverified, corrected, rejected or human reviewed, with its case, message and character span. Only
supported records of suspected or confirmed cases fill suspect fields; a victim report (assistance case) has none.

Encoding: the CSV and the transcript are UTF-8 without a byte order mark (the HTTP Content-Type says charset=utf-8),
so Devanagari and Hinglish text is kept byte for byte. Spreadsheet programs should open the CSV as UTF-8. The PDF
shows Devanagari only when its font has the glyphs and text shaping is available; otherwise each Devanagari run is
replaced by a visible marker and the CSV and transcript hold the exact text.

SHA-256 values are integrity checks only (app.evidence.HASH_NOTE): they show a file has not changed since it was
generated, not that its content is true, and they are no statement about legal admissibility.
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
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.domain import assessment
from app.report.channels import channel_stats
from app.report.state import load_state, snapshot
from app.evidence import CATEGORIES, HASH_NOTE, check_amounts
from app.evidence import is_suspect_case as _suspect_rule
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
COMMUNICATION_COLUMNS = [
    "incoming", "outgoing", "duration_seconds", "duration_source", "accepted", "delivered", "failed", "canceled",
    "pending", "unknown", "estimated_segments", "estimated_segments_replies", "reported_segments",
    "reported_segments_replies", "final_transcript_segments", "played", "interrupted", "cleared", "playback_source",
    "returned", "imported_sender", "imported_assistant",
]
CSV_COLUMNS = (["case_id", "channel", "generated_at_ist", "incident_datetime_ist", "incident_details"]
               + [c for c, _, _ in SUSPECT_FIELDS]
               + ["intel_kind", "intel_value", "intel_source", "intel_first_seen_ist", "intel_source_message",
                  "network_id", "intel_support", "intel_role", "human_review",
                  "evidence_category", "evidence_method", "evidence_reference", "evidence_history",
                  "evidence_note", "fraud_assessment", "provisional", "report_status",
                  "package_id", "report_version", "case_revision", "completion_reason", "victim_assistance",
                  "provenance", "created_at_ist", "completed_at_ist", "interaction_type", "scam_type", "report_risk",
                  "report_summary"]
               + COMMUNICATION_COLUMNS)
DELIVERY_NOTES = {
    "failed": "NOT DELIVERED: the channel rejected this reply",
    "unknown": "delivery unknown: no answer from the channel",
    "pending": "delivery not confirmed",
    "submitted": "submitted, provider acceptance unconfirmed",
    "accepted": "provider accepted, delivery unconfirmed",
    "scheduled": "scheduled, delivery unconfirmed",
    "queued": "queued, delivery unconfirmed",
    "sending": "sending, delivery unconfirmed",
    "sent": "sent, delivery unconfirmed",
    "delivered": "provider reported delivery",
    "undelivered": "provider reported non-delivery",
    "canceled": "canceled",
    "interrupted": "playback interrupted",
    "played": "playback confirmed",
    "spoken": "playback unconfirmed",
    "returned": "response returned, delivery unconfirmed",
}
SUPPORT_SENDER = "sender_message"  # found in the sender's own message (intel_source_message)
SUPPORT_MODEL = "model_only"  # a model suggestion that no sender message contains: not evidence
SUPPORT_READING = "unverified_reading"  # a spoken form that could not be read with certainty: not evidence
CSV_ENCODING = "UTF-8 without a byte order mark"
DEVANAGARI_MARK = "[Devanagari text: see CSV and transcript]"
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F\uA8E0-\uA8FF\u1CD0-\u1CFF]+"
                            r"(?:[\s\u200c\u200d]+[\u0900-\u097F\uA8E0-\uA8FF\u1CD0-\u1CFF]+)*")
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
]


def export_root() -> Path:
    from app.privacy import current_settings
    return Path(current_settings().export_dir)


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
    """A suspected case is a provisional lead. A legitimate or undecided chat may still hold
    identifiers (a meeting link, a bank's own number), but its sender is not a suspect and it fills no suspect
    field (review P0 2). A person who reported a loss (victim_report) is never a suspect either."""
    return _suspect_rule(case)


def incident_details(case: dict, intel: list[dict], scammer_turns: int) -> str:
    """Case summary for the NCRP 'incident details' field: banned symbols stripped, at least 200 characters.
    For a case that is not a confirmed scam it says so plainly instead (and is not padded)."""
    if case.get("imported"):
        return strip_banned(f"Imported transcript for case {case.get('id')}. Source and roles are user supplied. "
                            f"Assessment {assessment(case)}. No external delivery or provider verification. "
                            + ("Assistance, no suspect attribution." if case.get("victim_report") else "For review."))
    if case.get("victim_report"):
        if case.get("assistance_kind") in ("help", "possible_loss"):
            return strip_banned(f"Case {case.get('id')} is an assistance case. Loss has not been established. "
                                "The sender is not a suspect and no suspect identifiers are listed.")
        return strip_banned(
            f"Case {case.get('id')} over {case.get('channel')} is an assistance case. The sender reported possible harm. Financial loss is unverified. "
            f"The official reporting route is 1930 and cybercrime.gov.in. The sender is not a suspect and "
            f"no suspect identifiers are listed. Messages from the sender: {scammer_turns}.")
    if not is_suspect_case(case):
        return strip_banned(
            f"Case {case.get('id')} over {case.get('channel')} is not a confirmed scam "
            f"(verdict: {case.get('verdict') or 'unknown'}). It is not a suspect report: the sender is not "
            f"described as a suspect and no suspect identifiers are listed. Messages from the sender: {scammer_turns}.")
    text = strip_banned(case.get("summary") or "")
    if assessment(case) == "suspected":
        text = "Provisional lead. Fraud suspected and not confirmed. " + text
    kinds = sorted({i["kind"] for i in intel})
    extra = [
        f"The application recorded a conversation over {case.get('channel')} (case {case.get('id')}).",
        f"Scam type: {case.get('scam_type') or 'unknown'}. Verdict: {case.get('verdict') or 'unknown'}.",
        f"Sender messages recorded: {scammer_turns}.",
        f"Suspect identifiers collected: {len(intel)}" + (f" ({', '.join(kinds)})." if kinds else "."),
        "The observations establish what the sender said. Verify identity and transaction status independently.",
    ]
    for sentence in extra:
        if len(text) >= MIN_DETAILS:
            break
        text = (text + " " + strip_banned(sentence)).strip()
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
    if case.get("synthetic") and case.get("channel") == "call":
        lines.append("Synthetic call exercise. Fictional scenario.")
    if case.get("synthetic") and case.get("channel") == "telegram":
        lines.append("Synthetic Telegram exercise. Fictional scenario.")
    if messages:
        from app.models import MAX_TEXT_CHARS
        for m in messages:
            who = "Sender" if m.get("role") == "scammer" else "Persona"  # the record never pre-judges the sender
            body = m.get("text", "") or ""
            notes = []
            if m.get("provenance") == "imported":
                who = "Imported sender" if m.get("role") == "scammer" else "Imported assistant"
                notes.append("user-supplied, unverified source")
                if m.get("source_timestamp"):
                    notes.append("source time " + m["source_timestamp"])
            received = int(m.get("received_chars") or 0)
            if received > len(body):
                notes.append(f"TRUNCATED: {len(body)} of {received} characters received are stored")
            if m.get("role") == "scammer" and len(body) > MAX_TEXT_CHARS:
                notes.append(f"{len(body)} characters; detection and extraction read the first {MAX_TEXT_CHARS}")
            delivery = m.get("delivery") or ""
            if m.get("role") == "persona" and delivery in DELIVERY_NOTES:
                if case["channel"] == "call" and delivery == "unknown":
                    notes.append("playback unconfirmed")
                elif case["channel"] == "sms" and delivery == "failed":
                    notes.append("SMS failed")
                else:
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
    async with snapshot(store):
        return await _build_snapshot(store, case_id)


async def _build_snapshot(store, case_id: str) -> dict:
    case = await load_case(case_id)
    events = await case_events(case_id)
    messages = await store.list_messages(case_id)
    intel = intel_with_source(check_amounts(await store.list_intel(case_id), messages), events)
    msg_by_id = {m["id"]: m for m in messages}
    for i in intel:
        src = msg_by_id.get(i.get("message_id"))
        i["source_message"] = src["text"] if src else ""
        i["support"] = SUPPORT_SENDER if i.get("grounded", 1) else SUPPORT_MODEL
    from app.evidence import build_records, list_evidence_reviews
    item_reviews = await list_evidence_reviews(store, case_id)
    records = build_records(case, messages, intel, item_reviews)
    for r in records:
        src = msg_by_id.get(r["message_id"])
        r["source_message"] = src["text"] if src else ""
        r["support"] = SUPPORT_SENDER if r["grounded"] else (
            SUPPORT_MODEL if {"persona", "call_batch"} & set(r["reported_by"]) else SUPPORT_READING)
    scammer_turns = sum(1 for m in messages if m.get("role") == "scammer")
    state = await load_state(store, case, messages, intel, events)
    report, report_error = state["report"], state["error_code"]
    report_versions = [{"version": v["report"].get("version"), "generated_at": v["generated_at"],
                        "generated_by": v["report"].get("generated_by"),
                        "verdict_at_writing": v["report"].get("verdict_at_writing")} for v in state["versions"]]
    if state["status"] != "available" and report:
        case = {**case, "summary": ""}
    evidence_rows = await store.list_evidence(case_id) if hasattr(store, "list_evidence") else []
    report_files = [{"path": Path(r["path"]).name, "sha256": r["sha256"], "created_at": r.get("created_at")}
                    for r in evidence_rows if r.get("kind") == "report"]
    suspect = is_suspect_case(case)
    suspects = [r for r in records if r["suspect"]]
    ncrp = {
        "incident_datetime_ist": to_ist(incident_time(messages, events, case)),
        "incident_details": incident_details(case, suspects, scammer_turns),
    }
    for col, _, kinds in SUSPECT_FIELDS:  # only supported records (the sender's own words), excluding assistance
        ncrp[col] = "; ".join(v for r in suspects if r["kind"] in kinds for v in r["values"]) if suspect else ""
    decisions, legacy_verdicts = await decision_history(store, case, events)
    reviews = await store.list_reviews(case_id) if hasattr(store, "list_reviews") else []
    network = None
    if suspect:
        from app.networks import compute_networks, network_for_case
        network = network_for_case(await compute_networks(store), case_id)
    return {"suspect": suspect, "network": network, "case": case, "events": events, "messages": messages, "intel": intel, "report": report, "ncrp": ncrp,
            "records": records, "item_reviews": item_reviews,
            "communication_stats": await channel_stats(store, case, messages),
            "report_state": state,
            "report_status": "available" if state["status"] == "available" else (
                "stale" if report is not None else "unavailable"),
            "report_error": report_error, "report_versions": report_versions, "report_files": report_files,
            "reviews": reviews, "review_status": review_label(reviews),
            "decisions": decisions, "legacy_verdicts": legacy_verdicts,
            "generated_at": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
            "stamp": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"),
            "transcript": transcript_text(case, messages, events)}


async def decision_history(store, case: dict, events: list) -> tuple[list[dict], list]:
    """(committed fraud decisions, legacy detector events). The verdict history is the case's committed fraud
    transitions (case_transitions): a detector opinion the resolver discarded (stale, after a review, on a victim
    report) never appears as a decision. A case written before decisions were recorded (no transition, revision 0)
    falls back to its detector events, labelled as such."""
    rows = await store.list_transitions(case["id"]) if hasattr(store, "list_transitions") else []
    decisions = [r for r in rows if r.get("dimension") == "fraud"]
    if decisions or rows or case.get("decision_revision"):
        return decisions, []
    return [], [e for e in events if e.type == "scam.detected"]


REVIEW_LABELS = {"confirmed_scam": "confirmed scam", "not_scam": "not a scam", "needs_more_info": "needs more information"}


def review_label(reviews: list[dict]) -> str:
    """The latest human review as one line, or "unreviewed"."""
    if not reviews:
        return "unreviewed"
    r = reviews[-1]
    who = f" by {r['reviewer']}" if r.get("reviewer") else ""
    return f"{REVIEW_LABELS.get(r['decision'], r['decision'])}{who} at {to_ist(r.get('created_at'))}"


def reference(rec: dict) -> str:
    """Where a record comes from: case, message and characters of each source."""
    out = []
    for s in rec.get("sources") or []:
        span = s.get("span")
        out.append(f"case {s['case_id']} message {s['message_id']}" + (f" chars {span[0]}-{span[1]}" if span else ""))
    return "; ".join(out)


def history_text(rec: dict) -> str:
    return "; ".join(("reviewer selected " if h.get("how") == "review" else "")
                     + f"message {h['message_id']}: {h['previous']} -> {h['new']}" for h in rec.get("history") or [])


def record_note(rec: dict) -> str:
    parts = [rec["reason"]] if rec.get("reason") else []
    if rec.get("review"):
        r = rec["review"]
        parts.append(f"reviewer {r['decision']}" + (f" ({r['reviewer']})" if r.get("reviewer") else "")
                     + (f": {r['note']}" if r.get("note") else ""))
    return "; ".join(parts)


def render_csv(pack: dict) -> bytes:
    """One row per evidence record (UTF-8, no byte order mark; see CSV_ENCODING)."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    c, n = pack["case"], pack["ncrp"]
    base = [c["id"], c.get("channel"), pack["generated_at"], n["incident_datetime_ist"], n["incident_details"]]
    base += [n[col] for col, _, _ in SUSPECT_FIELDS]
    net_id = pack["network"]["network_id"] if pack.get("network") else ""
    report = (pack["report"] or {}) if pack["report_status"] == "available" else {}
    facts = [to_ist(c.get("created_at")), to_ist(c.get("completed_at")), c.get("interaction_type"),
             c.get("scam_type"), report.get("risk"), report.get("summary")]
    facts.extend(pack["communication_stats"].get(key) for key in COMMUNICATION_COLUMNS)
    for r in pack["records"] or [None]:
        if r is None:
            tail = [""] * 5 + [net_id, "", "", pack.get("review_status", "unreviewed")] + [""] * 5
        else:
            tail = [r["kind"], "; ".join(r["values"]), ", ".join(r["reported_by"]), to_ist(r.get("first_seen")),
                    r.get("source_message", ""), net_id, r["support"], r.get("role") or "unspecified",
                    pack.get("review_status", "unreviewed"), r["category"], r.get("method") or "", reference(r),
                    history_text(r), record_note(r)]
        tail.extend([assessment(c), "yes" if is_suspect_case(c) and assessment(c) == "suspected" else "no",
                     pack.get("report_state", {}).get("status", "not_generated")])
        tail.extend([pack.get("package_id", ""), (pack["report"] or {}).get("version", ""),
                     pack["report_state"]["revision"], c.get("completion_reason") or "",
                     "yes" if c.get("victim_report") else "no", "imported" if c.get("imported") else
                     "synthetic practice" if pack["communication_stats"].get("practice") else "channel"])
        w.writerow([_csv_cell(v) for v in base + tail + facts])
    return buf.getvalue().encode("utf-8")


def communication_lines(stats: dict) -> list[str]:
    """Explain the scope of the counts, including incomplete provider observations."""
    if "imported_sender" in stats:
        return [f"Imported lines from sender {stats['imported_sender']}, assistant {stats['imported_assistant']}. "
                "No messages exchanged through this service."]
    lines = [f"Incoming {stats['incoming']}. Outgoing responses recorded {stats['outgoing']}, including unsent ones."]
    if stats.get("practice"):
        lines.append("Synthetic practice. Fictional scenario only.")
    duration = stats["duration_seconds"]
    if "playback_source" in stats:
        if stats.get("voice_transport") == "gather":
            lines.append("Twilio speech turns. Returning a reply does not confirm playback.")

        lines.append(f"Final transcript segments {stats['final_transcript_segments']}. "
                     + (f"Provider-reported call duration {duration} s." if duration is not None
                        else "Call duration unavailable."))
        unit = "audio responses" if stats["playback_source"] == "persona.playback" else "transcript lines"
        lines.append(f"Playback by {unit}. Played {stats['played']}, interrupted {stats['interrupted']}, "
                     f"cleared {stats['cleared']}, unconfirmed {stats['unknown']}.")
        return lines
    if duration is not None:
        lines.append(f"Elapsed time from case creation to completion {duration:g} s.")
    if "delivered" in stats:
        lines.append(f"SMS accepted by provider {stats['accepted']}. Delivery confirmed {stats['delivered']}. "
                     "Accepted messages can later fail.")
        for key, label in (("estimated_segments", "Estimated"), ("reported_segments", "Provider-reported")):
            count = stats[key]
            coverage = f"{count} across {stats[key + '_replies']} replies" if count is not None else "unavailable"
            lines.append(f"{label} SMS segments {coverage}.")
    elif "accepted" in stats:
        lines.append(f"Telegram accepted {stats['accepted']}. No delivery or read receipts are available.")
    elif "returned" in stats:
        lines.append(f"Returned by the API {stats['returned']}.")
    lines.append(f"Failed {stats['failed']}, canceled {stats['canceled']}, pending submission or acceptance "
                 f"{stats['pending']}, unknown {stats['unknown']}.")
    return lines


def _find_font() -> Optional[str]:
    for p in [os.getenv("PDF_FONT_PATH", "")] + FONT_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    return None


def _latin1(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch if ord(ch) < 256 else ("" if unicodedata.combining(ch) else "?") for ch in norm)


@lru_cache(maxsize=8)
def _font_cmap(path: str) -> Optional[frozenset]:
    """Code points the font has glyphs for, or None when the font cannot be read."""
    try:
        from fontTools.ttLib import TTFont
        return frozenset(TTFont(path, fontNumber=0, lazy=True).getBestCmap() or {})
    except Exception:
        return None


def _shaping_available() -> bool:
    """Devanagari needs text shaping (conjuncts, vowel signs before the consonant); fpdf2 does it with uharfbuzz."""
    try:
        import uharfbuzz  # noqa: F401
        return True
    except ImportError:
        return False


def pdf_cleaner(font: Optional[str]) -> tuple[Callable[[str], str], bool]:
    """(clean, devanagari_drawn) for the PDF font. Without glyphs or shaping, Devanagari drawn by fpdf2 is blank
    or misordered, which in evidence is worse than nothing: each Devanagari run becomes DEVANAGARI_MARK instead.
    Other characters the font lacks become '?' (the Latin-1 core font transliterates)."""
    if font:
        cmap = _font_cmap(font)
        drawn = bool(cmap) and _shaping_available() and all(cp in cmap for cp in (0x0915, 0x093F, 0x094D))

        def clean(text: str) -> str:
            text = text if drawn else _DEVANAGARI_RE.sub(DEVANAGARI_MARK, text)
            if not cmap:
                return text
            return "".join(ch if ord(ch) in cmap or ch in "\n\r\t" else "?" for ch in text)
        return clean, drawn
    return (lambda text: _latin1(_DEVANAGARI_RE.sub(DEVANAGARI_MARK, text))), False


def render_pdf(pack: dict, csv_sha: str, transcript_sha: str) -> bytes:
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=17)
    pdf.set_margins(15, 15, 15)
    font = _find_font()
    clean, devanagari_drawn = pdf_cleaner(font)
    if font:
        pdf.add_font("U", "", font)
        family = "U"
        if devanagari_drawn:
            pdf.set_text_shaping(True)
    else:
        family = "helvetica"
    pdf.add_page()

    def heading(text: str) -> None:
        if pdf.will_page_break(22):
            pdf.add_page()
        pdf.ln(3)
        pdf.set_text_color(24, 80, 105)
        pdf.set_font(family, size=13)
        pdf.multi_cell(0, 7, clean(text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(29, 43, 59)
        pdf.set_font(family, size=9)

    def para(text: str) -> None:
        pdf.multi_cell(0, 5, clean(text or ""), new_x="LMARGIN", new_y="NEXT")

    def table(rows: list[list[str]], widths: tuple) -> None:
        head = FontFace(emphasis="", fill_color=(224, 239, 245))  # no bold face is loaded for the Unicode font
        with pdf.table(col_widths=widths, text_align="LEFT", line_height=5, headings_style=head) as t:
            for r in rows:
                row = t.row()
                for cell in r:
                    row.cell(clean("" if cell is None else str(cell)))

    c, n = pack["case"], pack["ncrp"]
    pdf.set_font(family, size=16)
    pdf.multi_cell(0, 9, clean(f"SCAM-BAIT evidence pack: case {c['id']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, size=9)
    if pack.get("package_id"):
        para("Evidence package " + pack["package_id"])
    if c["channel"] == "playground":
        para(f"Generated {pack['generated_at']}. Demonstration only. No complaint was filed.")
    else:
        para(f"Generated {pack['generated_at']}. For filing on cybercrime.gov.in (NCRP) or with 1930.")
    if not font:
        para("Note: no Unicode font was found, so non Latin-1 characters are transliterated or shown as '?'. "
             "The CSV and the transcript (see the SHA-256 values below) hold the exact text.")
    else:
        para("The CSV and the transcript (see the SHA-256 values below) hold the exact text of every item.")
    if not devanagari_drawn and _DEVANAGARI_RE.search(pack["transcript"] + json.dumps(pack["records"], ensure_ascii=False)
                                                      + (c.get("summary") or "")):
        para(f"Devanagari text cannot be drawn correctly in this PDF (the font lacks the glyphs or text shaping is "
             f"not available), so each Devanagari passage is shown as {DEVANAGARI_MARK}. The CSV and the "
             f"transcript ({CSV_ENCODING}) hold it exactly.")

    heading("Case facts")
    para(f"Report status: {pack['report_state']['status']}. Report version: {(pack['report'] or {}).get('version', 'none')}.")
    para(f"Case revision: {pack['report_state']['revision']}")
    if c.get("completion_reason"):
        para(f"Completion reason: {c['completion_reason']}")
    if c.get("imported"):
        para("Imported transcript. Sender roles and timestamps are user supplied and unverified.")
    table([["Field", "Value"], ["Case id", c["id"]], ["Channel", c.get("channel")], ["Status", c.get("status")],
           ["Interaction", c.get("interaction_type")], ["Scam type", c.get("scam_type")], ["Assessment", assessment(c)],
           ["Opened", to_ist(c.get("created_at"))], ["Completed", to_ist(c.get("completed_at")) or "Unavailable"],
           ["Last update", to_ist(c.get("updated_at"))]], (35, 145))

    heading("Channel activity at export")
    for line in communication_lines(pack["communication_stats"]):
        para(line)

    suspect = pack.get("suspect", True)
    heading("NCRP / 1930 fields")
    if suspect and assessment(c) == "suspected":
        para("Provisional lead. Fraud is suspected and has not been confirmed.")
    if not suspect:
        para(f"This case is not a confirmed scam (verdict: {c.get('verdict') or 'unknown'}). It is not a suspect "
             "report and should not be filed as one. No suspect fields are filled.")
    rows = [["Field", "Value"], ["Incident date and time", n["incident_datetime_ist"]],
            ["Incident details", n["incident_details"]]]
    from app.evidence import ROLE_LABELS

    def with_roles(col: str, kinds: tuple) -> str:
        """The NCRP value, each identifier followed by its role as the sender used it (PDF only)."""
        if not n[col]:
            if pack["case"].get("victim_report"):
                return "assistance case: no suspect"
            return "none collected" if suspect else "not a suspect case"
        items = [r for r in pack["records"] if r["kind"] in kinds and r["suspect"]]
        return "; ".join(f"{'; '.join(r['values'])} ({ROLE_LABELS.get(r.get('role') or 'unspecified', 'role not stated')})"
                         for r in items)

    rows += [[label, with_roles(col, kinds)] for col, label, kinds in SUSPECT_FIELDS]
    table(rows, (45, 135))

    from app.evidence import CATEGORY_LABELS, SUPPORTED
    records = pack["records"]
    found = [r for r in records if r["category"] in SUPPORTED]
    unverified = [r for r in records if r["category"] == "unverified"]
    rejected = [r for r in records if r["category"] == "rejected"]
    corrected = [r for r in records if r.get("history")]
    heading("Extracted intel" if suspect else "Identifiers seen in the chat (not suspects)")
    if found:
        para("Every item below is in the sender's own words at the message and characters given. The role is read "
             "from the sender's own words (for example a number to call back is a contact, not a payment "
             "destination); 'role not stated' means the message does not say. Categories: "
             + "; ".join(CATEGORY_LABELS[k] for k in sorted({r['category'] for r in found})) + ".")
        table([["Kind", "Value", "Category", "Role", "Source", "Source message"]] +
              [["; ".join([r["kind"], r.get("method") or ""]).strip("; "), "; ".join(r["values"]),
                r["category"].replace("_", " "), ROLE_LABELS.get(r.get("role") or "unspecified", "role not stated"),
                reference(r), (r.get("source_message") or "")[:300]]
               for r in found], (22, 34, 22, 24, 30, 48))
    else:
        para("No intel items were extracted.")
    for reviewer in (False, True):
        changes = [[r["kind"], h["previous"], h["new"], f"message {h['message_id']}"]
                   for r in corrected for h in r["history"] if (h.get("how") == "review") == reviewer]
        if changes:
            heading("Corrections made by a reviewer" if reviewer else "Corrections made by the sender")
            para("Earlier values remain in the audit history. The reference identifies the source of the replacement.")
            table([["Kind", "Previous", "New", "Source"]] + changes, (25, 55, 55, 45))
    if unverified:
        heading("Unverified suggestions (not evidence)")
        para("A model reported these values without a sender message that contains them, or the sender's words "
             "could not be read with certainty. They are not listed as suspect identifiers and do not link cases. "
             "Check the transcript before using any of them.")
        table([["Kind", "Value", "Reported by", "Why"]] +
              [[r["kind"], "; ".join(r["values"]), ", ".join(r["reported_by"]), record_note(r)] for r in unverified],
              (25, 55, 30, 70))
    if rejected:
        heading("Rejected values (not evidence)")
        table([["Kind", "Value", "Why", "Source"]] +
              [[r["kind"], "; ".join(r["values"]), record_note(r), reference(r)] for r in rejected],
              (25, 55, 55, 45))

    heading("Network leads")
    net = pack.get("network")
    if c["channel"] == "playground":
        para("Private demonstration sessions are excluded from shared network leads.")
    elif not suspect:
        para("No suspect attribution. Excluded from network leads.")
    elif net:
        para(f"Network {net['network_id']} (a lead for review, not a finding): {len(net['case_ids'])} eligible "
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

    deterministic = isinstance(pack["report"], dict) and pack["report"].get("generated_by") == "deterministic"
    heading("Summary" if deterministic else "Summary (model-written)")
    para(c.get("summary") or "No summary yet.")
    heading("Case record" if deterministic else "Case report (model-written)")
    status = pack.get("report_status", "available" if pack["report"] is not None else "unavailable")
    if pack["report"] is None:
        why = f" (the report model did not answer: {pack['report_error']})" if pack.get("report_error") else ""
        para(f"Report unavailable{why}. This package is complete without it: the identifier table and the "
             "transcript are the record.")
    else:
        if status == "stale":
            para("Outdated historical report. " + (pack["report_state"]["error"] or "Case information changed.")
                 + " Generated " + to_ist(pack["report_state"]["generated_at"]))
        if not suspect and pack["case"].get("victim_report"):
            para("This is an assistance case: any suspect list in the report below is not used.")
        if deterministic:
            para("Generated from the recorded case state without a model request.")
        else:
            para("Written by a language model from the transcript. Where it differs from the identifier table and "
                 "the transcript, the table and the transcript are the record.")
        rep = pack["report"]
        if isinstance(rep, dict) and "communication_stats" in rep:
            para("The report records counts at generation time. See Channel activity at export for later receipts.")
        if isinstance(rep, str):
            para(rep)
        else:
            para(rep.get("summary"))
            for point in rep.get("key_points") or []:
                para("- " + point)
            for key in ("modus_operandi", "risk", "recommended_action"):
                if rep.get(key):
                    para(key.replace("_", " ").capitalize() + ": " + str(rep[key]))
            if rep.get("participant"):
                para("Participant intent: " + rep["participant"]["intent"].replace("_", " "))
            if rep.get("checklist"):
                plan = rep["checklist"]
                para(f"Objectives established: {plan['established']} of {plan['applicable']}. "
                     f"Permitted action: {plan['next_action'].replace('_', ' ')}.")
            facts = rep.get("analytics") or {}
            if facts.get("financial"):
                heading("Financial mentions")
                para("Amounts come from participant statements. Payment and loss are not independently verified.")
                table([["Amount", "Context", "Source message", "Corrections"]] +
                      [[m["value"] or "Unspecified", m["role"].replace("_", " "), m["message_id"],
                        ", ".join(map(str, m["correction_message_ids"]))] for m in facts["financial"]],
                      (44, 44, 42, 50))
            if facts.get("unresolved"):
                para("Open questions: " + ", ".join(x.replace("_", " ") for x in facts["unresolved"]))
            if facts.get("related"):
                para(f"Related investigations at generation: {len(facts['related'])}. "
                     "These links do not establish identity.")
    if pack.get("report_files"):
        para("Every report version is kept in the case evidence log, including versions written before a "
             "correction or a review: " + "; ".join(f"{f['path']} (SHA-256 {f['sha256']})"
                                                    for f in pack["report_files"]) + ".")

    heading("Verdict history")
    if pack["decisions"]:
        para("Committed changes of the fraud assessment, in order (the case's transition log). Detector opinions "
             "that were not applied, for example an outdated result or one that arrived after a review, are not "
             "decisions and are not listed.")
        table([["Time", "Assessment", "Reason", "Decided by", "Explanation"]] +
              [[to_ist(d.get("created_at") or d.get("ts")), f"{d.get('from_value')} -> {d.get('to_value')}",
                d.get("reason_code", ""), d.get("source", ""), d.get("explanation", "")] for d in pack["decisions"]],
              (36, 38, 34, 22, 50))
    elif pack.get("legacy_verdicts"):
        para("This case was recorded before decisions were logged; these are its detector results.")
        table([["Time", "Stage", "qwen (Cerebras)", "Decisions", "Verdict", "Decided by"]] +
              [[to_ist(e.ts), e.data.get("stage", "") + (" re-check" if e.data.get("recheck") else ""),
                _p(e.data.get("p_cerebras")), "unavailable" if e.data.get("decisions_available") is False else _p(e.data.get("p_decisions")),
                e.data.get("verdict", ""), e.data.get("decided_by", "")] for e in pack["legacy_verdicts"]],
              (40, 25, 28, 27, 25, 35))
    else:
        para("No fraud decision recorded.")

    heading("Full transcript")
    para(pack["transcript"])

    heading("Integrity")
    if pack.get("package_id"):
        para(f"Evidence package {pack['package_id']}: this PDF, the CSV and the transcript were generated together "
             "from one snapshot of the case. Every download of this package returns the same files.")
    para(f"SHA-256 of the CSV export ({CSV_ENCODING}): {csv_sha}")
    para(f"SHA-256 of the transcript text ({CSV_ENCODING}): {transcript_sha}")
    para(f"Generated {pack['generated_at']}. The SHA-256 of this PDF is recorded in the package manifest and the "
         "case evidence log.")
    para(HASH_NOTE)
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
        "format_version": 3,
        "communication_stats": pack["communication_stats"],
        "case": {k: c.get(k) for k in ("id", "channel", "external_id", "status", "scam_type", "verdict", "summary",
                                       "created_at")},
        "messages": [{k: m.get(k) for k in ("id", "role", "text", "ts", "received_chars", "delivery")}
                     for m in pack["messages"]],
        "intel": [{k: i.get(k) for k in ("kind", "value", "message_id", "first_seen", "grounded", "role", "source")}
                  for i in pack["intel"]],
        "decisions": [d.get("id") for d in pack.get("decisions") or []],
        "verdicts": [e.id for e in pack.get("legacy_verdicts") or []],
        "report": pack.get("report"),
        "network": pack.get("network"),
        "reviews": [{k: r.get(k) for k in ("id", "decision", "note", "reviewer", "created_at")}
                    for r in pack.get("reviews") or []],
        "transcript_events": [e.id for e in pack["events"] if e.type == "transcript.final"],
        "records": [{k: r.get(k) for k in ("kind", "values", "category", "method", "sources", "history", "review",
                                           "suspect", "role")} for r in pack.get("records") or []],
        "report_status": [pack.get("report_status"), pack.get("report_error")],
        "revision": pack["report_state"]["revision"], "freshness": pack["report_state"]["status"],
        "report_files": [f["sha256"] for f in pack.get("report_files") or []],
    }
    return sha256_bytes(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8"))


def _write_file(folder: Path, name: str, data: bytes) -> dict:
    path = folder / name
    tmp = folder / (name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)  # never a half-written file under the final name
    return {"name": name, "path": str(path), "sha256": sha256_bytes(data), "bytes": len(data)}


def _read_package(folder: Path, fingerprint: str) -> Optional[dict]:
    try:
        manifest = json.loads((folder / MANIFEST).read_text("utf-8"))
        if (not isinstance(manifest["files"], dict)
                or manifest["case_id"] != folder.parent.name or manifest["package_id"] != folder.name
                or manifest["content_sha256"] != fingerprint or set(manifest["files"]) != {"transcript", "csv", "pdf"}):
            return None
        for f in manifest["files"].values():
            # A restored or moved manifest must never direct downloads to a different storage root.
            path = folder / f["name"]
            if path.parent != folder or str(path) != f["path"] or path.is_symlink():
                return None
            data = path.read_bytes()
            if len(data) != f["bytes"] or sha256_bytes(data) != f["sha256"]:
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
        store = get_runtime().store
        manifest = _read_package(folder, fingerprint)
        if manifest is not None:
            # A filesystem snapshot can be newer than the restored database.
            logged = {(row["kind"], row["path"], row["sha256"]) for row in await store.list_evidence(case_id)}
            if all((kind, f["path"], f["sha256"]) in logged for kind, f in manifest["files"].items()):
                return manifest
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        base = f"{case_id}_{pack['stamp']}"
        transcript = _write_file(folder, base + "_transcript.txt", pack["transcript"].encode("utf-8"))
        pack["package_id"] = package_id
        csv_file = _write_file(folder, base + ".csv", render_csv(pack))
        pdf_bytes = await asyncio.to_thread(render_pdf, pack, csv_file["sha256"], transcript["sha256"])
        pdf_file = _write_file(folder, base + ".pdf", pdf_bytes)
        manifest = {
            "package_id": package_id, "case_id": case_id, "content_sha256": fingerprint,
            "channel": pack["case"]["channel"], "completion_reason": pack["case"].get("completion_reason"),
            "created_at": pack["case"].get("created_at"), "completed_at": pack["case"].get("completed_at"),
            "communication_stats": pack["communication_stats"],
            "generated_at_ist": pack["generated_at"], "verdict": pack["case"].get("verdict") or "unknown",
            "suspect_report": pack["suspect"], "fraud_assessment": assessment(pack["case"]),
            "provisional": pack["suspect"] and assessment(pack["case"]) == "suspected",
            "report_version": (pack["report"] or {}).get("version"),
            "victim_assistance": bool(pack["case"].get("victim_report")),
            "report_state": pack["report_state"]["status"], "revision": pack["report_state"]["revision"],
            "review_status": pack["reviews"][-1]["decision"] if pack["reviews"] else "unreviewed",
            "review": pack["review_status"],
            "report": {"status": pack["report_status"], "error": pack["report_error"],
                       "versions": [v["version"] for v in pack["report_versions"]]},
            "evidence_categories": {k: sum(1 for r in pack["records"] if r["category"] == k) for k in CATEGORIES},
            "encoding": CSV_ENCODING,
            "hash_note": HASH_NOTE,
            "files": {"transcript": transcript, "csv": csv_file, "pdf": pdf_file},
        }
        for kind in ("transcript", "csv", "pdf"):
            await store.add_evidence(case_id, kind, manifest["files"][kind]["path"], manifest["files"][kind]["sha256"])
        # Publish only after all three references are committed.
        _write_file(folder, MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        return manifest


async def export_case(case_id: str, with_pdf: bool) -> dict:
    """Files of the current package: the same bytes and hashes on every download until the case changes."""
    m = await evidence_package(case_id)
    files = m["files"]
    headers = {"X-Package-Id": m["package_id"], "X-Report-Version": str(m["report_version"] or ""),
               "X-Case-Revision": m["revision"], "X-Report-Status": m["report_state"]}
    out = {"package_id": m["package_id"], "headers": headers, "transcript": files["transcript"], "csv": files["csv"],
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
                     {"X-Transcript-SHA256": out["transcript"]["sha256"], **out["headers"]})


@router.get("/api/v1/cases/{case_id}/export.pdf")
async def export_pdf(case_id: str) -> Response:
    out = await export_case(case_id, with_pdf=True)
    return _download(out["pdf_bytes"], "application/pdf", out["name"] + ".pdf", out["pdf"]["sha256"],
                     {"X-CSV-SHA256": out["csv"]["sha256"], "X-Transcript-SHA256": out["transcript"]["sha256"],
                      **out["headers"]})


@router.get("/api/v1/cases/{case_id}/evidence-package")
async def evidence_package_manifest(case_id: str) -> dict:
    """The manifest of the current evidence package: package id, content hash, generation time, verdict, review
    status and the name and SHA-256 of the transcript, CSV and PDF (paths are server-side and left out)."""
    m = await evidence_package(case_id)
    return {**m, "files": {k: {"name": f["name"], "sha256": f["sha256"], "bytes": f["bytes"]}
                           for k, f in m["files"].items()}}

def report_json(case_id: str, state: dict, version: int | None) -> Response:
    """An explicit historical selection never borrows the latest case facts."""
    selected = state.get("report")
    generated = state.get("generated_at")
    if version is not None:
        prior = next((v for v in state["versions"] if v["report"].get("version") == version), None)
        if not prior:
            raise HTTPException(404, "Report version unavailable.")
        selected, generated = prior["report"], prior["generated_at"]
    current = state["status"] == "available" and selected == state.get("report")
    if not selected or not current and version is None:
        raise HTTPException(409, "Current report unavailable.")
    number = selected.get("version")
    body = {"case_id": case_id, "generated_at": generated, "status": "available" if current else "historical",
            "report": selected}
    data = json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    return _download(data, "application/json", f"{case_id}-v{number}.json", sha256_bytes(data),
                     {"X-Report-Version": str(number), "X-Report-Status": body["status"]})


@router.get("/api/v1/cases/{case_id}/export.json")
async def export_json(case_id: str, version: int | None = None) -> Response:
    return report_json(case_id, (await build_pack(case_id))["report_state"], version)
