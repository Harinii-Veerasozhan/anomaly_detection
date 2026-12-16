"""Monitored machines and the agent ingest endpoint."""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timezone
from typing import Literal

import psycopg2.extras
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from .. import config, db, kafka_producer, live
from ..security import client_ip, get_current_user, hash_api_key, new_api_key
from ..storage_helpers import DEDUPLICATED_LOG_LEVELS, should_deduplicate_log

router = APIRouter(prefix="/api", tags=["hosts"])
log = logging.getLogger("backend.hosts")


def _store_log_line(host_id: str, ts: str, source: str, level: str, message: str) -> None:
    with db.get_conn() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        if level.upper() in DEDUPLICATED_LOG_LEVELS:
            dedupe_key = json.dumps([host_id, source, message], ensure_ascii=False)
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (dedupe_key,))
            cur.execute(
                """SELECT id, ts, source, level, message FROM logs
                   WHERE host_id = %s AND source IS NOT DISTINCT FROM %s AND message = %s
                     AND upper(level) IN ('INFO', 'DEBUG')
                     AND ts >= %s::timestamptz - interval '60 seconds'
                     AND ts <= %s::timestamptz
                   ORDER BY ts DESC, id DESC LIMIT 1 FOR UPDATE""",
                (host_id, source, message, ts, ts),
            )
            previous = cur.fetchone()
            if previous and should_deduplicate_log(
                level, previous["ts"], ts,
                same_source=previous["source"] == source,
                same_message=previous["message"] == message,
            ):
                cur.execute(
                    "UPDATE logs SET ts = %s, repeat_count = repeat_count + 1 WHERE id = %s",
                    (ts, previous["id"]),
                )
                return
        cur.execute(
            """INSERT INTO logs (host_id, ts, source, level, message, repeat_count)
               VALUES (%s, %s, %s, %s, %s, 1)""",
            (host_id, ts, source, level, message),
        )


HOSTS_SQL = """
SELECT h.host_id, h.hostname, h.os, h.baseline_ready, h.baseline_samples, h.created_at, h.last_seen,
       h.cpu_count, h.mem_total_gb, h.boot_time,
       (h.api_key_hash IS NOT NULL) AS has_agent,
       (h.last_seen IS NOT NULL AND h.last_seen > now() - make_interval(secs => %s)) AS online,
       m.cpu, m.mem, m.disk, m.resp_ms, m.error_count, m.top_process, m.ts AS metric_ts,
       (SELECT count(*) FROM alerts a WHERE a.host_id = h.host_id AND a.status <> 'resolved') AS open_alerts
FROM hosts h
LEFT JOIN LATERAL (
    SELECT cpu, mem, disk, resp_ms, error_count, top_process, ts FROM metrics
    WHERE metrics.host_id = h.host_id ORDER BY ts DESC LIMIT 1
) m ON TRUE
ORDER BY h.host_id
"""


class HostIn(BaseModel):
    host_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{2,39}$", description="lowercase letters, digits, - and _")


class ProcInfo(BaseModel):
    name: str = Field(max_length=120)
    cpu: float = Field(ge=0)
    mem: float = Field(ge=0, le=100)


class SystemInfo(BaseModel):
    cpu_count: int | None = Field(default=None, ge=1, le=4096)
    mem_total_gb: float | None = Field(default=None, ge=0)
    boot_time: float | None = None


class MetricRecord(BaseModel):
    kind: Literal["metrics"]
    ts: str | None = None
    cpu: float = Field(ge=0, le=100)
    mem: float = Field(ge=0, le=100)
    disk: float = Field(ge=0, le=100)
    net_in: float = Field(default=0, ge=0)
    net_out: float = Field(default=0, ge=0)
    resp_ms: float | None = Field(default=None, ge=0)
    error_count: int = Field(default=0, ge=0)
    process_count: int | None = Field(default=None, ge=0)
    top_process: str | None = Field(default=None, max_length=120)
    top_processes: list[ProcInfo] | None = Field(default=None, max_length=5)
    cpu_per_core: list[float] | None = None
    disk_read_kbps: float | None = Field(default=None, ge=0)
    disk_write_kbps: float | None = Field(default=None, ge=0)
    temp_c: float | None = None
    battery_percent: float | None = Field(default=None, ge=0, le=100)


class AuthRecord(BaseModel):
    kind: Literal["auth"]
    ts: str | None = None
    username: str = Field(default="unknown", max_length=120)
    source_ip: str = Field(default="unknown", max_length=64)
    success: bool
    source: str = Field(default="agent", max_length=32)


class LogRecord(BaseModel):
    kind: Literal["log"]
    ts: str | None = None
    source: str = Field(max_length=120)
    level: Literal["CRITICAL", "ERROR", "WARNING", "DEBUG", "INFO"]
    message: str = Field(max_length=500)

    @field_validator("message")
    @classmethod
    def remove_nul_characters(cls, value: str) -> str:
        return value.replace("\x00", "")


class IngestIn(BaseModel):
    agent_version: str | None = None
    hostname: str | None = Field(default=None, max_length=120)
    os: str | None = Field(default=None, max_length=120)
    system: SystemInfo | None = None
    inventory: dict | None = None
    records: list[MetricRecord | AuthRecord | LogRecord] = Field(max_length=1000)

    @field_validator("inventory")
    @classmethod
    def inventory_size_limit(cls, value):
        if value is not None:
            try:
                encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            except (TypeError, ValueError) as exc:
                raise ValueError("inventory must contain valid JSON values") from exc
            if len(encoded) > 200 * 1024:
                raise ValueError("inventory must not exceed 200 KB")
        return value


@router.get("/hosts")
def list_hosts(user: dict = Depends(get_current_user)):
    rows = db.query(HOSTS_SQL, (config.OFFLINE_AFTER_SECONDS,))
    for r in rows:
        r["baseline_target"] = config.BASELINE_TARGET
    return rows


@router.get("/hosts/current")
def current_host(request: Request, user: dict = Depends(get_current_user)):
    """Which monitored machine is the person looking at the dashboard from?

    Matched by network address: the agent and the browser on the same laptop reach the
    server from the same IP. If nothing matches, the most recently active machine is used.
    """
    ip = client_ip(request)
    row = db.query_one(
        "SELECT host_id FROM hosts WHERE last_ip = %s AND host_id <> 'dashboard' "
        "ORDER BY last_seen DESC NULLS LAST LIMIT 1", (ip,))
    if row:
        return {"host_id": row["host_id"], "matched": True, "ip": ip}
    row = db.query_one(
        "SELECT host_id FROM hosts WHERE host_id <> 'dashboard' AND last_seen IS NOT NULL "
        "ORDER BY last_seen DESC LIMIT 1")
    return {"host_id": row["host_id"] if row else None, "matched": False, "ip": ip}


@router.get("/hosts/{host_id}/inventory")
def host_inventory(host_id: str, user: dict = Depends(get_current_user)):
    row = db.query_one(
        "SELECT host_id, inventory, inventory_at FROM hosts WHERE host_id = %s", (host_id,))
    if not row:
        raise HTTPException(404, "Host not found")
    return row


@router.post("/hosts")
def add_host(body: HostIn, request: Request, user: dict = Depends(get_current_user)):
    if db.query_one("SELECT 1 FROM hosts WHERE host_id = %s", (body.host_id,)):
        raise HTTPException(409, "A host with this ID already exists")
    key = new_api_key()
    db.execute("INSERT INTO hosts (host_id, api_key_hash) VALUES (%s, %s)", (body.host_id, hash_api_key(key)))
    db.audit(user["id"], "add_host", body.host_id, client_ip(request))
    return {"host_id": body.host_id, "api_key": key,
            "note": "Copy this key now. It is shown only once."}


@router.post("/hosts/{host_id}/rotate-key")
def rotate_key(host_id: str, request: Request, user: dict = Depends(get_current_user)):
    if host_id == "dashboard":
        raise HTTPException(400, "The dashboard host has no agent")
    key = new_api_key()
    if not db.execute("UPDATE hosts SET api_key_hash = %s WHERE host_id = %s", (hash_api_key(key), host_id)):
        raise HTTPException(404, "Host not found")
    db.audit(user["id"], "rotate_key", host_id, client_ip(request))
    return {"host_id": host_id, "api_key": key}


@router.post("/hosts/{host_id}/retrain")
def retrain(host_id: str, request: Request, user: dict = Depends(get_current_user)):
    if not db.execute("UPDATE hosts SET retrain_requested = TRUE WHERE host_id = %s", (host_id,)):
        raise HTTPException(404, "Host not found")
    db.audit(user["id"], "retrain_host", host_id, client_ip(request))
    return {"ok": True, "message": "The detector will relearn this host's normal behaviour."}


@router.delete("/hosts/{host_id}")
def delete_host(host_id: str, request: Request, user: dict = Depends(get_current_user)):
    if host_id == "dashboard":
        raise HTTPException(400, "The dashboard host cannot be deleted")
    if not db.execute("DELETE FROM hosts WHERE host_id = %s", (host_id,)):
        raise HTTPException(404, "Host not found")
    db.audit(user["id"], "delete_host", host_id, client_ip(request))
    return {"ok": True}


@router.post("/ingest")
def ingest(body: IngestIn, request: Request, x_api_key: str = Header(default="")):
    """Agents send real readings here. The backend checks the key and forwards them to Kafka."""
    if not x_api_key:
        raise HTTPException(401, "Missing X-API-Key header")
    host = db.query_one("SELECT host_id FROM hosts WHERE api_key_hash = %s", (hash_api_key(x_api_key),))
    if not host:
        raise HTTPException(401, "Unknown API key")
    host_id = host["host_id"]
    received = datetime.now(timezone.utc).isoformat()
    published = 0
    log_lines = []
    for rec in body.records:
        data = rec.model_dump()
        # The server's clock is used for all detection windows, so machines with a wrong
        # clock still line up. The agent's own time is kept for reference.
        data["agent_ts"] = data.pop("ts", None)
        data["ts"] = received
        data["host_id"] = host_id
        if rec.kind == "log":
            line = {
                "ts": received,
                "source": rec.source,
                "level": rec.level,
                "message": rec.message,
            }
            _store_log_line(host_id, received, rec.source, rec.level, rec.message)
            log_lines.append(line)
            published += 1
            continue
        for k, v in list(data.items()):
            if isinstance(v, float) and not math.isfinite(v):
                data[k] = None
        topic = config.TOPIC_METRICS if rec.kind == "metrics" else config.TOPIC_AUTH
        kafka_producer.publish(topic, host_id, data)
        # Push straight to open dashboards as well, so the graphs move in real time.
        live.publish({"type": "metric" if rec.kind == "metrics" else "auth", "host_id": host_id, "data": data})
        published += 1
    if log_lines:
        live.publish({"type": "logs", "host_id": host_id, "lines": log_lines})
    sysinfo = body.system or SystemInfo()
    db.execute(
        """UPDATE hosts SET last_seen = now(), hostname = COALESCE(%s, hostname), os = COALESCE(%s, os),
                  last_ip = %s, cpu_count = COALESCE(%s, cpu_count), mem_total_gb = COALESCE(%s, mem_total_gb),
                  boot_time = COALESCE(to_timestamp(%s), boot_time),
                  inventory = COALESCE(%s::jsonb, inventory),
                  inventory_at = CASE WHEN %s::jsonb IS NULL THEN inventory_at ELSE now() END
           WHERE host_id = %s""",
        (body.hostname, body.os, client_ip(request), sysinfo.cpu_count, sysinfo.mem_total_gb,
         sysinfo.boot_time, json.dumps(body.inventory, ensure_ascii=False) if body.inventory is not None else None,
         json.dumps(body.inventory, ensure_ascii=False) if body.inventory is not None else None, host_id))
    return {"ok": True, "host_id": host_id, "published": published}
