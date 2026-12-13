#!/usr/bin/env python3
"""Interactively create the first approved administrator account."""

import getpass
import os
from pathlib import Path

import bcrypt
import psycopg2
from psycopg2 import errors


def load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def connect_database():
    config = load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    url = os.getenv("DATABASE_URL")
    if url:
        return psycopg2.connect(
            url.replace("postgresql+psycopg2://", "postgresql://", 1)
        )
    return psycopg2.connect(
        dbname=os.getenv("POSTGRES_DB", config.get("POSTGRES_DB", "anomaly_detection")),
        user=os.getenv("POSTGRES_USER", config.get("POSTGRES_USER", "anomaly")),
        password=os.getenv(
            "POSTGRES_PASSWORD", config.get("POSTGRES_PASSWORD", "anomaly")
        ),
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
    )


def main() -> None:
    name = input("Name: ").strip()
    email = input("Email: ").strip()
    phone = input("Phone: ").strip()
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")

    if not all((name, email, phone, password)):
        raise ValueError("Name, email, phone, and password are required.")
    if password != confirmation:
        raise ValueError("Passwords do not match.")

    password_hash = bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt()
    ).decode("ascii")
    with connect_database() as connection:
        with connection.cursor() as cursor:
            try:
                cursor.execute(
                    """
                    INSERT INTO users (name, email, phone, password_hash, role, approved)
                    VALUES (%s, %s, %s, %s, 'Admin', TRUE)
                    RETURNING id
                    """,
                    (name, email, phone, password_hash),
                )
            except errors.UniqueViolation as exc:
                raise ValueError(f"An account with email {email!r} already exists.") from exc
            user_id = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO notification_prefs (user_id) VALUES (%s)",
                (user_id,),
            )
    print(f"Approved Admin account created for {email}.")


if __name__ == "__main__":
    main()
