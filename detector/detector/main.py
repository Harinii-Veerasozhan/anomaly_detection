"""Detector service.

Consumes real-time records from Kafka (system-logs and auth-logs), checks each one with
Isolation Forest, the rule engine and the early-warning forecaster, assigns a severity,
explains it and stores the result. HIGH anomalies trigger a simulated remediation.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import time
from datetime import datetime

from . import rules, severity
from .auth_window import AuthWindow
from .explain import explain_auth, explain_metrics, remediation_for
from .forecaster import HostSeries
from .models import AUTH_FEATURES, METRIC_FEATURES, HostModel, vectorize
from .store import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("detector")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://anomaly:anomaly@localhost:5432/anomaly")
KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092")
TOPIC_METRICS = os.environ.get("TOPIC_METRICS", "system-logs")
TOPIC_AUTH = os.environ.get("TOPIC_AUTH", "auth-logs")
MODEL_DIR = os.environ.get("MODEL_DIR", "/app/models")
BASELINE_MINUTES = float(os.environ.get("BASELINE_MINUTES", "10"))
AGENT_INTERVAL_SECONDS = float(os.environ.get("AGENT_INTERVAL", "2"))
TICK_SECONDS = 5
FORECAST_EVERY = 30
REFRESH_EVERY = 30
CLEANUP_EVERY = 3600
AUTH_ML_MIN_FAILED = 3   # the auth model only counts when at least this many logins failed


def parse_ts(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


class Detector:
    def __init__(self, store=None, model_dir: str = MODEL_DIR):
        self.store = store or Store(DATABASE_URL)
        self.model_dir = model_dir
        self.thresholds = dict(rules.DEFAULT_THRESHOLDS)
        self.thresholds.update(self.store.thresholds())
        baseline = max(10, int(BASELINE_MINUTES * 60 / AGENT_INTERVAL_SECONDS))
        self.baseline_size = baseline
        self.metric_models: dict[str, HostModel] = {}
        self.auth_models: dict[str, HostModel] = {}
        self.auth_windows: dict[str, AuthWindow] = {}
        self.series: dict[str, HostSeries] = {}
        self.known_hosts: set[str] = set()
        self.running = True
        self._load_hosts()
        log.info("Detector ready. Baseline = %d readings (%.0f min) per host", baseline, BASELINE_MINUTES)

    # ---------- host state ----------
    def _models_for(self, host_id: str) -> tuple[HostModel, HostModel]:
        if host_id not in self.metric_models:
            m = HostModel(host_id, "metrics", METRIC_FEATURES, self.baseline_size, self.model_dir)
            a = HostModel(host_id, "auth", AUTH_FEATURES, self.baseline_size, self.model_dir)
            if m.load():
                log.info("Loaded saved metrics model for %s", host_id)
            if a.load():
                log.info("Loaded saved auth model for %s", host_id)
            self.metric_models[host_id], self.auth_models[host_id] = m, a
            self.auth_windows[host_id] = AuthWindow()
            self.series[host_id] = HostSeries()
            self.known_hosts.add(host_id)
        return self.metric_models[host_id], self.auth_models[host_id]

    def _load_hosts(self) -> None:
        for h in self.store.hosts():
            m, a = self._models_for(h["host_id"])
            if h["retrain_requested"]:
                self._retrain(h["host_id"])
            elif h["baseline_ready"] and not m.ready and h["host_id"] != "dashboard":
                self.store.set_baseline(h["host_id"], False, 0)  # model file lost: learn again
        self.store.commit()

    def _retrain(self, host_id: str) -> None:
        m, a = self._models_for(host_id)
        m.reset()
        a.reset()
        self.store.clear_retrain(host_id)
        log.info("Relearning normal behaviour of %s", host_id)

    def _refresh(self) -> None:
        self.thresholds = dict(rules.DEFAULT_THRESHOLDS)
        self.thresholds.update(self.store.thresholds())
        db_hosts = self.store.hosts()
        ids = {h["host_id"] for h in db_hosts}
        for h in db_hosts:
            self._models_for(h["host_id"])
            if h["retrain_requested"]:
                self._retrain(h["host_id"])
        for gone in self.known_hosts - ids:  # host deleted on the dashboard
            for d in (self.metric_models, self.auth_models, self.auth_windows, self.series):
                d.pop(gone, None)
        self.known_hosts &= ids
        self.store.commit()

    # ---------- detection ----------
    def _alert(self, host_id: str, log_type: str, sev: str, ml_flag: bool, rule_flag: bool, predicted: bool,
               anomaly_type: str, explanation: str, raw: dict, score=None, top_feature=None, top_z=None,
               block_ip: str | None = None) -> None:
        info = self.store.record_anomaly(
            host_id=host_id, log_type=log_type, severity=sev, ml_flag=ml_flag, rule_flag=rule_flag,
            predicted=predicted, anomaly_type=anomaly_type, top_feature=top_feature,
            z_score=top_z, ml_score=score.ml_score if score else None, explanation=explanation, raw=raw,
            group_minutes=self.thresholds.get("alert_group_minutes", 10))
        if info["severity"] == "HIGH" and not info["remediated"]:
            if block_ip:
                self.store.block(info["alert_id"], host_id, "ip", block_ip)
            else:
                action, target = remediation_for(anomaly_type, raw)
                self.store.remediate(info["alert_id"], host_id, action, target)
        if info["created"] or info["upgraded"]:
            log.warning("%s alert on %s: %s", info["severity"], host_id, explanation)

    def on_metric(self, r: dict) -> None:
        host_id = r["host_id"]
        model, _ = self._models_for(host_id)
        self.store.insert_metric(r)
        t = parse_ts(r["ts"])
        self.series[host_id].add(t, r)
        x = vectorize(r, METRIC_FEATURES)

        hits = rules.check_metrics(r, self.thresholds)
        score = model.score(x)
        if not model.ready:
            # Learn only from readings that break no rule, so an incident during the
            # learning phase does not become part of "normal".
            if not hits and model.add_baseline(x):
                model.save()
                self.store.set_baseline(host_id, True, self.baseline_size)
                log.info("Baseline learned for %s; ML scoring is now active", host_id)
            elif model.progress % 15 == 0:
                self.store.set_baseline(host_id, False, model.progress)

        ml_flag = bool(score and score.ml_flag)
        sev = severity.classify(ml_flag, bool(hits))
        if sev:
            anomaly_type, explanation, top_feature, top_z = explain_metrics(r, hits, score, model.normal_value)
            self._alert(host_id, "metrics", sev, ml_flag, bool(hits), False, anomaly_type, explanation, r,
                        score=score, top_feature=top_feature, top_z=top_z)
        self.store.commit()

    def on_auth(self, r: dict) -> None:
        host_id = r["host_id"]
        _, model = self._models_for(host_id)
        self.store.insert_auth(r)
        window = self.auth_windows[host_id]
        t = parse_ts(r["ts"])
        window.add(t, r.get("username") or "unknown", r.get("source_ip") or "unknown", bool(r.get("success")))
        if not r.get("success"):
            feats = window.features(t)
            hit = rules.check_failed_logins(feats["failed_logins"], self.thresholds)
            score = model.score(vectorize(feats, AUTH_FEATURES))
            ml_flag = bool(score and score.ml_flag and feats["failed_logins"] >= AUTH_ML_MIN_FAILED)
            sev = severity.classify(ml_flag, hit is not None)
            if sev:
                top_ip, _ = window.top_failed_ip()
                explanation = explain_auth(feats, hit, score, top_ip, window.failed_users())
                raw = dict(r, **feats)
                self._alert(host_id, "auth", sev, ml_flag, hit is not None, False, "failed_logins", explanation,
                            raw, score=score, top_feature="failed_logins",
                            top_z=score.z_scores.get("failed_logins") if score else None,
                            block_ip=top_ip if top_ip and top_ip not in ("local", "unknown") else None)
        self.store.commit()

    def tick(self, now: float) -> None:
        """Every few seconds: feed the login models a snapshot of each host's last minute
        (mostly quiet minutes, which is exactly what normal looks like)."""
        for host_id in list(self.known_hosts):
            _, model = self._models_for(host_id)
            if not model.ready:
                feats = self.auth_windows[host_id].features(now)
                if feats["failed_logins"] <= self.thresholds.get("failed_logins", 10) and \
                        model.add_baseline(vectorize(feats, AUTH_FEATURES)):
                    model.save()
                    log.info("Login baseline learned for %s", host_id)
                    if host_id == "dashboard":
                        self.store.set_baseline(host_id, True, self.baseline_size)
        self.store.commit()

    def forecast(self, now: float) -> None:
        for host_id, series in list(self.series.items()):
            for f in series.forecasts(self.thresholds, now):
                self._alert(host_id, "forecast", "LOW", False, False, True, f.metric, f.describe(),
                            {"metric": f.metric, "current": f.current, "slope_per_min": f.slope_per_min,
                             "minutes_to_threshold": f.minutes_to_threshold, "r2": f.r2},
                            top_feature=f.metric)
        self.store.commit()

    # ---------- main loop ----------
    @staticmethod
    def ensure_topics() -> None:
        """Create the topics up front so the consumer sees them immediately on a fresh start."""
        from confluent_kafka.admin import AdminClient, NewTopic

        admin = AdminClient({"bootstrap.servers": KAFKA_BOOTSTRAP})
        existing = set(admin.list_topics(timeout=15).topics)
        missing = [NewTopic(t, num_partitions=1, replication_factor=1)
                   for t in (TOPIC_METRICS, TOPIC_AUTH) if t not in existing]
        for topic, fut in admin.create_topics(missing).items() if missing else []:
            try:
                fut.result()
                log.info("Created Kafka topic %s", topic)
            except Exception as exc:  # already exists (another service was faster)
                log.info("Topic %s: %s", topic, exc)

    def run(self) -> None:
        from confluent_kafka import Consumer, KafkaError

        self.ensure_topics()
        consumer = Consumer({
            "bootstrap.servers": KAFKA_BOOTSTRAP,
            "group.id": "anomaly-detector",
            "auto.offset.reset": "latest",
            "enable.auto.commit": True,
        })
        consumer.subscribe([TOPIC_METRICS, TOPIC_AUTH])
        log.info("Consuming %s and %s from %s", TOPIC_METRICS, TOPIC_AUTH, KAFKA_BOOTSTRAP)
        last_tick = last_forecast = last_refresh = last_cleanup = time.time()
        try:
            while self.running:
                msg = consumer.poll(1.0)
                if msg is not None:
                    if msg.error():
                        if msg.error().code() != KafkaError._PARTITION_EOF:
                            log.error("Kafka error: %s", msg.error())
                    else:
                        self.handle(msg.topic(), msg.value())
                now = time.time()
                try:
                    if now - last_tick >= TICK_SECONDS:
                        self.tick(now)
                        last_tick = now
                    if now - last_forecast >= FORECAST_EVERY:
                        self.forecast(now)
                        last_forecast = now
                    if now - last_refresh >= REFRESH_EVERY:
                        self._refresh()
                        last_refresh = now
                    if now - last_cleanup >= CLEANUP_EVERY:
                        self.store.cleanup()
                        last_cleanup = now
                except Exception:
                    log.exception("ERROR in periodic task")
                    self.store.rollback()
        finally:
            try:
                consumer.close()
            finally:
                self.store.flush_all_rollups()

    def handle(self, topic: str, value: bytes) -> None:
        try:
            record = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            log.error("ERROR skipping message that is not JSON on %s", topic)
            return
        try:
            if topic == TOPIC_METRICS:
                self.on_metric(record)
            elif topic == TOPIC_AUTH:
                self.on_auth(record)
        except Exception:
            log.exception("ERROR processing record from %s: %s", topic, str(record)[:300])
            self.store.rollback()


def main() -> None:
    det = Detector()

    def stop(*_):
        det.running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    det.run()


if __name__ == "__main__":
    main()
