"""Passive observations for the current worker. No message bodies or addresses."""
from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone


def stamp(value: float | None) -> str | None:
    return datetime.fromtimestamp(value, timezone.utc).isoformat() if value is not None else None


@dataclass
class Activity:
    events: dict[str, float] = field(default_factory=dict)
    failure: str | None = None
    failed_at: float | None = None
    success_at: float | None = None

    def record(self, event: str) -> None:
        self.events[event] = time.time()

    def complete(self) -> None:
        self.record("interaction")
        self.success_at = self.events["interaction"]

    def fail(self, category: str) -> None:
        self.failed_at = time.time()
        self.failure = category

    def snapshot(self, freshness: int, *, detail: bool) -> dict:
        now = time.time()
        last = max(self.success_at or 0, self.failed_at or 0)
        activity = max(last, max(self.events.values(), default=0))
        if not activity:
            state = "awaiting_first_event"
        elif now - (last or activity) >= freshness:
            state = "stale"
        elif self.failed_at and self.failed_at == last:
            state = "degraded"
        elif self.success_at:
            state = "verified"
        else:
            state = "awaiting_first_event"
        data = {"state": state, "verified": state == "verified"}
        if detail:
            data.update(last_activity=stamp(activity or None), last_success=stamp(self.success_at),
                        last_failure=stamp(self.failed_at), failure_category=self.failure,
                        interaction_completed=self.success_at is not None,
                        events={key: stamp(val) for key, val in self.events.items()})
        return data


@dataclass
class ChannelHealth:
    telegram: Activity = field(default_factory=Activity)
    voice: Activity = field(default_factory=Activity)
    registration: dict = field(default_factory=dict)
    check_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Correlate the signed lifecycle for one call only. Never export correlation keys.
    calls: OrderedDict[str, set[str]] = field(default_factory=OrderedDict, repr=False)

    def call(self, sid: str, event: str) -> None:
        if event == "inbound" and sid not in self.calls:
            self.calls[sid] = set()
            if len(self.calls) > 512:
                self.calls.popitem(last=False)
        stages = self.calls.get(sid)
        if stages is None or event in stages or "completed" in stages:
            return
        if event == "response" and "speech" not in stages:
            return
        stages.add(event)
        self.voice.record(event)
        if event == "failed":
            self.voice.fail("voice_processing")
        elif event == "completed" and "failed" not in stages and {"consent", "speech", "response"} <= stages:
            self.voice.complete()
