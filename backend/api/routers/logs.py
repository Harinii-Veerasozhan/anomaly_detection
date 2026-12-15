"""Read endpoints for real log lines collected by agents."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from .. import db
from ..security import get_current_user

router = APIRouter(prefix="/api", tags=["logs"])


@router.get("/logs")
def logs(
    host_id: str | None = Query(default=None, max_length=120),
    level: str | None = Query(default=None, pattern="^(CRITICAL|ERROR|WARNING|DEBUG|INFO)$"),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=200, ge=1, le=1000),
    user: dict = Depends(get_current_user),
):
    where, params = [], []
    if host_id:
        where.append("host_id = %s")
        params.append(host_id)
    if level:
        where.append("level = %s")
        params.append(level)
    if q:
        where.append("(message ILIKE %s OR source ILIKE %s)")
        params.extend((f"%{q}%", f"%{q}%"))
    params.append(limit)
    return db.query(
        f"""SELECT id, host_id, ts, source, level, message FROM logs
            WHERE {' AND '.join(where) or 'TRUE'} ORDER BY ts DESC, id DESC LIMIT %s""",
        params,
    )


@router.get("/logs/stats")
def log_stats(
    host_id: str | None = Query(default=None, max_length=120),
    minutes: int = Query(default=30, ge=1, le=1440),
    user: dict = Depends(get_current_user),
):
    where = ["ts > now() - make_interval(mins => %s)"]
    params: list = [minutes]
    if host_id:
        where.append("host_id = %s")
        params.append(host_id)
    return db.query(
        f"""SELECT date_trunc('minute', ts) AS minute, level, count(*) AS count
            FROM logs WHERE {' AND '.join(where)}
            GROUP BY 1, 2 ORDER BY 1 DESC, 2""",
        params,
    )
