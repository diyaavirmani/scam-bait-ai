"""Response safety for authentication secrets (OTP, PIN, CVV, passwords).

Two rules, both deterministic and independent of the model:

1. redact_secrets(): an inbound message that carries a one-time code, PIN, CVV or password has that value masked
   before it is stored, shown on the dashboard, exported or sent to any model. A legitimate bank SMS forwarded to
   the bot ("Your OTP for HDFC Bank login is 482913") must never put the code into case records. A code may be
   written whole ("482913"), in groups ("48 29 13", "482-913"), as digit words ("four eight two nine one three",
   "forty eight twenty nine thirteen", "char aath do nau ek teen") or after the secret was named in the sender's
   previous message or utterance (the context argument, and SecretContext for voice lines). The context only ever
   adds masks, and only to a code that the next message starts with or is made of ("my OTP is" / "482913").
   Evidence is never masked, not even next to a secret word: a number inside a link, UPI ID, email or APK name,
   joined to letters ("EMP-48291"), right after a word that says what it is ("account 12345678", "pay 5000",
   "helpline 1800 1234", "employee id is 482913"), an amount, a date or a time.
2. mentions_secret(): a persona reply that mentions an authentication secret at all is never delivered. Meena must
   never ask for, repeat, confirm or read out an OTP, PIN, CVV or password, not even to stall a scammer. The
   reply guard swaps such a reply for SAFE_REPLY in the chat language.

Both are linear scans over text already capped at MAX_TEXT_CHARS (the one nested quantifier, the run of digit
groups, is atomic and cannot backtrack).
"""
from __future__ import annotations

import re
from typing import Optional

REDACTED = "[redacted]"

# Words that name an authentication secret: English, Roman Hindi (Hinglish) and Devanagari, including the letters
# spelled out ("O T P", "o.t.p.", "ओ.टी.पी."). "pin code" (a postal code) is not a secret.
_SECRET_WORDS = (
    r"o[\s.]{0,2}t[\s.]{0,2}p|one[\s-]?time[\s-]?(?:password|passcode|pin|code)|verification[\s-]?code"
    r"|security[\s-]?code|auth(?:entication)?[\s-]?code|login[\s-]?code|secret[\s-]?code|m-?pin|upi[\s-]?pin"
    r"|atm[\s-]?pin|(?:activation|reversal|confirmation|cancellation|approval|access|transaction|e-?sim|sim)[\s-]?code"
    r"|pin(?![\s-]?code)|cvv2?|cvc|password|passcode|passwd|pwd"
)
_SECRET_EN_RE = re.compile(r"\b(?:" + _SECRET_WORDS + r")\b", re.IGNORECASE)
_SECRET_HI_RE = re.compile("ओ[\\s.]{0,2}टी[\\s.]{0,2}पी|पिन|पासवर्ड|सीवीवी|वेरिफिकेशन कोड|गुप्त कोड")
# A 4 to 8 digit code that stands alone: not part of a longer or spaced number (phone groups such as
# "90000 00001"), not inside a word (IFSC "ABCD0001234") and not an amount with separators ("10,000").
_CODE_RE = re.compile(r"(?<![\w.,])(?<!\d[\s-])\d{4,8}(?!\w)(?![\s-]\d)(?![.,]\d)")
# A code in digit groups ("48 29 13", "4829 13", "482-913", "48.29.13"): the whole run of groups, joined by spaces,
# dashes or dots, is one candidate. It is a code only when the groups add up to 4 to 8 digits, so a spaced phone
# number ("98765 43210"), card or account number stays whole and is never masked. Atomic, so a run is never cut
# short to make a shorter code.
_GROUPED_RE = re.compile(
    r"(?<![\w.,])(?<!\d[ \t.-])(?>\d+(?:(?:[ \t]*-[ \t]*|[ \t]+|\.[ \t]*)\d+)+)(?!\w)(?![.,]\d)")
_DATE_RE = re.compile(r"(?:(?:19|20)\d\d[.-]\d{1,2}[.-]\d{1,2}|\d{1,2}[.-]\d{1,2}[.-](?:19|20)\d\d)")
_CVV_RE = re.compile(r"\b(?:cvv2?|cvc)\b\D{0,15}?(?<!\d)(\d{3,4})(?!\d)", re.IGNORECASE)
_CURRENCY_BEFORE_RE = re.compile(r"(?:rs\.?|inr|₹|rupees?)\s*$", re.IGNORECASE)
_CURRENCY_AFTER_RE = re.compile(r"^\s*(?:rs\b|inr\b|rupees?|rupaye|/-)", re.IGNORECASE)
# after a number: an amount in other spellings ("15000 rupay", "15000 रुपये", "15000 ka payment") or a time ("1030 hrs")
_AMOUNT_AFTER_RE = re.compile(
    r"^\s*(?:(?:rupay|rupiya|rupiye|rupaiya|rupaiye|rupaye|lakh|lakhs|lac|crore|thousand|hazaar|hazar|hajar|hrs|hours?"
    r"|baje|bje)\b|रुपये|रुपए|रुपया|रुपयों|रु\.?(?=\s|$)|हज़ार|हजार|लाख|बजे"
    r"|(?:ka|ki|ke)\s+(?:payment|fees?|charges?|fine|bill|recharge|refund|cashback|loan|emi|amount|transfer|deposit)\b)",
    re.IGNORECASE)
# a year after a month or "in", "since", "till" ("Dec 2026", "in 2024"): never a code
_YEAR_BEFORE_RE = re.compile(
    r"\b(?:in|since|year|till|until|saal|san|jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug"
    r"|august|sep|sept|september|oct|october|nov|november|dec|december)\.?\s*$", re.IGNORECASE)
_PASSWORD_VALUE_RE = re.compile(r"\b(?:password|passcode|passwd|pwd)\s*(?:is|:|=)\s*([^\s,;]{4,40})", re.IGNORECASE)

# A code read aloud ("my OTP is four five six one", "forty eight twenty nine thirteen", "OTP hai char paanch chhe ek",
# "ओटीपी चार पांच छह एक"): three or more digit words or single digits in a row. Only masked next to a secret word,
# like a written code. The Hinglish and Hindi words are the ones app.extraction.spoken reads.
_EN_UNITS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_EN_TEENS = ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
             "nineteen")
_EN_TENS = ("twenty", "thirty", "forty", "fourty", "fifty", "sixty", "seventy", "eighty", "ninety")
_HI_DIGITS = ("shunya", "shoonya", "sunya", "ek", "do", "teen", "char", "chaar", "paanch", "panch", "paach", "chhe",
              "chhah", "chah", "chhey", "chheh", "saat", "aath", "nau", "nao")
_DEV_DIGITS = ("शून्य", "शुन्य", "एक", "दो", "तीन", "चार", "पांच", "पाँच", "छह", "छः", "छे", "छ", "सात", "आठ", "नौ")
_MULTIPLIERS = {"double": 2, "triple": 3, "dabal": 2, "tripal": 3, "डबल": 2, "ट्रिपल": 3}
SPOKEN_DIGIT_WORDS = frozenset(("zero", "oh") + _EN_UNITS + _EN_TEENS + _EN_TENS + _HI_DIGITS + _DEV_DIGITS
                               + tuple(_MULTIPLIERS))
_TWO_DIGIT_WORDS = frozenset(_EN_TEENS + _EN_TENS)
_TENS = frozenset(_EN_TENS)
_UNITS = frozenset(_EN_UNITS)
# longest first, so "sixteen" is never read as "six" and "छह" never as "छ"
_DIGIT_WORDS = "|".join(re.escape(w) for w in sorted(SPOKEN_DIGIT_WORDS, key=len, reverse=True)) + r"|\d"
# hesitations said between the digits of one code ("four uh eight uh two"); they are not digits
_HESITATIONS = frozenset(("uh", "uhh", "um", "umm", "er", "erm", "hmm"))
_SPOKEN_SEP = r"[\s,.-]+(?:(?:" + "|".join(sorted(_HESITATIONS)) + r")[\s,.-]+)*"
_SPOKEN_CODE_RE = re.compile(r"(?<!\w)(?:" + _DIGIT_WORDS + r")(?:" + _SPOKEN_SEP + r"(?:" + _DIGIT_WORDS
                             + r")){2,}(?!\w)", re.IGNORECASE)


def _spoken_digit_count(run: str) -> int:
    """Digits a spoken run stands for: "double seven" is two, "forty eight" and "thirteen" are two, every other
    word or digit one."""
    words = [w for w in re.split(r"[\s,.-]+", run.strip().lower()) if w and w not in _HESITATIONS]
    n, mult, after_tens = 0, 1, False
    for w in words:
        if w in _MULTIPLIERS:
            mult, after_tens = _MULTIPLIERS[w], False
            continue
        if after_tens and w in _UNITS:  # "forty eight": the unit takes the place of the zero
            after_tens = False
            continue
        n += (2 if w in _TWO_DIGIT_WORDS else 1) * mult
        mult, after_tens = 1, w in _TENS
    return n


_BEFORE = 60  # characters before a code searched for a secret word ("your OTP for HDFC Bank login is 482913")
_AFTER = 40  # characters after a code ("482913 is your OTP")
_GROUPED_REACH = 15  # a code in groups counts only this close after its name ("OTP: 48 29 13"), or after "is"/":"
_LED_CODE_REACH = 30  # characters from a bare "the code" to the code it introduces ("the code they sent is 482913")
CONTEXT_CHARS = 80  # how much of the sender's previous text counts as context for the next message or line
CONTEXT_WINDOW_S = 10.0  # a voice line is read with the speaker's previous line if it starts this soon after it

SAFE_REPLY = {
    "en": "Sorry, I am not sure what you mean. Who is this?",
    "hinglish": "Maaf kijiye, mujhe samajh nahi aaya. Aap kaun?",
    "hi": "माफ़ कीजिए, मुझे समझ नहीं आया। आप कौन हैं?",
}


def mentions_secret(text: str) -> bool:
    """True when the text names an OTP, PIN, CVV, password or verification code (English, Hinglish or Hindi)."""
    t = text or ""
    return bool(_SECRET_EN_RE.search(t) or _SECRET_HI_RE.search(t))


# A bare "code" is a secret only when the message is about a code sent by SMS or to be read back ("I can see the code
# on my screen, it is 4 8 2 9 1 3, just read it back from your SMS"), or when it stands on its own as the name of the
# value that follows ("the code is 48 29 13", "Code: 4-8-2-9-1-3"). A code qualified by another word ("pin code",
# "reference code", "promo code", "employee code") is a postal, reference or promo code: evidence, and it stays.
_BARE_CODE_RE = re.compile(r"\bcode\b", re.IGNORECASE)
_SMS_CONTEXT_RE = re.compile(
    r"\b(?:sms|text\s+message|read\s+(?:it\s+)?(?:back|out)|padh\w*\s+(?:ke|kar)\s+bata\w*|forward)\b", re.IGNORECASE)
_LAST_WORD_RE = re.compile(r"[\w'\u0900-\u0963\u0966-\u097F]+$")
_DETERMINERS = frozenset({"the", "this", "that", "your", "my", "its", "it's", "same", "ye", "yeh", "yah", "woh", "wo",
                          "vo", "wahi"})

# Evidence the product collects. A word that says what the number after it is: an account, an amount, an id, a
# reference, a phone line ("account 12345678", "pay 5000", "employee id is 482913", "helpline 1800 1234").
_EVIDENCE_WORDS = frozenset((
    "pay", "paid", "payment", "transfer", "transferred", "rs", "inr", "rupees", "rupee", "rupay", "rupaye", "rupiya",
    "amount", "fee", "fees", "charge", "charges", "penalty", "lost", "debited", "credited", "deducted", "emi",
    "account", "acct", "acc", "a/c", "khata", "ifsc", "branch", "card", "ending", "aadhaar", "aadhar", "id", "ticket",
    "ref", "reference", "order", "employee", "emp", "staff", "badge", "agent", "complaint", "fir", "docket",
    "tracking", "awb", "parcel", "consignment", "invoice", "version", "extension", "ext", "pincode", "postal", "zip",
    "helpline", "toll", "tollfree", "toll-free", "landline", "call", "number", "mobile", "phone", "contact",
    "whatsapp", "खाता", "आईडी", "नंबर", "रुपये", "रुपए", "मोबाइल", "फोन", "फ़ोन", "कर्मचारी", "टिकट", "हेल्पलाइन",
))
# "number", "no", "id", "code" take their meaning from the word before them: "account number" and "employee code"
# are evidence, "OTP number" and "verification code" name a secret. "number" and "id" alone are evidence.
_QUALIFIERS = frozenset(("number", "no", "num", "nr", "id", "code", "नंबर", "आईडी"))
_BARE_QUALIFIERS = frozenset(("number", "id", "नंबर", "आईडी"))
# words that may stand between an evidence word and its number ("account number is", "call me on", "ID: ")
_LINKS = frozenset((
    "is", "was", "are", "were", "hai", "h", "he", "tha", "thi", "hain", "the", "a", "an", "my", "our", "your", "his",
    "her", "their", "its", "this", "that", "to", "on", "at", "of", "for", "me", "us", "him", "mera", "meri", "mere",
    "hamara", "hamari", "hamare", "apna", "apni", "apne", "aapka", "aapki", "aapke", "ka", "ki", "ke", "se", "pe",
    "par", "per", "in", "है", "का", "की", "के", "मेरा", "मेरी", "पर",
))
_COPULAS = frozenset(("is", "was", "are", "were", "hai", "h", "he", "tha", "thi", "hain", "है"))
_ABBREVIATIONS = frozenset(("no", "rs", "ref", "a/c", "c", "acc", "acct", "ext", "inr", "num", "nr", "emp", "mr", "mrs",
                            "dr", "st"))
_CLAUSE_ENDS = ",;!?\n\u0964"
_EDGE_PUNCT = ".,;:!?\"'()[]{}<>#=-\u0964\u0965"
_COPULA_END_RE = re.compile(r"(?:\b(?:is|was|are|hai|h|it's|its)|[:=]|है)\s*$", re.IGNORECASE)
_TOKEN_RE = re.compile(r"\S+")
_TOKEN_REACH = 200  # how far around a number its token (a link, UPI ID, APK name) is read
_GLUE = 16  # characters next to a number read for a secret's name glued to it ("OTP:482913")
_SPACES = (" ", "\t", "\n", "\r")

# Words that may come around a code the sender says on its own after naming the secret ("it is 482913", "haan ji,
# 482913", "482913 hai sir", "the code is 48 29 13").
_FILLERS = frozenset((
    "yes", "yeah", "yep", "yup", "ya", "haan", "han", "haa", "ha", "ji", "jee", "hanji", "haanji", "ok", "okay", "okk",
    "k", "sir", "madam", "mam", "maam", "ma'am", "bhai", "bhaiya", "sahab", "saab", "so", "and", "um", "umm", "uh",
    "uhh", "er", "hmm", "hm", "the", "this", "that", "it", "it's", "its", "is", "was", "are", "hai", "h", "he", "tha",
    "toh", "to", "wo", "woh", "vo", "ye", "yeh", "yah", "code", "here", "my", "mera", "meri", "mere", "please", "pls",
    "plz", "thanks", "thank", "you", "right", "na", "got", "received", "mila", "aaya", "aya", "i", "what", "see",
    "dekho", "bas", "है", "हाँ", "हां", "जी", "यह", "ये", "वो", "मेरा", "कोड", "ओके",
))
_PROBE = "otp ; "  # stands for a previous message that named the secret
_STARTS_WITH_DIGIT_RE = re.compile(r"\W{0,3}(?:" + _DIGIT_WORDS + r")(?!\w)|\W{0,3}\d", re.IGNORECASE)
_DIGIT_RUN_RE = re.compile(r"\d(?:[\d \t.-]*\d)?")
_ENDS_IN_DIGIT_RE = re.compile(r"(?:\d|(?<!\w)(?:" + _DIGIT_WORDS + r"))\W{0,3}$", re.IGNORECASE)


def _contextual_code(text: str) -> bool:
    return bool(_BARE_CODE_RE.search(text) and _SMS_CONTEXT_RE.search(text))


def _led_code_ends(text: str) -> list[int]:
    """End offsets of each "code" that names the value after it: at the start, after punctuation or after a
    determiner ("the code", "your code", "Code:"), never after a qualifying word ("pin code", "promo code")."""
    ends = []
    for m in _BARE_CODE_RE.finditer(text):
        w = _LAST_WORD_RE.search(text[max(0, m.start() - 30):m.start()].rstrip())
        if w is None or w.group(0).lower() in _DETERMINERS:  # the start, after punctuation ("Sir, code"), "the code"
            ends.append(m.end())
    return ends


def _near_secret_word(text: str, start: int, end: int, contextual: bool = False, led: tuple = ()) -> bool:
    before, after = text[max(0, start - _BEFORE):start], text[end:end + _AFTER]
    if mentions_secret(before) or mentions_secret(after):
        return True
    if any(0 <= start - e <= _LED_CODE_REACH for e in led):
        return True
    return contextual and bool(_BARE_CODE_RE.search(before) or _BARE_CODE_RE.search(after))


def _grouped_near(text: str, start: int, end: int, contextual: bool, led: tuple) -> bool:
    """A run of digit groups is a code only right after its name ("OTP: 48 29 13", "otp is 4829 13"), right before
    it ("48 29 13 is your OTP"), after "the code is", or after "is"/":" in a sentence about the secret ("the OTP you
    just received, it is 482 913"). "OTP will come, call SBI helpline 1800 1234" keeps the helpline."""
    if mentions_secret(text[max(0, start - _GROUPED_REACH):start]) or mentions_secret(text[end:end + _AFTER]):
        return True
    if any(0 <= start - e <= _LED_CODE_REACH for e in led):
        return True
    return bool(_COPULA_END_RE.search(text[max(0, start - 8):start])) \
        and _near_secret_word(text, start, end, contextual, led)


def _is_amount(text: str, a: int, b: int) -> bool:
    return bool(_CURRENCY_BEFORE_RE.search(text[max(0, a - 8):a]) or _CURRENCY_AFTER_RE.search(text[b:b + 10])
                or _AMOUNT_AFTER_RE.search(text[b:b + 16]))


def _is_year(text: str, a: int, b: int) -> bool:
    return b - a == 4 and text[a:a + 2] in ("19", "20") and bool(_YEAR_BEFORE_RE.search(text[max(0, a - 12):a]))


def _evidence_token(text: str, a: int, b: int) -> bool:
    """The number is part of a link, UPI ID, email, APK name, time or an id joined to letters ("bit.ly/4829135",
    "refund-4829@okaxis", "kyc-4829.apk", "EMP-48291", "10:30"). A secret name glued to it ("OTP:482913",
    "OTP-482913", "Code:4829") does not make it evidence."""
    lo, hi = max(0, a - _TOKEN_REACH), min(len(text), b + _TOKEN_REACH)
    s = max(text.rfind(c, lo, a) for c in _SPACES) + 1 or lo  # bounded: a long token costs no more than this
    ends = [i for i in (text.find(c, b, hi) for c in _SPACES) if i >= 0]
    pre, post = text[max(s, lo):a], text[b:min(ends) if ends else hi]
    token = (pre + post).lower()
    if "://" in token or "www." in token or ".apk" in token or "@" in token:
        return True
    if (pre[-1:] == ":" and pre[-2:-1].isdigit()) or (post[:1] == ":" and post[1:2].isdigit()):
        return True
    pre_core, post_core = pre.lstrip("([{\"'"), post.rstrip(".,;:!?)]}\"'")
    if "/" not in token and not any(ch.isalpha() for ch in pre_core[-_GLUE:] + post_core[:_GLUE]):
        return False
    glued_pre, glued_post = pre_core[-_GLUE:], post_core[:_GLUE]  # a secret's name glued on: "OTP:", "(OTP)"
    return not (mentions_secret(glued_pre) or mentions_secret(glued_post) or _BARE_CODE_RE.search(glued_pre))


def _clause_start(text: str, pos: int, reach: int = 120) -> int:
    """Where the clause holding text[pos] begins: after , ; ! ? a newline or a full stop that ends a sentence."""
    lo = max(0, pos - reach)
    for i in range(pos - 1, lo - 1, -1):
        ch = text[i]
        if ch in _CLAUSE_ENDS:
            return i + 1
        if ch == "." and (i + 1 >= len(text) or text[i + 1].isspace()):
            w = _LAST_WORD_RE.search(text[max(0, i - 6):i])
            if not (w and w.group(0).lower() in _ABBREVIATIONS):
                return i + 1
    return lo


def _core(word: str) -> str:
    return word.strip(_EDGE_PUNCT).lower()


def _evidence_before(text: str, a: int) -> bool:
    """The number at a follows a word that says it is evidence ("account 12345678", "pay 5000", "Ticket no. 482913",
    "my employee id is 482913", "helpline 1800 1234"), in the same clause. Not when that word belongs to the
    secret's name ("OTP number 482913", "UPI PIN no 4829"), nor when "is" or ":" ties the number to a clause about
    the secret ("The OTP sent to your mobile is 482913")."""
    cs = _clause_start(text, a)
    words = [(m.group(0), m.start() + cs) for m in _TOKEN_RE.finditer(text[cs:a])]
    copula = False
    for i in range(len(words) - 1, -1, -1):
        raw, start = words[i]
        core = _core(raw)
        if raw[-1:] in ":=":
            copula = True  # "ID: 4829", "number: 4829"
        if not core:
            continue
        if core in _COPULAS:
            copula = True
            continue
        if core in _QUALIFIERS:
            if mentions_secret(text[max(cs, start - 25):start + len(raw)]):
                return False  # "OTP number", "verification code", "PIN no"
            qualifier = next((_core(w) for w, _ in reversed(words[:i]) if _core(w) and _core(w) not in _LINKS), None)
            if qualifier is None and core not in _BARE_QUALIFIERS:
                return False  # "no 4829", "the code is 4829"
        elif core in _LINKS:
            continue
        elif core not in _EVIDENCE_WORDS:
            return False
        return not (copula and mentions_secret(text[cs:start]))
    return False


def _is_evidence(text: str, a: int, b: int) -> bool:
    return _evidence_token(text, a, b) or _evidence_before(text, a)


def _is_amount_or_date(text: str, a: int, b: int) -> bool:
    return _is_amount(text, a, b) or _is_year(text, a, b)


def _grouped_code(run: str) -> bool:
    """A run of digit groups that reads as one 4 to 8 digit code: not a date, not a decimal or a time
    ("10.30", two groups joined by a dot), not a longer number."""
    groups = re.findall(r"\d+", run)
    if not 4 <= sum(len(g) for g in groups) <= 8:
        return False
    if len(groups) == 2 and "." in run:
        return False
    return not _DATE_RE.fullmatch(re.sub(r"[ \t]+", "", run))


def _merge(spans: list) -> list[list[int]]:
    merged: list[list[int]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def _secret_spans(text: str) -> list[list[int]]:
    """Merged [start, end) spans of the secret values in the text."""
    led = tuple(_led_code_ends(text))
    contextual = _contextual_code(text)
    if not contextual and not led and not mentions_secret(text):
        return []
    spans: list[tuple[int, int]] = []
    for rx in (_PASSWORD_VALUE_RE, _CVV_RE):
        for m in rx.finditer(text):
            spans.append(m.span(1))
    for rx in (_CODE_RE, _GROUPED_RE):
        for m in rx.finditer(text):
            a, b = m.span()
            if rx is _GROUPED_RE and not _grouped_code(m.group(0)):
                continue  # a phone, card or account number in groups, a date or a decimal: never a code
            if _is_amount_or_date(text, a, b) or _is_evidence(text, a, b):
                continue  # an amount, a year, a time, or evidence (link, UPI ID, account, reference)
            near = _grouped_near if rx is _GROUPED_RE else _near_secret_word
            if near(text, a, b, contextual, led):
                spans.append((a, b))
    for m in _SPOKEN_CODE_RE.finditer(text):
        a, b = m.span()
        if 3 <= _spoken_digit_count(m.group(0)) <= 8 and not _is_amount(text, a, b) \
                and not _is_evidence(text, a, b) and _near_secret_word(text, a, b, contextual, led):
            spans.append((a, b))  # longer runs are phone or account numbers: evidence, never masked
    return _merge(spans)


def _lead(text: str) -> int:
    """Offset of the first word that is not a filler ("it is", "haan ji,", "the code is"), or -1 when more than six
    words come first."""
    for n, m in enumerate(_TOKEN_RE.finditer(text)):
        if n > 6:
            return -1
        core = _core(m.group(0))
        if core and core not in _FILLERS:
            return m.start()
    return len(text)


def _only_fillers(rest: str) -> bool:
    words = [c for c in (_core(w) for w in rest.split()) if c]
    return len(words) <= 6 and all(w in _FILLERS for w in words)


def _evidence_after(rest: str) -> bool:
    """A word in the rest of the clause after a code says what the number is ("1800 1234 pe call karo", "48291 hai
    mera employee number"). "the number" alone does not: "482913 is the number" names the code itself."""
    for raw in rest.split()[:5]:
        core = _core(raw)
        if core in _EVIDENCE_WORDS and core not in _BARE_QUALIFIERS:
            return True
        if raw[-1:] in _CLAUSE_ENDS or raw[-1:] == ".":
            break
    return False


def _context_names_secret(tail: str) -> bool:
    """The sender's previous text names a secret, and has not moved on to evidence since ("OTP aayega, mera number
    note karo", "Don't share the OTP. My employee ID is", "OTP will come. Pay the fee of")."""
    ends = [m.end() for rx in (_SECRET_EN_RE, _SECRET_HI_RE) for m in rx.finditer(tail)] + _led_code_ends(tail)
    if _contextual_code(tail):
        ends += [m.end() for m in _BARE_CODE_RE.finditer(tail)]
    if not ends:
        return False
    words = [_core(w) for w in tail[max(ends):].split()]
    while words and (not words[0] or words[0] in _LINKS or words[0] in _QUALIFIERS):
        words.pop(0)  # "OTP number", "OTP ka number": still the secret's name
    open_evidence = False
    for w in words:
        if any(ch.isdigit() for ch in w) or w in SPOKEN_DIGIT_WORDS or w == "redacted":
            open_evidence = False  # the evidence came with its number
        elif w in _EVIDENCE_WORDS:
            open_evidence = True
    return not open_evidence


def _context_spans(text: str, tail: str) -> list[tuple[int, int]]:
    """Masks the sender's previous text adds to this text: the rest of a code split across the two ("my OTP is 48"
    / "29 13"), and a code this text starts with or is made of, when the previous text named the secret ("my OTP
    is" / "it is 482913", "482913 hai sir"). Evidence that follows the code keeps it ("1800 1234 pe call karo")."""
    out: list[tuple[int, int]] = []
    off = len(tail) + 1
    if _ENDS_IN_DIGIT_RE.search(tail) and _STARTS_WITH_DIGIT_RE.match(text):
        for a, b in _secret_spans(tail + " " + text):
            if a < off - 1 and b > off:
                out.append((0, b - off))
    lead = _lead(text)
    if lead < 0 or not _STARTS_WITH_DIGIT_RE.match(text, lead) or not _context_names_secret(tail):
        return out
    p = len(_PROBE)
    for a, b in _secret_spans(_PROBE + text):
        a, b = a - p, b - p
        if a < lead or text[lead:a].strip(_EDGE_PUNCT + " "):
            continue
        rest = text[b:]
        if (_only_fillers(rest) or not _evidence_after(rest)) and not _kept_before(text[a:b], tail):
            out.append((a, b))
        break
    return out


def _kept_before(value: str, tail: str) -> bool:
    """The value repeats a number that the previous text gave and kept as evidence ("call SBI helpline 1800 1234"
    / "1800 1234"). A code that was masked there is masked again ("my OTP is 482913" / "482913")."""
    digits = re.sub(r"\D", "", value)
    if not digits:
        return False
    masked = _secret_spans(tail)
    return any(re.sub(r"\D", "", m.group(0)) == digits and not any(x <= m.start() < y for x, y in masked)
               for m in _DIGIT_RUN_RE.finditer(tail))


def redact_secrets(text: str, context: str = "") -> tuple[str, int]:
    """Mask one-time codes, PINs, CVVs and passwords that appear next to a word naming them.

    context: what the same sender said just before (their previous message or utterance). It is read, never
    returned, and it only adds masks: the text is masked on its own first, then a code that it starts with or is
    made of is masked when the context named the secret ("my OTP is" followed by "4 8 2 9 1 3").
    Returns (redacted_text, number_of_values_masked)."""
    if not text:
        return "", 0
    spans: list = [tuple(s) for s in _secret_spans(text)]
    tail = (context or "")[-CONTEXT_CHARS:]
    if tail.strip():
        spans += _context_spans(text, tail)
    if not spans:
        return text, 0
    merged = _merge(spans)
    out, last = [], 0
    for a, b in merged:
        out.append(text[last:a])
        out.append(REDACTED)
        last = b
    out.append(text[last:])
    return "".join(out), len(merged)


def awaits_secret_word(text: str) -> bool:
    """True when the text ends with a bare code that a secret word said next would mask ("482913" ... "that is the
    OTP"). Not for an amount, a year, an id or a number after an evidence word ("I lost 50000", "pay 5000",
    "order id 55821"), nor when the code is already named. The voice bridge waits a little longer before it closes
    such a line."""
    tail = (text or "").rstrip().rstrip(".,!?;")[-(_BEFORE + _AFTER):]
    if not tail:
        return False
    end = len(tail)
    if any(b >= end for _, b in _secret_spans(tail)):
        return False
    return any(b == end for _, b in _secret_spans(tail + " otp"))


def _rolls_on(text: str, masked: str) -> bool:
    """The line is only filler words ("haan ji", "ok"), or only a code that was masked ("4 8 2" -> "[redacted]")."""
    words = [w for w in (_core(w) for w in (text or "").split()) if w]
    digits = [w for w in words if w not in _FILLERS]
    if not all(re.fullmatch(r"[\d.\-]+", w) or w in SPOKEN_DIGIT_WORDS or w == "redacted" for w in digits):
        return False
    return bool(words) and (not digits or REDACTED in masked)


def _roll(context: str, text: str, masked: str) -> str:
    """The context for the sender's next message or line: this one, joined to the context before it when this one
    is only filler words or only a code that was masked, so a code split over several lines is masked to its end
    ("my OTP is" / "4 8 2" / "9 1 3"). Any other text starts afresh: context never reaches past a line that says
    something else, or past a number that was kept ("mera number note karo" / "98765" / "43210")."""
    if context and _rolls_on(text, masked):
        return (context + " " + text)[-CONTEXT_CHARS:]
    return (text or "")[-CONTEXT_CHARS:]


def chain_context(texts: list[str]) -> str:
    """The context for a sender's next chat message, from their earlier messages (oldest first, secrets already
    masked): the last message, joined to the ones before it while each later one is only filler or a masked code."""
    ctx = ""
    for t in texts[-4:]:
        ctx = _roll(ctx, t, t)
    return ctx


class SecretContext:
    """One speaker's recent speech on a call, so a code said after a pause is masked like one said in the same
    breath: "my OTP is" ... pause ... "4 8 2 9 1 3" arrives as two lines, and the second has no secret word.

    redact() masks a line with the speaker's previous line as context, when the line started within window_s of
    the previous one closing. The context reaches only the next line, and rolls on only across lines that are
    nothing but filler or a masked code ("my OTP is" / "4 8 2" / "9 1 3"). It lives in memory for the call only and is never stored
    or sent anywhere."""

    def __init__(self, window_s: float = CONTEXT_WINDOW_S) -> None:
        self.window_s = window_s
        self._tail = ""
        self._at: Optional[float] = None

    def redact(self, text: str, started_at: Optional[float], closed_at: float) -> str:
        fresh = self._at is not None and (started_at if started_at is not None else closed_at) - self._at \
            <= self.window_s
        context = self._tail if fresh else ""
        out, _ = redact_secrets(text, context)
        self._tail = _roll(context, text, out)
        self._at = closed_at
        return out


def safe_reply(language: str) -> str:
    return SAFE_REPLY.get(language, SAFE_REPLY["en"])
