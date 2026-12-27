"""Add code_executions and code_execution_test_results tables.

Revision ID: 0002_execution_platform
Revises: 0001_initial_schema
Create Date: 2026-12-25 15:40:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_execution_platform"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "code_executions",
        sa.Column("execution_id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("language", sa.String(), nullable=False),
        sa.Column("mode", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("verdict", sa.String(), nullable=True),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("stdout", sa.Text(), nullable=False, server_default=""),
        sa.Column("stderr", sa.Text(), nullable=False, server_default=""),
        sa.Column("compile_stdout", sa.Text(), nullable=False, server_default=""),
        sa.Column("compile_stderr", sa.Text(), nullable=False, server_default=""),
        sa.Column("compile_duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("passed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider", sa.String(), nullable=False, server_default="docker"),
        sa.Column("request_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("worker_id", sa.String(), nullable=True),
        sa.Column("lease_expires_at", sa.String(), nullable=True),
        sa.Column("execution_generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
    )
    op.create_index("idx_code_executions_user", "code_executions", ["user_id", "created_at"])

    op.create_table(
        "code_execution_test_results",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("execution_id", sa.String(), sa.ForeignKey("code_executions.execution_id"), nullable=False),
        sa.Column("case_id", sa.String(), nullable=False),
        sa.Column("passed", sa.Integer(), nullable=False),
        sa.Column("verdict", sa.String(), nullable=False),
        sa.Column("is_hidden", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stdout", sa.Text(), nullable=True),
        sa.Column("stderr", sa.Text(), nullable=True),
        sa.Column("expected_output", sa.Text(), nullable=True),
        sa.Column("exit_code", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("idx_code_exec_tests_exec", "code_execution_test_results", ["execution_id"])


def downgrade() -> None:
    op.drop_index("idx_code_exec_tests_exec", table_name="code_execution_test_results")
    op.drop_table("code_execution_test_results")
    op.drop_index("idx_code_executions_user", table_name="code_executions")
    op.drop_table("code_executions")
