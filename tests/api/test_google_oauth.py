from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.config import Settings


def test_google_oauth_unconfigured_returns_503(tmp_path: Path):
    cfg = Settings(db_path=str(tmp_path / "devora.db"), artifacts_dir=str(tmp_path / "artifacts"))
    client = TestClient(create_app(cfg))
    assert client.get("/v1/auth/google/login", follow_redirects=False).status_code == 503


def test_google_oauth_login_and_callback_creates_session(tmp_path: Path, monkeypatch):
    cfg = Settings(
        db_path=str(tmp_path / "devora.db"),
        artifacts_dir=str(tmp_path / "artifacts"),
        google_oauth_client_id="g-cid",
        google_oauth_client_secret="g-secret",
    )
    client = TestClient(create_app(cfg))

    login_res = client.get("/v1/auth/google/login", follow_redirects=False)
    assert login_res.status_code == 302
    state = parse_qs(urlparse(login_res.headers["location"]).query)["state"][0]

    monkeypatch.setattr(
        "app.api.main.requests.post",
        lambda *a, **kw: SimpleNamespace(json=lambda: {"access_token": "goog_tok_123"}),
    )
    monkeypatch.setattr(
        "app.api.main.requests.get",
        lambda *a, **kw: SimpleNamespace(json=lambda: {"email": "Alice@Example.com", "name": "Alice G"}),
    )

    cb = client.get(f"/v1/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert cb.status_code == 302
    assert cb.headers["location"].endswith("/app")
    assert "devora_session" in client.cookies

    sess = client.get("/v1/auth/session")
    assert sess.status_code == 200
    assert sess.json()["email"] == "alice@example.com"

    # Replay rejected
    replay = client.get(f"/v1/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert "invalid_state" in replay.headers["location"]
