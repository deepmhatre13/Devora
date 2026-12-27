from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import threading
from types import SimpleNamespace

from app.db.database import Database
from app.domain.models import ExitClass
from app.services.sandbox_e2b import E2BSandboxExecutor
from app.workers.runner import RunWorker


def _seed_queued_run(db: Database, run_id: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, email, created_at) VALUES (?, ?, ?)",
            ("u1", "u1@example.com", now),
        )
        conn.execute(
            "INSERT INTO runs (run_id, user_id, request_text, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, "u1", "test req", "queued", now, now),
        )


def test_worker_e2b_failure_scenarios(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    worker = RunWorker(db, worker_id="w-fail", lease_seconds=60)

    # 1. Non-zero exit / runtime exception
    _seed_queued_run(db, "run-nonzero")
    sbx_err = SimpleNamespace(
        files=SimpleNamespace(write=lambda *_: None),
        commands=SimpleNamespace(run=lambda *_, **__: SimpleNamespace(exit_code=1, stdout="", stderr="ZeroDivisionError")),
        kill=lambda: None,
    )
    exec_err = E2BSandboxExecutor(api_key="k", sandbox_factory=lambda **_: sbx_err)
    worker.process_one(lambda r: ("failed", "NONZERO_EXIT") if exec_err.execute({"main.py": b"1/0"}, "main.py").exit_class == ExitClass.NONZERO_EXIT else ("waiting_approval", None))
    with db.connect() as conn:
        assert conn.execute("SELECT status, terminal_reason FROM runs WHERE run_id = ?", ("run-nonzero",)).fetchone()[:] == ("failed", "NONZERO_EXIT")

    # 2. Timeout
    _seed_queued_run(db, "run-timeout")
    def _raise_timeout(*_, **__):
        raise TimeoutError("timed out")
    sbx_to = SimpleNamespace(
        files=SimpleNamespace(write=lambda *_: None),
        commands=SimpleNamespace(run=_raise_timeout),
        kill=lambda: None,
    )
    exec_to = E2BSandboxExecutor(api_key="k", sandbox_factory=lambda **_: sbx_to)
    worker.process_one(lambda r: ("failed", "TIMEOUT") if exec_to.execute({"main.py": b"while True: pass"}, "main.py").exit_class == ExitClass.TIMEOUT else ("waiting_approval", None))
    with db.connect() as conn:
        assert conn.execute("SELECT status, terminal_reason FROM runs WHERE run_id = ?", ("run-timeout",)).fetchone()[:] == ("failed", "TIMEOUT")

    # 3. Provider unavailable
    _seed_queued_run(db, "run-unavail")
    exec_unavail = E2BSandboxExecutor(api_key="k", sandbox_factory=lambda **_: (_ for _ in ()).throw(ConnectionError("E2B down")))
    worker.process_one(lambda r: ("failed", "DOCKER_ERROR") if exec_unavail.execute({"main.py": b"print(1)"}, "main.py").exit_class == ExitClass.DOCKER_ERROR else ("waiting_approval", None))
    with db.connect() as conn:
        assert conn.execute("SELECT status, terminal_reason FROM runs WHERE run_id = ?", ("run-unavail",)).fetchone()[:] == ("failed", "DOCKER_ERROR")


def test_worker_lease_expiration_prevents_stale_commit(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-lease")
    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    w2 = RunWorker(db, worker_id="w2", lease_seconds=60)

    def _w1_slow_handler(run):
        # Simulate lease expiration & w2 reclaiming the run while w1 is still running
        past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
        with db.connect() as conn:
            conn.execute("UPDATE runs SET lease_expires_at = ? WHERE run_id = ?", (past, run["run_id"]))
        reclaimed = w2.claim_next_run()
        assert reclaimed is not None and reclaimed["worker_id"] == "w2"
        return "waiting_approval", None

    w1.process_one(_w1_slow_handler)
    with db.connect() as conn:
        row = conn.execute("SELECT status, worker_id FROM runs WHERE run_id = ?", ("run-lease",)).fetchone()
    # w1 lost its lease to w2, so w1 must NOT overwrite status to waiting_approval
    assert row[1] == "w2"
    assert row[0] == "running"


def test_worker_heartbeat_and_cancellation(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    w2 = RunWorker(db, worker_id="w2", lease_seconds=60)

    # Empty queue returns None
    assert w1.process_one(lambda r: ("waiting_approval", None)) is None

    # Cancelled run is never claimed
    _seed_queued_run(db, "run-cancelled")
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'cancelled' WHERE run_id = 'run-cancelled'")
    assert w1.claim_next_run() is None

    # Heartbeat renews own lease, but w2 cannot renew w1's lease
    _seed_queued_run(db, "run-hb")
    claimed = w1.claim_next_run()
    assert claimed is not None
    gen = claimed["execution_generation"]
    assert w1.heartbeat("run-hb", execution_generation=gen) is True
    assert w2.heartbeat("run-hb", execution_generation=gen) is False


def test_concurrent_claim_and_completed_run_exclusion(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-race")

    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    w2 = RunWorker(db, worker_id="w2", lease_seconds=60)

    barrier = threading.Barrier(2)
    claimed_by: list[str] = []
    lock = threading.Lock()

    def _try_claim(w: RunWorker):
        barrier.wait()
        res = w.claim_next_run()
        if res is not None:
            with lock:
                claimed_by.append(w.worker_id)

    t1 = threading.Thread(target=_try_claim, args=(w1,))
    t2 = threading.Thread(target=_try_claim, args=(w2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(claimed_by) == 1

    # Completed run cannot be claimed again
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'waiting_approval' WHERE run_id = 'run-race'")
    assert w1.claim_next_run() is None
    assert w2.claim_next_run() is None


def test_lease_loss_during_active_execution_calls_kill(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-active-loss")

    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    w2 = RunWorker(db, worker_id="w2", lease_seconds=60)

    started = threading.Event()
    resume = threading.Event()
    killed = {"count": 0}

    def _run_cmd(*_, **__):
        started.set()
        resume.wait(timeout=5)
        return SimpleNamespace(exit_code=0, stdout="done", stderr="")

    sbx = SimpleNamespace(
        files=SimpleNamespace(write=lambda *_: None),
        commands=SimpleNamespace(run=_run_cmd),
        kill=lambda: killed.__setitem__("count", killed["count"] + 1),
    )
    executor = E2BSandboxExecutor(api_key="k", sandbox_factory=lambda **_: sbx)

    def _w1_handler(run):
        res = executor.execute({"main.py": b"print(1)"}, "main.py")
        assert res.exit_class == ExitClass.OK
        return "waiting_approval", None

    t1 = threading.Thread(target=w1.process_one, args=(_w1_handler,))
    t1.start()
    assert started.wait(timeout=5)

    # Expire w1's lease and let w2 reclaim
    past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE runs SET lease_expires_at = ? WHERE run_id = 'run-active-loss'", (past,))
    reclaimed = w2.claim_next_run()
    assert reclaimed is not None and reclaimed["worker_id"] == "w2"

    resume.set()
    t1.join(timeout=5)

    assert killed["count"] == 1
    with db.connect() as conn:
        row = conn.execute("SELECT status, worker_id FROM runs WHERE run_id = 'run-active-loss'").fetchone()
    assert row[0] == "running"
    assert row[1] == "w2"


def test_execution_generation_increments_and_fences_stale_worker(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-gen")

    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    w2 = RunWorker(db, worker_id="w2", lease_seconds=60)

    c1 = w1.claim_next_run()
    assert c1 is not None
    assert c1["execution_generation"] == 1

    past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE runs SET lease_expires_at = ? WHERE run_id = 'run-gen'", (past,))

    c2 = w2.claim_next_run()
    assert c2 is not None
    assert c2["execution_generation"] == 2

    # Stale generation 1 cannot renew or finish
    assert w1.heartbeat("run-gen", execution_generation=1) is False
    w1.finish_run("run-gen", "waiting_approval", execution_generation=1)
    with db.connect() as conn:
        row = conn.execute("SELECT status, worker_id, execution_generation FROM runs WHERE run_id = 'run-gen'").fetchone()
    assert row[:] == ("running", "w2", 2)

    # Expired lease cannot heartbeat or finish_run
    with db.connect() as conn:
        conn.execute("UPDATE runs SET lease_expires_at = ? WHERE run_id = 'run-gen'", (past,))
    assert w2.heartbeat("run-gen", execution_generation=2) is False
    assert w2.finish_run("run-gen", "waiting_approval", execution_generation=2) is False


def test_release_lease_fenced_and_cancellation_check(tmp_path: Path):
    import pytest

    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-rel")

    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    w2 = RunWorker(db, worker_id="w2", lease_seconds=60)

    c1 = w1.claim_next_run()
    assert c1 is not None and c1["execution_generation"] == 1
    assert w1.is_cancelled("run-rel") is False

    with pytest.raises(ValueError, match="execution_generation"):
        w1.release_lease("run-rel", execution_generation=0)

    # Expire w1's lease and let w2 reclaim (gen 2)
    past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE runs SET lease_expires_at = ? WHERE run_id = 'run-rel'", (past,))
    c2 = w2.claim_next_run()
    assert c2 is not None and c2["execution_generation"] == 2

    # Stale w1 (gen 1) cannot release w2's lease (gen 2)
    assert w1.release_lease("run-rel", execution_generation=1) is False
    # w2 (gen 2) can release its own lease
    assert w2.release_lease("run-rel", execution_generation=2) is True

    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'cancelled' WHERE run_id = 'run-rel'")
    assert w2.is_cancelled("run-rel") is True
    assert w2.release_lease("run-rel", execution_generation=2) is False


def test_release_rejects_expired_and_null_lease(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-exp-rel")
    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    c1 = w1.claim_next_run()
    assert c1 is not None
    gen = c1["execution_generation"]

    # Expired lease cannot be released
    past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    with db.connect() as conn:
        conn.execute("UPDATE runs SET lease_expires_at = ? WHERE run_id = 'run-exp-rel'", (past,))
    assert w1.release_lease("run-exp-rel", execution_generation=gen) is False

    # NULL lease cannot be released
    with db.connect() as conn:
        conn.execute("UPDATE runs SET lease_expires_at = NULL WHERE run_id = 'run-exp-rel'")
    assert w1.release_lease("run-exp-rel", execution_generation=gen) is False


def test_finish_rejects_cancelled_run_and_race(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-cfin")
    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    c1 = w1.claim_next_run()
    assert c1 is not None
    gen = c1["execution_generation"]

    # Cancelled run cannot be finalized as waiting_approval
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'cancelled' WHERE run_id = 'run-cfin'")
    assert w1.finish_run("run-cfin", "waiting_approval", execution_generation=gen) is False
    with db.connect() as conn:
        assert conn.execute("SELECT status FROM runs WHERE run_id = 'run-cfin'").fetchone()[0] == "cancelled"

    # Race: handler is running, external cancellation occurs before finish_run
    _seed_queued_run(db, "run-crace")
    entered = threading.Event()
    proceed = threading.Event()

    def _handler(_run):
        entered.set()
        proceed.wait(timeout=5)
        return "waiting_approval", None

    t = threading.Thread(target=w1.process_one, args=(_handler,))
    t.start()
    assert entered.wait(timeout=5)
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'cancelled' WHERE run_id = 'run-crace'")
    proceed.set()
    t.join(timeout=5)

    with db.connect() as conn:
        assert conn.execute("SELECT status FROM runs WHERE run_id = 'run-crace'").fetchone()[0] == "cancelled"


def test_finalization_wins_later_cancellation_cannot_overwrite(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-fwins")
    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)
    c1 = w1.claim_next_run()
    assert c1 is not None
    gen = c1["execution_generation"]

    assert w1.finish_run("run-fwins", "waiting_approval", execution_generation=gen) is True
    # Later cancellation attempt against terminal/waiting_approval run must not overwrite if guarded
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE runs SET status = 'cancelled' WHERE run_id = 'run-fwins' AND status IN ('queued', 'running')"
        )
        assert cur.rowcount == 0
        assert conn.execute("SELECT status FROM runs WHERE run_id = 'run-fwins'").fetchone()[0] == "waiting_approval"


def test_process_one_skips_handler_when_cancelled_before_execution(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    _seed_queued_run(db, "run-skip-h")
    w1 = RunWorker(db, worker_id="w1", lease_seconds=60)

    # Claim, then cancel before handler runs
    orig_claim = w1.claim_next_run

    def _claim_then_cancel():
        claimed = orig_claim()
        if claimed is not None:
            with db.connect() as conn:
                conn.execute("UPDATE runs SET status = 'cancelled' WHERE run_id = 'run-skip-h'")
        return claimed

    w1.claim_next_run = _claim_then_cancel
    handler_called = {"count": 0}

    def _handler(_run):
        handler_called["count"] += 1
        return "waiting_approval", None

    assert w1.process_one(_handler) == "run-skip-h"
    assert handler_called["count"] == 0
