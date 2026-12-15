from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiofiles
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.config import get_config_manager
from app.database import get_db, utcnow_iso
from app.security import get_current_user, get_current_user_media
from app.storage import (
    build_blob_destination,
    check_quota,
    classify_file,
    ensure_storage_layout,
    generate_image_thumbnail,
    get_active_storage_root,
    get_user_storage_usage,
    resolve_file_disk_path,
    sanitize_filename,
    validate_extension,
)

router = APIRouter(prefix="/api/files", tags=["files"])


class CreateFolderRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parent_id: str | None = None


class RenameFolderRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class UpdateFileRequest(BaseModel):
    original_name: str | None = Field(default=None, min_length=1, max_length=255)
    folder_id: str | None = Field(default=None)
    move_to_root: bool = Field(default=False)
    is_favorite: bool | None = None


class ChunkUploadInitRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(default="application/octet-stream")
    total_size: int = Field(ge=0)
    total_chunks: int = Field(ge=1, le=50000)
    folder_id: str | None = None


def _ensure_folder_owned(user_id: str, folder_id: str | None) -> str | None:
    if not folder_id:
        return None
    db = get_db()
    with db.connection() as conn:
        row = conn.execute(
            "SELECT id FROM folders WHERE id = ? AND user_id = ? AND is_trashed = 0",
            (folder_id, user_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cartella non trovata.")
    return folder_id


def _get_or_create_date_folder(user_id: str, category: str) -> str | None:
    """When auto_organize_media is enabled, organize photos/videos into YYYY-MM folders."""
    if not get_config_manager().config.storage.auto_organize_media:
        return None
    if category not in ("photo", "video"):
        return None
    folder_name = datetime.now(timezone.utc).strftime("%Y-%m")
    db = get_db()
    with db.connection() as conn:
        existing = conn.execute(
            "SELECT id FROM folders WHERE user_id = ? AND parent_id IS NULL AND name = ? AND is_trashed = 0",
            (user_id, folder_name),
        ).fetchone()
        if existing:
            return existing["id"]
        fid = str(uuid.uuid4())
        now = utcnow_iso()
        conn.execute(
            "INSERT INTO folders (id, user_id, parent_id, name, is_trashed, created_at, updated_at) "
            "VALUES (?, ?, NULL, ?, 0, ?, ?)",
            (fid, user_id, folder_name, now, now),
        )
        return fid


def _serialize_file(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["is_favorite"] = bool(d["is_favorite"])
    d["is_trashed"] = bool(d["is_trashed"])
    d["has_thumbnail"] = bool(d.get("thumbnail_path"))
    d["download_url"] = f"/api/files/{d['id']}/download"
    d["stream_url"] = f"/api/files/{d['id']}/stream"
    d["thumbnail_url"] = f"/api/files/{d['id']}/thumbnail" if d.get("thumbnail_path") else None
    return d


@router.get("/stats")
def file_stats(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    db = get_db()
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt, COALESCE(SUM(size_bytes), 0) AS total "
            "FROM files WHERE user_id = ? AND is_trashed = 0 GROUP BY category",
            (user["id"],),
        ).fetchall()
        trash_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(size_bytes), 0) AS total "
            "FROM files WHERE user_id = ? AND is_trashed = 1",
            (user["id"],),
        ).fetchone()

    by_category = {r["category"]: {"count": r["cnt"], "bytes": r["total"]} for r in rows}
    storage_root = get_active_storage_root()
    usage = shutil.disk_usage(storage_root)
    return {
        "active_storage_path": str(storage_root),
        "disk_total_bytes": usage.total,
        "disk_used_bytes": usage.used,
        "disk_free_bytes": usage.free,
        "user_used_bytes": get_user_storage_usage(user["id"]),
        "categories": by_category,
        "trash": {"count": trash_row["cnt"], "bytes": trash_row["total"]} if trash_row else {"count": 0, "bytes": 0},
    }


@router.get("")
def list_items(
    folder_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    favorites: bool = Query(default=False),
    trashed: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    uid = user["id"]

    with db.connection() as conn:
        # Folders (only shown in browse mode, not category/favorites/search flat view)
        folders: list[dict[str, Any]] = []
        breadcrumbs: list[dict[str, str]] = []

        if not category and not favorites and not search and not trashed:
            if folder_id:
                f_rows = conn.execute(
                    "SELECT id, parent_id, name, created_at, updated_at FROM folders "
                    "WHERE user_id = ? AND parent_id = ? AND is_trashed = 0 ORDER BY name COLLATE NOCASE ASC",
                    (uid, folder_id),
                ).fetchall()
                # Build breadcrumbs
                cur_id = folder_id
                seen: set[str] = set()
                while cur_id and cur_id not in seen:
                    seen.add(cur_id)
                    c_row = conn.execute(
                        "SELECT id, parent_id, name FROM folders WHERE id = ? AND user_id = ?",
                        (cur_id, uid),
                    ).fetchone()
                    if not c_row:
                        break
                    breadcrumbs.append({"id": c_row["id"], "name": c_row["name"]})
                    cur_id = c_row["parent_id"]
                breadcrumbs.reverse()
            else:
                f_rows = conn.execute(
                    "SELECT id, parent_id, name, created_at, updated_at FROM folders "
                    "WHERE user_id = ? AND parent_id IS NULL AND is_trashed = 0 ORDER BY name COLLATE NOCASE ASC",
                    (uid,),
                ).fetchall()
            folders = [dict(r) for r in f_rows]

        where = ["user_id = ?", "is_trashed = ?"]
        params: list[Any] = [uid, 1 if trashed else 0]

        if category:
            cats = [c.strip() for c in category.split(",") if c.strip()]
            placeholders = ",".join("?" for _ in cats)
            where.append(f"category IN ({placeholders})")
            params.extend(cats)
        elif not favorites and not search and not trashed:
            if folder_id:
                where.append("folder_id = ?")
                params.append(folder_id)
            else:
                where.append("folder_id IS NULL")

        if favorites:
            where.append("is_favorite = 1")

        if search:
            where.append("original_name LIKE ? COLLATE NOCASE")
            params.append(f"%{search.strip()}%")

        where_sql = " AND ".join(where)
        total = conn.execute(f"SELECT COUNT(*) AS cnt FROM files WHERE {where_sql}", params).fetchone()["cnt"]
        file_rows = conn.execute(
            f"SELECT * FROM files WHERE {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()

    return {
        "folder_id": folder_id,
        "breadcrumbs": breadcrumbs,
        "folders": folders,
        "files": [_serialize_file(r) for r in file_rows],
        "total_files": total,
    }


@router.post("/folders", status_code=status.HTTP_201_CREATED)
def create_folder(
    payload: CreateFolderRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    parent_id = _ensure_folder_owned(user["id"], payload.parent_id)
    clean_name = sanitize_filename(payload.name)
    now = utcnow_iso()
    fid = str(uuid.uuid4())
    db = get_db()
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO folders (id, user_id, parent_id, name, is_trashed, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 0, ?, ?)",
            (fid, user["id"], parent_id, clean_name, now, now),
        )
    return {"id": fid, "parent_id": parent_id, "name": clean_name, "created_at": now, "updated_at": now}


@router.patch("/folders/{folder_id}")
def rename_folder(
    folder_id: str,
    payload: RenameFolderRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    clean_name = sanitize_filename(payload.name)
    now = utcnow_iso()
    db = get_db()
    with db.connection() as conn:
        cur = conn.execute(
            "UPDATE folders SET name = ?, updated_at = ? WHERE id = ? AND user_id = ? AND is_trashed = 0",
            (clean_name, now, folder_id, user["id"]),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cartella non trovata.")
    return {"id": folder_id, "name": clean_name, "updated_at": now}


@router.delete("/folders/{folder_id}")
def delete_folder(folder_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, str]:
    db = get_db()
    now = utcnow_iso()
    with db.connection() as conn:
        row = conn.execute(
            "SELECT id FROM folders WHERE id = ? AND user_id = ?",
            (folder_id, user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cartella non trovata.")
        # Move files inside this folder into trash so user does not accidentally lose data permanently
        conn.execute(
            "UPDATE files SET is_trashed = 1, trashed_at = ?, folder_id = NULL WHERE folder_id = ? AND user_id = ?",
            (now, folder_id, user["id"]),
        )
        conn.execute("DELETE FROM folders WHERE id = ? AND user_id = ?", (folder_id, user["id"]))
    return {"status": "ok"}


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    folder_id: str | None = Form(default=None),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    original_name = sanitize_filename(file.filename or "upload.bin")
    validate_extension(original_name)
    mime_type, category = classify_file(original_name, file.content_type)

    target_folder = _ensure_folder_owned(user["id"], folder_id)
    if target_folder is None:
        target_folder = _get_or_create_date_folder(user["id"], category)

    storage_root = get_active_storage_root()
    file_id = str(uuid.uuid4())
    dest_path, rel_blob = build_blob_destination(storage_root, user["id"], file_id, original_name)

    max_bytes = get_config_manager().config.storage.max_upload_mb * 1024 * 1024
    hasher = hashlib.sha256()
    total_written = 0

    try:
        async with aiofiles.open(dest_path, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_written += len(chunk)
                if total_written > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"File troppo grande. Limite: {get_config_manager().config.storage.max_upload_mb} MB.",
                    )
                hasher.update(chunk)
                await out.write(chunk)
        check_quota(user, total_written, already_written_on_disk=True)
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise

    thumb_rel = None
    width = height = None
    if category == "photo":
        thumb_rel, width, height = generate_image_thumbnail(dest_path, storage_root, user["id"], file_id)

    now = utcnow_iso()
    db = get_db()
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO files (id, user_id, folder_id, original_name, mime_type, category, size_bytes, sha256, "
            "storage_root, relative_blob_path, thumbnail_path, width, height, is_favorite, is_trashed, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)",
            (
                file_id,
                user["id"],
                target_folder,
                original_name,
                mime_type,
                category,
                total_written,
                hasher.hexdigest(),
                str(storage_root),
                rel_blob,
                thumb_rel,
                width,
                height,
                now,
                now,
            ),
        )
        saved = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()

    return _serialize_file(saved)


@router.post("/upload/init", status_code=status.HTTP_201_CREATED)
def init_chunked_upload(
    payload: ChunkUploadInitRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    original_name = sanitize_filename(payload.filename)
    validate_extension(original_name)
    check_quota(user, payload.total_size)
    mime_type, _ = classify_file(original_name, payload.mime_type)
    target_folder = _ensure_folder_owned(user["id"], payload.folder_id)

    storage_root = get_active_storage_root()
    ensure_storage_layout(storage_root)
    upload_id = str(uuid.uuid4())
    temp_dir = storage_root / "tmp_uploads" / upload_id
    temp_dir.mkdir(parents=True, exist_ok=True)

    db = get_db()
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO chunked_uploads (id, user_id, folder_id, original_name, mime_type, total_size, "
            "total_chunks, received_chunks, storage_root, temp_dir, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?)",
            (
                upload_id,
                user["id"],
                target_folder,
                original_name,
                mime_type,
                payload.total_size,
                payload.total_chunks,
                str(storage_root),
                str(temp_dir),
                utcnow_iso(),
            ),
        )

    return {
        "upload_id": upload_id,
        "chunk_size_bytes": get_config_manager().config.storage.chunk_size_mb * 1024 * 1024,
        "total_chunks": payload.total_chunks,
    }


@router.put("/upload/{upload_id}/chunk")
async def upload_chunk(
    upload_id: str,
    chunk_index: int = Query(..., ge=0),
    chunk: UploadFile = File(...),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    with db.connection() as conn:
        rec = conn.execute(
            "SELECT * FROM chunked_uploads WHERE id = ? AND user_id = ?",
            (upload_id, user["id"]),
        ).fetchone()
    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sessione upload non trovata.")
    if chunk_index >= rec["total_chunks"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Indice chunk non valido.")

    temp_dir = Path(rec["temp_dir"])
    temp_dir.mkdir(parents=True, exist_ok=True)
    chunk_path = temp_dir / f"part-{chunk_index:06d}"

    async with aiofiles.open(chunk_path, "wb") as out:
        while True:
            data = await chunk.read(1024 * 1024)
            if not data:
                break
            await out.write(data)

    received = set(json.loads(rec["received_chunks"]))
    received.add(chunk_index)
    sorted_received = sorted(received)
    with db.connection() as conn:
        conn.execute(
            "UPDATE chunked_uploads SET received_chunks = ? WHERE id = ?",
            (json.dumps(sorted_received), upload_id),
        )

    return {
        "upload_id": upload_id,
        "received_chunks": len(sorted_received),
        "total_chunks": rec["total_chunks"],
    }


@router.post("/upload/{upload_id}/complete", status_code=status.HTTP_201_CREATED)
def complete_chunked_upload(
    upload_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    with db.connection() as conn:
        rec = conn.execute(
            "SELECT * FROM chunked_uploads WHERE id = ? AND user_id = ?",
            (upload_id, user["id"]),
        ).fetchone()
    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sessione upload non trovata.")

    received = set(json.loads(rec["received_chunks"]))
    if len(received) < rec["total_chunks"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Chunk mancanti: ricevuti {len(received)}/{rec['total_chunks']}.",
        )

    storage_root = Path(rec["storage_root"])
    temp_dir = Path(rec["temp_dir"])
    file_id = str(uuid.uuid4())
    mime_type, category = classify_file(rec["original_name"], rec["mime_type"])
    dest_path, rel_blob = build_blob_destination(storage_root, user["id"], file_id, rec["original_name"])

    hasher = hashlib.sha256()
    total_written = 0
    try:
        with open(dest_path, "wb") as out:
            for idx in range(rec["total_chunks"]):
                part_path = temp_dir / f"part-{idx:06d}"
                if not part_path.exists():
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Chunk {idx} mancante.")
                with open(part_path, "rb") as part:
                    while True:
                        buf = part.read(1024 * 1024)
                        if not buf:
                            break
                        hasher.update(buf)
                        out.write(buf)
                        total_written += len(buf)
        check_quota(user, total_written, already_written_on_disk=True)
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    thumb_rel = None
    width = height = None
    if category == "photo":
        thumb_rel, width, height = generate_image_thumbnail(dest_path, storage_root, user["id"], file_id)

    target_folder = rec["folder_id"] or _get_or_create_date_folder(user["id"], category)
    now = utcnow_iso()
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO files (id, user_id, folder_id, original_name, mime_type, category, size_bytes, sha256, "
            "storage_root, relative_blob_path, thumbnail_path, width, height, is_favorite, is_trashed, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)",
            (
                file_id,
                user["id"],
                target_folder,
                rec["original_name"],
                mime_type,
                category,
                total_written,
                hasher.hexdigest(),
                str(storage_root),
                rel_blob,
                thumb_rel,
                width,
                height,
                now,
                now,
            ),
        )
        conn.execute("DELETE FROM chunked_uploads WHERE id = ?", (upload_id,))
        saved = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()

    return _serialize_file(saved)


def _get_owned_file(user_id: str, file_id: str) -> dict[str, Any]:
    db = get_db()
    with db.connection() as conn:
        row = conn.execute(
            "SELECT * FROM files WHERE id = ? AND user_id = ?",
            (file_id, user_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File non trovato.")
    return dict(row)


@router.get("/{file_id}")
def get_file_meta(file_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return _serialize_file(_get_owned_file(user["id"], file_id))


@router.get("/{file_id}/download")
def download_file(file_id: str, user: dict[str, Any] = Depends(get_current_user_media)) -> FileResponse:
    rec = _get_owned_file(user["id"], file_id)
    path = resolve_file_disk_path(rec["storage_root"], rec["relative_blob_path"])
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File mancante sul disco.")
    encoded_name = quote(rec["original_name"])
    return FileResponse(
        path=str(path),
        media_type=rec["mime_type"] or "application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.get("/{file_id}/stream")
def stream_file(
    file_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user_media),
) -> Response:
    """Stream photos, videos, and audio with full HTTP Range (206 Partial Content) support."""
    rec = _get_owned_file(user["id"], file_id)
    path = resolve_file_disk_path(rec["storage_root"], rec["relative_blob_path"])
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File mancante sul disco.")

    file_size = path.stat().st_size
    range_header = request.headers.get("range")
    media_type = rec["mime_type"] or "application/octet-stream"

    if not range_header:
        return FileResponse(
            path=str(path),
            media_type=media_type,
            headers={"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"},
        )

    # Parse Range: bytes=start-end
    try:
        units, rng = range_header.strip().split("=", 1)
        if units.lower() != "bytes":
            raise ValueError("Unsupported range unit")
        first_range = rng.split(",")[0].strip()
        start_str, end_str = first_range.split("-", 1)
        if start_str == "":
            suffix = int(end_str)
            start = max(file_size - suffix, 0)
            end = file_size - 1
        else:
            start = int(start_str)
            end = int(end_str) if end_str else file_size - 1
        if start < 0 or end >= file_size or start > end:
            return Response(
                status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
                headers={"Content-Range": f"bytes */{file_size}"},
            )
    except ValueError:
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{file_size}"},
        )

    content_length = end - start + 1

    def iter_range(chunk_size: int = 1024 * 512):
        with open(path, "rb") as f:
            f.seek(start)
            remaining = content_length
            while remaining > 0:
                data = f.read(min(chunk_size, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        iter_range(),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.get("/{file_id}/thumbnail")
def get_thumbnail(file_id: str, user: dict[str, Any] = Depends(get_current_user_media)) -> FileResponse:
    rec = _get_owned_file(user["id"], file_id)
    if not rec.get("thumbnail_path"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Miniatura non disponibile.")
    path = resolve_file_disk_path(rec["storage_root"], rec["thumbnail_path"])
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Miniatura mancante sul disco.")
    return FileResponse(
        path=str(path),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.patch("/{file_id}")
def update_file(
    file_id: str,
    payload: UpdateFileRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    rec = _get_owned_file(user["id"], file_id)
    updates: list[str] = ["updated_at = ?"]
    params: list[Any] = [utcnow_iso()]

    if payload.original_name is not None:
        clean = sanitize_filename(payload.original_name)
        validate_extension(clean)
        mime, cat = classify_file(clean, rec["mime_type"])
        updates.extend(["original_name = ?", "mime_type = ?", "category = ?"])
        params.extend([clean, mime, cat])

    if payload.move_to_root:
        updates.append("folder_id = NULL")
    elif payload.folder_id is not None:
        valid_folder = _ensure_folder_owned(user["id"], payload.folder_id)
        updates.append("folder_id = ?")
        params.append(valid_folder)

    if payload.is_favorite is not None:
        updates.append("is_favorite = ?")
        params.append(1 if payload.is_favorite else 0)

    params.extend([file_id, user["id"]])
    db = get_db()
    with db.connection() as conn:
        conn.execute(
            f"UPDATE files SET {', '.join(updates)} WHERE id = ? AND user_id = ?",
            params,
        )
        updated = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    return _serialize_file(updated)


@router.delete("/{file_id}")
def trash_or_delete_file(
    file_id: str,
    permanent: bool = Query(default=False),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    rec = _get_owned_file(user["id"], file_id)
    db = get_db()
    if permanent or rec["is_trashed"]:
        blob = resolve_file_disk_path(rec["storage_root"], rec["relative_blob_path"])
        blob.unlink(missing_ok=True)
        if rec.get("thumbnail_path"):
            thumb = resolve_file_disk_path(rec["storage_root"], rec["thumbnail_path"])
            thumb.unlink(missing_ok=True)
        with db.connection() as conn:
            conn.execute("DELETE FROM files WHERE id = ? AND user_id = ?", (file_id, user["id"]))
        return {"status": "deleted_permanently"}

    now = utcnow_iso()
    with db.connection() as conn:
        conn.execute(
            "UPDATE files SET is_trashed = 1, trashed_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (now, now, file_id, user["id"]),
        )
    return {"status": "moved_to_trash"}


@router.post("/{file_id}/restore")
def restore_file(file_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    _get_owned_file(user["id"], file_id)
    db = get_db()
    with db.connection() as conn:
        conn.execute(
            "UPDATE files SET is_trashed = 0, trashed_at = NULL, updated_at = ? WHERE id = ? AND user_id = ?",
            (utcnow_iso(), file_id, user["id"]),
        )
        restored = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    return _serialize_file(restored)


@router.post("/trash/empty")
def empty_trash(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    db = get_db()
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT id, storage_root, relative_blob_path, thumbnail_path FROM files WHERE user_id = ? AND is_trashed = 1",
            (user["id"],),
        ).fetchall()
    removed = 0
    for rec in rows:
        try:
            resolve_file_disk_path(rec["storage_root"], rec["relative_blob_path"]).unlink(missing_ok=True)
            if rec["thumbnail_path"]:
                resolve_file_disk_path(rec["storage_root"], rec["thumbnail_path"]).unlink(missing_ok=True)
            removed += 1
        except Exception:
            pass
    with db.connection() as conn:
        conn.execute("DELETE FROM files WHERE user_id = ? AND is_trashed = 1", (user["id"],))
    return {"status": "ok", "removed_count": removed}
