"""Create executions and model_calls tables (0004_executions_model_calls).

Revision ID: 0004_executions_model_calls
Revises: 0003_sync_users_and_publish_jobs
Create Date: 2026-12-30 15:20:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_executions_model_calls"
down_revision = "0003_sync_users_and_publish_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "executions",
        sa.Column("execution_id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("artifact_manifest_sha256", sa.String(), nullable=False),
        sa.Column("exit_class", sa.String(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_index("idx_executions_run_id", "executions", ["run_id"])

    op.create_table(
        "model_calls",
        sa.Column("call_id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("model_id", sa.String(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_index("idx_model_calls_run_id", "model_calls", ["run_id"])


def downgrade() -> None:
    op.drop_index("idx_model_calls_run_id", table_name="model_calls")
    op.drop_table("model_calls")
    op.drop_index("idx_executions_run_id", table_name="executions")
    op.drop_table("executions")
