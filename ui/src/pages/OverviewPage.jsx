import React from "react";
import { Link } from "react-router-dom";
import { useGithubIntegrations, useRunDetails, useRuns } from "../hooks/useRuns.js";
import { deriveProjectName, deriveRunPhase, isValidGitHubUrl, RUN_PHASES } from "../lib/runPhase.js";
import { Button } from "../components/ui/Button.jsx";
import { EmptyState, ErrorState, LoadingState, TimeDisplay } from "../components/ui/StateViews.jsx";
import { StatusBadge } from "../components/ui/StatusBadge.jsx";

export default function OverviewPage() {
  const { runs, loading, error, refetch } = useRuns();
  const detailsMap = useRunDetails(runs);
  const { integrations } = useGithubIntegrations();

  if (loading) return <LoadingState label="Loading workspace overview..." />;
  if (error) return <ErrorState message={error.message} onRetry={refetch} />;

  if (runs.length === 0) {
    return (
      <div>
        <h1 style={{ margin: "0 0 6px", fontSize: "22px" }}>Overview</h1>
        <p style={{ margin: "0 0 24px", color: "var(--text-secondary)" }}>
          Start your first Python project with Devora.
        </p>
        <EmptyState
          title="No runs yet"
          description="Describe a Python project to generate, validate, execute in a sandbox, and publish."
          action={
            <Link to="/app/new">
              <Button variant="primary">Start your first project</Button>
            </Link>
          }
        />
      </div>
    );
  }

  const enriched = runs.map((r) => {
    const full = detailsMap[r.run_id] || r;
    return { ...full, phase: deriveRunPhase(full) };
  });

  const attention = enriched.filter((r) =>
    [RUN_PHASES.AWAITING_REVIEW, RUN_PHASES.PUBLISH_FAILED, RUN_PHASES.APPROVED_UNCONFIGURED].includes(r.phase)
  );
  const active = enriched.filter((r) => [RUN_PHASES.QUEUED, RUN_PHASES.RUNNING].includes(r.phase));
  const published = enriched.filter((r) => r.phase === RUN_PHASES.PUBLISHED && isValidGitHubUrl(r.publish_job?.repo_url));

  return (
    <div style={{ display: "grid", gap: "28px" }}>
      <div>
        <h1 style={{ margin: "0 0 4px", fontSize: "22px" }}>Overview</h1>
        <p style={{ margin: 0, color: "var(--text-secondary)", fontSize: "13px" }}>
          Showing summary from your latest 50 runs.
        </p>
      </div>

      {attention.length > 0 && (
        <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
          <h2 style={{ margin: "0 0 12px", fontSize: "16px" }}>Needs your attention ({attention.length})</h2>
          <div style={{ display: "grid", gap: "8px" }}>
            {attention.map((r) => (
              <Link
                key={r.run_id}
                to={`/app/runs/${r.run_id}`}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "10px 12px",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-control)",
                  textDecoration: "none",
                  color: "var(--text)",
                }}
              >
                <span>{deriveProjectName(r)}</span>
                <StatusBadge phase={r.phase} />
              </Link>
            ))}
          </div>
        </section>
      )}

      {active.length > 0 && (
        <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
          <h2 style={{ margin: "0 0 12px", fontSize: "16px" }}>Active now ({active.length})</h2>
          <div style={{ display: "grid", gap: "8px" }}>
            {active.map((r) => (
              <Link
                key={r.run_id}
                to={`/app/runs/${r.run_id}`}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "10px 12px",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-control)",
                  textDecoration: "none",
                  color: "var(--text)",
                }}
              >
                <span>{deriveProjectName(r)}</span>
                <StatusBadge phase={r.phase} />
              </Link>
            ))}
          </div>
        </section>
      )}

      <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
          <h2 style={{ margin: 0, fontSize: "16px" }}>Recent runs</h2>
          <Link to="/app/runs" style={{ fontSize: "13px" }}>View all</Link>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left", color: "var(--text-secondary)" }}>
                <th style={{ padding: "8px 6px" }}>Project</th>
                <th style={{ padding: "8px 6px" }}>Status</th>
                <th style={{ padding: "8px 6px" }}>Updated</th>
                <th style={{ padding: "8px 6px" }}>Run ID</th>
              </tr>
            </thead>
            <tbody>
              {enriched.slice(0, 8).map((r) => (
                <tr key={r.run_id} style={{ borderBottom: "1px solid var(--border)" }}>
                  <td style={{ padding: "10px 6px" }}>
                    <Link to={`/app/runs/${r.run_id}`}>{deriveProjectName(r)}</Link>
                  </td>
                  <td style={{ padding: "10px 6px" }}><StatusBadge phase={r.phase} /></td>
                  <td style={{ padding: "10px 6px", color: "var(--text-secondary)" }}><TimeDisplay iso={r.updated_at} /></td>
                  <td style={{ padding: "10px 6px" }} className="mono">{r.run_id.slice(0, 8)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section style={{ borderTop: "1px solid var(--border)", paddingTop: "16px", display: "grid", gridTemplateColumns: "1fr 1fr", gap: "20px" }}>
        <div>
          <h2 style={{ margin: "0 0 8px", fontSize: "16px" }}>GitHub</h2>
          {integrations.length === 0 ? (
            <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
              No GitHub account connected. <Link to="/app/github">Connect GitHub</Link>
            </p>
          ) : (
            <p style={{ margin: 0, fontSize: "13px" }}>
              Connected: {integrations.map((i) => `@${i.github_username}`).join(", ")}{" "}
              <Link to="/app/github">Manage</Link>
            </p>
          )}
        </div>
        <div>
          <h2 style={{ margin: "0 0 8px", fontSize: "16px" }}>Recently published</h2>
          {published.length === 0 ? (
            <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
              No published repositories in your latest 50 runs.
            </p>
          ) : (
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13px" }}>
              {published.slice(0, 5).map((r) => (
                <li key={r.run_id}>
                  <a href={r.publish_job.repo_url} target="_blank" rel="noopener noreferrer">
                    {r.publish_job.repo_name || r.publish_job.repo_url}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}
