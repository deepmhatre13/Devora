from __future__ import annotations

from typing import Annotated, List, Literal, Optional
import operator

from pydantic import BaseModel, Field

from app.domain.models import ErrorReport, ExitClass


class AttemptSummary(BaseModel):
    """Compact per-attempt summary stored in graph state (no bulky blobs)."""

    attempt: int
    model_used: str
    artifact_manifest_sha256: Optional[str] = None
    exit_class: Optional[ExitClass] = None
    error_signature: Optional[str] = None


class GenerateState(BaseModel):
    """Typed pipeline state storing references and hashes rather than raw code blobs."""

    schema_version: int = 1
    run_id: str
    user_id: Optional[str] = None
    request: str

    attempts: int = 0
    format_repairs: int = 0
    model_used: str = ""

    artifact_id: Optional[str] = None
    artifact_manifest_sha256: Optional[str] = None
    artifact_storage_path: Optional[str] = None
    execution_id: Optional[str] = None
    approval_id: Optional[str] = None

    last_exit_class: Optional[ExitClass] = None
    last_error: Optional[ErrorReport] = None
    decision: Optional[Literal["Approve", "Reject"]] = None
    terminal_reason: Optional[str] = None

    history: Annotated[List[AttemptSummary], operator.add] = Field(default_factory=list)
