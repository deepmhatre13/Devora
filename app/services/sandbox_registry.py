from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Optional

from app.db.database import Database


def ensure_sandbox_sessions_table(db: Database) -> None:
    """Idempotently ensure sandbox_sessions table exists."""
    with db.connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sandbox_sessions (
                sandbox_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                worker_id TEXT NOT NULL,
                execution_generation INTEGER NOT NULL DEFAULT 1,
                provider TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                cleanup_attempts INTEGER NOT NULL DEFAULT 0,
                cleanup_owner TEXT,
                cleanup_lease_expires_at TEXT,
                last_cleanup_error TEXT,
                created_at TEXT NOT NULL,
                cleaned_at TEXT
            )
            """
        )


def register_sandbox(
    db: Database,
    sandbox_id: str,
    run_id: str,
    worker_id: str,
    execution_generation: int,
    provider: str = "e2b",
) -> bool:
    if not execution_generation or execution_generation <= 0:
        raise ValueError("execution_generation must be a positive integer")
    ensure_sandbox_sessions_table(db)
    now = datetime.now(timezone.utc).isoformat()
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        valid = conn.execute(
            """
            SELECT 1 FROM runs
            WHERE run_id = ?
              AND worker_id = ?
              AND execution_generation = ?
              AND status = 'running'
              AND lease_expires_at IS NOT NULL
              AND lease_expires_at > ?
            """,
            (run_id, worker_id, execution_generation, now),
        ).fetchone()
        if valid is None:
            conn.execute("ROLLBACK")
            return False
        cur = conn.execute(
            """
            INSERT INTO sandbox_sessions (
                sandbox_id, run_id, worker_id, execution_generation, provider, status, created_at
            )
            VALUES (?, ?, ?, ?, ?, 'active', ?)
            ON CONFLICT DO NOTHING
            """,
            (sandbox_id, run_id, worker_id, execution_generation, provider, now),
        )
        conn.execute("COMMIT")
        return cur.rowcount == 1


def mark_sandbox_terminated(db: Database, sandbox_id: str) -> None:
    ensure_sandbox_sessions_table(db)
    now = datetime.now(timezone.utc).isoformat()
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE sandbox_sessions SET status = 'terminated', cleaned_at = ? WHERE sandbox_id = ?",
            (now, sandbox_id),
        )
        conn.execute("COMMIT")


def claim_next_orphan(
    db: Database,
    cleanup_worker_id: str,
    lease_seconds: int = 30,
    max_attempts: int = 3,
) -> Optional[str]:
    """Atomically claim one orphaned sandbox for cleanup; returns sandbox_id or None."""
    ensure_sandbox_sessions_table(db)
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    lease_exp = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT s.sandbox_id
            FROM sandbox_sessions s
            LEFT JOIN runs r ON r.run_id = s.run_id
            WHERE s.status IN ('active', 'cleanup_failed')
              AND s.cleanup_attempts < ?
              AND (s.cleanup_owner IS NULL OR s.cleanup_lease_expires_at < ?)
              AND (
                  r.run_id IS NULL
                  OR r.status != 'running'
                  OR r.worker_id != s.worker_id
                  OR (r.lease_expires_at IS NOT NULL AND r.lease_expires_at < ?)
              )
            LIMIT 1
            """,
            (max_attempts, now, now),
        ).fetchone()
        if row is None:
            conn.execute("ROLLBACK")
            return None
        sbx_id = row[0]
        cur = conn.execute(
            """
            UPDATE sandbox_sessions
            SET cleanup_owner = ?, cleanup_lease_expires_at = ?
            WHERE sandbox_id = ?
              AND (cleanup_owner IS NULL OR cleanup_lease_expires_at < ?)
            """,
            (cleanup_worker_id, lease_exp, sbx_id, now),
        )
        conn.execute("COMMIT")
        return sbx_id if cur.rowcount == 1 else None


def cleanup_orphaned_sandboxes(
    db: Database,
    terminator: Callable[[str], None],
    max_attempts: int = 3,
) -> Dict[str, int]:
    """
    Find active/failed-cleanup sandboxes whose run lease is no longer valid,
    terminate them via `terminator(sandbox_id)`, and persist outcomes.
    Never terminates a sandbox belonging to a valid active lease.
    """
    ensure_sandbox_sessions_table(db)
    now = datetime.now(timezone.utc).isoformat()
    stats = {"checked": 0, "terminated": 0, "failed": 0}

    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT s.sandbox_id, s.run_id, s.worker_id
            FROM sandbox_sessions s
            LEFT JOIN runs r ON r.run_id = s.run_id
            WHERE s.status IN ('active', 'cleanup_failed')
              AND s.cleanup_attempts < ?
              AND (
                  r.run_id IS NULL
                  OR r.status != 'running'
                  OR r.worker_id != s.worker_id
                  OR (r.lease_expires_at IS NOT NULL AND r.lease_expires_at < ?)
              )
            """,
            (max_attempts, now),
        ).fetchall()

    for row in rows:
        sbx_id = row[0]
        stats["checked"] += 1
        try:
            terminator(sbx_id)
            mark_sandbox_terminated(db, sbx_id)
            stats["terminated"] += 1
        except Exception as exc:
            stats["failed"] += 1
            with db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE sandbox_sessions
                    SET status = 'cleanup_failed',
                        cleanup_attempts = cleanup_attempts + 1,
                        last_cleanup_error = ?
                    WHERE sandbox_id = ?
                    """,
                    (f"{exc.__class__.__name__}: {exc}"[:500], sbx_id),
                )
                conn.execute("COMMIT")
    return stats
