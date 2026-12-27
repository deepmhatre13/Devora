from __future__ import annotations

import base64
import logging
import time
import uuid
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional

import docker
from docker.errors import DockerException, ImageNotFound, NotFound
from docker.types import Ulimit

from app.core.config import ConfigValidationError, Settings
from app.domain.models import ExecutionResult, ExitClass
from app.execution.models import ExecutionLimits, RuntimeDefinition, SandboxSession
from app.services.sandbox import (
    DEVORA_LABEL_CREATED_AT,
    DEVORA_LABEL_EXEC_ID,
    DEVORA_LABEL_MANAGED,
    DEVORA_LABEL_RUN_ID,
    _read_demuxed_logs,
    build_tar_archive,
)

logger = logging.getLogger("devora.execution.provider")


class InsecureConfigurationError(ValueError):
    """Raised when a sandbox configuration violates mandatory isolation requirements."""


class ExecutionProvider(ABC):
    """Provider-independent boundary for isolated code compilation and execution."""

    provider_name: str = "abstract"

    @abstractmethod
    def provision(
        self,
        runtime: RuntimeDefinition,
        limits: ExecutionLimits,
        execution_id: str,
        execution_generation: int,
    ) -> SandboxSession:
        """Provision an isolated sandbox session."""

    @abstractmethod
    def write_source(self, session: SandboxSession, filename: str, content: bytes) -> None:
        """Write source file into the sandbox workspace."""

    @abstractmethod
    def run_command(
        self,
        session: SandboxSession,
        command: List[str],
        timeout_seconds: int,
        limits: ExecutionLimits,
        stdin_data: str = "",
    ) -> ExecutionResult:
        """Execute a structured command inside the provisioned sandbox."""

    @abstractmethod
    def terminate(self, session: SandboxSession) -> bool:
        """Idempotently terminate the sandbox and clean up resources."""


class FirecrackerExecutionProvider(ExecutionProvider):
    """
    Firecracker microVM execution provider boundary.

    Requires Linux KVM (/dev/kvm) and a Firecracker jailer binary.
    Fails closed on unsupported hosts (e.g. Windows or unprivileged containers)
    rather than silently falling back to weaker isolation.
    """

    provider_name = "firecracker"

    def __init__(self, kernel_path: str = "", rootfs_dir: str = "") -> None:
        import os

        if os.name != "posix" or not os.path.exists("/dev/kvm"):
            raise ConfigValidationError(
                "FirecrackerExecutionProvider requires Linux with /dev/kvm; "
                "cannot fall back to unrestricted execution."
            )
        self._kernel_path = kernel_path
        self._rootfs_dir = rootfs_dir

    def provision(
        self,
        runtime: RuntimeDefinition,
        limits: ExecutionLimits,
        execution_id: str,
        execution_generation: int,
    ) -> SandboxSession:
        raise NotImplementedError("Firecracker microVM provisioning requires jailer daemon")

    def write_source(self, session: SandboxSession, filename: str, content: bytes) -> None:
        raise NotImplementedError("Firecracker microVM workspace write requires jailer daemon")

    def run_command(
        self,
        session: SandboxSession,
        command: List[str],
        timeout_seconds: int,
        limits: ExecutionLimits,
        stdin_data: str = "",
    ) -> ExecutionResult:
        raise NotImplementedError("Firecracker microVM command execution requires jailer daemon")

    def terminate(self, session: SandboxSession) -> bool:
        return True


class DockerExecutionProvider(ExecutionProvider):
    """
    Hardened Docker-based execution provider for local development and controlled environments.

    Note: Standard Docker containers share the host kernel and are NOT equivalent to
    hardware-virtualized microVMs (Firecracker/E2B) for public hostile-code execution.
    """

    provider_name = "docker"

    def __init__(
        self,
        client: Optional[docker.DockerClient] = None,
        network_disabled: bool = True,
        privileged: bool = False,
    ) -> None:
        if not network_disabled:
            raise InsecureConfigurationError("network_disabled=False is forbidden")
        if privileged:
            raise InsecureConfigurationError("privileged=True is forbidden")
        self._client = client
        self._containers: Dict[str, Any] = {}

    def _get_client(self) -> docker.DockerClient:
        if self._client is None:
            self._client = docker.from_env()
        return self._client

    def provision(
        self,
        runtime: RuntimeDefinition,
        limits: ExecutionLimits,
        execution_id: str,
        execution_generation: int,
    ) -> SandboxSession:
        client = self._get_client()
        try:
            client.images.get(runtime.image)
        except ImageNotFound as exc:
            raise RuntimeError(f"Runtime image {runtime.image!r} is not present locally: {exc}") from exc

        labels = {
            DEVORA_LABEL_MANAGED: "true",
            DEVORA_LABEL_RUN_ID: str(execution_id),
            DEVORA_LABEL_EXEC_ID: f"{execution_id}:{execution_generation}",
            DEVORA_LABEL_CREATED_AT: str(int(time.time())),
        }

        mem_str = f"{limits.memory_mb}m"
        disk_str = f"{limits.max_disk_mb}m"
        container = client.containers.create(
            image=runtime.image,
            command=["sleep", str(max(limits.wall_time_seconds * 4, 60))],
            working_dir="/workspace",
            network_disabled=True,
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            user="65534:65534",
            mem_limit=mem_str,
            memswap_limit=mem_str,
            nano_cpus=500_000_000,
            pids_limit=limits.max_processes,
            ulimits=[
                Ulimit(name="nofile", soft=limits.max_open_files, hard=limits.max_open_files),
                Ulimit(name="fsize", soft=limits.max_disk_mb * 1024 * 1024, hard=limits.max_disk_mb * 1024 * 1024),
            ],
            tmpfs={
                "/workspace": f"rw,exec,nosuid,nodev,size={disk_str},uid=65534,gid=65534",
                "/tmp": "rw,noexec,nosuid,nodev,size=16m,uid=65534,gid=65534",
            },
            environment={"HOME": "/tmp"},
            labels=labels,
            detach=True,
        )
        container.start()
        sandbox_id = getattr(container, "id", None) or f"docker-{uuid.uuid4().hex[:12]}"
        self._containers[sandbox_id] = container
        return SandboxSession(
            sandbox_id=sandbox_id,
            execution_id=execution_id,
            execution_generation=execution_generation,
            provider=self.provider_name,
            status="running",
        )

    def write_source(self, session: SandboxSession, filename: str, content: bytes) -> None:
        container = self._containers[session.sandbox_id]
        b64_content = base64.b64encode(content).decode("ascii")
        res = container.exec_run(
            [
                "sh",
                "-c",
                'printf %s "$1" | base64 -d > "$2"',
                "devora-write",
                b64_content,
                f"/workspace/{filename}",
            ],
            user="65534:65534",
        )
        if getattr(res, "exit_code", 0) != 0:
            raise RuntimeError(f"Failed to write source file {filename!r} into sandbox")

    def run_command(
        self,
        session: SandboxSession,
        command: List[str],
        timeout_seconds: int,
        limits: ExecutionLimits,
        stdin_data: str = "",
    ) -> ExecutionResult:
        container = self._containers[session.sandbox_id]
        start_ns = time.monotonic_ns()

        # Pass stdin safely via base64 + timeout wrapper without interpolating user code.
        b64_stdin = base64.b64encode(stdin_data.encode("utf-8")).decode("ascii")
        exec_cmd = [
            "sh",
            "-c",
            'b="$1"; t="$2"; shift 2; printf %s "$b" | base64 -d | timeout -k 1 "$t" "$@"',
            "devora-exec",
            b64_stdin,
            str(timeout_seconds),
            *command,
        ]
        try:
            exec_res = container.exec_run(exec_cmd, demux=True, workdir="/workspace", user="65534:65534")
            duration_ms = (time.monotonic_ns() - start_ns) // 1_000_000
            exit_code = int(getattr(exec_res, "exit_code", 0) or 0)
            raw_out, raw_err = exec_res.output if isinstance(exec_res.output, tuple) else (exec_res.output, b"")
            raw_out = raw_out or b""
            raw_err = raw_err or b""

            stdout_trunc = len(raw_out) > limits.max_output_bytes
            stderr_trunc = len(raw_err) > limits.max_stderr_bytes
            stdout = raw_out[: limits.max_output_bytes].decode("utf-8", errors="replace")
            stderr = raw_err[: limits.max_stderr_bytes].decode("utf-8", errors="replace")

            if exit_code == 124:
                exit_class = ExitClass.TIMEOUT
            elif exit_code == 137:
                exit_class = ExitClass.OOM_KILLED
            elif stdout_trunc or stderr_trunc:
                exit_class = ExitClass.OUTPUT_TRUNCATED
            elif exit_code == 0:
                exit_class = ExitClass.OK
            else:
                exit_class = ExitClass.NONZERO_EXIT

            return ExecutionResult(
                exit_code=exit_code,
                exit_class=exit_class,
                duration_ms=duration_ms,
                stdout=stdout,
                stderr=stderr,
                stdout_truncated=stdout_trunc,
                stderr_truncated=stderr_trunc,
            )
        except DockerException as exc:
            duration_ms = (time.monotonic_ns() - start_ns) // 1_000_000
            return ExecutionResult(
                exit_code=-1,
                exit_class=ExitClass.DOCKER_ERROR,
                duration_ms=duration_ms,
                error=str(exc)[: limits.max_stderr_bytes],
            )

    def terminate(self, session: SandboxSession) -> bool:
        container = self._containers.pop(session.sandbox_id, None)
        if container is None:
            session.status = "terminated"
            return True
        try:
            container.remove(force=True)
            session.status = "terminated"
            return True
        except NotFound:
            session.status = "terminated"
            return True
        except Exception as exc:
            logger.warning("Failed to terminate Docker container %s: %s", session.sandbox_id, exc)
            session.status = "cleanup_failed"
            return False


class E2BExecutionProvider(ExecutionProvider):
    """Production execution provider backed by E2B ephemeral microVMs."""

    provider_name = "e2b"

    def __init__(
        self,
        api_key: str,
        sandbox_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        if not api_key:
            raise ConfigValidationError("SANDBOX_API_KEY is required when SANDBOX_PROVIDER=e2b")
        self._api_key = api_key
        self._sandbox_factory = sandbox_factory
        self._sandboxes: Dict[str, Any] = {}

    def provision(
        self,
        runtime: RuntimeDefinition,
        limits: ExecutionLimits,
        execution_id: str,
        execution_generation: int,
    ) -> SandboxSession:
        timeout = max(limits.wall_time_seconds + runtime.compile_timeout_seconds, 30)
        if self._sandbox_factory is not None:
            sbx = self._sandbox_factory(api_key=self._api_key, timeout=timeout)
        else:
            from e2b import Sandbox

            if hasattr(Sandbox, "create"):
                sbx = Sandbox.create(api_key=self._api_key, timeout=timeout)
            else:
                sbx = Sandbox(api_key=self._api_key, timeout=timeout)
        sandbox_id = getattr(sbx, "sandbox_id", None) or getattr(sbx, "id", None) or f"e2b-{uuid.uuid4().hex[:12]}"
        self._sandboxes[sandbox_id] = sbx
        return SandboxSession(
            sandbox_id=sandbox_id,
            execution_id=execution_id,
            execution_generation=execution_generation,
            provider=self.provider_name,
            status="running",
        )

    def write_source(self, session: SandboxSession, filename: str, content: bytes) -> None:
        sbx = self._sandboxes[session.sandbox_id]
        sbx.files.write(f"/workspace/{filename}", content)

    def run_command(
        self,
        session: SandboxSession,
        command: List[str],
        timeout_seconds: int,
        limits: ExecutionLimits,
        stdin_data: str = "",
    ) -> ExecutionResult:
        sbx = self._sandboxes[session.sandbox_id]
        t0 = time.monotonic()
        import shlex

        cmd_str = " ".join(shlex.quote(arg) for arg in command)
        if stdin_data:
            b64 = base64.b64encode(stdin_data.encode("utf-8")).decode("ascii")
            cmd_str = f"printf %s {shlex.quote(b64)} | base64 -d | {cmd_str}"
        try:
            res = sbx.commands.run(cmd_str, timeout=timeout_seconds)
            duration_ms = int((time.monotonic() - t0) * 1000)
            raw_out = getattr(res, "stdout", "") or ""
            raw_err = getattr(res, "stderr", "") or ""
            exit_code = int(getattr(res, "exit_code", 0))
            stdout_trunc = len(raw_out.encode("utf-8")) > limits.max_output_bytes
            stderr_trunc = len(raw_err.encode("utf-8")) > limits.max_stderr_bytes
            exit_class = ExitClass.OK if exit_code == 0 else ExitClass.NONZERO_EXIT
            if stdout_trunc or stderr_trunc:
                exit_class = ExitClass.OUTPUT_TRUNCATED
            return ExecutionResult(
                exit_code=exit_code,
                exit_class=exit_class,
                duration_ms=duration_ms,
                stdout=raw_out[: limits.max_output_bytes],
                stderr=raw_err[: limits.max_stderr_bytes],
                stdout_truncated=stdout_trunc,
                stderr_truncated=stderr_trunc,
            )
        except TimeoutError as exc:
            return ExecutionResult(
                exit_code=-1,
                exit_class=ExitClass.TIMEOUT,
                duration_ms=int((time.monotonic() - t0) * 1000),
                stderr=str(exc)[: limits.max_stderr_bytes],
            )
        except Exception as exc:
            if hasattr(exc, "exit_code"):
                return ExecutionResult(
                    exit_code=int(getattr(exc, "exit_code", 1)),
                    exit_class=ExitClass.NONZERO_EXIT,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    stdout=(getattr(exc, "stdout", "") or "")[: limits.max_output_bytes],
                    stderr=(getattr(exc, "stderr", "") or str(exc))[: limits.max_stderr_bytes],
                )
            return ExecutionResult(
                exit_code=-1,
                exit_class=ExitClass.DOCKER_ERROR,
                duration_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc)[: limits.max_stderr_bytes],
            )

    def terminate(self, session: SandboxSession) -> bool:
        sbx = self._sandboxes.pop(session.sandbox_id, None)
        if sbx is None:
            session.status = "terminated"
            return True
        try:
            sbx.kill()
            session.status = "terminated"
            return True
        except Exception as exc:
            logger.warning("Failed to terminate E2B sandbox %s: %s", session.sandbox_id, exc)
            session.status = "cleanup_failed"
            return False


def build_execution_provider(settings: Settings) -> ExecutionProvider:
    """Instantiate the configured ExecutionProvider."""
    if settings.sandbox_provider == "e2b":
        if not settings.sandbox_api_key:
            raise ConfigValidationError("SANDBOX_API_KEY must be set when SANDBOX_PROVIDER=e2b")
        return E2BExecutionProvider(api_key=settings.sandbox_api_key.get_secret_value())
    if settings.sandbox_provider == "firecracker":
        return FirecrackerExecutionProvider()
    return DockerExecutionProvider()
