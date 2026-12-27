"""Short-lived, one-case viewers for consented exercises on our single worker."""
from __future__ import annotations

import secrets
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Grant:
    channel: str
    case_id: str
    expires: float


class Viewers:
    # Called on the same event loop as the channel handlers. No await between
    # checking and consuming a code. Restarting the worker revokes access.
    def __init__(self):
        self.codes: dict[str, Grant] = {}
        self.sessions: dict[str, Grant] = {}
        self.attempts: deque[float] = deque()
        self.starts = deque()
        self.turns = deque()
        self.busy: set[str] = set()
        self.withdrawn: set[str] = set()

    def prune(self):
        now = time.monotonic()
        for entries in (self.codes, self.sessions):
            while entries and entries[next(iter(entries))].expires <= now:
                entries.pop(next(iter(entries)))
        self.withdrawn.intersection_update({grant.case_id for grant in self.sessions.values()})
        while self.attempts and self.attempts[0] <= now - 60:
            self.attempts.popleft()

    def issue(self, channel: str, case_id: str) -> str:
        self.prune()
        for code, grant in self.codes.items():
            if (grant.channel, grant.case_id) == (channel, case_id):
                return code
        code = f"{secrets.randbelow(10**10):010d}"
        while code in self.codes:
            code = f"{secrets.randbelow(10**10):010d}"
        self.codes[code] = Grant(channel, case_id, time.monotonic() + 180)
        return code

    def exchange(self, channel: str, code: str) -> str:
        self.prune()
        if len(self.attempts) >= 30:
            raise OverflowError
        grant = self.codes.get(code)
        if not grant or grant.channel != channel:
            self.attempts.append(time.monotonic())
            return ""
        del self.codes[code]
        token = secrets.token_urlsafe(32)
        self.sessions[token] = Grant(channel, grant.case_id, time.monotonic() + 1800)
        return token

    def allow(self, identity: str, *, start=False) -> bool:
        # Bounded single-worker budget across anonymous practice transports.
        now = time.monotonic()
        events, window, per_user, total = ((self.starts, 600, 5, 60) if start
                                           else (self.turns, 60, 15, 120))
        while events and events[0][0] <= now - window:
            events.popleft()
        if len(events) >= total or sum(key == identity for _, key in events) >= per_user:
            return False
        events.append((now, identity))
        return True

    def browser(self, cid: str) -> str:
        self.prune()
        token = secrets.token_urlsafe(32)
        self.sessions[token] = Grant("browser", cid, time.monotonic() + 1800)
        return token
