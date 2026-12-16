import React, { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { safeNextPath } from "../lib/runPhase.js";
import { Button } from "../components/ui/Button.jsx";
import { DevoraLogo } from "../components/ui/Logo.jsx";
import styles from "./AuthPages.module.css";

export default function LoginPage() {
  const { login, sessionNotice } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const nextPath = safeNextPath(searchParams.get("next"));

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      await login({ email, password });
      setPassword("");
      navigate(nextPath, { replace: true });
    } catch (err) {
      setError(err.message || "Invalid email or password");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleGoogleLogin() {
    setError("");
    try {
      const probe = await fetch("/v1/auth/google/login", { redirect: "manual" });
      if (probe.status === 503) {
        const data = await probe.json().catch(() => ({}));
        setError(data.detail || "Google OAuth is not configured on the server.");
        return;
      }
      window.location.href = "/v1/auth/google/login";
    } catch {
      window.location.href = "/v1/auth/google/login";
    }
  }

  return (
    <div className={styles.page}>
      <main id="main-content" className={styles.formSide}>
        <div style={{ marginBottom: "24px" }}>
          <Link to="/" style={{ textDecoration: "none" }}>
            <DevoraLogo />
          </Link>
        </div>
        <h1 style={{ margin: "0 0 6px", fontSize: "24px" }}>Sign in to Devora</h1>
        <p style={{ margin: "0 0 20px", color: "var(--text-secondary)", fontSize: "14px" }}>
          Continue to your engineering workspace.
        </p>

        {(error || sessionNotice) && (
          <div role="alert" className={styles.alert}>
            {error || sessionNotice}
          </div>
        )}

        <form onSubmit={handleSubmit}>
          <div className={styles.field}>
            <label htmlFor="login-email" className={styles.label}>Email</label>
            <input
              id="login-email"
              type="email"
              required
              autoComplete="username"
              className={styles.input}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div className={styles.field}>
            <label htmlFor="login-password" className={styles.label}>Password</label>
            <div className={styles.pwWrap}>
              <input
                id="login-password"
                type={showPw ? "text" : "password"}
                required
                autoComplete="current-password"
                className={styles.input}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <Button
                type="button"
                variant="secondary"
                aria-pressed={showPw}
                aria-label={showPw ? "Hide password" : "Show password"}
                onClick={() => setShowPw((s) => !s)}
              >
                {showPw ? "Hide" : "Show"}
              </Button>
            </div>
          </div>

          <Button type="submit" disabled={submitting} style={{ width: "100%", marginTop: "6px" }}>
            {submitting ? "Signing in..." : "Sign in"}
          </Button>
        </form>

        <Button
          type="button"
          variant="secondary"
          onClick={handleGoogleLogin}
          style={{ width: "100%", marginTop: "10px" }}
        >
          Continue with Google
        </Button>

        <p style={{ marginTop: "18px", fontSize: "13px", color: "var(--text-secondary)" }}>
          New to Devora? <Link to={`/register?next=${encodeURIComponent(nextPath)}`}>Create an account</Link>
        </p>
      </main>

      <aside className={styles.infoSide} aria-label="Product overview">
        <h2 style={{ margin: "0 0 12px", fontSize: "22px", color: "var(--text-forest)" }}>
          Two-lane trust model
        </h2>
        <p style={{ margin: "0 0 16px", color: "var(--text-secondary)", maxWidth: "400px" }}>
          Devora generates, validates, and executes Python projects in an isolated Docker sandbox. Nothing is published to GitHub until you review the sealed SHA-256 artifact and confirm.
        </p>
        <div style={{ fontSize: "13px", color: "var(--text-forest)", fontWeight: 500 }}>
          Describe → Generate → Validate → Execute → Review → Approve → Publish
        </div>
      </aside>
    </div>
  );
}
