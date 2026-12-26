"""Privacy-preserving live captions (transcript.partial) for one speaker's open utterance.

A raw transcript delta is never emitted. Deltas split codes ("my OTP is 48" + "29" + "13"), so a delta or a
prefix can show digits that redaction would hide once the whole utterance is known. For each new delta:

1. the cumulative text is redacted with app.persona.safety.redact_secrets;
2. only whole words are shown: the trailing word (no whitespace after it yet) is held back;
3. every word containing a digit is shown as NUMBER_PLACEHOLDER (phone numbers, codes, amounts), and so is every
   digit word in a run of two or more number words or digits ("four eight two", "forty eight twenty nine",
   "char aath", "चार आठ"), also when fillers come between them ("four uh eight", "four and eight", "char aur
   aath"). A digit word at the end of the caption is held back until the next word shows whether
   a run follows, so no prefix of a run is ever shown. The full line, redacted, comes with transcript.final when
   the utterance closes; captions are for display only;
4. from the first word that names a secret (OTP, PIN, CVV, password, in English, Hinglish or Hindi) the rest of
   the utterance is held: HELD_PLACEHOLDER is shown once and nothing more until transcript.final.

Captions only ever grow (dashboards append each delta). If a new caption would not extend what was already shown,
the rest of the utterance is held.
"""
from __future__ import annotations

import re
from typing import Optional

from app.persona.safety import SPOKEN_DIGIT_WORDS, mentions_secret, redact_secrets

NUMBER_PLACEHOLDER = "[number]"
HELD_PLACEHOLDER = "[...]"
MAX_CAPTION_CHARS = 4000  # an utterance longer than this is held for the rest of its length

_WORD_RE = re.compile(r"\S+")
_WORD_END_RE = re.compile(r"\S+(?=\s|$)")
_EDGE_PUNCT = ".,;:!?\"'()[]{}\u0964\u0965"
# words said between the digits of one number ("four uh eight", "char aur aath", "four and eight then two")
_FILLERS = frozenset(("uh", "uhh", "um", "umm", "er", "erm", "hmm", "and", "aur", "phir", "fir", "then", "और", "फिर"))


def _kind(word: str) -> str:
    """n: has a digit; d: a spoken digit word ("four", "forty-eight", "aath", "आठ"); p: punctuation only;
    f: a filler said between digits ("uh", "and", "aur"); w: any other word."""
    if any(ch.isdigit() for ch in word):
        return "n"
    core = word.strip(_EDGE_PUNCT).lower()
    parts = [p for p in core.split("-") if p]
    if not parts:
        return "p"
    if core in _FILLERS:
        return "f"
    return "d" if all(p in SPOKEN_DIGIT_WORDS for p in parts) else "w"


def _mask_digits(text: str, closed: bool = False) -> str:
    """The caption for text made of whole words: digits and runs of digit words shown as NUMBER_PLACEHOLDER.
    Unless closed, a trailing run of digit words that a further digit word could still turn into a number is
    cut off (held back) rather than shown."""
    words = list(_WORD_RE.finditer(text))
    kinds = [_kind(m.group(0)) for m in words]
    masked, cut, i = set(), len(text), 0
    while i < len(words):
        if kinds[i] not in "nd":
            i += 1
            continue
        tokens, spoken, end, j = 0, [], i, i
        while j < len(words) and kinds[j] in "ndpf":
            if kinds[j] == "n":
                tokens, end = tokens + 1, j
                masked.add(j)
            elif kinds[j] == "d":
                tokens, end = tokens + max(1, words[j].group(0).count("-") + 1), j
                spoken.append(j)
            j += 1
        if spoken and tokens >= 2:
            masked.update(spoken)
        elif spoken and not closed and "w" not in kinds[end + 1:]:
            cut = words[i].start()  # "four" may be the start of "four eight two": wait for the next word
            break
        i = end + 1
    out, last = [], 0
    for k, m in enumerate(words):
        if m.start() >= cut:
            break
        if k in masked:
            out.append(text[last:m.start()] + NUMBER_PLACEHOLDER)
            last = m.end()
    out.append(text[last:cut])
    return "".join(out)


def _secret_start(text: str) -> int:
    """Index of the first whole word at which the text starts to name a secret (text ends with whitespace)."""
    for m in _WORD_END_RE.finditer(text):
        if mentions_secret(text[:m.end()]):
            return m.start()
    return len(text)


class CaptionStream:
    def __init__(self) -> None:
        self.raw = ""
        self.shown = ""
        self.held = False

    def feed(self, delta: str) -> Optional[str]:
        """Add a raw delta; return the safe text to append to the caption (None when nothing new is safe)."""
        if self.held or not delta:
            return None
        self.raw += delta
        if len(self.raw) > MAX_CAPTION_CHARS:
            return self._hold()
        cut = max(self.raw.rfind(" "), self.raw.rfind("\n"), self.raw.rfind("\t"))
        if cut < 0:
            return None
        complete = redact_secrets(self.raw[:cut + 1])[0]
        if mentions_secret(complete):
            visible = _mask_digits(complete[:_secret_start(complete)], closed=True)
            if not visible.startswith(self.shown):
                return self._hold()
            out = visible[len(self.shown):] + HELD_PLACEHOLDER
            self.shown = visible + HELD_PLACEHOLDER
            self.held = True
            return out
        visible = _mask_digits(complete)
        if not visible.startswith(self.shown):
            return self._hold()
        out = visible[len(self.shown):]
        self.shown = visible
        return out or None

    def _hold(self) -> Optional[str]:
        self.held = True
        if self.shown.endswith(HELD_PLACEHOLDER):
            return None
        sep = "" if not self.shown or self.shown.endswith(" ") else " "
        out = sep + HELD_PLACEHOLDER
        self.shown += out
        return out
