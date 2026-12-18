from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image


@pytest.fixture()
def env_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create a completely isolated VaultCloud instance in tmp_path for each test."""
    base_dir = tmp_path / "cloud_root"
    data_dir = tmp_path / "data"
    cfg_path = tmp_path / "config.json"

    monkeypatch.setenv("VAULTCLOUD_BASE_DIR", str(base_dir))
    monkeypatch.setenv("VAULTCLOUD_DATA_DIR", str(data_dir))
    monkeypatch.setenv("VAULTCLOUD_CONFIG_PATH", str(cfg_path))

    import app.config as cfg_mod
    import app.database as db_mod
    import app.security as sec_mod
    import app.vpn as vpn_mod

    monkeypatch.setattr(cfg_mod, "BASE_DIR", base_dir)
    monkeypatch.setattr(vpn_mod, "BASE_DIR", base_dir)
    cfg_mod.reset_config_manager(cfg_path)
    db_mod.reset_db(data_dir / "vaultcloud.db")
    sec_mod.rate_limiter._attempts.clear()

    from app.main import create_app

    app = create_app()
    client = TestClient(app)
    return client, tmp_path


def _init_cloud(
    client: TestClient,
    storage_dir: Path,
    email: str = "admin@vault.local",
    password: str = "SuperSecret123",
):
    res = client.post(
        "/api/setup/initialize",
        json={
            "cloud_name": "MyPrivateCloud",
            "admin_name": "Antonio",
            "admin_email": email,
            "admin_password": password,
            "storage_path": str(storage_dir),
            "vpn_public_endpoint": "cloud.example.org",
            "vpn_listen_port": 51820,
            "vpn_tunnel_mode": "split",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _make_jpeg_bytes(width: int = 800, height: int = 600) -> bytes:
    img = Image.new("RGB", (width, height), color=(45, 110, 220))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_health_and_pwa_assets(env_client):
    client, _ = env_client
    assert client.get("/api/health").json()["status"] == "ok"
    html = client.get("/")
    assert html.status_code == 200
    assert "VaultCloud" in html.text
    manifest = client.get("/manifest.json")
    assert manifest.status_code == 200
    assert manifest.json()["display"] == "standalone"
    assert client.get("/sw.js").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200
    icon192 = client.get("/static/icon-192.png")
    icon512 = client.get("/static/icon-512.png")
    assert icon192.status_code == 200 and icon192.content.startswith(b"\x89PNG")
    assert icon512.status_code == 200 and icon512.content.startswith(b"\x89PNG")
    assert client.get("/api/nonexistent").status_code == 404


def test_setup_validation_auth_sessions_and_rate_limit(env_client):
    client, tmp = env_client
    st = client.get("/api/setup/status").json()
    assert st["needs_setup"] is True
    assert isinstance(st["disks"], list)

    disk1 = tmp / "disk1"

    # Invalid email rejected cleanly
    bad_email = client.post(
        "/api/setup/initialize",
        json={
            "admin_email": "not-an-email",
            "admin_password": "Password123",
            "storage_path": str(disk1),
        },
    )
    assert bad_email.status_code == 422

    init = _init_cloud(client, disk1)
    token = init["access_token"]
    refresh = init["refresh_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Cannot initialize twice
    again = client.post(
        "/api/setup/initialize",
        json={
            "admin_email": "other@vault.local",
            "admin_password": "Password123",
            "storage_path": str(disk1),
        },
    )
    assert again.status_code == 409

    # /me works
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "admin@vault.local"
    assert me.json()["role"] == "admin"

    # Public registration disabled by default
    reg_blocked = client.post(
        "/api/auth/register",
        json={"email": "u1@vault.local", "password": "UserPass123", "display_name": "U1"},
    )
    assert reg_blocked.status_code == 403

    # Admin can create and delete users directly
    created_u = client.post(
        "/api/auth/users",
        headers=headers,
        json={"email": "family@vault.local", "password": "FamilyPass123", "display_name": "Famiglia", "role": "user", "quota_gb": 5.0},
    )
    assert created_u.status_code == 201
    uid = created_u.json()["id"]
    users = client.get("/api/auth/users", headers=headers).json()
    assert any(u["email"] == "family@vault.local" for u in users)
    assert client.delete(f"/api/auth/users/{uid}", headers=headers).status_code == 200

    # Refresh token works
    ref_res = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert ref_res.status_code == 200
    assert ref_res.json()["access_token"]

    # Logout revokes refresh token
    assert client.post("/api/auth/logout", json={"refresh_token": refresh}, headers=headers).status_code == 200
    assert client.post("/api/auth/refresh", json={"refresh_token": refresh}).status_code == 401

    # Wrong password triggers rate limit after 5 attempts
    for _ in range(5):
        r = client.post("/api/auth/login", json={"email": "admin@vault.local", "password": "wrong"})
        assert r.status_code == 401
    r_locked = client.post("/api/auth/login", json={"email": "admin@vault.local", "password": "SuperSecret123"})
    assert r_locked.status_code == 429

    # Clear rate limiter and test password change
    import app.security as sec_mod
    sec_mod.rate_limiter._attempts.clear()

    login_ok = client.post("/api/auth/login", json={"email": "admin@vault.local", "password": "SuperSecret123"})
    assert login_ok.status_code == 200
    headers2 = {"Authorization": f"Bearer {login_ok.json()['access_token']}"}

    ch = client.post(
        "/api/auth/change-password",
        headers=headers2,
        json={"current_password": "SuperSecret123", "new_password": "NewStrongPassword99"},
    )
    assert ch.status_code == 200

    assert client.post("/api/auth/login", json={"email": "admin@vault.local", "password": "SuperSecret123"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "admin@vault.local", "password": "NewStrongPassword99"}).status_code == 200


def test_photos_videos_chunked_upload_folders_and_security(env_client):
    client, tmp = env_client
    disk1 = tmp / "disk_media"
    init = _init_cloud(client, disk1)
    token = init["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Create nested folders + rename
    f1 = client.post("/api/files/folders", headers=headers, json={"name": "Vacanze"}).json()
    renamed = client.patch(f"/api/files/folders/{f1['id']}", headers=headers, json={"name": "Vacanze 2026"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Vacanze 2026"
    f2 = client.post("/api/files/folders", headers=headers, json={"name": "Mare", "parent_id": f1["id"]}).json()

    # Upload JPEG photo with path-traversal attempt in filename
    jpeg_bytes = _make_jpeg_bytes(1024, 768)
    up_photo = client.post(
        "/api/files/upload",
        headers=headers,
        data={"folder_id": f2["id"]},
        files={"file": ("../../etc/passwd_photo.jpg", jpeg_bytes, "image/jpeg")},
    )
    assert up_photo.status_code == 201, up_photo.text
    photo = up_photo.json()
    assert photo["category"] == "photo"
    assert photo["original_name"] == "passwd_photo.jpg"
    assert photo["has_thumbnail"] is True
    assert photo["width"] == 1024
    assert photo["height"] == 768

    # Thumbnail accessible via query token (for mobile/PWA <img> tags)
    thumb = client.get(f"{photo['thumbnail_url']}?token={token}")
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/jpeg"
    assert len(thumb.content) > 100

    # Breadcrumbs inside f2
    listing = client.get(f"/api/files?folder_id={f2['id']}", headers=headers).json()
    assert [b["name"] for b in listing["breadcrumbs"]] == ["Vacanze 2026", "Mare"]
    assert len(listing["files"]) == 1

    # Search works across folders
    search_res = client.get("/api/files?search=passwd_photo", headers=headers).json()
    assert len(search_res["files"]) == 1

    # Deleting folder moves contained files safely into trash
    assert client.delete(f"/api/files/folders/{f2['id']}", headers=headers).status_code == 200
    trash_after_folder_del = client.get("/api/files?trashed=true", headers=headers).json()
    assert any(item["id"] == photo["id"] for item in trash_after_folder_del["files"])
    assert client.post("/api/files/trash/empty", headers=headers).json()["removed_count"] == 1

    # Chunked upload of a synthetic MP4 video + HTTP 206 Range streaming
    video_data = os.urandom(250_000)
    expected_sha = hashlib.sha256(video_data).hexdigest()
    init_up = client.post(
        "/api/files/upload/init",
        headers=headers,
        json={
            "filename": "clip_4k.mp4",
            "mime_type": "video/mp4",
            "total_size": len(video_data),
            "total_chunks": 3,
        },
    )
    assert init_up.status_code == 201
    upload_id = init_up.json()["upload_id"]

    parts = [video_data[:100_000], video_data[100_000:200_000], video_data[200_000:]]
    for idx, part in enumerate(parts):
        r = client.put(
            f"/api/files/upload/{upload_id}/chunk?chunk_index={idx}",
            headers=headers,
            files={"chunk": (f"part-{idx}", part, "application/octet-stream")},
        )
        assert r.status_code == 200

    done_vid = client.post(f"/api/files/upload/{upload_id}/complete", headers=headers)
    assert done_vid.status_code == 201, done_vid.text
    vid = done_vid.json()
    assert vid["category"] == "video"
    assert vid["sha256"] == expected_sha

    # Test HTTP Range 206 Partial Content streaming
    range_res = client.get(
        f"/api/files/{vid['id']}/stream?token={token}",
        headers={"Range": "bytes=1000-2023"},
    )
    assert range_res.status_code == 206
    assert range_res.headers["content-range"] == f"bytes 1000-2023/{len(video_data)}"
    assert range_res.content == video_data[1000:2024]

    # Out of range returns 416
    bad_range = client.get(
        f"/api/files/{vid['id']}/stream?token={token}",
        headers={"Range": "bytes=999999-1000000"},
    )
    assert bad_range.status_code == 416

    # Favorite, stats, trash, restore, permanent delete
    fav = client.patch(f"/api/files/{vid['id']}", headers=headers, json={"is_favorite": True}).json()
    assert fav["is_favorite"] is True

    stats = client.get("/api/files/stats", headers=headers).json()
    assert stats["categories"]["video"]["count"] == 1
    assert stats["user_used_bytes"] == len(video_data)

    assert client.delete(f"/api/files/{vid['id']}", headers=headers).json()["status"] == "moved_to_trash"
    trashed = client.get("/api/files?trashed=true", headers=headers).json()
    assert len(trashed["files"]) == 1

    restored = client.post(f"/api/files/{vid['id']}/restore", headers=headers).json()
    assert restored["is_trashed"] is False

    assert client.delete(f"/api/files/{vid['id']}?permanent=true", headers=headers).json()["status"] == "deleted_permanently"
    assert client.get(f"/api/files/{vid['id']}", headers=headers).status_code == 404


def test_auto_organize_media_and_quota_enforcement(env_client):
    client, tmp = env_client
    init = _init_cloud(client, tmp / "disk_quota")
    headers = {"Authorization": f"Bearer {init['access_token']}"}

    # Enable auto_organize_media + 1 MB max upload
    res = client.put(
        "/api/settings",
        headers=headers,
        json={"storage": {"auto_organize_media": True, "max_upload_mb": 1}},
    )
    assert res.status_code == 200

    # Photo uploaded without folder_id gets auto-placed in YYYY-MM folder
    up = client.post(
        "/api/files/upload",
        headers=headers,
        files={"file": ("tramonto.jpg", _make_jpeg_bytes(400, 300), "image/jpeg")},
    )
    assert up.status_code == 201
    assert up.json()["folder_id"] is not None

    # Upload exceeding 1 MB is rejected with 413
    too_big = b"x" * (1024 * 1024 + 1024)
    reject = client.post(
        "/api/files/upload",
        headers=headers,
        files={"file": ("huge.bin", too_big, "application/octet-stream")},
    )
    assert reject.status_code == 413


def test_disk_switching_and_migration(env_client):
    client, tmp = env_client
    disk_a = tmp / "disk_a"
    disk_b = tmp / "disk_b"
    init = _init_cloud(client, disk_a)
    headers = {"Authorization": f"Bearer {init['access_token']}"}

    # Test disk path endpoint
    probe = client.post("/api/disks/test", headers=headers, json={"path": str(disk_b)})
    assert probe.status_code == 200
    assert probe.json()["writable"] is True

    # Upload file onto Disk A
    payload_bytes = b"Documento importante sul disco A" * 100
    f_a = client.post(
        "/api/files/upload",
        headers=headers,
        files={"file": ("contratto.pdf", payload_bytes, "application/pdf")},
    ).json()
    assert Path(f_a["storage_root"]) == disk_a.resolve()

    # Switch to Disk B WITHOUT migration -> file on Disk A still downloadable, new file goes to Disk B
    sel1 = client.post("/api/disks/select", headers=headers, json={"path": str(disk_b), "migrate_existing": False})
    assert sel1.status_code == 200
    assert Path(sel1.json()["active_path"]) == disk_b.resolve()

    dl_a = client.get(f"/api/files/{f_a['id']}/download", headers=headers)
    assert dl_a.status_code == 200
    assert dl_a.content == payload_bytes

    f_b = client.post(
        "/api/files/upload",
        headers=headers,
        files={"file": ("note.txt", b"File sul disco B", "text/plain")},
    ).json()
    assert Path(f_b["storage_root"]) == disk_b.resolve()

    # Switch to Disk C WITH migration -> all files moved to Disk C
    disk_c = tmp / "disk_c"
    sel2 = client.post("/api/disks/select", headers=headers, json={"path": str(disk_c), "migrate_existing": True})
    assert sel2.status_code == 200
    assert sel2.json()["migration"]["migrated"] == 2
    assert sel2.json()["migration"]["errors"] == 0

    meta_a = client.get(f"/api/files/{f_a['id']}", headers=headers).json()
    assert Path(meta_a["storage_root"]) == disk_c.resolve()
    assert client.get(f"/api/files/{f_a['id']}/download", headers=headers).content == payload_bytes


def test_vpn_wireguard_and_full_settings(env_client):
    client, tmp = env_client
    init = _init_cloud(client, tmp / "disk_vpn")
    headers = {"Authorization": f"Bearer {init['access_token']}"}

    # VPN status and server config
    st = client.get("/api/vpn/status", headers=headers).json()
    assert len(st["server_public_key"]) == 44
    assert st["cloud_vpn_url"].startswith("http://10.88.0.1:")

    # Update VPN endpoint & port dynamically
    upd_vpn = client.put(
        "/api/vpn/config",
        headers=headers,
        json={"public_endpoint": "home.duckdns.org", "listen_port": 51821},
    )
    assert upd_vpn.status_code == 200
    assert upd_vpn.json()["vpn"]["public_endpoint"] == "home.duckdns.org"

    # Create two peers (split & full tunnel)
    p1 = client.post("/api/vpn/peers", headers=headers, json={"name": "iPhone Marco", "tunnel_mode": "split"})
    assert p1.status_code == 201
    peer1 = p1.json()
    assert peer1["client_ip"] == "10.88.0.2"
    assert "AllowedIPs = 10.88.0.0/24" in peer1["client_config"]
    assert "Endpoint = home.duckdns.org:51821" in peer1["client_config"]

    p2 = client.post("/api/vpn/peers", headers=headers, json={"name": "Android Tab", "tunnel_mode": "full"})
    assert p2.status_code == 201
    peer2 = p2.json()
    assert peer2["client_ip"] == "10.88.0.3"
    assert "AllowedIPs = 0.0.0.0/0, ::/0" in peer2["client_config"]

    # QR code is a valid PNG
    qr = client.get(f"/api/vpn/peers/{peer1['id']}/qr", headers=headers)
    assert qr.status_code == 200
    assert qr.headers["content-type"] == "image/png"
    assert qr.content.startswith(b"\x89PNG")

    # Server wg0.conf contains both peers
    srv_conf = client.get("/api/vpn/server-config", headers=headers).text
    assert peer1["public_key"] in srv_conf
    assert peer2["public_key"] in srv_conf

    # Toggle peer2 off -> removed from active wg0.conf; delete removes from DB
    tog = client.patch(f"/api/vpn/peers/{peer2['id']}/toggle", headers=headers).json()
    assert tog["is_active"] is False
    srv_conf2 = client.get("/api/vpn/server-config", headers=headers).text
    assert peer1["public_key"] in srv_conf2
    assert peer2["public_key"] not in srv_conf2
    assert client.delete(f"/api/vpn/peers/{peer2['id']}", headers=headers).status_code == 200

    # Settings: secrets are masked and preserved on update
    cfg_before = client.get("/api/settings", headers=headers).json()
    assert cfg_before["auth"]["jwt_secret"] == "***configured***"
    assert cfg_before["vpn"]["server_private_key"] == "***configured***"

    updated = client.put(
        "/api/settings",
        headers=headers,
        json={
            "server": {"cloud_name": "CasaCloud Pro"},
            "storage": {"blocked_extensions": ["exe", "bat"], "auto_organize_media": True},
            "auth": {"allow_registration": True, "min_password_length": 10},
        },
    )
    assert updated.status_code == 200
    assert updated.json()["server"]["cloud_name"] == "CasaCloud Pro"

    # Existing JWT still valid (secret was NOT overwritten!)
    assert client.get("/api/auth/me", headers=headers).status_code == 200

    # Blocked extension is rejected
    blocked = client.post(
        "/api/files/upload",
        headers=headers,
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert blocked.status_code == 400

    # Non-admin user cannot access admin settings or other user's VPN peer
    reg = client.post(
        "/api/auth/register",
        json={"email": "guest@vault.local", "password": "GuestPassword99", "display_name": "Guest"},
    )
    assert reg.status_code == 201
    guest_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    assert client.get("/api/settings", headers=guest_headers).status_code == 403
    assert client.get(f"/api/vpn/peers/{peer1['id']}/config", headers=guest_headers).status_code == 403


def test_prometheus_metrics_endpoint(env_client):
    client, tmp = env_client
    init = _init_cloud(client, tmp / "disk_metrics")
    headers = {"Authorization": f"Bearer {init['access_token']}"}

    # Trigger several tracked endpoints
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/files", headers=headers).status_code == 200

    res = client.get("/metrics")
    assert res.status_code == 200
    assert "text/plain" in res.headers["content-type"]
    body = res.text
    assert "vaultcloud_uptime_seconds" in body
    assert 'vaultcloud_http_requests_total{method="GET",path="/api/health",status="200"}' in body
    assert "vaultcloud_http_request_duration_seconds_bucket" in body
    assert "vaultcloud_registered_users 1" in body
    assert "vaultcloud_storage_disk_free_bytes" in body
