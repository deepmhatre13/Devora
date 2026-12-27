from __future__ import annotations

import logging
import re
from typing import Callable, List, Optional

from app.domain.models import ExecutionResult, ExitClass
from app.execution.models import (
    ComparisonPolicy,
    ExecutionLimits,
    ExecutionMode,
    ExecutionOutcome,
    ExecutionRequest,
    ExecutionVerdict,
    TestCaseResult,
)
from app.execution.provider import ExecutionProvider
from app.execution.runtimes import get_runtime

logger = logging.getLogger("devora.execution.judge")


def normalize_output(text: str, policy: ComparisonPolicy) -> str:
    """Normalize program output according to the configured comparison policy."""
    normalized = text.replace("\r\n", "\n")
    if policy == ComparisonPolicy.EXACT:
        return normalized
    if policy == ComparisonPolicy.STRIP_TRAILING_WHITESPACE:
        lines = [line.rstrip() for line in normalized.split("\n")]
        return "\n".join(lines).rstrip("\n")
    if policy == ComparisonPolicy.IGNORE_WHITESPACE:
        return re.sub(r"\s+", "", normalized)
    return normalized


def compare_outputs(actual: str, expected: str, policy: ComparisonPolicy) -> bool:
    """Return True if actual output matches expected output under policy."""
    return normalize_output(actual, policy) == normalize_output(expected, policy)


def map_exit_class_to_verdict(exit_class: ExitClass) -> ExecutionVerdict:
    """Map low-level sandbox ExitClass to structured ExecutionVerdict."""
    mapping = {
        ExitClass.OK: ExecutionVerdict.ACCEPTED,
        ExitClass.NONZERO_EXIT: ExecutionVerdict.RUNTIME_ERROR,
        ExitClass.TIMEOUT: ExecutionVerdict.TIME_LIMIT_EXCEEDED,
        ExitClass.OOM_KILLED: ExecutionVerdict.MEMORY_LIMIT_EXCEEDED,
        ExitClass.OUTPUT_TRUNCATED: ExecutionVerdict.OUTPUT_LIMIT_EXCEEDED,
        ExitClass.SIGNALED: ExecutionVerdict.RUNTIME_ERROR,
        ExitClass.DOCKER_ERROR: ExecutionVerdict.SYSTEM_ERROR,
    }
    return mapping.get(exit_class, ExecutionVerdict.SYSTEM_ERROR)


class ExecutionEngine:
    """Orchestrates compilation, execution, judging, and sandbox cleanup."""

    def __init__(self, provider: ExecutionProvider) -> None:
        self._provider = provider

    def execute_request(
        self,
        request: ExecutionRequest,
        execution_id: str,
        execution_generation: int = 1,
        limits: Optional[ExecutionLimits] = None,
        is_cancelled: Optional[Callable[[], bool]] = None,
    ) -> ExecutionOutcome:
        limits = limits or ExecutionLimits()
        runtime = get_runtime(request.language)

        source_bytes = request.source_code.encode("utf-8")
        if len(source_bytes) > limits.max_source_bytes:
            raise ValueError(f"Source code exceeds limit of {limits.max_source_bytes} bytes")
        if len(request.stdin.encode("utf-8")) > limits.max_input_bytes:
            raise ValueError(f"Input exceeds limit of {limits.max_input_bytes} bytes")

        if is_cancelled and is_cancelled():
            return ExecutionOutcome(
                execution_id=execution_id,
                verdict=ExecutionVerdict.CANCELLED,
                provider=self._provider.provider_name,
            )

        effective_limits = limits.model_copy(
            update={
                "wall_time_seconds": min(limits.wall_time_seconds, runtime.run_timeout_seconds),
                "memory_mb": min(limits.memory_mb, runtime.default_memory_mb),
            }
        )

        session = self._provider.provision(
            runtime=runtime,
            limits=effective_limits,
            execution_id=execution_id,
            execution_generation=execution_generation,
        )

        try:
            self._provider.write_source(session, runtime.source_filename, source_bytes)

            compile_stdout = ""
            compile_stderr = ""
            compile_duration_ms = 0

            # Distinct compilation stage
            if runtime.compile_command is not None:
                comp_res: ExecutionResult = self._provider.run_command(
                    session=session,
                    command=runtime.compile_command,
                    timeout_seconds=runtime.compile_timeout_seconds,
                    limits=effective_limits,
                )
                compile_stdout = comp_res.stdout
                compile_stderr = comp_res.stderr
                compile_duration_ms = comp_res.duration_ms
                if not comp_res.success:
                    verdict = (
                        ExecutionVerdict.TIME_LIMIT_EXCEEDED
                        if comp_res.exit_class == ExitClass.TIMEOUT
                        else ExecutionVerdict.COMPILATION_ERROR
                    )
                    return ExecutionOutcome(
                        execution_id=execution_id,
                        verdict=verdict,
                        exit_code=comp_res.exit_code,
                        compile_stdout=compile_stdout,
                        compile_stderr=compile_stderr,
                        compile_duration_ms=compile_duration_ms,
                        provider=self._provider.provider_name,
                        error=comp_res.error,
                    )

            if is_cancelled and is_cancelled():
                return ExecutionOutcome(
                    execution_id=execution_id,
                    verdict=ExecutionVerdict.CANCELLED,
                    compile_stdout=compile_stdout,
                    compile_stderr=compile_stderr,
                    compile_duration_ms=compile_duration_ms,
                    provider=self._provider.provider_name,
                )

            # Run mode
            if request.mode == ExecutionMode.RUN:
                run_res = self._provider.run_command(
                    session=session,
                    command=runtime.run_command,
                    timeout_seconds=effective_limits.wall_time_seconds,
                    limits=effective_limits,
                    stdin_data=request.stdin,
                )
                return ExecutionOutcome(
                    execution_id=execution_id,
                    verdict=map_exit_class_to_verdict(run_res.exit_class),
                    exit_code=run_res.exit_code,
                    stdout=run_res.stdout,
                    stderr=run_res.stderr,
                    compile_stdout=compile_stdout,
                    compile_stderr=compile_stderr,
                    compile_duration_ms=compile_duration_ms,
                    duration_ms=run_res.duration_ms,
                    stdout_truncated=run_res.stdout_truncated,
                    stderr_truncated=run_res.stderr_truncated,
                    provider=self._provider.provider_name,
                    error=run_res.error,
                )

            # Judge mode
            test_results: List[TestCaseResult] = []
            overall_verdict = ExecutionVerdict.ACCEPTED
            total_duration_ms = 0
            passed_count = 0

            for tc in request.test_cases:
                if is_cancelled and is_cancelled():
                    overall_verdict = ExecutionVerdict.CANCELLED
                    break

                tc_res = self._provider.run_command(
                    session=session,
                    command=runtime.run_command,
                    timeout_seconds=effective_limits.wall_time_seconds,
                    limits=effective_limits,
                    stdin_data=tc.stdin,
                )
                total_duration_ms += tc_res.duration_ms

                if tc_res.success:
                    matched = compare_outputs(tc_res.stdout, tc.expected_output, request.comparison_policy)
                    tc_verdict = ExecutionVerdict.ACCEPTED if matched else ExecutionVerdict.WRONG_ANSWER
                else:
                    matched = False
                    tc_verdict = map_exit_class_to_verdict(tc_res.exit_class)

                if matched:
                    passed_count += 1
                elif overall_verdict == ExecutionVerdict.ACCEPTED:
                    overall_verdict = tc_verdict

                test_results.append(
                    TestCaseResult(
                        case_id=tc.case_id,
                        passed=matched,
                        verdict=tc_verdict,
                        is_hidden=tc.is_hidden,
                        stdout=None if tc.is_hidden else tc_res.stdout,
                        stderr=None if tc.is_hidden else tc_res.stderr,
                        expected_output=None if tc.is_hidden else tc.expected_output,
                        exit_code=tc_res.exit_code,
                        duration_ms=tc_res.duration_ms,
                    )
                )

                if not matched and request.stop_on_first_failure:
                    break

            return ExecutionOutcome(
                execution_id=execution_id,
                verdict=overall_verdict,
                compile_stdout=compile_stdout,
                compile_stderr=compile_stderr,
                compile_duration_ms=compile_duration_ms,
                duration_ms=total_duration_ms,
                test_results=test_results,
                passed_count=passed_count,
                total_count=len(request.test_cases),
                provider=self._provider.provider_name,
            )
        finally:
            cleaned = self._provider.terminate(session)
            if not cleaned:
                logger.warning(
                    "Sandbox cleanup failed for execution_id=%s sandbox_id=%s",
                    execution_id,
                    session.sandbox_id,
                )
