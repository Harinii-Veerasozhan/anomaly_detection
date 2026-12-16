"""Pure helpers for log deduplication."""
from __future__ import annotations

from datetime import datetime, timezone


DEDUPLICATED_LOG_LEVELS = frozenset({"INFO", "DEBUG"})


def _utc_datetime(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def should_deduplicate_log(
    level: str,
    previous_ts: datetime | str,
    incoming_ts: datetime | str,
    *,
    same_source: bool,
    same_message: bool,
) -> bool:
    """Return whether an INFO/DEBUG repeat belongs in the previous row."""
    if level.upper() not in DEDUPLICATED_LOG_LEVELS or not same_source or not same_message:
        return False
    age = (_utc_datetime(incoming_ts) - _utc_datetime(previous_ts)).total_seconds()
    return 0 <= age <= 60
