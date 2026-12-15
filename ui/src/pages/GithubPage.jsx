import React, { useState } from "react";
import { useAuth } from "../context/AuthContext.jsx";
import { useGithubIntegrations, useRunDetails, useRuns } from "../hooks/useRuns.js";
import { deriveRunPhase, isValidGitHubUrl, RUN_PHASES } from "../lib/runPhase.js";
import { Button } from "../components/ui/Button.jsx";
import { GitHubMark } from "../components/ui/Logo.jsx";
import { Modal } from "../components/ui/Modal.jsx";
import { EmptyState, ErrorState, LoadingState, TimeDisplay } from "../components/ui/StateViews.jsx";

export default function GithubPage({ oauthBanner }) {
  const { request } = useAuth();
  const { integrations, loading, error, refetch } = useGithubIntegrations();
  const { runs } = useRuns();
  const detailsMap = useRunDetails(runs);
  const [disconnectTarget, setDisconnectTarget] = useState(null);
  const [busy, setBusy] = useState(false);
  const [connectError, setConnectError] = useState("");

  async function handleConnect() {
    setConnectError("");
    try {
      const probe = await fetch("/v1/auth/github/login", {
        credentials: "include",
        redirect: "manual",
      });
      if (probe.status === 503) {
        const data = await probe.json().catch(() => ({}));
        setConnectError(data.detail || "GitHub OAuth is not configured on the server.");
        return;
      }
      window.location.href = "/v1/auth/github/login";
    } catch {
      window.location.href = "/v1/auth/github/login";
    }
  }

  async function handleDisconnect() {
    if (!disconnectTarget) return;
    setBusy(true);
    try {
      await request(`/v1/integrations/github/${disconnectTarget.id}`, { method: "DELETE" });
      setDisconnectTarget(null);
      await refetch();
    } finally {
      setBusy(false);
    }
  }

  const pubHistory = runs
    .map((r) => detailsMap[r.run_id] || r)
    .filter((r) => {
      const p = deriveRunPhase(r);
      return p === RUN_PHASES.PUBLISHED || p === RUN_PHASES.PUBLISH_FAILED;
    });

  return (
    <div style={{ display: "grid", gap: "24px", maxWidth: "820px" }}>
      <div>
        <h1 style={{ margin: "0 0 4px", fontSize: "22px" }}>GitHub integration</h1>
        <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
          Connect your GitHub account to publish approved artifacts. Devora requests GitHub&apos;s <code className="mono">repo</code> scope and creates private repositories only after your confirmation.
        </p>
      </div>

      {oauthBanner && (
        <div
          role="status"
          style={{
            padding: "12px 14px",
            borderRadius: "var(--radius-control)",
            border: `1px solid ${oauthBanner.type === "error" ? "#FCA5A5" : "var(--brand-primary)"}`,
            background: oauthBanner.type === "error" ? "var(--error-bg)" : "var(--surface-mint)",
            color: oauthBanner.type === "error" ? "var(--error)" : "var(--text-forest)",
            fontSize: "13px",
          }}
        >
          {oauthBanner.message}
        </div>
      )}

      {connectError && <ErrorState message={connectError} />}

      <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "12px" }}>
          <h2 style={{ margin: 0, fontSize: "16px" }}>Connected accounts</h2>
          <Button variant="primary" size="sm" onClick={handleConnect}>
            <GitHubMark size={14} />
            <span>{integrations.length > 0 ? "Connect another account" : "Connect GitHub"}</span>
          </Button>
        </div>

        {loading ? (
          <LoadingState label="Loading GitHub integrations..." />
        ) : error ? (
          <ErrorState message={error.message} onRetry={refetch} />
        ) : integrations.length === 0 ? (
          <EmptyState
            title="No GitHub account connected"
            description="Connect a GitHub account to publish approved projects."
            action={<Button variant="primary" size="sm" onClick={handleConnect}>Connect GitHub</Button>}
          />
        ) : (
          <div style={{ display: "grid", gap: "8px" }}>
            {integrations.map((ig) => (
              <div
                key={ig.id}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "12px",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-control)",
                }}
              >
                <div>
                  <strong>@{ig.github_username}</strong>
                  <div style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                    Connected <TimeDisplay iso={ig.connected_at} />
                  </div>
                </div>
                <Button variant="secondary" size="sm" onClick={() => setDisconnectTarget(ig)}>
                  Disconnect
                </Button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Publishing history (in your latest 50 runs)</h2>
        {pubHistory.length === 0 ? (
          <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
            No published or publish-failed runs yet.
          </p>
        ) : (
          <ul style={{ listStyle: "none", padding: 0, margin: 0, borderTop: "1px solid var(--border)" }}>
            {pubHistory.map((r) => (
              <li key={r.run_id} style={{ padding: "10px 0", borderBottom: "1px solid var(--border)", fontSize: "13px", display: "flex", justifyContent: "space-between", gap: "12px" }}>
                <span>
                  <code className="mono">{r.publish_job?.repo_name || r.run_id.slice(0, 8)}</code>
                  {r.publish_job?.error && <span style={{ color: "var(--error)", marginLeft: "8px" }}>{r.publish_job.error}</span>}
                </span>
                {isValidGitHubUrl(r.publish_job?.repo_url) && (
                  <a href={r.publish_job.repo_url} target="_blank" rel="noopener noreferrer">Open repo</a>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <Modal
        open={Boolean(disconnectTarget)}
        title="Disconnect GitHub account"
        onClose={() => setDisconnectTarget(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setDisconnectTarget(null)}>Cancel</Button>
            <Button variant="danger" disabled={busy} onClick={handleDisconnect}>
              {busy ? "Disconnecting..." : "Disconnect"}
            </Button>
          </>
        }
      >
        <p style={{ margin: 0 }}>
          Disconnect removes <strong>@{disconnectTarget?.github_username}</strong> from Devora. To fully revoke access, also revoke Devora in your GitHub settings.
        </p>
      </Modal>
    </div>
  );
}
