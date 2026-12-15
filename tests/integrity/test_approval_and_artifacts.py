from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.db.database import Database
from app.domain.models import ExitClass
from app.services.approval import (
    ApprovalConflictError,
    ApprovalPolicyError,
    ApprovalService,
)
from app.services.artifacts import ArtifactService, ArtifactTamperError
from app.services.secrets import scan_content


def _setup(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    artifacts = ArtifactService(db, artifacts_root=tmp_path / "artifacts")
    approvals = ApprovalService(db)
    return db, artifacts, approvals


def test_seal_and_detect_tamper(tmp_path: Path):
    _, artifacts, _ = _setup(tmp_path)
    sealed = artifacts.seal_artifact(
        "run-1",
        {"main.py": b"print('hello')\n", "README.md": b"# Hello\n"},
    )
    loaded = artifacts.load_and_verify(sealed.storage_path, sealed.manifest_sha256)
    assert loaded["main.py"] == b"print('hello')\n"

    # Mutate sealed file on disk
    (Path(sealed.storage_path) / "main.py").write_bytes(b"print('tampered')\n")
    with pytest.raises(ArtifactTamperError, match="manifest mismatch"):
        artifacts.load_and_verify(sealed.storage_path, sealed.manifest_sha256)


def test_approval_policy_rejects_nonzero_exit(tmp_path: Path):
    _, _, approvals = _setup(tmp_path)
    with pytest.raises(ApprovalPolicyError):
        approvals.create_approval(
            run_id="run-1",
            execution_id="exec-1",
            exit_class=ExitClass.NONZERO_EXIT,
            artifact_manifest_sha256="abc123",
        )


def test_approval_mismatch_and_replay(tmp_path: Path):
    _, _, approvals = _setup(tmp_path)
    rec = approvals.create_approval(
        run_id="run-1",
        execution_id="exec-1",
        exit_class=ExitClass.OK,
        artifact_manifest_sha256="hash-1",
    )

    # Wrong hash
    with pytest.raises(ApprovalConflictError):
        approvals.decide(rec.approval_id, "approved", "wrong-hash", "exec-1", rec.nonce)

    # Wrong nonce
    with pytest.raises(ApprovalConflictError):
        approvals.decide(rec.approval_id, "approved", "hash-1", "exec-1", "wrong-nonce")

    # Valid approve
    decided = approvals.decide(rec.approval_id, "approved", "hash-1", "exec-1", rec.nonce)
    assert decided.status == "approved"

    # Replay
    with pytest.raises(ApprovalConflictError):
        approvals.decide(rec.approval_id, "approved", "hash-1", "exec-1", rec.nonce)


def test_concurrent_double_approve_exactly_one_wins(tmp_path: Path):
    db, _, approvals = _setup(tmp_path)
    rec = approvals.create_approval(
        run_id="run-race",
        execution_id="exec-race",
        exit_class=ExitClass.OK,
        artifact_manifest_sha256="hash-race",
    )

    def _try_approve(_i: int) -> bool:
        try:
            approvals.decide(rec.approval_id, "approved", "hash-race", "exec-race", rec.nonce)
            return True
        except ApprovalConflictError:
            return False

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(_try_approve, range(20)))

    assert results.count(True) == 1
    assert results.count(False) == 19

    with db.connect() as conn:
        jobs = conn.execute("SELECT COUNT(*) FROM publish_jobs WHERE run_id = 'run-race'").fetchone()[0]
        assert jobs == 1


def test_secret_scanner_blocks_readme_and_exact_secrets():
    files = {
        "main.py": b"print('ok')\n",
        "README.md": b"Use token ghp_1234567890abcdefghij123456 to auth.\n",
    }
    findings = scan_content(
        files,
        extra_texts={"stdout": "leaked_sentinel_value_999"},
        known_secrets=["leaked_sentinel_value_999"],
    )
    types = {f.finding_type for f in findings}
    assert "github_classic_token" in types
    assert "configured_secret_leak" in types
