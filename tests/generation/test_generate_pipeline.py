import json
from pathlib import Path
from typing import Dict, List, Optional

from app.agents.generate_graph import DevoraPipeline
from app.agents.state import GenerateState
from app.core.models import ModelGateway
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


def test_generate_pipeline_repair_then_seal_and_prepare_approval(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    artifacts = ArtifactService(db, artifacts_root=tmp_path / "artifacts")
    approvals = ApprovalService(db)

    payload = json.dumps(
        {
            "files": [{"path": "main.py", "content": "print('ok')\n"}],
            "entrypoint": "main.py",
            "dependencies": [],
            "tests": [{"path": "test_main.py", "content": "def test_ok():\n    assert True\n"}],
            "readme": "# App\n",
            "repo_name_slug": "demo-app",
        }
    )

    fake_model = ScriptedFakeModel([FakeModelOutput(content=payload), FakeModelOutput(content=payload)])
    gateway = ModelGateway([("fake-llm", fake_model)])
    sandbox = FakeSandbox(
        [
            ExecutionResult(exit_code=1, exit_class=ExitClass.NONZERO_EXIT, duration_ms=10, stderr="ZeroDivisionError"),
            ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=10, stdout="ok\n"),
        ]
    )

    pipeline = DevoraPipeline(gateway, sandbox, artifacts, approvals)
    final = pipeline.run(GenerateState(run_id="run-e2e-1", request="print ok"))

    assert final.attempts == 2
    assert final.terminal_reason == "READY_FOR_APPROVAL"
    assert final.approval_id is not None
    assert final.artifact_manifest_sha256 is not None
