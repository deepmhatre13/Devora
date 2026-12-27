from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from pydantic import BaseModel

from app.db.database import Database
from app.domain.models import ExitClass


class ApprovalPolicyError(ValueError):
    """Raised when an execution is not eligible for approval."""


class ApprovalConflictError(ValueError):
    """Raised on hash/execution/nonce mismatch, replay, expiry, or concurrent decision."""


class ApprovalRecord(BaseModel):
    approval_id: str
    run_id: str
    execution_id: str
    artifact_manifest_sha256: str
    user_id: Optional[str] = None
    nonce: str
    status: Literal["pending", "approved", "rejected", "expired"]
    expires_at: str
    decided_at: Optional[str] = None
    created_at: str


class ApprovalService:
    """Manages hash-bound, atomic compare-and-set human approvals."""

    def __init__(self, db: Database):
        self.db = db

    def create_approval(
        self,
        run_id: str,
        execution_id: str,
        exit_class: ExitClass,
        artifact_manifest_sha256: str,
        user_id: Optional[str] = None,
        ttl_seconds: int = 3600,
    ) -> ApprovalRecord:
        if exit_class != ExitClass.OK:
            raise ApprovalPolicyError(
                f"Cannot create approval for non-OK execution ({exit_class.value})"
            )

        now = datetime.now(timezone.utc)
        approval_id = str(uuid.uuid4())
        nonce = secrets.token_urlsafe(24)
        created_at = now.isoformat()
        expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()

        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO approvals (
                    approval_id, run_id, execution_id, artifact_manifest_sha256,
                    user_id, nonce, status, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    approval_id,
                    run_id,
                    execution_id,
                    artifact_manifest_sha256,
                    user_id,
                    nonce,
                    expires_at,
                    created_at,
                ),
            )
            self._emit_audit(
                conn,
                run_id=run_id,
                user_id=user_id,
                event_type="approval.created",
                payload={
                    "approval_id": approval_id,
                    "execution_id": execution_id,
                    "artifact_manifest_sha256": artifact_manifest_sha256,
                },
            )
            conn.execute("COMMIT")

        return ApprovalRecord(
            approval_id=approval_id,
            run_id=run_id,
            execution_id=execution_id,
            artifact_manifest_sha256=artifact_manifest_sha256,
            user_id=user_id,
            nonce=nonce,
            status="pending",
            expires_at=expires_at,
            created_at=created_at,
        )

    def decide(
        self,
        approval_id: str,
        decision: Literal["approved", "rejected"],
        artifact_manifest_sha256: str,
        execution_id: str,
        nonce: str,
        repo_name: str = "",
        user_id: Optional[str] = None,
    ) -> ApprovalRecord:
        now_iso = datetime.now(timezone.utc).isoformat()

        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                UPDATE approvals
                SET status = ?, decided_at = ?
                WHERE approval_id = ?
                  AND status = 'pending'
                  AND artifact_manifest_sha256 = ?
                  AND execution_id = ?
                  AND nonce = ?
                  AND expires_at > ?
                """,
                (
                    decision,
                    now_iso,
                    approval_id,
                    artifact_manifest_sha256,
                    execution_id,
                    nonce,
                    now_iso,
                ),
            )

            if cur.rowcount != 1:
                row = conn.execute(
                    "SELECT run_id, status FROM approvals WHERE approval_id = ?",
                    (approval_id,),
                ).fetchone()
                run_id = row["run_id"] if row else None
                self._emit_audit(
                    conn,
                    run_id=run_id,
                    user_id=user_id,
                    event_type="approval.conflict",
                    payload={
                        "approval_id": approval_id,
                        "attempted_decision": decision,
                        "current_status": row["status"] if row else "not_found",
                    },
                )
                conn.execute("COMMIT")
                raise ApprovalConflictError(
                    "Approval decision rejected: invalid hash, execution_id, nonce, expired, or already decided"
                )

            row = conn.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
            self._emit_audit(
                conn,
                run_id=row["run_id"],
                user_id=user_id,
                event_type=f"approval.{decision}",
                payload={
                    "approval_id": approval_id,
                    "artifact_manifest_sha256": artifact_manifest_sha256,
                },
            )

            if decision == "approved":
                conn.execute(
                    """
                    INSERT INTO publish_jobs (
                        job_id, run_id, approval_id, artifact_manifest_sha256,
                        repo_name, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        str(uuid.uuid4()),
                        row["run_id"],
                        approval_id,
                        artifact_manifest_sha256,
                        repo_name or f"devora-{row['run_id'][:8]}",
                        now_iso,
                        now_iso,
                    ),
                )

            conn.execute("COMMIT")
            return ApprovalRecord(**dict(row))

    @staticmethod
    def _emit_audit(conn, run_id: Optional[str], user_id: Optional[str], event_type: str, payload: dict) -> None:
        conn.execute(
            """
            INSERT INTO audit_events (event_id, run_id, user_id, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                run_id,
                user_id,
                event_type,
                json.dumps(payload, separators=(",", ":")),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
