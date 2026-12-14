"""Rule engine: fixed thresholds an admin can change on the Settings page."""
from __future__ import annotations

from dataclasses import dataclass

# Metric rules, in priority order (the first hit names the alert when several fire at once).
METRIC_RULES = ["cpu", "mem", "disk", "resp_ms", "error_count"]

UNITS = {"cpu": "%", "mem": "%", "disk": "%", "resp_ms": " ms", "error_count": " errors/min",
         "failed_logins": " failed logins/min"}

LABELS = {"cpu": "CPU", "mem": "Memory", "disk": "Disk", "resp_ms": "Response time",
          "error_count": "Error log lines", "failed_logins": "Failed logins"}

DEFAULT_THRESHOLDS = {"cpu": 90.0, "mem": 90.0, "disk": 90.0, "failed_logins": 10.0,
                      "resp_ms": 2000.0, "error_count": 20.0,
                      "forecast_horizon_min": 15.0, "alert_group_minutes": 10.0}


@dataclass(frozen=True)
class RuleHit:
    feature: str
    value: float
    threshold: float

    def describe(self) -> str:
        unit = UNITS.get(self.feature, "")
        return f"{LABELS.get(self.feature, self.feature)} {self.value:g}{unit} is above the limit of {self.threshold:g}{unit}"


def check_metrics(record: dict, thresholds: dict) -> list[RuleHit]:
    hits = []
    for feature in METRIC_RULES:
        value = record.get(feature)
        limit = thresholds.get(feature)
        if value is None or limit is None:
            continue
        if float(value) > float(limit):
            hits.append(RuleHit(feature, float(value), float(limit)))
    return hits


def check_failed_logins(failed_in_window: int, thresholds: dict) -> RuleHit | None:
    limit = thresholds.get("failed_logins")
    if limit is not None and failed_in_window > limit:
        return RuleHit("failed_logins", float(failed_in_window), float(limit))
    return None
