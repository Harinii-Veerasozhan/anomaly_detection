import numpy as np

from detector.forecaster import HostSeries, forecast_metric


def test_rising_disk_is_forecast():
    now = 10_000.0
    # disk rising 0.4 % per minute from 80 %, one point every 5 s for 6 minutes
    pts = [(now - 360 + i * 5, 80 + 0.4 * (i * 5) / 60) for i in range(73)]
    f = forecast_metric("disk", pts, threshold=90, horizon_min=30, now=now)
    assert f is not None
    assert abs(f.slope_per_min - 0.4) < 0.01
    assert 18 < f.minutes_to_threshold < 20  # 82.4 % now, 7.6 % to go at 0.4 %/min
    assert "Disk" in f.describe()


def test_flat_noisy_series_is_not_forecast():
    rng = np.random.default_rng(0)
    now = 10_000.0
    pts = [(now - 600 + i * 5, 40 + rng.normal(0, 5)) for i in range(120)]
    assert forecast_metric("cpu", pts, 90, 15, now) is None


def test_too_little_data_is_not_forecast():
    now = 1000.0
    pts = [(now - 50 + i * 5, 80 + i) for i in range(10)]
    assert forecast_metric("disk", pts, 90, 15, now) is None


def test_already_over_threshold_is_left_to_rules():
    now = 10_000.0
    pts = [(now - 300 + i * 5, 91 + i * 0.05) for i in range(61)]
    assert forecast_metric("disk", pts, 90, 15, now) is None


def test_host_series_keeps_only_window():
    s = HostSeries()
    for i in range(200):
        s.add(i * 5.0, {"cpu": 10, "mem": 20, "disk": 30, "error_count": 0})
    assert len(s.series["cpu"]) <= 121
