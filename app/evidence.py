"""Source grounding for intel (review P0 3).

The regex extractor reads one sender message, so its values come from that message by construction. The persona
model and the call batch model report identifiers too, and a model can return a valid-looking value that nobody
sent (a syntactically perfect email after "Good morning"). Such a value must never become evidence.

find_source() looks for the value in the sender's own messages (role "scammer" in the store), oldest first, and
returns the id of the first message that contains it. A model value with no source message is kept only as an
unverified suggestion (intel_items.grounded = 0): it fills no suspect field, links no network, is not pinned as a
persona key fact and is listed apart in exports.

Matching is literal per kind first, after the same light normalisation the validators apply (digits for phones and
account numbers, case-insensitive text for IDs, names and links), exactly as before. Only when no sender message
contains the value literally, a spoken form counts (Defect 9): "nine eight seven six five four three two one zero",
"98 76 54 32 10" or "rahul dot demo at the rate example dot com", read by app/extraction/spoken.py, and a value the
sender corrected ("sorry, last digit is 4"). find_source_detail() says which method matched. An unverified spoken
reading (an account number said as words, a doubtful start of an address) never grounds anything, and persona
lines are never read.

Evidence records (Section 14) put each identifier of a case in exactly one category: observed, normalised,
supported_by_transcript, unverified, corrected, rejected or human_reviewed, each supported record with its case,
message and character span. SHA-256 values in exports are integrity checks on the files, nothing more.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

from app.extraction.money import amount_span

_SEP_RE = re.compile(r"[\s().-]")
_WS_RE = re.compile(r"\s+")


def _digits_in(text: str, digits: str, trunk_prefix: bool = False) -> bool:
    """digits appear as one run in text once spaces, dashes, dots and brackets are removed. trunk_prefix (phones):
    a +91, 91 or 0 written in front of the 10 digits is allowed ("+91 90000 00001")."""
    if not digits:
        return False
    compact = _SEP_RE.sub("", text)
    prefix = r"(?:\+?91|0)?" if trunk_prefix else ""
    return re.search(rf"(?<!\d){prefix}{re.escape(digits)}(?!\d)", compact) is not None


def _text_in(text: str, value: str) -> bool:
    v = _WS_RE.sub(" ", value).strip().lower()
    return bool(v) and v in _WS_RE.sub(" ", text).lower()


def supports(kind: str, value: str, text: str) -> bool:
    """True when the sender text literally contains the (validated) value."""
    if not value or not text:
        return False
    if kind == "phone":
        d = re.sub(r"\D", "", value)[-10:]
        return len(d) == 10 and _digits_in(text, d, trunk_prefix=True)
    if kind in ("bank_account", "card"):
        return _digits_in(text, re.sub(r"\D", "", value))
    if kind == "amount":
        return amount_span(value, text) is not None
    if kind == "ifsc":
        return value.upper().replace(" ", "") in text.upper().replace(" ", "")
    if kind in ("url", "apk"):
        bare = re.sub(r"^https?://", "", value, flags=re.IGNORECASE).rstrip("/")
        return _text_in(text, bare)
    return _text_in(text, value)  # upi, email, social_handle, crypto_wallet, name, organisation, codes


@dataclass(frozen=True)
class SourceMatch:
    """Where a value is in the sender's words. method: literal, or the spoken reading (spoken_digits_en,
    spoken_digits_hi, mixed, spaced_digits, spoken_punctuation, correction). status: observed (literal),
    normalised or corrected. span: characters in the first source message, when known."""
    message_id: Optional[int]
    method: str
    status: str
    message_ids: tuple
    span: Optional[tuple[int, int]]


def literal_span(kind: str, value: str, text: str) -> Optional[tuple[int, int]]:
    """Characters of text where the (validated) value is written, or None."""
    if not value or not text:
        return None
    if kind in ("phone", "bank_account", "card"):
        d = re.sub(r"\D", "", value)
        d = d[-10:] if kind == "phone" else d
        m = re.search(r"(?<!\d)" + r"[\s().-]*".join(d) + r"(?!\d)", text) if d else None
        return m.span() if m else None
    if kind in ("url", "apk"):
        value = re.sub(r"^https?://", "", value, flags=re.IGNORECASE).rstrip("/")
    if kind == "amount":
        return amount_span(value, text)
    i = text.lower().find(value.lower())
    return (i, i + len(value)) if i >= 0 else None


def _senders(messages: Iterable[dict]) -> list[dict]:
    return sorted((m for m in messages if m.get("role") == "scammer"), key=lambda m: m.get("id") or 0)


def find_source_detail(kind: str, value: str, messages: Iterable[dict]) -> Optional[SourceMatch]:
    """Where the sender gave value: the oldest sender message that contains it literally, else the spoken form that
    reads as it (normalised or corrected, never unverified). None when the sender's words do not support it."""
    senders = _senders(messages)
    for m in senders:
        text = str(m.get("text") or "")
        if kind == "amount":
            span = amount_span(value, text)
            if span:
                return SourceMatch(m.get("id"), "literal", "observed", (m.get("id"),), span)
            continue
        if supports(kind, value, text):
            return SourceMatch(m.get("id"), "literal", "observed", (m.get("id"),), literal_span(kind, value, text))
    from app.extraction.spoken import spoken_support
    c = spoken_support(kind, value, senders)
    if c is None:
        return None
    return SourceMatch(c.sources[0].message_id, c.method, c.status, tuple(c.message_ids), c.span)


def find_source(kind: str, value: str, messages: Iterable[dict]) -> Optional[int]:
    """Id of the oldest sender message that contains value (literally, or else in a spoken form), or None.
    messages: store rows {id, role, text}."""
    d = find_source_detail(kind, value, messages)
    return d.message_id if d else None


def intel_with_source(intel: list[dict], events: list) -> list[dict]:
    """intel_items rows plus the extraction source (regex, persona, call_batch) from intel.extracted events."""
    src = {}
    for e in events:
        if e.type == "intel.extracted":
            src.setdefault((e.data.get("kind"), e.data.get("value")), e.data.get("source"))
    return [{**row, "source": src.get((row.get("kind"), row.get("value")))} for row in intel]


async def sourced_intel(store, case_id: str) -> list[dict]:
    rows = await store.list_intel(case_id)
    if not hasattr(store, "extraction_events"):
        return rows
    return intel_with_source(rows, await store.extraction_events(case_id))


def check_amounts(intel: Iterable[dict], messages: Iterable[dict]) -> list[dict]:
    """Revalidate amounts against their cited sender message, including pre-fix
    integer prefixes. Never edit persisted history or upgrade a model suggestion."""
    senders = {m.get("id"): m for m in _senders(messages)}
    checked = []
    for row in intel:
        if row["kind"] != "amount":
            checked.append(row)
            continue
        source = senders.get(row.get("message_id"))
        span = None
        if source and row.get("grounded", 1) and source.get("case_id", row.get("case_id")) == row.get("case_id"):
            span = amount_span(row["value"], source.get("text") or "")
        checked.append(dict(row, grounded=int(bool(span)), span=list(span) if span else None))
    return checked


# ---------------------------------------------------------------------------------------------------------------
# Roles (review P0 4): what the sender used an identifier for, read from the sender's own sentence. Recognising a
# phone number is half the job; a callback number is not a payment destination. Deterministic cue words only; the
# cue closest to the value in its sentence wins, and with no cue the role is "unspecified" (never guessed).
# ---------------------------------------------------------------------------------------------------------------
ROLE_LABELS = {
    "payment_destination": "payment destination",
    "contact": "contact number or address",
    "app_download": "app download",
    "link_to_open": "link to open",
    "claimed_identity": "name the sender gave for themselves",
    "account_holder": "account holder name",
    "other_person": "another person named",
    "claimed_organisation": "organisation the sender claims",
    "requested_amount": "amount asked for",
    "unspecified": "role not stated",
}

_PAY = (r"pay|paying|payment|transfer|deposit|send\s+(?:the\s+)?(?:money|amount|fees?|rs|inr)|send\s+\d|collect"
        r"|invest|bhejo|bhej\s+do|jama|daalo|gpay|google\s*pay|phone\s*pe|phonepe|paytm|bhim")
_CONTACT = (r"call|calling|contact|whats\s*app|message|msg|sms|text\s+me|reach|helpline|ring|dial|mail|e-?mail"
            r"|write\s+to|dm|telegram|baat\s+karo|phone\s+karo|call\s+karo|number\s+par")
_CUES: dict[str, dict[str, str]] = {
    "phone": {"payment_destination": _PAY, "contact": _CONTACT},
    "upi": {"payment_destination": _PAY},
    "bank_account": {"payment_destination": _PAY + r"|account|a/c|beneficiary"},
    "ifsc": {"payment_destination": _PAY + r"|ifsc|account|a/c|beneficiary"},
    "card": {"payment_destination": _PAY},
    "crypto_wallet": {"payment_destination": _PAY + r"|usdt|wallet|crypto"},
    "email": {"contact": _CONTACT},
    "social_handle": {"contact": _CONTACT + r"|follow|add|join"},
    "url": {"app_download": r"download|install|apk|\bapp\b", "link_to_open": r"click|open|visit|join|log\s*in|login"
            r"|verify|register|fill|link|website|site"},
    "apk": {"app_download": r"download|install|apk|\bapp\b"},
    "name": {"claimed_identity": r"i\s+am|i'm|my\s+name|this\s+is|speaking|main\s+hoon|mera\s+naam",
             "account_holder": r"account\s+name|name\s+on|beneficiary|account\s+holder|a/c\s+name|bank\s+transfer"
             r"|account",
             "other_person": r"admin|manager|officer|sir|madam|team|colleague|contact"},
    "amount": {
        "requested_amount": r"(?:pay|transfer|deposit|invest|investment|fees?|charge|fine|minimum|send|bhejo|jama)\b",
        "unspecified": (r"(?:paid|sent|transferred|deposited|received|refunded|reward|prize|win|won|earn|income"
                        r"|salary|return|profit|balance|refund|receive|pay you|send you)\b"),
    },
}
_DEFAULT_ROLE = {"organisation": "claimed_organisation", "apk": "app_download"}
_CUE_RE = {k: {role: re.compile(r"\b(?:" + rx + r")", re.IGNORECASE) for role, rx in roles.items()}
           for k, roles in _CUES.items()}
_SENTENCE_RE = re.compile(r"[^\n!?]+?(?:[.!?](?=\s|$)|\n|$)")


def _value_pos(kind: str, value: str, sentence: str) -> int:
    """Index of the value in its sentence (digit kinds allow separators between digits); -1 if not found."""
    if kind in ("phone", "bank_account", "card"):
        d = re.sub(r"\D", "", value)
        d = d[-10:] if kind == "phone" else d
        m = re.search(r"[\s().-]*".join(d), sentence) if d else None
        return m.start() if m else -1
    if kind in ("url", "apk"):
        value = re.sub(r"^https?://", "", value, flags=re.IGNORECASE).rstrip("/")
    return sentence.lower().find(value.lower())


def _nearest_cue(cues: dict, sentence: str, pos: int, default: str) -> str:
    best: tuple[int, int, str] | None = None
    for role, rx in cues.items():
        for m in rx.finditer(sentence):
            before = m.start() < pos
            dist = pos - m.end() if before else m.start() - pos
            key = (max(dist, 0), 0 if before else 1, role)
            if best is None or key < best:
                best = key
    return best[2] if best else default


def infer_role(kind: str, value: str, text: str) -> str:
    """Role of value in the sender's message text. The cue nearest the value in the same sentence decides; a cue
    before the value wins a tie. No cue: the kind's default or "unspecified". A value the text holds only in a
    spoken form ("call me on nine eight seven ...") is placed where it was spoken."""
    cues = _CUE_RE.get(kind)
    default = _DEFAULT_ROLE.get(kind, "unspecified")
    if kind == "url" and value.split("?", 1)[0].split("#", 1)[0].lower().endswith(".apk"):
        return "app_download"  # a link to an APK file is an app download whatever the sentence calls it
    if not cues or not text or not value:
        return default
    if kind == "amount":
        # Locate the complete expression before splitting clauses. A period
        # in "Rs. 499.99" and commas in Indian grouping belong to the amount.
        span = amount_span(value, text)
        if not span:
            return default
        start, end = span
        before = re.split(r"[.,;!?\n]", text[:start])[-1]
        after = re.split(r"[.,;!?\n]", text[end:], maxsplit=1)[0]
        return _nearest_cue(cues, before + text[start:end] + after, len(before), default)
    for sm in _SENTENCE_RE.finditer(text):
        sentence = sm.group(0)
        if not supports(kind, value, sentence):
            continue
        pos = _value_pos(kind, value, sentence)
        if pos < 0:
            continue
        return _nearest_cue(cues, sentence, pos, default)
    from app.extraction.spoken import spoken_support
    c = spoken_support(kind, value, [{"id": None, "role": "scammer", "text": text}])
    if c is not None and c.span is not None:
        for sm in _SENTENCE_RE.finditer(text):
            if sm.start() <= c.span[0] < sm.end():
                return _nearest_cue(cues, sm.group(0), c.span[0] - sm.start(), default)
    return default


# ---------------------------------------------------------------------------------------------------------------
# Evidence records (Section 14): one record per (kind, normalised value) of a case, in exactly one category, every
# supported record traceable to its case, message and characters. Built from the stored rows on every export, so
# the record always matches the transcript it is exported with.
# ---------------------------------------------------------------------------------------------------------------
CATEGORIES = ("observed", "normalised", "supported_by_transcript", "unverified", "corrected", "rejected",
              "human_reviewed")
CATEGORY_LABELS = {
    "observed": "observed: written by the sender",
    "normalised": "normalised: spoken or spaced by the sender, read digit by digit",
    "supported_by_transcript": "supported by the transcript: a model reported it and the sender's words contain it",
    "unverified": "unverified suggestion: not evidence",
    "corrected": "corrected: the sender corrected an earlier value",
    "rejected": "rejected: retracted by the sender or by a reviewer",
    "human_reviewed": "human reviewed: confirmed by a person",
}
SUPPORTED = frozenset({"observed", "normalised", "supported_by_transcript", "corrected", "human_reviewed"})
EVIDENCE_DECISIONS = ("confirmed", "rejected", "corrected", "cleared")
_RANK = {"observed": 0, "corrected": 1, "normalised": 2, "supported_by_transcript": 3, "unverified": 4}
_MODEL_SOURCES = frozenset({"persona", "call_batch"})
HASH_NOTE = ("SHA-256 values are integrity checks: they let anyone confirm that a file has not changed since it was "
             "generated. They do not show that the content is true or complete, and they say nothing about legal "
             "admissibility.")


def record_key(kind: str, value: str) -> tuple[str, str]:
    """Duplicates are one record: same kind and the same normalised value (app.networks.normalise)."""
    from app.networks import normalise
    return kind, (normalise(kind, value) or (value or "").strip().lower())


def is_suspect_case(case: dict) -> bool:
    """Supported identifiers may be investigated as provisional leads. Assistance is always separate."""
    from app.domain import assessment
    return assessment(case) in ("suspected", "confirmed") and not case.get("victim_report")


def _source_refs(case_id: str, senders: dict, ids: Iterable, spans: dict, method: str) -> list[dict]:
    out = []
    for mid in ids:
        if mid is None or mid not in senders:
            continue
        span = spans.get(mid)
        out.append({"case_id": case_id, "message_id": mid, "span": list(span) if span else None, "method": method})
    return out


def build_records(case: dict, messages: list[dict], intel: list[dict], item_reviews: Iterable[dict] = ()) -> list[dict]:
    """Evidence records of one case. intel: intel_items rows with their extraction source ("source": regex, persona,
    call_batch, spoken); messages: the case's messages (persona lines are never read); item_reviews: rows of
    evidence_reviews. Deterministic: the same rows give the same records in the same order."""
    from app.extraction.spoken import analyse_transcript
    cid = case.get("id")
    ordered = _senders(m for m in messages if m.get("case_id", cid) == cid)
    senders = {m.get("id"): m for m in ordered}
    spoken = analyse_transcript(ordered)
    spoken_by_key = {record_key(c.kind, c.value): c for c in spoken}
    records: dict[tuple[str, str], dict] = {}

    def record(kind: str, value: str) -> dict:
        key = record_key(kind, value)
        rec = records.get(key)
        if rec is None:
            rec = records[key] = {
                "case_id": cid, "kind": kind, "value": value, "values": [], "norm": key[1], "category": "",
                "basis": "", "method": "", "reported_by": [], "role": "unspecified", "first_seen": "",
                "message_id": None, "sources": [], "history": [], "reason": "", "superseded_by": "", "review": None,
                "suspect": False, "intel_ids": []}
        if value not in rec["values"]:
            rec["values"].append(value)
        return rec

    def place(rec: dict, category: str, method: str, refs: list[dict], reason: str = "") -> None:
        if not rec["category"] or _RANK.get(category, 9) < _RANK.get(rec["category"], 9):
            rec["category"], rec["method"] = category, method
            rec["reason"] = reason
            if refs:
                rec["message_id"] = refs[0]["message_id"]
        for r in refs:
            if r not in rec["sources"]:
                rec["sources"].append(r)

    for row in check_amounts(intel, ordered):
        kind, value = row["kind"], row["value"]
        rec = record(kind, value)
        src = row.get("source") or "regex"
        if src not in rec["reported_by"]:
            rec["reported_by"].append(src)
        if row.get("id") is not None:
            rec["intel_ids"].append(row["id"])
        if not rec["first_seen"] or (row.get("first_seen") and row["first_seen"] < rec["first_seen"]):
            rec["first_seen"] = row.get("first_seen") or ""
        if (row.get("role") or "unspecified") != "unspecified":
            rec["role"] = row["role"]
        if not row.get("grounded", 1):
            sp = spoken_by_key.get(record_key(kind, value))
            reason = (sp.reason if sp is not None and sp.status == "unverified" and sp.reason
                      else "reported by a model; no message from the sender contains it")
            if kind == "amount":
                reason = "no matching monetary expression in the cited sender message"
            if src == "spoken" and sp and sp.status == "unverified":
                spans = {s.message_id: (s.start, s.end) for s in sp.sources}
                refs = _source_refs(cid, senders, sp.message_ids, spans, sp.method)
                place(rec, "unverified", sp.method, refs, reason)
            else:
                place(rec, "unverified", "", [], reason)
            continue
        if kind == "amount":
            mid = row["message_id"]
            refs = _source_refs(cid, senders, [mid], {mid: row["span"]}, "literal")
            place(rec, "supported_by_transcript" if src in _MODEL_SOURCES else "observed", "literal", refs)
            continue
        detail = find_source_detail(kind, value, ordered)
        if detail is None:  # stored as found in message_id (rows from before spoken reading, or a later edit)
            mid = row.get("message_id")
            text = str((senders.get(mid) or {}).get("text") or "")
            span = literal_span(kind, value, text)
            place(rec, "observed", "literal", _source_refs(cid, senders, [mid], {mid: span}, "literal"))
            continue
        spans = {detail.message_id: detail.span}
        sp = spoken_by_key.get(record_key(kind, value))
        if detail.method != "literal" and sp is not None:
            spans = {s.message_id: (s.start, s.end) for s in reversed(sp.sources)}
        refs = _source_refs(cid, senders, detail.message_ids, spans, detail.method)
        if src in _MODEL_SOURCES:
            category = "supported_by_transcript"
        elif detail.status == "corrected":
            category = "corrected"
        elif detail.method != "literal":
            category = "normalised"
        else:
            category = "observed"
        place(rec, category, detail.method, refs)

    for c in spoken:  # readings of the transcript the live pipeline did not store (cross-message corrections)
        key = record_key(c.kind, c.value)
        if key in records or c.status not in ("normalised", "corrected", "unverified"):
            continue
        rec = record(c.kind, c.value)
        rec["reported_by"].append("transcript")
        spans = {s.message_id: (s.start, s.end) for s in reversed(c.sources)}
        refs = _source_refs(cid, senders, c.message_ids, spans, c.method)
        place(rec, "corrected" if c.status == "corrected" else c.status, c.method, refs, c.reason)
        text = str((senders.get(rec["message_id"]) or {}).get("text") or "")
        rec["role"] = infer_role(c.kind, c.value, text) if c.status == "normalised" else "unspecified"

    for key, rec in records.items():
        c = spoken_by_key.get(key)
        if c is None:
            continue
        rec["history"] = [{"previous": h.previous, "new": h.new, "message_id": h.message_id, "how": h.how}
                          for h in c.history]
        if c.status == "rejected":
            rec["category"], rec["superseded_by"] = "rejected", c.superseded_by
            rec["reason"] = c.reason or f"the sender corrected this to {c.superseded_by}"
            # A reviewer may attest to the literal transcription of two explicitly
            # written alternatives in one message. Neither confirmation nor clearing
            # that review can undo the sender's withdrawal.
            replacement = spoken_by_key.get(record_key(c.kind, c.superseded_by)) if c.superseded_by else None
            rec["transcription_only"] = bool(
                c.kind in ("upi", "email", "url") and c.form == "literal" and replacement
                and replacement.form == "literal" and rec["message_id"] in {s.message_id for s in replacement.sources}
                and rec["sources"] and rec["sources"][0]["span"] and rec["method"] == "literal")
        elif c.doubted and rec["category"] in ("observed", "normalised", "supported_by_transcript"):
            rec["category"], rec["reason"] = "unverified", c.reason
        elif (c.sources and c.status == "observed" and c.method == "literal" and rec["sources"]
              and c.sources[0].message_id not in (None, rec["message_id"])):
            source = c.sources[0]
            rec["reasserted"] = True
            rec["message_id"] = source.message_id
            rec["sources"] = _source_refs(cid, senders, [source.message_id],
                                           {source.message_id: (source.start, source.end)}, c.method)

    if any(rec["kind"] == "amount" for rec in records.values()):
        from app.extraction.money import amount_revisions
        for index, previous, current in amount_revisions([m["text"] for m in ordered]):
            old = records.get(record_key("amount", previous))
            if not old or not old["sources"]:
                continue
            old.update(category="rejected", superseded_by=current or "",
                       reason=f"the sender corrected this to {current}" if current else "the sender withdrew this amount")
            new = records.get(record_key("amount", current)) if current else None
            if not new or not new["sources"]:
                continue
            new.update(category="corrected", reason="explicit amount correction", superseded_by="")
            if new["role"] == "unspecified":
                new["role"] = old["role"]
            new["history"].append({"previous": previous, "new": current, "message_id": ordered[index]["id"],
                                   "how": "explicit_amount"})

    latest: dict[tuple[str, str], dict] = {}
    revisions = {}
    for r in item_reviews:
        key = r["kind"], r["norm"]
        latest[key] = r
        revisions[key] = revisions.get(key, 0) + 1
    for key, rec in records.items():
        rec["basis"] = rec["category"]
        rec["revision"] = revisions.get(key, 0)
        r = latest.get(key)
        if r is None or r["decision"] == "cleared":
            continue
        rec["review"] = {k: r.get(k) for k in ("decision", "reviewer", "note", "created_at")}
        if r["decision"] == "confirmed" and rec["category"] != "rejected":
            if not confirmable(rec) or r.get("source_message_id") not in (None, rec["message_id"]):
                rec["review"] = None  # the earlier decision remains in item_reviews
                continue
            rec["category"] = "human_reviewed"
        elif r["decision"] == "corrected":
            rec.update(category="rejected", reason="replaced by reviewer", superseded_by=r["corrected_value"])
        elif r["decision"] == "rejected":
            rec["category"], rec["reason"] = "rejected", "rejected by a reviewer"

    for r in latest.values():
        if r["decision"] == "corrected":
            replacement = records.get(record_key(r["kind"], r["corrected_value"]))
            if replacement and replacement["category"] in SUPPORTED:
                replacement["history"].append({"previous": r["value"], "new": replacement["value"],
                                               "message_id": r["source_message_id"], "how": "review"})
    for rec in records.values():  # a corrected number keeps the role of the words it was first given with
        if rec["history"] and rec["role"] == "unspecified" and rec["category"] != "unverified" and rec["sources"]:
            text = str((senders.get(rec["sources"][0]["message_id"]) or {}).get("text") or "")
            rec["role"] = infer_role(rec["kind"], rec["history"][0]["previous"], text)

    suspect = is_suspect_case(case)
    out = []
    for rec in records.values():
        rec["confirmable"] = confirmable(rec)
        rec["suspect"] = suspect and rec["category"] in SUPPORTED
        rec["grounded"] = rec["basis"] in SUPPORTED or (rec["basis"] == "rejected" and bool(rec["sources"]))
        out.append(rec)
    out.sort(key=lambda r: (r["message_id"] is None, r["message_id"] or 0, r["kind"], r["norm"]))
    return out


def confirmable(record: dict) -> bool:
    """Only a real source can be confirmed. Spoken readings may need a person to verify completeness."""
    if not record["sources"]:
        return False
    if record["basis"] == "rejected":
        return record.get("transcription_only", False)
    return record["basis"] in SUPPORTED or bool({"spoken", "transcript"} & set(record["reported_by"]))


def annotate_intel(intel: list[dict], records: list[dict]) -> list[dict]:
    """Attach current decisions without erasing provenance or historical suggestions."""
    by_key = {(r["kind"], r["norm"]): r for r in records}
    result = []
    for row in intel:
        rec = by_key[record_key(row["kind"], row["value"])]
        verified = rec["category"] == "human_reviewed" and confirmable(rec)
        result.append({**row, "category": rec["category"], "review": rec["review"],
                       "message_id": rec["message_id"] if verified or rec.get("reasserted") else row.get("message_id"),
                       "grounded": int(verified or (bool(row.get("grounded", 1)) and rec["category"] in SUPPORTED))})
    return result


async def review_evidence(store, case_id: str, kind: str, value: str, decision: str, reviewer: str = "",
                          note: str = "", *, source_message_id: Optional[int] = None,
                          corrected_value: Optional[str] = None) -> dict:
    """A person's decision on one identifier of a case: confirmed (it is in the transcript as recorded) or rejected
    (it is not evidence). Stored in evidence_reviews; the latest decision for the record wins."""
    from app.models import utc_now
    if decision not in EVIDENCE_DECISIONS:
        raise ValueError("decision must be one of " + ", ".join(EVIDENCE_DECISIONS))
    if (decision == "corrected") != bool(corrected_value):
        raise ValueError("A replacement is required only for a correction")
    _kind, norm = record_key(kind, value)
    rid = await store._write(
        "INSERT INTO evidence_reviews (case_id, kind, norm, value, decision, reviewer, note, created_at, source_message_id, corrected_value) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)", (case_id, kind, norm, value, decision, reviewer, note, utc_now(),
                                        source_message_id, corrected_value))
    return await store._one("SELECT * FROM evidence_reviews WHERE id=?", (rid,))


async def list_evidence_reviews(store, case_id: str) -> list[dict]:
    if not hasattr(store, "_all"):
        return []
    return await store._all("SELECT * FROM evidence_reviews WHERE case_id=? ORDER BY id", (case_id,))


async def network_exclusions(store, rows: list[dict]) -> list[dict]:
    """store.network_rows() minus what must never link cases: an assistance case (the sender reported a loss), a
    value the sender retracted or cast doubt on, and a value a reviewer rejected."""
    if not rows or not hasattr(store, "_all"):
        return rows
    from app.extraction.spoken import analyse_transcript
    ids = sorted({r["case_id"] for r in rows})
    marks = ",".join("?" * len(ids))
    victims = {r["id"] for r in await store._all(
        f"SELECT id FROM cases WHERE victim_report = 1 AND id IN ({marks})", tuple(ids))}
    dropped: set[tuple[str, str, str]] = set()
    by_case: dict[str, list[dict]] = {}
    for m in await store._all(f"SELECT id, case_id, role, text FROM messages WHERE role = 'scammer' "
                              f"AND case_id IN ({marks}) ORDER BY id", tuple(ids)):
        by_case.setdefault(m["case_id"], []).append(m)
    current = {}
    for cid, msgs in by_case.items():
        for c in analyse_transcript(msgs):
            if c.status == "rejected" or (c.status == "unverified" and c.doubted):
                dropped.add((cid, *record_key(c.kind, c.value)))
            elif c.status == "observed" and c.method == "literal" and c.sources:
                current[(cid, *record_key(c.kind, c.value))] = c.sources[0].message_id
    decided: dict[tuple[str, str, str], str] = {}
    for r in await store._all(f"SELECT case_id, kind, norm, decision FROM evidence_reviews "
                              f"WHERE case_id IN ({marks}) ORDER BY id", tuple(ids)):
        decided[(r["case_id"], r["kind"], r["norm"])] = r["decision"]
    dropped |= {k for k, d in decided.items() if d in ("rejected", "corrected")}
    result = []
    for row in rows:
        key = row["case_id"], row["kind"], row["norm"]
        if row["case_id"] not in victims and key not in dropped:
            result.append({**row, "message_id": current.get(key, row["message_id"])})
    return result
