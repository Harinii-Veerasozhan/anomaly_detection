"""Early warning: fits a straight line to the last few minutes of a metric and estimates
when it will cross its threshold.

It only warns about steady trends (good straight-line fit, rising, enough data).
Sudden spikes cannot be forecast; the rules and the ML model catch those.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

FORECAST_METRICS = ["cpu", "mem", "disk", "error_count"]
WINDOW_SECONDS = 600       # look at the last 10 minutes
MIN_POINTS = 20
MIN_SPAN_SECONDS = 180     # at least 3 minutes of data
MIN_R2 = 0.6               # how well the straight line must fit
MIN_SLOPE_PER_MIN = {"cpu": 0.5, "mem": 0.2, "disk": 0.05, "error_count": 0.5}


@dataclass
class Forecast:
    metric: str
    current: float
    slope_per_min: float
    threshold: float
    minutes_to_threshold: float
    r2: float

    def describe(self) -> str:
        unit = "%" if self.metric in ("cpu", "mem", "disk") else " errors/min"
        name = {"cpu": "CPU", "mem": "Memory", "disk": "Disk", "error_count": "Error rate"}[self.metric]
        return (f"{name} is at {self.current:.1f}{unit} and rising {self.slope_per_min:.2f}{unit} per minute. "
                f"Expected to reach {self.threshold:g}{unit} in about {self.minutes_to_threshold:.0f} min.")


def fit_trend(times: np.ndarray, values: np.ndarray) -> tuple[float, float, float]:
    """Least-squares line. Returns (slope per second, intercept, R squared)."""
    slope, intercept = np.polyfit(times, values, 1)
    predicted = slope * times + intercept
    ss_res = float(np.sum((values - predicted) ** 2))
    ss_tot = float(np.sum((values - values.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return float(slope), float(intercept), r2


def forecast_metric(metric: str, points: list[tuple[float, float]], threshold: float,
                    horizon_min: float, now: float) -> Forecast | None:
    pts = [(t, v) for t, v in points if v is not None and t >= now - WINDOW_SECONDS]
    if len(pts) < MIN_POINTS:
        return None
    times = np.array([p[0] for p in pts], dtype=float)
    values = np.array([p[1] for p in pts], dtype=float)
    if times.max() - times.min() < MIN_SPAN_SECONDS:
        return None
    t0 = times.min()
    slope, intercept, r2 = fit_trend(times - t0, values)
    slope_min = slope * 60
    if r2 < MIN_R2 or slope_min < MIN_SLOPE_PER_MIN.get(metric, 0.1):
        return None
    current = slope * (now - t0) + intercept
    if current >= threshold:
        return None  # already over the limit: that is the rules' job, not a forecast
    minutes = (threshold - current) / slope_min
    if minutes > horizon_min:
        return None
    return Forecast(metric, float(current), float(slope_min), float(threshold), float(minutes), float(r2))


class HostSeries:
    """Recent (time, value) points per metric for one host."""

    def __init__(self):
        self.series = {m: deque() for m in FORECAST_METRICS}

    def add(self, t: float, record: dict) -> None:
        for m in FORECAST_METRICS:
            v = record.get(m)
            if v is None:
                continue
            dq = self.series[m]
            dq.append((t, float(v)))
            while dq and dq[0][0] < t - WINDOW_SECONDS:
                dq.popleft()

    def forecasts(self, thresholds: dict, now: float) -> list[Forecast]:
        horizon = float(thresholds.get("forecast_horizon_min", 15))
        out = []
        for m in FORECAST_METRICS:
            if m not in thresholds:
                continue
            f = forecast_metric(m, list(self.series[m]), float(thresholds[m]), horizon, now)
            if f:
                out.append(f)
        return out
