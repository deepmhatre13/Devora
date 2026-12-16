from __future__ import annotations

import json
import re
from typing import List, Literal

from pydantic import BaseModel, Field

from app.services.generation import extract_json_payload
from app.services.sandbox import ArchiveValidationError, _validate_rel_path


class PlanValidationError(ValueError):
    """Raised when a ProjectPlan fails schema or sandbox constraint validation."""


class PlanFile(BaseModel):
    path: str = Field(min_length=1, max_length=256)
    responsibility: str = Field(min_length=1, max_length=500)


class TestPlanItem(BaseModel):
    name: str = Field(min_length=1)
    asserts: str = Field(min_length=1)


class ProjectPlan(BaseModel):
    files: List[PlanFile] = Field(min_length=1)
    public_api: List[str] = Field(default_factory=list)
    edge_cases: List[str] = Field(default_factory=list)
    test_plan: List[TestPlanItem] = Field(default_factory=list)
    dependencies: List[str] = Field(default_factory=list)
    complexity: Literal["simple", "complex"] = "simple"


_FORBIDDEN_PLAN_PATTERNS = (
    (re.compile(r"\binput\s*\("), "Interactive input() is not supported in the sandbox"),
    (re.compile(r"\b(?:http_server|uvicorn\.run|app\.run|serve_forever)\b", re.I), "Blocking servers are not supported in the sandbox"),
    (re.compile(r"\b(?:requests\.get|urllib\.request|socket\.connect)\b", re.I), "Network calls are disabled in the sandbox"),
)


def validate_plan_constraints(plan: ProjectPlan) -> List[str]:
    """Return a list of sandbox/path constraint violations in a ProjectPlan."""
    issues: List[str] = []
    for f in plan.files:
        try:
            _validate_rel_path(f.path)
        except ArchiveValidationError as exc:
            issues.append(str(exc))

    combined = " ".join(
        [f.responsibility for f in plan.files] + plan.public_api + plan.edge_cases
    )
    for pattern, msg in _FORBIDDEN_PLAN_PATTERNS:
        if pattern.search(combined):
            issues.append(msg)

    return issues


def parse_project_plan(raw_text: str) -> ProjectPlan:
    """Parse and validate a ProjectPlan from model JSON output."""
    try:
        json_str = extract_json_payload(raw_text)
        data = json.loads(json_str)
        return ProjectPlan.model_validate(data)
    except Exception as exc:
        raise PlanValidationError(f"Invalid ProjectPlan: {exc}") from exc
