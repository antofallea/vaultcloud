from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.config import detect_local_ip, get_config_manager
from app.database import get_db, utcnow_iso
from app.security import (
    ValidEmail,
    create_access_token,
    create_refresh_token,
    get_client_ip,
    hash_password,
    hash_token,
)
from app.storage import discover_disks, ensure_storage_layout, test_path_writable
from app.vpn import ensure_server_keys, write_local_server_wg_conf

router = APIRouter(prefix="/api/setup", tags=["setup"])


class InitialSetupRequest(BaseModel):
    cloud_name: str = Field(default="VaultCloud", min_length=1, max_length=64)
    admin_email: ValidEmail
    admin_password: str = Field(min_length=8, max_length=128)
    admin_name: str = Field(default="Admin", max_length=64)
    storage_path: str = Field(min_length=1)
    vpn_public_endpoint: str = Field(default="")
    vpn_listen_port: int = Field(default=51820, ge=1024, le=65535)
    vpn_tunnel_mode: str = Field(default="split")


def _needs_setup() -> bool:
    db = get_db()
    with db.connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
    return (row["cnt"] if row else 0) == 0


@router.get("/status")
def setup_status() -> dict[str, Any]:
    cfg = get_config_manager().config
    needs = _needs_setup()
    return {
        "needs_setup": needs,
        "cloud_name": cfg.server.cloud_name,
        "allow_registration": cfg.auth.allow_registration,
        "local_lan_ip": detect_local_ip(),
        "port": cfg.server.port,
        "https_enabled": cfg.server.https_enabled,
        "active_storage_path": cfg.storage.active_path,
        "disks": discover_disks() if needs else [],
    }


@router.post("/initialize", status_code=status.HTTP_201_CREATED)
def initialize_cloud(payload: InitialSetupRequest, request: Request) -> dict[str, Any]:
    if not _needs_setup():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Il cloud è già stato configurato. Effettua il login.",
        )

    ok, msg = test_path_writable(payload.storage_path)
    if not ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

    cm = get_config_manager()
    tunnel_mode = "full" if payload.vpn_tunnel_mode == "full" else "split"
    cm.update(
        {
            "server": {"cloud_name": payload.cloud_name.strip()},
            "storage": {"active_path": payload.storage_path.strip()},
            "vpn": {
                "public_endpoint": payload.vpn_public_endpoint.strip(),
                "listen_port": payload.vpn_listen_port,
                "tunnel_mode": tunnel_mode,
            },
        }
    )

    from pathlib import Path

    ensure_storage_layout(Path(payload.storage_path.strip()).expanduser().resolve())
    ensure_server_keys()
    write_local_server_wg_conf()

    user_id = str(uuid.uuid4())
    session_id = str(uuid.uuid4())
    now = utcnow_iso()
    email = payload.admin_email.lower().strip()
    pw_hash = hash_password(payload.admin_password)

    access_token, expires_in = create_access_token(user_id, email, "admin")
    refresh_token, refresh_exp = create_refresh_token(user_id, session_id)

    db = get_db()
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash, role, quota_bytes, is_active, created_at, last_login_at) "
            "VALUES (?, ?, ?, ?, 'admin', 0, 1, ?, ?)",
            (user_id, email, payload.admin_name.strip() or "Admin", pw_hash, now, now),
        )
        conn.execute(
            "INSERT INTO sessions (id, user_id, refresh_token_hash, device_name, ip_address, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                user_id,
                hash_token(refresh_token),
                "Initial Setup",
                get_client_ip(request),
                now,
                refresh_exp.isoformat(),
            ),
        )

    db.log_audit("cloud_initialized", user_id, f"storage={payload.storage_path}", get_client_ip(request))

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": {
            "id": user_id,
            "email": email,
            "display_name": payload.admin_name.strip() or "Admin",
            "role": "admin",
        },
        "storage_path": payload.storage_path.strip(),
    }
