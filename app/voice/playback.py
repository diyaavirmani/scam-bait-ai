"""Playback tracking for persona speech on a Twilio bidirectional stream. Pure bookkeeping, no I/O.

GPT-Live output audio has no response id and no done event [live_protocol.py], so the bridge numbers responses
itself (the application-generated id [OAI-CTRL] asks for): a new response starts with the first audio delta after
a gap of at least gap_s with no audio, after a clear, or after the caller spoke once the previous one had played. Each audio delta is sent to Twilio as media followed by a
numbered mark; Twilio echoes a mark when the audio before it has played, and echoes all pending marks when it gets
a clear [TW-WS]. Marks echoed after a clear are therefore never counted as played.

States of a response: generated -> queued (media and its mark sent) -> played (every mark acknowledged and no more
audio for gap_s) | interrupted (a caller barge-in clear cut it) | cleared (a clear for another reason, such as a
mode change) | unknown (the call ended with marks pending). Playback is known per chunk, never per word.

Barge-in is judged on complete caller words only. A transcript delta can end inside a word ("Ac" before "cha"), so
the trailing word waits for a word boundary or a later delta; when the caller sends nothing more, the bridge calls
caller_pause() after a short hold and the trailing word counts as complete. Acknowledgements (BACKCHANNELS, plus
companion words such as "hai" or "sir" next to one of them) never interrupt. Caller text from just before a response
started (deltas each within hold_s of the previous one) is context for that response, never judged itself: it
completes a word cut at the start ("Ac" | "cha") and gives a companion word its acknowledgement ("theek" | "hai").
"""
from __future__ import annotations

import asyncio
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Iterable, Optional

from app.voice.live_protocol import MULAW_BYTES_PER_MS

TERMINAL = frozenset({"played", "interrupted", "cleared", "unknown"})
MAX_TRACKED = 64  # responses kept for lookups; persona lines hold their own references

# Short acknowledgements that are not a request to take the turn: English, Hinglish and Hindi.
BACKCHANNELS = frozenset({
    "haan", "han", "haa", "ha", "haanji", "hanji", "hmm", "hm", "hmmm", "hmmmm", "mm", "mmm", "mhm", "mmhmm",
    "mm-hmm", "uh-huh", "uh", "um", "umm", "uhh", "uhm", "huh", "ok", "okay", "k", "ji", "jee", "accha", "achha",
    "acha", "achcha", "acchha", "achchha", "yes", "yeah", "ya", "yep", "yup", "right", "theek", "thik", "sure",
    "sahi", "bilkul", "zaroor", "zarur",
    "हाँ", "हां", "हा", "हाँजी", "हांजी", "जी", "अच्छा", "ठीक", "हम्म", "हम्म्म", "हम", "सही", "बिल्कुल", "बिलकुल",
    "ज़रूर", "जरूर", "ओके",
})
# Words that belong to an acknowledgement ("theek hai", "ok sir", "ji madam") but are not one on their own.
COMPANIONS = frozenset({"hai", "है", "sir", "madam", "maam", "ma'am", "mam", "सर", "मैडम"})
_STRIP = ".,!?;:'\"()[]{}<>-_*~`|।…"
_BOUNDARY = ".,!?;:।…"  # besides whitespace, these end a word
_TRAILING_WORD = re.compile(r"\S+$")
_LEADING_WORD = re.compile(r"^\S+")
_WORD = re.compile(r"\S+")
MAX_CALLER_TEXT = 400


def speech_words(text: str) -> list[str]:
    """Lower-cased words, without punctuation-only tokens or bracketed annotations such as [noise]."""
    out = []
    for tok in (text or "").lower().split():
        if tok[:1] in "[(<" and tok[-1:] in "])>":
            continue
        tok = tok.strip(_STRIP)
        if tok and any(ch.isalnum() for ch in tok):
            out.append(tok)
    return out


def is_backchannel(text: str) -> bool:
    """True when the text is only short acknowledgements or noise (also True for empty text). Companion words
    ("hai", "sir") count only next to an acknowledgement."""
    words = speech_words(text)
    if not all(w in BACKCHANNELS or w in COMPANIONS for w in words):
        return False
    return not words or any(w in BACKCHANNELS for w in words)


def barge_in(context: str, text: str, whole: bool = False) -> bool:
    """True when the caller's text since a response started (text) is more than acknowledgements and noise.
    context is the caller text from just before the response: it completes a word cut at the start ("Ac" | "cha")
    and gives a companion word its acknowledgement ("theek" | "hai"), but its own words are never judged.
    whole=False judges complete words only; whole=True counts the trailing word as complete (the caller paused)."""
    full = context + text
    if not whole:
        full = split_partial(full)[0]
    cut = len(context)
    judged: list[str] = []
    before: list[str] = []
    for m in _WORD.finditer(full):
        (judged if m.end() > cut else before).append(m.group())  # a word that ends after the cut is judged whole
    words = speech_words(" ".join(judged))
    if not words:  # noise, or nothing complete yet
        return False
    if not all(w in BACKCHANNELS or w in COMPANIONS for w in words):
        return True
    if any(w in BACKCHANNELS for w in words):
        return False
    prev = speech_words(" ".join(before))
    return not (prev and prev[-1] in BACKCHANNELS)  # "hai" alone, unless it follows an acknowledgement


def split_partial(text: str) -> tuple[str, str]:
    """(complete part, trailing partial word). A word is complete once whitespace or punctuation follows it; the
    last word of a delta that ends inside it ("Ac") is partial until the next delta or a pause."""
    if not text or text[-1].isspace() or text[-1] in _BOUNDARY:
        return text, ""
    m = _TRAILING_WORD.search(text)
    return text[:m.start()], m.group()


def _keep_tail(text: str) -> str:
    """The last MAX_CALLER_TEXT characters, starting at a word so a cut word is never judged."""
    if len(text) <= MAX_CALLER_TEXT:
        return text
    tail = text[-MAX_CALLER_TEXT:]
    if not text[-MAX_CALLER_TEXT - 1].isspace():
        tail = _LEADING_WORD.sub("", tail)  # the rest of a word cut in two
    return tail


@dataclass(eq=False)
class Response:
    seq: int
    state: str = "generated"
    marks_sent: int = 0
    marks_acked: int = 0
    pending: set = field(default_factory=set)
    audio_ms_sent: float = 0.0
    audio_ms_acked: float = 0.0
    first_sent_at: Optional[float] = None
    last_audio_at: float = 0.0
    ended_at: Optional[float] = None
    interrupted_after_ms: Optional[int] = None
    caller_text: str = ""  # caller transcript received while this response was playing
    caller_context: Optional[str] = None  # caller text from just before (set at the first caller delta), not judged
    caller_first_at: Optional[float] = None
    done: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    def event(self) -> dict:
        """persona.playback event data."""
        return {"response_seq": self.seq, "state": self.state, "marks_sent": self.marks_sent,
                "marks_acked": self.marks_acked, "interrupted_after_ms": self.interrupted_after_ms,
                "audio_ms": int(self.audio_ms_sent), "played_audio_ms": int(self.audio_ms_acked)}


def delivery_for(responses: Iterable[Response]) -> str:
    """Conservative delivery of a persona line: played only when every response it overlapped was fully played."""
    states = [r.state for r in responses]
    if not states:
        return "unknown"
    if any(s in ("interrupted", "cleared") for s in states):
        return "interrupted"
    if all(s == "played" for s in states):
        return "played"
    return "unknown"


class PlaybackTracker:
    def __init__(self, gap_s: float, hold_s: float = 0.3) -> None:
        self.gap_s = gap_s
        self.hold_s = hold_s  # caller deltas further apart than this do not join a word (the bridge's word hold)
        self.current: Optional[Response] = None
        self.responses: "OrderedDict[int, Response]" = OrderedDict()
        self.pending_marks: set[str] = set()
        self._mark_owner: dict[str, tuple[Response, float]] = {}
        self._seq = 0
        self._marks = 0
        self.clears = 0
        self.echoed_after_clear = 0
        self.unknown_marks = 0
        self.last_caller_at: Optional[float] = None  # latest caller transcript delta (bridge clock)
        self._recent = ""  # the caller's latest run of deltas, each within hold_s of the previous (bounded)
        self._recent_at: Optional[float] = None

    @property
    def marks_sent(self) -> int:
        return self._marks

    @property
    def started(self) -> int:
        """Responses started on this call."""
        return self._seq

    def playing(self) -> Optional[Response]:
        """The current response while Twilio still holds some of its audio."""
        r = self.current
        return r if r is not None and r.state == "queued" and r.pending else None

    def add_audio(self, nbytes: int, now: float) -> tuple[Response, str, list[Response]]:
        """Register one outbound audio chunk. Returns (its response, the mark name to send after the media,
        responses that became played because a new response started)."""
        settled: list[Response] = []
        cur = self.current
        # the previous response finished playing and the caller spoke since: this audio is a reply
        replied = (cur is not None and not cur.pending and self.last_caller_at is not None
                   and self.last_caller_at > cur.last_audio_at)
        if cur is None or cur.terminal or replied or now - cur.last_audio_at >= self.gap_s:
            if cur is not None and self._settle(cur, now, force_closed=True):
                settled.append(cur)
            self._seq += 1
            cur = Response(seq=self._seq, first_sent_at=now)
            self.current = cur
            self.responses[cur.seq] = cur
            settled.extend(self._evict(now))
        self._marks += 1
        name = f"m{self._marks}"
        ms = nbytes / MULAW_BYTES_PER_MS
        cur.state = "queued"
        cur.marks_sent += 1
        cur.audio_ms_sent += ms
        cur.last_audio_at = now
        cur.pending.add(name)
        self.pending_marks.add(name)
        self._mark_owner[name] = (cur, ms)
        return cur, name, settled

    def _evict(self, now: float) -> list[Response]:
        """Keep at most MAX_TRACKED responses: finished ones go first. Responses whose marks Twilio never echoes
        are given up as unknown once there are MAX_TRACKED * 4 of them."""
        gone: list[Response] = []
        while len(self.responses) > MAX_TRACKED:
            victim = next((r for r in self.responses.values() if r.terminal), None)
            if victim is None:
                if len(self.responses) <= MAX_TRACKED * 4:
                    break
                victim = next(iter(self.responses.values()))
                self._forget_marks(victim)
                self._finish(victim, "unknown", now)
                gone.append(victim)
            del self.responses[victim.seq]
        return gone

    def _forget_marks(self, resp: Response) -> None:
        for name in resp.pending:
            self.pending_marks.discard(name)
            self._mark_owner.pop(name, None)
        resp.pending.clear()

    def ack(self, name: str, now: float) -> Optional[Response]:
        """Twilio echoed a mark. Returns the response if this made it played."""
        self.pending_marks.discard(name)
        owner = self._mark_owner.pop(name, None)
        if owner is None:
            self.unknown_marks += 1  # an echo after a clear, or a name we never sent
            return None
        resp, ms = owner
        resp.pending.discard(name)
        if resp.state != "queued":
            return None
        resp.marks_acked += 1
        resp.audio_ms_acked += ms
        return resp if self._settle(resp, now) else None

    def settle_due(self, now: float) -> Optional[Response]:
        """Called once gap_s after the last audio: the drained current response is played."""
        cur = self.current
        if cur is not None and self._settle(cur, now):
            return cur
        return None

    def needs_settle_check(self) -> Optional[float]:
        """When the current response is drained but may still get audio: the time to check again."""
        cur = self.current
        if cur is not None and cur.state == "queued" and not cur.pending:
            return cur.last_audio_at + self.gap_s
        return None

    def _settle(self, resp: Response, now: float, force_closed: bool = False) -> bool:
        if resp.state != "queued" or resp.pending:
            return False
        if not force_closed and resp is self.current and now - resp.last_audio_at < self.gap_s:
            return False
        self._finish(resp, "played", now)
        return True

    def caller_speech(self, text: str, now: float, evidence_at: Optional[float] = None) -> Optional[Response]:
        """Caller transcript arrived. Returns the playing response when this is a barge-in (not a backchannel).
        Only complete words are judged; a trailing partial word waits for the next delta or caller_pause()."""
        speech = bool(text.strip())
        if speech:
            self.last_caller_at = now
        recent = self._recent if self._recent_at is not None and now - self._recent_at <= self.hold_s else ""
        self._recent = _keep_tail(recent + text)
        self._recent_at = now
        resp = self.playing()
        if resp is None:
            return None
        if resp.caller_context is None:  # the first caller delta since this response started
            resp.caller_context = recent
        if speech and resp.caller_first_at is None:
            start = evidence_at if evidence_at is not None else now
            if resp.first_sent_at is not None:
                start = max(start, resp.first_sent_at)
            resp.caller_first_at = start
        joined = resp.caller_text + text
        resp.caller_text = _keep_tail(joined)
        if len(resp.caller_text) < len(joined):
            resp.caller_context = ""  # the start was cut off: the context no longer joins the text
        if not barge_in(resp.caller_context, resp.caller_text):
            return None
        return resp

    def word_pending(self) -> bool:
        """The playing response has caller text whose last word is not complete yet."""
        resp = self.playing()
        return (resp is not None and bool(resp.caller_text)
                and bool(split_partial((resp.caller_context or "") + resp.caller_text)[1]))

    def caller_pause(self) -> Optional[Response]:
        """No caller delta for a moment: the trailing word counts as complete. Returns the playing response when
        the caller text is a barge-in."""
        resp = self.playing()
        if resp is None or not barge_in(resp.caller_context or "", resp.caller_text, whole=True):
            return None
        return resp

    def clear(self, reason: str, now: float) -> list[Response]:
        """A clear goes to Twilio: every response with audio still buffered is cut. reason "barge_in" gives the
        state interrupted, anything else cleared."""
        cut = [r for r in self.responses.values() if r.state == "queued" and r.pending]
        if not cut:
            return []
        self.clears += 1
        state = "interrupted" if reason == "barge_in" else "cleared"
        for r in cut:
            self._forget_marks(r)
            if r.first_sent_at is not None:
                r.interrupted_after_ms = int((now - r.first_sent_at) * 1000)
            self._finish(r, state, now)
        return cut

    def clear_failed(self, cut: list[Response], now: float) -> None:
        """The clear for these responses never reached Twilio (the socket failed): what played is not known."""
        self.clears -= 1
        for r in cut:
            r.interrupted_after_ms = None
            self._finish(r, "unknown", now)

    def finalize(self, now: float) -> list[Response]:
        """Call over: drained responses are played, anything with marks pending is unknown."""
        out = []
        for r in self.responses.values():
            if r.terminal:
                continue
            self._finish(r, "played" if r.state == "queued" and not r.pending else "unknown", now)
            out.append(r)
        self.pending_marks.clear()
        self._mark_owner.clear()
        return out

    @staticmethod
    def _finish(resp: Response, state: str, now: float) -> None:
        resp.state = state
        resp.ended_at = now
        resp.done.set()
