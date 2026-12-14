"""Notifier service: sends an SMS for every HIGH alert.

It LISTENs on the PostgreSQL channel 'new_alert'. When an alert is (or becomes) HIGH and no
SMS was sent for it yet, it claims the alert, sends one SMS to every approved admin who has
SMS switched on, and logs each attempt in notifications_log.

SMS_MODE=simulated  -> the message is only written to notifications_log (shown on the dashboard)
SMS_MODE=twilio     -> the message is really sent through the Twilio REST API
"""
from __future__ import annotations

import json
import logging
import os
import select
import signal
import time

import psycopg2
import psycopg2.extensions
import psycopg2.extras
import requests

from .messages import build_sms

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("notifier")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://anomaly:anomaly@localhost:5432/anomaly")
SMS_MODE = os.environ.get("SMS_MODE", "simulated").strip().lower()
SMS_DAILY_LIMIT = int(os.environ.get("SMS_DAILY_LIMIT", "20"))
TWILIO_SID = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
TWILIO_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
TWILIO_FROM = os.environ.get("TWILIO_FROM_NUMBER", "").strip()

running = True


def connect(autocommit: bool):
    for attempt in range(60):
        try:
            conn = psycopg2.connect(DATABASE_URL)
            if autocommit:
                conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
            return conn
        except psycopg2.OperationalError as exc:
            log.info("waiting for database (%d/60): %s", attempt + 1, exc)
            time.sleep(2)
    raise RuntimeError("Could not connect to PostgreSQL")


def send_sms(phone: str, text: str) -> tuple[bool, str | None]:
    """Returns (success, error)."""
    if SMS_MODE != "twilio":
        return True, None
    if not (TWILIO_SID and TWILIO_TOKEN and TWILIO_FROM):
        return False, "Twilio keys missing in .env"
    try:
        r = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_SID}/Messages.json",
            data={"To": phone, "From": TWILIO_FROM, "Body": text},
            auth=(TWILIO_SID, TWILIO_TOKEN),
            timeout=15,
        )
    except requests.RequestException as exc:
        return False, f"network error: {exc.__class__.__name__}"
    if r.status_code in (200, 201):
        return True, None
    try:
        detail = r.json().get("message", r.text)
    except ValueError:
        detail = r.text
    return False, f"Twilio {r.status_code}: {detail[:300]}"


def sent_today(cur) -> int:
    cur.execute("""SELECT count(*) AS n FROM notifications_log
                   WHERE channel = 'sms' AND success AND sent_at >= date_trunc('day', now())""")
    return cur.fetchone()["n"]


def handle_alert(conn, alert_id: int) -> None:
    with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        # Claim the alert atomically so it is never texted twice.
        cur.execute("""UPDATE alerts SET sms_sent = TRUE
                       WHERE id = %s AND severity = 'HIGH' AND NOT sms_sent AND status <> 'resolved'
                       RETURNING id, host_id, severity, anomaly_type, explanation""", (alert_id,))
        alert = cur.fetchone()
        if not alert:
            return
        cur.execute("""SELECT id, name, phone FROM users
                       WHERE role = 'admin' AND approved AND sms_enabled AND phone IS NOT NULL""")
        recipients = cur.fetchall()
        text = build_sms(alert)
        if not recipients:
            cur.execute("""INSERT INTO notifications_log (alert_id, channel, mode, message, success, error)
                           VALUES (%s, 'sms', %s, %s, FALSE, 'No admin has SMS alerts switched on')""",
                        (alert_id, SMS_MODE, text))
            log.warning("HIGH alert %s: no admin has SMS switched on", alert_id)
            return
        for user in recipients:
            if sent_today(cur) >= SMS_DAILY_LIMIT:
                ok, err = False, f"Daily SMS limit of {SMS_DAILY_LIMIT} reached"
            else:
                ok, err = send_sms(user["phone"], text)
            cur.execute("""INSERT INTO notifications_log (alert_id, user_id, channel, mode, phone, message, success, error)
                           VALUES (%s, %s, 'sms', %s, %s, %s, %s, %s)""",
                        (alert_id, user["id"], SMS_MODE, user["phone"], text, ok, err))
            if ok:
                log.info("SMS (%s) to %s for alert %s: %s", SMS_MODE, user["name"], alert_id, text)
            else:
                log.error("ERROR SMS to %s for alert %s failed: %s", user["name"], alert_id, err)


def catch_up(conn) -> None:
    """Handle HIGH alerts raised while the notifier was down (last 10 minutes)."""
    with conn.cursor() as cur:
        cur.execute("""SELECT id FROM alerts WHERE severity = 'HIGH' AND NOT sms_sent AND status <> 'resolved'
                       AND last_seen > now() - interval '10 minutes'""")
        ids = [r[0] for r in cur.fetchall()]
    conn.commit()
    for alert_id in ids:
        handle_alert(conn, alert_id)


def main() -> None:
    global running

    def stop(*_):
        global running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("Notifier started. SMS_MODE=%s, daily limit=%d", SMS_MODE, SMS_DAILY_LIMIT)
    if SMS_MODE == "twilio" and not (TWILIO_SID and TWILIO_TOKEN and TWILIO_FROM):
        log.error("ERROR SMS_MODE=twilio but TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / TWILIO_FROM_NUMBER are not set")

    while running:
        try:
            listen = connect(autocommit=True)
            work = connect(autocommit=False)
            with listen.cursor() as cur:
                cur.execute("LISTEN new_alert;")
            catch_up(work)
            log.info("Listening for HIGH alerts")
            while running:
                if select.select([listen], [], [], 2.0) == ([], [], []):
                    continue
                listen.poll()
                while listen.notifies:
                    note = listen.notifies.pop(0)
                    try:
                        payload = json.loads(note.payload)
                    except json.JSONDecodeError:
                        continue
                    if payload.get("severity") == "HIGH":
                        handle_alert(work, int(payload["id"]))
        except Exception:
            log.exception("ERROR notifier loop failed; reconnecting in 3 s")
            time.sleep(3)


if __name__ == "__main__":
    main()
