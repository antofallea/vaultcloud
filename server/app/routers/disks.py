from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.config import get_config_manager
from app.database import get_db
from app.security import get_current_user, require_admin
from app.storage import (
    discover_disks,
    ensure_storage_layout,
    get_active_storage_root,
    migrate_storage_files,
    test_path_writable,
)

router = APIRouter(prefix="/api/disks", tags=["disks"])


class SelectDiskRequest(BaseModel):
    path: str = Field(min_length=1)
    migrate_existing: bool = Field(default=False)


class TestPathRequest(BaseModel):
    path: str = Field(min_length=1)


@router.get("")
def list_disks(_: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    active = str(get_active_storage_root())
    return {
        "active_path": active,
        "disks": discover_disks(),
    }


@router.post("/test")
def test_disk_path(
    payload: TestPathRequest,
    _: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    ok, msg = test_path_writable(payload.path)
    return {"writable": ok, "message": msg, "resolved_path": str(Path(payload.path).expanduser().resolve())}


@router.post("/select")
def select_disk(
    payload: SelectDiskRequest,
    admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    ok, msg = test_path_writable(payload.path)
    if not ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

    resolved = str(Path(payload.path).expanduser().resolve())
    ensure_storage_layout(Path(resolved))
    get_config_manager().update({"storage": {"active_path": resolved}})

    migration_result = None
    if payload.migrate_existing:
        migration_result = migrate_storage_files(resolved)

    get_db().log_audit("disk_changed", admin["id"], f"path={resolved} migrate={payload.migrate_existing}")

    return {
        "status": "ok",
        "active_path": resolved,
        "migration": migration_result,
        "disks": discover_disks(),
    }
