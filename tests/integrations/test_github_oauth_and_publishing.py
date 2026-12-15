from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.config import Settings
from app.domain.models import ExitClass
from app.services.approval import ApprovalService
from app.services.artifacts import ArtifactService
from app.services.token_crypto import TokenCrypto, TokenCryptoError
from app.workers.runner import process_pending_publish


def test_token_crypto_roundtrip_and_tamper():
    key = Fernet.generate_key().decode()
    crypto = TokenCrypto(key)
    ct = crypto.encrypt("gho_secret_token_123")
    assert "gho_secret_token_123" not in ct
    assert crypto.decrypt(ct) == "gho_secret_token_123"

    with pytest.raises(TokenCryptoError):
        crypto.decrypt(ct[:-4] + "XXXX")

    with pytest.raises(TokenCryptoError):
        TokenCrypto(None)

    with pytest.raises(TokenCryptoError):
        TokenCrypto("not-a-valid-fernet-key")


def test_github_oauth_ownership_and_per_user_publish(tmp_path: Path, monkeypatch):
    enc_key = Fernet.generate_key().decode()
    cfg = Settings(
        db_path=str(tmp_path / "devora.db"),
        artifacts_dir=str(tmp_path / "artifacts"),
        github_oauth_client_id="cid",
        github_oauth_client_secret="csecret",
        github_token_encryption_key=enc_key,
    )
    app = create_app(cfg)
    client_a = TestClient(app)
    client_b = TestClient(app)

    # Register User A and User B
    reg_a = client_a.post(
        "/v1/auth/register",
        json={"full_name": "Alice", "email": "alice@example.com", "password": "Password1", "confirm_password": "Password1"},
    )
    csrf_a = reg_a.json()["csrf_token"]

    reg_b = client_b.post(
        "/v1/auth/register",
        json={"full_name": "Bob", "email": "bob@example.com", "password": "Password1", "confirm_password": "Password1"},
    )
    csrf_b = reg_b.json()["csrf_token"]

    # User A initiates OAuth
    login_res = client_a.get("/v1/auth/github/login", follow_redirects=False)
    assert login_res.status_code == 302
    state = parse_qs(urlparse(login_res.headers["location"]).query)["state"][0]

    # Mock GitHub token exchange and /user
    monkeypatch.setattr(
        "app.api.main.requests.post",
        lambda *a, **kw: SimpleNamespace(json=lambda: {"access_token": "gho_alice_token_999", "scope": "repo"}),
    )
    monkeypatch.setattr(
        "app.api.main.requests.get",
        lambda *a, **kw: SimpleNamespace(json=lambda: {"id": 12345, "login": "alice-gh"}),
    )

    cb = client_a.get(f"/v1/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert cb.status_code == 302
    assert "github=connected" in cb.headers["location"]

    # Replay state rejected
    cb_replay = client_a.get(f"/v1/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert "invalid_state" in cb_replay.headers["location"]

    # User A lists integrations (no token exposed)
    integs_a = client_a.get("/v1/integrations/github").json()["integrations"]
    assert len(integs_a) == 1
    assert integs_a[0]["github_username"] == "alice-gh"
    assert "gho_alice_token_999" not in str(integs_a)
    integ_id = integs_a[0]["id"]

    # User B cannot see or disconnect User A's integration
    assert client_b.get("/v1/integrations/github").json()["integrations"] == []
    assert client_b.delete(f"/v1/integrations/github/{integ_id}", headers={"X-CSRF-Token": csrf_b}).status_code == 404

    # User A creates, approves, and confirms publish for a run
    run_id = client_a.post("/v1/runs", json={"request": "hello"}, headers={"X-CSRF-Token": csrf_a}).json()["run_id"]
    artifacts = ArtifactService(app.state.db, artifacts_root=tmp_path / "artifacts")
    approvals = ApprovalService(app.state.db)
    sealed = artifacts.seal_artifact(run_id, {"main.py": b"print('hi')\n", "README.md": b"# Hi\n"})
    rec = approvals.create_approval(run_id, "exec-1", ExitClass.OK, sealed.manifest_sha256)
    approvals.decide(rec.approval_id, "approved", sealed.manifest_sha256, "exec-1", rec.nonce)

    conf = client_a.post(
        f"/v1/runs/{run_id}/publish/confirm",
        json={"integration_id": integ_id, "repo_name": "alice-demo", "visibility": "private"},
        headers={"X-CSRF-Token": csrf_a},
    )
    assert conf.status_code == 200

    # Worker publishes using Alice's decrypted token
    class FakeGH:
        def __init__(self):
            self.owner = None
            self.repo = None

        def ensure_private_repo(self, owner, repo_name):
            self.owner = owner
            self.repo = repo_name
            return f"https://github.com/{owner}/{repo_name}"

        def commit_tree(self, owner, repo_name, files, message):
            return "sha123"

    fake_gh = FakeGH()
    pub_job_id = process_pending_publish(app.state.db, cfg, artifacts, github_client=fake_gh)
    assert pub_job_id is not None
    assert fake_gh.owner == "alice-gh"
    assert fake_gh.repo == "alice-demo"
