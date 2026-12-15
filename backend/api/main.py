"""FastAPI backend: REST API, agent ingest and live WebSocket alerts.

API docs: http://localhost:8000/api/docs  (or through the dashboard port: /api/docs)
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from . import db, kafka_producer, live
from .logging_setup import setup_logging
from .routers import auth, data, hosts, logs, users
from .security import user_from_token

setup_logging()
log = logging.getLogger("backend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_pool()
    db.migrate()
    kafka_producer.init_producer()
    stop = live.start_listener(asyncio.get_running_loop())
    log.info("Backend started")
    yield
    stop.set()
    kafka_producer.flush()
    db.close_pool()


app = FastAPI(
    title="Real-Time Anomaly Detection API",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

# The dashboard is served from the same origin through nginx, so CORS is only
# needed when running the Vite dev server on another port.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def access_log(request: Request, call_next):
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("ERROR unhandled exception on %s %s", request.method, request.url.path)
        raise
    ms = (time.perf_counter() - start) * 1000
    if request.url.path != "/api/health":
        level = logging.ERROR if response.status_code >= 500 else logging.INFO
        log.log(level, "%s %s -> %s in %.0f ms", request.method, request.url.path, response.status_code, ms)
    return response


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(hosts.router)
app.include_router(logs.router)
app.include_router(data.router)


@app.get("/api/health", tags=["health"])
def health():
    db.query_one("SELECT 1 AS ok")
    return {"status": "ok"}


AGENT_DIR = os.environ.get("AGENT_DIR", "/app/agent_dist")


@app.get("/api/agent/{filename}", tags=["agent"])
def download_agent(filename: str):
    """The monitoring agent, so any machine can download it straight from the dashboard."""
    if filename not in ("agent.py", "requirements.txt"):
        raise HTTPException(404, "Not found")
    path = os.path.join(AGENT_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "Agent files are not mounted into the backend container")
    return FileResponse(path, media_type="text/plain", filename=filename)


@app.websocket("/api/ws")
async def alerts_ws(ws: WebSocket):
    """Live alerts. Connect with ?token=<JWT>."""
    token = ws.query_params.get("token", "")
    user = await asyncio.to_thread(user_from_token, token)
    if user is None:
        await ws.close(code=4401)
        return
    await live.manager.connect(ws)
    try:
        await ws.send_json({"type": "hello", "user": user["name"]})
        while True:
            await ws.receive_text()  # keep-alive pings from the browser
    except WebSocketDisconnect:
        pass
    finally:
        await live.manager.disconnect(ws)
