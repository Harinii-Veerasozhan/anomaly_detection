"""Read endpoints for the dashboard plus alert actions and settings."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from .. import config, db
from ..security import client_ip, get_current_user

router = APIRouter(prefix="/api", tags=["data"])

ALERT_COLS = """a.id, a.host_id, h.hostname, a.anomaly_type, a.severity, a.predicted, a.explanation, a.status,
a.first_seen, a.last_seen, a.repeat_count, a.sms_sent, a.remediated, a.ack_at, a.resolved_at,
ua.name AS ack_by_name, ur.name AS resolved_by_name"""
ALERT_FROM = """alerts a LEFT JOIN hosts h ON h.host_id = a.host_id
LEFT JOIN users ua ON ua.id = a.ack_by LEFT JOIN users ur ON ur.id = a.resolved_by"""

DATA_VIEWS = {
    "users": {
        "view": "v_users",
        "columns": ("name", "email", "online", "last_login", "last_seen", "created_at"),
        "search": ("name", "email"),
        "order": "last_seen DESC NULLS LAST, created_at DESC",
    },
    "logins": {
        "view": "v_logins",
        "columns": ("time", "who", "from_ip", "result", "machine", "source"),
        "search": ("who", "from_ip", "result", "machine", "source"),
        "order": "time DESC",
    },
    "alerts": {
        "view": "v_alerts",
        "columns": ("time", "machine", "problem", "severity", "status", "repeats", "explanation"),
        "search": ("machine", "problem", "severity", "status", "explanation"),
        "order": "time DESC",
    },
    "readings": {
        "view": "v_readings",
        "columns": ("time", "machine", "cpu", "mem", "disk", "resp_ms", "error_count", "net_in", "net_out"),
        "search": ("machine",),
        "order": "time DESC",
    },
    "logs": {
        "view": "v_logs",
        "columns": ("time", "machine", "source", "level", "message"),
        "search": ("machine", "source", "level", "message"),
        "order": "time DESC",
    },
    "machines": {
        "view": "v_machines",
        "columns": ("machine", "hostname", "os", "online", "cpu_model", "ram_total_gb", "last_seen"),
        "search": ("machine", "hostname", "os", "cpu_model"),
        "order": "last_seen DESC NULLS LAST, machine",
    },
    "actions": {
        "view": "v_actions",
        "columns": ("time", "machine", "action", "target"),
        "search": ("machine", "action", "target"),
        "order": "time DESC",
    },
}


def _data_query(view_name: str, q: str | None, limit: int,
                host_id: str | None = None) -> tuple[list[dict], int]:
    definition = DATA_VIEWS.get(view_name)
    if definition is None:
        raise HTTPException(404, "Unknown data view")
    filters, params = [], []
    if host_id and "machine" in definition["columns"]:
        filters.append("machine = %s")
        params.append(host_id)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append("(" + " OR ".join(f"{column} ILIKE %s" for column in definition["search"]) + ")")
        params.extend([pattern] * len(definition["search"]))
    where = " AND ".join(filters) or "TRUE"
    view = definition["view"]
    total = db.query_one(f"SELECT count(*) AS total FROM {view} WHERE {where}", params)["total"]
    params.append(limit)
    columns = ", ".join(definition["columns"])
    rows = db.query(
        f"SELECT {columns} FROM {view} WHERE {where} ORDER BY {definition['order']} LIMIT %s",
        params,
    )
    return rows, total


@router.get("/data/counts")
def data_counts(host_id: str | None = Query(default=None, max_length=120),
                user: dict = Depends(get_current_user)):
    counts, params = [], []
    for name, definition in DATA_VIEWS.items():
        scope = ""
        if host_id and "machine" in definition["columns"]:
            scope = " WHERE machine = %s"
            params.append(host_id)
        counts.append(f"(SELECT count(*) FROM {definition['view']}{scope}) AS {name}")
    return db.query_one(f"SELECT {', '.join(counts)}", params)


@router.get("/data/{view_name}.csv")
def download_data(view_name: str, q: str | None = None,
                  host_id: str | None = Query(default=None, max_length=120),
                  limit: int = Query(200, ge=1, le=1000),
                  user: dict = Depends(get_current_user)):
    rows, _ = _data_query(view_name, q, limit, host_id)
    columns = DATA_VIEWS[view_name]["columns"]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{view_name}.csv"'},
    )


@router.get("/data/{view_name}")
def get_data(view_name: str, q: str | None = None,
             host_id: str | None = Query(default=None, max_length=120),
             limit: int = Query(200, ge=1, le=1000),
             user: dict = Depends(get_current_user)):
    rows, total = _data_query(view_name, q, limit, host_id)
    return {"rows": rows, "total": total}


@router.get("/overview")
def overview(host_id: str | None = Query(default=None, max_length=120),
             user: dict = Depends(get_current_user)):
    host_filter = " AND host_id = %s" if host_id else ""
    host_params = (host_id,) if host_id else ()
    hosts = db.query_one(
        f"""SELECT count(*) AS total,
                   count(*) FILTER (
                       WHERE last_seen > now() - make_interval(secs => %s)
                   ) AS online,
                   count(*) FILTER (WHERE NOT baseline_ready) AS learning
            FROM hosts WHERE host_id <> 'dashboard'{host_filter}""",
        (config.OFFLINE_AFTER_SECONDS, *host_params))
    open_alerts = db.query(
        f"SELECT severity, count(*) AS n FROM alerts "
        f"WHERE status <> 'resolved'{host_filter} GROUP BY severity", host_params)
    today = db.query_one(
        f"SELECT count(*) AS n FROM anomalies "
        f"WHERE ts >= date_trunc('day', now()){host_filter}", host_params)
    by_hour = db.query(
        f"""SELECT date_trunc('hour', ts) AS hour,
                   count(*) FILTER (WHERE severity = 'HIGH') AS high,
                   count(*) FILTER (WHERE severity = 'MEDIUM') AS medium,
                   count(*) FILTER (WHERE severity = 'LOW') AS low
            FROM anomalies WHERE ts > now() - interval '24 hours'{host_filter}
            GROUP BY 1 ORDER BY 1""", host_params)
    by_type = db.query(
        f"""SELECT anomaly_type, count(*) AS n FROM anomalies
            WHERE ts > now() - interval '24 hours'{host_filter}
            GROUP BY 1 ORDER BY 2 DESC LIMIT 8""", host_params)
    logins = db.query_one(
        f"""SELECT count(*) FILTER (WHERE NOT success) AS failed,
                   count(*) FILTER (WHERE success) AS ok
            FROM auth_events WHERE ts > now() - interval '24 hours'{host_filter}""",
        host_params)
    return {
        "hosts": hosts,
        "open_alerts": {r["severity"]: r["n"] for r in open_alerts},
        "anomalies_today": today["n"],
        "by_hour": by_hour,
        "by_type": by_type,
        "logins_24h": logins,
    }


@router.get("/metrics/{host_id}")
def metrics(host_id: str, minutes: int = Query(30, ge=1, le=1440), user: dict = Depends(get_current_user)):
    return db.query(
        """SELECT ts, cpu, mem, disk, net_in, net_out, resp_ms, error_count, process_count, top_process,
                  disk_read_kbps, disk_write_kbps, temp_c, battery_percent
           FROM metrics WHERE host_id = %s AND ts > now() - make_interval(mins => %s)
           ORDER BY ts LIMIT 5000""", (host_id, minutes))


@router.get("/anomalies")
def anomalies(severity: str | None = None, host_id: str | None = None,
              limit: int = Query(200, ge=1, le=1000), user: dict = Depends(get_current_user)):
    where, params = ["TRUE"], []
    if severity:
        where.append("severity = %s")
        params.append(severity.upper())
    if host_id:
        where.append("host_id = %s")
        params.append(host_id)
    params.append(limit)
    return db.query(
        f"""SELECT id, host_id, ts, log_type, severity, ml_flag, rule_flag, predicted, anomaly_type,
                   top_feature, z_score, ml_score, explanation
            FROM anomalies WHERE {' AND '.join(where)} ORDER BY ts DESC LIMIT %s""", params)


@router.get("/alerts")
def alerts(status: str = "active", severity: str | None = None, host_id: str | None = None,
           predicted: bool | None = None, limit: int = Query(200, ge=1, le=1000),
           offset: int = Query(0, ge=0),
           user: dict = Depends(get_current_user)):
    where, params = [], []
    if status == "active":
        where.append("a.status <> 'resolved'")
    elif status in ("open", "acknowledged", "resolved"):
        where.append("a.status = %s")
        params.append(status)
    if severity:
        where.append("a.severity = %s")
        params.append(severity.upper())
    if host_id:
        where.append("a.host_id = %s")
        params.append(host_id)
    if predicted is not None:
        where.append("a.predicted = %s")
        params.append(predicted)
    params.append(limit)
    params.append(offset)
    sql = f"SELECT {ALERT_COLS} FROM {ALERT_FROM} WHERE {' AND '.join(where) or 'TRUE'} " \
          "ORDER BY (a.status = 'open') DESC, a.last_seen DESC LIMIT %s OFFSET %s"
    return db.query(sql, params)


@router.get("/alerts/summary")
def alert_summary(user: dict = Depends(get_current_user)):
    return db.query_one(
        """SELECT count(*) FILTER (WHERE status = 'open') AS open,
                  count(*) FILTER (WHERE status = 'acknowledged') AS acknowledged,
                  count(*) FILTER (
                      WHERE status = 'resolved'
                        AND resolved_at >= date_trunc('day', now())
                  ) AS resolved_today
           FROM alerts"""
    )


@router.post("/alerts/{alert_id}/ack")
def ack_alert(alert_id: int, request: Request, user: dict = Depends(get_current_user)):
    n = db.execute("UPDATE alerts SET status = 'acknowledged', ack_by = %s, ack_at = now() "
                   "WHERE id = %s AND status = 'open'", (user["id"], alert_id))
    if not n:
        raise HTTPException(409, "Alert is not open")
    db.audit(user["id"], "ack_alert", str(alert_id), client_ip(request))
    return {"ok": True}


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: int, request: Request, user: dict = Depends(get_current_user)):
    n = db.execute("UPDATE alerts SET status = 'resolved', resolved_by = %s, resolved_at = now(), "
                   "ack_by = COALESCE(ack_by, %s), ack_at = COALESCE(ack_at, now()) "
                   "WHERE id = %s AND status <> 'resolved'", (user["id"], user["id"], alert_id))
    if not n:
        raise HTTPException(409, "Alert is already resolved")
    db.audit(user["id"], "resolve_alert", str(alert_id), client_ip(request))
    return {"ok": True}


@router.get("/auth-events")
def auth_events(minutes: int = Query(60, ge=1, le=10080), host_id: str | None = None,
                failed_only: bool = False, limit: int = Query(300, ge=1, le=2000),
                user: dict = Depends(get_current_user)):
    where, params = ["ts > now() - make_interval(mins => %s)"], [minutes]
    if host_id:
        where.append("host_id = %s")
        params.append(host_id)
    if failed_only:
        where.append("NOT success")
    params.append(limit)
    return db.query(f"SELECT id, host_id, ts, username, source_ip, success, source FROM auth_events "
                    f"WHERE {' AND '.join(where)} ORDER BY ts DESC LIMIT %s", params)


@router.get("/auth-summary")
def auth_summary(user: dict = Depends(get_current_user)):
    by_ip = db.query("""SELECT source_ip, count(*) AS failed, count(DISTINCT username) AS users,
                               max(ts) AS last_attempt
                        FROM auth_events WHERE NOT success AND ts > now() - interval '24 hours'
                        GROUP BY source_ip ORDER BY failed DESC LIMIT 15""")
    by_user = db.query("""SELECT username, count(*) AS failed, count(DISTINCT source_ip) AS ips
                          FROM auth_events WHERE NOT success AND ts > now() - interval '24 hours'
                          GROUP BY username ORDER BY failed DESC LIMIT 15""")
    per_minute = db.query("""SELECT date_trunc('minute', ts) AS minute,
                                    count(*) FILTER (WHERE NOT success) AS failed,
                                    count(*) FILTER (WHERE success) AS ok
                             FROM auth_events WHERE ts > now() - interval '60 minutes'
                             GROUP BY 1 ORDER BY 1""")
    return {"by_ip": by_ip, "by_user": by_user, "per_minute": per_minute}


@router.get("/remediation")
def remediation(user: dict = Depends(get_current_user)):
    return db.query("SELECT * FROM remediation_actions ORDER BY ts DESC LIMIT 200")


@router.get("/blocked")
def blocked(user: dict = Depends(get_current_user)):
    return db.query("SELECT * FROM blocked_entities ORDER BY ts DESC LIMIT 200")


@router.get("/notifications")
def notifications(user: dict = Depends(get_current_user)):
    return db.query("""SELECT n.*, u.name AS user_name FROM notifications_log n
                       LEFT JOIN users u ON u.id = n.user_id ORDER BY sent_at DESC LIMIT 200""")


@router.get("/audit")
def audit_log(user: dict = Depends(get_current_user)):
    return db.query("""SELECT l.*, u.name AS user_name FROM audit_log l
                       LEFT JOIN users u ON u.id = l.user_id ORDER BY ts DESC LIMIT 300""")


class SettingsIn(BaseModel):
    values: dict[str, float]


@router.get("/settings")
def get_settings(user: dict = Depends(get_current_user)):
    return db.query("SELECT name, value, description FROM settings ORDER BY name")


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request, user: dict = Depends(get_current_user)):
    known = {r["name"] for r in db.query("SELECT name FROM settings")}
    for name, value in body.values.items():
        if name not in known:
            raise HTTPException(400, f"Unknown setting {name}")
        if value <= 0:
            raise HTTPException(400, f"{name} must be greater than 0")
    for name, value in body.values.items():
        db.execute("UPDATE settings SET value = %s WHERE name = %s", (value, name))
    db.audit(user["id"], "update_settings", str(body.values), client_ip(request))
    return get_settings(user)
