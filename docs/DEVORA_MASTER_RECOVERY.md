# Devora Master Recovery & Engineering Validation

## 1. Architecture Summary
- **Backend**: FastAPI (`app/api/main.py`, `app/api/executions.py`), Pydantic `Settings` (`app/core/config.py`).
- **Database**: Neon PostgreSQL (`build_database(settings)` + `psycopg` in production; SQLite in local dev), Alembic migrations `0001` -> `0004_executions_model_calls`.
- **AI Generation**: Gemini (`langchain-google-genai`) via `app/core/models.py` (`DEVORA_MAX_OUTPUT_TOKENS=16384`), `app/services/planning.py`, `app/services/generation.py`, `app/agents/generate_graph.py`.
- **Sandbox**: `E2BExecutionProvider` / `E2BSandboxExecutor` (`e2b==2.68.1`), `DockerExecutionProvider` (local dev), `FirecrackerExecutionProvider` (fail-closed without `/dev/kvm`). `DEVORA_ENABLE_PUBLIC_EXECUTION=false`.
- **Worker**: `RunWorker` (`app/workers/runner.py`) + `ExecutionWorker` (`app/execution/worker.py`) with `execution_generation` fencing; optional `DEVORA_ENABLE_EMBEDDED_WORKER=true` for Render Free tier.
- **Frontend**: React + Vite (`ui/`), same-origin Vercel proxy (`ui/vercel.json`) to `https://devora-sprl.onrender.com`.

## 2. Credential Rotation Checklist (Required Before Public Access)
1. Neon PostgreSQL password
2. Google Gemini API key (`GOOGLE_API_KEY` / `GEMINI_API_KEY`)
3. E2B API key (`SANDBOX_API_KEY` / `E2B_API_KEY`)
4. GitHub OAuth client secret (`GITHUB_OAUTH_CLIENT_SECRET`) & `GITHUB_TOKEN`
5. Google OAuth client secret (`GOOGLE_OAUTH_CLIENT_SECRET`)
6. `GITHUB_TOKEN_ENCRYPTION_KEY` (re-encrypt or re-authenticate existing integrations)
