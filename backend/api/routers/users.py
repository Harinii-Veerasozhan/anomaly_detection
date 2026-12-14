"""User management (admins) and the user's own profile."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db
from ..security import client_ip, get_current_user, hash_password, require_admin, verify_password

router = APIRouter(prefix="/api/users", tags=["users"])

USER_COLS = "id, name, email, phone, role, approved, sms_enabled, created_at, last_login"


class ProfileIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    sms_enabled: bool = False


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class RoleIn(BaseModel):
    role: str = Field(pattern="^(admin|viewer)$")


@router.get("")
def list_users(admin: dict = Depends(require_admin)):
    return db.query(f"SELECT {USER_COLS} FROM users ORDER BY approved, created_at DESC")


@router.post("/{user_id}/approve")
def approve(user_id: int, request: Request, admin: dict = Depends(require_admin)):
    if not db.execute("UPDATE users SET approved = TRUE WHERE id = %s", (user_id,)):
        raise HTTPException(404, "User not found")
    db.audit(admin["id"], "approve_user", str(user_id), client_ip(request))
    return {"ok": True}


@router.post("/{user_id}/role")
def set_role(user_id: int, body: RoleIn, request: Request, admin: dict = Depends(require_admin)):
    if user_id == admin["id"] and body.role != "admin":
        raise HTTPException(400, "You cannot remove your own admin role")
    if not db.execute("UPDATE users SET role = %s WHERE id = %s", (body.role, user_id)):
        raise HTTPException(404, "User not found")
    db.audit(admin["id"], "set_role", f"{user_id} -> {body.role}", client_ip(request))
    return {"ok": True}


@router.delete("/{user_id}")
def delete_user(user_id: int, request: Request, admin: dict = Depends(require_admin)):
    if user_id == admin["id"]:
        raise HTTPException(400, "You cannot delete yourself")
    if not db.execute("DELETE FROM users WHERE id = %s", (user_id,)):
        raise HTTPException(404, "User not found")
    db.audit(admin["id"], "delete_user", str(user_id), client_ip(request))
    return {"ok": True}


@router.put("/me")
def update_me(body: ProfileIn, user: dict = Depends(get_current_user)):
    phone = (body.phone or "").strip() or None
    if body.sms_enabled and not phone:
        raise HTTPException(400, "Add a phone number to receive SMS alerts")
    db.execute("UPDATE users SET name = %s, phone = %s, sms_enabled = %s WHERE id = %s",
               (body.name.strip(), phone, body.sms_enabled, user["id"]))
    return db.query_one(f"SELECT {USER_COLS} FROM users WHERE id = %s", (user["id"],))


@router.put("/me/password")
def change_password(body: PasswordIn, request: Request, user: dict = Depends(get_current_user)):
    row = db.query_one("SELECT password_hash FROM users WHERE id = %s", (user["id"],))
    if not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(400, "Current password is wrong")
    db.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(body.new_password), user["id"]))
    db.audit(user["id"], "change_password", "", client_ip(request))
    return {"ok": True}
