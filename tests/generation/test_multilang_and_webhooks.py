import json
from pathlib import Path
from types import SimpleNamespace

from app.agents.generate_graph import DevoraPipeline
from app.agents.state import GenerateState
from app.core.models import ModelGateway
from app.db.database import Database
from app.services.approval import ApprovalService
from app.services.artifacts import ArtifactService
from app.services.sandbox import SandboxExecutor
from app.services.webhooks import send_webhook_event
from tests.fakes.fake_model import FakeModelOutput, ScriptedFakeModel


class NoCallSandbox(SandboxExecutor):
    def execute(self, artifact_files, command, limits=None, run_id="unknown", exec_id="unknown"):
        raise AssertionError("Static HTML/Three.js project should not invoke Python sandbox")


def test_multilang_threejs_html_project_seals_without_python_sandbox(tmp_path: Path):
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    artifacts = ArtifactService(db, artifacts_root=tmp_path / "artifacts")
    approvals = ApprovalService(db)

    payload = json.dumps(
        {
            "files": [
                {"path": "index.html", "content": "<!DOCTYPE html><html><body><canvas id='c'></canvas></body></html>"},
                {"path": "app.js", "content": "console.log('Three.js scene');"},
            ],
            "entrypoint": "index.html",
            "dependencies": [],
            "tests": [],
            "readme": "# 3D Scene\nOpen index.html.\n",
            "repo_name_slug": "threejs-scene",
        }
    )
    gw = ModelGateway([("fake", ScriptedFakeModel([FakeModelOutput(content=payload)]))])
    res = DevoraPipeline(gw, NoCallSandbox(), artifacts, approvals).run(
        GenerateState(run_id="run-3d", request="Create a Three.js 3D rotating cube")
    )
    assert res.terminal_reason == "READY_FOR_APPROVAL"
    assert res.approval_id is not None


def test_send_webhook_event(monkeypatch):
    sent = {}

    def fake_post(url, data=None, headers=None, timeout=5, allow_redirects=False):
        sent["url"] = url
        sent["json"] = json.loads(data.decode("utf-8"))
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr("app.services.webhooks.requests.post", fake_post)
    assert send_webhook_event("https://example.com/hook", "run.waiting_approval", {"run_id": "r1"}) is True
    assert sent["json"]["event"] == "run.waiting_approval"
    assert send_webhook_event(None, "run.failed", {}) is False
