"""Spoken identifiers (Defect 9): numbers said as words, spaced digit groups and spoken punctuation, read without
guessing and kept with their provenance.

A caller rarely says "9876543210". The transcript holds "nine eight seven six five four three two one zero",
"nau aath saat ...", "98 76 54 32 10" or "rahul dot demo at the rate example dot com". This module turns such text
into candidates, deterministically:

- Never infer or pad a digit. A phone needs a complete Indian mobile (10 digits starting 6 to 9, with an optional
  +91, 91 or 0 in front); an email, UPI ID or link needs its full grammar (a known TLD, a known UPI handle).
  Shorter input gives no candidate.
- Ambiguous input gives an "unverified" candidate at most, never a confirmed one.
- Sender text only. Digits are never joined across messages (X-03). A correction ("not 5, it is 6", "sorry, last
  digit is 4", "galat bola, ...") may refer to a value in the same message or in the previous CORRECTION_WINDOW
  sender messages; the corrected value keeps its history.
- One linear pass over the tokens of each message (X-01).

Statuses: observed (written as digits or symbols; the literal extractor stores these, they are kept here as the base
of a correction), normalised (read from words or spaced groups), corrected (a correction applied), unverified
(ambiguous: never evidence on its own), rejected (the sender corrected it away).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable, Optional

from app.models import MAX_TEXT_CHARS

STATUSES = ("observed", "normalised", "corrected", "unverified", "rejected")
CONFIRMED = frozenset({"observed", "normalised", "corrected"})
METHODS = ("literal", "spoken_digits_en", "spoken_digits_hi", "mixed", "spaced_digits", "spoken_punctuation",
           "correction")
CORRECTION_WINDOW = 2  # a correction may refer to a value this many sender messages back
SPOKEN_KINDS = frozenset({"phone", "upi", "email", "url", "apk", "bank_account"})

_EN = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
       "seven": "7", "eight": "8", "nine": "9"}
_HI_ROM = {"shunya": "0", "shoonya": "0", "sunya": "0", "ek": "1", "do": "2", "teen": "3",
           "char": "4", "chaar": "4", "paanch": "5", "panch": "5", "paach": "5", "chhe": "6", "chhah": "6",
           "chah": "6", "chhey": "6", "chheh": "6", "saat": "7", "aath": "8", "nau": "9", "nao": "9"}
_HI_DEV = {unicodedata.normalize("NFC", k): v for k, v in {
    "शून्य": "0", "शुन्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5", "छह": "6",
    "छः": "6", "छे": "6", "छ": "6", "सात": "7", "आठ": "8", "नौ": "9"}.items()}
DIGIT_WORDS = {**_EN, **_HI_ROM, **_HI_DEV}
# Words that are also ordinary words ("do it", "a teen", "oh, and"). Hindi ones count as digits only in a run that
# has an unambiguous Hindi digit word; at the edge of a run that is too long they make the candidate unverified.
_HI_AMBIGUOUS = frozenset({"ek", "do", "teen", "char", "एक", "दो"})
_AMBIGUOUS = _HI_AMBIGUOUS | {"oh"}
_MULT = {"double": 2, "triple": 3, "dabal": 2, "tripal": 3, "डबल": 2, "ट्रिपल": 3}
_FILLERS = frozenset({"uh", "um", "umm", "er", "erm", "hmm"})
_DASH_WORDS = frozenset({"dash", "hyphen"})
_NEG = frozenset({"not", "nahi", "nahin", "नहीं", "नही"})
_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# corrections
_POS_WORDS = {"last": "last", "aakhri": "last", "akhri": "last", "aakhiri": "last", "antim": "last",
              "आखिरी": "last", "आख़िरी": "last", "अंतिम": "last", "first": "first", "pehla": "first",
              "pahla": "first", "pehli": "first", "पहला": "first", "पहली": "first"}
_COUNT_WORDS = {"two": 2, "do": 2, "दो": 2, "2": 2, "three": 3, "teen": 3, "तीन": 3, "3": 3}
_UNIT_WORDS = frozenset({"digit", "digits", "number", "numbers", "ank", "अंक", "nambar", "नंबर"})
_COPULA = frozenset({"is", "was", "are", "were", "should", "be", "will", "hai", "hain", "tha", "है", "हैं", "था",
                     "it's", "its"})
_SUB_CONN = frozenset({"but", "it", "is", "it's", "its", "balki", "hai", "woh", "wo", "vo", "है", "बल्कि", "वो"})
_STRONG_CUE = (r"\b(?:galat|galti|wrong|mistake|correction|no\s*,?\s+no|nahi\s*,?\s+nahi|nahin\s*,?\s+nahin)\b"
               r"|गलत|नहीं\s*,?\s*नहीं")
_CUE_RE = re.compile(_STRONG_CUE + r"|\b(?:sorry(?!\s+(?:for|to|about|sir|madam|ji|bhai)\b)|i\s+mean|matlab"
                     r"|actually|maaf|correct\s+(?:one|number|id)|sahi\s+(?:wala|number|hai))\b|माफ़|माफ|सॉरी|मतलब",
                     re.IGNORECASE)
_STRONG_CUE_RE = re.compile(_STRONG_CUE, re.IGNORECASE)
# Explicitly withdrawing an address differs from doubting its spelling. The
# cue must identify what is being withdrawn. Never interpret a quoted command.
_WITHDRAW = re.compile(
    r"\b(?:ignore|disregard|retract|withdraw|discard|forget|do not use|don't use|stop using) "
    r"(?:(?:the|my|that|this|previous|last|old|earlier|first) ){1,3}"
    r"(?P<kind>upi(?: id)?|handle|payment id|link|url|phone(?: number)?|number|email|address)\b"
    r"|\b(?:that|this|previous|old) (?P<subject>upi(?: id)?|handle|link|number|email) "
    r"(?:is|was) (?:withdrawn|invalid|cancelled|incorrect|wrong)\b"
    r"|\b(?P<roman>upi|handle|link|number|email)(?: id)? (?:ko )?(?:ignore (?:karo|kar do)|use mat kar\w*|hata do)\b"
    r"|(?P<hindi>यूपीआई|लिंक|नंबर|ईमेल)(?: आईडी)? (?:को )?(?:हटा दो|इस्तेमाल मत कर|मत इस्तेमाल|भूल जाओ)"
    # First-person retractions. Keep an explicit identifier as the object so
    # "mujhe pata hai main paise wapas leti hu" cannot withdraw a prior URL.
    r"|\b(?P<roman_back>link|url|pata|address|email|upi|handle|number)\b"
    r"(?:,?\s+(?:id|ko|meri|galat|galti|se|bheja|bheji|likha|diya|tha|thi|hai|use|usse|ise|isse|main)){0,7}"
    r"[, ]+[vw]aa?pas\s+le(?:t[ai]|\s+rah[ai])\s+h(?:u|oo)n?\b"
    r"|(?<![\w\u0900-\u097f])(?P<dev_back>लिंक|कड़ी|कड़ी|पता|ईमेल|यूपीआई|नंबर)"
    r"(?:,?\s+(?:आईडी|को|मेरी|ग़?लत|ग़?लती|से|भेजा|भेजी|लिखा|दिया|दी|था|थी|है|उसे|इसे|मैं)){0,7}"
    r"[, ]+वापस\s+ले(?:त[ाी]|\s+रह[ाी])\s+हू[ँं]", re.I)
_KIND = {"upi id": "upi", "handle": "upi", "payment id": "upi", "यूपीआई": "upi",
         "phone number": "phone", "number": "phone", "नंबर": "phone", "लिंक": "url", "link": "url",
         "ईमेल": "email", "कड़ी": "url", "कड़ी": "url", "पता": "address", "pata": "address"}
_CUE_REACH = 60  # a restatement counts as a correction when a cue is this close before it

# spoken punctuation
_PSP_HANDLES = frozenset({
    "okaxis", "okhdfcbank", "okicici", "oksbi", "okbizaxis", "ybl", "ibl", "axl", "paytm", "ptyes", "ptaxis",
    "pthdfc", "ptsbi", "apl", "yapl", "upi", "axisbank", "icici", "sbi", "hdfcbank", "kotak", "kmbl", "idfcbank",
    "idfcfirst", "aubank", "fbl", "federal", "indus", "pnb", "barodampay", "unionbank", "uboi", "cnrb", "boi",
    "mahb", "jupiteraxis", "freecharge", "airtel", "jio", "slice", "naviaxis", "superyes", "abfspay", "ikwik",
    "waaxis", "wahdfcbank", "waicici", "wasbi", "yesbank", "rbl", "dbs", "hsbc", "citi",
})
_EMAIL_HOSTS = frozenset({"gmail", "yahoo", "outlook", "hotmail", "rediffmail", "icloud", "protonmail", "live"})
# Words after which an identifier plainly starts ("my email is <id>", "pay to <id>"). Before any other word the
# start of a spoken identifier is unclear, so the candidate is unverified.
_BOUNDARY = frozenset({
    "is", "my", "mera", "meri", "mere", "our", "your", "the", "this", "to", "on", "at", "par", "pe", "ko", "se",
    "hai", "id", "upi", "email", "mail", "e-mail", "address", "website", "site", "link", "url", "visit", "open",
    "go", "pay", "send", "write", "contact", "handle", "number", "account", "please", "plz", "sir", "madam", "ji",
    "and", "or", "aur", "ya", "here", "it's", "its", "use", "via", "from", "karo", "kijiye", "bhejo", "kholo",
    "jao", "likho", "slash", "colon", "https", "http", "say", "says", "repeat", "again", "ok", "okay", "haan",
    "yes", "it", "type", "enter", "add", "called", "named", "domain", "login", "portal", "payment", "wala",
})
_STOP = frozenset({"i", "me", "am", "is", "are", "we", "us", "you", "he", "she", "it", "they", "them", "him", "her",
                   "the", "a", "an", "this", "that", "here", "there", "my", "your", "our", "and", "or", "of", "in",
                   "on", "to", "be", "was", "call", "meet", "home", "office"})
_ACCOUNT_CUE_RE = re.compile(r"\b(?:account|acct|a/c|khata|acc)\b|खाता", re.IGNORECASE)
_LITERAL_PHONE_RE = re.compile(r"^(?:\+91[\s-]?|91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}$")
_SCHEME_BEFORE_RE = re.compile(r"https?://$", re.IGNORECASE)
_TOKEN_RE = re.compile(
    r"[0-9\u0966-\u096F]+"
    r"|[A-Za-z]+(?:['\u2019][A-Za-z]+)?"
    r"|[\u0900-\u0963\u0970-\u097F]+"
    r"|\.{2,}|\u2026"
    r"|[.!?\u0964\u0965]"
    r"|[@_/+-]"
    r"|[,;:]"
    r"|\S")


# ---------------------------------------------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Source:
    message_id: Optional[int]
    start: int
    end: int


@dataclass(frozen=True)
class Change:
    """One correction: previous value -> new value, said in message_id."""
    previous: str
    new: str
    message_id: Optional[int]
    how: str  # restated | digit_replaced | position
    excerpt: str = ""


@dataclass
class SpokenCandidate:
    kind: str
    value: str  # normalised the way app.extraction.validate stores it ("+919876543210", lower-case IDs)
    status: str
    method: str
    sources: list[Source]
    excerpt: str = ""  # the source words around the value, secrets redacted
    form: str = ""  # how the digits or symbols were read (the method before any correction)
    history: list[Change] = field(default_factory=list)
    reason: str = ""  # unverified or rejected: why
    superseded_by: str = ""
    doubted: bool = False  # the sender cast doubt on a value they had given (unread or ambiguous correction)

    @property
    def message_ids(self) -> list:
        out: list = []
        for s in self.sources:
            if s.message_id not in out:
                out.append(s.message_id)
        for h in self.history:
            if h.message_id not in out:
                out.append(h.message_id)
        return out

    @property
    def span(self) -> Optional[tuple[int, int]]:
        return (self.sources[0].start, self.sources[0].end) if self.sources else None

    def as_dict(self) -> dict:
        return {"kind": self.kind, "value": self.value, "status": self.status, "method": self.method,
                "form": self.form, "message_ids": self.message_ids,
                "sources": [{"message_id": s.message_id, "span": [s.start, s.end]} for s in self.sources],
                "excerpt": self.excerpt, "reason": self.reason, "superseded_by": self.superseded_by,
                "doubted": self.doubted,
                "history": [{"previous": h.previous, "new": h.new, "message_id": h.message_id, "how": h.how,
                             "excerpt": h.excerpt} for h in self.history]}


# ---------------------------------------------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------------------------------------------
class _Tok:
    __slots__ = ("text", "low", "start", "end", "cls")

    def __init__(self, text: str, start: int, end: int, cls: str) -> None:
        self.text, self.low, self.start, self.end, self.cls = text, text.lower(), start, end, cls


_ALNUM = ("num", "word", "deva")


def _tokens(text: str) -> list[_Tok]:
    toks: list[_Tok] = []
    for m in _TOKEN_RE.finditer(text):
        s = m.group(0)
        c = s[0]
        if "0" <= c <= "9" or "\u0966" <= c <= "\u096F":
            cls = "num"
        elif c.isascii() and c.isalpha():
            cls = "word"
        elif "\u0900" <= c <= "\u097F" and c not in "\u0964\u0965":
            cls = "deva"
        elif len(s) > 1 or c == "\u2026":
            cls = "pause"
        elif c in ".!?\u0964\u0965":
            cls = "sent"
        elif c in "@_/+-":
            cls = "sym"
        elif c in ",;:":
            cls = "comma"
        else:
            cls = "other"
        if cls == "deva":
            s = unicodedata.normalize("NFC", s)
        toks.append(_Tok(s, m.start(), m.end(), cls))
    for i, t in enumerate(toks):  # a dot between two glued words ("rahul.demo", "fake.example") is a symbol
        if t.text == "." and 0 < i < len(toks) - 1:
            a, b = toks[i - 1], toks[i + 1]
            if a.end == t.start and t.end == b.start and a.cls in _ALNUM and b.cls in _ALNUM:
                t.cls = "dot"
    return toks


def _word_digit(t: _Tok) -> Optional[str]:
    if t.cls == "word":
        return _EN.get(t.low) or _HI_ROM.get(t.low)
    if t.cls == "deva":
        return _HI_DEV.get(t.text)
    return None


def _lang(t: _Tok) -> str:
    if t.cls == "num":
        return "num"
    return "en" if t.low in _EN else "hi"


def _free_num(toks: list[_Tok], j: int) -> bool:
    """A digit token that is not glued to a word or an address symbol ("5pm", "rahul123", "98765@ybl")."""
    t = toks[j]
    if j and toks[j - 1].end == t.start:
        p = toks[j - 1]
        if p.cls in ("word", "deva", "dot") or (p.cls == "sym" and p.text in "@_/"):
            return False
    if j + 1 < len(toks) and toks[j + 1].start == t.end:
        n = toks[j + 1]
        if n.cls in ("word", "deva", "dot") or (n.cls == "sym" and n.text in "@_/"):
            return False
    return True


def _item(toks: list[_Tok], j: int) -> Optional[tuple[str, str, int, bool]]:
    """(digits, lang, next index, ambiguous) for one digit item at j: a digit token, a digit word, or a multiplier
    ("double five") followed by a single digit."""
    if j >= len(toks):
        return None
    t = toks[j]
    if t.cls == "num":
        return (t.text.translate(_DEV_DIGITS), "num", j + 1, False) if _free_num(toks, j) else None
    mult = _MULT.get(t.low if t.cls == "word" else t.text)
    if mult and j + 1 < len(toks):
        d = _single(toks, j + 1)
        return (d[0] * mult, d[1], j + 2, False) if d else None
    d = _word_digit(t)
    if d is None:
        return None
    return d, _lang(t), j + 1, (t.low if t.cls == "word" else t.text) in _AMBIGUOUS


def _single(toks: list[_Tok], j: int) -> Optional[tuple[str, str]]:
    """One digit: a digit word or a one-digit token."""
    if j >= len(toks):
        return None
    t = toks[j]
    if t.cls == "num":
        d = t.text.translate(_DEV_DIGITS)
        return (d, "num") if len(d) == 1 and _free_num(toks, j) else None
    d = _word_digit(t)
    return (d, _lang(t)) if d else None


def _is_sep(t: _Tok) -> bool:
    return (t.cls == "pause" or (t.cls == "comma" and t.text == ",") or (t.cls == "sym" and t.text == "-")
            or (t.cls == "word" and (t.low in _FILLERS or t.low in _DASH_WORDS)))


def _key(t: _Tok) -> str:
    return t.low if t.cls == "word" else t.text


# ---------------------------------------------------------------------------------------------------------------
# One message: digit runs, correction directives, address chains
# ---------------------------------------------------------------------------------------------------------------
@dataclass
class _Run:
    plus: bool
    items: list  # (digits, lang, first token index, last token index, ambiguous, segment number)


@dataclass
class _Item:
    """Something found in one message, in text order: a candidate, a correction directive, or a strong cue."""
    type: str  # cand | position | substitute | cue
    start: int
    end: int
    kind: str = ""
    value: str = ""
    digits: str = ""  # cand (digit kinds): the national digits; directive: the new digits
    status: str = ""
    method: str = ""
    reason: str = ""
    count: int = 0  # position: how many digits; substitute: unused
    where: str = ""  # position: first | last
    old: str = ""  # substitute: the digit said to be wrong


def _directive(toks: list[_Tok], k: int) -> Optional[tuple[_Item, int]]:
    """Positional ("last digit is 4", "aakhri ank chaar") or substitution ("not 5, it is 6", "paanch nahi chhe")."""
    n = len(toks)
    j = k
    if j < n and toks[j].low == "the":
        j += 1
    if j < n and _key(toks[j]) in _POS_WORDS:
        where = _POS_WORDS[_key(toks[j])]
        j += 1
        count = 1
        if j < n and _key(toks[j]) in _COUNT_WORDS:
            count = _COUNT_WORDS[_key(toks[j])]
            j += 1
        if j >= n or _key(toks[j]) not in _UNIT_WORDS:
            return None
        j += 1
        skipped = 0
        while j < n and skipped < 3 and (_key(toks[j]) in _COPULA or toks[j].cls == "comma"):
            j += 1
            skipped += 1
        digits, last = "", j
        while j < n and len(digits) < count:
            it = _item(toks, j)
            if it is None:
                break
            digits += it[0]
            last = it[2] - 1
            j = it[2]
            while j < n and toks[j].cls == "comma" and len(digits) < count:
                j += 1
        if len(digits) != count or _item(toks, j) is not None:
            return None
        return _Item("position", toks[k].start, toks[last].end, digits=digits, count=count, where=where), last + 1
    neg_first = k < n and _key(toks[k]) in _NEG
    if neg_first:
        x = _single(toks, k + 1)
        j = k + 2
    else:
        x = _single(toks, k)
        j = k + 1
        while j < n and toks[j].cls == "comma":
            j += 1
        if x is None or j >= n or _key(toks[j]) not in _NEG:
            return None
        if _directive(toks, j) is not None:
            return None  # "..., one, not five, six": the correction is "not five, six", the one is the number's
        j += 1
    if x is None:
        return None
    skipped = 0
    while j < n and skipped < 3 and (_key(toks[j]) in _SUB_CONN or toks[j].cls == "comma"):
        j += 1
        skipped += 1
    y = _single(toks, j)
    if y is None or _item(toks, j + 1) is not None:
        return None
    return _Item("substitute", toks[k].start, toks[j].end, digits=y[0], old=x[0]), j + 1


def _run_at(toks: list[_Tok], k: int) -> Optional[tuple[_Run, int]]:
    n = len(toks)
    plus = False
    j = k
    if toks[j].low == "plus" or (toks[j].cls == "sym" and toks[j].text == "+"):
        if _item(toks, j + 1) is None:
            return None
        plus, j = True, j + 1
    items: list = []
    seg = 0
    while j < n:
        if items and _directive(toks, j) is not None:
            break  # "... zero, paanch nahi chhe": the 5 belongs to the correction
        it = _item(toks, j)
        if it is None:
            break
        items.append((it[0], it[1], j, it[2] - 1, it[3], seg))
        j = it[2]
        m, boundary = j, False
        while m < n and m - j < 3 and _is_sep(toks[m]):
            m, boundary = m + 1, True
        if m < n and _item(toks, m) is not None and _directive(toks, m) is None:
            seg += 1 if boundary else 0
            j = m
        else:
            break
    if not items:
        return None
    return _Run(plus, items), items[-1][3] + 1


def _split_ambiguous(run: _Run) -> list[_Run]:
    """Hindi words that are also English words count as digits only next to unambiguous Hindi digit words."""
    if any(lang == "hi" and not amb for _d, lang, _a, _b, amb, _s in run.items):
        return [run]
    groups, cur = [], []
    for it in run.items:
        if it[1] == "hi" and it[4]:
            if cur:
                groups.append(cur)
            cur = []
        else:
            cur.append(it)
    if cur:
        groups.append(cur)
    return [_Run(run.plus and g[0] is run.items[0], g) for g in groups]


def _national(plus: bool, digits: str) -> Optional[str]:
    if plus:
        return digits[2:] if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789" else None
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] in "6789" else None


def _run_method(langs: set, literal: bool) -> str:
    if literal:
        return "literal"
    if langs == {"num"}:
        return "spaced_digits"
    if langs == {"en"}:
        return "spoken_digits_en"
    if langs == {"hi"}:
        return "spoken_digits_hi"
    return "mixed"


def _digit_candidate(text: str, toks: list[_Tok], run: _Run) -> Optional[_Item]:
    items = run.items
    digits = "".join(i[0] for i in items)
    start = toks[items[0][2] - (1 if run.plus else 0)].start
    end = toks[items[-1][3]].end
    langs = {i[1] for i in items}
    literal = langs == {"num"} and (len(items) == 1 or _LITERAL_PHONE_RE.match(text[start:end]) is not None)
    method = _run_method(langs, literal)
    base = "observed" if literal else "normalised"
    account = _ACCOUNT_CUE_RE.search(text[max(0, start - 40):start]) is not None
    nat = _national(run.plus, digits)
    if method == "spaced_digits" and (account or len(digits) == 11):
        nat = None  # grouped digits after an account cue, or with a leading 0 (0808 145 4742), are not a mobile
    if nat:
        return _Item("cand", start, end, kind="phone", value="+91" + nat, digits=nat, status=base, method=method)
    if account and 9 <= len(digits) <= 18 and not run.plus:
        # an account number has no fixed length, so a spoken one cannot be shown complete
        status = "observed" if literal else "unverified"
        return _Item("cand", start, end, kind="bank_account", value=digits, digits=digits, status=status,
                     method=method, reason="" if literal else "a spoken account number cannot be checked as complete")
    if len(digits) <= 10 or len(digits) > 30 or literal:
        return None  # incomplete, or a literal number that is not a mobile: never padded, never cut
    segs: dict[int, str] = {}
    for d, _l, _a, _b, _amb, s in items:
        segs[s] = segs.get(s, "") + d
    parts = [segs[s] for s in sorted(segs)]
    half = len(digits) // 2
    if len(digits) % 2 == 0 and digits[:half] == digits[half:] and _national(run.plus, digits[:half]):
        nat = _national(run.plus, digits[:half])
        return _Item("cand", start, end, kind="phone", value="+91" + nat, digits=nat, status=base, method=method)
    for i in range(1, len(parts)):  # a restart: "nine eight seven, nine eight seven six five four three two one zero"
        head, rest = "".join(parts[:i]), "".join(parts[i:])
        nat = _national(run.plus, rest)
        if nat and rest.startswith(head):
            first = next(it for it in items if it[5] >= sorted(segs)[i])
            return _Item("cand", toks[first[2]].start, end, kind="phone", value="+91" + nat, digits=nat,
                         status=base, method=method)
    collapsed = [p for i, p in enumerate(parts) if i == 0 or p != parts[i - 1]]
    nat = _national(run.plus, "".join(collapsed)) if len(collapsed) < len(parts) else None
    if nat:
        return _Item("cand", start, end, kind="phone", value="+91" + nat, digits=nat, status="unverified",
                     method=method, reason="a repeated group of digits was left out; check the recording")
    for trimmed in (items[1:] if items[0][4] else None, items[:-1] if items[-1][4] else None):
        nat = _national(run.plus, "".join(i[0] for i in trimmed)) if trimmed else None
        if nat:
            return _Item("cand", start, end, kind="phone", value="+91" + nat, digits=nat, status="unverified",
                         method=method, reason="an ambiguous word next to the number was left out")
    return None


def _connector(toks: list[_Tok], k: int) -> Optional[tuple[str, bool, bool, int]]:
    """(symbol, spoken, explicit at-sign, next index) for a written or spoken address symbol at k."""
    n = len(toks)
    t = toks[k]
    if t.cls == "sym" and t.text in "@_-/":
        return t.text, False, t.text == "@", k + 1
    if t.cls == "dot":
        return ".", False, False, k + 1
    low = t.low
    if t.cls == "word":
        if low == "at":
            if k + 2 < n and toks[k + 1].low in ("the", "d", "da") and toks[k + 2].low == "rate":
                j = k + 3
                if j < n and toks[j].low == "of":  # "at the rate of 12 percent" is mostly ordinary English
                    return "@", True, False, j + 1
                return "@", True, True, j
            return "@", True, False, k + 1
        if low in ("attherate", "attherateof"):
            return "@", True, True, k + 1
        if low == "dot":
            return ".", True, False, k + 1
        if low == "underscore":
            return "_", True, False, k + 1
        if low in _DASH_WORDS:
            return "-", True, False, k + 1
        if low == "slash":
            return "/", True, False, k + 1
        if low == "forward" and k + 1 < n and toks[k + 1].low == "slash":
            return "/", True, False, k + 2
    if t.cls == "deva":
        if t.text in ("एट", "ऐट") and k + 2 < n and toks[k + 1].text == "द" and toks[k + 2].text == "रेट":
            return "@", True, True, k + 3
        if t.text in ("डॉट", "डोट"):
            return ".", True, False, k + 1
    return None


_CONNECTOR_WORDS = frozenset({"at", "attherate", "attherateof", "dot", "underscore", "dash", "hyphen", "slash",
                              "forward"})


def _part(toks: list[_Tok], k: int) -> Optional[tuple[str, int, bool]]:
    """(text, next index, made of digit words) for one address part at k: glued letters and digits ("rahul123"),
    or a sequence of digit words (only used right before an at-sign: "nine eight ... at the rate ybl")."""
    n = len(toks)
    t = toks[k]
    if t.cls not in ("word", "num") or (t.cls == "word" and t.low in _CONNECTOR_WORDS):
        return None
    if t.cls == "word" and _word_digit(t) is not None:
        digits, j = "", k
        while j < n and toks[j].cls == "word" and _word_digit(toks[j]) is not None:
            digits += _word_digit(toks[j])
            j += 1
        return digits, j, True
    text, j = t.text, k + 1
    while j < n and toks[j].start == toks[j - 1].end and toks[j].cls in ("word", "num"):
        text += toks[j].text
        j += 1
    return text, j, False


def _join(parts: list[str], conns: list[str]) -> str:
    return parts[0] + "".join(c + p for c, p in zip(conns, parts[1:]))


def _boundary_clear(toks: list[_Tok], k: int) -> bool:
    """True when the token before k plainly ends whatever came before a spoken address."""
    if k == 0:
        return True
    prev = toks[k - 1]
    return prev.cls not in ("word", "num") or _key(prev) in _BOUNDARY  # a Devanagari word is a boundary too


def _address(parts: list[str], conns: list[str], spoken: bool, explicit: bool,
             only_bare_at: bool) -> Optional[tuple[str, str, str]]:
    """(kind, value, reason) for one chain of parts and symbols, or None when it is not a complete address. reason
    is set when the value can be read but is not certain (unverified). only_bare_at: the one spoken word in the
    chain is a plain "at", which is far more often the English word ("Update KYC at sbi-kyc-update.in")."""
    from app.extraction import _EMAIL_RE, _TLDS, _UPI_RE, _is_url
    if parts[0].lower() in _STOP:
        return None
    ats = [i for i, c in enumerate(conns) if c == "@"]
    if len(ats) > 1:
        return None
    if ats:
        i = ats[0]
        lc, dc = conns[:i], conns[i + 1:]
        if any(c not in "._-" for c in lc) or any(c not in ".-" for c in dc):
            return None
        local, domain = _join(parts[:i + 1], lc).lower(), _join(parts[i + 1:], dc).lower()
        value = local + "@" + domain
        if "." in dc:
            ok = _EMAIL_RE.match(value) and domain.rsplit(".", 1)[-1] in _TLDS and not only_bare_at
            return ("email", value, "") if ok else None
        if not _UPI_RE.match(value) or not domain.isalpha():
            return None
        if spoken and domain not in _PSP_HANDLES:
            if not explicit or domain in _EMAIL_HOSTS:
                return None  # "me at 5pm", "rahul at the rate gmail" (an email without its ending)
            return "upi", value, f"'{domain}' is not a known UPI handle"
        if only_bare_at:
            return "upi", value, "'at' may be the ordinary word here"
        return "upi", value, ""
    if "." not in conns:
        return None
    slash = conns.index("/") if "/" in conns else len(conns)
    hc = conns[:slash]
    if any(c not in ".-" for c in hc) or "." not in hc:
        return None
    url = _join(parts[:slash + 1], hc) + "".join(c + p for c, p in zip(conns[slash:], parts[slash + 1:]))
    if spoken:
        url = url.lower()
    return ("url", url, "") if _is_url(url) else None


def _chain_items(text: str, toks: list[_Tok]) -> list[_Item]:
    """Addresses written with symbols or spoken with "at the rate", "at", "dot", "underscore", "dash", "slash"."""
    n = len(toks)
    out: list[_Item] = []
    k = 0
    while k < n:
        p = _part(toks, k)
        if p is None:
            k += 1
            continue
        parts, conns, spoken, explicit, j = [p[0]], [], False, False, p[1]
        other_spoken = False  # a spoken symbol other than a plain "at"
        while j < n:
            c = _connector(toks, j)
            if c is None or c[3] >= n:
                break
            q = _part(toks, c[3])
            if q is None or q[2] or (p[2] and c[0] != "@"):
                break
            parts.append(q[0])
            conns.append(c[0])
            spoken, explicit, j = spoken or c[1], explicit or c[2], q[1]
            other_spoken = other_spoken or (c[1] and (c[0] != "@" or c[2]))
        if not conns:
            k = p[1]
            continue
        start, end = toks[k].start, toks[j - 1].end
        found = _address(parts, conns, spoken, explicit, spoken and not other_spoken)
        clear = _boundary_clear(toks, k)
        k = j
        if found is None:
            continue
        kind, value, reason = found
        scheme = _SCHEME_BEFORE_RE.search(text[max(0, start - 8):start]) if kind == "url" and not spoken else None
        if scheme:  # a written link keeps its scheme, as the literal extractor stores it
            value, start = scheme.group(0) + value, start - len(scheme.group(0))
        if not spoken:
            status, method, reason = "observed", "literal", ""
        else:
            method = "spoken_punctuation"
            if not clear:
                if reason:
                    continue  # two doubts at once (unclear start and an unclear symbol or handle): no reading
                reason = "where the spoken address starts is unclear"
            status = "unverified" if reason else "normalised"
        out.append(_Item("cand", start, end, kind=kind, value=value, status=status, method=method, reason=reason))
        if kind == "url" and value.split("?", 1)[0].split("#", 1)[0].lower().endswith(".apk"):
            out.append(_Item("cand", start, end, kind="apk", value=value, status=status, method=method,
                             reason=reason))
    return out


@lru_cache(maxsize=1024)
def _parse(text: str) -> tuple:
    """Everything found in one message, in text order. Cached: the same sender text is read once."""
    text = text[:MAX_TEXT_CHARS]
    toks = _tokens(text)
    found: list[_Item] = []
    k, n = 0, len(toks)
    while k < n:
        d = _directive(toks, k)
        if d is not None:
            found.append(d[0])
            k = d[1]
            continue
        r = _run_at(toks, k)
        if r is not None:
            for run in _split_ambiguous(r[0]):
                c = _digit_candidate(text, toks, run)
                if c is not None:
                    found.append(c)
            k = r[1]
            continue
        k += 1
    # Written addresses can be consumed by a preceding spoken "at". Keep
    # their literal offsets, including full URL query strings and uncommon TLDs.
    from app.extraction import _clean_token, _address_kinds
    written = set()
    if "://" in text or "@" in text:
        for tok in re.finditer(r"\S+", text):
            value = _clean_token(tok[0])
            for kind in _address_kinds(value):
                start = tok.start() + tok[0].index(value)
                written.add(start)
                found.append(_Item("cand", start, start + len(value), kind=kind, value=value,
                                   status="observed", method="literal"))
    found.extend(c for c in _chain_items(text, toks) if c.start not in written)
    for m in _STRONG_CUE_RE.finditer(text):
        found.append(_Item("cue", m.start(), m.end()))
    if _WITHDRAW.search(text):
        from app.guidance import _QUOTED
        own = _QUOTED.sub(lambda match: " " * len(match[0]), text)
        for match in _WITHDRAW.finditer(own):
            field = next(g for g in match.groups() if g).casefold()
            found.append(_Item("withdraw", match.start(), match.end(), kind=_KIND.get(field, field)))
    from app.extraction import _norm
    from app.models import IntelCandidate
    for it in found:  # the stored form, exactly as validate() writes it
        if it.type == "cand":
            v = _norm(IntelCandidate(kind=it.kind, value=it.value, source="spoken"))
            it.value = v or ""
    order = {"withdraw": 0, "cue": 0, "position": 1, "substitute": 1, "cand": 2}
    return tuple(sorted((i for i in found if i.type != "cand" or i.value),
                        key=lambda i: (i.start, order[i.type])))


# ---------------------------------------------------------------------------------------------------------------
# A transcript: candidates, corrections and history
# ---------------------------------------------------------------------------------------------------------------
def _group(kind: str) -> str:
    return "digits" if kind in ("phone", "bank_account") else kind


def _excerpt(text: str, start: int, end: int, width: int = 40) -> str:
    """The words around [start, end), secrets masked (OTP, PIN, CVV, password; spoken codes next to such a word)."""
    from app.persona.safety import REDACTED, mentions_secret, redact_secrets
    a, b = max(0, start - width), min(len(text), end + width)
    while a > 0 and not text[a - 1].isspace() and start - a < width + 15:
        a -= 1
    while b < len(text) and not text[b].isspace() and b - end < width + 15:
        b += 1
    snippet = text[a:b]
    if mentions_secret(text):  # the secret word may sit outside the excerpt ("my OTP is four eight ...")
        toks = _tokens(snippet)
        spans, run = [], []
        for t in toks + [None]:
            if t is not None and (_word_digit(t) is not None or t.cls == "num"):
                run.append(t)
                continue
            if len(run) >= 3 and not (run[0].start < end - a and run[-1].end > start - a):
                spans.append((run[0].start, run[-1].end))
            run = []
        for s, e in reversed(spans):
            snippet = snippet[:s] + REDACTED + snippet[e:]
        snippet = redact_secrets(snippet)[0]
    return ("..." if a > 0 else "") + " ".join(snippet.split()) + ("..." if b < len(text) else "")


class _Occ:
    """One value as the transcript develops: where it was said, its status and its history."""

    def __init__(self, item: _Item, mid, idx: int, text: str) -> None:
        self.kind, self.value, self.digits = item.kind, item.value, item.digits
        self.status, self.form, self.reason = item.status, item.method, item.reason
        self.method = item.method
        self.sources = [Source(mid, item.start, item.end)]
        self.excerpt = _excerpt(text, item.start, item.end)
        self.history: list[Change] = []
        self.superseded_by = ""
        self.idx = idx  # sender message index of the latest mention
        self.doubt: Optional[int] = None  # message index of an unread strong correction cue
        self.doubted = False


def _corrected(base: _Occ, kind: str, digits: str, how: str, mid, idx: int, text: str, item: _Item) -> Optional[_Occ]:
    if kind == "phone":
        nat = _national(False, digits)
        if not nat:
            return None
        value = "+91" + nat
    else:
        value = digits
    occ = _Occ(_Item("cand", item.start, item.end, kind=kind, value=value, digits=digits,
                     status="corrected" if base.status in CONFIRMED else "unverified", method="correction",
                     reason="" if base.status in CONFIRMED else base.reason), mid, idx, text)
    occ.sources = base.sources + [Source(mid, item.start, item.end)]
    occ.excerpt = base.excerpt
    occ.form = base.form
    occ.history = base.history + [Change(base.value, value, mid, how, _excerpt(text, item.start, item.end, 20))]
    return occ


def may_correct_identifier(text: str) -> bool:
    """A correction can retract a previous reading without yielding a new identifier."""
    return any(item.type != "cand" for item in _parse(text[:MAX_TEXT_CHARS]))


def analyse_transcript(messages: Iterable[dict], window: int = CORRECTION_WINDOW) -> list[SpokenCandidate]:
    """Candidates read from the sender's messages ({id, role, text}; persona lines are ignored), oldest first,
    with corrections applied. Each (kind, value) appears once; its status is the one from its latest mention."""
    senders = [m for m in messages if (m.get("role") or "scammer") == "scammer"]
    if all(m.get("id") is not None for m in senders):
        senders.sort(key=lambda m: m["id"])
    occs: list[_Occ] = []
    latest: dict[str, _Occ] = {}
    last_end: dict[int, int] = {}  # id(occ) -> end of its latest mention, for the gap before a restatement
    texts = [str(m.get("text") or "")[:MAX_TEXT_CHARS] for m in senders]

    def recent(group: str, idx: int) -> Optional[_Occ]:
        o = latest.get(group)
        return o if o is not None and idx - o.idx <= window else None

    def gap(o: _Occ, idx: int, start: int) -> str:
        if o.idx == idx:
            return texts[idx][last_end[id(o)]:start]
        return " ".join([texts[o.idx][last_end[id(o)]:]] + texts[o.idx + 1:idx] + [texts[idx][:start]])

    def newest_any(idx: int) -> Optional[_Occ]:
        cands = [o for o in latest.values() if idx - o.idx <= window]
        return max(cands, key=lambda o: (o.idx, last_end[id(o)])) if cands else None

    for idx, m in enumerate(senders):
        mid, text = m.get("id"), texts[idx]
        for it in _parse(text):
            if it.type == "withdraw":
                relevant = []
                for candidate in reversed(occs):
                    if idx - candidate.idx > window:
                        break
                    if candidate.kind == it.kind or it.kind == "address" and candidate.kind in ("upi", "email", "url"):
                        relevant.append(candidate)
                        if len(relevant) == 2:
                            break
                # Several destinations in the same turn make a pronoun ambiguous.
                if relevant:
                    old = relevant[0]
                    if len(relevant) == 1 or relevant[1].idx != old.idx:
                        old.status, old.reason = "rejected", "the sender withdrew this identifier"
                        if old.kind == "url" and latest.get("apk") and latest["apk"].value == old.value:
                            latest["apk"].status, latest["apk"].reason = old.status, old.reason
                continue
            if it.type == "cue":
                o = newest_any(idx)
                if (o is not None and o.status in CONFIRMED and (o.idx < idx or last_end[id(o)] <= it.start)
                        and not (o.kind in ("url", "apk") and o.form == "literal")):
                    o.doubt = idx
                continue
            if it.type in ("position", "substitute"):
                base = recent("digits", idx)
                if base is None or base.status == "rejected":
                    continue
                base.doubt = None
                d = base.digits
                if it.type == "position":
                    new = d[:-it.count] + it.digits if it.where == "last" else it.digits + d[it.count:]
                    how = "position"
                else:
                    hits = d.count(it.old)
                    if hits != 1:
                        if base.status in CONFIRMED:
                            base.status, base.doubted = "unverified", True
                            base.reason = (f"the sender said a {it.old} is wrong, but it appears {hits} times"
                                           if hits else f"the sender corrected a {it.old} that is not in the number")
                        continue
                    new = d.replace(it.old, it.digits)
                    how = "digit_replaced"
                if new == d:
                    continue  # a confirmation, not a change
                occ = _corrected(base, base.kind, new, how, mid, idx, text, it)
                if occ is None:
                    base.status, base.reason = "unverified", "the correction does not give a valid number"
                    base.doubted = True
                    continue
                base.status, base.superseded_by = "rejected", occ.value
                occs.append(occ)
                last_end[id(occ)] = it.end
                latest[_group(occ.kind)] = occ
                continue
            group = _group(it.kind)
            prev = recent(group, idx)
            occ = _Occ(it, mid, idx, text)
            if prev is not None and prev.value == it.value and prev.kind == it.kind and prev.status != "rejected":
                prev.sources.append(Source(mid, it.start, it.end))
                if it.status in CONFIRMED and prev.status == "unverified" and not prev.history:
                    prev.status, prev.reason = it.status, ""
                prev.idx, prev.doubt = idx, None
                last_end[id(prev)] = it.end
                continue
            if prev is not None and prev.kind == it.kind and prev.status != "rejected":
                g = gap(prev, idx, it.start)
                # A link often leads to content the sender wants to correct.
                # A bare "mistake" or "sorry" need not retract the destination.
                if prev.kind in ("url", "apk") and prev.form == "literal":
                    correction = re.search(r"\b(?:wrong (?:url|link)|(?:correct|replacement|new) (?:url|link)|"
                                           r"(?:link|url) (?:was |is )?(?:incorrect|wrong)|instead use)\b",
                                           g[-_CUE_REACH:], re.I)
                else:
                    correction = _CUE_RE.search(g[-_CUE_REACH:])
                if correction:
                    prev.status, prev.superseded_by, prev.doubt = "rejected", it.value, None
                    occ.history = prev.history + [Change(prev.value, it.value, mid, "restated",
                                                         _excerpt(text, it.start, it.end, 20))]
                    if occ.status in CONFIRMED:
                        occ.status = "corrected"
                    occ.method = "correction"
            occs.append(occ)
            last_end[id(occ)] = it.end
            latest[group] = occ
    for o in occs:
        if o.doubt is not None and o.status in CONFIRMED:
            o.status, o.reason = "unverified", "the sender said this was wrong, but the correction could not be read"
            o.doubted = True
    merged: dict[tuple[str, str], SpokenCandidate] = {}
    for o in occs:
        key = (o.kind, o.value)
        c = merged.get(key)
        if c is None:
            merged[key] = SpokenCandidate(o.kind, o.value, o.status, o.method, list(o.sources), o.excerpt, o.form,
                                          list(o.history), o.reason, o.superseded_by, o.doubted)
            continue
        if c.status == "rejected" and o.status in CONFIRMED:
            # Keep a later independent source separate from a retracted occurrence.
            c.sources = list(o.sources)
        else:
            c.sources += [s for s in o.sources if s not in c.sources]
        c.history += [h for h in o.history if h not in c.history]
        c.status, c.method, c.reason, c.superseded_by = o.status, o.method, o.reason, o.superseded_by
        c.doubted = o.doubted
    return list(merged.values())


def analyse_message(text: str, message_id: Optional[int] = None) -> list[SpokenCandidate]:
    return analyse_transcript([{"id": message_id, "role": "scammer", "text": text or ""}])


def spoken_support(kind: str, value: str, messages: Iterable[dict]) -> Optional[SpokenCandidate]:
    """The normalised or corrected candidate in the sender's messages that equals value, or None. Unverified and
    rejected candidates never support a value."""
    if kind not in SPOKEN_KINDS:
        return None
    from app.extraction import _norm
    from app.models import IntelCandidate
    try:
        want = _norm(IntelCandidate(kind=kind, value=value, source="spoken"))
    except Exception:
        want = None
    if not want:
        return None
    for c in analyse_transcript(messages):
        if c.kind == kind and c.value == want and c.status in ("normalised", "corrected"):
            return c
    return None


# ---------------------------------------------------------------------------------------------------------------
# Scoring (testset/extraction_spoken_gold.jsonl)
# ---------------------------------------------------------------------------------------------------------------
def score_spoken(gold_rows: Iterable[dict]) -> dict:
    """Score the reader against gold rows {id, transcript: [{id, role, text}], expected: [{kind, value, status,
    history?}], probes?: [{kind, value, grounded}]}.

    precision / recall: confirmed (observed, normalised, corrected) (kind, value) pairs, micro-averaged.
    exact: share of rows whose full (kind, value, status) set matches, unverified and rejected included.
    grounded_rate: share of expected confirmed values that app.evidence.find_source grounds in the transcript.
    unsupported_rate: share of probes marked grounded=false (persona-only mentions, incomplete or retracted
    numbers, invented values) that find_source wrongly grounds. Lower is better.
    correction_accuracy: share of expected corrected values read with the right value and history."""
    from app.evidence import find_source
    tp = fp = fn = exact = rows = 0
    g_total = g_ok = p_total = p_bad = c_total = c_ok = 0
    for row in gold_rows:
        rows += 1
        msgs = row["transcript"]
        got = analyse_transcript(msgs)
        pred = {(c.kind, c.value) for c in got if c.status in CONFIRMED}
        gold = {(e["kind"], e["value"]) for e in row["expected"] if e["status"] in CONFIRMED}
        tp += len(pred & gold)
        fp += len(pred - gold)
        fn += len(gold - pred)
        exact += {(c.kind, c.value, c.status) for c in got} == {(e["kind"], e["value"], e["status"])
                                                               for e in row["expected"]}
        for kind, value in gold:
            g_total += 1
            g_ok += find_source(kind, value, msgs) is not None
        for p in row.get("probes") or []:
            if not p.get("grounded", False):
                p_total += 1
                p_bad += find_source(p["kind"], p["value"], msgs) is not None
        by_key = {(c.kind, c.value): c for c in got}
        for e in row["expected"]:
            if e["status"] != "corrected":
                continue
            c_total += 1
            c = by_key.get((e["kind"], e["value"]))
            want = [(h["previous"], h["new"]) for h in e.get("history") or []]
            c_ok += c is not None and c.status == "corrected" and [(h.previous, h.new) for h in c.history] == want

    def ratio(a: int, b: int) -> Optional[float]:
        return round(a / b, 4) if b else None

    return {"rows": rows, "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn), "exact": ratio(exact, rows),
            "grounded_rate": ratio(g_ok, g_total), "unsupported_rate": ratio(p_bad, p_total),
            "correction_accuracy": ratio(c_ok, c_total)}
