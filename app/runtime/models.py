from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class ValidationStageStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    UNSUPPORTED = "UNSUPPORTED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"


class ValidationStageResult(BaseModel):
    stage_id: str
    stage_name: str
    status: ValidationStageStatus = ValidationStageStatus.PENDING
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: int = 0
    exit_code: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    findings: List[str] = Field(default_factory=list)
    failure_reason: Optional[str] = None
    retryable: bool = True


class ValidationPipelineResult(BaseModel):
    profile_id: str
    passed: bool
    stages: List[ValidationStageResult] = Field(default_factory=list)
    blocked_reasons: List[str] = Field(default_factory=list)
    total_duration_ms: int = 0


class QualityGatePolicy(BaseModel):
    require_compilation: bool = True
    require_build: bool = True
    require_tests: bool = False
    require_runtime: bool = True
    block_on_critical_security: bool = True
    require_artifact_integrity: bool = True


class RuntimeCapabilities(BaseModel):
    code_generation: bool = True
    static_validation: bool = True
    type_checking: bool = False
    build: bool = False
    execution: bool = False
    test: bool = False
    browser_validation: bool = False
    preview: bool = False


class RuntimeProfile(BaseModel):
    runtime_id: str
    display_name: str
    languages: List[str]
    frameworks: List[str] = Field(default_factory=list)
    runtime_version: str
    extensions: List[str]
    sandbox_image: str
    build_command: Optional[List[str]] = None
    test_command: Optional[List[str]] = None
    exec_command: Optional[List[str]] = None
    static_analysis_command: Optional[List[str]] = None
    type_check_command: Optional[List[str]] = None
    dependency_files: List[str] = Field(default_factory=list)
    entrypoint_candidates: List[str] = Field(default_factory=list)
    required_files: List[str] = Field(default_factory=list)
    timeout_seconds: int = 15
    mem_limit: str = "256m"
    nano_cpus: int = 500_000_000
    pids_limit: int = 64
    capabilities: RuntimeCapabilities = Field(default_factory=RuntimeCapabilities)
    validation_stages: List[str] = Field(default_factory=list)
    quality_rules: List[str] = Field(default_factory=list)


class RuntimeClassification(BaseModel):
    profile_id: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    reasons: List[str] = Field(default_factory=list)
    unsupported_technology: Optional[str] = None
