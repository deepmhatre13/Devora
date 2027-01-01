# Devora Production Deployment Runbook (Free Tier)

1. **Rotate Compromised Credentials**: Rotate Neon, Gemini, E2B, GitHub OAuth, and Google OAuth secrets.
2. **Apply Neon Migrations**:
   ```powershell
   python -m alembic upgrade head
   python -m alembic current
   ```
   Expected: `0004_executions_model_calls (head)`.
3. **Render Web Service (`devora-api`, Free)**:
   - `DEVORA_ENV=production`
   - `DEVORA_ENABLE_PUBLIC_EXECUTION=false`
   - `DEVORA_ENABLE_EMBEDDED_WORKER=true` (processes queued runs without a paid worker; pauses when free service sleeps)
   - `SANDBOX_PROVIDER=e2b`, `SANDBOX_API_KEY=<e2b-key>`
   - `DATABASE_URL=<neon-pooled-url>`, `GOOGLE_API_KEY=<gemini-key>`
   - `DEVORA_FRONTEND_URL=https://devora-black.vercel.app`, `DEVORA_CORS_ORIGINS=https://devora-black.vercel.app`
4. **Vercel Frontend (`ui/`)**:
   - Leave `VITE_DEVORA_API_URL` unset so `/v1/:path*` proxies through `ui/vercel.json` to `https://devora-sprl.onrender.com`.
5. **Smoke Test**:
   - `GET https://devora-black.vercel.app/readyz` -> `200 OK`
   - Sign in on `https://devora-black.vercel.app`, submit a run on `/app/new`, and verify `GET /v1/runs/{run_id}` returns `200 OK`.
