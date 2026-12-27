from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.api.security import require_auth
from app.core.config import Settings
from app.db.database import Database
from app.execution.judge import ExecutionEngine
from app.execution.models import (
    ExecutionLimits,
    ExecutionOutcome,
    ExecutionRequest,
    ExecutionVerdict,
    RuntimeDefinition,
    TestCaseResult,
)
from app.execution.provider import build_execution_provider
from app.execution.runtimes import UnsupportedLanguageError, get_runtime, list_runtimes

router = APIRouter(prefix="/v1", tags=["executions"])


class ExecutionStatusResponse(BaseModel):
    execution_id: str
    language: str
    mode: str
    status: str
    verdict: Optional[str] = None
    exit_code: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    compile_stdout: str = ""
    compile_stderr: str = ""
    compile_duration_ms: int = 0
    duration_ms: int = 0
    passed_count: int = 0
    total_count: int = 0
    provider: str = "docker"
    created_at: str
    updated_at: str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", Settings.from_env())


@router.get("/execution/runtimes", response_model=List[RuntimeDefinition])
def get_supported_runtimes() -> List[RuntimeDefinition]:
    return list_runtimes()


@router.post("/executions", response_model=ExecutionStatusResponse, status_code=status.HTTP_201_CREATED)
def submit_execution(
    req: ExecutionRequest,
    request: Request,
    user_id: str = Depends(require_auth),
) -> ExecutionStatusResponse:
    settings = _get_settings(request)
    if not settings.enable_public_execution:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Public code execution is disabled",
        )
    try:
        get_runtime(req.language)
    except UnsupportedLanguageError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    limits = ExecutionLimits(
        wall_time_seconds=settings.sandbox_timeout_seconds,
        memory_mb=settings.sandbox_memory_mb,
    )
    if len(req.source_code.encode("utf-8")) > limits.max_source_bytes:
        raise HTTPException(status_code=422, detail=f"Source code exceeds limit of {limits.max_source_bytes} bytes")
    if len(req.stdin.encode("utf-8")) > limits.max_input_bytes:
        raise HTTPException(status_code=422, detail=f"Input exceeds limit of {limits.max_input_bytes} bytes")

    execution_id = str(uuid.uuid4())
    now = _now_iso()

    with Database(settings.db_path).connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        active_count = conn.execute(
            "SELECT COUNT(*) FROM code_executions WHERE user_id = ? AND status IN ('queued', 'running')",
            (user_id,),
        ).fetchone()[0]
        if active_count >= settings.max_concurrent_runs_per_user:
            conn.execute("ROLLBACK")
            raise HTTPException(status_code=429, detail="Concurrent execution quota exceeded")

        conn.execute(
            """
            INSERT INTO code_executions (
                execution_id, user_id, language, mode, status, provider, request_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?)
            """,
            (execution_id, user_id, req.language, req.mode.value, settings.sandbox_provider, req.model_dump_json(), now, now),
        )
        conn.execute("COMMIT")

    return ExecutionStatusResponse(
        execution_id=execution_id,
        language=req.language,
        mode=req.mode.value,
        status="queued",
        provider=settings.sandbox_provider,
        created_at=now,
        updated_at=now,
    )


@router.get("/executions/{execution_id}", response_model=ExecutionStatusResponse)
def get_execution(
    execution_id: str,
    request: Request,
    user_id: str = Depends(require_auth),
) -> ExecutionStatusResponse:
    settings = _get_settings(request)
    with Database(settings.db_path).connect() as conn:
        row = conn.execute(
            "SELECT * FROM code_executions WHERE execution_id = ? AND user_id = ?",
            (execution_id, user_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Execution not found")
    return ExecutionStatusResponse(**dict(row))


@router.post("/executions/{execution_id}/cancel")
def cancel_execution(
    execution_id: str,
    request: Request,
    user_id: str = Depends(require_auth),
) -> dict:
    settings = _get_settings(request)
    with Database(settings.db_path).connect() as conn:
        cur = conn.execute(
            """
            UPDATE code_executions
            SET status = 'cancelled', verdict = 'CANCELLED', updated_at = ?
            WHERE execution_id = ? AND user_id = ? AND status IN ('queued', 'running')
            """,
            (_now_iso(), execution_id, user_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            row = conn.execute(
                "SELECT execution_id FROM code_executions WHERE execution_id = ? AND user_id = ?",
                (execution_id, user_id),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Execution not found")
    return {"execution_id": execution_id, "status": "cancelled"}


@router.get("/executions/{execution_id}/tests", response_model=List[TestCaseResult])
def get_execution_tests(
    execution_id: str,
    request: Request,
    user_id: str = Depends(require_auth),
) -> List[TestCaseResult]:
    settings = _get_settings(request)
    with Database(settings.db_path).connect() as conn:
        owner = conn.execute(
            "SELECT execution_id FROM code_executions WHERE execution_id = ? AND user_id = ?",
            (execution_id, user_id),
        ).fetchone()
        if owner is None:
            raise HTTPException(status_code=404, detail="Execution not found")

        rows = conn.execute(
            "SELECT * FROM code_execution_test_results WHERE execution_id = ?",
            (execution_id,),
        ).fetchall()

    results: List[TestCaseResult] = []
    for r in rows:
        is_hidden = bool(r["is_hidden"])
        results.append(
            TestCaseResult(
                case_id=r["case_id"],
                passed=bool(r["passed"]),
                verdict=ExecutionVerdict(r["verdict"]),
                is_hidden=is_hidden,
                stdout=None if is_hidden else r["stdout"],
                stderr=None if is_hidden else r["stderr"],
                expected_output=None if is_hidden else r["expected_output"],
                exit_code=r["exit_code"],
                duration_ms=r["duration_ms"],
            )
        )
    return results
