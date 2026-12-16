"""Small PostgreSQL helper built on psycopg2 with a thread-safe connection pool."""
from __future__ import annotations

import time
import uuid
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
from psycopg2.pool import ThreadedConnectionPool

from . import config

_pool: ThreadedConnectionPool | None = None


def init_pool(retries: int = 30) -> None:
    global _pool
    for attempt in range(retries):
        try:
            _pool = ThreadedConnectionPool(1, 20, dsn=config.DATABASE_URL)
            return
        except psycopg2.OperationalError as exc:
            print(f"[backend] waiting for database ({attempt + 1}/{retries}): {exc}".strip())
            time.sleep(2)
    raise RuntimeError("Could not connect to PostgreSQL")


def close_pool() -> None:
    if _pool:
        _pool.closeall()


@contextmanager
def get_conn():
    conn = _pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        _pool.putconn(conn)


def query(sql: str, params=None) -> list[dict]:
    with get_conn() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()] if cur.description else []


def query_one(sql: str, params=None) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params=None) -> int:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount


def executemany(sql: str, params: list[tuple]) -> int:
    if not params:
        return 0
    with get_conn() as conn, conn.cursor() as cur:
        cur.executemany(sql, params)
        return cur.rowcount


def stream(sql: str, params=None, chunk_size: int = 1000):
    """Yield query rows in bounded batches using a server-side cursor."""
    if _pool is None:
        raise RuntimeError("Database pool is not initialized")
    conn = _pool.getconn()
    cursor = None
    completed = False
    try:
        cursor = conn.cursor(
            name=f"stream_{uuid.uuid4().hex}",
            cursor_factory=psycopg2.extras.RealDictCursor,
        )
        cursor.itersize = chunk_size
        cursor.execute(sql, params)
        while rows := cursor.fetchmany(chunk_size):
            for row in rows:
                yield dict(row)
        completed = True
    finally:
        try:
            if cursor is not None and not cursor.closed:
                cursor.close()
        finally:
            try:
                if completed:
                    conn.commit()
                else:
                    conn.rollback()
            finally:
                _pool.putconn(conn)


def audit(user_id: int | None, action: str, details: str = "", ip: str | None = None) -> None:
    execute("INSERT INTO audit_log (user_id, action, details, ip) VALUES (%s, %s, %s, %s)",
            (user_id, action, details, ip))


MIGRATIONS = [
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS last_ip TEXT",
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS cpu_count INTEGER",
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS mem_total_gb REAL",
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS boot_time TIMESTAMPTZ",
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS inventory JSONB",
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS inventory_at TIMESTAMPTZ",
    "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS disk_read_kbps REAL",
    "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS disk_write_kbps REAL",
    "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS temp_c REAL",
    "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS battery_percent REAL",
    """CREATE TABLE IF NOT EXISTS logs (
        id BIGSERIAL PRIMARY KEY,
        host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
        ts TIMESTAMPTZ NOT NULL,
        source TEXT,
        level TEXT,
        message TEXT,
        repeat_count INTEGER NOT NULL DEFAULT 1
    )""",
    "ALTER TABLE logs ADD COLUMN IF NOT EXISTS repeat_count INTEGER NOT NULL DEFAULT 1",
    "CREATE INDEX IF NOT EXISTS idx_logs_host_ts ON logs (host_id, ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_logs_ts ON logs (ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_logs_level_ts ON logs (level, ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_logs_dedupe ON logs (host_id, source, ts DESC)",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen TIMESTAMPTZ",
    "CREATE INDEX IF NOT EXISTS idx_users_created_at ON users (created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_users_last_login ON users (last_login DESC)",
    "CREATE INDEX IF NOT EXISTS idx_users_last_seen ON users (last_seen DESC)",
    "ALTER TABLE auth_events ADD COLUMN IF NOT EXISTS event_id TEXT",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_auth_event_id ON auth_events (event_id) WHERE event_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_auth_success_ts ON auth_events (success, ts DESC)",
    """CREATE TABLE IF NOT EXISTS metrics_minute (
        host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
        minute TIMESTAMPTZ NOT NULL,
        cpu_avg REAL,
        cpu_max REAL,
        cpu_count INTEGER NOT NULL DEFAULT 0,
        mem_avg REAL,
        mem_max REAL,
        mem_count INTEGER NOT NULL DEFAULT 0,
        disk_avg REAL,
        disk_max REAL,
        disk_count INTEGER NOT NULL DEFAULT 0,
        net_in_avg REAL,
        net_in_max REAL,
        net_in_count INTEGER NOT NULL DEFAULT 0,
        net_out_avg REAL,
        net_out_max REAL,
        net_out_count INTEGER NOT NULL DEFAULT 0,
        resp_ms_avg REAL,
        resp_ms_max REAL,
        error_count_max INTEGER,
        sample_count INTEGER NOT NULL DEFAULT 1,
        resp_ms_count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (host_id, minute)
    )""",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS cpu_count INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS mem_count INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS disk_max REAL",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS disk_count INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS net_in_max REAL",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS net_in_count INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS net_out_max REAL",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS net_out_count INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE metrics_minute ADD COLUMN IF NOT EXISTS resp_ms_max REAL",
    """UPDATE metrics_minute SET cpu_count = sample_count
       WHERE cpu_count = 0 AND cpu_avg IS NOT NULL""",
    """UPDATE metrics_minute SET mem_count = sample_count
       WHERE mem_count = 0 AND mem_avg IS NOT NULL""",
    """UPDATE metrics_minute SET disk_count = sample_count
       WHERE disk_count = 0 AND disk_avg IS NOT NULL""",
    """UPDATE metrics_minute SET net_in_count = sample_count
       WHERE net_in_count = 0 AND net_in_avg IS NOT NULL""",
    """UPDATE metrics_minute SET net_out_count = sample_count
       WHERE net_out_count = 0 AND net_out_avg IS NOT NULL""",
    "CREATE INDEX IF NOT EXISTS idx_metrics_minute_time ON metrics_minute (minute DESC)",
    "CREATE INDEX IF NOT EXISTS idx_anomalies_severity_ts ON anomalies (severity, ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_alerts_severity_time ON alerts (severity, last_seen DESC)",
    "CREATE INDEX IF NOT EXISTS idx_alerts_last_seen ON alerts (last_seen DESC)",
    "CREATE INDEX IF NOT EXISTS idx_notifications_log_sent_at ON notifications_log (sent_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_remediation_actions_ts ON remediation_actions (ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_remediation_actions_host ON remediation_actions (host_id, ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_blocked_entities_ts ON blocked_entities (ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_blocked_entities_host ON blocked_entities (host_id, ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_audit_log_user_action ON audit_log (user_id, action)",
    "UPDATE users SET approved = TRUE WHERE approved = FALSE",
    """CREATE OR REPLACE VIEW v_users AS
       SELECT name, email, COALESCE(last_seen >= now() - interval '5 minutes', FALSE) AS online,
              last_login, last_seen, created_at
       FROM users""",
    """CREATE OR REPLACE VIEW v_logins AS
       SELECT ts AS time, username AS who, source_ip AS from_ip,
              CASE WHEN success THEN 'success' ELSE 'failed' END AS result,
              host_id AS machine, source
       FROM auth_events
       ORDER BY time DESC""",
    """CREATE OR REPLACE VIEW v_alerts AS
       SELECT a.last_seen AS time, a.host_id AS machine, a.anomaly_type AS problem, a.severity,
              a.status, a.repeat_count AS repeats, a.explanation
       FROM alerts a
       ORDER BY time DESC""",
    """CREATE OR REPLACE VIEW v_readings AS
       SELECT m.minute AS time, m.host_id AS machine, m.cpu_avg AS cpu, m.mem_avg AS mem,
              m.disk_avg AS disk, m.resp_ms_avg AS resp_ms, m.error_count_max AS error_count,
              m.net_in_avg AS net_in, m.net_out_avg AS net_out
       FROM metrics_minute m
       ORDER BY time DESC""",
    """CREATE OR REPLACE VIEW v_logs AS
       SELECT l.ts AS time, l.host_id AS machine, l.source, l.level, l.message, l.repeat_count
       FROM logs l
       ORDER BY time DESC""",
    """CREATE OR REPLACE VIEW v_machines AS
       SELECT h.host_id AS machine, h.hostname, h.os,
              COALESCE(h.last_seen >= now() - interval '30 seconds', FALSE) AS online,
              h.inventory ->> 'cpu_model' AS cpu_model,
              CASE
                  WHEN h.inventory ->> 'ram_total_gb' ~ '^[0-9]+(\\.[0-9]+)?$'
                  THEN (h.inventory ->> 'ram_total_gb')::REAL
                  ELSE NULL
              END AS ram_total_gb,
              h.last_seen
       FROM hosts h
       WHERE h.host_id <> 'dashboard'
       ORDER BY h.last_seen DESC NULLS LAST, h.host_id""",
    """CREATE OR REPLACE VIEW v_actions AS
       SELECT r.ts AS time, r.host_id AS machine, r.action, r.target
       FROM remediation_actions r
       UNION ALL
       SELECT b.ts AS time, b.host_id AS machine, 'blocked'::TEXT AS action, b.value AS target
       FROM blocked_entities b
       UNION ALL
       SELECT n.sent_at AS time, COALESCE(a.host_id, 'dashboard') AS machine,
              'SMS'::TEXT AS action, COALESCE(n.phone, n.user_id::TEXT, '-') AS target
       FROM notifications_log n
       LEFT JOIN alerts a ON a.id = n.alert_id
       ORDER BY time DESC""",
    "CREATE SCHEMA IF NOT EXISTS app",
    """CREATE OR REPLACE VIEW app.users AS
       SELECT u.name, u.email,
              COALESCE(u.last_seen >= now() - interval '5 minutes', FALSE) AS online,
              u.last_login, u.last_seen,
              (SELECT count(*) FROM audit_log a
               WHERE a.user_id = u.id AND a.action = 'login') AS logins,
              u.created_at
       FROM users u""",
    """CREATE OR REPLACE VIEW app.logins AS
       SELECT e.ts AS time, e.username AS user_email, e.source_ip AS ip,
              CASE WHEN e.success THEN 'success' ELSE 'failed' END AS result,
              e.host_id AS machine, e.source
       FROM auth_events e""",
    """CREATE OR REPLACE VIEW app.logs AS
       SELECT l.ts AS time, l.host_id AS machine, l.source, l.level, l.message,
              l.repeat_count AS repeats
       FROM logs l""",
    """CREATE OR REPLACE VIEW app.alerts AS
       SELECT a.first_seen AS time, a.host_id AS machine, a.anomaly_type AS problem,
              a.severity, a.status, a.explanation, a.resolved_at
       FROM alerts a""",
]


def migrate() -> None:
    for sql in MIGRATIONS:
        execute(sql)
