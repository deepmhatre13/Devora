from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, SecretStr


class ConfigValidationError(ValueError):
    """Raised when required startup configuration is missing or invalid."""


class Settings(BaseModel):
    """Central typed configuration for Devora. Secrets use SecretStr."""

    app_env: str = Field(default="development")
    api_host: str = Field(default="127.0.0.1")
    api_port: int = Field(default=8000, ge=1, le=65535)
    db_path: str = Field(default="devora.db")
    database_url: Optional[str] = None
    direct_database_url: Optional[str] = None
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=50)
    # Currently unused; retained for backward compatibility with existing .env files.
    checkpoint_db_path: str = Field(default="checkpoints.db")
    artifacts_dir: str = Field(default="artifacts")
    artifact_storage_backend: str = Field(default="local")
    s3_endpoint_url: Optional[str] = None
    s3_bucket_name: Optional[str] = None
    s3_region: str = Field(default="us-east-1")
    s3_access_key_id: Optional[SecretStr] = None
    s3_secret_access_key: Optional[SecretStr] = None
    s3_force_path_style: bool = Field(default=False)
    sandbox_image: str = Field(default="python:3.12-slim")
    sandbox_provider: str = Field(default="docker")
    sandbox_api_key: Optional[SecretStr] = None
    sandbox_timeout_seconds: int = Field(default=15, ge=1, le=120)
    sandbox_memory_mb: int = Field(default=256, ge=64, le=4096)
    enable_public_execution: bool = Field(default=False)
    enable_embedded_worker: bool = Field(default=False)
    model_name: str = Field(default="gemini-3.5-flash-lite")
    max_output_tokens: int = Field(default=16384, ge=1024, le=65536)
    cors_origins: Optional[str] = None

    max_request_bytes: int = Field(default=65_536, ge=1024)
    max_concurrent_runs_per_user: int = Field(default=2, ge=1)
    max_daily_runs_per_user: int = Field(default=20, ge=1)

    google_api_key: Optional[SecretStr] = None
    github_token: Optional[SecretStr] = None
    github_owner: Optional[str] = None
    github_oauth_client_id: Optional[str] = None
    github_oauth_client_secret: Optional[SecretStr] = None
    github_oauth_callback_url: str = Field(default="http://localhost:8003/v1/auth/github/callback")
    github_token_encryption_key: Optional[SecretStr] = None
    google_oauth_client_id: Optional[str] = None
    google_oauth_client_secret: Optional[SecretStr] = None
    google_oauth_callback_url: str = Field(default="http://localhost:8003/v1/auth/google/callback")
    frontend_url: str = Field(default="http://localhost:5173")
    webhook_url: Optional[str] = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            app_env=os.getenv("DEVORA_ENV", "development").strip().lower(),
            api_host=os.getenv("DEVORA_API_HOST", "127.0.0.1"),
            api_port=int(os.getenv("DEVORA_API_PORT", "8000")),
            db_path=os.getenv("DEVORA_DB_PATH", "devora.db"),
            database_url=os.getenv("DATABASE_URL") or None,
            direct_database_url=os.getenv("DIRECT_DATABASE_URL") or None,
            db_pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
            db_max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "10")),
            checkpoint_db_path=os.getenv("DEVORA_CHECKPOINT_DB", "checkpoints.db"),
            artifacts_dir=os.getenv("DEVORA_ARTIFACTS_DIR", "artifacts"),
            artifact_storage_backend=os.getenv("ARTIFACT_STORAGE_BACKEND", "local").lower(),
            s3_endpoint_url=os.getenv("S3_ENDPOINT_URL") or None,
            s3_bucket_name=os.getenv("S3_BUCKET_NAME") or None,
            s3_region=os.getenv("S3_REGION", "us-east-1"),
            s3_access_key_id=SecretStr(v) if (v := os.getenv("S3_ACCESS_KEY_ID")) else None,
            s3_secret_access_key=SecretStr(v) if (v := os.getenv("S3_SECRET_ACCESS_KEY")) else None,
            s3_force_path_style=os.getenv("S3_FORCE_PATH_STYLE", "false").lower() in ("1", "true", "yes"),
            sandbox_image=os.getenv("DEVORA_SANDBOX_IMAGE", "python:3.12-slim"),
            sandbox_provider=os.getenv("SANDBOX_PROVIDER", "docker").lower(),
            sandbox_api_key=SecretStr(v) if (v := os.getenv("SANDBOX_API_KEY")) else None,
            sandbox_timeout_seconds=int(os.getenv("SANDBOX_TIMEOUT_SECONDS", "15")),
            sandbox_memory_mb=int(os.getenv("SANDBOX_MEMORY_MB", "256")),
            enable_public_execution=os.getenv("DEVORA_ENABLE_PUBLIC_EXECUTION", "false").lower() in ("1", "true", "yes"),
            enable_embedded_worker=os.getenv("DEVORA_ENABLE_EMBEDDED_WORKER", "false").lower() in ("1", "true", "yes"),
            model_name=os.getenv("DEVORA_MODEL_NAME", "gemini-3.5-flash-lite"),
            max_output_tokens=int(os.getenv("DEVORA_MAX_OUTPUT_TOKENS", "16384")),
            cors_origins=os.getenv("DEVORA_CORS_ORIGINS") or None,
            max_request_bytes=int(os.getenv("DEVORA_MAX_REQUEST_BYTES", "65536")),
            max_concurrent_runs_per_user=int(os.getenv("DEVORA_MAX_CONCURRENT_RUNS", "2")),
            max_daily_runs_per_user=int(os.getenv("DEVORA_MAX_DAILY_RUNS", "20")),
            google_api_key=SecretStr(v) if (v := os.getenv("GOOGLE_API_KEY")) else None,
            github_token=SecretStr(v) if (v := os.getenv("GITHUB_TOKEN")) else None,
            github_owner=os.getenv("DEVORA_GITHUB_OWNER") or None,
            github_oauth_client_id=os.getenv("GITHUB_OAUTH_CLIENT_ID") or None,
            github_oauth_client_secret=SecretStr(v) if (v := os.getenv("GITHUB_OAUTH_CLIENT_SECRET")) else None,
            github_oauth_callback_url=os.getenv(
                "GITHUB_OAUTH_CALLBACK_URL", "http://localhost:8003/v1/auth/github/callback"
            ),
            github_token_encryption_key=SecretStr(v) if (v := os.getenv("GITHUB_TOKEN_ENCRYPTION_KEY")) else None,
            google_oauth_client_id=os.getenv("GOOGLE_OAUTH_CLIENT_ID") or None,
            google_oauth_client_secret=SecretStr(v) if (v := os.getenv("GOOGLE_OAUTH_CLIENT_SECRET")) else None,
            google_oauth_callback_url=os.getenv(
                "GOOGLE_OAUTH_CALLBACK_URL", "http://localhost:8003/v1/auth/google/callback"
            ),
            frontend_url=os.getenv("DEVORA_FRONTEND_URL", "http://localhost:5173"),
            webhook_url=os.getenv("DEVORA_WEBHOOK_URL") or None,
        )

    def effective_database_url(self) -> str:
        """Return normalized PostgreSQL URL if configured, else local SQLite URL."""
        if self.database_url:
            url = self.database_url.strip()
            if url.startswith("postgres://"):
                return "postgresql+psycopg://" + url[len("postgres://"):]
            if url.startswith("postgresql://") and "+psycopg" not in url:
                return "postgresql+psycopg://" + url[len("postgresql://"):]
            return url
        return f"sqlite:///{self.db_path}"

    def secret_values(self) -> list[str]:
        """Return raw secret strings for exact-match leak scanning (never log)."""
        vals: list[str] = []
        for s in (self.google_api_key, self.github_token):
            if s is not None:
                val = s.get_secret_value()
                if val:
                    vals.append(val)
        return vals

    def validate_startup(self, require_llm: bool = True, require_github: bool = True) -> None:
        """Fail fast on missing required configuration."""
        if require_llm and not self.google_api_key:
            raise ConfigValidationError("GOOGLE_API_KEY is required")
        if require_github and not self.github_token:
            raise ConfigValidationError("GITHUB_TOKEN is required")
        if require_github and not self.github_owner:
            raise ConfigValidationError("DEVORA_GITHUB_OWNER is required")
        db_parent = Path(self.db_path).resolve().parent
        if not db_parent.exists():
            raise ConfigValidationError(f"Database parent directory does not exist: {db_parent}")
