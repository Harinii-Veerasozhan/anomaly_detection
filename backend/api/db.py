"""Small PostgreSQL helper built on psycopg2 with a thread-safe connection pool."""
from __future__ import annotations

import time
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
        message TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_logs_host_ts ON logs (host_id, ts DESC)",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen TIMESTAMPTZ",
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
       SELECT m.ts AS time, m.host_id AS machine, m.cpu, m.mem, m.disk, m.resp_ms,
              m.error_count, m.net_in, m.net_out
       FROM metrics m
       ORDER BY time DESC""",
    """CREATE OR REPLACE VIEW v_logs AS
       SELECT l.ts AS time, l.host_id AS machine, l.source, l.level, l.message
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
]


def migrate() -> None:
    for sql in MIGRATIONS:
        execute(sql)
