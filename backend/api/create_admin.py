"""Create a bootstrap dashboard account without changing existing accounts.

Run inside the backend container:
    docker compose exec backend python -m api.create_admin
"""
from __future__ import annotations

import getpass
import re

import psycopg2

from . import config
from .security import hash_password

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def ask(prompt: str, validate=None, optional: bool = False) -> str:
    while True:
        value = input(prompt).strip()
        if not value and optional:
            return ""
        if value and (validate is None or validate(value)):
            return value
        print("  Please enter a valid value.")


def main() -> None:
    print("Create a dashboard account\n")
    name = ask("Full name: ", lambda v: len(v) >= 2)
    email = ask("Email: ", lambda v: bool(EMAIL_RE.match(v))).lower()
    phone = ask("Phone for SMS alerts, with country code (e.g. +919876543210), or Enter to skip: ",
                lambda v: bool(re.fullmatch(r"\+\d{8,15}", v)), optional=True)
    while True:
        pw = getpass.getpass("Password (min 4 characters, hidden): ")
        if len(pw) < 4:
            print("  Too short.")
            continue
        if pw != getpass.getpass("Repeat password: "):
            print("  Passwords do not match.")
            continue
        break

    conn = psycopg2.connect(config.DATABASE_URL)
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE email = %s", (email,))
            existing = cur.fetchone()
            if existing:
                print(f"\nAccount '{email}' already exists; its password was not changed.")
                return
            cur.execute(
                """INSERT INTO users (name, email, phone, password_hash, approved, sms_enabled)
                   VALUES (%s, %s, %s, %s, TRUE, %s) RETURNING id""",
                (name, email, phone or None, hash_password(pw), bool(phone)),
            )
            user_id = cur.fetchone()[0]
            cur.execute("INSERT INTO audit_log (user_id, action, details) VALUES (%s, 'create_account', %s)",
                        (user_id, email))
    finally:
        conn.close()
    print(f"\nAccount '{email}' is ready (id {user_id}). Log in on the dashboard (port 3000).")


if __name__ == "__main__":
    main()
