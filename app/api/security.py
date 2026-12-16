from __future__ import annotations

import hashlib
import secrets
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import time

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Cookie, Depends, Header, HTTPException, Request, status

_PASSWORD_HASHER = PasswordHasher()
_AUTH_ATTEMPTS: dict[str, list[float]] = defaultdict(list)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    try:
        return _PASSWORD_HASHER.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def check_auth_rate_limit(
    client_ip: str,
    max_attempts: int = 20,
    window_seconds: int = 60,
    db: Database | None = None,
) -> None:
    now = time.time()
    cutoff = now - window_seconds
    if db is not None:
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM auth_rate_limits WHERE attempted_at < ?", (cutoff,))
            count = conn.execute(
                "SELECT COUNT(*) FROM auth_rate_limits WHERE ip = ? AND attempted_at >= ?",
                (client_ip, cutoff),
            ).fetchone()[0]
            if count >= max_attempts:
                conn.execute("COMMIT")
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many authentication attempts; please try again later",
                )
            conn.execute(
                "INSERT INTO auth_rate_limits (ip, attempted_at) VALUES (?, ?)",
                (client_ip, now),
            )
            conn.execute("COMMIT")
        return

    mono_now = time.monotonic()
    recent = [t for t in _AUTH_ATTEMPTS[client_ip] if mono_now - t < window_seconds]
    if len(recent) >= max_attempts:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts; please try again later",
        )
    recent.append(mono_now)
    _AUTH_ATTEMPTS[client_ip] = recent


def revoke_session(db: Database, session_id: str) -> None:
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        conn.execute("COMMIT")

from app.core.config import Settings
from app.db.database import Database


def hash_api_key(raw_key: str) -> str:
    """Hash an API key with SHA-256 before storage or lookup."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_user_with_api_key(db: Database, email: str) -> tuple[str, str]:
    """Provision a user and return (user_id, raw_api_key)."""
    user_id = str(uuid.uuid4())
    key_id = str(uuid.uuid4())
    raw_key = f"devora_{secrets.token_urlsafe(32)}"
    now = datetime.now(timezone.utc).isoformat()

    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO users (user_id, full_name, email, password_hash, status, created_at, updated_at) VALUES (?, '', ?, '', 'active', ?, ?)",
            (user_id, normalize_email(email), now, now),
        )
        conn.execute(
            "INSERT INTO api_keys (key_id, user_id, key_hash, revoked, created_at) VALUES (?, ?, ?, 0, ?)",
            (key_id, user_id, hash_api_key(raw_key), now),
        )
        conn.execute("COMMIT")

    return user_id, raw_key


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def create_browser_session(db: Database, user_id: str, ttl_hours: int = 24) -> tuple[str, str]:
    """Create a browser session and return (session_id, csrf_token)."""
    session_id = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(hours=ttl_hours)).isoformat()

    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO sessions (session_id, user_id, csrf_token, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, csrf_token, expires_at, now.isoformat()),
        )
        conn.execute("COMMIT")

    return session_id, csrf_token


def require_auth(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    devora_session: str | None = Cookie(default=None),
    db: Database = Depends(get_db),
) -> str:
    """Authenticate request via X-API-Key or HttpOnly browser session cookie (+CSRF on mutations)."""
    if x_api_key:
        key_hash = hash_api_key(x_api_key)
        with db.connect() as conn:
            row = conn.execute(
                "SELECT user_id FROM api_keys WHERE key_hash = ? AND revoked = 0",
                (key_hash,),
            ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked API key",
            )
        return str(row["user_id"])

    if devora_session:
        now_iso = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            row = conn.execute(
                "SELECT user_id, csrf_token FROM sessions WHERE session_id = ? AND expires_at > ?",
                (devora_session, now_iso),
            ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session",
            )
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if not x_csrf_token or not secrets.compare_digest(x_csrf_token, row["csrf_token"]):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Invalid or missing CSRF token",
                )
        return str(row["user_id"])

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
    )


def enforce_user_quotas(db: Database, user_id: str, settings: Settings) -> None:
    """Enforce per-user concurrent-run and daily-run quotas."""
    today_prefix = datetime.now(timezone.utc).date().isoformat()
    with db.connect() as conn:
        active = conn.execute(
            "SELECT COUNT(*) FROM runs WHERE user_id = ? AND status IN ('queued', 'running', 'waiting_approval')",
            (user_id,),
        ).fetchone()[0]
        if active >= settings.max_concurrent_runs_per_user:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Concurrent run quota exceeded",
            )

        daily = conn.execute(
            "SELECT COUNT(*) FROM runs WHERE user_id = ? AND created_at LIKE ?",
            (user_id, f"{today_prefix}%"),
        ).fetchone()[0]
        if daily >= settings.max_daily_runs_per_user:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Daily run quota exceeded",
            )


def get_owned_run(db: Database, run_id: str, user_id: str) -> dict:
    """Fetch a run owned by user_id, returning 404 for missing or unowned runs."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM runs WHERE run_id = ? AND user_id = ?",
            (run_id, user_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return dict(row)
