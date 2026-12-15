from __future__ import annotations

import base64
import io
import os
import posixpath
import tarfile
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, List, Optional

import docker
from docker.errors import DockerException, ImageNotFound, NotFound
from docker.types import Ulimit
from pydantic import BaseModel, Field

from app.domain.models import ExecutionResult, ExitClass

DEFAULT_SANDBOX_IMAGE = os.getenv("DEVORA_SANDBOX_IMAGE", "python:3.12-slim")
DEVORA_LABEL_MANAGED = "devora.managed"
DEVORA_LABEL_RUN_ID = "devora.run_id"
DEVORA_LABEL_EXEC_ID = "devora.exec_id"
DEVORA_LABEL_CREATED_AT = "devora.created_at"


class SandboxLimits(BaseModel):
    """Resource and time limits enforced on a sandbox container."""

    timeout_seconds: int = Field(default=10, ge=1, le=120)
    mem_limit: str = "128m"
    memswap_limit: str = "128m"
    nano_cpus: int = Field(default=500_000_000, ge=100_000_000)
    pids_limit: int = Field(default=64, ge=16, le=512)
    max_output_bytes: int = Field(default=65_536, ge=1024)
    fsize_limit_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    nofile_limit: int = Field(default=64, ge=16)
    workspace_tmpfs_size: str = "32m"
    tmp_tmpfs_size: str = "16m"


class ArchiveValidationError(ValueError):
    """Raised when an archive contains unsafe paths or entries."""


def _validate_rel_path(rel_path: str) -> str:
    """Normalize and validate a relative POSIX path for tar archiving."""
    if not rel_path or rel_path.startswith("/") or rel_path.startswith("\\"):
        raise ArchiveValidationError(f"Absolute path not allowed: {rel_path!r}")
    if ":" in rel_path.split("/")[0]:
        raise ArchiveValidationError(f"Drive-prefixed path not allowed: {rel_path!r}")
    norm = posixpath.normpath(rel_path.replace("\\", "/"))
    if norm in (".", "..") or norm.startswith("../") or "/../" in norm:
        raise ArchiveValidationError(f"Path traversal not allowed: {rel_path!r}")
    return norm


def build_tar_archive(files: Dict[str, bytes]) -> bytes:
    """Create an in-memory tar archive from a mapping of relative paths to bytes."""
    buf = io.BytesIO()
    seen: set[str] = set()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for raw_path, content in sorted(files.items()):
            norm = _validate_rel_path(raw_path)
            lowered = norm.lower()
            if lowered in seen:
                raise ArchiveValidationError(f"Duplicate normalized path: {norm!r}")
            seen.add(lowered)

            info = tarfile.TarInfo(name=norm)
            info.size = len(content)
            info.mode = 0o644
            info.uid = 65534
            info.gid = 65534
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def safe_extract_tar(
    tar_bytes: bytes,
    dest_dir: Path,
    max_files: int = 100,
    max_total_bytes: int = 10 * 1024 * 1024,
) -> List[Path]:
    """Safely extract regular files from a tar archive into dest_dir."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    extracted: List[Path] = []
    seen_lower: set[str] = set()
    total_bytes = 0

    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:*") as tf:
        members = tf.getmembers()
        if len(members) > max_files:
            raise ArchiveValidationError(f"Too many archive entries: {len(members)} > {max_files}")

        for member in members:
            if member.issym() or member.islnk():
                raise ArchiveValidationError(f"Links are not allowed: {member.name!r}")
            if member.ischr() or member.isblk() or member.isfifo():
                raise ArchiveValidationError(f"Special device/FIFO not allowed: {member.name!r}")
            if member.isdir():
                continue
            if not member.isreg():
                raise ArchiveValidationError(f"Unsupported entry type: {member.name!r}")

            norm = _validate_rel_path(member.name)
            if norm.lower() in seen_lower:
                raise ArchiveValidationError(f"Duplicate normalized path: {norm!r}")
            seen_lower.add(norm.lower())

            total_bytes += member.size
            if total_bytes > max_total_bytes:
                raise ArchiveValidationError(f"Archive exceeds max total size ({max_total_bytes} bytes)")

            target = (dest_resolved / norm).resolve()
            if not str(target).startswith(str(dest_resolved) + os.sep) and target != dest_resolved:
                raise ArchiveValidationError(f"Escaped destination directory: {member.name!r}")

            target.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(member)
            if src is None:
                continue
            with src, open(target, "wb") as out:
                out.write(src.read())
            extracted.append(target)

    return extracted


def _read_capped_logs(container, max_bytes: int) -> tuple[str, str, bool, bool]:
    """Stream container stdout/stderr with strict byte caps."""
    stdout_buf = bytearray()
    stderr_buf = bytearray()
    stdout_trunc = False
    stderr_trunc = False

    for stream_type, chunk in container.logs(stdout=True, stderr=True, stream=True, demux=True):
        out_chunk, err_chunk = (chunk, None) if isinstance(chunk, bytes) else (None, None)
        if isinstance(stream_type, tuple):
            out_chunk, err_chunk = stream_type
        # When demux=True, docker-py yields (stdout_bytes, stderr_bytes) tuples directly.
        if out_chunk:
            remaining = max_bytes - len(stdout_buf)
            if remaining > 0:
                stdout_buf.extend(out_chunk[:remaining])
            if len(out_chunk) > remaining:
                stdout_trunc = True
        if err_chunk:
            remaining = max_bytes - len(stderr_buf)
            if remaining > 0:
                stderr_buf.extend(err_chunk[:remaining])
            if len(err_chunk) > remaining:
                stderr_trunc = True
        if stdout_trunc and stderr_trunc:
            break

    return (
        stdout_buf.decode("utf-8", errors="replace"),
        stderr_buf.decode("utf-8", errors="replace"),
        stdout_trunc,
        stderr_trunc,
    )


def _read_stream_capped(stream, max_bytes: int) -> tuple[str, bool]:
    buf = bytearray()
    truncated = False
    for chunk in stream:
        remaining = max_bytes - len(buf)
        if remaining > 0:
            buf.extend(chunk[:remaining])
        if len(chunk) > remaining:
            truncated = True
            break
    return buf.decode("utf-8", errors="replace"), truncated


def _read_demuxed_logs(container, max_bytes: int) -> tuple[str, str, bool, bool]:
    """Read container stdout/stderr with strict byte caps."""
    stdout, stdout_trunc = _read_stream_capped(
        container.logs(stdout=True, stderr=False, stream=True), max_bytes
    )
    stderr, stderr_trunc = _read_stream_capped(
        container.logs(stdout=False, stderr=True, stream=True), max_bytes
    )
    return stdout, stderr, stdout_trunc, stderr_trunc


class SandboxExecutor(ABC):
    """Abstract interface for isolated code execution."""

    @abstractmethod
    def execute(
        self,
        artifact_files: Dict[str, bytes],
        command: List[str],
        limits: Optional[SandboxLimits] = None,
        run_id: str = "unknown",
        exec_id: str = "unknown",
    ) -> ExecutionResult:
        """Execute a command against artifact_files inside an isolated sandbox."""


class DockerSandboxExecutor(SandboxExecutor):
    """Hardened Docker-based sandbox executor using archive copy-in."""

    def __init__(self, image: str = DEFAULT_SANDBOX_IMAGE, client: Optional[docker.DockerClient] = None):
        self.image = image
        self._client = client

    def _get_client(self) -> docker.DockerClient:
        if self._client is None:
            self._client = docker.from_env()
        return self._client

    def execute(
        self,
        artifact_files: Dict[str, bytes],
        command: List[str],
        limits: Optional[SandboxLimits] = None,
        run_id: str = "unknown",
        exec_id: str = "unknown",
    ) -> ExecutionResult:
        limits = limits or SandboxLimits()
        start_ns = time.monotonic_ns()
        container = None

        try:
            tar_bytes = build_tar_archive(artifact_files)
            client = self._get_client()

            # Fail closed if the pinned image is not pre-pulled locally.
            try:
                client.images.get(self.image)
            except ImageNotFound as exc:
                duration_ms = (time.monotonic_ns() - start_ns) // 1_000_000
                return ExecutionResult(
                    exit_code=-1,
                    exit_class=ExitClass.DOCKER_ERROR,
                    duration_ms=duration_ms,
                    error=f"Sandbox image {self.image!r} is not present locally: {exc}",
                )

            labels = {
                DEVORA_LABEL_MANAGED: "true",
                DEVORA_LABEL_RUN_ID: str(run_id),
                DEVORA_LABEL_EXEC_ID: str(exec_id),
                DEVORA_LABEL_CREATED_AT: str(int(time.time())),
            }

            bootstrap = (
                "import base64,io,os,sys,tarfile;"
                "tarfile.open(fileobj=io.BytesIO(base64.b64decode(os.environ.pop('DEVORA_ARCHIVE_B64'))),mode='r').extractall('/workspace');"
                "os.execvp(sys.argv[1],sys.argv[1:])"
            )

            container = client.containers.create(
                image=self.image,
                command=["python", "-c", bootstrap, *command],
                working_dir="/workspace",
                user="65534:65534",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                read_only=True,
                tmpfs={
                    "/workspace": f"rw,noexec,nosuid,nodev,uid=65534,gid=65534,size={limits.workspace_tmpfs_size}",
                    "/tmp": f"rw,noexec,nosuid,nodev,uid=65534,gid=65534,size={limits.tmp_tmpfs_size}",
                },
                environment={"DEVORA_ARCHIVE_B64": base64.b64encode(tar_bytes).decode("ascii")},
                pids_limit=limits.pids_limit,
                mem_limit=limits.mem_limit,
                memswap_limit=limits.memswap_limit,
                nano_cpus=limits.nano_cpus,
                network_mode="none",
                network_disabled=True,
                privileged=False,
                ulimits=[
                    Ulimit(name="fsize", soft=limits.fsize_limit_bytes, hard=limits.fsize_limit_bytes),
                    Ulimit(name="nofile", soft=limits.nofile_limit, hard=limits.nofile_limit),
                ],
                labels=labels,
            )

            container.start()

            timed_out = False
            try:
                wait_res = container.wait(timeout=limits.timeout_seconds)
                exit_code = int(wait_res.get("StatusCode", -1))
            except Exception:
                timed_out = True
                exit_code = -1
                try:
                    container.kill()
                except DockerException:
                    pass

            container.reload()
            state = container.attrs.get("State", {})
            oom_killed = bool(state.get("OOMKilled", False))

            stdout, stderr, stdout_trunc, stderr_trunc = _read_demuxed_logs(
                container, limits.max_output_bytes
            )
            duration_ms = (time.monotonic_ns() - start_ns) // 1_000_000

            if timed_out:
                return ExecutionResult(
                    exit_code=exit_code,
                    exit_class=ExitClass.TIMEOUT,
                    duration_ms=duration_ms,
                    stdout=stdout,
                    stderr=stderr,
                    stdout_truncated=stdout_trunc,
                    stderr_truncated=stderr_trunc,
                    error=f"Execution timed out after {limits.timeout_seconds}s",
                )

            if oom_killed or exit_code == 137:
                return ExecutionResult(
                    exit_code=exit_code,
                    exit_class=ExitClass.OOM_KILLED,
                    duration_ms=duration_ms,
                    stdout=stdout,
                    stderr=stderr,
                    stdout_truncated=stdout_trunc,
                    stderr_truncated=stderr_trunc,
                    error=stderr.strip() or f"Process killed due to memory limit (exit code {exit_code})",
                )

            if exit_code > 128:
                return ExecutionResult(
                    exit_code=exit_code,
                    exit_class=ExitClass.SIGNALED,
                    duration_ms=duration_ms,
                    stdout=stdout,
                    stderr=stderr,
                    stdout_truncated=stdout_trunc,
                    stderr_truncated=stderr_trunc,
                    error=stderr.strip() or f"Process terminated by signal {exit_code - 128}",
                )

            if exit_code != 0:
                return ExecutionResult(
                    exit_code=exit_code,
                    exit_class=ExitClass.NONZERO_EXIT,
                    duration_ms=duration_ms,
                    stdout=stdout,
                    stderr=stderr,
                    stdout_truncated=stdout_trunc,
                    stderr_truncated=stderr_trunc,
                    error=stderr.strip() or f"Process exited with non-zero status {exit_code}",
                )

            return ExecutionResult(
                exit_code=0,
                exit_class=ExitClass.OK,
                duration_ms=duration_ms,
                stdout=stdout,
                stderr=stderr,
                stdout_truncated=stdout_trunc,
                stderr_truncated=stderr_trunc,
                error="",
            )

        except (DockerException, ArchiveValidationError) as exc:
            duration_ms = (time.monotonic_ns() - start_ns) // 1_000_000
            return ExecutionResult(
                exit_code=-1,
                exit_class=ExitClass.DOCKER_ERROR,
                duration_ms=duration_ms,
                error=f"Sandbox execution failed: {exc}",
            )
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except (DockerException, NotFound):
                    pass


def reap_stale_containers(client: docker.DockerClient, max_age_seconds: int = 300) -> int:
    """Remove any Devora-labeled containers older than max_age_seconds."""
    now = int(time.time())
    removed = 0
    containers = client.containers.list(all=True, filters={"label": f"{DEVORA_LABEL_MANAGED}=true"})
    for container in containers:
        created_raw = container.labels.get(DEVORA_LABEL_CREATED_AT, "0")
        try:
            created_at = int(created_raw)
        except ValueError:
            created_at = 0
        if now - created_at >= max_age_seconds:
            try:
                container.remove(force=True)
                removed += 1
            except (DockerException, NotFound):
                pass
    return removed
