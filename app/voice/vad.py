"""Optional local energy VAD on the caller's inbound mu-law audio (VOICE_LOCAL_VAD=1, default off).

GPT-Live has no speech-started event [live_protocol.py], so barge-in is normally detected from the first caller
transcript delta. This detector can fire earlier: it decodes each 20 ms frame (160 bytes at 8 kHz) through a
256-entry G.711 mu-law table and compares the mean absolute amplitude with a threshold. Speech must last
min_speech_ms without a longer gap than hangover_ms before it counts, so a short "haan" or a click does not
interrupt the persona. Pure Python, integer math only.

Limits: an energy detector cannot tell the caller from line echo of our own audio or loud background noise, which
is why it is off by default and needs tuning on a real phone line.
"""
from __future__ import annotations

import os
from typing import Optional

FRAME_BYTES = 160  # 20 ms at 8000 samples per second, one byte per sample
FRAME_MS = 20


def _mulaw_to_linear(byte: int) -> int:
    u = ~byte & 0xFF
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    sample = (((mantissa << 3) + 0x84) << exponent) - 0x84
    return -sample if sign else sample


MULAW_ABS: tuple[int, ...] = tuple(abs(_mulaw_to_linear(b)) for b in range(256))


def frame_energy(frame: bytes) -> int:
    """Mean absolute linear amplitude (0 to 32124) of one mu-law frame."""
    if not frame:
        return 0
    table = MULAW_ABS
    return sum(table[b] for b in frame) // len(frame)


def enabled() -> bool:
    return os.getenv("VOICE_LOCAL_VAD", "0").strip() == "1"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


class EnergyVAD:
    def __init__(self, threshold: Optional[int] = None, min_speech_ms: Optional[int] = None,
                 hangover_ms: Optional[int] = None) -> None:
        self.threshold = threshold if threshold is not None else _env_int("VOICE_VAD_THRESHOLD", 900)
        self.min_speech_ms = min_speech_ms if min_speech_ms is not None else _env_int("VOICE_VAD_MIN_SPEECH_MS", 400)
        self.hangover_ms = hangover_ms if hangover_ms is not None else _env_int("VOICE_VAD_HANGOVER_MS", 200)
        self._rest = b""
        self._speech_ms = 0  # length of the current run of speech (short gaps included)
        self._gap_ms = 0
        self._fired = False
        self.frames = 0
        self.triggers = 0

    def feed(self, audio: bytes) -> bool:
        """Process raw mu-law bytes; True once per speech run, when it has lasted min_speech_ms."""
        data = self._rest + audio
        fired = False
        n = len(data) - len(data) % FRAME_BYTES
        for i in range(0, n, FRAME_BYTES):
            if self._frame(data[i:i + FRAME_BYTES]):
                fired = True
        self._rest = data[n:]
        return fired

    def _frame(self, frame: bytes) -> bool:
        self.frames += 1
        if frame_energy(frame) >= self.threshold:
            self._speech_ms += FRAME_MS + self._gap_ms
            self._gap_ms = 0
            if not self._fired and self._speech_ms >= self.min_speech_ms:
                self._fired = True
                self.triggers += 1
                return True
            return False
        if self._speech_ms:
            self._gap_ms += FRAME_MS
            if self._gap_ms > self.hangover_ms:  # the speech run is over
                self._speech_ms = 0
                self._gap_ms = 0
                self._fired = False
        return False
