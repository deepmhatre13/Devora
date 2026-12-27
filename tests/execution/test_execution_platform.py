from __future__ import annotations

from typing import Dict, List
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.config import ConfigValidationError, Settings
from app.db.database import Database
from app.domain.models import ExecutionResult, ExitClass
from app.execution.judge import ExecutionEngine, compare_outputs
from app.execution.models import (
    ComparisonPolicy,
    ExecutionLimits,
    ExecutionMode,
    ExecutionRequest,
    ExecutionVerdict,
    RuntimeDefinition,
    SandboxSession,
    TestCaseInput,
)
from app.execution.provider import (
    DockerExecutionProvider,
    ExecutionProvider,
    FirecrackerExecutionProvider,
    InsecureConfigurationError,
)
from app.execution.runtimes import UnsupportedLanguageError, get_runtime, list_runtimes


class FakeExecutionProvider(ExecutionProvider):
    """Deterministic in-memory provider for unit/integration testing."""

    provider_name = "fake"

    def __init__(self, responses: List[ExecutionResult], terminate_ok: bool = True) -> None:
        self.responses = list(responses)
        self.terminate_ok = terminate_ok
        self.commands_run: List[List[str]] = []
        self.terminated_sessions: List[str] = []
        self.written_files: Dict[str, bytes] = {}

    def provision(
        self,
        runtime: RuntimeDefinition,
        limits: ExecutionLimits,
        execution_id: str,
        execution_generation: int,
    ) -> SandboxSession:
        return SandboxSession(
            sandbox_id=f"fake-{execution_id}",
            execution_id=execution_id,
            execution_generation=execution_generation,
            provider=self.provider_name,
            status="running",
        )

    def write_source(self, session: SandboxSession, filename: str, content: bytes) -> None:
        self.written_files[filename] = content

    def run_command(
        self,
        session: SandboxSession,
        command: List[str],
        timeout_seconds: int,
        limits: ExecutionLimits,
        stdin_data: str = "",
    ) -> ExecutionResult:
        self.commands_run.append(command)
        if not self.responses:
            return ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=1, stdout="")
        return self.responses.pop(0)

    def terminate(self, session: SandboxSession) -> bool:
        self.terminated_sessions.append(session.sandbox_id)
        session.status = "terminated" if self.terminate_ok else "cleanup_failed"
        return self.terminate_ok


def test_insecure_docker_configuration_rejected() -> None:
    with pytest.raises(InsecureConfigurationError):
        DockerExecutionProvider(network_disabled=False)
    with pytest.raises(InsecureConfigurationError):
        DockerExecutionProvider(privileged=True)


def test_firecracker_fails_closed_on_unsupported_host() -> None:
    import os

    if os.name != "posix" or not os.path.exists("/dev/kvm"):
        with pytest.raises(ConfigValidationError):
            FirecrackerExecutionProvider()


def test_docker_provider_enforces_hardened_container_flags() -> None:
    mock_client = MagicMock()
    mock_container = MagicMock()
    mock_container.id = "ctr-123"
    mock_client.containers.create.return_value = mock_container

    provider = DockerExecutionProvider(client=mock_client)
    runtime = get_runtime("python312")
    session = provider.provision(runtime, ExecutionLimits(), "exec-1", 1)

    assert session.sandbox_id == "ctr-123"
    kwargs = mock_client.containers.create.call_args.kwargs
    assert kwargs["network_disabled"] is True
    assert kwargs["read_only"] is True
    assert kwargs["cap_drop"] == ["ALL"]
    assert kwargs["security_opt"] == ["no-new-privileges:true"]
    assert kwargs["user"] == "65534:65534"
    assert kwargs["pids_limit"] == 32
    assert provider.terminate(session) is True
    mock_container.remove.assert_called_once_with(force=True)


def test_runtime_registry_languages_and_rejection() -> None:
    langs = {r.language for r in list_runtimes()}
    assert {"cpp17", "cpp20", "python312", "javascript", "java"}.issubset(langs)
    with pytest.raises(UnsupportedLanguageError):
        get_runtime("brainfuck")


def test_compilation_failure_skips_execution() -> None:
    provider = FakeExecutionProvider(
        responses=[
            ExecutionResult(exit_code=1, exit_class=ExitClass.NONZERO_EXIT, duration_ms=12, stderr="syntax error")
        ]
    )
    engine = ExecutionEngine(provider)
    outcome = engine.execute_request(
        ExecutionRequest(language="cpp17", source_code="int main( {}"),
        execution_id="exec-comp-err",
    )
    assert outcome.verdict == ExecutionVerdict.COMPILATION_ERROR
    assert len(provider.commands_run) == 1
    assert len(provider.terminated_sessions) == 1


def test_judge_mode_accepted_and_hidden_test_confidentiality() -> None:
    provider = FakeExecutionProvider(
        responses=[
            ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=5, stdout="42\n"),
            ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=6, stdout="100\n"),
        ]
    )
    engine = ExecutionEngine(provider)
    outcome = engine.execute_request(
        ExecutionRequest(
            language="python312",
            source_code="print(input())",
            mode=ExecutionMode.JUDGE,
            test_cases=[
                TestCaseInput(case_id="pub-1", stdin="42", expected_output="42", is_hidden=False),
                TestCaseInput(case_id="hid-1", stdin="100", expected_output="100", is_hidden=True),
            ],
        ),
        execution_id="exec-judge-ok",
    )
    assert outcome.verdict == ExecutionVerdict.ACCEPTED
    assert outcome.passed_count == 2
    assert outcome.total_count == 2
    assert outcome.test_results[0].stdout == "42\n"
    assert outcome.test_results[1].stdout is None
    assert outcome.test_results[1].expected_output is None


def test_judge_mode_wrong_answer_stops_on_first_failure() -> None:
    provider = FakeExecutionProvider(
        responses=[
            ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=5, stdout="99\n"),
            ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=5, stdout="100\n"),
        ]
    )
    engine = ExecutionEngine(provider)
    outcome = engine.execute_request(
        ExecutionRequest(
            language="python312",
            source_code="print(99)",
            mode=ExecutionMode.JUDGE,
            stop_on_first_failure=True,
            test_cases=[
                TestCaseInput(case_id="t1", stdin="1", expected_output="1"),
                TestCaseInput(case_id="t2", stdin="2", expected_output="2"),
            ],
        ),
        execution_id="exec-wa",
    )
    assert outcome.verdict == ExecutionVerdict.WRONG_ANSWER
    assert len(outcome.test_results) == 1


def test_output_comparison_policies() -> None:
    assert compare_outputs("hello  \n", "hello", ComparisonPolicy.STRIP_TRAILING_WHITESPACE) is True
    assert compare_outputs("hello  \n", "hello", ComparisonPolicy.EXACT) is False
    assert compare_outputs("a  b\nc", "abc", ComparisonPolicy.IGNORE_WHITESPACE) is True


def test_cancellation_before_and_during_execution() -> None:
    provider = FakeExecutionProvider(responses=[])
    engine = ExecutionEngine(provider)
    outcome = engine.execute_request(
        ExecutionRequest(language="python312", source_code="print(1)"),
        execution_id="exec-cancel",
        is_cancelled=lambda: True,
    )
    assert outcome.verdict == ExecutionVerdict.CANCELLED
    assert len(provider.commands_run) == 0


def test_api_executions_lifecycle_ownership_and_quota(tmp_path) -> None:
    db_path = str(tmp_path / "exec_api.db")
    Database(db_path).init_schema()
    settings = Settings(db_path=db_path, artifacts_dir=str(tmp_path / "artifacts"), max_concurrent_runs_per_user=1, enable_public_execution=True)
    app = create_app(settings)
    app.state.execution_provider = FakeExecutionProvider(
        responses=[ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=4, stdout="ok\n")]
    )
    client = TestClient(app)

    from app.api.security import create_user_with_api_key

    # Create two users
    user_a, token_a = create_user_with_api_key(Database(db_path), "alice@example.com")
    _user_b, token_b = create_user_with_api_key(Database(db_path), "bob@example.com")

    # List runtimes
    rt_res = client.get("/v1/execution/runtimes")
    assert rt_res.status_code == 200
    assert len(rt_res.json()) >= 5

    # Submit judge execution as Alice (enqueued, not executed in API process)
    sub = client.post(
        "/v1/executions",
        headers={"x-api-key": token_a},
        json={
            "language": "python312",
            "source_code": "print('ok')",
            "mode": "judge",
            "test_cases": [{"case_id": "h1", "stdin": "", "expected_output": "ok", "is_hidden": True}],
        },
    )
    assert sub.status_code == 201
    exec_id = sub.json()["execution_id"]
    assert sub.json()["status"] == "queued"

    # Process via ExecutionWorker
    from app.execution.worker import ExecutionWorker

    worker = ExecutionWorker(settings=settings, provider=app.state.execution_provider)
    assert worker.process_one() == exec_id

    # Verify persisted result
    res_get = client.get(f"/v1/executions/{exec_id}", headers={"x-api-key": token_a})
    assert res_get.status_code == 200
    assert res_get.json()["status"] == "completed"
    assert res_get.json()["verdict"] == "ACCEPTED"

    # Bob cannot access Alice's execution or tests
    assert client.get(f"/v1/executions/{exec_id}", headers={"x-api-key": token_b}).status_code == 404
    assert client.get(f"/v1/executions/{exec_id}/tests", headers={"x-api-key": token_b}).status_code == 404

    # Alice sees redacted hidden test output
    tests_res = client.get(f"/v1/executions/{exec_id}/tests", headers={"x-api-key": token_a})
    assert tests_res.status_code == 200
    assert tests_res.json()[0]["stdout"] is None
    assert tests_res.json()[0]["expected_output"] is None

    # Quota enforcement: insert an active running execution for Alice
    with Database(db_path).connect() as conn:
        conn.execute(
            """
            INSERT INTO code_executions (
                execution_id, user_id, language, mode, status, created_at, updated_at
            ) VALUES ('active-1', ?, 'python312', 'run', 'running', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
            """,
            (user_a,),
        )
        conn.commit()

    quota_res = client.post(
        "/v1/executions",
        headers={"x-api-key": token_a},
        json={"language": "python312", "source_code": "print(1)"},
    )
    assert quota_res.status_code == 429


def test_public_execution_disabled_by_default_returns_503(tmp_path) -> None:
    db_path = str(tmp_path / "exec_disabled.db")
    Database(db_path).init_schema()
    settings = Settings(db_path=db_path, artifacts_dir=str(tmp_path / "artifacts"))
    assert settings.enable_public_execution is False
    app = create_app(settings)
    client = TestClient(app)
    from app.api.security import create_user_with_api_key

    _, token = create_user_with_api_key(Database(db_path), "disabled@example.com")
    res = client.post(
        "/v1/executions",
        headers={"x-api-key": token},
        json={"language": "python312", "source_code": "print(1)"},
    )
    assert res.status_code == 503
