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
    # Currently unused; retained for backward compatibility with existing .env files.
    checkpoint_db_path: str = Field(default="checkpoints.db")
    artifacts_dir: str = Field(default="artifacts")
    sandbox_image: str = Field(default="python:3.12-slim")
    model_name: str = Field(default="gemini-3.5-flash-lite")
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
            app_env=os.getenv("DEVORA_ENV", "development"),
            api_host=os.getenv("DEVORA_API_HOST", "127.0.0.1"),
            api_port=int(os.getenv("DEVORA_API_PORT", "8000")),
            db_path=os.getenv("DEVORA_DB_PATH", "devora.db"),
            checkpoint_db_path=os.getenv("DEVORA_CHECKPOINT_DB", "checkpoints.db"),
            artifacts_dir=os.getenv("DEVORA_ARTIFACTS_DIR", "artifacts"),
            sandbox_image=os.getenv("DEVORA_SANDBOX_IMAGE", "python:3.12-slim"),
            model_name=os.getenv("DEVORA_MODEL_NAME", "gemini-3.5-flash-lite"),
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
