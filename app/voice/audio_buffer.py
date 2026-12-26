"""Bounded, ordered buffer for caller audio that arrives before GPT-Live sends session.started.

GPT-Live accepts no audio before session.started [OAI-WS], but the caller may speak as soon as the call connects.
Frames are kept as the base64 strings Twilio sent (they are forwarded unchanged) and bounded by bytes, by audio
duration and by frame count. On overflow the oldest frames go and their duration is counted as dropped, so the
newest (most recent) speech is what GPT-Live hears. drain() hands every frame out once, in arrival order.
"""
from __future__ import annotations

from collections import deque
from typing import Optional

from app.voice.live_protocol import MULAW_BYTES_PER_MS, b64_len

MAX_MS = 3000  # at most 3 s of 8 kHz mu-law
MAX_FRAMES = 400  # guards against floods of tiny frames (Twilio sends about 50 frames per second)


class PreStartBuffer:
    def __init__(self, max_ms: int = MAX_MS, max_frames: int = MAX_FRAMES) -> None:
        self.max_bytes = max_ms * MULAW_BYTES_PER_MS
        self.max_frames = max_frames
        self._frames: deque[tuple[str, int]] = deque()
        self._bytes = 0
        self.buffered_bytes = 0  # everything ever accepted
        self.dropped_bytes = 0  # overflow (oldest first) plus anything discarded unflushed
        self.peak_bytes = 0
        self.closed = False  # after drain() or discard() nothing more is accepted

    def __len__(self) -> int:
        return len(self._frames)

    @property
    def size_bytes(self) -> int:
        return self._bytes

    @property
    def buffered_ms(self) -> int:
        return self.buffered_bytes // MULAW_BYTES_PER_MS

    @property
    def dropped_ms(self) -> int:
        return self.dropped_bytes // MULAW_BYTES_PER_MS

    def append(self, payload: str) -> bool:
        """Keep a frame; False when the buffer no longer accepts audio (already drained or discarded)."""
        if self.closed or not payload:
            return False
        n = b64_len(payload)
        if n > self.max_bytes:  # one frame larger than the whole budget: keep nothing of the older audio
            self.dropped_bytes += n + self._bytes
            self._frames.clear()
            self._bytes = 0
            return True
        self._frames.append((payload, n))
        self._bytes += n
        self.buffered_bytes += n
        while self._bytes > self.max_bytes or len(self._frames) > self.max_frames:
            _, old = self._frames.popleft()
            self._bytes -= old
            self.dropped_bytes += old
        self.peak_bytes = max(self.peak_bytes, self._bytes)
        return True

    def pop(self) -> Optional[str]:
        """Oldest frame, or None when empty. Used by the single flush after session.started."""
        if not self._frames:
            return None
        payload, n = self._frames.popleft()
        self._bytes -= n
        return payload

    def close(self) -> None:
        """No more frames accepted (after the flush)."""
        self.closed = True

    def discard(self) -> int:
        """Drop everything still held (call ended before GPT-Live was ready). Returns the dropped duration in ms."""
        ms = self._bytes // MULAW_BYTES_PER_MS
        self.dropped_bytes += self._bytes
        self._frames.clear()
        self._bytes = 0
        self.closed = True
        return ms
