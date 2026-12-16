export const RUN_PHASES = {
  QUEUED: "queued",
  RUNNING: "running",
  FAILED: "failed",
  AWAITING_REVIEW: "awaiting_review",
  APPROVAL_EXPIRED: "approval_expired",
  REJECTED: "rejected",
  APPROVED_UNCONFIGURED: "approved_unconfigured",
  QUEUED_PUBLISH: "queued_publish",
  PUBLISHING: "publishing",
  PUBLISH_FAILED: "publish_failed",
  PUBLISHED: "published",
};

export const PHASE_META = {
  queued: { label: "Queued", tone: "neutral" },
  running: { label: "Running", tone: "active" },
  failed: { label: "Failed", tone: "error" },
  awaiting_review: { label: "Awaiting review", tone: "warning" },
  approval_expired: { label: "Approval expired", tone: "warning" },
  rejected: { label: "Rejected", tone: "neutral_dark" },
  approved_unconfigured: { label: "Approved — publish not configured", tone: "forest" },
  queued_publish: { label: "Queued for publishing", tone: "emerald" },
  publishing: { label: "Publishing", tone: "emerald" },
  publish_failed: { label: "Publish failed", tone: "error" },
  published: { label: "Published", tone: "published" },
};

export const TERMINAL_REASON_LABELS = {
  FAILED_EXHAUSTED: "Devora reached the maximum number of repair attempts without a passing run.",
  NO_PROGRESS: "The same error repeated, so Devora stopped retrying.",
  BUDGET_EXCEEDED: "The run exceeded its token or wall-clock time budget.",
  SECRET_SCAN_BLOCKED: "Secret scanning detected a potential credential and blocked the artifact.",
  INVALID_RUN_RECORD: "The run record was incomplete or malformed.",
  PIPELINE_FAILED: "The generation pipeline could not complete this request.",
};

export function formatTerminalReason(reason) {
  if (!reason) return "Generation failed.";
  if (TERMINAL_REASON_LABELS[reason]) return TERMINAL_REASON_LABELS[reason];
  return reason;
}

export function deriveRunPhase(run, nowMs = Date.now()) {
  if (!run) return RUN_PHASES.QUEUED;
  const { status, approval, publish_job: pub } = run;

  if (status === "queued") return RUN_PHASES.QUEUED;
  if (status === "running") return RUN_PHASES.RUNNING;
  if (status === "failed") return RUN_PHASES.FAILED;

  if (pub) {
    if (pub.status === "done" && (isValidGitHubUrl(pub.repo_url) || isValidGitHubUrl(pub.pr_url))) {
      return RUN_PHASES.PUBLISHED;
    }
    if (pub.status === "failed") return RUN_PHASES.PUBLISH_FAILED;
    if (pub.status === "in_progress") return RUN_PHASES.PUBLISHING;
    if (pub.status === "pending" && (pub.github_username || pub.integration_id)) {
      return RUN_PHASES.QUEUED_PUBLISH;
    }
  }

  if (approval) {
    if (approval.status === "rejected") return RUN_PHASES.REJECTED;
    if (approval.status === "approved") return RUN_PHASES.APPROVED_UNCONFIGURED;
    if (approval.status === "pending") {
      const exp = approval.expires_at ? Date.parse(approval.expires_at) : NaN;
      if (!Number.isNaN(exp) && exp <= nowMs) {
        return RUN_PHASES.APPROVAL_EXPIRED;
      }
      return RUN_PHASES.AWAITING_REVIEW;
    }
  }

  if (status === "completed") return RUN_PHASES.PUBLISHED;
  return RUN_PHASES.AWAITING_REVIEW;
}

export function deriveProjectName(run) {
  if (!run) return "Untitled project";
  if (run.publish_job?.repo_name) return run.publish_job.repo_name;
  const text = (run.request_text || "").trim().replace(/\s+/g, " ");
  if (!text) return `Run ${(run.run_id || "").slice(0, 8)}`;
  return text.length > 60 ? `${text.slice(0, 57)}...` : text;
}

export function safeNextPath(raw) {
  if (!raw || typeof raw !== "string") return "/app";
  const trimmed = raw.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.includes("\\")) {
    return "/app";
  }
  if (/^\/[a-zA-Z]+:/.test(trimmed)) return "/app";
  return trimmed;
}

export function sanitizeRepoName(raw) {
  return (raw || "")
    .trim()
    .replace(/[^a-zA-Z0-9._-]/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 100);
}

export function isValidGitHubUrl(url) {
  return typeof url === "string" && url.startsWith("https://github.com/");
}

export function isUuid(val) {
  return typeof val === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(val);
}

export function validateTargetSubdir(raw) {
  const val = (raw || "").trim();
  if (!val) return "";
  if (val.startsWith("/") || val.startsWith("\\")) return "Path must be relative";
  if (val.includes("\\")) return "Use forward slashes (/)";
  if (/^[a-zA-Z]:/.test(val)) return "Drive prefixes are not allowed";
  const parts = val.split("/");
  if (parts.some((p) => p === "" || p === "." || p === "..")) {
    return "Path cannot contain empty segments or '..'";
  }
  return "";
}
