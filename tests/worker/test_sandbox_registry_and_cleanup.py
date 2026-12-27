from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import threading

from app.db.database import Database
from app.services.sandbox_registry import (
    claim_next_orphan,
    cleanup_orphaned_sandboxes,
    mark_sandbox_terminated,
    register_sandbox,
)


def _seed_run(db: Database, run_id: str, status: str, worker_id: str, lease_offset_sec: int, execution_generation: int = 1) -> None:
    now = datetime.now(timezone.utc)
    lease = (now + timedelta(seconds=lease_offset_sec)).isoformat()
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, email, created_at) VALUES (?, ?, ?)",
            ("u1", "u1@example.com", now.isoformat()),
        )
        conn.execute(
            "INSERT INTO runs (run_id, user_id, request_text, status, worker_id, lease_expires_at, execution_generation, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, "u1", "req", status, worker_id, lease, execution_generation, now.isoformat(), now.isoformat()),
        )


def test_orphan_cleanup_skips_valid_active_lease_and_cleans_expired(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()

    # Valid active lease -> must NOT be terminated
    _seed_run(db, "run-valid", "running", "w1", lease_offset_sec=60)
    assert register_sandbox(db, "sbx-valid", "run-valid", "w1", execution_generation=1, provider="e2b") is True

    # Expired lease -> register_sandbox rejects stale/expired lease; insert directly to test orphan cleanup
    _seed_run(db, "run-expired", "running", "w1", lease_offset_sec=-30)
    assert register_sandbox(db, "sbx-expired", "run-expired", "w1", execution_generation=1, provider="e2b") is False
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO sandbox_sessions (sandbox_id, run_id, worker_id, execution_generation, provider, status, created_at) VALUES (?, ?, ?, ?, ?, 'active', ?)",
            ("sbx-expired", "run-expired", "w1", 1, "e2b", datetime.now(timezone.utc).isoformat()),
        )

    terminated_ids: list[str] = []
    stats = cleanup_orphaned_sandboxes(db, terminator=lambda sid: terminated_ids.append(sid))
    assert stats == {"checked": 1, "terminated": 1, "failed": 0}
    assert terminated_ids == ["sbx-expired"]


def test_orphan_cleanup_retries_bounded_on_failure(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_run(db, "run-fail", "running", "w1", lease_offset_sec=60)
    assert register_sandbox(db, "sbx-fail", "run-fail", "w1", execution_generation=1, provider="e2b") is True
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'failed' WHERE run_id = 'run-fail'")

    def _always_fail(sid: str) -> None:
        raise RuntimeError("E2B API down")

    for _ in range(3):
        res = cleanup_orphaned_sandboxes(db, terminator=_always_fail, max_attempts=2)
    # After 2 failures, 3rd call checks 0
    assert res == {"checked": 0, "terminated": 0, "failed": 0}

    with db.connect() as conn:
        row = conn.execute(
            "SELECT status, cleanup_attempts, last_cleanup_error FROM sandbox_sessions WHERE sandbox_id = 'sbx-fail'"
        ).fetchone()
    assert row[0] == "cleanup_failed"
    assert row[1] == 2
    assert "RuntimeError" in row[2]


def test_concurrent_cleanup_claim_only_one_wins(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_run(db, "run-c", "running", "w1", lease_offset_sec=60)
    assert register_sandbox(db, "sbx-c", "run-c", "w1", execution_generation=1, provider="e2b") is True
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'failed' WHERE run_id = 'run-c'")

    barrier = threading.Barrier(2)
    claimed: list[str] = []
    lock = threading.Lock()

    def _claim(cid: str):
        barrier.wait()
        sid = claim_next_orphan(db, cid)
        if sid is not None:
            with lock:
                claimed.append(cid)

    t1 = threading.Thread(target=_claim, args=("c1",))
    t2 = threading.Thread(target=_claim, args=("c2",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert len(claimed) == 1


def test_cleanup_crash_recovery_reclaims_expired_cleanup_lease(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_run(db, "run-crash", "running", "w1", lease_offset_sec=60, execution_generation=2)
    assert register_sandbox(db, "sbx-crash", "run-crash", "w1", execution_generation=2, provider="e2b") is True
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'failed' WHERE run_id = 'run-crash'")

    # c1 claims orphan and "crashes" before terminating
    assert claim_next_orphan(db, "c1", lease_seconds=30) == "sbx-crash"
    assert claim_next_orphan(db, "c2", lease_seconds=30) is None

    # Expire c1's cleanup lease
    past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE sandbox_sessions SET cleanup_lease_expires_at = ? WHERE sandbox_id = 'sbx-crash'", (past,))

    # c2 reclaims the expired cleanup lease
    assert claim_next_orphan(db, "c2", lease_seconds=30) == "sbx-crash"
