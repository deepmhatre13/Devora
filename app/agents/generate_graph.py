from __future__ import annotations

import hashlib
import logging
import time
import uuid
from typing import Optional

logger = logging.getLogger("devora.pipeline")

MAX_GENERATION_ATTEMPTS = 3

from app.agents.state import AttemptSummary, GenerateState
from app.core.models import ModelGateway
from app.core.retry_policy import RetryDecision, RetryPolicy
from app.domain.models import ErrorClass, ErrorReport, ExecutionResult, ExitClass
from app.services.approval import ApprovalService
from app.services.artifacts import ArtifactService
from app.services.generation import ArtifactFormatError, parse_generation_artifact
from app.services.sandbox import SandboxExecutor
from app.services.secrets import scan_content
from app.services.testing import classify_execution_error, validate_tests_sanity
from app.services.validation import validate_artifact_static


class DevoraPipeline:
    """Orchestrates generation, static/test validation, sandbox execution, sealing, and approval prep."""

    def __init__(
        self,
        gateway: ModelGateway,
        sandbox: SandboxExecutor,
        artifacts: ArtifactService,
        approvals: ApprovalService,
        retry_policy: Optional[RetryPolicy] = None,
        known_secrets: Optional[list[str]] = None,
    ):
        self.gateway = gateway
        self.sandbox = sandbox
        self.artifacts = artifacts
        self.approvals = approvals
        self.policy = retry_policy or RetryPolicy()
        self.known_secrets = known_secrets

    def run(self, initial_state: GenerateState) -> GenerateState:
        state = initial_state.model_copy(deep=True)
        start_time = time.monotonic()
        tokens_used = 0
        recent_sigs: list[str] = []

        max_attempts = min(self.policy.max_generations, MAX_GENERATION_ATTEMPTS)
        while state.terminal_reason is None and state.attempts < max_attempts:
            state.attempts += 1
            prompt = (
                "Generate a Python project as a single valid JSON object matching this exact schema:\n"
                "{\n"
                '  "files": [{"path": "main.py", "content": "<python code>"}],\n'
                '  "entrypoint": "main.py",\n'
                '  "dependencies": [],\n'
                '  "tests": [{"path": "test_main.py", "content": "<pytest tests with assert>"}],\n'
                '  "readme": "# Title\\n...",\n'
                '  "repo_name_slug": "short-kebab-slug"\n'
                "}\n"
                "Rules: Return ONLY valid JSON. Include at least one pytest test_* function with an assert. "
                "Decide the repository structure based on the request complexity: for simple scripts, "
                "use main.py + test_main.py + README.md; for multi-component requests (e.g., frontend + backend, "
                "web apps, APIs), generate a proper multi-file repository (e.g., backend/, frontend/, main.py, tests/). "
                "Use only Python standard library unless necessary. "
                "Do not use input(). Do not start a blocking server or infinite loop in main.py; "
                "the entrypoint must run non-interactively and exit cleanly within a few seconds. "
                "If generating a frontend UI, ensure interactive logic works client-side in JavaScript "
                "(or falls back to client-side JS if fetch() fails) so static previews work without a live server.\n"
                f"User request: {state.request}\n"
                + (
                    f"Previous error ({state.last_error.error_class.value}): {state.last_error.truncated_traceback}"
                    if state.last_error
                    else ""
                )
            )
            resp = self.gateway.invoke(prompt)
            state.model_used = resp.model_id
            tokens_used += resp.tokens_in + resp.tokens_out

            try:
                artifact = parse_generation_artifact(resp.content, finish_reason=resp.finish_reason)
            except ArtifactFormatError as exc:
                logger.warning("Run %s attempt %s format error: %s", state.run_id, state.attempts, exc)
                state.format_repairs += 1
                decision = self.policy.evaluate(
                    succeeded=False,
                    attempts=state.attempts,
                    format_repairs=state.format_repairs,
                    tokens_used=tokens_used,
                    elapsed_seconds=time.monotonic() - start_time,
                    recent_signatures=recent_sigs,
                    is_format_error=True,
                )
                state.history.append(AttemptSummary(attempt=state.attempts, model_used=resp.model_id))
                if decision != RetryDecision.RETRY:
                    state.terminal_reason = decision.value
                continue

            static_rep = validate_artifact_static(artifact)
            test_issues = validate_tests_sanity(artifact)
            if not static_rep.passed or test_issues:
                all_issues = [*static_rep.issues, *test_issues]
                err_cls = ErrorClass.SYNTAX if not static_rep.syntax_ok else (
                    ErrorClass.MISSING_DEP if not static_rep.imports_ok else ErrorClass.NO_TESTS
                )
                sig = hashlib.sha256(f"{err_cls.value}:{'|'.join(all_issues)}".encode("utf-8")).hexdigest()[:16]
                state.last_exit_class = ExitClass.NONZERO_EXIT
                state.last_error = ErrorReport(
                    error_class=err_cls,
                    signature=sig,
                    truncated_traceback="\n".join(all_issues)[:2000],
                )
                recent_sigs.append(sig)
                decision = self.policy.evaluate(
                    succeeded=False,
                    attempts=state.attempts,
                    format_repairs=state.format_repairs,
                    tokens_used=tokens_used,
                    elapsed_seconds=time.monotonic() - start_time,
                    recent_signatures=recent_sigs,
                )
                state.history.append(
                    AttemptSummary(
                        attempt=state.attempts,
                        model_used=resp.model_id,
                        exit_class=ExitClass.NONZERO_EXIT,
                        error_signature=sig,
                    )
                )
                if decision != RetryDecision.RETRY:
                    state.terminal_reason = decision.value
                continue

            file_bytes = artifact.to_file_bytes()
            if scan_content(file_bytes, known_secrets=self.known_secrets):
                state.terminal_reason = "SECRET_SCAN_BLOCKED"
                state.history.append(AttemptSummary(attempt=state.attempts, model_used=resp.model_id))
                break

            exec_id = str(uuid.uuid4())
            exec_res: ExecutionResult = self.sandbox.execute(
                file_bytes, ["python", artifact.entrypoint], run_id=state.run_id, exec_id=exec_id
            )
            state.execution_id = exec_id
            state.last_exit_class = exec_res.exit_class

            if not exec_res.success:
                logger.warning("Run %s attempt %s sandbox error (%s): %s", state.run_id, state.attempts, exec_res.exit_class.value, exec_res.error)
                err_report = classify_execution_error(exec_res)
                state.last_error = err_report
                recent_sigs.append(err_report.signature)
                decision = self.policy.evaluate(
                    succeeded=False,
                    attempts=state.attempts,
                    format_repairs=state.format_repairs,
                    tokens_used=tokens_used,
                    elapsed_seconds=time.monotonic() - start_time,
                    recent_signatures=recent_sigs,
                )
                state.history.append(
                    AttemptSummary(
                        attempt=state.attempts,
                        model_used=resp.model_id,
                        exit_class=exec_res.exit_class,
                        error_signature=err_report.signature,
                    )
                )
                if decision != RetryDecision.RETRY:
                    state.terminal_reason = decision.value
                continue

            sealed = self.artifacts.seal_artifact(state.run_id, file_bytes)
            approval = self.approvals.create_approval(
                run_id=state.run_id,
                execution_id=exec_id,
                exit_class=exec_res.exit_class,
                artifact_manifest_sha256=sealed.manifest_sha256,
                user_id=state.user_id,
            )
            state.artifact_id = sealed.artifact_id
            state.artifact_manifest_sha256 = sealed.manifest_sha256
            state.artifact_storage_path = sealed.storage_path
            state.approval_id = approval.approval_id
            state.last_error = None
            state.terminal_reason = "READY_FOR_APPROVAL"
            state.history.append(
                AttemptSummary(
                    attempt=state.attempts,
                    model_used=resp.model_id,
                    artifact_manifest_sha256=sealed.manifest_sha256,
                    exit_class=ExitClass.OK,
                )
            )
            break

        if state.terminal_reason is None:
            state.terminal_reason = RetryDecision.FAILED_EXHAUSTED.value
        return state
