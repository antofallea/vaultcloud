from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AfterValidator

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")


def _validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) > 254 or not EMAIL_REGEX.match(cleaned):
        raise ValueError("Inserisci un indirizzo email valido.")
    return cleaned


ValidEmail = Annotated[str, AfterValidator(_validate_email)]

from app.config import get_config_manager
from app.database import get_db

_password_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
)

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_access_token(user_id: str, email: str, role: str) -> tuple[str, int]:
    cfg = get_config_manager().config.auth
    expires_seconds = cfg.access_token_minutes * 60
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_seconds)).timestamp()),
        "jti": secrets.token_hex(12),
    }
    token = jwt.encode(payload, cfg.jwt_secret, algorithm="HS256")
    return token, expires_seconds


def create_refresh_token(user_id: str, session_id: str) -> tuple[str, datetime]:
    cfg = get_config_manager().config.auth
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=cfg.refresh_token_days)
    payload = {
        "sub": user_id,
        "sid": session_id,
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": secrets.token_hex(16),
    }
    token = jwt.encode(payload, cfg.jwt_secret, algorithm="HS256")
    return token, expires_at


def decode_token(token: str, expected_type: str = "access") -> dict[str, Any]:
    cfg = get_config_manager().config.auth
    try:
        payload = jwt.decode(token, cfg.jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token scaduto")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token non valido")
    if payload.get("type") != expected_type:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Tipo di token non valido")
    return payload


class LoginRateLimiter:
    """In-memory sliding-window brute-force protection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._attempts: dict[str, list[float]] = defaultdict(list)

    def _prune(self, key: str, window_seconds: float) -> list[float]:
        now = time.monotonic()
        cutoff = now - window_seconds
        recent = [ts for ts in self._attempts[key] if ts > cutoff]
        self._attempts[key] = recent
        return recent

    def check(self, key: str) -> None:
        cfg = get_config_manager().config.auth
        window = cfg.lockout_minutes * 60
        with self._lock:
            recent = self._prune(key, window)
            if len(recent) >= cfg.max_login_attempts:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Troppi tentativi di accesso. Riprova tra {cfg.lockout_minutes} minuti.",
                )

    def record_failure(self, key: str) -> None:
        cfg = get_config_manager().config.auth
        window = cfg.lockout_minutes * 60
        with self._lock:
            self._prune(key, window)
            self._attempts[key].append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)


rate_limiter = LoginRateLimiter()


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


def _load_user_from_token(token: str) -> dict[str, Any]:
    payload = decode_token(token, expected_type="access")
    user_id = payload.get("sub")
    db = get_db()
    with db.connection() as conn:
        row = conn.execute(
            "SELECT id, email, display_name, role, quota_bytes, is_active, created_at, last_login_at "
            "FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if not row or not row["is_active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account non attivo o inesistente")
    return dict(row)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    if not credentials or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Autenticazione richiesta")
    return _load_user_from_token(credentials.credentials)


def get_current_user_media(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    token: str | None = Query(default=None),
) -> dict[str, Any]:
    """Allow auth via Bearer header OR ?token= for HTML <img>/<video> streaming elements."""
    raw_token = credentials.credentials if credentials and credentials.credentials else token
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Autenticazione richiesta")
    return _load_user_from_token(raw_token)


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Richiesti privilegi amministratore")
    return user
