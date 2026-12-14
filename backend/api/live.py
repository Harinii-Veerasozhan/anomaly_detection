"""Live alert push.

A background thread LISTENs on the PostgreSQL channel 'new_alert' (filled by a trigger on
the alerts table) and forwards each alert to every logged-in dashboard over WebSocket.
"""
from __future__ import annotations

import asyncio
import json
import logging
import select
import threading
import time

import psycopg2
import psycopg2.extensions
from fastapi import WebSocket

from . import config, db

log = logging.getLogger("backend.live")

ALERT_SQL = """
SELECT a.id, a.host_id, h.hostname, a.anomaly_type, a.severity, a.predicted, a.explanation,
       a.status, a.first_seen, a.last_seen, a.repeat_count
FROM alerts a LEFT JOIN hosts h ON h.host_id = a.host_id
WHERE a.id = %s
"""


class ConnectionManager:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self.lock:
            self.clients.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self.lock:
            self.clients.discard(ws)

    async def broadcast(self, message: dict) -> None:
        text = json.dumps(message, default=str)
        async with self.lock:
            clients = list(self.clients)
        dead = []
        for ws in clients:
            try:
                await ws.send_text(text)
            except Exception:  # client went away
                dead.append(ws)
        for ws in dead:
            await self.disconnect(ws)


manager = ConnectionManager()
_loop: asyncio.AbstractEventLoop | None = None


def publish(message: dict) -> None:
    """Send a message to every open dashboard. Safe to call from any thread."""
    if _loop is not None and manager.clients:
        asyncio.run_coroutine_threadsafe(manager.broadcast(message), _loop)


def _listen_forever(loop: asyncio.AbstractEventLoop, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            conn = psycopg2.connect(config.DATABASE_URL)
            conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
            with conn.cursor() as cur:
                cur.execute("LISTEN new_alert;")
            log.info("Listening for new alerts")
            while not stop.is_set():
                if select.select([conn], [], [], 2.0) == ([], [], []):
                    continue
                conn.poll()
                while conn.notifies:
                    note = conn.notifies.pop(0)
                    try:
                        payload = json.loads(note.payload)
                        alert = db.query_one(ALERT_SQL, (payload["id"],))
                    except Exception as exc:
                        log.error("Bad alert notification: %s", exc)
                        continue
                    if alert:
                        message = {
                            "type": "alert",
                            "op": payload.get("op"),
                            "old_severity": payload.get("old_severity"),
                            "alert": alert,
                        }
                        asyncio.run_coroutine_threadsafe(manager.broadcast(message), loop)
        except Exception as exc:
            log.error("Alert listener error, reconnecting in 3 s: %s", exc)
            time.sleep(3)


def start_listener(loop: asyncio.AbstractEventLoop) -> threading.Event:
    global _loop
    _loop = loop
    stop = threading.Event()
    threading.Thread(target=_listen_forever, args=(loop, stop), daemon=True, name="alert-listener").start()
    return stop
