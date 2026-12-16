"""Date-filtered summary, chart, table, and CSV endpoints for Reports."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from .. import db
from ..security import get_current_user

router = APIRouter(prefix="/api/reports", tags=["reports"])

TABLES = {
    "alerts": {
        "from": """alerts a
                   LEFT JOIN hosts h ON h.host_id = a.host_id
                   LEFT JOIN users u ON u.id = a.resolved_by""",
        "time": "a.last_seen",
        "select": """a.id, a.last_seen AS time, a.host_id, h.hostname, a.anomaly_type AS problem,
                     a.severity, a.status, a.explanation, u.name AS resolved_by""",
        "columns": ["id", "time", "host_id", "hostname", "problem", "severity", "status", "explanation", "resolved_by"],
        "search": ["a.host_id", "h.hostname", "a.anomaly_type", "a.severity", "a.status", "a.explanation", "u.name"],
        "order": "a.last_seen DESC, a.id DESC",
    },
    "logs": {
        "from": "logs l",
        "time": "l.ts",
        "select": "l.id, l.ts AS time, l.host_id, l.source, l.level, l.message, l.repeat_count",
        "columns": ["id", "time", "host_id", "source", "level", "message", "repeat_count"],
        "search": ["l.host_id", "l.source", "l.level", "l.message"],
        "order": "l.ts DESC, l.id DESC",
    },
    "readings": {
        "from": "metrics_minute m",
        "time": "m.minute",
        "select": """m.host_id, m.minute AS time, m.cpu_avg, m.cpu_max, m.mem_avg, m.mem_max,
                     m.disk_avg, m.disk_max, m.net_in_avg, m.net_in_max, m.net_out_avg, m.net_out_max,
                     m.resp_ms_avg, m.resp_ms_max, m.error_count_max""",
        "columns": ["host_id", "time", "cpu_avg", "cpu_max", "mem_avg", "mem_max", "disk_avg",
                    "disk_max", "net_in_avg", "net_in_max", "net_out_avg", "net_out_max",
                    "resp_ms_avg", "resp_ms_max", "error_count_max"],
        "search": ["m.host_id"],
        "order": "m.minute DESC, m.host_id",
    },
    "logins": {
        "from": "auth_events e",
        "time": "e.ts",
        "select": """e.id, e.ts AS time, e.username, e.source_ip, e.success, e.source, e.host_id""",
        "columns": ["id", "time", "username", "source_ip", "success", "source", "host_id"],
        "search": ["e.username", "e.source_ip", "e.source", "e.host_id"],
        "order": "e.ts DESC, e.id DESC",
    },
    "users": {
        "from": "users u",
        "time": "u.created_at",
        "select": """u.id, u.name, u.email,
                     COALESCE(u.last_seen >= now() - interval '5 minutes', FALSE) AS online,
                     u.last_login,
                     (SELECT count(*) FROM audit_log a
                      WHERE a.user_id = u.id AND a.action = 'login') AS login_count""",
        "columns": ["id", "name", "email", "online", "last_login", "login_count"],
        "search": ["u.name", "u.email"],
        "order": "u.last_login DESC NULLS LAST, u.created_at DESC, u.id DESC",
    },
    "actions": {
        "from": """(
            SELECT 'remediation:' || r.id::text AS id, r.ts AS time, r.host_id AS machine,
                   r.action, r.target, 'simulated'::text AS result
            FROM remediation_actions r
            UNION ALL
            SELECT 'blocked:' || b.id::text, b.ts, b.host_id,
                   'Block ' || b.entity_type, b.value, 'simulated'
            FROM blocked_entities b
            UNION ALL
            SELECT 'sms:' || n.id::text, n.sent_at, COALESCE(a.host_id, 'dashboard'),
                   'SMS', COALESCE(n.phone, n.user_id::text, '-'),
                   CASE WHEN n.success THEN 'sent' ELSE 'failed' END
            FROM notifications_log n LEFT JOIN alerts a ON a.id = n.alert_id
        ) action_rows""",
        "time": "action_rows.time",
        "select": "action_rows.id, action_rows.time, action_rows.machine, action_rows.action, action_rows.target, action_rows.result",
        "columns": ["id", "time", "machine", "action", "target", "result"],
        "search": ["action_rows.machine", "action_rows.action", "action_rows.target", "action_rows.result"],
        "order": "action_rows.time DESC, action_rows.id DESC",
    },
}


def _date_range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    if end is None:
        end = now
    elif end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    else:
        end = end.astimezone(timezone.utc)
    if start is None:
        start = end - timedelta(days=7)
    elif start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    else:
        start = start.astimezone(timezone.utc)
    if start >= end:
        raise HTTPException(422, "'from' must be earlier than 'to'")
    return start, end


def _where(spec: dict, start: datetime, end: datetime, q: str | None,
           include_info: bool) -> tuple[str, list]:
    clauses = [f"{spec['time']} >= %s", f"{spec['time']} < %s"]
    params: list = [start, end]
    if spec is TABLES["logs"] and not include_info:
        clauses.append("upper(coalesce(l.level, '')) NOT IN ('INFO', 'DEBUG')")
    if q and q.strip():
        clauses.append("(" + " OR ".join(f"{column} ILIKE %s" for column in spec["search"]) + ")")
        params.extend([f"%{q.strip()}%"] * len(spec["search"]))
    return " AND ".join(clauses), params


@router.get("/summary")
def report_summary(
    from_: datetime | None = Query(default=None, alias="from"),
    to_: datetime | None = Query(default=None, alias="to"),
    user: dict = Depends(get_current_user),
):
    start, end = _date_range(from_, to_)
    anomalies = db.query_one(
        """SELECT count(*) AS total,
                  count(*) FILTER (WHERE severity = 'HIGH') AS high,
                  count(*) FILTER (WHERE severity = 'MEDIUM') AS medium,
                  count(*) FILTER (WHERE severity = 'LOW') AS low
           FROM anomalies WHERE ts >= %s AND ts < %s""", (start, end))
    alerts = db.query_one(
        """SELECT count(*) AS total,
                  count(*) FILTER (WHERE status = 'resolved') AS resolved,
                  count(*) FILTER (WHERE status <> 'resolved') AS open
           FROM alerts WHERE first_seen >= %s AND first_seen < %s""", (start, end))
    resources = db.query_one(
        """SELECT avg(cpu_avg) AS cpu_avg, max(cpu_max) AS cpu_peak,
                  avg(mem_avg) AS mem_avg, max(mem_max) AS mem_peak
           FROM metrics_minute WHERE minute >= %s AND minute < %s""", (start, end))
    logs = db.query_one(
        """SELECT coalesce(sum(repeat_count) FILTER (WHERE upper(level) IN ('ERROR', 'CRITICAL')), 0) AS errors,
                  coalesce(sum(repeat_count) FILTER (WHERE upper(level) = 'WARNING'), 0) AS warnings,
                  coalesce(sum(repeat_count) FILTER (WHERE upper(level) IN ('INFO', 'DEBUG')), 0) AS info
           FROM logs WHERE ts >= %s AND ts < %s""", (start, end))
    logins = db.query_one(
        """SELECT count(*) FILTER (WHERE success) AS success,
                  count(*) FILTER (WHERE NOT success) AS failed
           FROM auth_events WHERE ts >= %s AND ts < %s""", (start, end))
    users = db.query_one(
        """SELECT count(*) AS total,
                  count(*) FILTER (WHERE last_seen >= now() - interval '5 minutes') AS online
           FROM users""")
    return {
        "anomalies": anomalies,
        "alerts": alerts,
        "resources": resources,
        "logs": logs,
        "logins": logins,
        "users": users,
    }


@router.get("/charts")
def report_charts(
    from_: datetime | None = Query(default=None, alias="from"),
    to_: datetime | None = Query(default=None, alias="to"),
    user: dict = Depends(get_current_user),
):
    start, end = _date_range(from_, to_)
    activity = db.query(
        """SELECT days.time, coalesce(a.alerts, 0) AS alerts,
                  coalesce(n.anomalies, 0) AS anomalies
           FROM (
               SELECT date_trunc('day', first_seen) AS time
               FROM alerts WHERE first_seen >= %s AND first_seen < %s
               UNION
               SELECT date_trunc('day', ts) AS time
               FROM anomalies WHERE ts >= %s AND ts < %s
           ) days
           LEFT JOIN (
               SELECT date_trunc('day', first_seen) AS time, count(*) AS alerts
               FROM alerts WHERE first_seen >= %s AND first_seen < %s GROUP BY 1
           ) a USING (time)
           LEFT JOIN (
               SELECT date_trunc('day', ts) AS time, count(*) AS anomalies
               FROM anomalies WHERE ts >= %s AND ts < %s GROUP BY 1
           ) n USING (time)
           ORDER BY days.time""",
        (start, end, start, end, start, end, start, end),
    )
    resources = db.query(
        """SELECT date_trunc('hour', minute) AS time, avg(cpu_avg) AS cpu_avg, avg(mem_avg) AS mem_avg
           FROM metrics_minute WHERE minute >= %s AND minute < %s
           GROUP BY 1 ORDER BY 1""", (start, end))
    anomalies = db.query(
        """SELECT date_trunc('day', ts) AS time,
                  count(*) FILTER (WHERE severity = 'HIGH') AS high,
                  count(*) FILTER (WHERE severity = 'MEDIUM') AS medium,
                  count(*) FILTER (WHERE severity = 'LOW') AS low
           FROM anomalies WHERE ts >= %s AND ts < %s GROUP BY 1 ORDER BY 1""", (start, end))
    logs = db.query(
        """SELECT date_trunc('hour', ts) AS time,
                  coalesce(sum(repeat_count) FILTER (WHERE upper(level) IN ('ERROR', 'CRITICAL')), 0) AS errors,
                  coalesce(sum(repeat_count) FILTER (WHERE upper(level) = 'WARNING'), 0) AS warnings
           FROM logs WHERE ts >= %s AND ts < %s GROUP BY 1 ORDER BY 1""", (start, end))
    logins = db.query(
        """SELECT date_trunc('day', ts) AS time,
                  count(*) FILTER (WHERE success) AS success,
                  count(*) FILTER (WHERE NOT success) AS failed
           FROM auth_events WHERE ts >= %s AND ts < %s GROUP BY 1 ORDER BY 1""", (start, end))
    return {"activity": activity, "resources": resources, "anomalies": anomalies, "logs": logs, "logins": logins}


def _csv_response(table: str, spec: dict, sql: str, params: list) -> StreamingResponse:
    def content():
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(spec["columns"])
        yield buffer.getvalue()
        for row in db.stream(sql, params):
            buffer.seek(0)
            buffer.truncate(0)
            writer.writerow([row.get(column) for column in spec["columns"]])
            yield buffer.getvalue()

    return StreamingResponse(
        content(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="reports-{table}.csv"'},
    )


@router.get("/{table}.csv")
def report_csv(
    table: str,
    from_: datetime | None = Query(default=None, alias="from"),
    to_: datetime | None = Query(default=None, alias="to"),
    q: str | None = Query(default=None, max_length=200),
    include_info: bool = Query(default=False),
    user: dict = Depends(get_current_user),
):
    spec = TABLES.get(table)
    if spec is None:
        raise HTTPException(404, "Unknown report table")
    start, end = _date_range(from_, to_)
    where, params = _where(spec, start, end, q, include_info)
    sql = f"SELECT {spec['select']} FROM {spec['from']} WHERE {where} ORDER BY {spec['order']}"
    return _csv_response(table, spec, sql, params)


@router.get("/{table}")
def report_table(
    table: str,
    from_: datetime | None = Query(default=None, alias="from"),
    to_: datetime | None = Query(default=None, alias="to"),
    q: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    include_info: bool = Query(default=False),
    user: dict = Depends(get_current_user),
):
    spec = TABLES.get(table)
    if spec is None:
        raise HTTPException(404, "Unknown report table")
    start, end = _date_range(from_, to_)
    where, params = _where(spec, start, end, q, include_info)
    total = db.query_one(f"SELECT count(*) AS total FROM {spec['from']} WHERE {where}", params)["total"]
    rows = db.query(
        f"SELECT {spec['select']} FROM {spec['from']} WHERE {where} "
        f"ORDER BY {spec['order']} LIMIT %s OFFSET %s",
        [*params, page_size, (page - 1) * page_size],
    )
    return {"rows": rows, "total": total, "page": page}
