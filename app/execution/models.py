from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class ExecutionVerdict(str, Enum):
    """Structured LeetCode-style execution verdict."""

    ACCEPTED = "ACCEPTED"
    WRONG_ANSWER = "WRONG_ANSWER"
    TIME_LIMIT_EXCEEDED = "TIME_LIMIT_EXCEEDED"
    MEMORY_LIMIT_EXCEEDED = "MEMORY_LIMIT_EXCEEDED"
    RUNTIME_ERROR = "RUNTIME_ERROR"
    COMPILATION_ERROR = "COMPILATION_ERROR"
    OUTPUT_LIMIT_EXCEEDED = "OUTPUT_LIMIT_EXCEEDED"
    SYSTEM_ERROR = "SYSTEM_ERROR"
    CANCELLED = "CANCELLED"


class ExecutionMode(str, Enum):
    """Supported execution modes."""

    RUN = "run"
    JUDGE = "judge"


class ComparisonPolicy(str, Enum):
    """Output comparison policy for judge mode."""

    STRIP_TRAILING_WHITESPACE = "strip_trailing_whitespace"
    EXACT = "exact"
    IGNORE_WHITESPACE = "ignore_whitespace"


class ExecutionLimits(BaseModel):
    """Strict resource and time limits enforced at the sandbox boundary."""

    cpu_time_seconds: int = Field(default=5, ge=1, le=60)
    wall_time_seconds: int = Field(default=10, ge=1, le=120)
    memory_mb: int = Field(default=256, ge=32, le=2048)
    max_processes: int = Field(default=32, ge=4, le=256)
    max_open_files: int = Field(default=64, ge=16, le=1024)
    max_disk_mb: int = Field(default=32, ge=4, le=512)
    max_output_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)
    max_stderr_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)
    max_input_bytes: int = Field(default=262_144, ge=1024, le=4_194_304)
    max_source_bytes: int = Field(default=65_536, ge=1024, le=524_288)


class RuntimeDefinition(BaseModel):
    """Immutable definition of a supported language runtime."""

    language: str = Field(min_length=1, max_length=32)
    version: str = Field(min_length=1, max_length=32)
    display_name: str = Field(min_length=1, max_length=64)
    source_filename: str = Field(min_length=1, max_length=64)
    binary_path: Optional[str] = None
    compile_command: Optional[List[str]] = None
    run_command: List[str] = Field(min_length=1)
    compile_timeout_seconds: int = Field(default=15, ge=1, le=60)
    run_timeout_seconds: int = Field(default=10, ge=1, le=60)
    default_memory_mb: int = Field(default=256, ge=32, le=2048)
    image: str = Field(min_length=1)
    supports_stdin: bool = True


class TestCaseInput(BaseModel):
    """Single test case for judge mode."""

    case_id: str = Field(min_length=1, max_length=64)
    stdin: str = ""
    expected_output: str = ""
    is_hidden: bool = False


class TestCaseResult(BaseModel):
    """Outcome of executing a single test case."""

    case_id: str
    passed: bool
    verdict: ExecutionVerdict
    is_hidden: bool = False
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    expected_output: Optional[str] = None
    exit_code: int = 0
    duration_ms: int = Field(default=0, ge=0)
    memory_kb: Optional[int] = None


class ExecutionRequest(BaseModel):
    """Validated request to execute or judge user-submitted code."""

    language: str = Field(min_length=1, max_length=32)
    source_code: str = Field(min_length=1)
    mode: ExecutionMode = ExecutionMode.RUN
    stdin: str = ""
    test_cases: List[TestCaseInput] = Field(default_factory=list)
    comparison_policy: ComparisonPolicy = ComparisonPolicy.STRIP_TRAILING_WHITESPACE
    stop_on_first_failure: bool = True

    @field_validator("source_code")
    @classmethod
    def validate_no_null_bytes(cls, v: str) -> str:
        if "\x00" in v:
            raise ValueError("Null bytes are not allowed in source_code")
        return v


class ExecutionOutcome(BaseModel):
    """Structured result of a complete execution or judge run."""

    execution_id: str
    verdict: ExecutionVerdict
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    compile_stdout: str = ""
    compile_stderr: str = ""
    compile_duration_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)
    memory_kb: Optional[int] = None
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    test_results: List[TestCaseResult] = Field(default_factory=list)
    passed_count: int = 0
    total_count: int = 0
    provider: str = "docker"
    error: str = ""


class SandboxSession(BaseModel):
    """Metadata for an active or terminated sandbox session."""

    sandbox_id: str
    execution_id: str
    execution_generation: int = Field(ge=1)
    provider: str
    status: Literal["creating", "running", "terminated", "cleanup_failed"] = "creating"
    metadata: Dict[str, Any] = Field(default_factory=dict)
