from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.security import create_user_with_api_key
from app.core.config import Settings
from app.db.database import Database


def test_embedded_worker_processes_queued_run_and_shuts_down(tmp_path, monkeypatch) -> None:
    db_path = str(tmp_path / "embedded.db")
    Database(db_path).init_schema()
    settings = Settings(
        db_path=db_path,
        artifacts_dir=str(tmp_path / "artifacts"),
        enable_embedded_worker=True,
    )

    processed_runs: list[str] = []

    def _fake_handler(run: dict) -> dict:
        processed_runs.append(run["run_id"])
        return ("waiting_approval", None)

    monkeypatch.setattr("app.workers.runner.build_worker_handler", lambda _cfg: _fake_handler)

    app = create_app(settings)
    _, api_key = create_user_with_api_key(Database(db_path), "embedded@example.com")

    with TestClient(app) as client:
        assert client.get("/readyz").status_code == 200
        sub = client.post(
            "/v1/runs",
            headers={"x-api-key": api_key},
            json={"request": "build a python calculator"},
        )
        assert sub.status_code == 202
        run_id = sub.json()["run_id"]

        deadline = time.monotonic() + 5.0
        status_val = "queued"
        while time.monotonic() < deadline:
            res = client.get(f"/v1/runs/{run_id}", headers={"x-api-key": api_key})
            assert res.status_code == 200
            status_val = res.json()["status"]
            if status_val not in ("queued", "running"):
                break
            time.sleep(0.1)

        assert run_id in processed_runs
        assert status_val == "waiting_approval"
