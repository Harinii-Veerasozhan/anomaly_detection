"""Rolling one-minute window of login attempts per host."""
from __future__ import annotations

from collections import Counter, deque

WINDOW_SECONDS = 60


class AuthWindow:
    def __init__(self):
        self.events: deque = deque()  # (time, username, source_ip, success)

    def add(self, t: float, username: str, source_ip: str, success: bool) -> None:
        self.events.append((t, username, source_ip, success))
        self.trim(t)

    def trim(self, now: float) -> None:
        while self.events and self.events[0][0] < now - WINDOW_SECONDS:
            self.events.popleft()

    def features(self, now: float) -> dict:
        self.trim(now)
        failed = [e for e in self.events if not e[3]]
        return {
            "failed_logins": len(failed),
            "distinct_ips": len({e[2] for e in failed}),
            "distinct_users": len({e[1] for e in failed}),
        }

    def top_failed_ip(self) -> tuple[str | None, int]:
        counts = Counter(e[2] for e in self.events if not e[3])
        if not counts:
            return None, 0
        ip, n = counts.most_common(1)[0]
        return ip, n

    def failed_users(self, limit: int = 5) -> list[str]:
        counts = Counter(e[1] for e in self.events if not e[3])
        return [u for u, _ in counts.most_common(limit)]
