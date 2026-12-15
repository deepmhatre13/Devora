from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class RetryDecision(str, Enum):
    RETRY = "RETRY"
    APPROVE = "APPROVE"
    FAILED_EXHAUSTED = "FAILED_EXHAUSTED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    NO_PROGRESS = "NO_PROGRESS"


class RetryPolicy(BaseModel):
    """Config-driven bounded retry and budget policy."""

    max_generations: int = Field(default=3, ge=1, le=10)
    max_format_repairs: int = Field(default=2, ge=0, le=5)
    max_tokens: int = Field(default=50_000, ge=1000)
    max_wall_clock_seconds: float = Field(default=120.0, ge=5.0)

    def evaluate(
        self,
        *,
        succeeded: bool,
        attempts: int,
        format_repairs: int,
        tokens_used: int,
        elapsed_seconds: float,
        recent_signatures: List[str],
        is_format_error: bool = False,
    ) -> RetryDecision:
        if succeeded:
            return RetryDecision.APPROVE

        if tokens_used >= self.max_tokens or elapsed_seconds >= self.max_wall_clock_seconds:
            return RetryDecision.BUDGET_EXCEEDED

        if len(recent_signatures) >= 2 and recent_signatures[-1] == recent_signatures[-2]:
            return RetryDecision.NO_PROGRESS

        if is_format_error:
            if format_repairs >= self.max_format_repairs:
                return RetryDecision.FAILED_EXHAUSTED
            return RetryDecision.RETRY

        if attempts >= self.max_generations:
            return RetryDecision.FAILED_EXHAUSTED

        return RetryDecision.RETRY
