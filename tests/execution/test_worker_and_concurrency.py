from __future__ import annotations

import threading
from typing import List

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.security import create_user_with_api_key
from app.core.config import Settings
from app.db.database import Database
from app.domain.models import ExecutionResult, ExitClass
from app.execution.models import ExecutionOutcome, ExecutionRequest, ExecutionVerdict
from app.execution.worker import ExecutionWorker
from tests.execution.test_execution_platform import FakeExecutionProvider


def test_two_execution_workers_never_claim_same_execution(tmp_path) -> None:
    db_path = str(tmp_path / "exec_race.db")
    Database(db_path).init_schema()
    settings = Settings(db_path=db_path, artifacts_dir=str(tmp_path / "artifacts"))
    user_id, _ = create_user_with_api_key(Database(db_path), "race@example.com")

    req = ExecutionRequest(language="python312", source_code="print(1)")
    with Database(db_path).connect() as conn:
        conn.execute(
            """
            INSERT INTO code_executions (
                execution_id, user_id, language, mode, status, provider, request_json, created_at, updated_at
            ) VALUES ('exec-race-1', ?, 'python312', 'run', 'queued', 'fake', ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
            """,
            (user_id, req.model_dump_json()),
        )
        conn.commit()

    w1 = ExecutionWorker(settings, provider=FakeExecutionProvider([]), worker_id="w1")
    w2 = ExecutionWorker(settings, provider=FakeExecutionProvider([]), worker_id="w2")

    barrier = threading.Barrier(2)
    claimed: List[str | None] = []
    lock = threading.Lock()

    def _claim(worker: ExecutionWorker) -> None:
        barrier.wait(timeout=5)
        res = worker.claim_next_execution()
        with lock:
            claimed.append(res["execution_id"] if res else None)

    t1 = threading.Thread(target=_claim, args=(w1,))
    t2 = threading.Thread(target=_claim, args=(w2,))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert claimed.count("exec-race-1") == 1
    assert claimed.count(None) == 1


def test_stale_generation_cannot_finalize_execution(tmp_path) -> None:
    db_path = str(tmp_path / "exec_stale.db")
    Database(db_path).init_schema()
    settings = Settings(db_path=db_path, artifacts_dir=str(tmp_path / "artifacts"))
    user_id, _ = create_user_with_api_key(Database(db_path), "stale@example.com")

    req = ExecutionRequest(language="python312", source_code="print(1)")
    with Database(db_path).connect() as conn:
        conn.execute(
            """
            INSERT INTO code_executions (
                execution_id, user_id, language, mode, status, provider, request_json, created_at, updated_at
            ) VALUES ('exec-stale-1', ?, 'python312', 'run', 'queued', 'fake', ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
            """,
            (user_id, req.model_dump_json()),
        )
        conn.commit()

    w1 = ExecutionWorker(settings, provider=FakeExecutionProvider([]), worker_id="w1")
    claimed = w1.claim_next_execution()
    assert claimed is not None
    gen = int(claimed["execution_generation"])
    assert gen == 2

    # Stale generation (gen - 1) must be rejected
    outcome = ExecutionOutcome(execution_id="exec-stale-1", verdict=ExecutionVerdict.ACCEPTED, stdout="1\n")
    assert w1.finish_execution("exec-stale-1", gen - 1, outcome) is False
    # Current generation succeeds
    assert w1.finish_execution("exec-stale-1", gen, outcome) is True


def test_concurrent_api_submissions_enforce_per_user_quota(tmp_path) -> None:
    db_path = str(tmp_path / "exec_quota.db")
    Database(db_path).init_schema()
    settings = Settings(db_path=db_path, artifacts_dir=str(tmp_path / "artifacts"), max_concurrent_runs_per_user=1, enable_public_execution=True)
    app = create_app(settings)
    client = TestClient(app)
    _, token = create_user_with_api_key(Database(db_path), "quota@example.com")

    barrier = threading.Barrier(2)
    statuses: List[int] = []
    lock = threading.Lock()

    def _submit() -> None:
        barrier.wait(timeout=5)
        res = client.post(
            "/v1/executions",
            headers={"x-api-key": token},
            json={"language": "python312", "source_code": "print(1)"},
        )
        with lock:
            statuses.append(res.status_code)

    t1 = threading.Thread(target=_submit)
    t2 = threading.Thread(target=_submit)
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert sorted(statuses) == [201, 429]
