from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from app.core.config import ConfigValidationError, Settings

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL DEFAULT '',
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS api_keys (
    key_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    key_hash TEXT UNIQUE NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    csrf_token TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    request_text TEXT NOT NULL,
    status TEXT NOT NULL,
    worker_id TEXT,
    lease_expires_at TEXT,
    execution_generation INTEGER NOT NULL DEFAULT 0,
    terminal_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifact_versions (
    artifact_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    files_json TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    execution_id TEXT NOT NULL,
    artifact_manifest_sha256 TEXT NOT NULL,
    user_id TEXT,
    nonce TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'expired')),
    expires_at TEXT NOT NULL,
    decided_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publish_jobs (
    job_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    approval_id TEXT NOT NULL REFERENCES approvals(approval_id),
    artifact_manifest_sha256 TEXT NOT NULL,
    repo_name TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'new_repo',
    repo_full_name TEXT,
    base_branch TEXT,
    target_subdir TEXT,
    branch_name TEXT,
    pr_url TEXT,
    pr_number INTEGER,
    integration_id TEXT,
    github_username TEXT,
    visibility TEXT NOT NULL DEFAULT 'private',
    status TEXT NOT NULL CHECK (status IN ('pending', 'in_progress', 'done', 'failed')),
    repo_url TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (run_id, artifact_manifest_sha256)
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT,
    user_id TEXT,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS executions (
    execution_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    artifact_manifest_sha256 TEXT NOT NULL,
    exit_class TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_calls (
    call_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_integrations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    provider TEXT NOT NULL,
    provider_user_id TEXT NOT NULL,
    github_username TEXT NOT NULL,
    encrypted_access_token TEXT NOT NULL,
    scopes TEXT,
    connected_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_integrations_unique
    ON user_integrations(user_id, provider, provider_user_id);

CREATE INDEX IF NOT EXISTS idx_user_integrations_user
    ON user_integrations(user_id, provider);

CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(user_id),
    provider TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_rate_limits (
    ip TEXT NOT NULL,
    attempted_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auth_rate_limits_ip ON auth_rate_limits(ip, attempted_at);

CREATE TABLE IF NOT EXISTS code_executions (
    execution_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    language TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    verdict TEXT,
    exit_code INTEGER,
    stdout TEXT NOT NULL DEFAULT '',
    stderr TEXT NOT NULL DEFAULT '',
    compile_stdout TEXT NOT NULL DEFAULT '',
    compile_stderr TEXT NOT NULL DEFAULT '',
    compile_duration_ms INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    passed_count INTEGER NOT NULL DEFAULT 0,
    total_count INTEGER NOT NULL DEFAULT 0,
    provider TEXT NOT NULL DEFAULT 'docker',
    request_json TEXT NOT NULL DEFAULT '{}',
    worker_id TEXT,
    lease_expires_at TEXT,
    execution_generation INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_code_executions_user ON code_executions(user_id, created_at);

CREATE TABLE IF NOT EXISTS code_execution_test_results (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL REFERENCES code_executions(execution_id),
    case_id TEXT NOT NULL,
    passed INTEGER NOT NULL,
    verdict TEXT NOT NULL,
    is_hidden INTEGER NOT NULL DEFAULT 0,
    stdout TEXT,
    stderr TEXT,
    expected_output TEXT,
    exit_code INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_code_exec_tests_exec ON code_execution_test_results(execution_id);

CREATE TABLE IF NOT EXISTS run_events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    schema_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (run_id, sequence)
);
"""


class _PgRow(dict):
    """Dict-like row that also supports integer indexing like sqlite3.Row."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class _PgCursorWrapper:
    def __init__(self, cur: Any) -> None:
        self._cur = cur

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def fetchone(self) -> Any:
        row = self._cur.fetchone()
        return _PgRow(row) if isinstance(row, dict) else row

    def fetchall(self) -> list[Any]:
        return [_PgRow(r) if isinstance(r, dict) else r for r in self._cur.fetchall()]


class _PgConnectionWrapper:
    """Thin adapter around psycopg connection so `?` placeholders and sqlite3.Row indexing work on PostgreSQL."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def execute(self, sql: str, params: Any = ()) -> Any:
        stripped = sql.strip().upper()
        if stripped == "BEGIN IMMEDIATE":
            return _PgCursorWrapper(self._conn.execute("BEGIN"))
        pg_sql = sql.replace("?", "%s")
        return _PgCursorWrapper(self._conn.execute(pg_sql, params))

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


class Database:
    """Application database supporting local SQLite and production PostgreSQL."""

    def __init__(self, db_path: str | Path = "devora.db", database_url: Optional[str] = None):
        self.db_path = str(db_path)
        self.database_url = database_url
        self.is_postgres = bool(
            database_url and database_url.strip().startswith(("postgres://", "postgresql://", "postgresql+psycopg://"))
        )

    def init_schema(self) -> None:
        if self.is_postgres:
            # PostgreSQL schema is managed explicitly via Alembic migrations, never at app startup.
            return
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()
            }
            for col, ddl in (
                ("full_name", "ALTER TABLE users ADD COLUMN full_name TEXT NOT NULL DEFAULT ''"),
                ("password_hash", "ALTER TABLE users ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''"),
                ("status", "ALTER TABLE users ADD COLUMN status TEXT NOT NULL DEFAULT 'active'"),
                ("updated_at", "ALTER TABLE users ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''"),
            ):
                if col not in existing_cols:
                    conn.execute(ddl)

            pub_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(publish_jobs)").fetchall()
            }
            for col, ddl in (
                ("mode", "ALTER TABLE publish_jobs ADD COLUMN mode TEXT NOT NULL DEFAULT 'new_repo'"),
                ("repo_full_name", "ALTER TABLE publish_jobs ADD COLUMN repo_full_name TEXT"),
                ("base_branch", "ALTER TABLE publish_jobs ADD COLUMN base_branch TEXT"),
                ("target_subdir", "ALTER TABLE publish_jobs ADD COLUMN target_subdir TEXT"),
                ("branch_name", "ALTER TABLE publish_jobs ADD COLUMN branch_name TEXT"),
                ("pr_url", "ALTER TABLE publish_jobs ADD COLUMN pr_url TEXT"),
                ("pr_number", "ALTER TABLE publish_jobs ADD COLUMN pr_number INTEGER"),
                ("integration_id", "ALTER TABLE publish_jobs ADD COLUMN integration_id TEXT"),
                ("github_username", "ALTER TABLE publish_jobs ADD COLUMN github_username TEXT"),
                ("visibility", "ALTER TABLE publish_jobs ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'"),
                ("worker_id", "ALTER TABLE publish_jobs ADD COLUMN worker_id TEXT"),
                ("lease_expires_at", "ALTER TABLE publish_jobs ADD COLUMN lease_expires_at TEXT"),
            ):
                if col not in pub_cols:
                    conn.execute(ddl)

            oauth_cols = conn.execute("PRAGMA table_info(oauth_states)").fetchall()
            for col in oauth_cols:
                if col["name"] == "user_id" and col["notnull"] == 1:
                    conn.executescript(
                        "DROP TABLE IF EXISTS oauth_states;"
                        "CREATE TABLE oauth_states (state TEXT PRIMARY KEY, user_id TEXT REFERENCES users(user_id), provider TEXT NOT NULL, expires_at TEXT NOT NULL, consumed_at TEXT, created_at TEXT NOT NULL);"
                    )
                    break

    @contextmanager
    def connect(self) -> Iterator[Any]:
        if self.is_postgres:
            import psycopg
            from psycopg.rows import dict_row

            dsn = (self.database_url or "").strip()
            if dsn.startswith("postgresql+psycopg://"):
                dsn = "postgresql://" + dsn[len("postgresql+psycopg://"):]
            elif dsn.startswith("postgres://"):
                dsn = "postgresql://" + dsn[len("postgres://"):]
            conn = psycopg.connect(dsn, row_factory=dict_row)
            try:
                yield _PgConnectionWrapper(conn)
            finally:
                conn.close()
            return

        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 10000")
        try:
            yield conn
        finally:
            conn.close()


def build_database(settings: Settings) -> Database:
    """Build the configured Database adapter, failing closed in production without DATABASE_URL."""
    if settings.app_env == "production" and not settings.database_url:
        raise ConfigValidationError(
            "DATABASE_URL must be configured when DEVORA_ENV=production; SQLite fallback is disabled."
        )
    if settings.database_url:
        return Database(db_path=settings.db_path, database_url=settings.effective_database_url())
    return Database(db_path=settings.db_path)
