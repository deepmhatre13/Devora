from enum import Enum
import posixpath
import re
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


class ExitClass(str, Enum):
    """Classification of a sandboxed execution outcome."""

    OK = "OK"
    NONZERO_EXIT = "NONZERO_EXIT"
    TIMEOUT = "TIMEOUT"
    OOM_KILLED = "OOM_KILLED"
    SIGNALED = "SIGNALED"
    DOCKER_ERROR = "DOCKER_ERROR"
    OUTPUT_TRUNCATED = "OUTPUT_TRUNCATED"


class ExecutionResult(BaseModel):
    """Typed result of executing untrusted code in the sandbox."""

    exit_code: int
    exit_class: ExitClass
    duration_ms: int = Field(ge=0)
    stdout: str = ""
    stderr: str = ""
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    error: str = ""

    @property
    def success(self) -> bool:
        """True if and only if execution completed with ExitClass.OK."""
        return self.exit_class == ExitClass.OK


MAX_ARTIFACT_FILES = 50
MAX_FILE_BYTES = 512 * 1024  # 512 KB per file
MAX_TOTAL_ARTIFACT_BYTES = 2 * 1024 * 1024  # 2 MB total


class ArtifactFile(BaseModel):
    """A single generated file inside a GenerationArtifact."""

    path: str = Field(min_length=1, max_length=256)
    content: str

    @field_validator("path")
    @classmethod
    def validate_safe_path(cls, v: str) -> str:
        if v.startswith("/") or v.startswith("\\"):
            raise ValueError(f"Absolute path not allowed: {v!r}")
        if ":" in v.split("/")[0]:
            raise ValueError(f"Drive-prefixed path not allowed: {v!r}")
        norm = posixpath.normpath(v.replace("\\", "/"))
        if norm in (".", "..") or norm.startswith("../") or "/../" in norm:
            raise ValueError(f"Path traversal not allowed: {v!r}")
        return norm

    @field_validator("content")
    @classmethod
    def validate_non_binary_and_size(cls, v: str) -> str:
        if "\x00" in v:
            raise ValueError("Binary/null-byte content is not allowed")
        if len(v.encode("utf-8")) > MAX_FILE_BYTES:
            raise ValueError(f"File exceeds max size of {MAX_FILE_BYTES} bytes")
        return v


class GenerationArtifact(BaseModel):
    """Schema-validated, multi-file project artifact produced by the generator."""

    files: List[ArtifactFile] = Field(min_length=1, max_length=MAX_ARTIFACT_FILES)
    entrypoint: str = Field(default="main.py", min_length=1)
    dependencies: List[str] = Field(default_factory=list)
    tests: List[ArtifactFile] = Field(default_factory=list)
    readme: str = Field(min_length=1)
    repo_name_slug: str = Field(min_length=1, max_length=64)

    @field_validator("repo_name_slug")
    @classmethod
    def validate_slug(cls, v: str) -> str:
        slug = re.sub(r"[^a-z0-9-]", "-", v.strip().lower()).strip("-")
        if not slug:
            raise ValueError("repo_name_slug must contain alphanumeric characters")
        return slug

    @model_validator(mode="after")
    def validate_artifact_invariants(self) -> "GenerationArtifact":
        seen_lower: set[str] = set()
        total_bytes = 0
        all_paths: set[str] = set()

        for f in [*self.files, *self.tests]:
            lowered = f.path.lower()
            if lowered in seen_lower:
                raise ValueError(f"Duplicate path (case-insensitive): {f.path!r}")
            seen_lower.add(lowered)
            all_paths.add(f.path)
            total_bytes += len(f.content.encode("utf-8"))

        if total_bytes > MAX_TOTAL_ARTIFACT_BYTES:
            raise ValueError(f"Total artifact size exceeds {MAX_TOTAL_ARTIFACT_BYTES} bytes")

        if self.entrypoint not in all_paths:
            raise ValueError(f"Entrypoint {self.entrypoint!r} not found in files")

        return self

    def to_file_bytes(self) -> Dict[str, bytes]:
        """Convert all files, tests, and README.md into a path->bytes mapping for sealing."""
        out: Dict[str, bytes] = {}
        for f in self.files:
            out[f.path] = f.content.encode("utf-8")
        for t in self.tests:
            out[t.path] = t.content.encode("utf-8")
        out["README.md"] = self.readme.encode("utf-8")
        return out


class ErrorClass(str, Enum):
    SYNTAX = "SYNTAX"
    MISSING_DEP = "MISSING_DEP"
    DISALLOWED_DEP = "DISALLOWED_DEP"
    TEST_FAIL = "TEST_FAIL"
    NO_TESTS = "NO_TESTS"
    TIMEOUT = "TIMEOUT"
    OOM = "OOM"
    CRASH = "CRASH"
    FORMAT = "FORMAT"


class ErrorReport(BaseModel):
    error_class: ErrorClass
    signature: str
    failing_tests: List[str] = Field(default_factory=list)
    truncated_traceback: str = ""


class ValidationReport(BaseModel):
    passed: bool
    syntax_ok: bool = True
    imports_ok: bool = True
    tests_ok: bool = True
    issues: List[str] = Field(default_factory=list)
    advisory_warnings: List[str] = Field(default_factory=list)
