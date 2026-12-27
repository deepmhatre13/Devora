from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app.domain.models import ExecutionResult, ExitClass, GenerationArtifact
from app.runtime.models import (
    QualityGatePolicy,
    RuntimeProfile,
    ValidationPipelineResult,
    ValidationStageResult,
    ValidationStageStatus,
)
from app.services.sandbox import SandboxExecutor, SandboxLimits
from app.services.validation import validate_artifact_static


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _check_html_css_static(files: Dict[str, str]) -> List[str]:
    findings: List[str] = []
    html_files = {p: c for p, c in files.items() if p.lower().endswith((".html", ".htm"))}
    if not html_files:
        findings.append("No HTML file found in project.")
        return findings

    all_paths = {p.lstrip("./") for p in files.keys()}
    for path, content in html_files.items():
        lower = content.lower()
        if "<html" not in lower:
            findings.append(f"{path}: missing <html> root element.")
        if "<body" not in lower:
            findings.append(f"{path}: missing <body> element.")
        # Check local asset references (src="..." and href="...")
        for match in re.finditer(r'(?:src|href)=["\']([^"\']+)["\']', content, re.IGNORECASE):
            ref = match.group(1).strip()
            if not ref or ref.startswith(("http://", "https://", "//", "#", "data:", "mailto:")):
                continue
            clean_ref = ref.split("?")[0].split("#")[0].lstrip("./")
            if clean_ref and clean_ref not in all_paths:
                findings.append(f"{path}: broken local asset reference {ref!r}")

    for path, content in files.items():
        if path.lower().endswith(".css"):
            if content.count("{") != content.count("}"):
                findings.append(f"{path}: unbalanced CSS braces '{{' and '}}'.")
    return findings


def _check_js_ts_static(profile: RuntimeProfile, files: Dict[str, str]) -> List[str]:
    findings: List[str] = []
    if "package.json" in files:
        try:
            pkg = json.loads(files["package.json"])
            if not isinstance(pkg, dict):
                findings.append("package.json must be a JSON object.")
        except json.JSONDecodeError as exc:
            findings.append(f"package.json invalid JSON: {exc.msg}")
    elif profile.runtime_id in ("react", "nextjs"):
        findings.append(f"{profile.runtime_id} project requires package.json.")

    if profile.runtime_id == "typescript" and "tsconfig.json" in files:
        try:
            json.loads(files["tsconfig.json"])
        except json.JSONDecodeError as exc:
            findings.append(f"tsconfig.json invalid JSON: {exc.msg}")
    return findings


def run_validation_pipeline(
    profile: RuntimeProfile,
    artifact: GenerationArtifact,
    sandbox: Optional[SandboxExecutor] = None,
    policy: Optional[QualityGatePolicy] = None,
) -> ValidationPipelineResult:
    """
    Execute profile-aware validation stages and evaluate the quality gate.
    Never converts NOT_APPLICABLE or UNSUPPORTED into PASSED.
    """
    policy = policy or QualityGatePolicy()
    t0 = time.monotonic()
    stages: List[ValidationStageResult] = []
    blocked: List[str] = []

    file_map: Dict[str, str] = {f.path: f.content for f in [*artifact.files, *artifact.tests]}

    # 1. Structure validation
    s_start = _now()
    struct_findings: List[str] = []
    for req in profile.required_files:
        if req not in file_map:
            struct_findings.append(f"Missing required file: {req}")
    if not artifact.files:
        struct_findings.append("Project contains no source files.")
    stages.append(
        ValidationStageResult(
            stage_id="structure",
            stage_name="Project Structure",
            status=ValidationStageStatus.FAILED if struct_findings else ValidationStageStatus.PASSED,
            started_at=s_start,
            completed_at=_now(),
            findings=struct_findings,
            failure_reason="; ".join(struct_findings) if struct_findings else None,
        )
    )
    if struct_findings:
        blocked.append("Project structure validation failed.")

    # 2. Static analysis
    sa_start = _now()
    sa_findings: List[str] = []
    if profile.runtime_id == "python":
        rep = validate_artifact_static(artifact)
        sa_findings.extend(rep.issues)
    elif profile.runtime_id == "html_css":
        sa_findings.extend(_check_html_css_static(file_map))
    elif profile.runtime_id in ("javascript", "typescript", "react", "nextjs"):
        sa_findings.extend(_check_js_ts_static(profile, file_map))
    elif profile.runtime_id in ("c", "cpp"):
        if not any(p.endswith(tuple(profile.extensions)) for p in file_map):
            sa_findings.append(f"No {profile.display_name} source files found.")
    elif profile.runtime_id == "java":
        if not any(p.endswith(".java") for p in file_map):
            sa_findings.append("No .java source files found.")

    stages.append(
        ValidationStageResult(
            stage_id="static_analysis",
            stage_name="Static Analysis",
            status=ValidationStageStatus.FAILED if sa_findings else ValidationStageStatus.PASSED,
            started_at=sa_start,
            completed_at=_now(),
            findings=sa_findings,
            failure_reason="; ".join(sa_findings) if sa_findings else None,
        )
    )
    if sa_findings:
        blocked.append("Static analysis failed.")

    # 3. Sandbox execution / compilation / tests (when sandbox is provided and profile executes)
    if sandbox is not None and profile.capabilities.execution and profile.sandbox_image != "none":
        ex_start = _now()
        try:
            payload = {f.path: f.content.encode("utf-8") for f in [*artifact.files, *artifact.tests]}
            exec_res: ExecutionResult = sandbox.execute(
                files=payload,
                entrypoint=artifact.entrypoint,
                limits=SandboxLimits(
                    timeout_seconds=profile.timeout_seconds,
                    mem_limit=profile.mem_limit,
                    nano_cpus=profile.nano_cpus,
                    pids_limit=profile.pids_limit,
                ),
            )
            ex_passed = exec_res.exit_class == ExitClass.OK
            stages.append(
                ValidationStageResult(
                    stage_id="runtime",
                    stage_name="Sandbox Execution",
                    status=ValidationStageStatus.PASSED if ex_passed else (
                        ValidationStageStatus.TIMED_OUT if exec_res.exit_class == ExitClass.TIMEOUT else ValidationStageStatus.FAILED
                    ),
                    started_at=ex_start,
                    completed_at=_now(),
                    duration_ms=exec_res.duration_ms,
                    exit_code=exec_res.exit_code,
                    stdout=exec_res.stdout,
                    stderr=exec_res.stderr,
                    failure_reason=None if ex_passed else f"Execution failed ({exec_res.exit_class.value})",
                )
            )
            if not ex_passed and policy.require_runtime:
                blocked.append(f"Runtime execution failed ({exec_res.exit_class.value}).")
        except Exception as exc:
            stages.append(
                ValidationStageResult(
                    stage_id="runtime",
                    stage_name="Sandbox Execution",
                    status=ValidationStageStatus.FAILED,
                    started_at=ex_start,
                    completed_at=_now(),
                    failure_reason=str(exc),
                )
            )
            if policy.require_runtime:
                blocked.append(f"Sandbox execution error: {exc}")
    elif not profile.capabilities.execution:
        stages.append(
            ValidationStageResult(
                stage_id="runtime",
                stage_name="Sandbox Execution",
                status=ValidationStageStatus.NOT_APPLICABLE,
                started_at=_now(),
                completed_at=_now(),
            )
        )

    total_ms = int((time.monotonic() - t0) * 1000)
    return ValidationPipelineResult(
        profile_id=profile.runtime_id,
        passed=len(blocked) == 0,
        stages=stages,
        blocked_reasons=blocked,
        total_duration_ms=total_ms,
    )
