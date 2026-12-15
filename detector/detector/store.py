"""All database writes of the detector."""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone


from .grouping import decide

log = logging.getLogger("detector.store")


class Store:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self.conn = None
        self.connect()

    def connect(self, retries: int = 60) -> None:
        import psycopg2

        for attempt in range(retries):
            try:
                self.conn = psycopg2.connect(self.dsn)
                self.conn.autocommit = False
                return
            except psycopg2.OperationalError as exc:
                log.info("waiting for database (%d/%d): %s", attempt + 1, retries, exc)
                time.sleep(2)
        raise RuntimeError("Could not connect to PostgreSQL")

    def cursor(self):
        import psycopg2.extras

        if self.conn is None or self.conn.closed:
            self.connect()
        return self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    def commit(self) -> None:
        self.conn.commit()

    def rollback(self) -> None:
        try:
            self.conn.rollback()
        except Exception:
            self.connect()

    # ---------- reads ----------
    def thresholds(self) -> dict:
        with self.cursor() as cur:
            cur.execute("SELECT name, value FROM settings")
            rows = {r["name"]: float(r["value"]) for r in cur.fetchall()}
        self.commit()
        return rows

    def hosts(self) -> list[dict]:
        with self.cursor() as cur:
            cur.execute("SELECT host_id, baseline_ready, retrain_requested FROM hosts")
            rows = cur.fetchall()
        self.commit()
        return rows

    # ---------- raw data ----------
    def insert_metric(self, r: dict) -> None:
        with self.cursor() as cur:
            cur.execute(
                """INSERT INTO metrics (host_id, ts, cpu, mem, disk, net_in, net_out, resp_ms, error_count,
                                        process_count, top_process, disk_read_kbps, disk_write_kbps, temp_c,
                                        battery_percent)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (r["host_id"], r["ts"], r.get("cpu"), r.get("mem"), r.get("disk"), r.get("net_in"),
                 r.get("net_out"), r.get("resp_ms"), r.get("error_count"), r.get("process_count"),
                 r.get("top_process"), r.get("disk_read_kbps"), r.get("disk_write_kbps"), r.get("temp_c"),
                 r.get("battery_percent")))
            cur.execute("UPDATE hosts SET last_seen = GREATEST(COALESCE(last_seen, %s), %s) WHERE host_id = %s",
                        (r["ts"], r["ts"], r["host_id"]))

    def insert_auth(self, r: dict) -> None:
        with self.cursor() as cur:
            cur.execute(
                """INSERT INTO auth_events (host_id, ts, username, source_ip, success, source)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (r["host_id"], r["ts"], r.get("username"), r.get("source_ip"), bool(r.get("success")),
                 r.get("source")))
            if r["host_id"] == "dashboard":
                cur.execute("UPDATE hosts SET last_seen = %s WHERE host_id = 'dashboard'", (r["ts"],))

    def set_baseline(self, host_id: str, ready: bool, samples: int) -> None:
        with self.cursor() as cur:
            cur.execute("UPDATE hosts SET baseline_ready = %s, baseline_samples = %s WHERE host_id = %s",
                        (ready, samples, host_id))

    def clear_retrain(self, host_id: str) -> None:
        with self.cursor() as cur:
            cur.execute("UPDATE hosts SET retrain_requested = FALSE, baseline_ready = FALSE, baseline_samples = 0 "
                        "WHERE host_id = %s", (host_id,))

    # ---------- detections ----------
    def record_anomaly(self, *, host_id: str, log_type: str, severity: str, ml_flag: bool, rule_flag: bool,
                       predicted: bool, anomaly_type: str, top_feature: str | None, z_score: float | None,
                       ml_score: float | None, explanation: str, raw: dict, group_minutes: float) -> dict:
        """Saves the anomaly and creates or updates its alert. Returns alert info."""
        now = datetime.now(timezone.utc)
        with self.cursor() as cur:
            cur.execute(
                """INSERT INTO anomalies (host_id, ts, log_type, severity, ml_flag, rule_flag, predicted,
                                          anomaly_type, top_feature, z_score, ml_score, explanation, raw)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (host_id, now, log_type, severity, ml_flag, rule_flag, predicted, anomaly_type, top_feature,
                 z_score, ml_score, explanation, json.dumps(raw, default=str)))
            anomaly_id = cur.fetchone()["id"]
            cur.execute(
                """SELECT id, severity, predicted, status, last_seen, remediated FROM alerts
                   WHERE host_id = %s AND anomaly_type = %s AND status <> 'resolved'
                   ORDER BY last_seen DESC LIMIT 1 FOR UPDATE""",
                (host_id, anomaly_type))
            existing = cur.fetchone()
            d = decide(existing, severity, predicted, now, group_minutes)
            if d.action == "create":
                cur.execute(
                    """INSERT INTO alerts (anomaly_id, host_id, anomaly_type, severity, predicted, explanation,
                                           first_seen, last_seen)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                    (anomaly_id, host_id, anomaly_type, d.severity, d.predicted, explanation, now, now))
                alert_id, remediated = cur.fetchone()["id"], False
            else:
                cur.execute(
                    """UPDATE alerts SET anomaly_id = %s, severity = %s, predicted = %s, explanation = %s,
                              last_seen = %s, repeat_count = repeat_count + 1
                       WHERE id = %s""",
                    (anomaly_id, d.severity, d.predicted, explanation, now, existing["id"]))
                alert_id, remediated = existing["id"], existing["remediated"]
        return {"alert_id": alert_id, "severity": d.severity, "created": d.action == "create",
                "upgraded": d.upgraded, "remediated": remediated}

    def remediate(self, alert_id: int, host_id: str, action: str, target: str | None) -> None:
        with self.cursor() as cur:
            cur.execute("INSERT INTO remediation_actions (alert_id, host_id, action, target) VALUES (%s, %s, %s, %s)",
                        (alert_id, host_id, action, target))
            cur.execute("UPDATE alerts SET remediated = TRUE WHERE id = %s", (alert_id,))

    def block(self, alert_id: int, host_id: str, entity_type: str, value: str) -> None:
        with self.cursor() as cur:
            cur.execute("INSERT INTO blocked_entities (alert_id, host_id, entity_type, value) VALUES (%s, %s, %s, %s)",
                        (alert_id, host_id, entity_type, value))
            cur.execute("INSERT INTO remediation_actions (alert_id, host_id, action, target) VALUES (%s, %s, %s, %s)",
                        (alert_id, host_id, f"Block {entity_type} (simulated)", value))
            cur.execute("UPDATE alerts SET remediated = TRUE WHERE id = %s", (alert_id,))

    def cleanup(self) -> None:
        with self.cursor() as cur:
            cur.execute("DELETE FROM metrics WHERE ts < now() - interval '7 days'")
            cur.execute("DELETE FROM auth_events WHERE ts < now() - interval '30 days'")
            cur.execute("DELETE FROM logs WHERE ts < now() - interval '2 days'")
        self.commit()
