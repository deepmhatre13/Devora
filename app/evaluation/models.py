from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class Difficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class CaseOutcome(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    BLOCKED_INFRA = "blocked_infra"


class BenchmarkCase(BaseModel):
    case_id: str
    profile_id: str
    difficulty: Difficulty
    title: str
    requirements: str
    expected_files: List[str] = Field(default_factory=list)
    expect_valid: bool = True
    expected_failure_category: Optional[str] = None
    files: Dict[str, str] = Field(default_factory=dict)
    entrypoint: str = ""


class BenchmarkCaseResult(BaseModel):
    case_id: str
    profile_id: str
    difficulty: Difficulty
    outcome: CaseOutcome
    generated_ok: bool = False
    first_pass_build_ok: bool = False
    first_pass_test_ok: bool = False
    repaired_ok: bool = False
    repair_attempts: int = 0
    regression_count: int = 0
    duration_ms: int = 0
    artifact_sha256: Optional[str] = None
    failure_category: Optional[str] = None
    error_message: Optional[str] = None
    expected_valid: bool = True
    actual_valid: bool = False


class RateMetric(BaseModel):
    numerator: int
    denominator: int
    percentage: Optional[float] = None
    ci_low: Optional[float] = None
    ci_high: Optional[float] = None


class ConfusionMatrixMetrics(BaseModel):
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0
    precision: Optional[float] = None
    recall: Optional[float] = None
    f1: Optional[float] = None
    specificity: Optional[float] = None


class PerformanceStats(BaseModel):
    sample_size: int = 0
    min_ms: Optional[float] = None
    max_ms: Optional[float] = None
    mean_ms: Optional[float] = None
    median_ms: Optional[float] = None
    p90_ms: Optional[float] = None
    p95_ms: Optional[float] = None
    stddev_ms: Optional[float] = None


class BenchmarkRunSummary(BaseModel):
    benchmark_run_id: str
    mode: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    total_cases: int = 0
    executed_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    skipped_cases: int = 0
    blocked_infra_cases: int = 0
    results: List[BenchmarkCaseResult] = Field(default_factory=list)
