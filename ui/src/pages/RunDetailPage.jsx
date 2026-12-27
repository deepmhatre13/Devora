import React, { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { AlertTriangle, Check, Clock, X } from "lucide-react";
import { useAuth } from "../context/AuthContext.jsx";
import { useGithubIntegrations, useRun } from "../hooks/useRuns.js";
import { parseFilesMetadata } from "../lib/fileTree.js";
import {
  deriveProjectName,
  formatTerminalReason,
  isUuid,
  isValidGitHubUrl,
  RUN_PHASES,
  sanitizeRepoName,
  validateTargetSubdir,
} from "../lib/runPhase.js";
import { CodeViewer } from "../components/CodeViewer.jsx";
import { FileExplorer } from "../components/FileExplorer.jsx";
import { Button } from "../components/ui/Button.jsx";
import { GitHubMark } from "../components/ui/Logo.jsx";
import { Modal } from "../components/ui/Modal.jsx";
import { CopyButton, EmptyState, ErrorState, LoadingState, TimeDisplay } from "../components/ui/StateViews.jsx";
import { StatusBadge } from "../components/ui/StatusBadge.jsx";

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "files", label: "Files" },
  { id: "preview", label: "Preview" },
  { id: "validation", label: "Validation & execution" },
  { id: "review", label: "Review & approval" },
  { id: "publish", label: "Publishing" },
  { id: "activity", label: "Activity" },
];

function buildSandboxedHtml(filesMap) {
  const htmlKey =
    Object.keys(filesMap).find((k) => k === "index.html" || k.endsWith("/index.html")) ||
    Object.keys(filesMap).find((k) => k.endsWith(".html"));
  let html = htmlKey ? (filesMap[htmlKey] || "") : "";

  if (!html) {
    for (const [k, content] of Object.entries(filesMap)) {
      if (!k.endsWith(".py") || typeof content !== "string") continue;
      const match = content.match(/(<!DOCTYPE html[\s\S]*?<\/html>|<html[\s\S]*?<\/html>)/i);
      if (match) {
        html = match[1];
        break;
      }
    }
  }
  if (!html) return null;
  const cssBlocks = Object.entries(filesMap)
    .filter(([k]) => k.endsWith(".css"))
    .map(([, v]) => `<style>\n${v}\n</style>`)
    .join("\n");
  const jsBlocks = Object.entries(filesMap)
    .filter(([k]) => k.endsWith(".js"))
    .map(([, v]) => `<script>\n${v}\n</script>`)
    .join("\n");

  const cspMeta = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none';">`;
  html = html.includes("<head>") ? html.replace("<head>", `<head>\n${cspMeta}`) : `${cspMeta}\n${html}`;
  if (cssBlocks) {
    html = html.includes("</head>") ? html.replace("</head>", `${cssBlocks}\n</head>`) : `${cssBlocks}\n${html}`;
  }
  if (jsBlocks) {
    html = html.includes("</body>") ? html.replace("</body>", `${jsBlocks}\n</body>`) : `${html}\n${jsBlocks}`;
  }
  return html;
}

const EVENT_LABELS = {
  "approval.created": "Approval requested",
  "approval.approved": "Artifact approved",
  "approval.rejected": "Artifact rejected",
  "approval.conflict": "Approval conflict",
  "github.publish.confirmed": "Publishing confirmed",
};

export default function RunDetailPage() {
  const { runId } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab = searchParams.get("tab") || "overview";

  const { request } = useAuth();
  const { run, phase, loading, error, retrying, refetch } = useRun(isUuid(runId) ? runId : null);
  const { integrations } = useGithubIntegrations();

  const [artifact, setArtifact] = useState(null);
  const [artifactError, setArtifactError] = useState(null);
  const [selectedFile, setSelectedFile] = useState("");
  const [events, setEvents] = useState([]);

  const [confirmModal, setConfirmModal] = useState(null); // "approve" | "reject" | "publish" | null
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState("");

  const [selectedIntegrationId, setSelectedIntegrationId] = useState("");
  const [publishMode, setPublishMode] = useState("new_repo");
  const [repoName, setRepoName] = useState("");
  const [reposList, setReposList] = useState([]);
  const [reposLoading, setReposLoading] = useState(false);
  const [reposError, setReposError] = useState("");
  const [selectedRepoFullName, setSelectedRepoFullName] = useState("");
  const [baseBranch, setBaseBranch] = useState("");
  const [targetSubdir, setTargetSubdir] = useState("");

  useEffect(() => {
    if (publishMode !== "pull_request" || !selectedIntegrationId) return;
    setReposLoading(true);
    setReposError("");
    request(`/v1/integrations/github/${selectedIntegrationId}/repos`)
      .then((data) => {
        const list = data.repos || [];
        setReposList(list);
        if (list.length > 0 && !selectedRepoFullName) {
          setSelectedRepoFullName(list[0].full_name);
          setBaseBranch(list[0].default_branch || "main");
        }
      })
      .catch((err) => setReposError(err.message || "Could not load repositories"))
      .finally(() => setReposLoading(false));
  }, [publishMode, selectedIntegrationId, request]);

  useEffect(() => {
    if (integrations.length === 1 && !selectedIntegrationId) {
      setSelectedIntegrationId(integrations[0].id);
    }
  }, [integrations, selectedIntegrationId]);

  useEffect(() => {
    if (run?.publish_job?.repo_name && !repoName) {
      setRepoName(run.publish_job.repo_name);
    }
  }, [run?.publish_job?.repo_name, repoName]);

  const fetchArtifactOnce = useCallback(async () => {
    if (!run || [RUN_PHASES.QUEUED, RUN_PHASES.RUNNING, RUN_PHASES.FAILED].includes(phase)) return;
    try {
      const data = await request(`/v1/runs/${runId}/artifact`);
      setArtifact(data);
      setArtifactError(null);
      const keys = Object.keys(data.files || {});
      if (keys.length > 0 && !selectedFile) {
        if (keys.includes("main.py")) setSelectedFile("main.py");
        else if (keys.includes("README.md")) setSelectedFile("README.md");
        else setSelectedFile(keys[0]);
      }
    } catch (err) {
      setArtifactError(err);
    }
  }, [run, phase, request, runId, selectedFile]);

  const fetchEvents = useCallback(async () => {
    if (!runId || !isUuid(runId)) return;
    try {
      const data = await request(`/v1/runs/${runId}/events`);
      setEvents(data.events || []);
    } catch {
      // Non-blocking
    }
  }, [request, runId]);

  useEffect(() => {
    fetchArtifactOnce();
  }, [fetchArtifactOnce]);

  useEffect(() => {
    fetchEvents();
  }, [fetchEvents, phase]);

  if (!isUuid(runId)) {
    return (
      <EmptyState
        title="Run not found"
        description="The run ID in the URL is not a valid UUID."
        action={<Link to="/app/runs"><Button variant="secondary">Back to runs</Button></Link>}
      />
    );
  }

  if (loading) return <LoadingState label="Loading run workspace..." />;
  if (error) return <ErrorState message={error.message} onRetry={refetch} />;
  if (!run) return null;

  const filesMeta = parseFilesMetadata(artifact?.files_json);
  const filesMap = artifact?.files || {};
  const fileCount = Object.keys(filesMap).length;
  const pastExecution = ![RUN_PHASES.QUEUED, RUN_PHASES.RUNNING, RUN_PHASES.FAILED].includes(phase);

  async function handleDecision(action) {
    setActionBusy(true);
    setActionError("");
    try {
      const fresh = await request(`/v1/runs/${runId}`);
      const appr = fresh.approval;
      if (!appr) throw new Error("No approval record available.");
      await request(`/v1/runs/${runId}/${action}`, {
        method: "POST",
        body: JSON.stringify({
          approval_id: appr.approval_id,
          artifact_manifest_sha256: appr.artifact_manifest_sha256,
          execution_id: appr.execution_id,
          nonce: appr.nonce,
        }),
      });
      setConfirmModal(null);
      await refetch();
      await fetchEvents();
    } catch (err) {
      setActionError(err.message || "Decision failed.");
      await refetch();
    } finally {
      setActionBusy(false);
    }
  }

  async function handleConfirmPublish() {
    setActionBusy(true);
    setActionError("");
    const cleanRepo = sanitizeRepoName(repoName) || `devora-${runId.slice(0, 8)}`;
    const body =
      publishMode === "pull_request"
        ? {
            integration_id: selectedIntegrationId,
            mode: "pull_request",
            repo_full_name: selectedRepoFullName,
            base_branch: baseBranch || undefined,
            target_subdir: targetSubdir.trim(),
          }
        : {
            integration_id: selectedIntegrationId,
            mode: "new_repo",
            repo_name: cleanRepo,
            visibility: "private",
          };
    try {
      await request(`/v1/runs/${runId}/publish/confirm`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setConfirmModal(null);
      await refetch();
      await fetchEvents();
    } catch (err) {
      setActionError(err.message || "Could not confirm publishing.");
    } finally {
      setActionBusy(false);
    }
  }

  async function handleRetryPublish() {
    setActionBusy(true);
    setActionError("");
    try {
      await request(`/v1/runs/${runId}/publish/retry`, { method: "POST" });
      await refetch();
    } catch (err) {
      setActionError(err.message || "Retry failed.");
    } finally {
      setActionBusy(false);
    }
  }

  return (
    <div style={{ display: "grid", gap: "20px" }}>
      <header style={{ borderBottom: "1px solid var(--border)", paddingBottom: "16px" }}>
        <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: "12px" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
              <h1 style={{ margin: 0, fontSize: "20px" }}>{deriveProjectName(run)}</h1>
              <StatusBadge phase={phase} />
            </div>
            <div style={{ marginTop: "6px", fontSize: "12px", color: "var(--text-secondary)", display: "flex", flexWrap: "wrap", gap: "12px", alignItems: "center" }}>
              <span className="mono">ID: {run.run_id}</span>
              <CopyButton text={run.run_id} label="Copy ID" />
              <span>Created: <TimeDisplay iso={run.created_at} /></span>
              <span>Updated: <TimeDisplay iso={run.updated_at} /></span>
            </div>
          </div>
          {retrying && (
            <span style={{ fontSize: "12px", color: "var(--warning-text)" }}>
              Connection lost — retrying...
            </span>
          )}
        </div>

        <details style={{ marginTop: "12px", fontSize: "13px" }}>
          <summary style={{ cursor: "pointer", color: "var(--text-forest)", fontWeight: 500 }}>
            Original requirement
          </summary>
          <p style={{ margin: "8px 0 0", padding: "10px", background: "var(--surface-muted)", borderRadius: "var(--radius-control)", whiteSpace: "pre-wrap" }}>
            {run.request_text}
          </p>
        </details>

        <div
          aria-label="Workflow progress"
          style={{ display: "flex", flexWrap: "wrap", gap: "8px", marginTop: "14px", fontSize: "12px" }}
        >
          <span style={{ padding: "4px 10px", borderRadius: "4px", background: "var(--surface-mint-strong)", color: "var(--text-forest)", fontWeight: 600 }}>
            1. Describe (Complete)
          </span>
          <span
            style={{
              padding: "4px 10px",
              borderRadius: "4px",
              background: phase === RUN_PHASES.FAILED ? "var(--error-bg)" : pastExecution ? "var(--surface-mint-strong)" : "var(--surface-muted)",
              color: phase === RUN_PHASES.FAILED ? "var(--error)" : pastExecution ? "var(--text-forest)" : "var(--text)",
              fontWeight: 600,
            }}
          >
            2. Generate · Validate · Execute ({phase === RUN_PHASES.FAILED ? "Failed" : pastExecution ? "Complete" : phase === RUN_PHASES.RUNNING ? "Running" : "Queued"})
          </span>
          <span style={{ padding: "4px 10px", borderRadius: "4px", background: "var(--surface-muted)", color: "var(--text-secondary)" }}>
            3. Review · Approve · Publish
          </span>
        </div>
      </header>

      <div role="tablist" aria-label="Run workspace sections" style={{ display: "flex", flexWrap: "wrap", gap: "6px", borderBottom: "1px solid var(--border)", paddingBottom: "8px" }}>
        {TABS.map((t) => (
          <Button
            key={t.id}
            role="tab"
            aria-selected={activeTab === t.id}
            variant={activeTab === t.id ? "forest" : "ghost"}
            size="sm"
            onClick={() => setSearchParams({ tab: t.id })}
          >
            {t.label}
          </Button>
        ))}
      </div>

      {actionError && <ErrorState message={actionError} />}

      {activeTab === "overview" && (
        <section style={{ display: "grid", gap: "16px" }}>
          {(phase === RUN_PHASES.QUEUED || phase === RUN_PHASES.RUNNING) && (
            <div style={{ padding: "20px", border: "1px solid var(--border)", borderRadius: "var(--radius-panel)", background: "var(--surface-muted)" }}>
              <p style={{ margin: "0 0 6px", fontWeight: 600 }}>
                {phase === RUN_PHASES.QUEUED ? "Run is queued for a worker" : "Generating, validating, and executing in sandbox"}
              </p>
              <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
                Generated files will appear for review once static validation, secret scanning, and sandbox execution succeed.
              </p>
            </div>
          )}

          {phase === RUN_PHASES.FAILED && (
            <div style={{ padding: "20px", border: "1px solid #FCA5A5", borderRadius: "var(--radius-panel)", background: "var(--error-bg)" }}>
              <p style={{ margin: "0 0 6px", fontWeight: 600, color: "var(--error)" }}>
                Generation failed
              </p>
              <p style={{ margin: "0 0 12px", fontSize: "13px" }}>
                {formatTerminalReason(run.terminal_reason)}
              </p>
              {run.execution?.exit_class && (
                <p className="mono" style={{ margin: "0 0 12px", fontSize: "12px" }}>
                  Exit class: {run.execution.exit_class}
                </p>
              )}
              <Button
                variant="secondary"
                size="sm"
                onClick={() => navigate(`/app/new?prefill=${encodeURIComponent(run.request_text || "")}`)}
              >
                Start a new run with this request
              </Button>
            </div>
          )}

          {pastExecution && (
            <div style={{ padding: "16px", border: "1px solid var(--border)", borderRadius: "var(--radius-panel)" }}>
              <p style={{ margin: "0 0 8px", fontWeight: 600 }}>Ready for review</p>
              <p style={{ margin: "0 0 12px", fontSize: "13px", color: "var(--text-secondary)" }}>
                Inspect the {fileCount} sealed file(s) in the Files tab, then approve or reject in Review &amp; approval.
              </p>
              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                <Button variant="secondary" size="sm" onClick={() => setSearchParams({ tab: "files" })}>
                  Inspect files
                </Button>
                <Button variant="primary" size="sm" onClick={() => setSearchParams({ tab: "review" })}>
                  Go to review &amp; approval
                </Button>
              </div>
            </div>
          )}
        </section>
      )}

      {activeTab === "files" && (
        <section>
          {!pastExecution ? (
            <EmptyState title="No artifact available" description="Artifacts are sealed only after validation and sandbox execution succeed." />
          ) : artifactError?.status === 409 ? (
            <ErrorState message="Stored artifact failed integrity verification — do not approve." />
          ) : artifactError ? (
            <ErrorState message={artifactError.message} onRetry={fetchArtifactOnce} />
          ) : (
            <div style={{ display: "grid", gridTemplateColumns: "240px 1fr", gap: "16px", alignItems: "start" }}>
              <FileExplorer files={filesMap} selectedPath={selectedFile} onSelect={setSelectedFile} />
              <CodeViewer path={selectedFile} content={filesMap[selectedFile]} meta={filesMeta[selectedFile]} />
            </div>
          )}
        </section>
      )}

      {activeTab === "preview" && (
        <section>
          {!pastExecution ? (
            <EmptyState title="No preview available" description="Preview is available once the artifact is sealed." />
          ) : (() => {
            const previewDoc = buildSandboxedHtml(filesMap);
            if (!previewDoc) {
              return (
                <EmptyState
                  title="No HTML preview available"
                  description="This project does not contain an index.html file. Inspect the code in the Files tab."
                />
              );
            }
            return (
              <div style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-panel)", overflow: "hidden" }}>
                <div style={{ padding: "8px 12px", background: "var(--surface-muted)", borderBottom: "1px solid var(--border)", fontSize: "12px", color: "var(--text-secondary)" }}>
                  Sandboxed static preview (HTML/CSS/JS only; no backend or network access)
                </div>
                <iframe
                  title="Project preview"
                  sandbox="allow-scripts"
                  srcDoc={previewDoc}
                  style={{ width: "100%", height: "480px", border: "none", background: "#FFFFFF" }}
                />
              </div>
            );
          })()}
        </section>
      )}

      {activeTab === "validation" && (
        <section style={{ display: "grid", gap: "14px" }}>
          <div style={{ padding: "16px", border: "1px solid var(--border)", borderRadius: "var(--radius-panel)" }}>
            <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Sandbox execution</h2>
            {run.execution ? (
              <p className="mono" style={{ margin: 0, fontSize: "13px" }}>
                Exit class: <strong>{run.execution.exit_class}</strong>
              </p>
            ) : (
              <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)" }}>
                No execution record recorded yet.
              </p>
            )}
          </div>

          {pastExecution && (
            <div style={{ padding: "16px", border: "1px solid var(--border)", borderRadius: "var(--radius-panel)" }}>
              <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Passed before review</h2>
              <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13px", display: "grid", gap: "4px" }}>
                <li>Static validation (Python AST &amp; imports)</li>
                <li>Test structure check</li>
                <li>Secret scan</li>
                <li>Sandbox execution ({run.execution?.exit_class || "OK"})</li>
              </ul>
            </div>
          )}

          <p style={{ margin: 0, fontSize: "12px", color: "var(--text-secondary)" }}>
            Generated tests are structure-checked but not executed by the pipeline. Detailed logs aren&apos;t available from the API yet.
          </p>
        </section>
      )}

      {activeTab === "review" && (
        <section style={{ display: "grid", gap: "16px" }}>
          {!run.approval ? (
            <EmptyState title="No approval record" description="An approval record is created once the artifact is sealed." />
          ) : (
            <div style={{ padding: "20px", border: "1px solid var(--border)", borderRadius: "var(--radius-panel)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "12px" }}>
                <h2 style={{ margin: 0, fontSize: "16px" }}>Artifact Approval</h2>
                <StatusBadge phase={phase} />
              </div>

              <dl style={{ display: "grid", gridTemplateColumns: "160px 1fr", gap: "8px", fontSize: "13px", margin: "0 0 16px" }}>
                <dt style={{ color: "var(--text-secondary)" }}>Files</dt>
                <dd style={{ margin: 0 }}>{fileCount} sealed file(s)</dd>
                <dt style={{ color: "var(--text-secondary)" }}>Manifest SHA-256</dt>
                <dd style={{ margin: 0, display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                  <code className="mono" style={{ fontSize: "12px", wordBreak: "break-all" }}>
                    {run.approval.artifact_manifest_sha256}
                  </code>
                  <CopyButton text={run.approval.artifact_manifest_sha256} label="Copy hash" />
                </dd>
                <dt style={{ color: "var(--text-secondary)" }}>Expires at</dt>
                <dd style={{ margin: 0 }}><TimeDisplay iso={run.approval.expires_at} /></dd>
              </dl>

              <p style={{ margin: "0 0 16px", fontSize: "13px", color: "var(--text-secondary)" }}>
                You are approving exactly this sealed set of files. Approval does not publish — you will confirm publishing separately.
              </p>

              {phase === RUN_PHASES.AWAITING_REVIEW && (
                <div style={{ display: "flex", gap: "10px" }}>
                  <Button variant="primary" onClick={() => setConfirmModal("approve")}>
                    <Check size={15} aria-hidden="true" />
                    <span>Approve artifact</span>
                  </Button>
                  <Button variant="danger" onClick={() => setConfirmModal("reject")}>
                    <X size={15} aria-hidden="true" />
                    <span>Reject</span>
                  </Button>
                </div>
              )}

              {phase === RUN_PHASES.APPROVAL_EXPIRED && (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => navigate(`/app/new?prefill=${encodeURIComponent(run.request_text || "")}`)}
                >
                  Approval expired — start a new run with this request
                </Button>
              )}
            </div>
          )}
        </section>
      )}

      {activeTab === "publish" && (
        <section style={{ display: "grid", gap: "16px" }}>
          {run.approval?.status !== "approved" ? (
            <EmptyState title="Approval required" description="Approve the sealed artifact in Review & approval before configuring GitHub publishing." />
          ) : phase === RUN_PHASES.PUBLISHED && isValidGitHubUrl(run.publish_job?.repo_url) ? (
            <div style={{ padding: "20px", border: "1px solid var(--brand-forest)", borderRadius: "var(--radius-panel)", background: "var(--surface-mint)" }}>
              <h2 style={{ margin: "0 0 8px", fontSize: "16px", color: "var(--text-forest)" }}>
                Published to GitHub
              </h2>
              <p style={{ margin: "0 0 12px", fontSize: "13px" }}>
                Account: <strong>@{run.publish_job.github_username}</strong> · Repository: <code className="mono">{run.publish_job.repo_name}</code>
              </p>
              <a href={run.publish_job.repo_url} target="_blank" rel="noopener noreferrer">
                <Button variant="forest">
                  <GitHubMark size={15} />
                  <span>Open repository on GitHub</span>
                </Button>
              </a>
            </div>
          ) : phase === RUN_PHASES.PUBLISH_FAILED ? (
            <div style={{ padding: "20px", border: "1px solid #FCA5A5", borderRadius: "var(--radius-panel)", background: "var(--error-bg)" }}>
              <h2 style={{ margin: "0 0 8px", fontSize: "16px", color: "var(--error)" }}>Publishing failed</h2>
              <pre className="mono" style={{ margin: "0 0 12px", fontSize: "12px", whiteSpace: "pre-wrap" }}>
                {run.publish_job?.error || "Unknown publishing error"}
              </pre>
              <Button variant="secondary" disabled={actionBusy} onClick={handleRetryPublish}>
                {actionBusy ? "Retrying..." : "Retry publish"}
              </Button>
            </div>
          ) : (phase === RUN_PHASES.QUEUED_PUBLISH || phase === RUN_PHASES.PUBLISHING) ? (
            <div style={{ padding: "20px", border: "1px solid var(--border)", borderRadius: "var(--radius-panel)" }}>
              <StatusBadge phase={phase} />
              <p style={{ margin: "10px 0 0", fontSize: "13px", color: "var(--text-secondary)" }}>
                Publishing to <strong>@{run.publish_job?.github_username}</strong> / <code className="mono">{run.publish_job?.repo_name}</code>...
              </p>
            </div>
          ) : integrations.length === 0 ? (
            <div style={{ padding: "20px", border: "1px solid var(--border)", borderRadius: "var(--radius-panel)" }}>
              <h2 style={{ margin: "0 0 8px", fontSize: "16px" }}>GitHub account required</h2>
              <p style={{ margin: "0 0 14px", fontSize: "13px", color: "var(--text-secondary)" }}>
                Connect your GitHub account before publishing this project.
              </p>
              <Link to="/app/github">
                <Button variant="primary">Connect GitHub Account</Button>
              </Link>
            </div>
          ) : (
            <div style={{ padding: "20px", border: "1px solid var(--border)", borderRadius: "var(--radius-panel)", maxWidth: "520px" }}>
              <h2 style={{ margin: "0 0 12px", fontSize: "16px" }}>Publish to GitHub</h2>
              <div style={{ display: "flex", gap: "8px", marginBottom: "14px" }}>
                <Button variant={publishMode === "new_repo" ? "forest" : "secondary"} size="sm" onClick={() => setPublishMode("new_repo")}>
                  New private repo
                </Button>
                <Button variant={publishMode === "pull_request" ? "forest" : "secondary"} size="sm" onClick={() => setPublishMode("pull_request")}>
                  Pull request to existing repo
                </Button>
              </div>
              <div style={{ display: "grid", gap: "12px" }}>
                <div>
                  <label htmlFor="pub-account" style={{ display: "block", fontSize: "13px", fontWeight: 500, marginBottom: "4px" }}>
                    GitHub account
                  </label>
                  <select
                    id="pub-account"
                    value={selectedIntegrationId}
                    onChange={(e) => setSelectedIntegrationId(e.target.value)}
                    style={{ width: "100%", minHeight: "38px", padding: "6px 10px", border: "1px solid var(--border-control)", borderRadius: "var(--radius-control)" }}
                  >
                    <option value="">Select GitHub Account</option>
                    {integrations.map((ig) => (
                      <option key={ig.id} value={ig.id}>@{ig.github_username}</option>
                    ))}
                  </select>
                </div>

                {publishMode === "new_repo" ? (
                  <>
                    <div>
                      <label htmlFor="pub-repo" style={{ display: "block", fontSize: "13px", fontWeight: 500, marginBottom: "4px" }}>
                        Repository name
                      </label>
                      <input
                        id="pub-repo"
                        type="text"
                        maxLength={100}
                        value={repoName}
                        onChange={(e) => setRepoName(e.target.value)}
                        placeholder={`devora-${runId.slice(0, 8)}`}
                        style={{ width: "100%", minHeight: "38px", padding: "6px 10px", border: "1px solid var(--border-control)", borderRadius: "var(--radius-control)" }}
                      />
                      <div className="mono" style={{ fontSize: "11px", color: "var(--text-secondary)", marginTop: "4px" }}>
                        Sanitized: {sanitizeRepoName(repoName) || `devora-${runId.slice(0, 8)}`}
                      </div>
                    </div>
                    <div style={{ fontSize: "13px", color: "var(--text-secondary)" }}>
                      Visibility: <strong>Private</strong> — Devora currently creates private repositories only.
                    </div>
                  </>
                ) : (
                  <>
                    <div>
                      <label htmlFor="pub-existing-repo" style={{ display: "block", fontSize: "13px", fontWeight: 500, marginBottom: "4px" }}>
                        Target repository
                      </label>
                      {reposLoading ? (
                        <div style={{ fontSize: "12px", color: "var(--text-secondary)" }}>Loading repositories...</div>
                      ) : reposError ? (
                        <div style={{ fontSize: "12px", color: "var(--error)" }}>{reposError}</div>
                      ) : (
                        <select
                          id="pub-existing-repo"
                          value={selectedRepoFullName}
                          onChange={(e) => {
                            const val = e.target.value;
                            setSelectedRepoFullName(val);
                            const found = reposList.find((r) => r.full_name === val);
                            if (found) setBaseBranch(found.default_branch || "main");
                          }}
                          style={{ width: "100%", minHeight: "38px", padding: "6px 10px", border: "1px solid var(--border-control)", borderRadius: "var(--radius-control)" }}
                        >
                          <option value="">Select repository</option>
                          {reposList.map((r) => (
                            <option key={r.full_name} value={r.full_name}>{r.full_name}</option>
                          ))}
                        </select>
                      )}
                    </div>
                    <div>
                      <label htmlFor="pub-base-branch" style={{ display: "block", fontSize: "13px", fontWeight: 500, marginBottom: "4px" }}>
                        Base branch
                      </label>
                      <input
                        id="pub-base-branch"
                        type="text"
                        value={baseBranch}
                        onChange={(e) => setBaseBranch(e.target.value)}
                        placeholder="main"
                        style={{ width: "100%", minHeight: "38px", padding: "6px 10px", border: "1px solid var(--border-control)", borderRadius: "var(--radius-control)" }}
                      />
                    </div>
                    <div>
                      <label htmlFor="pub-subdir" style={{ display: "block", fontSize: "13px", fontWeight: 500, marginBottom: "4px" }}>
                        Target folder (optional)
                      </label>
                      <input
                        id="pub-subdir"
                        type="text"
                        value={targetSubdir}
                        onChange={(e) => setTargetSubdir(e.target.value)}
                        placeholder="e.g. tools/my-script"
                        style={{ width: "100%", minHeight: "38px", padding: "6px 10px", border: "1px solid var(--border-control)", borderRadius: "var(--radius-control)" }}
                      />
                      {validateTargetSubdir(targetSubdir) && (
                        <div style={{ fontSize: "12px", color: "var(--error)", marginTop: "4px" }}>
                          {validateTargetSubdir(targetSubdir)}
                        </div>
                      )}
                    </div>
                  </>
                )}

                <Button
                  variant="primary"
                  disabled={!selectedIntegrationId || (publishMode === "pull_request" && (!selectedRepoFullName || Boolean(validateTargetSubdir(targetSubdir))))}
                  onClick={() => setConfirmModal("publish")}
                >
                  Continue to confirm
                </Button>
              </div>
            </div>
          )}
        </section>
      )}

      {activeTab === "activity" && (
        <section>
          {events.length === 0 ? (
            <EmptyState title="No audit events yet" description="Approval and publishing events will appear here." />
          ) : (
            <ul style={{ listStyle: "none", padding: 0, margin: 0, borderTop: "1px solid var(--border)" }}>
              {events.map((ev) => {
                let payload = {};
                try {
                  payload = ev.payload_json ? JSON.parse(ev.payload_json) : {};
                } catch {
                  payload = {};
                }
                return (
                  <li key={ev.event_id} style={{ padding: "10px 0", borderBottom: "1px solid var(--border)", fontSize: "13px", display: "flex", justifyContent: "space-between", gap: "12px", flexWrap: "wrap" }}>
                    <div>
                      <strong>{EVENT_LABELS[ev.event_type] || <code className="mono">{ev.event_type}</code>}</strong>
                      {payload.github_username && <span style={{ marginLeft: "8px", color: "var(--text-secondary)" }}>@{payload.github_username}</span>}
                      {payload.repo_name && <span className="mono" style={{ marginLeft: "8px", color: "var(--text-secondary)" }}>{payload.repo_name}</span>}
                    </div>
                    <span style={{ color: "var(--text-secondary)", fontSize: "12px" }}>
                      <TimeDisplay iso={ev.created_at} />
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      )}

      <Modal
        open={confirmModal === "approve"}
        title="Confirm artifact approval"
        onClose={() => setConfirmModal(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmModal(null)}>Cancel</Button>
            <Button variant="primary" disabled={actionBusy} onClick={() => handleDecision("approve")}>
              {actionBusy ? "Approving..." : "Confirm approval"}
            </Button>
          </>
        }
      >
        <p style={{ margin: 0 }}>
          You are approving the sealed artifact with SHA-256{" "}
          <code className="mono">{run.approval?.artifact_manifest_sha256?.slice(0, 16)}…</code>.
          Approval does not publish automatically.
        </p>
      </Modal>

      <Modal
        open={confirmModal === "reject"}
        title="Reject artifact"
        onClose={() => setConfirmModal(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmModal(null)}>Cancel</Button>
            <Button variant="danger" disabled={actionBusy} onClick={() => handleDecision("reject")}>
              {actionBusy ? "Rejecting..." : "Confirm rejection"}
            </Button>
          </>
        }
      >
        <p style={{ margin: 0 }}>Rejecting this artifact prevents it from being published.</p>
      </Modal>

      <Modal
        open={confirmModal === "publish"}
        title="Confirm GitHub publishing"
        onClose={() => setConfirmModal(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmModal(null)}>Cancel</Button>
            <Button variant="primary" disabled={actionBusy} onClick={handleConfirmPublish}>
              {actionBusy ? "Queuing..." : "Confirm & Publish"}
            </Button>
          </>
        }
      >
        {publishMode === "pull_request" ? (
          <>
            <p style={{ margin: "0 0 10px" }}>
              Open a pull request on <strong>{selectedRepoFullName}</strong> from a new branch{" "}
              <code className="mono">devora/{runId.slice(0, 8)}-…</code> using{" "}
              <strong>@{integrations.find((i) => i.id === selectedIntegrationId)?.github_username}</strong>.
            </p>
            <p style={{ margin: 0, fontSize: "12px", color: "var(--text-secondary)" }}>
              Nothing is pushed directly to the base branch ({baseBranch || "main"}).
            </p>
          </>
        ) : (
          <>
            <p style={{ margin: "0 0 10px" }}>
              Publish approved files to{" "}
              <strong>@{integrations.find((i) => i.id === selectedIntegrationId)?.github_username}</strong> /{" "}
              <code className="mono">{sanitizeRepoName(repoName) || `devora-${runId.slice(0, 8)}`}</code> (Private).
            </p>
            <p style={{ margin: 0, fontSize: "12px", color: "var(--warning-text)" }}>
              If a repository with this name already exists in your account, Devora will add a commit to it.
            </p>
          </>
        )}
      </Modal>
    </div>
  );
}
