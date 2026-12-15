import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useRunDetails, useRuns } from "../hooks/useRuns.js";
import { deriveProjectName, deriveRunPhase, isValidGitHubUrl, RUN_PHASES } from "../lib/runPhase.js";
import { Button } from "../components/ui/Button.jsx";
import { EmptyState, ErrorState, LoadingState, TimeDisplay } from "../components/ui/StateViews.jsx";
import { StatusBadge } from "../components/ui/StatusBadge.jsx";

const FILTERS = [
  { id: "all", label: "All" },
  { id: "review", label: "Needs review" },
  { id: "published", label: "Published" },
  { id: "failed", label: "Failed" },
  { id: "active", label: "In progress" },
];

export default function ProjectsPage() {
  const { runs, loading, error, refetch } = useRuns();
  const detailsMap = useRunDetails(runs);
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [sortAsc, setSortAsc] = useState(false);

  const rows = useMemo(() => {
    const list = runs.map((r) => {
      const full = detailsMap[r.run_id] || r;
      return { ...full, phase: deriveRunPhase(full) };
    });

    return list
      .filter((r) => {
        if (filter === "review") return r.phase === RUN_PHASES.AWAITING_REVIEW;
        if (filter === "published") return r.phase === RUN_PHASES.PUBLISHED;
        if (filter === "failed") return r.phase === RUN_PHASES.FAILED || r.phase === RUN_PHASES.PUBLISH_FAILED;
        if (filter === "active") return r.phase === RUN_PHASES.QUEUED || r.phase === RUN_PHASES.RUNNING;
        return true;
      })
      .filter((r) => {
        if (!query.trim()) return true;
        const q = query.toLowerCase();
        return (
          (r.request_text || "").toLowerCase().includes(q) ||
          (r.run_id || "").toLowerCase().includes(q)
        );
      })
      .sort((a, b) => {
        const cmp = (a.updated_at || "").localeCompare(b.updated_at || "");
        return sortAsc ? cmp : -cmp;
      });
  }, [runs, detailsMap, filter, query, sortAsc]);

  if (loading) return <LoadingState label="Loading projects..." />;
  if (error) return <ErrorState message={error.message} onRetry={refetch} />;

  return (
    <div style={{ display: "grid", gap: "16px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "10px" }}>
        <div>
          <h1 style={{ margin: "0 0 4px", fontSize: "22px" }}>Projects</h1>
          <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
            Showing your latest 50 runs (one run = one generated project).
          </p>
        </div>
        <Link to="/app/new"><Button variant="primary" size="sm">New project</Button></Link>
      </div>

      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "center", justifyContent: "space-between" }}>
        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
          {FILTERS.map((f) => (
            <Button
              key={f.id}
              variant={filter === f.id ? "forest" : "secondary"}
              size="sm"
              onClick={() => setFilter(f.id)}
            >
              {f.label}
            </Button>
          ))}
        </div>
        <input
          type="search"
          aria-label="Search projects"
          placeholder="Search request or run ID..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          style={{ minHeight: "34px", padding: "6px 10px", border: "1px solid var(--border-control)", borderRadius: "var(--radius-control)", fontSize: "13px" }}
        />
      </div>

      {rows.length === 0 ? (
        <EmptyState
          title="No matching projects"
          description="Try clearing your filter or start a new project."
          action={<Link to="/app/new"><Button variant="primary" size="sm">New project</Button></Link>}
        />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left", color: "var(--text-secondary)" }}>
                <th style={{ padding: "8px 6px" }}>Project</th>
                <th style={{ padding: "8px 6px" }}>Phase</th>
                <th style={{ padding: "8px 6px" }} aria-sort={sortAsc ? "ascending" : "descending"}>
                  <button
                    type="button"
                    onClick={() => setSortAsc((s) => !s)}
                    style={{ background: "none", border: "none", color: "inherit", fontWeight: 600, cursor: "pointer", padding: 0 }}
                  >
                    Updated {sortAsc ? "↑" : "↓"}
                  </button>
                </th>
                <th style={{ padding: "8px 6px" }}>Repository</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.run_id} style={{ borderBottom: "1px solid var(--border)" }}>
                  <td style={{ padding: "10px 6px" }}>
                    <Link to={`/app/runs/${r.run_id}`}>{deriveProjectName(r)}</Link>
                  </td>
                  <td style={{ padding: "10px 6px" }}><StatusBadge phase={r.phase} /></td>
                  <td style={{ padding: "10px 6px", color: "var(--text-secondary)" }}><TimeDisplay iso={r.updated_at} /></td>
                  <td style={{ padding: "10px 6px" }}>
                    {isValidGitHubUrl(r.publish_job?.repo_url) ? (
                      <a href={r.publish_job.repo_url} target="_blank" rel="noopener noreferrer">
                        {r.publish_job.repo_name || "GitHub"}
                      </a>
                    ) : (
                      <span style={{ color: "var(--text-secondary)" }}>—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
