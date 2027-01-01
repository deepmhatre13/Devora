# Devora Security Model

- **Authentication:** Argon2id password hashing (`argon2-cffi`), `HttpOnly` `SameSite=Lax` `devora_session` cookies, `X-CSRF-Token` on all mutating browser requests, and `X-API-Key` (SHA-256 hashed) for external clients.
- **WebSockets:** `WS /v1/runs/{run_id}/ws` authenticates via `devora_session` or `X-API-Key` and verifies run ownership before accepting.
- **Webhooks:** `validate_webhook_url()` blocks private IPs, localhost, and cloud metadata endpoints (`169.254.169.254`); payloads are signed with HMAC-SHA256 (`X-Devora-Signature`) and timestamped.
- **Sandbox:** `DockerSandboxExecutor` runs Python entrypoints with `network_mode="none"`, `user="65534:65534"`, `cap_drop=["ALL"]`, `no-new-privileges:true`, `read_only=True`, and `pids_limit=64`.
- **Approval & Publishing:** Artifacts are sealed with SHA-256; approvals use atomic compare-and-set on `{approval_id, artifact_manifest_sha256, execution_id, nonce}`; GitHub OAuth tokens are encrypted at rest with Fernet (`TokenCrypto`).
