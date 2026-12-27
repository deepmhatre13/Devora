import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.main import create_app
from app.core.config import Settings
from app.db.database import Database
from app.services.runtimes import detect_runtime_profile


def test_sqlite_foreign_keys_enabled_on_every_connection(tmp_path: Path):
    db = Database(tmp_path / "fk.db")
    db.init_schema()
    db2 = Database(tmp_path / "fk.db")
    with db2.connect() as conn:
        fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        assert fk == 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO runs (run_id, user_id, request_text, status, created_at, updated_at) VALUES ('r1', 'nonexistent', 'hi', 'queued', '2026-01-01', '2026-01-01')"
            )


def test_websocket_auth_and_ownership(tmp_path: Path):
    cfg = Settings(db_path=str(tmp_path / "ws.db"), artifacts_dir=str(tmp_path / "artifacts"))
    app = create_app(cfg)
    client_a = TestClient(app)
    client_b = TestClient(app)

    reg_a = client_a.post(
        "/v1/auth/register",
        json={"full_name": "Alice", "email": "alice@example.com", "password": "Password1", "confirm_password": "Password1"},
    )
    csrf_a = reg_a.json()["csrf_token"]
    client_b.post(
        "/v1/auth/register",
        json={"full_name": "Bob", "email": "bob@example.com", "password": "Password1", "confirm_password": "Password1"},
    )

    run_id = client_a.post("/v1/runs", json={"request": "hello"}, headers={"X-CSRF-Token": csrf_a}).json()["run_id"]
    with app.state.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE runs SET status = 'waiting_approval' WHERE run_id = ?", (run_id,))
        conn.execute("COMMIT")

    # Unauthenticated WS rejected
    anon = TestClient(app)
    with pytest.raises(WebSocketDisconnect):
        with anon.websocket_connect(f"/v1/runs/{run_id}/ws"):
            pass

    # Cross-user WS rejected
    with pytest.raises(WebSocketDisconnect):
        with client_b.websocket_connect(f"/v1/runs/{run_id}/ws"):
            pass

    # Owner WS succeeds
    with client_a.websocket_connect(f"/v1/runs/{run_id}/ws") as ws:
        msg = ws.receive_json()
        assert msg["run_id"] == run_id
        assert msg["status"] == "waiting_approval"


def test_runtimes_endpoint_and_detection(tmp_path: Path):
    cfg = Settings(db_path=str(tmp_path / "rt.db"), artifacts_dir=str(tmp_path / "artifacts"))
    client = TestClient(create_app(cfg))
    res = client.get("/v1/runtimes")
    assert res.status_code == 200
    ids = {r["runtime_id"] for r in res.json()["runtimes"]}
    assert {"c", "cpp", "java", "python", "html_css", "javascript", "typescript", "react", "nextjs"}.issubset(ids)

    assert detect_runtime_profile("main.py").runtime_id == "python"
    assert detect_runtime_profile("index.html").runtime_id == "html_css"
    assert detect_runtime_profile("app.js").runtime_id == "javascript"
    assert detect_runtime_profile("main.cpp").runtime_id == "cpp"
