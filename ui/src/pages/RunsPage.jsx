import React, { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { useRunDetails, useRuns } from "../hooks/useRuns.js";
import { deriveRunPhase, formatTerminalReason } from "../lib/runPhase.js";
import { Button } from "../components/ui/Button.jsx";
import { Modal } from "../components/ui/Modal.jsx";
import { EmptyState, ErrorState, LoadingState, TimeDisplay } from "../components/ui/StateViews.jsx";
import { StatusBadge } from "../components/ui/StatusBadge.jsx";

export default function RunsPage() {
  const { request } = useAuth();
  const { runs, loading, error, refetch } = useRuns();
  const detailsMap = useRunDetails(runs);
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");

  async function handleDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError("");
    try {
      await request(`/v1/runs/${deleteTarget.run_id}`, { method: "DELETE" });
      setDeleteTarget(null);
      await refetch();
    } catch (err) {
      setDeleteError(err.message || "Failed to delete run.");
    } finally {
      setDeleting(false);
    }
  }

  const rows = useMemo(() => {
    return runs
      .map((r) => {
        const full = detailsMap[r.run_id] || r;
        return { ...full, phase: deriveRunPhase(full) };
      })
      .filter((r) => {
        if (!query.trim()) return true;
        const q = query.toLowerCase();
        return (
          (r.request_text || "").toLowerCase().includes(q) ||
          (r.run_id || "").toLowerCase().includes(q)
        );
      });
  }, [runs, detailsMap, query]);

  if (loading) return <LoadingState label="Loading run history..." />;
  if (error) return <ErrorState message={error.message} onRetry={refetch} />;

  return (
    <div style={{ display: "grid", gap: "16px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "10px" }}>
        <div>
          <h1 style={{ margin: "0 0 4px", fontSize: "22px" }}>Run history</h1>
          <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
            Showing your latest 50 runs.
          </p>
        </div>
        <input
          type="search"
          aria-label="Search runs"
          placeholder="Search run ID or request..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          style={{ minHeight: "34px", padding: "6px 10px", border: "1px solid var(--border-control)", borderRadius: "var(--radius-control)", fontSize: "13px" }}
        />
      </div>

      {rows.length === 0 ? (
        <EmptyState
          title="No runs found"
          description="Start a new run to generate and validate a Python project."
          action={<Link to="/app/new"><Button variant="primary" size="sm">New project</Button></Link>}
        />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left", color: "var(--text-secondary)" }}>
                <th style={{ padding: "8px 6px" }}>Run ID</th>
                <th style={{ padding: "8px 6px" }}>Request</th>
                <th style={{ padding: "8px 6px" }}>Phase</th>
                <th style={{ padding: "8px 6px" }}>Failure reason</th>
                <th style={{ padding: "8px 6px" }}>Created</th>
                <th style={{ padding: "8px 6px" }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.run_id} style={{ borderBottom: "1px solid var(--border)" }}>
                  <td style={{ padding: "10px 6px" }} className="mono">
                    <Link to={`/app/runs/${r.run_id}`}>{r.run_id.slice(0, 8)}</Link>
                  </td>
                  <td style={{ padding: "10px 6px", maxWidth: "320px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {r.request_text}
                  </td>
                  <td style={{ padding: "10px 6px" }}><StatusBadge phase={r.phase} /></td>
                  <td style={{ padding: "10px 6px", color: "var(--text-secondary)", fontSize: "12px" }}>
                    {r.terminal_reason ? formatTerminalReason(r.terminal_reason) : "—"}
                  </td>
                  <td style={{ padding: "10px 6px", color: "var(--text-secondary)" }}><TimeDisplay iso={r.created_at} /></td>
                  <td style={{ padding: "10px 6px", display: "flex", gap: "6px" }}>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => navigate(`/app/new?prefill=${encodeURIComponent(r.request_text || "")}`)}
                    >
                      Rerun
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      style={{ color: "var(--error)" }}
                      onClick={() => setDeleteTarget(r)}
                    >
                      Delete
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal
        open={Boolean(deleteTarget)}
        title="Delete run"
        onClose={() => setDeleteTarget(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setDeleteTarget(null)}>Cancel</Button>
            <Button variant="danger" disabled={deleting} onClick={handleDelete}>
              {deleting ? "Deleting..." : "Delete"}
            </Button>
          </>
        }
      >
        <p style={{ margin: 0 }}>
          Delete run <code className="mono">{deleteTarget?.run_id?.slice(0, 8)}</code>? This cannot be undone.
        </p>
        {deleteError && (
          <p role="alert" style={{ margin: "10px 0 0", color: "var(--error)", fontSize: "13px" }}>
            {deleteError}
          </p>
        )}
      </Modal>
    </div>
  );
}
