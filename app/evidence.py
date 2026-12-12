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
    "amount": {"requested_amount": _PAY + r"|fee|fees|charge|fine|minimum|send|bhejo"},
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
    if kind == "amount":
        m = re.search(r"\d+", value)
        return sentence.replace(",", "").find(m.group(0)) if m else -1
    return sentence.lower().find(value.lower())


def infer_role(kind: str, value: str, text: str) -> str:
    """Role of value in the sender's message text. The cue nearest the value in the same sentence decides; a cue
    before the value wins a tie. No cue: the kind's default or "unspecified"."""
    cues = _CUE_RE.get(kind)
    default = _DEFAULT_ROLE.get(kind, "unspecified")
    if kind == "url" and value.split("?", 1)[0].split("#", 1)[0].lower().endswith(".apk"):
        return "app_download"  # a link to an APK file is an app download whatever the sentence calls it
    if not cues or not text or not value:
        return default
    for sm in _SENTENCE_RE.finditer(text):
        sentence = sm.group(0)
        if not supports(kind, value, sentence):
            continue
        pos = _value_pos(kind, value, sentence)
        if pos < 0:
            continue
        best: tuple[int, int, str] | None = None
        for role, rx in cues.items():
            for m in rx.finditer(sentence):
                before = m.start() < pos
                dist = pos - m.end() if before else m.start() - pos
                key = (max(dist, 0), 0 if before else 1, role)
                if best is None or key < best:
                    best = key
        return best[2] if best else default
    return default
