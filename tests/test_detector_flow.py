"""End-to-end detector logic with an in-memory store (no Kafka or PostgreSQL needed)."""
from datetime import datetime, timezone

import numpy as np

from detector import main as det_main
from detector.grouping import decide
from detector.rules import DEFAULT_THRESHOLDS


class FakeStore:
    def __init__(self):
        self.metrics, self.auth, self.alerts, self.anomalies, self.remediations, self.blocks = [], [], [], [], [], []
        self.baseline = {}

    def thresholds(self): return dict(DEFAULT_THRESHOLDS)
    def hosts(self): return [{"host_id": "pc", "baseline_ready": False, "retrain_requested": False},
                             {"host_id": "dashboard", "baseline_ready": False, "retrain_requested": False}]
    def insert_metric(self, r): self.metrics.append(r)
    def insert_auth(self, r): self.auth.append(r)
    def set_baseline(self, h, ready, n): self.baseline[h] = (ready, n)
    def clear_retrain(self, h): pass
    def commit(self): pass
    def rollback(self): pass
    def cleanup(self): pass

    def record_anomaly(self, **kw):
        now = datetime.now(timezone.utc)
        self.anomalies.append(kw)
        existing = next((a for a in reversed(self.alerts) if a["host_id"] == kw["host_id"]
                         and a["anomaly_type"] == kw["anomaly_type"] and a["status"] != "resolved"), None)
        d = decide(existing, kw["severity"], kw["predicted"], now, kw["group_minutes"])
        if d.action == "create":
            a = {"id": len(self.alerts) + 1, "host_id": kw["host_id"], "anomaly_type": kw["anomaly_type"],
                 "severity": d.severity, "predicted": d.predicted, "status": "open", "last_seen": now,
                 "repeat_count": 1, "remediated": False, "explanation": kw["explanation"]}
            self.alerts.append(a)
        else:
            a = existing
            a.update(severity=d.severity, predicted=d.predicted, last_seen=now,
                     repeat_count=a["repeat_count"] + 1, explanation=kw["explanation"])
        return {"alert_id": a["id"], "severity": d.severity, "created": d.action == "create",
                "upgraded": d.upgraded, "remediated": a["remediated"]}

    def remediate(self, alert_id, host, action, target):
        self.remediations.append((alert_id, action, target))
        self.alerts[alert_id - 1]["remediated"] = True

    def block(self, alert_id, host, etype, value):
        self.blocks.append((alert_id, etype, value))
        self.alerts[alert_id - 1]["remediated"] = True


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def metric(t, rng, **over):
    r = {"host_id": "pc", "ts": iso(t), "cpu": float(rng.normal(20, 4)), "mem": float(rng.normal(45, 1)),
         "disk": 55.0, "net_in": float(abs(rng.normal(80, 10))), "net_out": float(abs(rng.normal(30, 5))),
         "resp_ms": float(abs(rng.normal(35, 5))), "error_count": 0, "top_process": "python3"}
    r.update(over)
    return r


def make_detector(tmp_path, monkeypatch):
    monkeypatch.setattr(det_main, "BASELINE_MINUTES", 10)
    return det_main.Detector(store=FakeStore(), model_dir=str(tmp_path))


def test_learning_then_cpu_incident_is_high_and_remediated(tmp_path, monkeypatch):
    d = make_detector(tmp_path, monkeypatch)
    rng = np.random.default_rng(7)
    t = 1_000_000.0
    for i in range(d.baseline_size):
        d.on_metric(metric(t + i * 5, rng))
    assert d.store.baseline["pc"] == (True, d.baseline_size)
    assert d.store.alerts == []  # normal data while learning raises nothing

    for i in range(60):  # five more minutes of normal data
        d.on_metric(metric(t + (d.baseline_size + i) * 5, rng))
    assert len(d.store.alerts) <= 1  # at most one rare false positive

    start = t + (d.baseline_size + 60) * 5
    for i in range(12):  # one minute of a real CPU incident
        d.on_metric(metric(start + i * 5, rng, cpu=97.0))
    cpu_alerts = [a for a in d.store.alerts if a["anomaly_type"] == "cpu"]
    assert len(cpu_alerts) == 1, "repeats must be grouped into one alert"
    a = cpu_alerts[0]
    assert a["severity"] == "HIGH" and a["repeat_count"] == 12
    assert "CPU 97% is above the limit of 90%" in a["explanation"] and "standard deviations" in a["explanation"]
    assert d.store.remediations and d.store.remediations[0][2] == "python3"
    assert len(d.store.remediations) == 1


def test_rule_only_during_learning_is_medium(tmp_path, monkeypatch):
    d = make_detector(tmp_path, monkeypatch)
    rng = np.random.default_rng(3)
    d.on_metric(metric(1000, rng, disk=95.0))
    assert d.store.alerts[0]["severity"] == "MEDIUM"
    assert d.store.alerts[0]["anomaly_type"] == "disk"


def test_brute_force_on_dashboard(tmp_path, monkeypatch):
    d = make_detector(tmp_path, monkeypatch)
    t = 2_000_000.0
    for i in range(d.baseline_size):  # quiet login baseline
        d.tick(t + i * 5)
    assert d.auth_models["dashboard"].ready
    for i in range(15):
        d.on_auth({"host_id": "dashboard", "ts": iso(t + d.baseline_size * 5 + i), "username": "admin@x.com",
                   "source_ip": "203.0.113.50", "success": False, "source": "dashboard"})
    alerts = [a for a in d.store.alerts if a["host_id"] == "dashboard"]
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "HIGH" and alerts[0]["repeat_count"] >= 9
    assert d.store.blocks == [(alerts[0]["id"], "ip", "203.0.113.50")]
    assert "203.0.113.50" in alerts[0]["explanation"]


def test_rising_disk_gives_early_warning(tmp_path, monkeypatch):
    d = make_detector(tmp_path, monkeypatch)
    rng = np.random.default_rng(5)
    t = 3_000_000.0
    for i in range(72):  # 6 minutes, disk rising 0.5 % per minute from 84 %
        d.on_metric(metric(t + i * 5, rng, disk=84 + 0.5 * i * 5 / 60))
    d.forecast(t + 71 * 5)
    warn = [a for a in d.store.alerts if a["anomaly_type"] == "disk"]
    assert len(warn) == 1 and warn[0]["severity"] == "LOW" and warn[0]["predicted"]
    assert "Expected to reach 90%" in warn[0]["explanation"]
