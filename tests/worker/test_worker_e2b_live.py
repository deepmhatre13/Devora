from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.db.database import Database
from app.domain.models import ExitClass
from app.services.artifacts import ArtifactService
from app.services.sandbox_e2b import E2BSandboxExecutor
from app.workers.runner import RunWorker

SANDBOX_API_KEY = os.getenv("SANDBOX_API_KEY", "").strip()


def _e2b_ready() -> bool:
    if not SANDBOX_API_KEY:
        return False
    try:
        import e2b  # noqa: F401
        return True
    except ImportError:
        return False


pytestmark = pytest.mark.skipif(not _e2b_ready(), reason="SANDBOX_API_KEY or e2b package not available")


def test_worker_process_one_with_live_e2b(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (user_id, email, created_at) VALUES (?, ?, ?)",
            ("u1", "u1@example.com", "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO runs (run_id, user_id, request_text, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("run-e2b-w1", "u1", "print hello", "queued", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )

    executor = E2BSandboxExecutor(api_key=SANDBOX_API_KEY)
    artifacts = ArtifactService(db, artifacts_root=tmp_path / "artifacts")
    worker = RunWorker(db, worker_id="worker-e2b-test", lease_seconds=60)

    def handler(run):
        res = executor.execute({"main.py": b"print('worker-e2b-ok')\n"}, "main.py")
        assert res.exit_class == ExitClass.OK
        assert "worker-e2b-ok" in res.stdout
        sealed = artifacts.seal_artifact(run["run_id"], {"main.py": b"print('worker-e2b-ok')\n"})
        recovered = artifacts.load_and_verify(sealed.storage_path, sealed.manifest_sha256)
        assert recovered == {"main.py": b"print('worker-e2b-ok')\n"}
        return "waiting_approval", None

    claimed_id = worker.process_one(handler)
    assert claimed_id == "run-e2b-w1"
    with db.connect() as conn:
        row = conn.execute("SELECT status FROM runs WHERE run_id = ?", ("run-e2b-w1",)).fetchone()
    assert row[0] == "waiting_approval"
