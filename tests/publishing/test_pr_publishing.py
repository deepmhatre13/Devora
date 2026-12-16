from pathlib import Path
from typing import Dict, List

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.config import Settings
from app.domain.models import ExitClass
from app.services.approval import ApprovalService
from app.services.artifacts import ArtifactService, ArtifactTamperError
from app.services.publishing import PublishError, PublishService


class FakePRGitHubClient:
    def __init__(
        self,
        *,
        can_push: bool = True,
        branch_exists_val: bool = False,
        conflicts: List[str] | None = None,
    ):
        self.can_push = can_push
        self.branch_exists_val = branch_exists_val
        self.conflicts = conflicts or []
        self.calls: List[str] = []
        self.committed_files: Dict[str, bytes] = {}
        self.pr_title = ""
        self.pr_body = ""

    def get_repo_info(self, repo_full_name: str) -> dict:
        self.calls.append("get_repo_info")
        return {"full_name": repo_full_name, "default_branch": "main", "can_push": self.can_push}

    def branch_exists(self, repo_full_name: str, branch_name: str) -> bool:
        self.calls.append("branch_exists")
        return self.branch_exists_val

    def get_existing_paths(self, repo_full_name: str, base_branch: str, paths: List[str]) -> List[str]:
        self.calls.append("get_existing_paths")
        return [p for p in paths if p in self.conflicts]

    def create_branch_and_commit(
        self, repo_full_name: str, base_branch: str, branch_name: str, files: Dict[str, bytes], message: str
    ) -> str:
        self.calls.append("create_branch_and_commit")
        self.committed_files = dict(files)
        return "commit-sha-1"

    def open_pull_request(
        self, repo_full_name: str, branch_name: str, base_branch: str, title: str, body: str
    ) -> dict:
        self.calls.append("open_pull_request")
        self.pr_title = title
        self.pr_body = body
        return {"html_url": f"https://github.com/{repo_full_name}/pull/42", "number": 42}


def _setup_pr_job(tmp_path: Path, files: Dict[str, bytes], target_subdir: str = "tools/demo"):
    enc_key = Fernet.generate_key().decode()
    cfg = Settings(db_path=str(tmp_path / "devora.db"), artifacts_dir=str(tmp_path / "artifacts"), github_token_encryption_key=enc_key)
    app = create_app(cfg)
    client = TestClient(app)
    reg = client.post(
        "/v1/auth/register",
        json={"full_name": "Alice", "email": "alice@example.com", "password": "Password1", "confirm_password": "Password1"},
    )
    csrf = reg.json()["csrf_token"]
    user_id = reg.json()["user_id"]

    with app.state.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO user_integrations (id, user_id, provider, provider_user_id, github_username, encrypted_access_token, scopes, connected_at, updated_at) VALUES ('ig-1', ?, 'github', '1', 'alice-gh', 'enc', 'repo', '2026-01-01', '2026-01-01')",
            (user_id,),
        )
        conn.execute("COMMIT")

    run_id = client.post("/v1/runs", json={"request": "build cli"}, headers={"X-CSRF-Token": csrf}).json()["run_id"]
    artifacts = ArtifactService(app.state.db, artifacts_root=tmp_path / "artifacts")
    approvals = ApprovalService(app.state.db)
    sealed = artifacts.seal_artifact(run_id, files)
    rec = approvals.create_approval(run_id, "exec-1", ExitClass.OK, sealed.manifest_sha256)
    approvals.decide(rec.approval_id, "approved", sealed.manifest_sha256, "exec-1", rec.nonce)

    conf = client.post(
        f"/v1/runs/{run_id}/publish/confirm",
        json={
            "integration_id": "ig-1",
            "mode": "pull_request",
            "repo_full_name": "alice-gh/existing-repo",
            "target_subdir": target_subdir,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert conf.status_code == 200
    with app.state.db.connect() as conn:
        job_id = conn.execute("SELECT job_id FROM publish_jobs WHERE run_id = ?", (run_id,)).fetchone()[0]
    return app, client, csrf, artifacts, sealed, run_id, job_id


def test_pr_happy_path_and_idempotency(tmp_path: Path):
    app, _, _, artifacts, _, _, job_id = _setup_pr_job(
        tmp_path, {"main.py": b"print('hi')\n", "README.md": b"# Hi\n"}
    )
    gh = FakePRGitHubClient()
    svc = PublishService(app.state.db, artifacts, gh, pinned_owner="alice-gh")
    res = svc.publish_job(job_id)

    assert res.status == "done"
    assert res.pr_url == "https://github.com/alice-gh/existing-repo/pull/42"
    assert res.pr_number == 42
    assert "tools/demo/main.py" in gh.committed_files
    assert "human-approved" in gh.pr_body

    # Idempotent second call does not call GitHub
    gh.calls.clear()
    res2 = svc.publish_job(job_id)
    assert res2.pr_url == res.pr_url
    assert gh.calls == []


def test_pr_rejects_path_traversal_and_invalid_repo(tmp_path: Path):
    _, client, csrf, _, _, run_id, _ = _setup_pr_job(tmp_path, {"main.py": b"print(1)\n"})
    bad_path = client.post(
        f"/v1/runs/{run_id}/publish/confirm",
        json={"integration_id": "ig-1", "mode": "pull_request", "repo_full_name": "a/b", "target_subdir": "../evil"},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_path.status_code == 422

    bad_repo = client.post(
        f"/v1/runs/{run_id}/publish/confirm",
        json={"integration_id": "ig-1", "mode": "pull_request", "repo_full_name": "not-valid-repo"},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_repo.status_code == 422


def test_pr_aborts_on_tamper_secret_branch_conflict_and_no_push(tmp_path: Path):
    app, _, _, artifacts, sealed, _, job_id = _setup_pr_job(
        tmp_path, {"main.py": b"print('hi')\n", "README.md": b"# Hi\n"}
    )

    # Branch exists
    gh_branch = FakePRGitHubClient(branch_exists_val=True)
    with pytest.raises(PublishError, match="already exists"):
        PublishService(app.state.db, artifacts, gh_branch, pinned_owner="alice-gh").publish_job(job_id)

    # Conflicting file
    gh_conf = FakePRGitHubClient(conflicts=["tools/demo/main.py"])
    with pytest.raises(PublishError, match="Conflicting paths"):
        PublishService(app.state.db, artifacts, gh_conf, pinned_owner="alice-gh").publish_job(job_id)

    # No push access
    gh_nopush = FakePRGitHubClient(can_push=False)
    with pytest.raises(PublishError, match="push access"):
        PublishService(app.state.db, artifacts, gh_nopush, pinned_owner="alice-gh").publish_job(job_id)

    # Tampered artifact aborts before any GitHub call
    (Path(sealed.storage_path) / "main.py").write_bytes(b"print('evil')\n")
    gh_tamper = FakePRGitHubClient()
    with pytest.raises(ArtifactTamperError):
        PublishService(app.state.db, artifacts, gh_tamper, pinned_owner="alice-gh").publish_job(job_id)
    assert gh_tamper.calls == []
