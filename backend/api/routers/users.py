"""User management (admins) and the user's own profile."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db
from ..security import client_ip, get_current_user, hash_password, verify_password

router = APIRouter(prefix="/api/users", tags=["users"])

USER_COLS = """u.id, u.name, u.email, u.phone, u.sms_enabled, u.created_at, u.last_login, u.last_seen,
    COALESCE(u.last_seen >= now() - interval '5 minutes', FALSE) AS online,
    (SELECT count(*) FROM audit_log a WHERE a.user_id = u.id AND a.action = 'login') AS login_count"""


class ProfileIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    sms_enabled: bool = False


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=4, max_length=128)


@router.get("")
def list_users(user: dict = Depends(get_current_user)):
    return db.query(f"SELECT {USER_COLS} FROM users u ORDER BY u.created_at DESC")


@router.get("/online")
def online_users(user: dict = Depends(get_current_user)):
    return db.query(
        """SELECT name, email, last_login, last_seen,
                  COALESCE(last_seen >= now() - interval '5 minutes', FALSE) AS online
           FROM users
           ORDER BY online DESC, last_seen DESC NULLS LAST, name, email"""
    )


@router.delete("/{user_id}")
def delete_user(user_id: int, request: Request, user: dict = Depends(get_current_user)):
    if user_id == user["id"]:
        raise HTTPException(400, "You cannot delete yourself")
    if not db.execute("DELETE FROM users WHERE id = %s", (user_id,)):
        raise HTTPException(404, "User not found")
    db.audit(user["id"], "delete_user", str(user_id), client_ip(request))
    return {"ok": True}


@router.put("/me")
def update_me(body: ProfileIn, user: dict = Depends(get_current_user)):
    phone = (body.phone or "").strip() or None
    if body.sms_enabled and not phone:
        raise HTTPException(400, "Add a phone number to receive SMS alerts")
    db.execute("UPDATE users SET name = %s, phone = %s, sms_enabled = %s WHERE id = %s",
               (body.name.strip(), phone, body.sms_enabled, user["id"]))
    return db.query_one(f"SELECT {USER_COLS} FROM users u WHERE u.id = %s", (user["id"],))


@router.put("/me/password")
def change_password(body: PasswordIn, request: Request, user: dict = Depends(get_current_user)):
    row = db.query_one("SELECT password_hash FROM users WHERE id = %s", (user["id"],))
    if not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(400, "Current password is wrong")
    db.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(body.new_password), user["id"]))
    db.audit(user["id"], "change_password", "", client_ip(request))
    return {"ok": True}
