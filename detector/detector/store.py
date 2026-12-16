"""All database writes of the detector."""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone


from .grouping import decide
from .rollup import minute_bucket, rollup_metrics

log = logging.getLogger("detector.store")


class Store:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self.conn = None
        self.pending_rollups: dict[tuple[str, datetime], list[dict]] = {}
        self.flushed_rollups: set[tuple[str, datetime]] = set()
        self.connect()
        self.rebuild_recent_minute_rollups()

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
        self.flush_completed_rollups()
        self.conn.commit()
        for key in self.flushed_rollups:
            self.pending_rollups.pop(key, None)
        self.flushed_rollups.clear()

    def rollback(self) -> None:
        try:
            self.conn.rollback()
            self.flushed_rollups.clear()
        except Exception:
            self.connect()

    def rebuild_recent_minute_rollups(self) -> None:
        with self.cursor() as cur:
            cur.execute(
                """INSERT INTO metrics_minute
                   (host_id, minute, cpu_avg, cpu_max, cpu_count, mem_avg, mem_max, mem_count,
                    disk_avg, disk_max, disk_count, net_in_avg, net_in_max, net_in_count,
                    net_out_avg, net_out_max, net_out_count, resp_ms_avg, resp_ms_max,
                    error_count_max, sample_count, resp_ms_count)
                   SELECT host_id, date_trunc('minute', ts), avg(cpu), max(cpu), count(cpu),
                          avg(mem), max(mem), count(mem), avg(disk), max(disk), count(disk),
                          avg(net_in), max(net_in), count(net_in), avg(net_out), max(net_out),
                          count(net_out), avg(resp_ms), max(resp_ms), max(error_count),
                          count(*), count(resp_ms)
                   FROM metrics
                   WHERE ts >= date_trunc('minute', now() - interval '23 hours')
                   GROUP BY host_id, date_trunc('minute', ts)
                   ON CONFLICT (host_id, minute) DO UPDATE SET
                     cpu_avg = EXCLUDED.cpu_avg, cpu_max = EXCLUDED.cpu_max,
                     cpu_count = EXCLUDED.cpu_count,
                     mem_avg = EXCLUDED.mem_avg, mem_max = EXCLUDED.mem_max, mem_count = EXCLUDED.mem_count,
                     disk_avg = EXCLUDED.disk_avg, disk_max = EXCLUDED.disk_max, disk_count = EXCLUDED.disk_count,
                     net_in_avg = EXCLUDED.net_in_avg, net_in_max = EXCLUDED.net_in_max,
                     net_in_count = EXCLUDED.net_in_count,
                     net_out_avg = EXCLUDED.net_out_avg, net_out_max = EXCLUDED.net_out_max,
                     net_out_count = EXCLUDED.net_out_count,
                     resp_ms_avg = EXCLUDED.resp_ms_avg, resp_ms_max = EXCLUDED.resp_ms_max,
                     error_count_max = EXCLUDED.error_count_max, sample_count = EXCLUDED.sample_count,
                     resp_ms_count = EXCLUDED.resp_ms_count"""
            )
        self.conn.commit()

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
        bucket = minute_bucket(r["ts"])
        key = (r["host_id"], bucket)
        for pending_key in list(self.pending_rollups):
            if pending_key[1] < bucket:
                self._write_minute_rollup(pending_key)
        self.pending_rollups.setdefault(key, []).append(r)

    def _write_minute_rollup(self, key: tuple[str, datetime]) -> None:
        if key in self.flushed_rollups:
            return
        records = self.pending_rollups.get(key)
        if not records:
            return
        values = rollup_metrics(records)
        with self.cursor() as cur:
            cur.execute(
                """INSERT INTO metrics_minute
                   (host_id, minute, cpu_avg, cpu_max, cpu_count, mem_avg, mem_max, mem_count,
                    disk_avg, disk_max, disk_count, net_in_avg, net_in_max, net_in_count,
                    net_out_avg, net_out_max, net_out_count, resp_ms_avg, resp_ms_max,
                    error_count_max, sample_count, resp_ms_count)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                           %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (host_id, minute) DO UPDATE SET
                     cpu_avg = CASE WHEN metrics_minute.cpu_count + EXCLUDED.cpu_count = 0 THEN NULL
                       ELSE (COALESCE(metrics_minute.cpu_avg, 0) * metrics_minute.cpu_count
                             + COALESCE(EXCLUDED.cpu_avg, 0) * EXCLUDED.cpu_count)
                            / (metrics_minute.cpu_count + EXCLUDED.cpu_count) END,
                     cpu_max = GREATEST(metrics_minute.cpu_max, EXCLUDED.cpu_max),
                     cpu_count = metrics_minute.cpu_count + EXCLUDED.cpu_count,
                     mem_avg = CASE WHEN metrics_minute.mem_count + EXCLUDED.mem_count = 0 THEN NULL
                       ELSE (COALESCE(metrics_minute.mem_avg, 0) * metrics_minute.mem_count
                             + COALESCE(EXCLUDED.mem_avg, 0) * EXCLUDED.mem_count)
                            / (metrics_minute.mem_count + EXCLUDED.mem_count) END,
                     mem_max = GREATEST(metrics_minute.mem_max, EXCLUDED.mem_max),
                     mem_count = metrics_minute.mem_count + EXCLUDED.mem_count,
                     disk_avg = CASE WHEN metrics_minute.disk_count + EXCLUDED.disk_count = 0 THEN NULL
                       ELSE (COALESCE(metrics_minute.disk_avg, 0) * metrics_minute.disk_count
                             + COALESCE(EXCLUDED.disk_avg, 0) * EXCLUDED.disk_count)
                            / (metrics_minute.disk_count + EXCLUDED.disk_count) END,
                     disk_max = GREATEST(metrics_minute.disk_max, EXCLUDED.disk_max),
                     disk_count = metrics_minute.disk_count + EXCLUDED.disk_count,
                     net_in_avg = CASE WHEN metrics_minute.net_in_count + EXCLUDED.net_in_count = 0 THEN NULL
                       ELSE (COALESCE(metrics_minute.net_in_avg, 0) * metrics_minute.net_in_count
                             + COALESCE(EXCLUDED.net_in_avg, 0) * EXCLUDED.net_in_count)
                            / (metrics_minute.net_in_count + EXCLUDED.net_in_count) END,
                     net_in_max = GREATEST(metrics_minute.net_in_max, EXCLUDED.net_in_max),
                     net_in_count = metrics_minute.net_in_count + EXCLUDED.net_in_count,
                     net_out_avg = CASE WHEN metrics_minute.net_out_count + EXCLUDED.net_out_count = 0 THEN NULL
                       ELSE (COALESCE(metrics_minute.net_out_avg, 0) * metrics_minute.net_out_count
                             + COALESCE(EXCLUDED.net_out_avg, 0) * EXCLUDED.net_out_count)
                            / (metrics_minute.net_out_count + EXCLUDED.net_out_count) END,
                     net_out_max = GREATEST(metrics_minute.net_out_max, EXCLUDED.net_out_max),
                     net_out_count = metrics_minute.net_out_count + EXCLUDED.net_out_count,
                     resp_ms_avg = CASE
                       WHEN metrics_minute.resp_ms_count + EXCLUDED.resp_ms_count = 0 THEN NULL
                       ELSE (COALESCE(metrics_minute.resp_ms_avg, 0) * metrics_minute.resp_ms_count
                             + COALESCE(EXCLUDED.resp_ms_avg, 0) * EXCLUDED.resp_ms_count)
                            / (metrics_minute.resp_ms_count + EXCLUDED.resp_ms_count)
                     END,
                     resp_ms_max = GREATEST(metrics_minute.resp_ms_max, EXCLUDED.resp_ms_max),
                     error_count_max = GREATEST(metrics_minute.error_count_max, EXCLUDED.error_count_max),
                     sample_count = metrics_minute.sample_count + EXCLUDED.sample_count,
                     resp_ms_count = metrics_minute.resp_ms_count + EXCLUDED.resp_ms_count""",
                (key[0], key[1], values["cpu_avg"], values["cpu_max"], values["cpu_count"],
                 values["mem_avg"], values["mem_max"], values["mem_count"],
                 values["disk_avg"], values["disk_max"], values["disk_count"],
                 values["net_in_avg"], values["net_in_max"], values["net_in_count"],
                 values["net_out_avg"], values["net_out_max"], values["net_out_count"],
                 values["resp_ms_avg"], values["resp_ms_max"], values["error_count_max"],
                 values["sample_count"], values["resp_ms_count"]),
            )
        self.flushed_rollups.add(key)

    def flush_completed_rollups(self, now: datetime | None = None) -> None:
        cutoff = minute_bucket(now or datetime.now(timezone.utc))
        for key in list(self.pending_rollups):
            if key[1] < cutoff:
                self._write_minute_rollup(key)

    def flush_all_rollups(self) -> None:
        for key in list(self.pending_rollups):
            self._write_minute_rollup(key)
        self.commit()

    def insert_auth(self, r: dict) -> None:
        with self.cursor() as cur:
            cur.execute(
                """INSERT INTO auth_events (event_id, host_id, ts, username, source_ip, success, source)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (event_id) WHERE event_id IS NOT NULL DO NOTHING""",
                (r.get("event_id"), r["host_id"], r["ts"], r.get("username"), r.get("source_ip"),
                 bool(r.get("success")), r.get("source")))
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
            cur.execute("DELETE FROM metrics WHERE ts < now() - interval '24 hours'")
            cur.execute("DELETE FROM auth_events WHERE ts < now() - interval '30 days'")
            cur.execute("DELETE FROM metrics_minute WHERE minute < now() - interval '90 days'")
            cur.execute(
                """DELETE FROM logs
                   WHERE (upper(coalesce(level, '')) IN ('INFO', 'DEBUG')
                          AND ts < now() - interval '24 hours')
                      OR (upper(coalesce(level, '')) NOT IN ('INFO', 'DEBUG')
                          AND ts < now() - interval '30 days')"""
            )
        self.commit()
