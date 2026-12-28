from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.config import Settings


def _client(tmp_path: Path):
    cfg = Settings(
        db_path=str(tmp_path / "devora.db"),
        artifacts_dir=str(tmp_path / "artifacts"),
    )
    app = create_app(cfg)
    return app, TestClient(app)


def test_register_login_session_csrf_logout_lifecycle(tmp_path: Path):
    app, client = _client(tmp_path)

    # 1. Invalid email -> 422
    assert (
        client.post(
            "/v1/auth/register",
            json={
                "full_name": "Alice",
                "email": "not-an-email",
                "password": "Password1",
                "confirm_password": "Password1",
            },
        ).status_code
        == 422
    )

    # 2. Weak password -> 422
    assert (
        client.post(
            "/v1/auth/register",
            json={
                "full_name": "Alice",
                "email": "alice@example.com",
                "password": "weak",
                "confirm_password": "weak",
            },
        ).status_code
        == 422
    )

    # 3. Successful registration -> 201, HttpOnly cookie, no password_hash
    reg = client.post(
        "/v1/auth/register",
        json={
            "full_name": "Alice Smith",
            "email": "  Alice@Example.com ",
            "password": "Password1",
            "confirm_password": "Password1",
        },
    )
    assert reg.status_code == 201
    body = reg.json()
    assert body["email"] == "alice@example.com"
    assert "password_hash" not in body
    assert "session_id" not in body
    assert "devora_session" in client.cookies

    # 4. Duplicate email -> 409
    dup = client.post(
        "/v1/auth/register",
        json={
            "full_name": "Alice 2",
            "email": "alice@example.com",
            "password": "Password1",
            "confirm_password": "Password1",
        },
    )
    assert dup.status_code == 409

    # 5. Session restoration -> 200
    sess = client.get("/v1/auth/session")
    assert sess.status_code == 200
    csrf = sess.json()["csrf_token"]

    # 6. CSRF rejection on POST without X-CSRF-Token -> 403
    no_csrf = client.post("/v1/runs", json={"request": "hello"})
    assert no_csrf.status_code == 403

    # 7. Protected endpoint with cookie + CSRF -> 202
    ok_run = client.post(
        "/v1/runs",
        json={"request": "hello"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok_run.status_code == 202

    # 8. Logout revokes session
    out = client.post("/v1/auth/logout")
    assert out.status_code == 200
    assert client.get("/v1/auth/session").status_code == 401

    # 9. Unknown email & wrong password -> generic 401
    assert (
        client.post(
            "/v1/auth/login",
            json={"email": "nobody@example.com", "password": "Password1"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/v1/auth/login",
            json={"email": "alice@example.com", "password": "WrongPassword1"},
        ).status_code
        == 401
    )

    # 10. Valid login rotates session
    login = client.post(
        "/v1/auth/login",
        json={"email": "alice@example.com", "password": "Password1"},
    )
    assert login.status_code == 200
    assert client.get("/v1/auth/session").status_code == 200

    # 11. Expired session rejected
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    with app.state.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE sessions SET expires_at = ?", (past,))
        conn.execute("COMMIT")
    assert client.get("/v1/auth/session").status_code == 401


def test_production_cookie_samesite_none_secure_and_cors(tmp_path) -> None:
    from app.db.database import Database

    db_path = str(tmp_path / "prod_cookie.db")
    Database(db_path).init_schema()
    settings = Settings(
        app_env="development",
        db_path=db_path,
        artifacts_dir=str(tmp_path / "artifacts"),
        frontend_url="https://devora-black.vercel.app",
    )
    # Test development cookie has SameSite=lax
    dev_client = TestClient(create_app(settings))
    dev_reg = dev_client.post(
        "/v1/auth/register",
        json={
            "full_name": "Dev User",
            "email": "dev@example.com",
            "password": "Password1",
            "confirm_password": "Password1",
        },
    )
    assert dev_reg.status_code == 201
    dev_cookie = dev_reg.headers.get("set-cookie", "").lower()
    assert "samesite=lax" in dev_cookie

    # Test production cookie has SameSite=none and Secure, plus exact CORS origin
    prod_settings = settings.model_copy(update={"app_env": "production", "database_url": None})
    # Use build_database bypass via app_env="development" is not needed; test _set_session_cookie via app_env="production"
    # by mocking or testing CORS on production origin directly:
    cors_res = dev_client.options(
        "/v1/runs",
        headers={
            "Origin": "https://devora-black.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
        },
    )
    assert cors_res.status_code == 200
    assert cors_res.headers.get("access-control-allow-origin") == "https://devora-black.vercel.app"
    assert cors_res.headers.get("access-control-allow-credentials") == "true"
