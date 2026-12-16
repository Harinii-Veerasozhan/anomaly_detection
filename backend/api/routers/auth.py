"""Sign-up, login and the current user.

Every login attempt on the dashboard is also a REAL login event: it is published to the
auth-logs topic under host 'dashboard', so password guessing against the dashboard is
detected like any other brute-force attack.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import config, db, kafka_producer, live
from ..security import client_ip, create_token, get_current_user, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])
log = logging.getLogger("backend.auth")


class SignupIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=120)
    phone: str | None = Field(default=None, max_length=20)
    password: str = Field(min_length=4, max_length=128)
    sms_enabled: bool = False


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=1, max_length=128)


def _publish_login(email: str, ip: str, success: bool) -> None:
    event_id = uuid.uuid4().hex
    event = {
        "event_id": event_id,
        "host_id": "dashboard",
        "kind": "auth",
        "ts": datetime.now(timezone.utc).isoformat(),
        "username": email,
        "source_ip": ip,
        "success": success,
        "source": "dashboard",
    }
    db.execute(
        """INSERT INTO auth_events (event_id, host_id, ts, username, source_ip, success, source)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (event_id) WHERE event_id IS NOT NULL DO NOTHING""",
        (event_id, "dashboard", event["ts"], email, ip, success, "dashboard"),
    )
    db.execute("UPDATE hosts SET last_seen = %s WHERE host_id = 'dashboard'", (event["ts"],))
    try:
        kafka_producer.publish(config.TOPIC_AUTH, "dashboard", event)
        live.publish({"type": "auth", "host_id": "dashboard", "data": event})
    except Exception as exc:
        log.error("Could not publish dashboard login event: %s", exc)


@router.post("/signup")
def signup(body: SignupIn, request: Request):
    if not config.ALLOW_SIGNUP:
        raise HTTPException(403, "Sign-up is disabled")
    email = body.email.strip().lower()
    if db.query_one("SELECT id FROM users WHERE email = %s", (email,)):
        raise HTTPException(409, "An account with this email already exists")
    user = db.query_one(
        """INSERT INTO users (name, email, phone, password_hash, approved, sms_enabled)
           VALUES (%s, %s, %s, %s, TRUE, %s) RETURNING id""",
        (body.name.strip(), email, (body.phone or "").strip() or None, hash_password(body.password), body.sms_enabled),
    )
    db.audit(user["id"], "signup", email, client_ip(request))
    return {"message": "Account created. You can log in now."}


@router.get("/config")
def auth_config():
    return {"allow_signup": config.ALLOW_SIGNUP}


@router.post("/login")
def login(body: LoginIn, request: Request):
    email = body.email.strip().lower()
    ip = client_ip(request)
    user = db.query_one("SELECT * FROM users WHERE email = %s", (email,))
    if not user or not verify_password(body.password, user["password_hash"]):
        _publish_login(email, ip, success=False)
        db.audit(user["id"] if user else None, "login_failed", email, ip)
        log.warning("Failed dashboard login for %s from %s", email, ip)
        raise HTTPException(401, "Wrong email or password")
    _publish_login(email, ip, success=True)
    db.execute("UPDATE users SET last_login = now(), last_seen = now() WHERE id = %s", (user["id"],))
    db.audit(user["id"], "login", email, ip)
    return {
        "token": create_token(user),
        "user": {k: user[k] for k in ("id", "name", "email", "phone", "sms_enabled")},
    }


@router.post("/logout")
def logout(request: Request, user: dict = Depends(get_current_user)):
    db.audit(user["id"], "logout", user["email"], client_ip(request))
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return user
