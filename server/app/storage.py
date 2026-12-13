from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from PIL import Image, ImageOps

from app.config import BASE_DIR, get_config_manager
from app.database import get_db

PHOTO_EXTS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff", ".tif", ".heic", ".heif", ".avif", ".svg"
}
VIDEO_EXTS = {
    ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".3gp", ".mpeg", ".mpg", ".wmv", ".flv", ".ts"
}
AUDIO_EXTS = {
    ".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".opus", ".wma"
}
DOCUMENT_EXTS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".csv",
    ".json", ".xml", ".odt", ".ods", ".odp", ".rtf", ".epub", ".zip", ".tar", ".gz", ".7z", ".rar"
}

IGNORED_FSTYPES = {
    "squashfs", "tmpfs", "devtmpfs", "proc", "sysfs", "cgroup", "cgroup2",
    "overlay", "autofs", "efivarfs", "tracefs", "debugfs", "securityfs",
    "pstore", "mqueue", "hugetlbfs", "fusectl", "configfs", "ramfs", "nsfs"
}
IGNORED_MOUNT_PREFIXES = ("/snap/", "/boot", "/proc", "/sys", "/dev", "/run/credentials")


def sanitize_filename(name: str) -> str:
    base = os.path.basename(name.strip().replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    if not base or base in (".", ".."):
        return f"file-{uuid.uuid4().hex[:8]}"
    return base[:255]


def classify_file(filename: str, mime_type: str | None = None) -> tuple[str, str]:
    ext = Path(filename).suffix.lower()
    guessed_mime, _ = mimetypes.guess_type(filename)
    mime = (mime_type or "").split(";")[0].strip().lower()
    if not mime or mime == "application/octet-stream":
        mime = guessed_mime or "application/octet-stream"

    if ext in PHOTO_EXTS or mime.startswith("image/"):
        category = "photo"
    elif ext in VIDEO_EXTS or mime.startswith("video/"):
        category = "video"
    elif ext in AUDIO_EXTS or mime.startswith("audio/"):
        category = "audio"
    elif ext in DOCUMENT_EXTS or mime.startswith("text/") or "pdf" in mime or "document" in mime:
        category = "document"
    else:
        category = "other"
    return mime, category


def validate_extension(filename: str) -> None:
    cfg = get_config_manager().config.storage
    ext = Path(filename).suffix.lower().lstrip(".")
    blocked = {e.lower().lstrip(".") for e in cfg.blocked_extensions if e.strip()}
    allowed = {e.lower().lstrip(".") for e in cfg.allowed_extensions if e.strip()}
    if ext and ext in blocked:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Estensione '.{ext}' non consentita dalle impostazioni del cloud.",
        )
    if allowed and ext not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Estensione '.{ext}' non inclusa tra quelle consentite.",
        )


def test_path_writable(target_path: str) -> tuple[bool, str]:
    """Verify a disk path exists (or can be created) and supports creating/writing files."""
    try:
        p = Path(target_path).expanduser().resolve()
        if not p.exists():
            p.mkdir(parents=True, exist_ok=True)
        if not p.is_dir():
            return False, "Il percorso specificato non è una cartella."
        fd, probe = tempfile.mkstemp(dir=str(p), prefix=".vaultcloud-probe-")
        try:
            os.write(fd, b"ok")
        finally:
            os.close(fd)
            os.unlink(probe)
        return True, "Percorso pronto e scrivibile."
    except PermissionError:
        return False, "Permessi insufficienti per scrivere su questo disco/percorso."
    except OSError as exc:
        return False, f"Errore accesso disco: {exc.strerror or exc}"


def _parse_lsblk_devices() -> list[dict[str, Any]]:
    """Query lsblk for physical disks and mounted partitions."""
    try:
        raw = subprocess.check_output(
            ["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL,LABEL,RM,TRAN"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        data = json.loads(raw)
    except Exception:
        return []

    results: list[dict[str, Any]] = []

    def walk(node: dict[str, Any], parent_model: str = "", parent_tran: str = "") -> None:
        model = (node.get("model") or parent_model or "").strip()
        tran = (node.get("tran") or parent_tran or "").strip()
        fstype = (node.get("fstype") or "").strip().lower()
        mountpoint = node.get("mountpoint")
        node_type = node.get("type") or ""
        name = node.get("name") or ""

        if mountpoint and fstype not in IGNORED_FSTYPES:
            if not any(mountpoint.startswith(pref) for pref in IGNORED_MOUNT_PREFIXES):
                try:
                    usage = shutil.disk_usage(mountpoint)
                    suggested_dir = (
                        str(BASE_DIR / "storage")
                        if mountpoint == "/"
                        else str(Path(mountpoint) / "vaultcloud-storage")
                    )
                    writable = os.access(mountpoint, os.W_OK) or (
                        mountpoint == "/" and os.access(str(BASE_DIR), os.W_OK)
                    )
                    results.append(
                        {
                            "device": f"/dev/{name}",
                            "name": name,
                            "label": (node.get("label") or "").strip() or (
                                "Disco di sistema" if mountpoint == "/" else Path(mountpoint).name
                            ),
                            "model": model or "Disco locale",
                            "transport": tran or "internal",
                            "removable": bool(node.get("rm")),
                            "fstype": fstype or "unknown",
                            "mountpoint": mountpoint,
                            "suggested_path": suggested_dir,
                            "total_bytes": usage.total,
                            "used_bytes": usage.used,
                            "free_bytes": usage.free,
                            "used_percent": round((usage.used / usage.total) * 100, 1) if usage.total else 0.0,
                            "writable": writable,
                            "mounted": True,
                        }
                    )
                except OSError:
                    pass
        elif node_type == "part" and not mountpoint and fstype and fstype not in ("swap", "vfat", ""):
            # Unmounted data partition info (visible to user so they know it exists)
            size_val = int(node.get("size") or 0)
            if size_val >= 1024 * 1024 * 512:  # >= 512 MB
                results.append(
                    {
                        "device": f"/dev/{name}",
                        "name": name,
                        "label": (node.get("label") or "").strip() or f"Partizione {name} (non montata)",
                        "model": model or "Disco locale",
                        "transport": tran or "internal",
                        "removable": bool(node.get("rm")),
                        "fstype": fstype,
                        "mountpoint": None,
                        "suggested_path": None,
                        "total_bytes": size_val,
                        "used_bytes": 0,
                        "free_bytes": 0,
                        "used_percent": 0.0,
                        "writable": False,
                        "mounted": False,
                    }
                )

        for child in node.get("children") or []:
            walk(child, model, tran)

    for dev in data.get("blockdevices") or []:
        if (dev.get("type") or "") == "loop":
            continue
        walk(dev)

    return results


def discover_disks() -> list[dict[str, Any]]:
    disks = _parse_lsblk_devices()
    seen_mounts = {d["mountpoint"] for d in disks if d.get("mountpoint")}

    # Fallback: ensure at least home/base storage disk is present (e.g., containers / non-lsblk systems)
    if not disks:
        fallback_root = str(BASE_DIR / "storage")
        Path(fallback_root).mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(fallback_root)
        disks.append(
            {
                "device": "local",
                "name": "local",
                "label": "Storage Locale",
                "model": "Filesystem Locale",
                "transport": "internal",
                "removable": False,
                "fstype": "local",
                "mountpoint": "/",
                "suggested_path": fallback_root,
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "used_percent": round((usage.used / usage.total) * 100, 1) if usage.total else 0.0,
                "writable": True,
                "mounted": True,
            }
        )
        seen_mounts.add("/")

    # Mark which disk contains the currently active storage path
    active_path = get_config_manager().config.storage.active_path
    active_resolved = str(Path(active_path).resolve()) if active_path else ""
    best_match_len = -1
    best_idx = -1
    for idx, d in enumerate(disks):
        d["is_active"] = False
        mp = d.get("mountpoint")
        if active_resolved and mp:
            mp_norm = str(Path(mp).resolve())
            if active_resolved == mp_norm or active_resolved.startswith(mp_norm.rstrip("/") + "/"):
                if len(mp_norm) > best_match_len:
                    best_match_len = len(mp_norm)
                    best_idx = idx
    if best_idx >= 0:
        disks[best_idx]["is_active"] = True

    # Sort: mounted & writable with most free space first
    disks.sort(key=lambda d: (not d["mounted"], not d["writable"], -d["free_bytes"]))
    return disks


def get_active_storage_root() -> Path:
    cfg = get_config_manager().config.storage
    active = cfg.active_path.strip()
    if not active:
        active = str(BASE_DIR / "storage")
    p = Path(active).expanduser().resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_storage_layout(storage_root: Path) -> None:
    (storage_root / "blobs").mkdir(parents=True, exist_ok=True)
    (storage_root / "thumbs").mkdir(parents=True, exist_ok=True)
    (storage_root / "tmp_uploads").mkdir(parents=True, exist_ok=True)


def get_user_storage_usage(user_id: str) -> int:
    db = get_db()
    with db.connection() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(size_bytes), 0) AS total FROM files WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return int(row["total"]) if row else 0


def check_quota(user: dict[str, Any], incoming_bytes: int, already_written_on_disk: bool = False) -> None:
    cfg = get_config_manager().config.storage
    max_single = cfg.max_upload_mb * 1024 * 1024
    if incoming_bytes > max_single:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File troppo grande. Limite configurato: {cfg.max_upload_mb} MB.",
        )

    quota_bytes = int(user.get("quota_bytes") or 0)
    if quota_bytes <= 0 and cfg.default_user_quota_gb > 0:
        quota_bytes = int(cfg.default_user_quota_gb * 1024 * 1024 * 1024)

    if quota_bytes > 0:
        used = get_user_storage_usage(user["id"])
        if used + incoming_bytes > quota_bytes:
            raise HTTPException(
                status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                detail="Spazio quota utente esaurito.",
            )

    root = get_active_storage_root()
    disk_free = shutil.disk_usage(root).free
    # Keep at least 100 MB safety headroom on disk
    required_free = (100 * 1024 * 1024) if already_written_on_disk else (incoming_bytes + 100 * 1024 * 1024)
    if required_free > disk_free:
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail="Spazio insufficiente sul disco selezionato. Cambia disco dalle impostazioni.",
        )


def build_blob_destination(storage_root: Path, user_id: str, file_id: str, original_name: str) -> tuple[Path, str]:
    ensure_storage_layout(storage_root)
    ext = Path(original_name).suffix.lower()
    if not re.match(r"^\.[a-z0-9]{1,12}$", ext):
        ext = ""
    rel = Path("blobs") / user_id / file_id[:2] / f"{file_id}{ext}"
    full = storage_root / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    return full, rel.as_posix()


def generate_image_thumbnail(
    source_path: Path, storage_root: Path, user_id: str, file_id: str
) -> tuple[str | None, int | None, int | None]:
    """Generate an EXIF-oriented JPEG thumbnail and return (rel_thumb_path, orig_w, orig_h)."""
    media_cfg = get_config_manager().config.media
    width = height = None
    thumb_rel: str | None = None
    try:
        with Image.open(source_path) as img:
            img = ImageOps.exif_transpose(img)
            width, height = img.size
            if not media_cfg.generate_thumbnails:
                return None, width, height
            thumb = img.copy()
            thumb.thumbnail((media_cfg.thumbnail_size, media_cfg.thumbnail_size), Image.Resampling.LANCZOS)
            if thumb.mode not in ("RGB", "L"):
                thumb = thumb.convert("RGB")
            rel = Path("thumbs") / user_id / f"{file_id}.jpg"
            dest = storage_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            thumb.save(dest, format="JPEG", quality=media_cfg.thumbnail_quality, optimize=True)
            thumb_rel = rel.as_posix()
    except Exception:
        return None, width, height
    return thumb_rel, width, height


def resolve_file_disk_path(storage_root: str, relative_path: str) -> Path:
    root = Path(storage_root).resolve()
    target = (root / relative_path).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Percorso file non valido")
    return target


def migrate_storage_files(new_root_str: str) -> dict[str, int]:
    """Copy existing blobs & thumbnails from previous disks onto new_root_str and update DB."""
    new_root = Path(new_root_str).expanduser().resolve()
    ensure_storage_layout(new_root)
    db = get_db()
    migrated = 0
    skipped = 0
    errors = 0

    with db.connection() as conn:
        rows = conn.execute(
            "SELECT id, storage_root, relative_blob_path, thumbnail_path FROM files"
        ).fetchall()

    for row in rows:
        old_root = Path(row["storage_root"]).resolve()
        if old_root == new_root:
            skipped += 1
            continue
        try:
            old_blob = resolve_file_disk_path(str(old_root), row["relative_blob_path"])
            new_blob = resolve_file_disk_path(str(new_root), row["relative_blob_path"])
            if old_blob.exists():
                new_blob.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(old_blob, new_blob)
            if row["thumbnail_path"]:
                old_thumb = resolve_file_disk_path(str(old_root), row["thumbnail_path"])
                new_thumb = resolve_file_disk_path(str(new_root), row["thumbnail_path"])
                if old_thumb.exists():
                    new_thumb.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(old_thumb, new_thumb)
            with db.connection() as conn:
                conn.execute(
                    "UPDATE files SET storage_root = ? WHERE id = ?",
                    (str(new_root), row["id"]),
                )
            # Clean up old copy after DB commit succeeds
            if old_blob.exists() and new_blob.exists():
                old_blob.unlink(missing_ok=True)
            if row["thumbnail_path"]:
                old_thumb = resolve_file_disk_path(str(old_root), row["thumbnail_path"])
                if old_thumb.exists():
                    old_thumb.unlink(missing_ok=True)
            migrated += 1
        except Exception:
            errors += 1

    return {"migrated": migrated, "skipped": skipped, "errors": errors}
