from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

BASE_DIR = Path(os.environ.get("VAULTCLOUD_BASE_DIR", str(Path(__file__).resolve().parents[2])))
DEFAULT_CONFIG_PATH = Path(os.environ.get("VAULTCLOUD_CONFIG_PATH", str(BASE_DIR / "config.json")))
DEFAULT_DATA_DIR = Path(os.environ.get("VAULTCLOUD_DATA_DIR", str(BASE_DIR / "data")))


def detect_default_interface() -> str:
    """Detect the default outbound network interface on Linux."""
    try:
        out = subprocess.check_output(
            ["ip", "route", "show", "default"], text=True, stderr=subprocess.DEVNULL, timeout=3
        )
        parts = out.strip().split()
        if "dev" in parts:
            return parts[parts.index("dev") + 1]
    except Exception:
        pass
    return "eth0"


def detect_local_ip() -> str:
    """Detect local LAN IP address."""
    try:
        out = subprocess.check_output(
            ["ip", "route", "get", "1.1.1.1"], text=True, stderr=subprocess.DEVNULL, timeout=3
        )
        parts = out.strip().split()
        if "src" in parts:
            return parts[parts.index("src") + 1]
    except Exception:
        pass
    return "127.0.0.1"


class ServerSettings(BaseModel):
    cloud_name: str = Field(default="VaultCloud", min_length=1, max_length=64)
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8443, ge=1, le=65535)
    https_enabled: bool = Field(default=False)
    tls_cert_path: str = Field(default="")
    tls_key_path: str = Field(default="")
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])


class StorageSettings(BaseModel):
    active_path: str = Field(default="")
    max_upload_mb: int = Field(default=4096, ge=1, le=102400)
    chunk_size_mb: int = Field(default=8, ge=1, le=64)
    default_user_quota_gb: float = Field(default=0.0, ge=0.0, description="0 = unlimited")
    allowed_extensions: list[str] = Field(
        default_factory=list, description="Empty = allow all non-blocked extensions"
    )
    blocked_extensions: list[str] = Field(default_factory=list)
    auto_organize_media: bool = Field(default=False)


class AuthSettings(BaseModel):
    jwt_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    allow_registration: bool = Field(default=False)
    min_password_length: int = Field(default=8, ge=6, le=128)
    access_token_minutes: int = Field(default=60, ge=5, le=1440)
    refresh_token_days: int = Field(default=30, ge=1, le=365)
    max_login_attempts: int = Field(default=5, ge=3, le=50)
    lockout_minutes: int = Field(default=15, ge=1, le=1440)


class MediaSettings(BaseModel):
    generate_thumbnails: bool = Field(default=True)
    thumbnail_size: int = Field(default=420, ge=120, le=1200)
    thumbnail_quality: int = Field(default=82, ge=30, le=98)


class VpnSettings(BaseModel):
    enabled: bool = Field(default=True)
    interface_name: str = Field(default="wg0", pattern=r"^[a-zA-Z0-9_-]{1,15}$")
    subnet: str = Field(default="10.88.0.0/24")
    server_ip: str = Field(default="10.88.0.1")
    listen_port: int = Field(default=51820, ge=1024, le=65535)
    public_endpoint: str = Field(default="")
    dns: str = Field(default="1.1.1.1, 9.9.9.9")
    tunnel_mode: Literal["split", "full"] = Field(default="split")
    persistent_keepalive: int = Field(default=25, ge=0, le=300)
    lan_interface: str = Field(default_factory=detect_default_interface)
    server_private_key: str = Field(default="")
    server_public_key: str = Field(default="")


class CloudConfig(BaseModel):
    server: ServerSettings = Field(default_factory=ServerSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    media: MediaSettings = Field(default_factory=MediaSettings)
    vpn: VpnSettings = Field(default_factory=VpnSettings)


class ConfigManager:
    def __init__(self, config_path: Path | None = None):
        self.config_path = config_path or DEFAULT_CONFIG_PATH
        self._lock = threading.RLock()
        self._config = self._load_or_create()

    def _load_or_create(self) -> CloudConfig:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        if self.config_path.exists():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                cfg = CloudConfig.model_validate(raw)
                return cfg
            except Exception:
                # Backup corrupted file before recreating
                backup = self.config_path.with_suffix(".json.bak")
                shutil.copy2(self.config_path, backup)
        cfg = CloudConfig()
        self._write_atomic(cfg)
        return cfg

    def _write_atomic(self, cfg: CloudConfig) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.config_path.parent), prefix=".config-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(cfg.model_dump(), handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, self.config_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    @property
    def config(self) -> CloudConfig:
        with self._lock:
            return self._config

    def save(self, new_cfg: CloudConfig) -> CloudConfig:
        with self._lock:
            self._write_atomic(new_cfg)
            self._config = new_cfg
            return self._config

    def update(self, patch: dict) -> CloudConfig:
        with self._lock:
            current = self._config.model_dump()
            for section, values in patch.items():
                if section in current and isinstance(values, dict):
                    # Preserve secrets if omitted or masked
                    if section == "auth" and not values.get("jwt_secret"):
                        values = {k: v for k, v in values.items() if k != "jwt_secret"}
                    if section == "vpn":
                        for secret_key in ("server_private_key", "server_public_key"):
                            if secret_key in values and not values[secret_key]:
                                values.pop(secret_key, None)
                    current[section].update(values)
            updated = CloudConfig.model_validate(current)
            self._write_atomic(updated)
            self._config = updated
            return self._config

    def public_dict(self) -> dict:
        """Return configuration safe to expose to authenticated admins (hiding raw secrets)."""
        data = self.config.model_dump()
        data["auth"]["jwt_secret"] = "***configured***"
        if data["vpn"]["server_private_key"]:
            data["vpn"]["server_private_key"] = "***configured***"
        return data


_config_manager: ConfigManager | None = None


def get_config_manager() -> ConfigManager:
    global _config_manager
    if _config_manager is None:
        _config_manager = ConfigManager()
    return _config_manager


def reset_config_manager(config_path: Path | None = None) -> ConfigManager:
    global _config_manager
    _config_manager = ConfigManager(config_path)
    return _config_manager
