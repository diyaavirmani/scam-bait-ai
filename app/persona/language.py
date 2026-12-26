"""Language detection by Unicode script plus Roman-Hindi markers (L-01): curly quotes and emoji never change the
result. Mixed text (Hinglish, code-switching, a few Devanagari words inside Roman text) is scored, not decided by a
single word, and messages that carry no language signal ("ok", "?", a number) can keep the previous language."""
from __future__ import annotations

import re
from typing import Optional

# Unambiguous Roman-Hindi words: one is enough.
STRONG_MARKERS = frozenset({
    "aapko", "aap", "aapka", "aapki", "aapke", "karna", "karo", "karein", "kijiye", "karke", "kar", "hai", "hain",
    "baje", "nahi", "nahin", "kya", "bhai", "jaldi", "paise", "paisa", "bhejo", "bhej", "mera", "meri",
    "mujhe", "haan", "toh", "kaise", "kyun", "kyon", "hoga", "batao", "bataiye", "accha", "achha",
    "acha", "achcha", "theek", "thik", "apna", "apni", "tum", "tumhara", "tumhe", "yeh", "woh", "chalo",
    "gaya", "gaye", "gayi", "jayega", "jayegi", "raha", "rahi", "rahe", "wala", "wali", "dijiye", "lijiye",
    "chahiye", "kyunki", "lekin", "aur", "bhi", "kuch", "kab", "kahan", "kaun", "kitna", "kitne", "rupaye",
    "turant", "aaj", "yahan", "wahan", "hamara", "humara", "kiya", "liya", "padega",
    "sakte", "sakta", "sakti", "milega", "bolo", "suno", "dekho", "samajh", "samjho", "matlab", "hoon", "hun",
    "thoda", "phir", "dobara", "bilkul", "warna",
})
# Short words that also occur in English text, names or abbreviations: two are needed (or one with Devanagari).
WEAK_MARKERS = frozenset({
    "bas", "kal", "na", "ek", "ji", "ho", "se", "ko", "ka", "ki", "ke", "mein", "sab", "mat", "mere", "abhi", "beta",
    "diya", "dena", "lena", "zara", "band",
})
# Words that carry no language signal on their own.
NEUTRAL_WORDS = frozenset({
    "ok", "okay", "okk", "k", "kk", "hmm", "hm", "hmmm", "yes", "yeah", "yep", "no", "nope", "sir", "madam", "mam",
    "maam", "hello", "hi", "hey", "hii", "thanks", "thank", "thx", "bye", "fine", "sure", "done", "what", "pls",
    "please", "oh", "ah", "huh",
})
_WORD_RE = re.compile(r"[a-z]+")
LANGUAGES = ("en", "hinglish", "hi")


def _is_devanagari(ch: str) -> bool:
    return "\u0900" <= ch <= "\u097f"


def _scripts(text: str) -> tuple[int, int]:
    deva = letters = 0
    for ch in text:
        if _is_devanagari(ch):
            deva += 1
            letters += 1
        elif ch.isalpha():
            letters += 1
    return deva, letters


def is_informative(text: str) -> bool:
    """False for messages with no language signal: empty, digits or punctuation only, or only neutral words such
    as "ok", "yes", "sir" (one marker word alone, like "ji", is not enough either)."""
    deva, _letters = _scripts(text or "")
    if deva:
        return True
    words = _WORD_RE.findall((text or "").lower())
    if any(w in STRONG_MARKERS for w in words):
        return True
    return sum(1 for w in words if w not in NEUTRAL_WORDS) >= 2


def detect_language(text: str, previous: Optional[str] = None) -> str:
    """'hi' if Devanagari (U+0900-U+097F) letters are at least 30% of letters; 'hinglish' when Roman-Hindi markers
    score at least 2 (a strong marker counts 2, a weak one 1, any Devanagari letter 1); else 'en'.
    previous: the last detected language of this sender, returned for messages that carry no language signal."""
    if previous in LANGUAGES and not is_informative(text):
        return previous
    if not text:
        return "en"
    deva, letters = _scripts(text)
    if letters and deva / letters >= 0.30:
        return "hi"
    words = _WORD_RE.findall(text.lower())
    score = sum(2 for w in words if w in STRONG_MARKERS) + sum(1 for w in words if w in WEAK_MARKERS)
    if deva:
        score += 1
    return "hinglish" if score >= 2 else "en"
