from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, Optional, Protocol

from pydantic import BaseModel

from app.db.database import Database
from app.services.artifacts import ArtifactService
from app.services.secrets import scan_content


class PublishError(RuntimeError):
    """Raised when publishing fails or is blocked by integrity/secret checks."""


class GitHubClientProtocol(Protocol):
    """Minimal GitHub client interface for atomic, idempotent publishing."""

    def ensure_private_repo(self, owner: str, repo_name: str) -> str:
        """Create a private repo if absent and return its html_url."""

    def commit_tree(
        self,
        owner: str,
        repo_name: str,
        files: Dict[str, bytes],
        message: str,
    ) -> str:
        """Create a single atomic commit with all files and return commit SHA."""


def deterministic_repo_name(slug: str, run_id: str) -> str:
    """Build a deterministic, sanitized repository name with >=8-hex run suffix."""
    clean = re.sub(r"[^a-z0-9-]", "-", slug.strip().lower()).strip("-")
    if not clean:
        clean = "devora-project"
    suffix = re.sub(r"[^a-f0-9]", "", run_id.lower())[:8] or run_id[:8]
    return f"{clean[:48]}-{suffix}"


class PublishResult(BaseModel):
    job_id: str
    run_id: str
    repo_name: str
    repo_url: str
    status: str


class PublishService:
    """Idempotent, hash-verified GitHub publishing service."""

    def __init__(
        self,
        db: Database,
        artifacts: ArtifactService,
        github_client: GitHubClientProtocol,
        pinned_owner: str,
        known_secrets: Optional[list[str]] = None,
    ):
        self.db = db
        self.artifacts = artifacts
        self.github_client = github_client
        self.pinned_owner = pinned_owner
        self.known_secrets = known_secrets or []

    def publish_job(self, job_id: str) -> PublishResult:
        with self.db.connect() as conn:
            job = conn.execute("SELECT * FROM publish_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if job is None:
                raise PublishError(f"Publish job not found: {job_id}")
            if job["status"] == "done" and job["repo_url"]:
                return PublishResult(
                    job_id=job["job_id"],
                    run_id=job["run_id"],
                    repo_name=job["repo_name"],
                    repo_url=job["repo_url"],
                    status="done",
                )

            art = conn.execute(
                "SELECT storage_path, manifest_sha256 FROM artifact_versions WHERE run_id = ? AND manifest_sha256 = ?",
                (job["run_id"], job["artifact_manifest_sha256"]),
            ).fetchone()
            if art is None:
                raise PublishError("Sealed artifact record not found")

        # 1. Re-verify sealed artifact hash & reject symlinks
        files = self.artifacts.load_and_verify(art["storage_path"], art["manifest_sha256"])

        # 2. Rescan all files including README.md before any GitHub write
        findings = scan_content(files, known_secrets=self.known_secrets)
        if findings:
            self._mark_failed(job_id, f"Secret scan blocked publish: {findings[0].finding_type}")
            raise PublishError(f"Secret scan blocked publish: {len(findings)} finding(s)")

        # 3. Mark in_progress and execute idempotent repo creation + atomic commit
        self._mark_in_progress(job_id)
        try:
            repo_url = self.github_client.ensure_private_repo(self.pinned_owner, job["repo_name"])
            self.github_client.commit_tree(
                self.pinned_owner,
                job["repo_name"],
                files,
                message=f"Devora publish {job['run_id']} ({art['manifest_sha256'][:12]})",
            )
            self._mark_done(job_id, repo_url)
            return PublishResult(
                job_id=job["job_id"],
                run_id=job["run_id"],
                repo_name=job["repo_name"],
                repo_url=repo_url,
                status="done",
            )
        except Exception as exc:
            self._mark_failed(job_id, str(exc))
            raise PublishError(f"GitHub publish failed: {exc}") from exc

    def _mark_in_progress(self, job_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE publish_jobs SET status = 'in_progress', updated_at = ? WHERE job_id = ?",
                (now, job_id),
            )
            conn.execute("COMMIT")

    def _mark_done(self, job_id: str, repo_url: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE publish_jobs SET status = 'done', repo_url = ?, error = NULL, updated_at = ? WHERE job_id = ?",
                (repo_url, now, job_id),
            )
            conn.execute(
                "UPDATE runs SET status = 'completed', updated_at = ? WHERE run_id = (SELECT run_id FROM publish_jobs WHERE job_id = ?)",
                (now, job_id),
            )
            conn.execute("COMMIT")

    def _mark_failed(self, job_id: str, error: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE publish_jobs SET status = 'failed', error = ?, updated_at = ? WHERE job_id = ?",
                (error[:1000], now, job_id),
            )
            conn.execute("COMMIT")


class PyGithubClient:
    """Concrete GitHubClientProtocol implementation using PyGithub."""

    def __init__(self, token: str):
        self._token = token

    def ensure_private_repo(self, owner: str, repo_name: str) -> str:
        from github import Auth, Github, GithubException

        gh = Github(auth=Auth.Token(self._token))
        user = gh.get_user()
        try:
            repo = user.get_repo(repo_name)
        except GithubException:
            repo = user.create_repo(repo_name, private=True, auto_init=True)
        return repo.html_url

    def commit_tree(
        self,
        owner: str,
        repo_name: str,
        files: Dict[str, bytes],
        message: str,
    ) -> str:
        from github import Auth, Github, InputGitTreeElement

        gh = Github(auth=Auth.Token(self._token))
        repo = gh.get_repo(f"{owner}/{repo_name}")
        default_branch = repo.default_branch or "main"
        ref = repo.get_git_ref(f"heads/{default_branch}")
        base_commit = repo.get_git_commit(ref.object.sha)

        elements = [
            InputGitTreeElement(
                path=path,
                mode="100644",
                type="blob",
                content=content.decode("utf-8", errors="replace"),
            )
            for path, content in sorted(files.items())
        ]
        new_tree = repo.create_git_tree(elements, base_tree=base_commit.tree)
        new_commit = repo.create_git_commit(message, new_tree, [base_commit])
        ref.edit(new_commit.sha)
        return new_commit.sha
