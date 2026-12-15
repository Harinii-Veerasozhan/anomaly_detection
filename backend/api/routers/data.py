"""Read endpoints for the dashboard plus alert actions and settings."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .. import config, db
from ..security import client_ip, get_current_user, require_admin

router = APIRouter(prefix="/api", tags=["data"])

ALERT_COLS = """a.id, a.host_id, h.hostname, a.anomaly_type, a.severity, a.predicted, a.explanation, a.status,
a.first_seen, a.last_seen, a.repeat_count, a.sms_sent, a.remediated, a.ack_at, a.resolved_at,
ua.name AS ack_by_name, ur.name AS resolved_by_name"""
ALERT_FROM = """alerts a LEFT JOIN hosts h ON h.host_id = a.host_id
LEFT JOIN users ua ON ua.id = a.ack_by LEFT JOIN users ur ON ur.id = a.resolved_by"""


@router.get("/overview")
def overview(user: dict = Depends(get_current_user)):
    hosts = db.query_one(
        """SELECT count(*) FILTER (WHERE host_id <> 'dashboard') AS total,
                  count(*) FILTER (WHERE host_id <> 'dashboard'
                                   AND last_seen > now() - make_interval(secs => %s)) AS online,
                  count(*) FILTER (WHERE host_id <> 'dashboard' AND NOT baseline_ready) AS learning
           FROM hosts""", (config.OFFLINE_AFTER_SECONDS,))
    open_alerts = db.query(
        "SELECT severity, count(*) AS n FROM alerts WHERE status <> 'resolved' GROUP BY severity")
    today = db.query_one("SELECT count(*) AS n FROM anomalies WHERE ts >= date_trunc('day', now())")
    by_hour = db.query(
        """SELECT date_trunc('hour', ts) AS hour,
                  count(*) FILTER (WHERE severity = 'HIGH') AS high,
                  count(*) FILTER (WHERE severity = 'MEDIUM') AS medium,
                  count(*) FILTER (WHERE severity = 'LOW') AS low
           FROM anomalies WHERE ts > now() - interval '24 hours'
           GROUP BY 1 ORDER BY 1""")
    by_type = db.query(
        """SELECT anomaly_type, count(*) AS n FROM anomalies WHERE ts > now() - interval '24 hours'
           GROUP BY 1 ORDER BY 2 DESC LIMIT 8""")
    logins = db.query_one(
        """SELECT count(*) FILTER (WHERE NOT success) AS failed, count(*) FILTER (WHERE success) AS ok
           FROM auth_events WHERE ts > now() - interval '24 hours'""")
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
    sql = f"SELECT {ALERT_COLS} FROM {ALERT_FROM} WHERE {' AND '.join(where) or 'TRUE'} " \
          "ORDER BY (a.status = 'open') DESC, a.last_seen DESC LIMIT %s"
    return db.query(sql, params)


@router.post("/alerts/{alert_id}/ack")
def ack_alert(alert_id: int, request: Request, admin: dict = Depends(require_admin)):
    n = db.execute("UPDATE alerts SET status = 'acknowledged', ack_by = %s, ack_at = now() "
                   "WHERE id = %s AND status = 'open'", (admin["id"], alert_id))
    if not n:
        raise HTTPException(409, "Alert is not open")
    db.audit(admin["id"], "ack_alert", str(alert_id), client_ip(request))
    return {"ok": True}


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: int, request: Request, admin: dict = Depends(require_admin)):
    n = db.execute("UPDATE alerts SET status = 'resolved', resolved_by = %s, resolved_at = now(), "
                   "ack_by = COALESCE(ack_by, %s), ack_at = COALESCE(ack_at, now()) "
                   "WHERE id = %s AND status <> 'resolved'", (admin["id"], admin["id"], alert_id))
    if not n:
        raise HTTPException(409, "Alert is already resolved")
    db.audit(admin["id"], "resolve_alert", str(alert_id), client_ip(request))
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
def notifications(admin: dict = Depends(require_admin)):
    return db.query("""SELECT n.*, u.name AS user_name FROM notifications_log n
                       LEFT JOIN users u ON u.id = n.user_id ORDER BY sent_at DESC LIMIT 200""")


@router.get("/audit")
def audit_log(admin: dict = Depends(require_admin)):
    return db.query("""SELECT l.*, u.name AS user_name FROM audit_log l
                       LEFT JOIN users u ON u.id = l.user_id ORDER BY ts DESC LIMIT 300""")


class SettingsIn(BaseModel):
    values: dict[str, float]


@router.get("/settings")
def get_settings(user: dict = Depends(get_current_user)):
    return db.query("SELECT name, value, description FROM settings ORDER BY name")


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request, admin: dict = Depends(require_admin)):
    known = {r["name"] for r in db.query("SELECT name FROM settings")}
    for name, value in body.values.items():
        if name not in known:
            raise HTTPException(400, f"Unknown setting {name}")
        if value <= 0:
            raise HTTPException(400, f"{name} must be greater than 0")
    for name, value in body.values.items():
        db.execute("UPDATE settings SET value = %s WHERE name = %s", (value, name))
    db.audit(admin["id"], "update_settings", str(body.values), client_ip(request))
    return get_settings(admin)
