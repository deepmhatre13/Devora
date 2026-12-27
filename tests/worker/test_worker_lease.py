from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.api.security import create_user_with_api_key
from app.db.database import Database
from app.workers.runner import RunWorker


def _seed_run(db: Database, user_id: str, run_id: str = "run-1") -> None:
    now = datetime.now(timezone.utc).isoformat()
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO runs (run_id, user_id, request_text, status, created_at, updated_at)
            VALUES (?, ?, 'build cli', 'queued', ?, ?)
            """,
            (run_id, user_id, now, now),
        )
        conn.execute("COMMIT")


def test_two_workers_never_claim_same_run(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    user_id, _ = create_user_with_api_key(db, "w@example.com")
    _seed_run(db, user_id, "run-1")

    w1 = RunWorker(db, worker_id="w1")
    w2 = RunWorker(db, worker_id="w2")

    c1 = w1.claim_next_run()
    c2 = w2.claim_next_run()

    assert c1 is not None
    assert c1["run_id"] == "run-1"
    assert c2 is None


def test_expired_lease_reclaimed_after_crash(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    user_id, _ = create_user_with_api_key(db, "crash@example.com")
    _seed_run(db, user_id, "run-crash")

    w1 = RunWorker(db, worker_id="w1", lease_seconds=1)
    claimed = w1.claim_next_run()
    assert claimed is not None

    # Simulate w1 crash by backdating lease_expires_at
    past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE runs SET lease_expires_at = ? WHERE run_id = 'run-crash'", (past,))
        conn.execute("COMMIT")

    w2 = RunWorker(db, worker_id="w2")
    reclaimed = w2.claim_next_run()
    assert reclaimed is not None
    assert reclaimed["worker_id"] == "w2"

    w2.finish_run("run-crash", "waiting_approval", execution_generation=reclaimed["execution_generation"])
    with db.connect() as conn:
        row = conn.execute("SELECT status, lease_expires_at FROM runs WHERE run_id = 'run-crash'").fetchone()
        assert row["status"] == "waiting_approval"
        assert row["lease_expires_at"] is None


def test_worker_process_one_catches_unexpected_exception(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    user_id, _ = create_user_with_api_key(db, "exc@example.com")
    _seed_run(db, user_id, "run-exc")

    worker = RunWorker(db, worker_id="w-exc")

    def _boom(_run):
        raise RuntimeError("unexpected boom")

    claimed = worker.process_one(_boom)
    assert claimed == "run-exc"

    with db.connect() as conn:
        row = conn.execute("SELECT status, terminal_reason FROM runs WHERE run_id = 'run-exc'").fetchone()
        assert row["status"] == "failed"
        assert "WORKER_ERROR: RuntimeError" in row["terminal_reason"]
