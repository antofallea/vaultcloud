from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.config import get_config_manager
from app.database import get_db, utcnow_iso
from app.security import (
    ValidEmail,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_client_ip,
    get_current_user,
    hash_password,
    hash_token,
    rate_limiter,
    require_admin,
    verify_password,
)
from app.storage import get_user_storage_usage

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: ValidEmail
    password: str = Field(min_length=1, max_length=128)
    device_name: str = Field(default="Web / Mobile", max_length=80)


class RegisterRequest(BaseModel):
    email: ValidEmail
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(default="", max_length=64)
    device_name: str = Field(default="Web / Mobile", max_length=80)


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6, max_length=128)


class AdminCreateUserRequest(BaseModel):
    email: ValidEmail
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(default="", max_length=64)
    role: str = Field(default="user", pattern=r"^(admin|user)$")
    quota_gb: float = Field(default=0.0, ge=0.0)


def _validate_password_policy(password: str) -> None:
    min_len = get_config_manager().config.auth.min_password_length
    if len(password) < min_len:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"La password deve contenere almeno {min_len} caratteri.",
        )


@router.post("/login")
def login(payload: LoginRequest, request: Request) -> dict[str, Any]:
    ip = get_client_ip(request)
    email = payload.email.lower().strip()
    rate_key_ip = f"ip:{ip}"
    rate_key_email = f"email:{email}"

    rate_limiter.check(rate_key_ip)
    rate_limiter.check(rate_key_email)

    db = get_db()
    with db.connection() as conn:
        user = conn.execute(
            "SELECT id, email, display_name, password_hash, role, quota_bytes, is_active FROM users WHERE email = ?",
            (email,),
        ).fetchone()

    if not user or not user["is_active"] or not verify_password(payload.password, user["password_hash"]):
        rate_limiter.record_failure(rate_key_ip)
        rate_limiter.record_failure(rate_key_email)
        db.log_audit("login_failed", None, f"email={email}", ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email o password non validi.",
        )

    rate_limiter.reset(rate_key_ip)
    rate_limiter.reset(rate_key_email)

    session_id = str(uuid.uuid4())
    now = utcnow_iso()
    access_token, expires_in = create_access_token(user["id"], user["email"], user["role"])
    refresh_token, refresh_exp = create_refresh_token(user["id"], session_id)

    with db.connection() as conn:
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, user["id"]))
        conn.execute(
            "INSERT INTO sessions (id, user_id, refresh_token_hash, device_name, ip_address, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                user["id"],
                hash_token(refresh_token),
                payload.device_name[:80],
                ip,
                now,
                refresh_exp.isoformat(),
            ),
        )

    db.log_audit("login_success", user["id"], payload.device_name[:80], ip)

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": {
            "id": user["id"],
            "email": user["email"],
            "display_name": user["display_name"],
            "role": user["role"],
            "quota_bytes": user["quota_bytes"],
            "used_bytes": get_user_storage_usage(user["id"]),
        },
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request) -> dict[str, Any]:
    cfg = get_config_manager().config.auth
    if not cfg.allow_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La registrazione pubblica è disabilitata dall'amministratore.",
        )
    _validate_password_policy(payload.password)

    email = payload.email.lower().strip()
    db = get_db()
    with db.connection() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Esiste già un account con questa email.",
            )

        user_id = str(uuid.uuid4())
        session_id = str(uuid.uuid4())
        now = utcnow_iso()
        display = payload.display_name.strip() or email.split("@")[0]
        pw_hash = hash_password(payload.password)

        access_token, expires_in = create_access_token(user_id, email, "user")
        refresh_token, refresh_exp = create_refresh_token(user_id, session_id)

        conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash, role, quota_bytes, is_active, created_at, last_login_at) "
            "VALUES (?, ?, ?, ?, 'user', 0, 1, ?, ?)",
            (user_id, email, display, pw_hash, now, now),
        )
        conn.execute(
            "INSERT INTO sessions (id, user_id, refresh_token_hash, device_name, ip_address, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                user_id,
                hash_token(refresh_token),
                payload.device_name[:80],
                get_client_ip(request),
                now,
                refresh_exp.isoformat(),
            ),
        )

    db.log_audit("user_registered", user_id, email, get_client_ip(request))
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": {
            "id": user_id,
            "email": email,
            "display_name": display,
            "role": "user",
            "quota_bytes": 0,
            "used_bytes": 0,
        },
    }


@router.post("/refresh")
def refresh_token_endpoint(payload: RefreshRequest) -> dict[str, Any]:
    decoded = decode_token(payload.refresh_token, expected_type="refresh")
    token_hash = hash_token(payload.refresh_token)
    db = get_db()
    with db.connection() as conn:
        session = conn.execute(
            "SELECT id, user_id, expires_at, revoked_at FROM sessions WHERE refresh_token_hash = ?",
            (token_hash,),
        ).fetchone()
        if not session or session["revoked_at"] is not None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessione revocata o non valida")
        if datetime.fromisoformat(session["expires_at"]) < datetime.now(timezone.utc):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessione scaduta")

        user = conn.execute(
            "SELECT id, email, display_name, role, quota_bytes, is_active FROM users WHERE id = ?",
            (decoded["sub"],),
        ).fetchone()
        if not user or not user["is_active"]:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Utente non attivo")

    access_token, expires_in = create_access_token(user["id"], user["email"], user["role"])
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": expires_in,
    }


@router.post("/logout")
def logout(
    payload: RefreshRequest | None = None,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    db = get_db()
    now = utcnow_iso()
    with db.connection() as conn:
        if payload and payload.refresh_token:
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE refresh_token_hash = ? AND user_id = ?",
                (now, hash_token(payload.refresh_token), user["id"]),
            )
        else:
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (now, user["id"]),
            )
    return {"status": "ok"}


@router.get("/me")
def me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    cfg = get_config_manager().config
    quota = int(user.get("quota_bytes") or 0)
    if quota <= 0 and cfg.storage.default_user_quota_gb > 0:
        quota = int(cfg.storage.default_user_quota_gb * 1024 * 1024 * 1024)
    return {
        **user,
        "effective_quota_bytes": quota,
        "used_bytes": get_user_storage_usage(user["id"]),
        "cloud_name": cfg.server.cloud_name,
    }


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    _validate_password_policy(payload.new_password)
    db = get_db()
    with db.connection() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
        if not row or not verify_password(payload.current_password, row["password_hash"]):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password attuale non corretta.")
        new_hash = hash_password(payload.new_password)
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, user["id"]))
        # Revoke old sessions for safety
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (utcnow_iso(), user["id"]),
        )
    db.log_audit("password_changed", user["id"])
    return {"status": "ok", "message": "Password aggiornata con successo."}


@router.get("/users")
def list_users(_: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    db = get_db()
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT id, email, display_name, role, quota_bytes, is_active, created_at, last_login_at "
            "FROM users ORDER BY created_at ASC"
        ).fetchall()
    return [
        {**dict(r), "used_bytes": get_user_storage_usage(r["id"])}
        for r in rows
    ]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def admin_create_user(
    payload: AdminCreateUserRequest,
    admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    _validate_password_policy(payload.password)
    email = payload.email.lower().strip()
    db = get_db()
    with db.connection() as conn:
        if conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email già registrata.")
        uid = str(uuid.uuid4())
        now = utcnow_iso()
        quota_bytes = int(payload.quota_gb * 1024 * 1024 * 1024) if payload.quota_gb > 0 else 0
        display = payload.display_name.strip() or email.split("@")[0]
        conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash, role, quota_bytes, is_active, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
            (uid, email, display, hash_password(payload.password), payload.role, quota_bytes, now),
        )
    db.log_audit("admin_create_user", admin["id"], f"created={email} role={payload.role}")
    return {
        "id": uid,
        "email": email,
        "display_name": display,
        "role": payload.role,
        "quota_bytes": quota_bytes,
        "is_active": 1,
    }


@router.delete("/users/{target_user_id}")
def admin_delete_user(
    target_user_id: str,
    admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, str]:
    if target_user_id == admin["id"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Non puoi eliminare il tuo account admin.")
    db = get_db()
    with db.connection() as conn:
        cur = conn.execute("DELETE FROM users WHERE id = ?", (target_user_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Utente non trovato.")
    db.log_audit("admin_delete_user", admin["id"], f"deleted={target_user_id}")
    return {"status": "ok"}
