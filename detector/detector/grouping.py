"""Alert grouping: repeats of the same problem on the same host update one alert
instead of creating hundreds (and sending hundreds of SMS)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .severity import higher


@dataclass
class GroupDecision:
    action: str               # "create" or "update"
    severity: str
    predicted: bool
    upgraded: bool            # severity went up on an existing alert


def decide(existing: dict | None, severity: str, predicted: bool, now: datetime, group_minutes: float) -> GroupDecision:
    """existing = the latest non-resolved alert for this host and anomaly type, or None."""
    if existing is None or existing["status"] == "resolved" or \
            now - existing["last_seen"] > timedelta(minutes=group_minutes):
        return GroupDecision("create", severity, predicted, False)
    new_sev = higher(existing["severity"], severity)
    return GroupDecision(
        "update",
        new_sev,
        bool(existing["predicted"] and predicted),   # a real anomaly turns a prediction into a real alert
        new_sev != existing["severity"],
    )
