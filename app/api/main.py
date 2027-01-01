from __future__ import annotations

import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, Cookie, Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from app.api.security import (
    check_auth_rate_limit,
    create_browser_session,
    enforce_user_quotas,
    get_db,
    get_owned_run,
    get_settings,
    hash_password,
    normalize_email,
    require_auth,
    revoke_session,
    verify_password,
)
from app.core.config import Settings
from app.db.database import Database, build_database
from app.services.approval import ApprovalConflictError, ApprovalService
from app.services.artifacts import ArtifactService, ArtifactTamperError
from app.services.token_crypto import TokenCrypto, TokenCryptoError


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Full name is required")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str) -> str:
        norm = normalize_email(v)
        if not _EMAIL_RE.match(norm):
            raise ValueError("Invalid email address")
        return norm

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not any(c.isalpha() for c in v) or not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one letter and one number")
        return v

    @model_validator(mode="after")
    def passwords_match(self) -> "RegisterRequest":
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")
        return self


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class CreateRunRequest(BaseModel):
    request: str = Field(min_length=1, max_length=10_000)


class DecisionRequest(BaseModel):
    approval_id: str
    artifact_manifest_sha256: str
    execution_id: str
    nonce: str
    repo_name: str = ""


class PublishConfirmRequest(BaseModel):
    integration_id: str
    mode: Literal["new_repo", "pull_request"] = "new_repo"
    repo_name: str = Field(default="", max_length=100)
    visibility: Literal["private", "public"] = "private"
    repo_full_name: Optional[str] = None
    base_branch: Optional[str] = None
    target_subdir: str = ""

    @field_validator("repo_name")
    @classmethod
    def validate_repo_name(cls, v: str) -> str:
        if not v:
            return ""
        cleaned = re.sub(r"[^a-zA-Z0-9._-]", "-", v.strip()).strip("-")
        if not cleaned:
            raise ValueError("Invalid repository name")
        return cleaned

    @field_validator("target_subdir")
    @classmethod
    def validate_subdir(cls, v: str) -> str:
        cleaned = (v or "").strip().strip("/")
        if not cleaned:
            return ""
        from app.services.sandbox import ArchiveValidationError, _validate_rel_path
        try:
            return _validate_rel_path(cleaned)
        except ArchiveValidationError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def validate_mode_fields(self) -> "PublishConfirmRequest":
        if self.mode == "new_repo":
            if not self.repo_name:
                raise ValueError("repo_name is required for new_repo mode")
        else:
            if not self.repo_full_name or not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", self.repo_full_name):
                raise ValueError("repo_full_name must match owner/name for pull_request mode")
        return self


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    from contextlib import asynccontextmanager
    import threading

    cfg = settings or Settings.from_env()
    db = build_database(cfg)
    if not db.is_postgres:
        db.init_schema()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop_event = threading.Event()
        worker_thread = None
        if cfg.enable_embedded_worker:
            from app.core.models import create_model_gateway
            from app.services.approval import ApprovalService
            from app.services.artifacts import ArtifactService
            from app.services.sandbox_e2b import build_sandbox_executor
            from app.services.storage import build_artifact_storage
            from app.workers.runner import RunWorker, build_worker_handler

            gateway = create_model_gateway(cfg)
            sandbox = build_sandbox_executor(cfg)
            artifacts = ArtifactService(db, artifacts_root=cfg.artifacts_dir, storage=build_artifact_storage(cfg))
            approvals = ApprovalService(db)
            worker = RunWorker(db)
            handler = build_worker_handler(
                db=db,
                settings=cfg,
                gateway=gateway,
                sandbox=sandbox,
                artifacts=artifacts,
                approvals=approvals,
            )

            def _loop() -> None:
                while not stop_event.is_set():
                    try:
                        processed = worker.process_one(handler)
                    except Exception:
                        processed = None
                    if not processed:
                        stop_event.wait(2.0)

            worker_thread = threading.Thread(target=_loop, name="devora-embedded-worker", daemon=True)
            worker_thread.start()
        try:
            yield
        finally:
            stop_event.set()
            if worker_thread is not None:
                worker_thread.join(timeout=5.0)

    app = FastAPI(title="Devora API", version="0.1.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.db = db

    origins = [cfg.frontend_url] if cfg.frontend_url else []
    for extra in (cfg.cors_origins or "").split(","):
        if extra.strip() and extra.strip() not in origins:
            origins.append(extra.strip())
    if "http://127.0.0.1:5173" not in origins and "http://localhost:5173" in origins:
        origins.append("http://127.0.0.1:5173")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "X-CSRF-Token"],
    )

    @app.middleware("http")
    async def limit_request_size(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > cfg.max_request_bytes:
            return JSONResponse(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                content={"detail": "Request body too large"},
            )
        body = await request.body()
        if len(body) > cfg.max_request_bytes:
            return JSONResponse(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                content={"detail": "Request body too large"},
            )
        return await call_next(request)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/v1/runtimes")
    def list_runtimes():
        from app.services.runtimes import RUNTIME_REGISTRY

        return {"runtimes": [p.model_dump() for p in RUNTIME_REGISTRY.values()]}

    @app.get("/readyz")
    def readyz(db: Database = Depends(get_db)):
        try:
            with db.connect() as conn:
                conn.execute("SELECT 1").fetchone()
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"DB not ready: {exc}")
        return {"status": "ready"}

    def _set_session_cookie(response: Response, session_id: str) -> None:
        is_prod = cfg.app_env.strip().lower() == "production"
        response.set_cookie(
            key="devora_session",
            value=session_id,
            httponly=True,
            samesite="lax",
            secure=is_prod,
            max_age=86400,
        )

    @app.post("/v1/auth/register", status_code=status.HTTP_201_CREATED)
    def register_endpoint(
        body: RegisterRequest,
        request: Request,
        response: Response,
        db: Database = Depends(get_db),
    ):
        client_ip = request.client.host if request.client else "unknown"
        check_auth_rate_limit(client_ip, db=db)

        user_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        pw_hash = hash_password(body.password)

        with db.connect() as conn:
            existing = conn.execute("SELECT 1 FROM users WHERE email = ?", (body.email,)).fetchone()
            if existing is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with this email already exists",
                )
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO users (user_id, full_name, email, password_hash, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'active', ?, ?)
                """,
                (user_id, body.full_name, body.email, pw_hash, now, now),
            )
            conn.execute("COMMIT")

        session_id, csrf_token = create_browser_session(db, user_id)
        _set_session_cookie(response, session_id)
        return {
            "user_id": user_id,
            "full_name": body.full_name,
            "email": body.email,
            "csrf_token": csrf_token,
        }

    @app.post("/v1/auth/login")
    def login_endpoint(
        body: LoginRequest,
        request: Request,
        response: Response,
        db: Database = Depends(get_db),
    ):
        client_ip = request.client.host if request.client else "unknown"
        check_auth_rate_limit(client_ip, db=db)

        email = normalize_email(body.email)
        with db.connect() as conn:
            row = conn.execute(
                "SELECT user_id, full_name, email, password_hash, status FROM users WHERE email = ?",
                (email,),
            ).fetchone()

        if row is None or row["status"] != "active" or not verify_password(body.password, row["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        session_id, csrf_token = create_browser_session(db, str(row["user_id"]))
        _set_session_cookie(response, session_id)
        return {
            "user_id": str(row["user_id"]),
            "full_name": row["full_name"],
            "email": row["email"],
            "csrf_token": csrf_token,
        }

    @app.get("/v1/auth/session")
    def get_session_endpoint(
        devora_session: str | None = Cookie(default=None),
        db: Database = Depends(get_db),
    ):
        if not devora_session:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
        now_iso = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            row = conn.execute(
                """
                SELECT s.user_id, s.csrf_token, u.full_name, u.email
                FROM sessions s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.session_id = ? AND s.expires_at > ? AND u.status = 'active'
                """,
                (devora_session, now_iso),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired or invalid")
        return {
            "authenticated": True,
            "user_id": str(row["user_id"]),
            "full_name": row["full_name"],
            "email": row["email"],
            "csrf_token": row["csrf_token"],
        }

    @app.post("/v1/auth/logout")
    def logout_endpoint(
        response: Response,
        devora_session: str | None = Cookie(default=None),
        db: Database = Depends(get_db),
    ):
        if devora_session:
            revoke_session(db, devora_session)
        response.delete_cookie(
            key="devora_session",
            httponly=True,
            samesite="lax",
            secure=(cfg.app_env.strip().lower() == "production"),
        )
        return {"status": "logged_out"}

    @app.get("/v1/auth/github/login")
    def github_oauth_login(
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ):
        if not cfg.github_oauth_client_id or not cfg.github_oauth_client_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="GitHub OAuth is not configured on the server",
            )
        state = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires_at = (now + timedelta(minutes=10)).isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO oauth_states (state, user_id, provider, expires_at, created_at) VALUES (?, ?, 'github', ?, ?)",
                (state, user_id, expires_at, now.isoformat()),
            )
            conn.execute(
                "INSERT INTO audit_events (event_id, run_id, user_id, event_type, payload_json, created_at) VALUES (?, NULL, ?, 'github.oauth.started', '{}', ?)",
                (str(uuid.uuid4()), user_id, now.isoformat()),
            )
            conn.execute("COMMIT")

        params = urlencode(
            {
                "client_id": cfg.github_oauth_client_id,
                "redirect_uri": cfg.github_oauth_callback_url,
                "scope": "repo",
                "state": state,
            }
        )
        return RedirectResponse(url=f"https://github.com/login/oauth/authorize?{params}", status_code=302)

    @app.get("/v1/auth/github/callback")
    def github_oauth_callback(
        code: Optional[str] = None,
        state: Optional[str] = None,
        error: Optional[str] = None,
        db: Database = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ):
        if error or not code or not state:
            return RedirectResponse(url=f"{cfg.frontend_url}?github_error=oauth_denied", status_code=302)

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT user_id, expires_at, consumed_at FROM oauth_states WHERE state = ? AND provider = 'github'",
                (state,),
            ).fetchone()
            if row is None or row["consumed_at"] is not None or row["expires_at"] <= now_iso:
                conn.execute("COMMIT")
                return RedirectResponse(url=f"{cfg.frontend_url}?github_error=invalid_state", status_code=302)
            conn.execute("UPDATE oauth_states SET consumed_at = ? WHERE state = ?", (now_iso, state))
            conn.execute("COMMIT")
        user_id = str(row["user_id"])

        try:
            crypto = TokenCrypto(
                cfg.github_token_encryption_key.get_secret_value() if cfg.github_token_encryption_key else None
            )
            token_res = requests.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": cfg.github_oauth_client_id,
                    "client_secret": cfg.github_oauth_client_secret.get_secret_value(),
                    "code": code,
                    "redirect_uri": cfg.github_oauth_callback_url,
                },
                timeout=10,
            )
            token_data = token_res.json()
            access_token = token_data.get("access_token")
            if not access_token:
                raise ValueError("Missing access_token in GitHub response")

            gh_user_res = requests.get(
                "https://api.github.com/user",
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
                timeout=10,
            )
            gh_user = gh_user_res.json()
            provider_user_id = str(gh_user["id"])
            github_username = str(gh_user["login"])
            encrypted = crypto.encrypt(access_token)
        except Exception:
            with db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "INSERT INTO audit_events (event_id, run_id, user_id, event_type, payload_json, created_at) VALUES (?, NULL, ?, 'github.oauth.failed', '{}', ?)",
                    (str(uuid.uuid4()), user_id, now_iso),
                )
                conn.execute("COMMIT")
            return RedirectResponse(url=f"{cfg.frontend_url}?github_error=exchange_failed", status_code=302)

        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT id FROM user_integrations WHERE user_id = ? AND provider = 'github' AND provider_user_id = ?",
                (user_id, provider_user_id),
            ).fetchone()
            if existing:
                integ_id = str(existing["id"])
                conn.execute(
                    """
                    UPDATE user_integrations
                    SET github_username = ?, encrypted_access_token = ?, scopes = ?, updated_at = ?, revoked_at = NULL
                    WHERE id = ?
                    """,
                    (github_username, encrypted, token_data.get("scope", "repo"), now_iso, integ_id),
                )
            else:
                integ_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO user_integrations (
                        id, user_id, provider, provider_user_id, github_username,
                        encrypted_access_token, scopes, connected_at, updated_at, revoked_at
                    ) VALUES (?, ?, 'github', ?, ?, ?, ?, ?, ?, NULL)
                    """,
                    (integ_id, user_id, provider_user_id, github_username, encrypted, token_data.get("scope", "repo"), now_iso, now_iso),
                )
            conn.execute(
                "INSERT INTO audit_events (event_id, run_id, user_id, event_type, payload_json, created_at) VALUES (?, NULL, ?, 'github.oauth.connected', ?, ?)",
                (str(uuid.uuid4()), user_id, json.dumps({"integration_id": integ_id, "github_username": github_username}), now_iso),
            )
            conn.execute("COMMIT")

        return RedirectResponse(url=f"{cfg.frontend_url}?github=connected", status_code=302)

    @app.get("/v1/auth/google/login")
    def google_oauth_login(
        db: Database = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ):
        if not cfg.google_oauth_client_id or not cfg.google_oauth_client_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Google OAuth is not configured on the server",
            )
        state = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires_at = (now + timedelta(minutes=10)).isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO oauth_states (state, user_id, provider, expires_at, created_at) VALUES (?, NULL, 'google', ?, ?)",
                (state, expires_at, now.isoformat()),
            )
            conn.execute("COMMIT")

        params = urlencode(
            {
                "client_id": cfg.google_oauth_client_id,
                "redirect_uri": cfg.google_oauth_callback_url,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
            }
        )
        return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}", status_code=302)

    @app.get("/v1/auth/google/callback")
    def google_oauth_callback(
        code: Optional[str] = None,
        state: Optional[str] = None,
        error: Optional[str] = None,
        db: Database = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ):
        if error or not code or not state:
            return RedirectResponse(url=f"{cfg.frontend_url}/login?google_error=oauth_denied", status_code=302)

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT expires_at, consumed_at FROM oauth_states WHERE state = ? AND provider = 'google'",
                (state,),
            ).fetchone()
            if row is None or row["consumed_at"] is not None or row["expires_at"] <= now_iso:
                conn.execute("COMMIT")
                return RedirectResponse(url=f"{cfg.frontend_url}/login?google_error=invalid_state", status_code=302)
            conn.execute("UPDATE oauth_states SET consumed_at = ? WHERE state = ?", (now_iso, state))
            conn.execute("COMMIT")

        try:
            token_res = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": cfg.google_oauth_client_id,
                    "client_secret": cfg.google_oauth_client_secret.get_secret_value(),
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": cfg.google_oauth_callback_url,
                },
                timeout=10,
            )
            access_token = token_res.json().get("access_token")
            if not access_token:
                raise ValueError("Missing access_token")

            userinfo = requests.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10,
            ).json()
            email = normalize_email(str(userinfo["email"]))
            full_name = str(userinfo.get("name") or email.split("@")[0])[:120]
        except Exception:
            return RedirectResponse(url=f"{cfg.frontend_url}/login?google_error=exchange_failed", status_code=302)

        with db.connect() as conn:
            u = conn.execute("SELECT user_id FROM users WHERE email = ?", (email,)).fetchone()
            if u:
                user_id = str(u["user_id"])
            else:
                user_id = str(uuid.uuid4())
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "INSERT INTO users (user_id, full_name, email, password_hash, status, created_at, updated_at) VALUES (?, ?, ?, '', 'active', ?, ?)",
                    (user_id, full_name, email, now_iso, now_iso),
                )
                conn.execute("COMMIT")

        session_id, _ = create_browser_session(db, user_id)
        resp = RedirectResponse(url=f"{cfg.frontend_url}/app", status_code=302)
        _set_session_cookie(resp, session_id)
        return resp

    v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_auth)])

    @v1.get("/runs")
    def list_runs(
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT run_id, request_text, status, terminal_reason, created_at, updated_at FROM runs WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            ).fetchall()
        return {"runs": [dict(r) for r in rows]}

    @v1.post("/runs", status_code=status.HTTP_202_ACCEPTED)
    def create_run(
        body: CreateRunRequest,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ):
        run_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        today_prefix = datetime.now(timezone.utc).date().isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            active = conn.execute(
                "SELECT COUNT(*) FROM runs WHERE user_id = ? AND status IN ('queued', 'running', 'waiting_approval')",
                (user_id,),
            ).fetchone()[0]
            if active >= cfg.max_concurrent_runs_per_user:
                conn.execute("COMMIT")
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Concurrent run quota exceeded",
                )
            daily = conn.execute(
                "SELECT COUNT(*) FROM runs WHERE user_id = ? AND created_at LIKE ?",
                (user_id, f"{today_prefix}%"),
            ).fetchone()[0]
            if daily >= cfg.max_daily_runs_per_user:
                conn.execute("COMMIT")
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Daily run quota exceeded",
                )
            conn.execute(
                """
                INSERT INTO runs (run_id, user_id, request_text, status, created_at, updated_at)
                VALUES (?, ?, ?, 'queued', ?, ?)
                """,
                (run_id, user_id, body.request, now, now),
            )
            conn.execute("COMMIT")
        return {"run_id": run_id, "status": "queued"}

    @v1.get("/runs/{run_id}")
    def get_run(
        run_id: str,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        run = get_owned_run(db, run_id, user_id)
        with db.connect() as conn:
            appr = conn.execute(
                "SELECT approval_id, execution_id, artifact_manifest_sha256, nonce, status, expires_at FROM approvals WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            pub = conn.execute(
                "SELECT job_id, repo_name, mode, repo_full_name, base_branch, target_subdir, branch_name, pr_url, pr_number, integration_id, github_username, visibility, status, repo_url, error FROM publish_jobs WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            exe = conn.execute(
                "SELECT execution_id, exit_class, duration_ms FROM executions WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        run["approval"] = dict(appr) if appr else None
        run["publish_job"] = dict(pub) if pub else None
        run["execution"] = dict(exe) if exe else None
        return run

    @v1.delete("/runs/{run_id}")
    def delete_run(
        run_id: str,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        get_owned_run(db, run_id, user_id)
        now_iso = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM publish_jobs WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM approvals WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM artifact_versions WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM executions WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM model_calls WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM runs WHERE run_id = ? AND user_id = ?", (run_id, user_id))
            conn.execute(
                "INSERT INTO audit_events (event_id, run_id, user_id, event_type, payload_json, created_at) VALUES (?, ?, ?, 'run.deleted', '{}', ?)",
                (str(uuid.uuid4()), run_id, user_id, now_iso),
            )
            conn.execute("COMMIT")
        return {"status": "deleted", "run_id": run_id}

    @v1.post("/runs/{run_id}/approve")
    def approve_run(
        run_id: str,
        body: DecisionRequest,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        get_owned_run(db, run_id, user_id)
        svc = ApprovalService(db)
        try:
            rec = svc.decide(
                approval_id=body.approval_id,
                decision="approved",
                artifact_manifest_sha256=body.artifact_manifest_sha256,
                execution_id=body.execution_id,
                nonce=body.nonce,
                repo_name=body.repo_name,
                user_id=user_id,
            )
        except ApprovalConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
        return {"run_id": run_id, "status": rec.status, "approval_id": rec.approval_id}

    @v1.post("/runs/{run_id}/reject")
    def reject_run(
        run_id: str,
        body: DecisionRequest,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        get_owned_run(db, run_id, user_id)
        svc = ApprovalService(db)
        try:
            rec = svc.decide(
                approval_id=body.approval_id,
                decision="rejected",
                artifact_manifest_sha256=body.artifact_manifest_sha256,
                execution_id=body.execution_id,
                nonce=body.nonce,
                user_id=user_id,
            )
        except ApprovalConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
        return {"run_id": run_id, "status": rec.status, "approval_id": rec.approval_id}

    @v1.get("/runs/{run_id}/artifact")
    def get_run_artifact(
        run_id: str,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ):
        get_owned_run(db, run_id, user_id)
        with db.connect() as conn:
            row = conn.execute(
                "SELECT artifact_id, manifest_sha256, files_json, storage_path, created_at FROM artifact_versions WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")
        data = dict(row)
        from app.services.storage import build_artifact_storage

        svc = ArtifactService(db, artifacts_root=cfg.artifacts_dir, storage=build_artifact_storage(cfg))
        try:
            raw_files = svc.load_and_verify(row["storage_path"], row["manifest_sha256"])
            data["files"] = {k: v.decode("utf-8", errors="replace") for k, v in raw_files.items()}
        except ArtifactTamperError as exc:
            import logging
            import os
            import socket
            from pathlib import Path

            logging.getLogger("devora.artifacts").warning(
                "Artifact verification failed: run_id=%s artifact_id=%s host=%s pid=%s cwd=%s root=%s storage_path=%s expected_sha=%s reason=%s",
                run_id,
                row["artifact_id"],
                socket.gethostname(),
                os.getpid(),
                os.getcwd(),
                str(Path(cfg.artifacts_dir).resolve()),
                row["storage_path"],
                row["manifest_sha256"],
                exc,
            )
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
        return data

    @v1.get("/runs/{run_id}/events")
    def get_run_events(
        run_id: str,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        get_owned_run(db, run_id, user_id)
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT event_id, event_type, payload_json, created_at FROM audit_events WHERE run_id = ? ORDER BY created_at ASC",
                (run_id,),
            ).fetchall()
        return {"run_id": run_id, "events": [dict(r) for r in rows]}

    @v1.post("/runs/{run_id}/publish/retry")
    def retry_publish(
        run_id: str,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        get_owned_run(db, run_id, user_id)
        now = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "UPDATE publish_jobs SET status = 'pending', error = NULL, updated_at = ? WHERE run_id = ? AND status = 'failed'",
                (now, run_id),
            )
            conn.execute("COMMIT")
        if cur.rowcount == 0:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No failed publish job to retry")
        return {"run_id": run_id, "status": "pending"}

    @v1.get("/integrations/github")
    def list_github_integrations(
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, provider, github_username, connected_at
                FROM user_integrations
                WHERE user_id = ? AND provider = 'github' AND revoked_at IS NULL
                ORDER BY connected_at DESC
                """,
                (user_id,),
            ).fetchall()
        return {
            "integrations": [
                {
                    "id": str(r["id"]),
                    "provider": r["provider"],
                    "github_username": r["github_username"],
                    "connected": True,
                    "connected_at": r["connected_at"],
                }
                for r in rows
            ]
        }

    @v1.delete("/integrations/github/{integration_id}")
    def disconnect_github_integration(
        integration_id: str,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        now_iso = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "UPDATE user_integrations SET revoked_at = ?, updated_at = ? WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                (now_iso, now_iso, integration_id, user_id),
            )
            if cur.rowcount == 0:
                conn.execute("COMMIT")
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
            conn.execute(
                "INSERT INTO audit_events (event_id, run_id, user_id, event_type, payload_json, created_at) VALUES (?, NULL, ?, 'github.integration.disconnected', ?, ?)",
                (str(uuid.uuid4()), user_id, json.dumps({"integration_id": integration_id}), now_iso),
            )
            conn.execute("COMMIT")
        return {"status": "disconnected", "integration_id": integration_id}

    @v1.get("/integrations/github/{integration_id}/repos")
    def list_github_repos(
        integration_id: str,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ):
        from app.services.publishing import PyGithubClient

        with db.connect() as conn:
            integ = conn.execute(
                "SELECT encrypted_access_token FROM user_integrations WHERE id = ? AND user_id = ? AND provider = 'github' AND revoked_at IS NULL",
                (integration_id, user_id),
            ).fetchone()
        if integ is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="GitHub integration not found")
        try:
            crypto = TokenCrypto(
                cfg.github_token_encryption_key.get_secret_value() if cfg.github_token_encryption_key else None
            )
            token = crypto.decrypt(integ["encrypted_access_token"])
        except TokenCryptoError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
        repos = PyGithubClient(token).list_pushable_repos(limit=100)
        return {"repos": repos}

    @v1.post("/runs/{run_id}/publish/confirm")
    def confirm_publish(
        run_id: str,
        body: PublishConfirmRequest,
        user_id: str = Depends(require_auth),
        db: Database = Depends(get_db),
    ):
        get_owned_run(db, run_id, user_id)
        now_iso = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            appr = conn.execute(
                "SELECT approval_id, artifact_manifest_sha256, status FROM approvals WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            if appr is None or appr["status"] != "approved":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Run must be approved before publishing")

            integ = conn.execute(
                "SELECT id, github_username FROM user_integrations WHERE id = ? AND user_id = ? AND provider = 'github' AND revoked_at IS NULL",
                (body.integration_id, user_id),
            ).fetchone()
            if integ is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="GitHub integration not found or revoked")

            event_type = "github.publish.pr.confirmed" if body.mode == "pull_request" else "github.publish.confirmed"
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE publish_jobs
                SET integration_id = ?, github_username = ?, mode = ?, repo_name = ?, repo_full_name = ?,
                    base_branch = ?, target_subdir = ?, visibility = ?, status = 'pending', error = NULL, updated_at = ?
                WHERE run_id = ? AND approval_id = ?
                """,
                (
                    str(integ["id"]),
                    integ["github_username"],
                    body.mode,
                    body.repo_name or (body.repo_full_name or ""),
                    body.repo_full_name,
                    body.base_branch,
                    body.target_subdir,
                    body.visibility,
                    now_iso,
                    run_id,
                    appr["approval_id"],
                ),
            )
            conn.execute(
                "INSERT INTO audit_events (event_id, run_id, user_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    str(uuid.uuid4()),
                    run_id,
                    user_id,
                    event_type,
                    json.dumps({"integration_id": str(integ["id"]), "github_username": integ["github_username"], "mode": body.mode, "repo_name": body.repo_name or body.repo_full_name}),
                    now_iso,
                ),
            )
            conn.execute("COMMIT")
        return {"run_id": run_id, "status": "pending", "mode": body.mode, "github_username": integ["github_username"], "repo_name": body.repo_name or body.repo_full_name}

    from app.api.executions import router as executions_router

    app.include_router(v1)
    app.include_router(executions_router)

    @app.websocket("/v1/runs/{run_id}/ws")
    async def run_status_ws(websocket: WebSocket, run_id: str):
        import asyncio
        from app.api.security import hash_api_key

        api_key = websocket.headers.get("x-api-key")
        session_cookie = websocket.cookies.get("devora_session")
        user_id: Optional[str] = None

        if api_key:
            with db.connect() as conn:
                r = conn.execute(
                    "SELECT user_id FROM api_keys WHERE key_hash = ? AND revoked = 0",
                    (hash_api_key(api_key),),
                ).fetchone()
                if r:
                    user_id = str(r["user_id"])
        elif session_cookie:
            now_iso = datetime.now(timezone.utc).isoformat()
            with db.connect() as conn:
                r = conn.execute(
                    "SELECT user_id FROM sessions WHERE session_id = ? AND expires_at > ?",
                    (session_cookie, now_iso),
                ).fetchone()
                if r:
                    user_id = str(r["user_id"])

        if not user_id:
            await websocket.close(code=1008, reason="Authentication required")
            return

        with db.connect() as conn:
            owned = conn.execute(
                "SELECT 1 FROM runs WHERE run_id = ? AND user_id = ?",
                (run_id, user_id),
            ).fetchone()
        if not owned:
            await websocket.close(code=1008, reason="Run not found")
            return

        await websocket.accept()
        try:
            while True:
                with db.connect() as conn:
                    row = conn.execute(
                        "SELECT run_id, status, terminal_reason, updated_at FROM runs WHERE run_id = ? AND user_id = ?",
                        (run_id, user_id),
                    ).fetchone()
                if row is None:
                    await websocket.send_json({"error": "Run not found"})
                    break
                payload = dict(row)
                await websocket.send_json(payload)
                if payload["status"] in ("waiting_approval", "completed", "failed"):
                    break
                await asyncio.sleep(1.0)
        except WebSocketDisconnect:
            pass

    return app
