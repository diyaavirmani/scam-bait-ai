"""Event bus: persist to the events table first, then fan out to SSE subscribers. Track C, commit 17.

- emit(event) stores the event with store.add_event (which gives it its id), except the high-volume
  types in UNSTORED (transcript.partial, ratelimit.status), whose id stays None.
- Then it puts the event on every subscriber queue without waiting. A subscriber whose queue is full
  is dropped (queue.dropped = True); its SSE stream closes and the browser reconnects with
  Last-Event-ID, which replays the gap from SQLite.
- emit never blocks on a slow subscriber and never raises to the caller.
"""
from __future__ import annotations

import asyncio
import logging

from app.models import Event

log = logging.getLogger("scambait.events")

UNSTORED = frozenset({"transcript.partial", "ratelimit.status"})
QUEUE_SIZE = 1000


class Bus:
    def __init__(self, store, queue_size: int = QUEUE_SIZE) -> None:
        from app.report.refresh import RefreshQueue
        self.report_refresh = RefreshQueue(self)
        self.store = store
        self.queue_size = queue_size
        self._subs: set[asyncio.Queue] = set()

    async def emit(self, event: Event) -> Event:
        if event.type not in UNSTORED and self.store is not None:
            try:
                event.id = await self.store.add_event(event)
            except Exception:  # the pipeline must keep going even if the DB write fails
                log.exception("event store failed for type=%s", event.type)
                if "participant" in event.data or event.type == "case.summary":
                    return event  # never publish an uncommitted decision or report
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                self._subs.discard(q)
                q.dropped = True  # type: ignore[attr-defined]
                log.warning("dropped a slow SSE subscriber; it will reconnect and replay")
            except Exception:
                log.exception("fan-out failed")
        if event.type == "intel.extracted":
            from app.networks import on_intel_extracted
            await on_intel_extracted(self, event)  # cheap SQL + union-find; emits network.updated; never raises
        state_change = event.type == "case.state" and (
            event.data.get("dimension") == "fraud" or event.data.get("to") == "assistance")
        correction = event.type == "transcript.committed" and event.data.get("correction")
        if event.type == "message.received" and event.data.get("role") == "scammer":
            from app.extraction.spoken import may_correct_identifier
            correction = may_correct_identifier(event.data.get("text") or "")
        if event.id and (correction or state_change or event.type in ("case.reviewed", "evidence.reviewed", "intel.extracted")):
            # An empty graph has no network.updated payload. Invalidate on relevant commits, including removals.
            await self.emit(Event(type="network.invalidated", case_id=event.case_id, channel=event.channel,
                                  data={"cause": event.type, "event_id": event.id}))
        if event.id:
            self.report_refresh.committed(event)
        return event

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=self.queue_size)
        q.dropped = False  # type: ignore[attr-defined]
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)


async def emit(event: Event) -> Event:
    """Module-level helper used by every track: emit(Event(...))."""
    from app.runtime import get_runtime
    return await get_runtime().bus.emit(event)


from app.events.sse import router  # noqa: E402  (exposed for app/main.py)

__all__ = ["Bus", "emit", "router", "UNSTORED"]
