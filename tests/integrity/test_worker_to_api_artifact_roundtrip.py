from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.security import create_user_with_api_key
from app.core.config import Settings
from app.core.models import ModelResponse
from app.db.database import Database
from app.domain.models import ExecutionResult, ExitClass


def test_real_embedded_worker_to_api_artifact_roundtrip(tmp_path, monkeypatch) -> None:
    db_path = str(tmp_path / "roundtrip.db")
    artifacts_dir = str(tmp_path / "artifacts")
    Database(db_path).init_schema()
    settings = Settings(
        db_path=db_path,
        artifacts_dir=artifacts_dir,
        enable_embedded_worker=True,
        google_api_key="AIza_test_key_123456",
        sandbox_provider="docker",
    )

    sample_artifact = {
        "files": [
            {"path": "main.py", "content": "def add(a: int, b: int) -> int:\n    return a + b\n\nif __name__ == '__main__':\n    print(add(1, 2))\n"},
        ],
        "entrypoint": "main.py",
        "dependencies": [],
        "tests": [
            {"path": "test_main.py", "content": "from main import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"},
        ],
        "readme": "# Calculator\n\nSimple calculator.\n",
        "repo_name_slug": "calc-demo",
    }

    class _FakeGateway:
        def invoke(self, prompt: str, **kwargs) -> ModelResponse:
            return ModelResponse(
                content=json.dumps(sample_artifact),
                model_id="gemini-3.5-flash-lite",
                tokens_in=50,
                tokens_out=80,
                latency_ms=10,
                finish_reason="STOP",
            )

    class _FakeSandbox:
        def execute(self, artifact_files, command, limits=None, run_id="", exec_id="") -> ExecutionResult:
            return ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=5, stdout="3\n")

    monkeypatch.setattr("app.core.models.create_model_gateway", lambda _cfg: _FakeGateway())
    monkeypatch.setattr("app.services.sandbox_e2b.build_sandbox_executor", lambda _cfg: _FakeSandbox())

    app = create_app(settings)
    _, api_key = create_user_with_api_key(Database(db_path), "roundtrip@example.com")

    with TestClient(app) as client:
        sub = client.post(
            "/v1/runs",
            headers={"x-api-key": api_key},
            json={"request": "build a python calculator"},
        )
        assert sub.status_code == 202
        run_id = sub.json()["run_id"]

        deadline = time.monotonic() + 8.0
        status_val = "queued"
        while time.monotonic() < deadline:
            res = client.get(f"/v1/runs/{run_id}", headers={"x-api-key": api_key})
            assert res.status_code == 200
            status_val = res.json()["status"]
            if status_val not in ("queued", "running"):
                break
            time.sleep(0.1)

        assert status_val == "waiting_approval"

        art = client.get(f"/v1/runs/{run_id}/artifact", headers={"x-api-key": api_key})
        assert art.status_code == 200, f"Artifact retrieval failed: {art.status_code} {art.text}"
        body = art.json()
        assert len(body["files"]) >= 3
        assert "main.py" in body["files"]
        assert "test_main.py" in body["files"]
        assert "README.md" in body["files"]
