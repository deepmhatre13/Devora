from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.security import create_user_with_api_key
from app.core.config import ConfigValidationError, Settings


def _make_client(tmp_path: Path, **overrides):
    cfg = Settings(
        db_path=str(tmp_path / "devora.db"),
        artifacts_dir=str(tmp_path / "artifacts"),
        max_concurrent_runs_per_user=overrides.get("max_concurrent_runs_per_user", 2),
        max_daily_runs_per_user=overrides.get("max_daily_runs_per_user", 20),
        max_request_bytes=overrides.get("max_request_bytes", 1024),
    )
    app = create_app(cfg)
    client = TestClient(app)
    return app, client


def test_unauthenticated_requests_return_401(tmp_path: Path):
    _, client = _make_client(tmp_path)
    assert client.post("/v1/runs", json={"request": "hello"}).status_code == 401
    assert client.get("/v1/runs/some-id").status_code == 401
    assert client.get("/healthz").status_code == 200


def test_cross_user_run_access_returns_404(tmp_path: Path):
    app, client = _make_client(tmp_path)
    _, key_a = create_user_with_api_key(app.state.db, "a@example.com")
    _, key_b = create_user_with_api_key(app.state.db, "b@example.com")

    res = client.post("/v1/runs", json={"request": "build cli"}, headers={"X-API-Key": key_a})
    assert res.status_code == 202
    run_id = res.json()["run_id"]

    # User B gets 404 (not 403)
    assert client.get(f"/v1/runs/{run_id}", headers={"X-API-Key": key_b}).status_code == 404


def test_concurrent_quota_returns_429(tmp_path: Path):
    app, client = _make_client(tmp_path, max_concurrent_runs_per_user=1)
    _, key = create_user_with_api_key(app.state.db, "q@example.com")

    r1 = client.post("/v1/runs", json={"request": "first"}, headers={"X-API-Key": key})
    assert r1.status_code == 202

    r2 = client.post("/v1/runs", json={"request": "second"}, headers={"X-API-Key": key})
    assert r2.status_code == 429


def test_oversize_request_returns_413(tmp_path: Path):
    app, client = _make_client(tmp_path, max_request_bytes=1024)
    _, key = create_user_with_api_key(app.state.db, "big@example.com")

    res = client.post(
        "/v1/runs",
        json={"request": "x" * 2000},
        headers={"X-API-Key": key},
    )
    assert res.status_code == 413


def test_startup_config_validation_and_sentinel_redaction(tmp_path: Path):
    sentinel = "AIzaSENTINEL_SECRET_VALUE_999"
    cfg = Settings(db_path=str(tmp_path / "devora.db"), google_api_key=sentinel)
    assert sentinel not in repr(cfg)

    with pytest.raises(ConfigValidationError, match="GITHUB_TOKEN"):
        cfg.validate_startup(require_llm=True, require_github=True)


def test_readyz_and_events_endpoints(tmp_path: Path):
    app, client = _make_client(tmp_path)
    assert client.get("/readyz").status_code == 200

    _, key = create_user_with_api_key(app.state.db, "ev@example.com")
    res = client.post("/v1/runs", json={"request": "hello"}, headers={"X-API-Key": key})
    run_id = res.json()["run_id"]

    ev = client.get(f"/v1/runs/{run_id}/events", headers={"X-API-Key": key})
    assert ev.status_code == 200
    assert ev.json()["events"] == []

    # No artifact yet -> 404
    assert client.get(f"/v1/runs/{run_id}/artifact", headers={"X-API-Key": key}).status_code == 404

    # No failed publish job -> 409
    assert client.post(f"/v1/runs/{run_id}/publish/retry", headers={"X-API-Key": key}).status_code == 409


def test_cors_delete_preflight(tmp_path: Path):
    _, client = _make_client(tmp_path)
    res = client.options(
        "/v1/runs/some-id",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "DELETE",
        },
    )
    assert res.status_code == 200
    assert "DELETE" in res.headers.get("access-control-allow-methods", "")


def test_sqlite_rate_limiter_across_connections(tmp_path: Path):
    from fastapi import HTTPException
    from app.api.security import check_auth_rate_limit
    from app.db.database import Database

    db1 = Database(tmp_path / "rl.db")
    db1.init_schema()
    db2 = Database(tmp_path / "rl.db")

    check_auth_rate_limit("1.2.3.4", max_attempts=2, window_seconds=60, db=db1)
    check_auth_rate_limit("1.2.3.4", max_attempts=2, window_seconds=60, db=db2)
    with pytest.raises(HTTPException) as exc:
        check_auth_rate_limit("1.2.3.4", max_attempts=2, window_seconds=60, db=db1)
    assert exc.value.status_code == 429
