"""Pure helpers for metric minute buckets and aggregation."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import fmean
from typing import Iterable


def _utc_datetime(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def minute_bucket(value: datetime | str) -> datetime:
    stamp = _utc_datetime(value)
    return stamp.replace(second=0, microsecond=0)


def rollup_metrics(records: Iterable[dict]) -> dict:
    """Calculate the minute aggregate fields from actual metric records."""
    rows = list(records)
    if not rows:
        raise ValueError("At least one metric record is required")

    def values(field: str) -> list[float]:
        return [float(row[field]) for row in rows if row.get(field) is not None]

    def average(field: str) -> float | None:
        present = values(field)
        return fmean(present) if present else None

    def maximum(field: str) -> float | None:
        present = values(field)
        return max(present) if present else None

    errors = [int(row["error_count"]) for row in rows if row.get("error_count") is not None]
    return {
        "sample_count": len(rows),
        "cpu_count": len(values("cpu")),
        "mem_count": len(values("mem")),
        "disk_count": len(values("disk")),
        "net_in_count": len(values("net_in")),
        "net_out_count": len(values("net_out")),
        "resp_ms_count": len(values("resp_ms")),
        "cpu_avg": average("cpu"),
        "cpu_max": maximum("cpu"),
        "mem_avg": average("mem"),
        "mem_max": maximum("mem"),
        "disk_avg": average("disk"),
        "disk_max": maximum("disk"),
        "net_in_avg": average("net_in"),
        "net_in_max": maximum("net_in"),
        "net_out_avg": average("net_out"),
        "net_out_max": maximum("net_out"),
        "resp_ms_avg": average("resp_ms"),
        "resp_ms_max": maximum("resp_ms"),
        "error_count_max": max(errors) if errors else None,
    }
