"""Source grounding for intel (review P0 3).

The regex extractor reads one sender message, so its values come from that message by construction. The persona
model and the call batch model report identifiers too, and a model can return a valid-looking value that nobody
sent (a syntactically perfect email after "Good morning"). Such a value must never become evidence.

find_source() looks for the value in the sender's own messages (role "scammer" in the store), oldest first, and
returns the id of the first message that contains it. A model value with no source message is kept only as an
unverified suggestion (intel_items.grounded = 0): it fills no suspect field, links no network, is not pinned as a
persona key fact and is listed apart in exports.

Matching is literal per kind, after the same light normalisation the validators apply (digits for phones and
account numbers, case-insensitive text for IDs, names and links). A value the sender spelled out in words
("nine eight seven...") is therefore not grounded; a person can still confirm it from the transcript.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

_SEP_RE = re.compile(r"[\s().-]")
_WS_RE = re.compile(r"\s+")


def _digits_in(text: str, digits: str) -> bool:
    """digits appear as one run in text once spaces, dashes, dots and brackets are removed."""
    if not digits:
        return False
    compact = _SEP_RE.sub("", text)
    return re.search(rf"(?<!\d){re.escape(digits)}(?!\d)", compact) is not None


def _text_in(text: str, value: str) -> bool:
    v = _WS_RE.sub(" ", value).strip().lower()
    return bool(v) and v in _WS_RE.sub(" ", text).lower()


def supports(kind: str, value: str, text: str) -> bool:
    """True when the sender text literally contains the (validated) value."""
    if not value or not text:
        return False
    if kind == "phone":
        d = re.sub(r"\D", "", value)[-10:]
        return len(d) == 10 and _digits_in(text, d)
    if kind in ("bank_account", "card"):
        return _digits_in(text, re.sub(r"\D", "", value))
    if kind == "amount":
        m = re.search(r"\d+", value.replace(",", ""))
        return bool(m) and re.search(rf"(?<!\d){m.group(0)}(?!\d)", text.replace(",", "")) is not None
    if kind == "ifsc":
        return value.upper().replace(" ", "") in text.upper().replace(" ", "")
    if kind in ("url", "apk"):
        bare = re.sub(r"^https?://", "", value, flags=re.IGNORECASE).rstrip("/")
        return _text_in(text, bare)
    return _text_in(text, value)  # upi, email, social_handle, crypto_wallet, name, organisation, codes


def find_source(kind: str, value: str, messages: Iterable[dict]) -> Optional[int]:
    """Id of the oldest sender message that contains value, or None. messages: store rows {id, role, text}."""
    for m in sorted((m for m in messages if m.get("role") == "scammer"), key=lambda m: m.get("id") or 0):
        if supports(kind, value, str(m.get("text") or "")):
            return m.get("id")
    return None
