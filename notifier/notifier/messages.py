"""SMS text (pure function, unit tested)."""
from __future__ import annotations

MAX_LEN = 160


def build_sms(alert: dict) -> str:
    """One short SMS for a HIGH alert, at most 160 characters."""
    head = f"[{alert['severity']}] {alert['host_id']}: "
    tail = " Check dashboard."
    room = MAX_LEN - len(head) - len(tail)
    body = " ".join(str(alert.get("explanation", "")).split())
    if len(body) > room:
        body = body[: max(room - 3, 0)].rstrip(" .,;") + "..."
    return head + body + tail
