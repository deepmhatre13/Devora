from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from app.db.database import Database, build_database


class RunWorker:
    """DB-leased background worker that claims queued or expired-lease runs atomically."""

    def __init__(
        self,
        db: Database,
        worker_id: Optional[str] = None,
        lease_seconds: int = 60,
    ):
        self.db = db
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        self.lease_seconds = lease_seconds

    def claim_next_run(self) -> Optional[dict]:
        """Atomically claim one queued run or a running run whose lease has expired."""
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        lease_until = (now + timedelta(seconds=self.lease_seconds)).isoformat()

        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT run_id FROM runs
                WHERE status = 'queued'
                   OR (status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?)
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (now_iso,),
            ).fetchone()

            if row is None:
                conn.execute("COMMIT")
                return None

            run_id = row["run_id"]
            cur = conn.execute(
                """
                UPDATE runs
                SET status = 'running',
                    worker_id = ?,
                    lease_expires_at = ?,
                    execution_generation = execution_generation + 1,
                    updated_at = ?
                WHERE run_id = ?
                  AND (status = 'queued' OR (status = 'running' AND lease_expires_at <= ?))
                """,
                (self.worker_id, lease_until, now_iso, run_id, now_iso),
            )
            if cur.rowcount != 1:
                conn.execute("COMMIT")
                return None

            claimed = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            conn.execute("COMMIT")
            return dict(claimed)

    def heartbeat(self, run_id: str, execution_generation: int) -> bool:
        """Extend the lease for a run currently owned by this worker and execution_generation."""
        if not execution_generation or execution_generation <= 0:
            raise ValueError("execution_generation must be a positive integer")
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        lease_until = (now + timedelta(seconds=self.lease_seconds)).isoformat()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                UPDATE runs
                SET lease_expires_at = ?, updated_at = ?
                WHERE run_id = ?
                  AND worker_id = ?
                  AND status = 'running'
                  AND execution_generation = ?
                  AND lease_expires_at IS NOT NULL
                  AND lease_expires_at > ?
                """,
                (lease_until, now_iso, run_id, self.worker_id, execution_generation, now_iso),
            )
            conn.execute("COMMIT")
            return cur.rowcount == 1

    def release_lease(self, run_id: str, execution_generation: int, target_status: str = "queued") -> bool:
        """Release an active claimed lease, fenced by worker_id, execution_generation, and unexpired lease."""
        if not execution_generation or execution_generation <= 0:
            raise ValueError("execution_generation must be a positive integer")
        if target_status not in ("queued", "cancelled"):
            raise ValueError(f"Unsupported release target_status: {target_status!r}")
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                UPDATE runs
                SET status = ?, worker_id = NULL, lease_expires_at = NULL, updated_at = ?
                WHERE run_id = ?
                  AND worker_id = ?
                  AND execution_generation = ?
                  AND status = 'running'
                  AND lease_expires_at IS NOT NULL
                  AND lease_expires_at > ?
                """,
                (target_status, now_iso, run_id, self.worker_id, execution_generation, now_iso),
            )
            conn.execute("COMMIT")
            return cur.rowcount == 1

    def is_cancelled(self, run_id: str) -> bool:
        """Return True if the run has been marked cancelled."""
        with self.db.connect() as conn:
            row = conn.execute("SELECT status FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            return row is not None and row["status"] == "cancelled"

    def finish_run(
        self,
        run_id: str,
        new_status: str,
        terminal_reason: Optional[str] = None,
        execution_generation: Optional[int] = None,
    ) -> bool:
        """Transition a claimed run to waiting_approval, completed, or failed, fenced by execution_generation."""
        if not execution_generation or execution_generation <= 0:
            raise ValueError("execution_generation must be a positive integer")
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                UPDATE runs
                SET status = ?, terminal_reason = ?, lease_expires_at = NULL, updated_at = ?
                WHERE run_id = ?
                  AND worker_id = ?
                  AND execution_generation = ?
                  AND status = 'running'
                  AND lease_expires_at IS NOT NULL
                  AND lease_expires_at > ?
                """,
                (new_status, terminal_reason, now_iso, run_id, self.worker_id, execution_generation, now_iso),
            )
            conn.execute("COMMIT")
            return cur.rowcount == 1

    def process_one(self, handler: Callable[[dict], tuple[str, Optional[str]]]) -> Optional[str]:
        """Claim and process a single run using handler(run) -> (new_status, terminal_reason)."""
        run = self.claim_next_run()
        if run is None:
            return None

        stop_hb = threading.Event()
        hb_interval = max(1.0, self.lease_seconds / 4.0)

        def _heartbeat_loop():
            while not stop_hb.wait(hb_interval):
                if not self.heartbeat(run["run_id"], execution_generation=run["execution_generation"]):
                    break

        hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
        hb_thread.start()
        try:
            if self.is_cancelled(run["run_id"]):
                return run["run_id"]
            new_status, reason = handler(run)
        except Exception as exc:
            import logging
            logging.getLogger("devora.worker").exception("Run %s failed: %s", run["run_id"], exc)
            new_status, reason = "failed", f"WORKER_ERROR: {type(exc).__name__}"
        finally:
            stop_hb.set()
            hb_thread.join(timeout=1.0)
        committed = self.finish_run(run["run_id"], new_status, reason, execution_generation=run["execution_generation"])
        if not committed:
            import logging
            logging.getLogger("devora.worker").warning(
                "Run %s finalization rejected (lost ownership or cancelled, gen=%s)",
                run["run_id"],
                run["execution_generation"],
            )
        return run["run_id"]


def build_worker_handler(
    db: Database,
    settings,
    gateway,
    sandbox,
    artifacts,
    approvals,
) -> Callable[[dict], tuple[str, Optional[str]]]:
    """Construct the production run handler backed by DevoraPipeline."""
    from app.agents.generate_graph import DevoraPipeline
    from app.agents.state import GenerateState

    pipeline = DevoraPipeline(
        gateway=gateway,
        sandbox=sandbox,
        artifacts=artifacts,
        approvals=approvals,
        known_secrets=settings.secret_values(),
    )

    def _handle(run: dict) -> tuple[str, Optional[str]]:
        if not run.get("run_id") or not run.get("user_id") or not run.get("request_text"):
            return ("failed", "INVALID_RUN_RECORD")

        initial_state = GenerateState(
            run_id=run["run_id"],
            user_id=run["user_id"],
            request=run["request_text"],
        )
        t0 = time.monotonic_ns()
        final_state = pipeline.run(initial_state)
        duration_ms = (time.monotonic_ns() - t0) // 1_000_000

        if final_state.execution_id and final_state.last_exit_class is not None:
            now_iso = datetime.now(timezone.utc).isoformat()
            with db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT INTO executions (
                        execution_id, run_id, artifact_manifest_sha256,
                        exit_class, duration_ms, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        final_state.execution_id,
                        final_state.run_id,
                        final_state.artifact_manifest_sha256 or "",
                        final_state.last_exit_class.value,
                        duration_ms,
                        now_iso,
                    ),
                )
                conn.execute("COMMIT")

        if final_state.terminal_reason == "READY_FOR_APPROVAL" and final_state.approval_id:
            return ("waiting_approval", None)
        return ("failed", final_state.terminal_reason or "PIPELINE_FAILED")

    return _handle


def process_pending_publish(db: Database, settings, artifacts, github_client=None) -> Optional[str]:
    """Claim and execute one confirmed pending publish_jobs row using the run owner's GitHub OAuth token."""
    from app.services.publishing import PublishService, PyGithubClient
    from app.services.token_crypto import TokenCrypto, TokenCryptoError

    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT pj.job_id, pj.run_id, pj.integration_id, r.user_id AS run_owner_id
            FROM publish_jobs pj
            JOIN runs r ON r.run_id = pj.run_id
            WHERE pj.status = 'pending' AND pj.integration_id IS NOT NULL
            ORDER BY pj.created_at ASC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            conn.execute("COMMIT")
            return None
        now_iso = datetime.now(timezone.utc).isoformat()
        cur = conn.execute(
            "UPDATE publish_jobs SET status = 'in_progress', updated_at = ? WHERE job_id = ? AND status = 'pending'",
            (now_iso, row["job_id"]),
        )
        conn.execute("COMMIT")
        if cur.rowcount != 1:
            return None

    job_id = str(row["job_id"])

    def _fail_job(msg: str) -> str:
        now = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE publish_jobs SET status = 'failed', error = ?, updated_at = ? WHERE job_id = ?",
                (msg[:500], now, job_id),
            )
            conn.execute("COMMIT")
        return job_id

    with db.connect() as conn:
        integ = conn.execute(
            """
            SELECT id, user_id, github_username, encrypted_access_token, revoked_at
            FROM user_integrations
            WHERE id = ? AND user_id = ? AND provider = 'github' AND revoked_at IS NULL
            """,
            (row["integration_id"], row["run_owner_id"]),
        ).fetchone()

    if integ is None:
        return _fail_job("Selected GitHub integration is missing, revoked, or not owned by run owner")

    try:
        crypto = TokenCrypto(
            settings.github_token_encryption_key.get_secret_value()
            if settings.github_token_encryption_key
            else None
        )
        user_token = crypto.decrypt(integ["encrypted_access_token"])
    except TokenCryptoError as exc:
        return _fail_job(f"Token decryption failed: {exc}")

    client = github_client or PyGithubClient(user_token)
    svc = PublishService(
        db=db,
        artifacts=artifacts,
        github_client=client,
        pinned_owner=str(integ["github_username"]),
        known_secrets=settings.secret_values(),
    )
    try:
        svc.publish_job(job_id)
    except Exception as exc:
        import logging
        logging.getLogger("devora.worker").exception("Publish job %s failed: %s", job_id, exc)
    finally:
        user_token = ""
    return job_id


if __name__ == "__main__":
    import logging
    import signal
    import time
    from app.core.config import Settings
    from app.core.models import create_model_gateway
    from app.services.approval import ApprovalService
    from app.services.artifacts import ArtifactService
    from app.services.sandbox_e2b import build_sandbox_executor

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    running = True

    def _stop(_signum, _frame):
        global running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    cfg = Settings.from_env()
    db = build_database(cfg)
    db.init_schema()

    gateway = create_model_gateway(cfg)
    sandbox = build_sandbox_executor(cfg)
    from app.services.storage import build_artifact_storage

    artifacts = ArtifactService(db, artifacts_root=cfg.artifacts_dir, storage=build_artifact_storage(cfg))
    approvals = ApprovalService(db)
    handler = build_worker_handler(db, cfg, gateway, sandbox, artifacts, approvals)

    worker = RunWorker(db)
    while running:
        try:
            claimed_id = worker.process_one(handler)
            pub_id = process_pending_publish(db, cfg, artifacts)
            if claimed_id is None and pub_id is None:
                time.sleep(1.0)
        except Exception as exc:
            logging.getLogger("devora.worker").warning("Worker loop error: %s", exc)
            time.sleep(1.0)
