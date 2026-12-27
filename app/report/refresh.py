"""One debounced, single-worker refresh queue per event bus.

Never issue model requests here. Read the previous links as well as current candidates so
a removed bridge or a reclassified participant can invalidate both sides of a split.
"""
from __future__ import annotations

import asyncio
import json
import logging

from app.related import MAX_CANDIDATES, MAX_LINKS, related

log = logging.getLogger("scambait.report.refresh")
DEBOUNCE_SECONDS = 0.25
MAX_PENDING = 64
PAGE_SIZE = 16


class RefreshQueue:
    def __init__(self, bus):
        self.bus = bus
        self.ready = False
        self._pending: set[str] = set()
        self._scan = False
        self._task = None

    def committed(self, event):
        if event.type == "case.summary":
            if event.data.get("report") or event.data.get("report_status") == "generating":
                self.ready = True
            return
        if not self.ready or not event.case_id:
            return
        if event.type not in ("message.received", "transcript.committed", "case.state",
                              "network.invalidated", "interaction.classified", "evidence.reviewed", "case.reviewed"):
            return
        if event.type == "case.state" and event.data.get("dimension") == "transport":
            return
        if not self._scan:
            self._pending.add(event.case_id)
            if len(self._pending) > MAX_PENDING:
                self._pending.clear()
                self._scan = True
        self._schedule()

    def recover(self):
        """Reconcile closed cases after runtime startup, including an interrupted first write."""
        self.ready = True
        self._scan = True
        self._schedule()

    def _schedule(self):
        from app.orchestrator import state
        if self._task is None or self._task.done():
            self._task = state.spawn(self._run())

    async def _run(self):
        store = self.bus.store
        connection = getattr(store, "_db", None)
        while self._pending or self._scan:
            await asyncio.sleep(DEBOUNCE_SECONDS)
            changed, full = self._pending, self._scan
            self._pending, self._scan = set(), False
            if not self._current(connection):
                return
            targets = set(changed)
            if not full:
                for cid in changed:
                    case = await store.get_case(cid)
                    if case:
                        targets.update(r["case_id"] for r in await related(store, case, limit=MAX_CANDIDATES + 1))
                    if len(targets) > MAX_CANDIDATES:
                        full = True
                        break
            cursor = ""
            while self._current(connection):
                rows = await self._page(cursor, targets, changed, full)
                for row in rows:
                    if not self._current(connection):
                        return
                    await self._refresh(row)
                    cursor = row["id"]
                if len(rows) < PAGE_SIZE:
                    break
                await asyncio.sleep(0)

    def _current(self, connection):
        from app.runtime import get_runtime
        # Discard jobs from a closed connection. Recovery handles the next runtime.
        return (connection is not None and getattr(self.bus.store, "_db", None) is connection
                and get_runtime().bus is self.bus)

    async def _page(self, cursor, targets, changed, full):
        # An active case never gets a final report. Compare only formerly linked cases plus the
        # new candidate set. Old network members beyond the displayed top five also need checking.
        where = "" if full else """
            AND (c.id IN (SELECT value FROM json_each(?)) OR EXISTS (
              SELECT 1 FROM json_each(e.data, '$.report.analytics.related') AS lead
              WHERE json_extract(lead.value, '$.case_id') IN (SELECT value FROM json_each(?))
                 OR (c.channel!='playground' AND json_array_length(e.data,'$.report.analytics.related')>=?
                     AND json_extract(lead.value, '$.network') = 1)))"""
        args = () if full else (json.dumps(sorted(targets)), json.dumps(sorted(changed)), MAX_LINKS)
        return await self.bus.store._all(f"""
            SELECT c.id, c.channel FROM cases c
            LEFT JOIN events e ON e.id = (
                SELECT id FROM events WHERE case_id=c.id AND type='case.summary'
                AND (json_extract(data,'$.report_status') IS NOT NULL OR json_extract(data,'$.report') IS NOT NULL)
                ORDER BY id DESC LIMIT 1)
            WHERE c.status='closed' AND c.id>?
              AND (e.id IS NOT NULL OR (? AND EXISTS (
                  SELECT 1 FROM messages WHERE case_id=c.id AND role='scammer')))
              {where} ORDER BY c.id LIMIT ?""", (cursor, int(full), *args, PAGE_SIZE))

    async def _refresh(self, row):
        from app.orchestrator import state
        from app.report import refresh_case_report
        cid = row["id"]
        st = state._states.get(cid)
        if st and (st.late_report_pending or st.termination_pending == "session_reset"):
            return
        try:
            if row["channel"] == "playground":
                # The session deletion path cancels and joins work by this name before purging files.
                task = state.spawn(refresh_case_report(cid))
                task.set_name("playground:" + cid)
                await asyncio.gather(task, return_exceptions=True)
            else:
                await refresh_case_report(cid)
        except Exception:
            log.warning("Could not refresh case report for %s", cid)
