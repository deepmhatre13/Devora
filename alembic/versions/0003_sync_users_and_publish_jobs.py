"""Sync users and publish_jobs columns for PostgreSQL.

Revision ID: 0003_sync_users_and_publish_jobs
Revises: 0002_execution_platform
Create Date: 2026-12-27 23:05:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_sync_users_and_publish_jobs"
down_revision = "0002_execution_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)

    user_cols = {c["name"] for c in insp.get_columns("users")}
    if "name" in user_cols:
        op.alter_column("users", "name", nullable=True, server_default="")
    for col_name, col_type, default in (
        ("full_name", sa.String(), ""),
        ("password_hash", sa.String(), ""),
        ("status", sa.String(), "active"),
        ("updated_at", sa.String(), ""),
    ):
        if col_name not in user_cols:
            op.add_column("users", sa.Column(col_name, col_type, nullable=False, server_default=default))

    pub_cols = {c["name"] for c in insp.get_columns("publish_jobs")}
    if "user_id" in pub_cols:
        op.alter_column("publish_jobs", "user_id", nullable=True)
    for col_name, col_type, nullable, default in (
        ("approval_id", sa.String(), True, None),
        ("artifact_manifest_sha256", sa.String(), True, None),
        ("repo_name", sa.String(), True, None),
        ("error", sa.Text(), True, None),
        ("updated_at", sa.String(), True, None),
        ("mode", sa.String(), False, "new_repo"),
        ("repo_full_name", sa.String(), True, None),
        ("base_branch", sa.String(), True, None),
        ("target_subdir", sa.String(), True, None),
        ("branch_name", sa.String(), True, None),
        ("pr_url", sa.String(), True, None),
        ("pr_number", sa.Integer(), True, None),
        ("integration_id", sa.String(), True, None),
        ("github_username", sa.String(), True, None),
        ("visibility", sa.String(), False, "private"),
        ("worker_id", sa.String(), True, None),
        ("lease_expires_at", sa.String(), True, None),
    ):
        if col_name not in pub_cols:
            kwargs = {"nullable": nullable}
            if default is not None:
                kwargs["server_default"] = default
            op.add_column("publish_jobs", sa.Column(col_name, col_type, **kwargs))

    existing_tables = set(insp.get_table_names())
    if "api_keys" not in existing_tables:
        op.create_table(
            "api_keys",
            sa.Column("key_id", sa.String(), primary_key=True),
            sa.Column("user_id", sa.String(), sa.ForeignKey("users.user_id"), nullable=False),
            sa.Column("key_hash", sa.String(), nullable=False, unique=True),
            sa.Column("revoked", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.String(), nullable=False),
        )
    if "user_integrations" not in existing_tables:
        op.create_table(
            "user_integrations",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("user_id", sa.String(), sa.ForeignKey("users.user_id"), nullable=False),
            sa.Column("provider", sa.String(), nullable=False),
            sa.Column("provider_user_id", sa.String(), nullable=False),
            sa.Column("github_username", sa.String(), nullable=False),
            sa.Column("encrypted_access_token", sa.Text(), nullable=False),
            sa.Column("scopes", sa.String(), nullable=True),
            sa.Column("connected_at", sa.String(), nullable=False),
            sa.Column("updated_at", sa.String(), nullable=False),
            sa.Column("revoked_at", sa.String(), nullable=True),
        )
    if "oauth_states" not in existing_tables:
        op.create_table(
            "oauth_states",
            sa.Column("state", sa.String(), primary_key=True),
            sa.Column("user_id", sa.String(), sa.ForeignKey("users.user_id"), nullable=True),
            sa.Column("provider", sa.String(), nullable=False),
            sa.Column("expires_at", sa.String(), nullable=False),
            sa.Column("consumed_at", sa.String(), nullable=True),
            sa.Column("created_at", sa.String(), nullable=False),
        )
    if "auth_rate_limits" not in existing_tables:
        op.create_table(
            "auth_rate_limits",
            sa.Column("ip", sa.String(), nullable=False),
            sa.Column("attempted_at", sa.Float(), nullable=False),
        )
    if "audit_events" not in existing_tables:
        op.create_table(
            "audit_events",
            sa.Column("event_id", sa.String(), primary_key=True),
            sa.Column("run_id", sa.String(), nullable=True),
            sa.Column("user_id", sa.String(), nullable=True),
            sa.Column("event_type", sa.String(), nullable=False),
            sa.Column("payload_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.String(), nullable=False),
        )
    if "artifact_versions" not in existing_tables:
        op.create_table(
            "artifact_versions",
            sa.Column("artifact_id", sa.String(), primary_key=True),
            sa.Column("run_id", sa.String(), nullable=False),
            sa.Column("manifest_sha256", sa.String(), nullable=False),
            sa.Column("files_json", sa.Text(), nullable=False),
            sa.Column("storage_path", sa.String(), nullable=False),
            sa.Column("created_at", sa.String(), nullable=False),
        )

    run_cols = {c["name"] for c in insp.get_columns("runs")}
    for col_name, col_type, nullable, default in (
        ("request_text", sa.Text(), True, None),
        ("execution_generation", sa.Integer(), False, "0"),
        ("terminal_reason", sa.Text(), True, None),
    ):
        if col_name not in run_cols:
            kwargs = {"nullable": nullable}
            if default is not None:
                kwargs["server_default"] = default
            op.add_column("runs", sa.Column(col_name, col_type, **kwargs))

    app_cols = {c["name"] for c in insp.get_columns("approvals")}
    if "user_id" in app_cols:
        op.alter_column("approvals", "user_id", nullable=True)
    if "artifact_sha256" in app_cols:
        op.alter_column("approvals", "artifact_sha256", nullable=True)
    for col_name, col_type, nullable, default in (
        ("execution_id", sa.String(), True, None),
        ("artifact_manifest_sha256", sa.String(), True, None),
        ("expires_at", sa.String(), True, None),
        ("decided_at", sa.String(), True, None),
    ):
        if col_name not in app_cols:
            op.add_column("approvals", sa.Column(col_name, col_type, nullable=nullable))


def downgrade() -> None:
    for col_name in (
        "lease_expires_at", "worker_id", "visibility", "github_username",
        "integration_id", "pr_number", "pr_url", "branch_name",
        "target_subdir", "base_branch", "repo_full_name", "mode",
    ):
        op.drop_column("publish_jobs", col_name)
    for col_name in ("updated_at", "status", "password_hash", "full_name"):
        op.drop_column("users", col_name)
