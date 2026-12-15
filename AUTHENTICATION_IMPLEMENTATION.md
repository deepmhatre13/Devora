# AUTHENTICATION_IMPLEMENTATION.md — Devora

## 1. Architecture
- **Browser Authentication:** Server-side sessions stored in SQLite (`sessions` table), delivered via an `HttpOnly`, `SameSite=Lax`, `Secure` (in production) cookie named `devora_session`, paired with `X-CSRF-Token` validation on state-changing requests.
- **External API Clients:** Continue to authenticate via `X-API-Key` (SHA-256 hashed at rest in `api_keys`).

## 2. Database Schema
- `users`: `user_id` (UUID PK), `full_name`, `email` (normalized lowercase, `UNIQUE`), `password_hash` (Argon2id), `status`, `created_at`, `updated_at`.
- `sessions`: `session_id` (PK), `user_id` (FK -> `users`), `csrf_token`, `expires_at`, `created_at`.
- `Database.init_schema()` includes idempotent `ALTER TABLE users ADD COLUMN ...` checks to preserve existing user data.

## 3. API Endpoints
- `POST /v1/auth/register`: Validates name, email, password strength (>=8 chars, letter+digit), and `confirm_password`; hashes with Argon2id; creates session; sets `devora_session` cookie.
- `POST /v1/auth/login`: Verifies email + password; returns generic `401` on invalid credentials; rotates session; sets `devora_session` cookie.
- `GET /v1/auth/session`: Validates `devora_session` cookie and returns `{authenticated, user_id, full_name, email, csrf_token}`.
- `POST /v1/auth/logout`: Deletes session row from `sessions` and clears `devora_session` cookie.

## 4. Frontend Integration
- `ui/src/App.jsx` checks `GET /v1/auth/session` on startup (`credentials: "include"`), renders Login/Signup views when unauthenticated, and attaches `X-CSRF-Token` to all `POST` requests. No tokens or passwords are stored in `localStorage` or `sessionStorage`.

## 5. Testing
- `python -m pytest tests/api -v`: Covers registration, duplicate email (409), invalid email/weak password (422), login, generic 401s, session restoration, CSRF rejection (403), logout revocation, session expiry, API-key auth, and cross-user isolation (404).
