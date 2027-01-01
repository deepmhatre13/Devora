from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger("devora.sandbox.e2b")

from app.core.config import ConfigValidationError, Settings
from app.domain.models import ExecutionResult, ExitClass
from app.services.sandbox import (
    ArchiveValidationError,
    DockerSandboxExecutor,
    SandboxExecutor,
    SandboxLimits,
    _validate_rel_path,
)


class E2BSandboxExecutor(SandboxExecutor):
    """
    Production sandbox executor backed by E2B ephemeral microVMs.
    Does not require a local Docker daemon or Docker socket.
    """

    def __init__(
        self,
        api_key: str,
        sandbox_factory: Optional[Callable[..., Any]] = None,
    ):
        if not api_key:
            raise ConfigValidationError("SANDBOX_API_KEY is required when SANDBOX_PROVIDER=e2b")
        self._api_key = api_key
        self._sandbox_factory = sandbox_factory

    def _create_sandbox(self, timeout_seconds: int) -> Any:
        if self._sandbox_factory is not None:
            return self._sandbox_factory(api_key=self._api_key, timeout=timeout_seconds)
        try:
            from e2b import Sandbox
        except ImportError as exc:
            raise RuntimeError("e2b package is required when SANDBOX_PROVIDER=e2b") from exc
        if hasattr(Sandbox, "create"):
            return Sandbox.create(api_key=self._api_key, timeout=timeout_seconds)
        return Sandbox(api_key=self._api_key, timeout=timeout_seconds)

    def execute(
        self,
        artifact_files: Dict[str, bytes],
        command: list[str] | str,
        limits: Optional[SandboxLimits] = None,
        run_id: str = "",
        exec_id: str = "",
    ) -> ExecutionResult:
        import shlex

        limits = limits or SandboxLimits()
        if isinstance(command, str):
            norm_entry = _validate_rel_path(command)
            cmd_str = f"python /workspace/{shlex.quote(norm_entry)}"
        elif isinstance(command, list) and command and all(isinstance(c, str) for c in command):
            if command[0] in ("python", "python3") and len(command) == 2 and not command[1].startswith("-"):
                norm_entry = _validate_rel_path(command[1])
                cmd_str = f"python /workspace/{shlex.quote(norm_entry)}"
            else:
                cmd_str = "cd /workspace && " + " ".join(shlex.quote(c) for c in command)
        else:
            raise TypeError(f"command must be a non-empty list[str] or str, got {type(command).__name__}")

        t0 = time.monotonic()
        sbx = None
        try:
            sbx = self._create_sandbox(limits.timeout_seconds)
            for raw_path, content in artifact_files.items():
                rel = _validate_rel_path(raw_path)
                sbx.files.write(f"/workspace/{rel}", content)

            res = sbx.commands.run(
                cmd_str,
                timeout=limits.timeout_seconds,
            )
            duration_ms = int((time.monotonic() - t0) * 1000)
            stdout = (getattr(res, "stdout", "") or "")[: limits.max_output_bytes]
            stderr = (getattr(res, "stderr", "") or "")[: limits.max_output_bytes]
            exit_code = int(getattr(res, "exit_code", 0))
            exit_class = ExitClass.OK if exit_code == 0 else ExitClass.NONZERO_EXIT
            return ExecutionResult(
                exit_class=exit_class,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration_ms,
            )
        except ArchiveValidationError:
            raise
        except TimeoutError as exc:
            return ExecutionResult(
                exit_class=ExitClass.TIMEOUT,
                exit_code=-1,
                stderr=str(exc)[: limits.max_output_bytes],
                duration_ms=int((time.monotonic() - t0) * 1000),
            )
        except Exception as exc:
            if hasattr(exc, "exit_code"):
                return ExecutionResult(
                    exit_class=ExitClass.NONZERO_EXIT,
                    exit_code=int(getattr(exc, "exit_code", 1)),
                    stdout=(getattr(exc, "stdout", "") or "")[: limits.max_output_bytes],
                    stderr=(getattr(exc, "stderr", "") or str(exc))[: limits.max_output_bytes],
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )
            logger.warning("E2B sandbox error: %s: %s", exc.__class__.__name__, exc)
            return ExecutionResult(
                exit_class=ExitClass.DOCKER_ERROR,
                exit_code=-1,
                stderr=f"Sandbox execution failed ({exc.__class__.__name__}): {exc}"[: limits.max_output_bytes],
                duration_ms=int((time.monotonic() - t0) * 1000),
            )
        finally:
            if sbx is not None:
                try:
                    sbx.kill()
                except Exception:
                    pass


def build_sandbox_executor(settings: Settings) -> SandboxExecutor:
    """Select DockerSandboxExecutor (local dev) or E2BSandboxExecutor (production)."""
    if settings.sandbox_provider == "e2b":
        if not settings.sandbox_api_key:
            raise ConfigValidationError("SANDBOX_API_KEY must be set when SANDBOX_PROVIDER=e2b")
        return E2BSandboxExecutor(api_key=settings.sandbox_api_key.get_secret_value())
    return DockerSandboxExecutor(image=settings.sandbox_image)
