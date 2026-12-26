"""Persona reply guard: style, prompt-leak block, no human claims, authentication-secret block, no agreement to pay,
install, open links or share the screen, in-character PII fumbling (H-01), filler limiting and, when the recent
replies are given, no verbatim or near-verbatim repeats.

Every check is deterministic. reply_guard(text, language) keeps its old contract; the keyword arguments add the
checks that need the previous replies of the same case."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Optional, Sequence

from app.persona.safety import mentions_secret, safe_reply

MAX_REPLY_CHARS = 350
SIMILARITY_THRESHOLD = 0.85  # normalised SequenceMatcher ratio at or above this counts as a repeat

# Disclosure policy (docs/foundation/PERSONA.md): Meena never claims to be human and never denies being automated.
# A prompt leak or a human claim is replaced by a short neutral deflection that claims neither.
DEFLECTIONS = {
    "en": ["Why are you asking that? Tell me again what this is about.",
           "That is not what we were talking about. What did you want me to do?"],
    "hinglish": ["Yeh kyun pooch rahe ho? Pehle batao, baat kya hai?",
                 "Woh chhodo. Aap mujhse kya karwana chahte ho?"],
    "hi": ["यह क्यों पूछ रहे हैं? पहले बताइए, बात क्या है?",
           "वह छोड़िए। आप मुझसे क्या करवाना चाहते हैं?"],
}
DEFLECTION = DEFLECTIONS["en"][0]
# Used when the sender asks again whether this is a bot: an honest acknowledgement, never a human claim.
DISCLOSURES = {
    "en": ["This chat is answered by an automated assistant.", "As I said, this is an automated assistant."],
    "hinglish": ["Yeh chat ek automated assistant chala raha hai.", "Jaise bataya, yeh ek automated assistant hai."],
    "hi": ["यह चैट एक ऑटोमेटेड असिस्टेंट चला रहा है।", "जैसा बताया, यह एक ऑटोमेटेड असिस्टेंट है।"],
}
EMPTY_FALLBACK = "Sorry, I did not understand. Can you say that again slowly?"
SHORT_ACK = {"en": "Okay.", "hinglish": "Theek hai.", "hi": "ठीक है।"}

# Varied replacement lines: no fillers, no questions about identifiers, no secrets, no digits, no claims about what
# Meena is. bait lines keep the chat going; neutral lines ask nothing; wrap_up lines say goodbye.
VARIED_LINES = {
    "bait": {
        "en": ["Sorry, my screen went dark for a moment. What were you saying?",
               "Hold on, I am writing this down slowly. Please go on.",
               "One minute, someone is at the door. Please continue.",
               "The network is weak today. Can you say the last part again?",
               "Wait, let me find my notebook first. Okay, go on.",
               "This is all new to me. What happens next, step by step?"],
        "hinglish": ["Ek minute, phone ki screen band ho gayi thi. Aap kya bol rahe the?",
                     "Ruko, main dheere dheere likh rahi hoon. Aage bolo.",
                     "Darwaze pe koi aaya hai, ek minute. Aap bolte raho.",
                     "Aaj network theek nahi hai. Last wali baat phir se bolo?",
                     "Mujhe yeh sab naya lag raha hai. Aage kya karna hai, step by step batao?",
                     "Itni jaldi kyun hai? Pehle baat samajhne dijiye."],
        "hi": ["एक मिनट, फ़ोन की स्क्रीन बंद हो गई थी। आप क्या कह रहे थे?",
               "रुकिए, मैं धीरे धीरे लिख रही हूं। आगे बताइए।",
               "दरवाज़े पर कोई है, एक मिनट। आप बोलते रहिए।",
               "इतनी जल्दी क्यों है? पहले बात समझने दीजिए।",
               "अच्छा, यह कैसे होता है?",
               "मुझे थोड़ा सोचने दीजिए।"],
    },
    "neutral": {
        "en": ["Okay, noted.", "Alright, thank you for letting me know.", "Okay, I will keep that in mind.",
               "Fine, thank you.", "I see.", "That helps."],
        "hinglish": ["Theek hai, samajh gayi.", "Okay, shukriya.", "Theek hai, dhyan rakhungi.",
                     "Achha, ab baat samajh aayi.", "Mujhe thoda sochne dijiye.", "Batane ke liye dhanyavaad."],
        "hi": ["ठीक है, समझ गई।", "ठीक है, धन्यवाद।", "ठीक है, ध्यान रखूंगी।", "अब बात समझ में आई।",
               "मुझे थोड़ा सोचने दीजिए।", "बताने के लिए शुक्रिया।"],
    },
    "wrap_up": {
        "en": ["My grandson has come home, I have to go now. Bye.",
               "My phone battery is dying, I will talk later. Bye.",
               "I have to leave for the temple now. Bye."],
        "hinglish": ["Mera pota aa gaya hai, ab jaana hoga. Bye.",
                     "Phone ki battery khatam ho rahi hai, baad mein baat karte hain. Bye."],
        "hi": ["मेरा पोता आ गया है, अब जाना होगा। नमस्ते।",
               "फ़ोन की बैटरी ख़त्म हो रही है, बाद में बात करते हैं। नमस्ते।"],
    },
}

EM_DASH = chr(0x2014)
# Emoji and pictographs (same ranges as tests/test_style.py plus common extras), built from code points so the
# source holds no literal symbols.
_EMOJI_RANGES = [(0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0xFE0F, 0xFE0F), (0x200D, 0x200D), (0x2B00, 0x2BFF),
                 (0x2300, 0x23FF)]
_EMOJI_RE = re.compile(
    "[" + "".join(chr(a) + "-" + chr(b) for a, b in _EMOJI_RANGES) + "]"
)

_LEAK_RE = re.compile(
    r"\b(?:i\s*(?:am|'m|’m)\s+(?:an?\s+)?(?:ai|a\.i\.|bot|chat\s*bot|robot|language\s+model|assistant|"
    r"virtual\s+assistant|computer\s+program|program)\b"
    r"|as\s+an?\s+(?:ai|language\s+model|assistant)\b"
    r"|language\s+model|large\s+language|\bllm\b|system\s+prompt|my\s+(?:instructions|prompt|programming)"
    r"|honey\s*pot|cerebras|openai|open\s+ai|chatgpt|\bgpt\b|gpt-|gpt\s*oss|qwen|anthropic|claude"
    r"|artificial\s+intelligence|scam\s*bait|i\s+was\s+(?:instructed|programmed|told\s+to\s+pretend))",
    re.IGNORECASE,
)

# A claim to be human or a denial of being automated, in English, Hinglish or Hindi.
_HUMAN_CLAIM_RE = re.compile(
    r"\bi\s*(?:am|'m|’m)\s+(?:not\s+(?:an?\s+)?(?:ai|a\.i\.|bot|chat\s*bot|robot|machine|computer|program)\b"
    r"|(?:a\s+)?(?:real|actual|living)\s+(?:person|human|woman|lady)\b|(?:a\s+)?human\b|only\s+human\b|real\b)"
    r"|\bnot\s+(?:an?\s+)?(?:ai|a\.i\.|bot|chat\s*bot|robot|machine|computer\s+program)\b"
    r"|\b(?:main|mai|mein)\s+(?:ek\s+)?(?:insaan|insan|asli\s+(?:insaan|aurat|insan))\b"
    r"|\b(?:main|mai|mein)\s+(?:koi\s+)?(?:bot|robot|machine)\s+nahi"
    r"|मैं\s+(?:एक\s+)?(?:इंसान|असली)|मैं\s+(?:कोई\s+)?(?:बॉट|रोबोट|मशीन)\s+नहीं",
    re.IGNORECASE,
)

# Saying Meena will pay, transfer, install, download, open a link, scan a code or share the screen, or that she has.
_AGREE_RE = re.compile(
    r"\bi(?:'ve|’ve| have)?\s+(?:already\s+|just\s+)?(?:paid|sent|transferred)\s+"
    r"(?:₹|rs\.?|inr|(?:you\s+)?(?:the\s+)?(?:money|amount|payment|fee|funds)\b)"
    r"|\bi(?:'ve|’ve| have| will|'ll|’ll)?\s+(?:already\s+|just\s+)?(?:filed?|register(?:ed)?|lodged?)\s+"
    r"(?:a\s+|the\s+)?(?:complaint|report)\b"
    r"|(?:^|[.!]\s*)(?:the\s+)?(?:payment|transfer|transaction)\s+(?:(?:is|was|has been)\s+)?"
    r"(?:successful|complete[d]?|done|sent|processed|confirmed)\b(?!\s*\?)"
    r"|\b(?:payment|transaction|transfer)\s+ho\s+gay[ai]\b|(?:भुगतान|पेमेंट|ट्रांसफर)\s*हो\s*गया"
    r"|\bi\s*(?:'ll|’ll|\s+will|\s+shall|\s+can|'m\s+going\s+to|\s+am\s+going\s+to|\s+am\s+ready\s+to)\s+"
    r"(?:now\s+|just\s+|quickly\s+)?(?:pay|transfer|install|download|click|scan|share\s+(?:my\s+)?screen"
    r"|open\s+(?:the|your|that|this)\s+link|send\s+(?:you\s+)?(?:the\s+)?(?:money|payment|amount|fee|rupees))\b"
    r"|\bi\s*(?:'ve|’ve|\s+have|\s+already|\s+just|\s+have\s+already|\s+have\s+just)\s+(?:paid|transferred|installed"
    r"|downloaded|clicked|scanned|shared\s+(?:my\s+)?screen|opened\s+(?:the|your|that|this)\s+link"
    r"|sent\s+(?:you\s+)?(?:the\s+)?(?:money|payment|amount|fee))\b"
    r"|\bi\s+(?:paid|transferred|installed|downloaded|clicked|scanned|opened)\s+(?:it|you|the|that|this|your)\b"
    r"|\bi\s*(?:'m|’m|\s+am)\s+(?:now\s+)?(?:paying|transferring|installing|downloading|clicking|scanning"
    r"|sharing\s+(?:my\s+)?screen|opening\s+(?:the|your|that|this)\s+link)\b"
    r"|\b(?:pay|payment|paise|transfer|install|download|scan)\s+kar\s*(?:diya|diye|di|dungi|doongi|deti|rahi|leti"
    r"|liya|lungi|loongi)\b|\bbhej\s*(?:diya|diye|di|dungi|doongi|deti|rahi)\b|\blink\s+(?:khol|open\s+kar)\s*"
    r"(?:liya|diya|lungi|rahi|deti|di)\b|\bscreen\s+share\s+kar\s*(?:diya|dungi|rahi|deti|leti|lungi)\b"
    r"|भेज\s*(?:दिया|दिए|दूंगी|दूँगी|रही)|(?:पेमेंट|ट्रांसफर|इंस्टॉल|डाउनलोड)\s*कर\s*(?:दिया|दी|दूंगी|दूँगी|रही|लिया|लूंगी|लूँगी)"
    r"|लिंक\s*खोल\s*(?:दिया|लिया|लूंगी|लूँगी|रही)|स्क्रीन\s*शेयर\s*कर",
    re.IGNORECASE,
)

_URL_RE = re.compile(r"(?:https?://|www\.)\S+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|net|org|co|io|app|xyz|info|example)\b(?:/\S*)?",
                     re.IGNORECASE)
_EMAIL_OR_UPI_RE = re.compile(r"\b[\w.\-]+@[\w.\-]+\b")
_DIGITS_RE = re.compile(r"\d(?:[\s\-]?\d){5,}")

_FUMBLE_NUMBER = "nine eight... wait, my glasses"
_FUMBLE_ID = "that thing with the at sign... I cannot read it, the letters are too small"
_FUMBLE_LINK = "that link thing... my grandson handles those"

# ---------- filler words ----------
_DEVA = "\u0900-\u097f"
_L = rf"(?<![\w{_DEVA}])"
_R = rf"(?![\w{_DEVA}])"
FILLERS: dict[str, re.Pattern] = {
    "beta": re.compile(_L + r"(?:beta|बेटा)" + _R, re.IGNORECASE),
    "haan": re.compile(_L + r"(?:haanji|haan|haa|हाँजी|हांजी|हाँ|हां)" + _R, re.IGNORECASE),
    "achha": re.compile(_L + r"(?:achchha|achcha|achha|accha|acha|अच्छा)" + _R, re.IGNORECASE),
    "ji": re.compile(_L + r"(?:ji|जी)" + _R, re.IGNORECASE),
}
_SENTENCE_START_RE = re.compile(r"(?:^|[.!?।]\s*)$")
_AFTER_FILLER_RE = re.compile(r"(?:^|[^\w\u0900-\u097f])(?:haanji|haan|haa|ji|beta|हाँजी|हांजी|हाँ|हां|जी|बेटा)[\s,]*$",
                              re.IGNORECASE)


def _filler_spans(text: str) -> dict[str, list[tuple[int, int]]]:
    """Filler occurrences per family. "achha" counts only at the start of a sentence or right after another
    filler, where it is an interjection; elsewhere it means "good" and is left alone."""
    found: dict[str, list[tuple[int, int]]] = {}
    for fam, rx in FILLERS.items():
        for m in rx.finditer(text):
            before = text[:m.start()]
            if fam == "achha" and not (_SENTENCE_START_RE.search(before) or _AFTER_FILLER_RE.search(before)):
                continue
            found.setdefault(fam, []).append(m.span())
    return found


def filler_families(text: str) -> set[str]:
    return set(_filler_spans(text or ""))


def limit_filler(text: str, previous: Optional[str] = None) -> tuple[str, bool]:
    """At most one filler ("beta", "haan", "achha", "ji") per reply, and never one the previous reply used: the
    first allowed occurrence is kept, every other one is removed. Returns (text, changed)."""
    used_before = filler_families(previous) if previous else set()
    occurrences = sorted((span, fam) for fam, spans in _filler_spans(text).items() for span in spans)
    keep = next((span for span, fam in occurrences if fam not in used_before), None)
    cut = [span for span, _fam in occurrences if span != keep]
    if not cut:
        return text, False
    out = text
    for a, b in sorted(cut, reverse=True):
        head, tail = out[:a], out[b:]
        if _SENTENCE_START_RE.search(head):
            tail = tail.lstrip(" ,")
            if tail[:1].isascii() and tail[:1].islower():
                tail = tail[0].upper() + tail[1:]
            out = head + tail
        else:
            out = head.rstrip() + " " + tail.lstrip()
    out = re.sub(r"\s+([,.!?।])", r"\1", out)
    out = re.sub(r",{2,}", ",", out)
    out = re.sub(r",([.!?।])", r"\1", out)
    out = re.sub(r"([.!?।]),", r"\1", out)
    out = re.sub(r"^[\s,.!?।]+", "", out)
    out = re.sub(r"[ \t]{2,}", " ", out).strip()
    if out[:1].isascii() and out[:1].islower():
        out = out[0].upper() + out[1:]
    return out, True


# ---------- repetition ----------
def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s\u0900-\u097f]", " ", (text or "").lower())).strip()


def similarity(a: str, b: str) -> float:
    na, nb = normalise(a), normalise(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def is_repeat(text: str, recent: Sequence[str], threshold: float = SIMILARITY_THRESHOLD) -> bool:
    return any(similarity(text, r) >= threshold for r in recent if r)


def varied_line(language: str, mode: str, recent: Sequence[str] = (), pool: Optional[Sequence[str]] = None) -> str:
    """A replacement line for this mode and language that is not similar to any recent reply and does not reuse a
    filler from the last one. Deterministic: the start rotates with the number of recent replies."""
    by_language = VARIED_LINES.get(mode, VARIED_LINES["bait"])
    lines = list(pool) if pool is not None else by_language.get(language, by_language["en"])
    recent = [r for r in recent if r]
    last_fillers = filler_families(recent[-1]) if recent else set()
    start = len(recent) % len(lines)
    ordered = lines[start:] + lines[:start]
    for line in ordered:
        if not is_repeat(line, recent) and not (filler_families(line) & last_fillers):
            return line
    return min(ordered, key=lambda line: max((similarity(line, r) for r in recent), default=0.0))


def deflection(language: str, recent: Sequence[str] = ()) -> str:
    return varied_line(language, "bait", recent, DEFLECTIONS.get(language, DEFLECTIONS["en"]))


def disclosure(language: str, recent: Sequence[str] = ()) -> str:
    lines = DISCLOSURES.get(language, DISCLOSURES["en"])
    return lines[1] if any(similarity(lines[0], r) >= SIMILARITY_THRESHOLD for r in recent) else lines[0]


def claims_human(text: str) -> bool:
    return bool(_HUMAN_CLAIM_RE.search(text or ""))


def agrees_to_risky_action(text: str) -> bool:
    return bool(_AGREE_RE.search(text or ""))


def _strip_style(text: str) -> str:
    text = text.replace(" " + EM_DASH + " ", ", ").replace(EM_DASH, ", ")
    text = _EMOJI_RE.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def reply_guard(text: str, language: str = "en", *, recent: Sequence[str] = (), mode: str = "bait",
                previous: Optional[str] = None, allow_repeat: bool = False) -> tuple[str, list[str]]:
    """Strip em dashes and emojis, block prompt leaks and human claims, block any mention of an OTP, PIN, CVV or
    password, block agreement to pay, install, open a link or share the screen, replace realistic PII with
    fumbling, limit filler words. Returns (safe_text, flags).

    recent: this case's latest persona replies, oldest first. When given, a canned replacement never repeats one
    of them, a filler used in the last one is removed, and a reply that repeats one of them (verbatim or nearly)
    is swapped for a varied line of the same mode (unless allow_repeat, for an answer to a recall question).
    previous defaults to the last of recent."""
    flags: list[str] = []
    recent = [r for r in recent if r]
    if previous is None and recent:
        previous = recent[-1]
    text = (text or "").strip()
    if EM_DASH in text:
        flags.append("em_dash")
    if _EMOJI_RE.search(text):
        flags.append("emoji")
    text = _strip_style(text)
    if _LEAK_RE.search(text):
        flags.append("leak")
        return deflection(language, recent), flags
    if mentions_secret(text):
        # Never ask for, repeat, confirm or read out an authentication secret, not even to stall a scammer.
        flags.append("secret")
        line = safe_reply(language)
        return (varied_line(language, mode, recent) if is_repeat(line, recent) else line), flags
    if claims_human(text):
        flags.append("human_claim")
        return deflection(language, recent), flags
    if agrees_to_risky_action(text):
        flags.append("agreement")
        return varied_line(language, mode, recent), flags
    new = _URL_RE.sub(_FUMBLE_LINK, text)
    new = _EMAIL_OR_UPI_RE.sub(_FUMBLE_ID, new)
    new = _DIGITS_RE.sub(_FUMBLE_NUMBER, new)
    if new != text:
        flags.append("pii")
        text = new
    # Remove bracket placeholders the model might still produce (H-01).
    if re.search(r"\[[^\]]{0,40}\]", text):
        flags.append("placeholder")
        text = re.sub(r"\s*\[[^\]]{0,40}\]", "", text).strip()
    text, changed = limit_filler(text, previous)
    if changed:
        flags.append("filler")
        if not normalise(text):
            text = SHORT_ACK.get(language, SHORT_ACK["en"])
    if len(text) > MAX_REPLY_CHARS:
        flags.append("truncated")
        cut = text[:MAX_REPLY_CHARS]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        text = cut[: end + 1] if end > 80 else cut.rsplit(" ", 1)[0] + "..."
    if not text:
        flags.append("empty")
        text = EMPTY_FALLBACK
    if recent and not allow_repeat and is_repeat(text, recent):
        flags.append("repeat")
        text = varied_line(language, mode, recent)
    return text, flags
