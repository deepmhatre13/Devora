from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from app.core.config import Settings
from app.db.database import build_database
from app.execution.judge import ExecutionEngine
from app.execution.models import ExecutionLimits, ExecutionOutcome, ExecutionRequest, ExecutionVerdict
from app.execution.provider import ExecutionProvider, build_execution_provider

logger = logging.getLogger("devora.execution.worker")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _lease_until_iso(lease_seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)).isoformat()


class ExecutionWorker:
    """Database-leased worker for isolated code execution and judging."""

    def __init__(
        self,
        settings: Settings,
        provider: Optional[ExecutionProvider] = None,
        worker_id: Optional[str] = None,
        lease_seconds: int = 60,
    ) -> None:
        self.settings = settings
        self.db = build_database(settings)
        self.provider = provider or build_execution_provider(settings)
        self.engine = ExecutionEngine(self.provider)
        self.worker_id = worker_id or f"exec-worker-{uuid.uuid4().hex[:8]}"
        self.lease_seconds = lease_seconds

    def claim_next_execution(self) -> Optional[Dict[str, Any]]:
        now = _now_iso()
        lease_until = _lease_until_iso(self.lease_seconds)
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT execution_id, execution_generation
                FROM code_executions
                WHERE status = 'queued'
                   OR (status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?)
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (now,),
            ).fetchone()
            if row is None:
                conn.execute("COMMIT")
                return None

            execution_id = row["execution_id"]
            cur = conn.execute(
                """
                UPDATE code_executions
                SET status = 'running',
                    worker_id = ?,
                    lease_expires_at = ?,
                    execution_generation = execution_generation + 1,
                    updated_at = ?
                WHERE execution_id = ?
                  AND execution_generation = ?
                  AND (status = 'queued' OR (status = 'running' AND lease_expires_at < ?))
                """,
                (self.worker_id, lease_until, now, execution_id, row["execution_generation"], now),
            )
            if cur.rowcount == 0:
                conn.execute("COMMIT")
                return None

            claimed = conn.execute(
                "SELECT * FROM code_executions WHERE execution_id = ?",
                (execution_id,),
            ).fetchone()
            conn.execute("COMMIT")
            return dict(claimed) if claimed else None

    def heartbeat(self, execution_id: str, execution_generation: int) -> bool:
        if execution_generation <= 0:
            raise ValueError("execution_generation must be positive")
        now = _now_iso()
        lease_until = _lease_until_iso(self.lease_seconds)
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE code_executions
                SET lease_expires_at = ?, updated_at = ?
                WHERE execution_id = ?
                  AND worker_id = ?
                  AND execution_generation = ?
                  AND status = 'running'
                  AND lease_expires_at IS NOT NULL
                  AND lease_expires_at > ?
                """,
                (lease_until, now, execution_id, self.worker_id, execution_generation, now),
            )
            conn.commit()
            return cur.rowcount > 0

    def is_cancelled(self, execution_id: str) -> bool:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT status FROM code_executions WHERE execution_id = ?",
                (execution_id,),
            ).fetchone()
            return bool(row and row["status"] == "cancelled")

    def finish_execution(
        self,
        execution_id: str,
        execution_generation: int,
        outcome: ExecutionOutcome,
    ) -> bool:
        if execution_generation <= 0:
            raise ValueError("execution_generation must be positive")
        now = _now_iso()
        final_status = "cancelled" if outcome.verdict == ExecutionVerdict.CANCELLED else "completed"
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                UPDATE code_executions
                SET status = ?,
                    verdict = ?,
                    exit_code = ?,
                    stdout = ?,
                    stderr = ?,
                    compile_stdout = ?,
                    compile_stderr = ?,
                    compile_duration_ms = ?,
                    duration_ms = ?,
                    passed_count = ?,
                    total_count = ?,
                    lease_expires_at = NULL,
                    updated_at = ?
                WHERE execution_id = ?
                  AND worker_id = ?
                  AND execution_generation = ?
                  AND status = 'running'
                  AND lease_expires_at IS NOT NULL
                  AND lease_expires_at > ?
                """,
                (
                    final_status,
                    outcome.verdict.value,
                    outcome.exit_code,
                    outcome.stdout,
                    outcome.stderr,
                    outcome.compile_stdout,
                    outcome.compile_stderr,
                    outcome.compile_duration_ms,
                    outcome.duration_ms,
                    outcome.passed_count,
                    outcome.total_count,
                    now,
                    execution_id,
                    self.worker_id,
                    execution_generation,
                    now,
                ),
            )
            if cur.rowcount == 0:
                conn.execute("ROLLBACK")
                return False

            for tc in outcome.test_results:
                conn.execute(
                    """
                    INSERT INTO code_execution_test_results (
                        id, execution_id, case_id, passed, verdict, is_hidden,
                        stdout, stderr, expected_output, exit_code, duration_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        execution_id,
                        tc.case_id,
                        1 if tc.passed else 0,
                        tc.verdict.value,
                        1 if tc.is_hidden else 0,
                        None if tc.is_hidden else tc.stdout,
                        None if tc.is_hidden else tc.stderr,
                        None if tc.is_hidden else tc.expected_output,
                        tc.exit_code,
                        tc.duration_ms,
                    ),
                )
            conn.execute("COMMIT")
            return True

    def process_one(self) -> Optional[str]:
        claimed = self.claim_next_execution()
        if claimed is None:
            return None

        execution_id = claimed["execution_id"]
        generation = int(claimed["execution_generation"])

        if self.is_cancelled(execution_id):
            return execution_id

        req = ExecutionRequest.model_validate_json(claimed["request_json"])
        outcome = self.engine.execute_request(
            request=req,
            execution_id=execution_id,
            execution_generation=generation,
            limits=ExecutionLimits(
                wall_time_seconds=self.settings.sandbox_timeout_seconds,
                memory_mb=self.settings.sandbox_memory_mb,
            ),
            is_cancelled=lambda: self.is_cancelled(execution_id),
        )
        committed = self.finish_execution(execution_id, generation, outcome)
        if not committed:
            logger.warning(
                "Execution %s (gen=%s) lost ownership or was cancelled before finalization",
                execution_id,
                generation,
            )
        return execution_id
