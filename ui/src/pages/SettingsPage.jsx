import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { Button } from "../components/ui/Button.jsx";

export default function SettingsPage() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [wrapCode, setWrapCode] = useState(() => localStorage.getItem("devora_wrap_code") === "1");

  function toggleWrap(checked) {
    setWrapCode(checked);
    localStorage.setItem("devora_wrap_code", checked ? "1" : "0");
  }

  async function handleSignOut() {
    await logout();
    navigate("/login", { replace: true });
  }

  return (
    <div style={{ display: "grid", gap: "24px", maxWidth: "640px" }}>
      <div>
        <h1 style={{ margin: "0 0 4px", fontSize: "22px" }}>Settings</h1>
        <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
          Account, session, and editor preferences.
        </p>
      </div>

      <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Account</h2>
        <dl style={{ display: "grid", gridTemplateColumns: "140px 1fr", gap: "8px", fontSize: "13px", margin: 0 }}>
          <dt style={{ color: "var(--text-secondary)" }}>Full name</dt>
          <dd style={{ margin: 0 }}>{user?.full_name || "—"}</dd>
          <dt style={{ color: "var(--text-secondary)" }}>Email</dt>
          <dd style={{ margin: 0 }}>{user?.email || "—"}</dd>
        </dl>
      </section>

      <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Session</h2>
        <p style={{ margin: "0 0 12px", fontSize: "13px", color: "var(--text-secondary)" }}>
          Signed in as <strong>{user?.email}</strong>.
        </p>
        <Button variant="secondary" size="sm" onClick={handleSignOut}>Sign out</Button>
      </section>

      <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>GitHub integrations</h2>
        <Link to="/app/github" style={{ fontSize: "13px" }}>Manage connected GitHub accounts</Link>
      </section>

      <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Code viewer preferences</h2>
        <label style={{ display: "inline-flex", alignItems: "center", gap: "8px", fontSize: "13px", cursor: "pointer" }}>
          <input type="checkbox" checked={wrapCode} onChange={(e) => toggleWrap(e.target.checked)} />
          <span>Wrap long lines in code viewer by default</span>
        </label>
      </section>

      <p style={{ margin: 0, fontSize: "12px", color: "var(--text-secondary)" }}>
        More account options aren&apos;t available yet.
      </p>
    </div>
  );
}
