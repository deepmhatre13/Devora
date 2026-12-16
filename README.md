# Devora

**Plan. Generate. Validate. Execute. Review. Approve. Publish.**

Devora is an agentic AI software development platform that transforms natural-language requirements into generated, validated, sandbox-executed, reviewable, and publishable Python projects through a human-controlled workflow.

> **Human-in-the-loop by design:** Devora automates code generation, static validation, and isolated execution, while artifact approval and GitHub publishing decisions remain under explicit human control.

---

## Table of Contents

- [Overview & Key Features](#overview--key-features)
- [How Devora Works](#how-devora-works)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Technology Stack](#technology-stack)
- [Installation & Local Setup](#installation--local-setup)
- [Authentication & Security](#authentication--security)
- [Sandbox & Execution Security](#sandbox--execution-security)
- [API Reference](#api-reference)
- [Testing](#testing)
- [Limitations & Future Development](#limitations--future-development)

---

## Overview & Key Features

| Area | Capabilities |
|---|---|
| **Generation** | Multi-file Python project generation (`main.py`, modules, `pytest` tests, `README.md`) via Google Gemini (`gemini-3.5-flash-lite`) with bounded retries (`MAX_GENERATION_ATTEMPTS = 3`). |
| **Validation & Execution** | Python `ast` syntax checks, import/dependency reconciliation, test-structure checks, secret scanning, and isolated Docker sandbox execution. |
| **Human-in-the-Loop** | SHA-256 sealed artifacts, file explorer + syntax-highlighted code viewer, sandboxed HTML preview, and atomic hash/nonce-bound approval or rejection. |
| **GitHub Integration** | Per-user GitHub OAuth account connection, Fernet-encrypted token storage, explicit destination confirmation, and private repository publishing. |
| **Platform** | FastAPI backend, React + Vite JSX frontend, SQLite WAL persistence, DB-leased background worker, and append-only audit events. |

---

## How Devora Works

```mermaid
flowchart TD
    A[User submits requirement] --> B[POST /v1/runs -> 202 queued]
    B --> C[RunWorker claims run via DB lease]
    C --> D[Gemini generates structured JSON artifact]
    D --> E{Schema, AST, imports, test structure, secrets OK?}
    E -- No --> F{Attempts < 3 & retryable?}
    E -- Yes --> G[Execute entrypoint in Docker sandbox]
    G --> H{ExitClass == OK?}
    H -- No --> F
    F -- Yes --> D
    F -- No --> I[Terminal: failed]
    H -- Yes --> J[Seal artifact SHA-256 & create approval]
    J --> K[Human reviews files & approves/rejects]
    K -- Reject --> L[Terminal: rejected]
    K -- Approve --> M[User confirms GitHub account & repo]
    M --> N[Worker re-verifies hash, rescans, publishes private repo]
```

---

## Architecture

- **Frontend (`ui/`):** React 18 + Vite 5.4 (JavaScript JSX) with `react-router-dom`, `prism-react-renderer` code viewer, `HttpOnly` cookie session + `X-CSRF-Token`, and polling. The active frontend is the Vite app in `ui/src/main.jsx`; any Next.js files in `ui/` are an unused leftover.
- **API (`app/api/`):** FastAPI on port `8003` handling auth, quotas, run creation (`202`), artifact/event retrieval, approval/rejection CAS, and GitHub OAuth. Holds **no** Docker socket access.
- **Pipeline & Services (`app/agents/`, `app/services/`):** `DevoraPipeline`, `ModelGateway` (Gemini), `ArtifactService`, `ApprovalService`, `PublishService`, `DockerSandboxExecutor`, `TokenCrypto`, `scan_content`, `validate_artifact_static`, `validate_tests_sanity`.
- **Worker (`app/workers/runner.py`):** DB-leased background worker claiming `queued` runs and confirmed `publish_jobs`.
- **Persistence (`app/db/database.py`):** SQLite WAL (`devora.db`) storing `users`, `api_keys`, `sessions`, `runs`, `artifact_versions`, `executions`, `approvals`, `publish_jobs`, `user_integrations`, `oauth_states`, `model_calls`, and `audit_events`.

---

## Project Structure

```text
Devora/
├── app/
│   ├── agents/          # DevoraPipeline & Pydantic GenerateState
│   ├── api/             # FastAPI routes, session/API-key auth, quotas
│   ├── core/            # Settings, ModelGateway (Gemini), RetryPolicy
│   ├── db/              # SQLite WAL schema & idempotent migrations
│   ├── domain/          # GenerationArtifact, ExecutionResult, ErrorReport
│   ├── observability/   # Structured JSON logging & secret redaction
│   ├── services/        # Sandbox, artifacts, approval, publishing, secrets, crypto
│   └── workers/         # DB-leased RunWorker & publish job processor
├── ui/                  # React + Vite JSX frontend (port 5173)
├── tests/               # Pytest suite (api, generation, integrity, security, etc.)
├── docker-compose.yml
├── Dockerfile.api
├── Dockerfile.worker
└── pyproject.toml
```

---

## Technology Stack

| Layer | Technology | Role |
|---|---|---|
| Backend | Python 3.12+, FastAPI, Pydantic | REST API, validation, settings |
| Model | Google Gemini (`langchain-google-genai`) | Structured JSON code generation |
| Database | SQLite (WAL mode) | Runs, approvals, sessions, audit events |
| Sandbox | Docker (`python:3.12-slim`) | Isolated code execution |
| Auth & Crypto | `argon2-cffi`, `cryptography` (Fernet) | Password hashing & OAuth token encryption |
| GitHub | `PyGithub`, GitHub OAuth | Per-user private repository publishing |
| Frontend | React 18, Vite 5.4, `react-router-dom` | Developer workspace & landing page |
| Testing | `pytest`, `vitest`, Testing Library | Backend & frontend automated tests |

---

## Installation & Local Setup

### Prerequisites
- Git, Docker Desktop, Python 3.12+, Node.js 18+

### 1. Clone & Configure Environment

```powershell
git clone https://github.com/deepmhatre13/Devora.git
cd Devora
copy .env.example .env
```

| Variable | Purpose | Required |
|---|---|---|
| `GOOGLE_API_KEY` | Google Gemini API key | Yes (worker) |
| `DEVORA_MODEL_NAME` | Gemini model ID (default `gemini-3.5-flash-lite`) | Optional |
| `GITHUB_OAUTH_CLIENT_ID` | GitHub OAuth App client ID | For GitHub OAuth |
| `GITHUB_OAUTH_CLIENT_SECRET` | GitHub OAuth App client secret | For GitHub OAuth |
| `GITHUB_OAUTH_CALLBACK_URL` | OAuth callback (`http://localhost:8003/v1/auth/github/callback`) | For GitHub OAuth |
| `GITHUB_TOKEN_ENCRYPTION_KEY` | Fernet key for encrypting user OAuth tokens | For GitHub OAuth |
| `DEVORA_FRONTEND_URL` | Frontend URL (`http://localhost:5173`) | Optional |

### 2. Start Backend & Worker

```powershell
docker pull python:3.12-slim
docker compose up -d --build api worker
```

API runs at `http://localhost:8003` (Swagger UI at `http://localhost:8003/docs`).

### 3. Start Frontend

```powershell
cd ui
npm install
npm run dev
```

Frontend runs at `http://localhost:5173`.

---

## Authentication & Security

- **Browser Auth:** `POST /v1/auth/register` and `POST /v1/auth/login` hash passwords with Argon2id and set an `HttpOnly`, `SameSite=Lax` cookie (`devora_session`). Mutating requests require `X-CSRF-Token`.
- **API Clients:** External clients can authenticate with `X-API-Key` (SHA-256 hashed at rest).
- **GitHub OAuth:** Users connect their own GitHub accounts via `GET /v1/auth/github/login` -> `GET /v1/auth/github/callback`. Tokens are encrypted at rest with Fernet (`GITHUB_TOKEN_ENCRYPTION_KEY`) and never returned to the browser.

---

## Sandbox & Execution Security

`DockerSandboxExecutor` runs generated entrypoints in ephemeral `python:3.12-slim` containers with:
- `network_mode="none"` (network disabled)
- `user="65534:65534"` (non-root)
- `cap_drop=["ALL"]` and `no-new-privileges:true`
- `read_only=True` root filesystem with size-capped `tmpfs` (`/workspace`, `/tmp`)
- `pids_limit=64`, `mem_limit="128m"`, `memswap_limit="128m"`, `nano_cpus=500000000`, and host-side timeout (`10s`).

---

## API Reference

| Method | Endpoint | Description | Auth |
|---|---|---|---|
| `GET` | `/healthz`, `/readyz` | Liveness & DB readiness | Public |
| `POST` | `/v1/auth/register`, `/v1/auth/login` | Register / sign in | Public |
| `GET` | `/v1/auth/session` | Current session & CSRF token | Session |
| `POST` | `/v1/auth/logout` | Revoke session | Session |
| `GET` | `/v1/auth/github/login`, `/v1/auth/github/callback` | GitHub OAuth flow | Session / State |
| `GET` | `/v1/integrations/github` | List connected GitHub accounts | Session / Key |
| `GET` | `/v1/integrations/github/{id}/repos` | List pushable repositories (up to 100) | Session / Key |
| `DELETE` | `/v1/integrations/github/{id}` | Disconnect GitHub account | Session + CSRF |
| `GET` | `/v1/runs` | List latest 50 runs | Session / Key |
| `POST` | `/v1/runs` | Create run (`202`) | Session + CSRF / Key |
| `GET` | `/v1/runs/{id}` | Run detail + approval/publish/exec | Owner |
| `DELETE` | `/v1/runs/{id}` | Delete run | Owner + CSRF |
| `GET` | `/v1/runs/{id}/artifact` | Verified sealed artifact files | Owner |
| `GET` | `/v1/runs/{id}/events` | Run audit events | Owner |
| `POST` | `/v1/runs/{id}/approve`, `/v1/runs/{id}/reject` | Hash/nonce-bound decision | Owner + CSRF |
| `POST` | `/v1/runs/{id}/publish/confirm`, `/v1/runs/{id}/publish/retry` | Confirm or retry GitHub publish | Owner + CSRF |

---

## PR Publishing

In addition to creating a new private repository (`mode: "new_repo"`), Devora supports opening a **Pull Request** against an existing repository (`mode: "pull_request"`).

- **Required OAuth scope:** `repo` (required to create branches, commit trees, and open pull requests on private/public repositories).
- **Safety checks:** Re-verifies the artifact SHA-256 and rescans for secrets; creates `devora/<run_id_prefix>-<short_hash>` without touching the base branch; aborts if the branch or any target file path already exists.

---

## Benchmarks

Run the CLI benchmark against 40 stdlib-only prompts (`benchmarks/prompts.json`) using a temporary SQLite DB and artifacts directory:

```powershell
python -m benchmarks.run --limit 10 --out benchmarks/out
```

> **Cost warning:** Each prompt invokes the configured Gemini model (`DEVORA_MODEL_NAME`) up to `MAX_GENERATION_ATTEMPTS = 3` times.

| Metric | Result |
|---|---|
| Overall success rate (95% Wilson CI) | Not yet run |
| First-attempt success rate | Not yet run |
| Recovered-by-repair rate | Not yet run |
| Median / p95 wall-clock seconds | Not yet run |

---

## Testing

```powershell
# Backend tests
python -m pytest tests -v

# Frontend tests & build
cd ui
npm test
npm run build
```

---

## Limitations & Future Development

### Current Limitations
- Python projects only; generated `pytest` tests are structure-checked (`ast`), not executed in the pipeline.
- Single-host SQLite persistence; run list capped at latest 50 runs.
- GitHub publishing creates private repositories only.

### Future Development
- Executing generated `pytest` suites inside the sandbox and surfacing JUnit results.
- PostgreSQL + Alembic migrations for multi-worker scale-out.
- Additional language runtimes.

---


