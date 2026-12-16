from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Protocol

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
    repo_url: str = ""
    status: str
    mode: str = "new_repo"
    branch_name: Optional[str] = None
    pr_url: Optional[str] = None
    pr_number: Optional[int] = None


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
            if job["mode"] == "pull_request":
                if job["status"] == "done" and job["pr_url"]:
                    return PublishResult(
                        job_id=job["job_id"],
                        run_id=job["run_id"],
                        repo_name=job["repo_full_name"] or job["repo_name"],
                        repo_url=job["pr_url"],
                        status="done",
                        mode="pull_request",
                        branch_name=job["branch_name"],
                        pr_url=job["pr_url"],
                        pr_number=job["pr_number"],
                    )
            elif job["status"] == "done" and job["repo_url"]:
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

        # 3. Mark in_progress and execute idempotent publish
        self._mark_in_progress(job_id)
        if job["mode"] == "pull_request":
            return self._publish_pull_request(job, art, files)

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

    def _emit_audit(self, run_id: str, event_type: str, payload: dict) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO audit_events (event_id, run_id, user_id, event_type, payload_json, created_at) VALUES (?, ?, NULL, ?, ?, ?)",
                (str(uuid.uuid4()), run_id, event_type, json.dumps(payload, separators=(",", ":")), now),
            )
            conn.execute("COMMIT")

    def _publish_pull_request(self, job, art, files: Dict[str, bytes]) -> PublishResult:
        job_id = str(job["job_id"])
        run_id = str(job["run_id"])
        repo_full_name = str(job["repo_full_name"] or "")
        target_subdir = (job["target_subdir"] or "").strip("/")
        branch_name = f"devora/{run_id[:8]}-{art['manifest_sha256'][:8]}"

        try:
            repo_info = self.github_client.get_repo_info(repo_full_name)
            if not repo_info.get("can_push", True):
                raise PublishError(f"Token does not have push access to {repo_full_name}")
            base_branch = job["base_branch"] or repo_info["default_branch"]

            if self.github_client.branch_exists(repo_full_name, branch_name):
                raise PublishError(f"Branch {branch_name!r} already exists in {repo_full_name}")

            prefixed_files: Dict[str, bytes] = {}
            for path, content in files.items():
                dest = f"{target_subdir}/{path}" if target_subdir else path
                prefixed_files[dest] = content

            conflicts = self.github_client.get_existing_paths(
                repo_full_name, base_branch, list(prefixed_files.keys())
            )
            if conflicts:
                raise PublishError(f"Conflicting paths on {base_branch}: {', '.join(conflicts[:10])}")

            self.github_client.create_branch_and_commit(
                repo_full_name,
                base_branch,
                branch_name,
                prefixed_files,
                message=f"Devora publish {run_id} ({art['manifest_sha256'][:12]})",
            )
            self._emit_audit(run_id, "github.publish.pr.branch_created", {"repo_full_name": repo_full_name, "branch_name": branch_name})

            with self.db.connect() as conn:
                run_row = conn.execute("SELECT request_text FROM runs WHERE run_id = ?", (run_id,)).fetchone()
                exe_row = conn.execute("SELECT exit_class FROM executions WHERE run_id = ? ORDER BY created_at DESC LIMIT 1", (run_id,)).fetchone()

            req_text = (run_row["request_text"] if run_row else "")[:2000]
            exit_cls = exe_row["exit_class"] if exe_row else "OK"
            title = f"Devora: {req_text.splitlines()[0][:60]}" if req_text else f"Devora run {run_id[:8]}"
            body = (
                f"Generated by Devora and human-approved.\n\n"
                f"**Request:**\n{req_text}\n\n"
                f"- **Manifest SHA-256:** `{art['manifest_sha256']}`\n"
                f"- **Sandbox exit class:** `{exit_cls}`\n"
            )
            pr = self.github_client.open_pull_request(repo_full_name, branch_name, base_branch, title, body)
            pr_url = pr["html_url"]
            pr_number = int(pr["number"])

            now = datetime.now(timezone.utc).isoformat()
            with self.db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "UPDATE publish_jobs SET status = 'done', branch_name = ?, pr_url = ?, pr_number = ?, repo_url = ?, error = NULL, updated_at = ? WHERE job_id = ?",
                    (branch_name, pr_url, pr_number, pr_url, now, job_id),
                )
                conn.execute("UPDATE runs SET status = 'completed', updated_at = ? WHERE run_id = ?", (now, run_id))
                conn.execute("COMMIT")

            self._emit_audit(run_id, "github.publish.pr.pr_opened", {"repo_full_name": repo_full_name, "pr_url": pr_url, "pr_number": pr_number})
            return PublishResult(
                job_id=job_id,
                run_id=run_id,
                repo_name=repo_full_name,
                repo_url=pr_url,
                status="done",
                mode="pull_request",
                branch_name=branch_name,
                pr_url=pr_url,
                pr_number=pr_number,
            )
        except Exception as exc:
            self._mark_failed(job_id, str(exc))
            self._emit_audit(run_id, "github.publish.pr.failed", {"repo_full_name": repo_full_name, "error": str(exc)[:300]})
            raise PublishError(f"PR publish failed: {exc}") from exc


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

    def list_pushable_repos(self, limit: int = 100) -> List[dict]:
        from github import Auth, Github

        gh = Github(auth=Auth.Token(self._token))
        repos = []
        for r in gh.get_user().get_repos(sort="updated"):
            if getattr(r.permissions, "push", False):
                repos.append(
                    {
                        "full_name": r.full_name,
                        "default_branch": r.default_branch or "main",
                        "private": bool(r.private),
                    }
                )
            if len(repos) >= limit:
                break
        return repos

    def get_repo_info(self, repo_full_name: str) -> dict:
        from github import Auth, Github

        gh = Github(auth=Auth.Token(self._token))
        repo = gh.get_repo(repo_full_name)
        return {
            "full_name": repo.full_name,
            "default_branch": repo.default_branch or "main",
            "can_push": bool(getattr(repo.permissions, "push", False)),
        }

    def branch_exists(self, repo_full_name: str, branch_name: str) -> bool:
        from github import Auth, Github, GithubException

        gh = Github(auth=Auth.Token(self._token))
        repo = gh.get_repo(repo_full_name)
        try:
            repo.get_git_ref(f"heads/{branch_name}")
            return True
        except GithubException:
            return False

    def get_existing_paths(self, repo_full_name: str, base_branch: str, paths: List[str]) -> List[str]:
        from github import Auth, Github, GithubException

        gh = Github(auth=Auth.Token(self._token))
        repo = gh.get_repo(repo_full_name)
        conflicts: List[str] = []
        for p in paths:
            try:
                repo.get_contents(p, ref=base_branch)
                conflicts.append(p)
            except GithubException:
                pass
        return conflicts

    def create_branch_and_commit(
        self,
        repo_full_name: str,
        base_branch: str,
        branch_name: str,
        files: Dict[str, bytes],
        message: str,
    ) -> str:
        from github import Auth, Github, InputGitTreeElement

        gh = Github(auth=Auth.Token(self._token))
        repo = gh.get_repo(repo_full_name)
        base_ref = repo.get_git_ref(f"heads/{base_branch}")
        base_commit = repo.get_git_commit(base_ref.object.sha)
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
        repo.create_git_ref(f"refs/heads/{branch_name}", new_commit.sha)
        return new_commit.sha

    def open_pull_request(
        self,
        repo_full_name: str,
        branch_name: str,
        base_branch: str,
        title: str,
        body: str,
    ) -> dict:
        from github import Auth, Github

        gh = Github(auth=Auth.Token(self._token))
        repo = gh.get_repo(repo_full_name)
        pr = repo.create_pull(title=title, body=body, head=branch_name, base=base_branch)
        return {"html_url": pr.html_url, "number": pr.number}
