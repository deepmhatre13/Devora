from __future__ import annotations

import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import List

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.security import create_user_with_api_key
from app.core.config import Settings
from app.db.database import build_database
from app.domain.models import ExecutionResult, ExitClass
from app.execution.models import ExecutionOutcome, ExecutionVerdict
from app.execution.worker import ExecutionWorker
from app.services.approval import ApprovalService
from tests.execution.test_execution_platform import FakeExecutionProvider

PG_URL = os.getenv("DEVORA_TEST_POSTGRES_URL", "")

pytestmark = pytest.mark.skipif(
    not PG_URL,
    reason="DEVORA_TEST_POSTGRES_URL not set",
)


def _pg_settings(tmp_path) -> Settings:
    return Settings(
        app_env="production",
        db_path=str(tmp_path / "never_created.db"),
        database_url=PG_URL,
        artifacts_dir=str(tmp_path / "artifacts"),
        enable_public_execution=True,
        max_concurrent_runs_per_user=10,
    )


def test_postgres_auth_and_oauth_state_workflow(tmp_path) -> None:
    settings = _pg_settings(tmp_path)
    db = build_database(settings)
    assert db.is_postgres is True
    app = create_app(settings)
    client = TestClient(app)

    assert client.get("/readyz").status_code == 200
    assert not (tmp_path / "never_created.db").exists()

    user_id, api_key = create_user_with_api_key(db, f"auth_{uuid.uuid4().hex[:8]}@example.com")
    assert user_id
    assert api_key

    # OAuth state creation & consumption
    state = f"st-{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO oauth_states (state, user_id, provider, expires_at, created_at) VALUES (?, ?, 'github', ?, ?)",
            (state, user_id, now, now),
        )
        conn.execute("UPDATE oauth_states SET consumed_at = ? WHERE state = ?", (now, state))
        conn.commit()
        row = conn.execute("SELECT consumed_at FROM oauth_states WHERE state = ?", (state,)).fetchone()
        assert row is not None and row["consumed_at"] == now


def test_postgres_runs_approvals_and_publish_jobs_workflow(tmp_path) -> None:
    settings = _pg_settings(tmp_path)
    db = build_database(settings)
    user_id, _ = create_user_with_api_key(db, f"run_{uuid.uuid4().hex[:8]}@example.com")

    run_id = str(uuid.uuid4())
    exec_id = str(uuid.uuid4())
    sha = "a" * 64
    now = datetime.now(timezone.utc).isoformat()

    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO runs (
                run_id, user_id, request_text, status, created_at, updated_at
            ) VALUES (?, ?, 'build cli', 'waiting_approval', ?, ?)
            """,
            (run_id, user_id, now, now),
        )
        conn.commit()

    approval_svc = ApprovalService(db)
    approval = approval_svc.create_approval(
        run_id=run_id, artifact_manifest_sha256=sha, execution_id=exec_id, exit_class=ExitClass.OK
    )
    approved = approval_svc.decide(
        approval_id=approval.approval_id,
        decision="approved",
        artifact_manifest_sha256=sha,
        execution_id=exec_id,
        nonce=approval.nonce,
        user_id=user_id,
    )
    assert approved.status == "approved"

    with db.connect() as conn:
        job = conn.execute("SELECT status FROM publish_jobs WHERE run_id = ?", (run_id,)).fetchone()
        assert job is not None and job["status"] == "pending"


def test_postgres_execution_lifecycle_cancellation_and_lease_reclaim(tmp_path) -> None:
    settings = _pg_settings(tmp_path)
    db = build_database(settings)
    app = create_app(settings)
    client = TestClient(app)
    _, api_key = create_user_with_api_key(db, f"exec_{uuid.uuid4().hex[:8]}@example.com")

    # 1. Enqueue + Concurrent claim + Fencing
    sub = client.post(
        "/v1/executions",
        headers={"x-api-key": api_key},
        json={"language": "python312", "source_code": "print('pg')"},
    )
    assert sub.status_code == 201
    exec_id = sub.json()["execution_id"]

    provider = FakeExecutionProvider(
        responses=[ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=5, stdout="pg\n")]
    )
    w1 = ExecutionWorker(settings, provider=provider, worker_id="pg-w1")
    w2 = ExecutionWorker(settings, provider=provider, worker_id="pg-w2")

    barrier = threading.Barrier(2)
    claimed_ids: List[str | None] = []
    lock = threading.Lock()

    def _claim(w: ExecutionWorker) -> None:
        barrier.wait(timeout=5)
        c = w.claim_next_execution()
        with lock:
            claimed_ids.append(c["execution_id"] if c else None)

    t1 = threading.Thread(target=_claim, args=(w1,))
    t2 = threading.Thread(target=_claim, args=(w2,))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)
    assert claimed_ids.count(exec_id) == 1
    assert claimed_ids.count(None) == 1

    # Simulate lease expiration and reclaim by w2
    expired_at = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE code_executions SET lease_expires_at = ? WHERE execution_id = ?", (expired_at, exec_id))
        conn.commit()

    reclaimed = w2.claim_next_execution()
    assert reclaimed is not None and reclaimed["execution_id"] == exec_id
    assert int(reclaimed["execution_generation"]) == 3

    outcome = ExecutionOutcome(execution_id=exec_id, verdict=ExecutionVerdict.ACCEPTED, stdout="pg\n")
    assert w1.finish_execution(exec_id, 2, outcome) is False  # stale generation rejected
    assert w2.finish_execution(exec_id, 3, outcome) is True   # current generation commits

    # 2. Cancellation
    sub2 = client.post(
        "/v1/executions",
        headers={"x-api-key": api_key},
        json={"language": "python312", "source_code": "print('cancel')"},
    )
    assert sub2.status_code == 201
    exec_id2 = sub2.json()["execution_id"]
    assert client.post(f"/v1/executions/{exec_id2}/cancel", headers={"x-api-key": api_key}).status_code == 200
    assert w1.is_cancelled(exec_id2) is True
