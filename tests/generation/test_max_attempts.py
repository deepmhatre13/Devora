import json
from pathlib import Path
from typing import Dict, List, Optional

import pytest

from app.agents.generate_graph import DevoraPipeline, MAX_GENERATION_ATTEMPTS
from app.agents.state import GenerateState
from app.core.models import ModelGateway, NonRetryableProviderError
from app.core.retry_policy import RetryPolicy
from app.db.database import Database
from app.domain.models import ExecutionResult, ExitClass
from app.services.approval import ApprovalService
from app.services.artifacts import ArtifactService
from app.services.sandbox import SandboxExecutor, SandboxLimits
from tests.fakes.fake_model import FakeModelOutput, ScriptedFakeModel


class FakeSandbox(SandboxExecutor):
    def __init__(self, results: List[ExecutionResult]):
        self._results = list(results)

    def execute(
        self,
        artifact_files: Dict[str, bytes],
        command: List[str],
        limits: Optional[SandboxLimits] = None,
        run_id: str = "unknown",
        exec_id: str = "unknown",
    ) -> ExecutionResult:
        return self._results.pop(0)


def _valid_json():
    return json.dumps(
        {
            "files": [{"path": "main.py", "content": "print('ok')\n"}],
            "entrypoint": "main.py",
            "dependencies": [],
            "tests": [{"path": "test_main.py", "content": "def test_ok():\n    assert True\n"}],
            "readme": "# App\n",
            "repo_name_slug": "demo-app",
        }
    )


def _setup(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    return db, ArtifactService(db, artifacts_root=tmp_path / "artifacts"), ApprovalService(db)


def test_attempt_1_succeeds(tmp_path: Path):
    _, artifacts, approvals = _setup(tmp_path)
    model = ScriptedFakeModel([FakeModelOutput(content=_valid_json())])
    gw = ModelGateway([("fake", model)])
    sbx = FakeSandbox([ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=10)])

    res = DevoraPipeline(gw, sbx, artifacts, approvals).run(GenerateState(run_id="r1", request="hi"))
    assert len(model.calls) == 1
    assert res.attempts == 1
    assert res.terminal_reason == "READY_FOR_APPROVAL"


def test_two_failures_third_succeeds(tmp_path: Path):
    _, artifacts, approvals = _setup(tmp_path)
    model = ScriptedFakeModel(
        [
            FakeModelOutput(content=_valid_json()),
            FakeModelOutput(content=_valid_json()),
            FakeModelOutput(content=_valid_json()),
        ]
    )
    gw = ModelGateway([("fake", model)])
    sbx = FakeSandbox(
        [
            ExecutionResult(exit_code=1, exit_class=ExitClass.NONZERO_EXIT, duration_ms=10, stderr="Err1"),
            ExecutionResult(exit_code=1, exit_class=ExitClass.NONZERO_EXIT, duration_ms=10, stderr="Err2"),
            ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=10),
        ]
    )

    res = DevoraPipeline(gw, sbx, artifacts, approvals).run(GenerateState(run_id="r3", request="hi"))
    assert len(model.calls) == 3
    assert res.attempts == 3
    assert res.terminal_reason == "READY_FOR_APPROVAL"


def test_all_three_attempts_fail_never_calls_fourth(tmp_path: Path):
    _, artifacts, approvals = _setup(tmp_path)
    model = ScriptedFakeModel(
        [
            FakeModelOutput(content=_valid_json()),
            FakeModelOutput(content=_valid_json()),
            FakeModelOutput(content=_valid_json()),
            FakeModelOutput(content=_valid_json()),
        ]
    )
    gw = ModelGateway([("fake", model)])
    sbx = FakeSandbox(
        [
            ExecutionResult(exit_code=1, exit_class=ExitClass.NONZERO_EXIT, duration_ms=10, stderr="Err1"),
            ExecutionResult(exit_code=1, exit_class=ExitClass.NONZERO_EXIT, duration_ms=10, stderr="Err2"),
            ExecutionResult(exit_code=1, exit_class=ExitClass.NONZERO_EXIT, duration_ms=10, stderr="Err3"),
        ]
    )

    # Even if policy has max_generations=5, MAX_GENERATION_ATTEMPTS=3 caps it at 3
    res = DevoraPipeline(
        gw, sbx, artifacts, approvals, retry_policy=RetryPolicy(max_generations=5)
    ).run(GenerateState(run_id="r4", request="hi"))

    assert MAX_GENERATION_ATTEMPTS == 3
    assert len(model.calls) == 3
    assert res.attempts == 3
    assert res.terminal_reason == "FAILED_EXHAUSTED"
    assert res.approval_id is None


def test_non_retryable_error_stops_immediately(tmp_path: Path):
    _, artifacts, approvals = _setup(tmp_path)
    model = ScriptedFakeModel([NonRetryableProviderError("401 invalid key")])
    gw = ModelGateway([("fake", model)])
    sbx = FakeSandbox([])

    with pytest.raises(NonRetryableProviderError):
        DevoraPipeline(gw, sbx, artifacts, approvals).run(GenerateState(run_id="r5", request="hi"))
    assert len(model.calls) == 1
