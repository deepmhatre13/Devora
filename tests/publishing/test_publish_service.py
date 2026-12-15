from pathlib import Path
from typing import Dict

import pytest

from app.db.database import Database
from app.domain.models import ExitClass
from app.services.approval import ApprovalService
from app.services.artifacts import ArtifactService, ArtifactTamperError
from app.services.publishing import PublishError, PublishService, deterministic_repo_name


class FakeGitHubClient:
    def __init__(self, fail_on_commit_once: bool = False):
        self.repos: Dict[str, Dict[str, bytes]] = {}
        self.fail_on_commit_once = fail_on_commit_once

    def ensure_private_repo(self, owner: str, repo_name: str) -> str:
        key = f"{owner}/{repo_name}"
        self.repos.setdefault(key, {})
        return f"https://github.com/{key}"

    def commit_tree(self, owner: str, repo_name: str, files: Dict[str, bytes], message: str) -> str:
        if self.fail_on_commit_once:
            self.fail_on_commit_once = False
            raise RuntimeError("Injected transient commit failure")
        key = f"{owner}/{repo_name}"
        self.repos[key] = dict(files)
        return "deadbeef1234"


def _seed_approved_job(tmp_path: Path, files: Dict[str, bytes]):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    artifacts = ArtifactService(db, artifacts_root=tmp_path / "artifacts")
    approvals = ApprovalService(db)

    sealed = artifacts.seal_artifact("run-pub-1", files)
    rec = approvals.create_approval(
        run_id="run-pub-1",
        execution_id="exec-1",
        exit_class=ExitClass.OK,
        artifact_manifest_sha256=sealed.manifest_sha256,
    )
    repo_name = deterministic_repo_name("my-app", "run-pub-1")
    approvals.decide(
        rec.approval_id,
        "approved",
        sealed.manifest_sha256,
        "exec-1",
        rec.nonce,
        repo_name=repo_name,
    )
    with db.connect() as conn:
        job_id = conn.execute("SELECT job_id FROM publish_jobs WHERE run_id = 'run-pub-1'").fetchone()[0]
    return db, artifacts, sealed, job_id


def test_publish_fault_and_idempotent_retry(tmp_path: Path):
    db, artifacts, _, job_id = _seed_approved_job(
        tmp_path, {"main.py": b"print('hi')\n", "README.md": b"# App\n"}
    )
    gh = FakeGitHubClient(fail_on_commit_once=True)
    svc = PublishService(db, artifacts, gh, pinned_owner="devora-bot")

    # First attempt fails during commit
    with pytest.raises(PublishError, match="Injected transient commit failure"):
        svc.publish_job(job_id)

    # Retry succeeds idempotently
    res = svc.publish_job(job_id)
    assert res.status == "done"
    assert res.repo_url.startswith("https://github.com/devora-bot/my-app-")

    # Second call is a no-op returning same result
    res2 = svc.publish_job(job_id)
    assert res2.repo_url == res.repo_url


def test_publish_refuses_tampered_artifact(tmp_path: Path):
    db, artifacts, sealed, job_id = _seed_approved_job(
        tmp_path, {"main.py": b"print('hi')\n", "README.md": b"# App\n"}
    )
    (Path(sealed.storage_path) / "main.py").write_bytes(b"print('evil')\n")

    gh = FakeGitHubClient()
    svc = PublishService(db, artifacts, gh, pinned_owner="devora-bot")
    with pytest.raises(ArtifactTamperError):
        svc.publish_job(job_id)
