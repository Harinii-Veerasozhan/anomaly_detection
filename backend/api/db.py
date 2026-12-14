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


def audit(user_id: int | None, action: str, details: str = "", ip: str | None = None) -> None:
    execute("INSERT INTO audit_log (user_id, action, details, ip) VALUES (%s, %s, %s, %s)",
            (user_id, action, details, ip))


MIGRATIONS = [
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS last_ip TEXT",
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS cpu_count INTEGER",
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS mem_total_gb REAL",
    "ALTER TABLE hosts ADD COLUMN IF NOT EXISTS boot_time TIMESTAMPTZ",
]


def migrate() -> None:
    for sql in MIGRATIONS:
        execute(sql)
