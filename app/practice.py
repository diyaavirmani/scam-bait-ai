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

    def prune(self):
        now = time.monotonic()
        for entries in (self.codes, self.sessions):
            while entries and entries[next(iter(entries))].expires <= now:
                entries.pop(next(iter(entries)))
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
