from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ValidationError

from app.config import get_config_manager
from app.database import get_db
from app.security import require_admin
from app.storage import test_path_writable
from app.vpn import write_local_server_wg_conf

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsUpdateRequest(BaseModel):
    server: dict[str, Any] | None = None
    storage: dict[str, Any] | None = None
    auth: dict[str, Any] | None = None
    media: dict[str, Any] | None = None
    vpn: dict[str, Any] | None = None


@router.get("")
def get_settings(_: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return get_config_manager().public_dict()


@router.put("")
def update_settings(
    payload: SettingsUpdateRequest,
    admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    patch = {k: v for k, v in payload.model_dump(exclude_none=True).items() if v}

    if "storage" in patch and "active_path" in patch["storage"]:
        target = str(patch["storage"]["active_path"]).strip()
        if target:
            ok, msg = test_path_writable(target)
            if not ok:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

    try:
        get_config_manager().update(patch)
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.errors())

    if "vpn" in patch:
        write_local_server_wg_conf()

    get_db().log_audit("settings_updated", admin["id"], f"sections={list(patch.keys())}")
    return get_config_manager().public_dict()
