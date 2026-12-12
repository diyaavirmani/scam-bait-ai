"""Response safety for authentication secrets (OTP, PIN, CVV, passwords).

Two rules, both deterministic and independent of the model:

1. redact_secrets(): an inbound message that carries a one-time code, PIN, CVV or password has that value masked
   before it is stored, shown on the dashboard, exported or sent to any model. A legitimate bank SMS forwarded to
   the bot ("Your OTP for HDFC Bank login is 482913") must never put the code into case records.
2. mentions_secret(): a persona reply that mentions an authentication secret at all is never delivered. Meena must
   never ask for, repeat, confirm or read out an OTP, PIN, CVV or password, not even to stall a scammer. The
   reply guard swaps such a reply for SAFE_REPLY in the chat language.

Both are linear scans (no nested quantifiers) over text already capped at MAX_TEXT_CHARS.
"""
from __future__ import annotations

import re

REDACTED = "[redacted]"

# Words that name an authentication secret: English, Roman Hindi (Hinglish) and Devanagari. "pin code" (a postal
# code) is not a secret.
_SECRET_WORDS = (
    r"otp|o\.t\.p|one[\s-]?time[\s-]?(?:password|passcode|pin|code)|verification[\s-]?code|security[\s-]?code"
    r"|auth(?:entication)?[\s-]?code|login[\s-]?code|secret[\s-]?code|m-?pin|upi[\s-]?pin|atm[\s-]?pin"
    r"|pin(?![\s-]?code)|cvv2?|cvc|password|passcode|passwd|pwd"
)
_SECRET_EN_RE = re.compile(r"\b(?:" + _SECRET_WORDS + r")\b", re.IGNORECASE)
_SECRET_HI_RE = re.compile("ओटीपी|ओ टी पी|पिन|पासवर्ड|सीवीवी|वेरिफिकेशन कोड|गुप्त कोड")
# A 4 to 8 digit code that stands alone: not part of a longer or spaced number (phone groups such as
# "90000 00001"), not inside a word (IFSC "ABCD0001234") and not an amount with separators ("10,000").
_CODE_RE = re.compile(r"(?<![\w.,])(?<!\d[\s-])\d{4,8}(?!\w)(?![\s-]\d)(?![.,]\d)")
_CVV_RE = re.compile(r"\b(?:cvv2?|cvc)\b\D{0,15}?(?<!\d)(\d{3,4})(?!\d)", re.IGNORECASE)
_CURRENCY_BEFORE_RE = re.compile(r"(?:rs\.?|inr|₹|rupees?)\s*$", re.IGNORECASE)
_CURRENCY_AFTER_RE = re.compile(r"^\s*(?:rs\b|inr\b|rupees?|rupaye|/-)", re.IGNORECASE)
_PASSWORD_VALUE_RE = re.compile(r"\b(?:password|passcode|passwd|pwd)\s*(?:is|:|=)\s*([^\s,;]{4,40})", re.IGNORECASE)
_BEFORE = 60  # characters before a code searched for a secret word ("your OTP for HDFC Bank login is 482913")
_AFTER = 40  # characters after a code ("482913 is your OTP")

SAFE_REPLY = {
    "en": "Sorry, I am not sure what you mean. Who is this?",
    "hinglish": "Maaf kijiye, mujhe samajh nahi aaya. Aap kaun?",
    "hi": "माफ़ कीजिए, मुझे समझ नहीं आया। आप कौन हैं?",
}


def mentions_secret(text: str) -> bool:
    """True when the text names an OTP, PIN, CVV, password or verification code (English, Hinglish or Hindi)."""
    t = text or ""
    return bool(_SECRET_EN_RE.search(t) or _SECRET_HI_RE.search(t))


def _near_secret_word(text: str, start: int, end: int) -> bool:
    return mentions_secret(text[max(0, start - _BEFORE):start]) or mentions_secret(text[end:end + _AFTER])


def redact_secrets(text: str) -> tuple[str, int]:
    """Mask one-time codes, PINs, CVVs and passwords that appear next to a word naming them.
    Returns (redacted_text, number_of_values_masked)."""
    if not text or not mentions_secret(text):
        return text or "", 0
    spans: list[tuple[int, int]] = []
    for rx in (_PASSWORD_VALUE_RE, _CVV_RE):
        for m in rx.finditer(text):
            spans.append(m.span(1))
    for m in _CODE_RE.finditer(text):
        a, b = m.span()
        if _CURRENCY_BEFORE_RE.search(text[max(0, a - 8):a]) or _CURRENCY_AFTER_RE.search(text[b:b + 10]):
            continue  # an amount, not a code
        if _near_secret_word(text, a, b):
            spans.append((a, b))
    if not spans:
        return text, 0
    merged: list[list[int]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, last = [], 0
    for a, b in merged:
        out.append(text[last:a])
        out.append(REDACTED)
        last = b
    out.append(text[last:])
    return "".join(out), len(merged)


def safe_reply(language: str) -> str:
    return SAFE_REPLY.get(language, SAFE_REPLY["en"])
