"""Whole currency expressions for extraction, model validation and transcript grounding.

Keep positive amounts with at most two decimal places. Treat bare lakh/lac and
crore as INR shorthand unless a count or unit follows. Other numbers need an
explicit currency marker in prose. Skip ranges, ambiguous compound magnitudes
and malformed grouping rather than report part of an amount. Values are
mentions, never an inference that money changed hands.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from decimal import Decimal

from app.extraction.spoken import DIGIT_WORDS
from app.guidance import _QUOTED

# Fractional number words belong only to money, never to digit-by-digit
# identifier reading. Match both spellings of the nukta to preserve offsets.
_FRACTIONS = {
    "aadha": "0.5", "aadhi": "0.5", "आधा": "0.5", "आधी": "0.5",
    "dedh": "1.5", "derh": "1.5", "डेढ़": "1.5", "डेढ़": "1.5", "डेढ": "1.5",
    "dhai": "2.5", "dhaai": "2.5", "dhayi": "2.5", "ढाई": "2.5",
}
_WORDS = {**DIGIT_WORDS, "ten": "10", "das": "10", "दस": "10", **_FRACTIONS}
_SCALE = {
    "hundred": 100, "sau": 100, "सौ": 100,
    "k": 1000, "thousand": 1000, "hazar": 1000, "hazaar": 1000, "हजार": 1000, "हज़ार": 1000,
    "lac": 100_000, "lacs": 100_000, "lakh": 100_000, "lakhs": 100_000, "लाख": 100_000,
    "crore": 10_000_000, "crores": 10_000_000, "करोड़": 10_000_000, "करोड": 10_000_000,
}
_SYMBOLS = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
_CURRENCY = r"usd|eur|gbp|rs\.?|inr|rupees?|rupaye|rupay|रुपये|रुपए|रुपया|रु\.?"
# Consume the whole numeric token before checking grouping so malformed tokens
# cannot yield a valid prefix or suffix. Preserve offsets in the original text.
_EXPRESSION = re.compile(
    rf"(?:(?=₹)|(?<![\w@#₹$€£]))(?:(?P<prefix>[₹$€£]|{_CURRENCY})\s*)?"
    rf"(?P<number>\d(?:\d|[.,](?=\d))*+|{'|'.join(_WORDS)})"
    rf"(?:\s*(?P<scale>{'|'.join(_SCALE)}))?"
    rf"(?:\s*(?P<suffix>{_CURRENCY}|/\s*-))?(?![\w@]|[.,]\d)", re.I,
)
_NUMBER = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?:\.\d{1,2})?")
# Limit context checks to the immediate neighbours. A phone after "to" may
# be the payment destination rather than the other end of a price range.
_RANGE_RIGHT = re.compile(rf"(?:[-\u2013\u2014]\s*|(?:to|se|से)\s+(?![6-9]\d{{9}}\b))"
                          rf"(?:[₹$€£]|{_CURRENCY}|\d|(?:{'|'.join(_FRACTIONS)})(?!\w))", re.I)
_RANGE_LEFT = re.compile(rf"(?:[-\u2013\u2014]|(?:\d|(?<![a-z])(?:{'|'.join(_SCALE)}|{_CURRENCY}))\s+(?:to|se|से)"
                         r"|\bbetween|\bbetween .{1,40} and)$", re.I)
_COUNT = re.compile(r"(?:people|followers|customers|users|messages?|views?|years?|days?|km|kg|litres?|percent"
                    r"|dollars?|usd|euros?|pounds?|log|लोग|ग्राहक|डॉलर|प्रतिशत)(?!\w)", re.I)
_TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
_COMPOUND_LEFT = re.compile(rf"\b(?:{_TENS}|point|{'|'.join(_SCALE)}|साढ़े|सवा|पौने|saadhe|sava|paune)(?: and)?$", re.I)
_COMPOUND_RIGHT = re.compile(rf"(?:and )?(?:{_TENS}|{'|'.join(_WORDS)})(?!\w)"
                             r"|[a-z\u0900-\u0963]+\s+(?:thousand|haza?ar|हज़?ार)(?!\w)", re.I)
_SPLIT_NUMBER = re.compile(r"[,.]?\s*\d")


def _currency(marker: str) -> str:
    if marker.upper() in _SYMBOLS.values():
        return marker.upper()
    return _SYMBOLS.get(marker, "INR")


def _canonical(match: re.Match) -> str | None:
    markers = {_currency(token) for token in (match["prefix"], match["suffix"]) if token}
    if len(markers) > 1:
        return None
    currency = next(iter(markers), "INR")
    raw = match["number"].lower()
    if raw in _FRACTIONS and not (match["scale"] or match["prefix"] or match["suffix"]):
        return None
    number = _WORDS.get(raw, raw)
    if len(number) > 24 or not _NUMBER.fullmatch(number):
        return None
    factor = _SCALE.get((match["scale"] or "").lower(), 1)
    value = Decimal(number.replace(",", "")) * factor
    if not 0 < value < 10**12:
        return None
    return f"{currency} {int(value)}" if value == int(value) else f"{currency} {value:.2f}"


def normalise_amount(value: str) -> str | None:
    """A structured model amount can be numeric only. It still needs a source."""
    match = _EXPRESSION.fullmatch(value.strip())
    return _canonical(match) if match else None


def amounts(text: str) -> Iterator[tuple[str, tuple[int, int]]]:
    """Yield each supported currency mention with the complete, half-open source span."""
    for match in _EXPRESSION.finditer(text):
        start, end = match.span()
        factor = _SCALE.get((match["scale"] or "").lower(), 1)
        if not match["prefix"] and not match["suffix"] and factor < 100_000:
            continue
        before = text[max(0, start - 64):start].rstrip()
        after = text[end:end + 64].lstrip()
        if (_RANGE_LEFT.search(before) or _RANGE_RIGHT.match(after)
                or after.startswith("%") or _COUNT.match(after)
                or (not match["suffix"] and _SPLIT_NUMBER.match(after))
                or (not match["prefix"] and (before[-1:].isdigit() or _COMPOUND_LEFT.search(before)))
                or (match["scale"] and not match["suffix"] and _COMPOUND_RIGHT.match(after))):
            continue
        value = _canonical(match)
        if value:
            yield value, (start, end)


def amount_span(value: str, text: str) -> tuple[int, int] | None:
    target = normalise_amount(value)
    if not target:
        return None
    return next((span for found, span in amounts(text) if found == target), None)


_AMENDMENT = re.compile(
    r"\b(?:correction|typo|i meant|actually,? it was|(?:correct|revised) (?:amount|fee|price)(?: is)?|"
    r"(?:amount|fee|price) should (?:read|be)|sahi (?:amount|rakam)|nayi dar)\b|सही रकम|सुधार|नई दर", re.I)
_RETRACT = re.compile(
    r"\b(?:(?:wrote|typed|likh\w*|bol\w*).{0,40}by mistake|was a typo|"
    r"(?:fee|price|amount|rate|figure) was (?:wrong|incorrect)|"
    r"galti se.{0,40}(?:likh|bol)\w*|pehl[ai] cancel|purani dar)\b"
    r"|गलती से.{0,30}लिख|टाइप की गलती|पुरानी दर", re.I)
_REPLACE = re.compile(
    r"\b(?:actually (?:the )?(?:price|fee|cost)|(?:bola|bataya) tha,?\s+actually|"
    r"i meant|correction)\b|^(?:is|was) (?:incorrect|wrong)\b|सही रकम", re.I)


def retracted_amount(text: str) -> bool:
    """The sender explicitly calls an amount erroneous, even without a replacement."""
    return bool(_RETRACT.search(_QUOTED.sub(" ", text)))


def amount_corrections(texts: list[str]) -> list[tuple[int, str, str]]:
    """Explicit sender corrections, by sender turn index. Never guess which of several fees changed."""
    changes = []
    active: set[str] = set()
    retracted = None
    for i, text in enumerate(texts):
        # A forwarded quote cannot revise the sender's earlier evidence.
        text = _QUOTED.sub(" ", text)
        found = list(amounts(text))
        old = new = None
        if not found:
            retracted = next(iter(active)) if len(active) == 1 and _RETRACT.search(text) else None
            continue
        if len(found) == 1 and len(active) == 1 and (
                retracted in active or _AMENDMENT.search(text[:found[0][1][0]])):
            old, new = next(iter(active)), found[0][0]
        elif len(found) == 2:
            (a, (first, end)), (b, (start, _)) = found
            between = text[end:start].casefold().strip(" ,:;-")
            # "They asked for X but I actually paid Y" is two different claims.
            revised_payment = (re.search(r"\bi (?:paid|sent|transferred|gave)\b", text[:first], re.I)
                               and re.search(r"\bi actually (?:paid|sent|transferred)\b", between))
            if between in ("instead of", "not", "rather than"):
                old, new = b, a
            elif between in ("nahi", "nahin", "नहीं") or _REPLACE.search(between) or revised_payment:
                old, new = a, b
        active.update(value for value, _ in found)
        retracted = found[0][0] if len(found) == 1 and _RETRACT.search(text) else None
        if old and new and old != new and old.split()[0] == new.split()[0]:
            active.discard(old)
            changes.append((i, old, new))
    return changes
