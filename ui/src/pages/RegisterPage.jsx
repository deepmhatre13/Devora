import React, { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Check, Circle } from "lucide-react";
import { useAuth } from "../context/AuthContext.jsx";
import { safeNextPath } from "../lib/runPhase.js";
import { Button } from "../components/ui/Button.jsx";
import { DevoraLogo } from "../components/ui/Logo.jsx";
import styles from "./AuthPages.module.css";

export default function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const nextPath = safeNextPath(searchParams.get("next"));

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [isConflict, setIsConflict] = useState(false);

  const hasLen = password.length >= 8 && password.length <= 128;
  const hasLetter = /[a-zA-Z]/.test(password);
  const hasDigit = /\d/.test(password);

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setIsConflict(false);
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      await register({
        full_name: fullName,
        email,
        password,
        confirm_password: confirmPassword,
      });
      setPassword("");
      setConfirmPassword("");
      navigate(nextPath, { replace: true });
    } catch (err) {
      setError(err.message || "Registration failed.");
      setIsConflict(err.status === 409);
    } finally {
      setSubmitting(false);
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
        <h1 style={{ margin: "0 0 6px", fontSize: "24px" }}>Create your Devora account</h1>
        <p style={{ margin: "0 0 20px", color: "var(--text-secondary)", fontSize: "14px" }}>
          Start generating, validating, and publishing Python projects.
        </p>

        {error && (
          <div role="alert" className={styles.alert}>
            {error}{" "}
            {isConflict && <Link to="/login">Sign in instead</Link>}
          </div>
        )}

        <form onSubmit={handleSubmit}>
          <div className={styles.field}>
            <label htmlFor="reg-name" className={styles.label}>Full name</label>
            <input
              id="reg-name"
              type="text"
              required
              maxLength={120}
              autoComplete="name"
              className={styles.input}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
            />
          </div>

          <div className={styles.field}>
            <label htmlFor="reg-email" className={styles.label}>Email</label>
            <input
              id="reg-email"
              type="email"
              required
              autoComplete="email"
              className={styles.input}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div className={styles.field}>
            <label htmlFor="reg-password" className={styles.label}>Password</label>
            <div className={styles.pwWrap}>
              <input
                id="reg-password"
                type={showPw ? "text" : "password"}
                required
                autoComplete="new-password"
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
            <ul className={styles.rules} aria-label="Password requirements">
              {[
                [hasLen, "8–128 characters"],
                [hasLetter, "At least one letter"],
                [hasDigit, "At least one number"],
              ].map(([ok, label]) => (
                <li
                  key={label}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "6px",
                    color: ok ? "var(--text-forest)" : "var(--text-secondary)",
                  }}
                >
                  {ok ? <Check size={13} aria-hidden="true" /> : <Circle size={13} aria-hidden="true" />}
                  <span>{label}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className={styles.field}>
            <label htmlFor="reg-confirm" className={styles.label}>Confirm password</label>
            <input
              id="reg-confirm"
              type={showPw ? "text" : "password"}
              required
              autoComplete="new-password"
              className={styles.input}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
            />
          </div>

          <Button type="submit" disabled={submitting} style={{ width: "100%", marginTop: "6px" }}>
            {submitting ? "Creating account..." : "Create account"}
          </Button>
        </form>

        <p style={{ marginTop: "18px", fontSize: "13px", color: "var(--text-secondary)" }}>
          Already have an account? <Link to={`/login?next=${encodeURIComponent(nextPath)}`}>Sign in</Link>
        </p>
      </main>

      <aside className={styles.infoSide} aria-label="Product overview">
        <h2 style={{ margin: "0 0 12px", fontSize: "22px", color: "var(--text-forest)" }}>
          Human-in-the-loop by design
        </h2>
        <p style={{ margin: 0, color: "var(--text-secondary)", maxWidth: "400px" }}>
          Every generated artifact is sealed with SHA-256 and verified before publishing. Connect your own GitHub account when you are ready to publish.
        </p>
      </aside>
    </div>
  );
}
