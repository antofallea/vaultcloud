from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.config import get_config_manager
from app.database import get_db, utcnow_iso
from app.security import get_current_user, get_current_user_media, require_admin
from app.vpn import (
    allocate_next_client_ip,
    ensure_server_keys,
    generate_preshared_key,
    generate_qr_png_bytes,
    generate_wireguard_keypair,
    get_vpn_runtime_status,
    render_client_wg_conf,
    render_server_wg_conf,
    write_local_server_wg_conf,
)

router = APIRouter(prefix="/api/vpn", tags=["vpn"])


class CreatePeerRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    tunnel_mode: Literal["split", "full"] | None = None


class UpdateVpnConfigRequest(BaseModel):
    enabled: bool | None = None
    public_endpoint: str | None = None
    listen_port: int | None = Field(default=None, ge=1024, le=65535)
    subnet: str | None = None
    server_ip: str | None = None
    dns: str | None = None
    tunnel_mode: Literal["split", "full"] | None = None
    persistent_keepalive: int | None = Field(default=None, ge=0, le=300)
    lan_interface: str | None = None


@router.get("/status")
def vpn_status(_: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    ensure_server_keys()
    return get_vpn_runtime_status()


@router.put("/config")
def update_vpn_config(
    payload: UpdateVpnConfigRequest,
    admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    patch = payload.model_dump(exclude_none=True)
    if patch:
        get_config_manager().update({"vpn": patch})
    ensure_server_keys()
    conf_path = write_local_server_wg_conf()
    get_db().log_audit("vpn_config_updated", admin["id"], str(list(patch.keys())))
    return {
        "status": "ok",
        "server_conf_path": str(conf_path),
        "vpn": get_vpn_runtime_status(),
    }


@router.get("/server-config", response_class=PlainTextResponse)
def get_server_wg_config(_: dict[str, Any] = Depends(require_admin)) -> PlainTextResponse:
    write_local_server_wg_conf()
    content = render_server_wg_conf()
    return PlainTextResponse(
        content=content,
        headers={"Content-Disposition": 'attachment; filename="wg0.conf"'},
    )


@router.get("/peers")
def list_peers(user: dict[str, Any] = Depends(get_current_user)) -> list[dict[str, Any]]:
    db = get_db()
    with db.connection() as conn:
        if user["role"] == "admin":
            rows = conn.execute(
                "SELECT id, user_id, name, client_ip, public_key, tunnel_mode, is_active, created_at "
                "FROM vpn_peers ORDER BY created_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, user_id, name, client_ip, public_key, tunnel_mode, is_active, created_at "
                "FROM vpn_peers WHERE user_id = ? ORDER BY created_at DESC",
                (user["id"],),
            ).fetchall()
    return [
        {
            **dict(r),
            "is_active": bool(r["is_active"]),
            "config_url": f"/api/vpn/peers/{r['id']}/config",
            "qr_url": f"/api/vpn/peers/{r['id']}/qr",
        }
        for r in rows
    ]


@router.post("/peers", status_code=status.HTTP_201_CREATED)
def create_peer(
    payload: CreatePeerRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    ensure_server_keys()
    priv, pub = generate_wireguard_keypair()
    psk = generate_preshared_key()
    try:
        client_ip = allocate_next_client_ip()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    tunnel_mode = payload.tunnel_mode or get_config_manager().config.vpn.tunnel_mode
    peer_id = str(uuid.uuid4())
    now = utcnow_iso()

    db = get_db()
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO vpn_peers (id, user_id, name, client_ip, private_key, public_key, preshared_key, tunnel_mode, is_active, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (peer_id, user["id"], payload.name.strip(), client_ip, priv, pub, psk, tunnel_mode, now),
        )
        peer_row = dict(conn.execute("SELECT * FROM vpn_peers WHERE id = ?", (peer_id,)).fetchone())

    write_local_server_wg_conf()
    db.log_audit("vpn_peer_created", user["id"], f"name={payload.name} ip={client_ip}")

    return {
        "id": peer_id,
        "name": peer_row["name"],
        "client_ip": peer_row["client_ip"],
        "public_key": peer_row["public_key"],
        "tunnel_mode": peer_row["tunnel_mode"],
        "is_active": True,
        "created_at": now,
        "client_config": render_client_wg_conf(peer_row),
        "config_url": f"/api/vpn/peers/{peer_id}/config",
        "qr_url": f"/api/vpn/peers/{peer_id}/qr",
    }


def _get_accessible_peer(peer_id: str, user: dict[str, Any]) -> dict[str, Any]:
    db = get_db()
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM vpn_peers WHERE id = ?", (peer_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispositivo VPN non trovato.")
    if user["role"] != "admin" and row["user_id"] != user["id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accesso negato a questo profilo VPN.")
    return dict(row)


@router.get("/peers/{peer_id}/config", response_class=PlainTextResponse)
def download_peer_config(
    peer_id: str,
    user: dict[str, Any] = Depends(get_current_user_media),
) -> PlainTextResponse:
    peer = _get_accessible_peer(peer_id, user)
    content = render_client_wg_conf(peer)
    safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in peer["name"])[:32] or "vaultcloud"
    return PlainTextResponse(
        content=content,
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.conf"'},
    )


@router.get("/peers/{peer_id}/qr")
def get_peer_qr(
    peer_id: str,
    user: dict[str, Any] = Depends(get_current_user_media),
) -> Response:
    peer = _get_accessible_peer(peer_id, user)
    conf_text = render_client_wg_conf(peer)
    png_bytes = generate_qr_png_bytes(conf_text)
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


@router.patch("/peers/{peer_id}/toggle")
def toggle_peer(
    peer_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    peer = _get_accessible_peer(peer_id, user)
    new_state = 0 if peer["is_active"] else 1
    db = get_db()
    with db.connection() as conn:
        conn.execute("UPDATE vpn_peers SET is_active = ? WHERE id = ?", (new_state, peer_id))
    write_local_server_wg_conf()
    return {"id": peer_id, "is_active": bool(new_state)}


@router.delete("/peers/{peer_id}")
def delete_peer(
    peer_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    _get_accessible_peer(peer_id, user)
    db = get_db()
    with db.connection() as conn:
        conn.execute("DELETE FROM vpn_peers WHERE id = ?", (peer_id,))
    write_local_server_wg_conf()
    db.log_audit("vpn_peer_deleted", user["id"], f"peer_id={peer_id}")
    return {"status": "ok"}
