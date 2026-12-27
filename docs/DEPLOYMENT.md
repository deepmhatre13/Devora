# Devora Staging Deployment Guide (Render + Neon + Vercel)

## 1. Neon PostgreSQL Setup
1. Create a Neon project and database.
2. Copy both the **pooled** connection string (`DATABASE_URL`, with `?sslmode=require`) and **direct** connection string (`DIRECT_DATABASE_URL`, with `?sslmode=require`).
3. Run migrations **explicitly** from a trusted environment before starting the API/worker:
   ```bash
   python -m alembic upgrade head
   python -m alembic current
   ```
   Application startup does not run destructive migrations automatically.

## 2. Render Backend & Worker (`render.yaml`)
- **Web Service (`devora-api`)**: Uses `Dockerfile.api`, binds to `$PORT`, health check `/readyz`.
- **Background Worker (`devora-worker`)**: Uses `Dockerfile.worker`, runs the DB-leased worker loop.
- **Code Execution Safety**: `DEVORA_ENABLE_PUBLIC_EXECUTION=false` by default; `POST /v1/executions` returns `503` while disabled. Standard Render services do not expose a Docker socket; use `SANDBOX_PROVIDER=e2b` with `SANDBOX_API_KEY` for remote microVM execution.

## 3. Vercel Frontend (`ui/`)
- Root Directory: `ui`
- Build Command: `npm run build`
- Output Directory: `dist`
- SPA Rewrite: `ui/vercel.json` (`/(.*) -> /index.html`).
- Environment Variable: `VITE_DEVORA_API_URL=https://<your-render-api>.onrender.com`
- Set `DEVORA_FRONTEND_URL` and `DEVORA_CORS_ORIGINS` on `devora-api` to your exact `https://<your-app>.vercel.app` origin.

## 4. OAuth Callbacks & Rollback
- **GitHub OAuth**: Set `GITHUB_OAUTH_CALLBACK_URL=https://<your-render-api>.onrender.com/v1/auth/github/callback`.
- **Google OAuth**: Set `GOOGLE_OAUTH_CALLBACK_URL=https://<your-render-api>.onrender.com/v1/auth/google/callback`.
- **Rollback**: Redeploy previous Render image/commit and run `python -m alembic downgrade -1` only if a schema rollback is required.

## 5. Staging Smoke Tests
1. `GET https://<render-api>/readyz` -> `200 OK`
2. `POST https://<render-api>/v1/executions` -> `503 Service Unavailable` (public execution disabled)
3. Load `https://<vercel-app>/` and verify login/session flow.
