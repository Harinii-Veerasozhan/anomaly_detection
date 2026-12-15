"""Non-interactive setup used by run.sh.

    python -m api.bootstrap admin            -> creates the admin from ADMIN_* in .env if no admin exists
    python -m api.bootstrap host <host_id>   -> creates the host if needed and prints a fresh API key
"""
from __future__ import annotations

import os
import sys

import psycopg2

from . import config
from .security import hash_api_key, hash_password, new_api_key


def ensure_admin() -> None:
    email = os.environ.get("ADMIN_EMAIL", "admin@demo.com").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "admin12345")
    name = os.environ.get("ADMIN_NAME", "Administrator")
    phone = os.environ.get("ADMIN_PHONE", "").strip() or None
    conn = psycopg2.connect(config.DATABASE_URL)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM users WHERE role = 'admin' AND approved")
        if cur.fetchone()[0] > 0:
            print("admin: already exists")
            return
        cur.execute(
            """INSERT INTO users (name, email, phone, password_hash, role, approved, sms_enabled)
               VALUES (%s, %s, %s, %s, 'admin', TRUE, %s)
               ON CONFLICT (email) DO UPDATE SET role = 'admin', approved = TRUE,
                   password_hash = EXCLUDED.password_hash""",
            (name, email, phone, hash_password(password), bool(phone)))
        cur.execute("INSERT INTO audit_log (action, details) VALUES ('create_admin', %s)", (email,))
    conn.close()
    print(f"admin: created {email}")


def host_key(host_id: str) -> None:
    key = new_api_key()
    conn = psycopg2.connect(config.DATABASE_URL)
    with conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO hosts (host_id, api_key_hash) VALUES (%s, %s)
               ON CONFLICT (host_id) DO UPDATE SET api_key_hash = EXCLUDED.api_key_hash""",
            (host_id, hash_api_key(key)))
    conn.close()
    print(key)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "admin":
        ensure_admin()
    elif len(sys.argv) >= 3 and sys.argv[1] == "host":
        host_key(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(2)
