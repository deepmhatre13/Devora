# Devora Verification Matrix (`docs/VERIFICATION.md`)

## 1. Known Gaps Closed
| Gap | Description | Files | Verification |
|---|---|---|---|
| 1 & 2 | Quality pipeline modules & JUnit XML / AST quality gates | `app/services/planning.py`, `app/agents/prompts.py`, `app/services/generation.py`, `app/services/testing.py`, `app/services/validation.py` | `tests/generation/test_quality_pipeline.py` |
| 4 | Pinned sandbox dependencies & single-source allowlist | `Dockerfile.sandbox`, `sandbox/requirements.lock`, `app/services/validation.py` | `test_allowed_packages_matches_sandbox_lock` |
| 5 | Accurate `GenerateState` docstring & `checkpoint_db_path` note | `app/agents/state.py`, `app/core/config.py`, `.env.example` | `tests/generation/test_structured_artifacts.py` |
| 6 | CI workflow (`backend`, `frontend`, `lint`) | `.github/workflows/ci.yml`, `pyproject.toml` | Local `pytest` + `vitest` + `vite build` |
| 7 & 8 | Real `duration_ms` & worker heartbeat thread | `app/workers/runner.py` | `tests/worker/test_worker_lease.py` |
| 9 | Atomic `publish_jobs` claim | `app/workers/runner.py`, `app/db/database.py` | `tests/publishing/test_publish_service.py` |
| 10 | CORS `DELETE` & `frontend_url` origins | `app/api/main.py`, `app/core/config.py` | `test_cors_delete_preflight` |
| 11 | Multi-process SQLite auth rate limiter | `app/api/security.py`, `app/db/database.py` | `test_sqlite_rate_limiter_across_connections` |
| 12 | Active Vite frontend documented vs unused Next.js files | `README.md` | `cd ui && npm test && npm run build` |

## 2. Needs Manual Verification (Live Environment)
- **Sandbox image build & Docker isolation tests:**
  ```powershell
  docker build -f Dockerfile.sandbox -t devora-sandbox:1 .
  python -m pytest tests/security/test_sandbox_isolation.py -v
  ```
- **Full CLI benchmark with real Gemini key:**
  ```powershell
  python -m benchmarks.run --limit 10 --out benchmarks/out
  ```
- **Live GitHub OAuth + PR publish:** Connect GitHub in `http://localhost:5173/app/github` and confirm a PR publish.
