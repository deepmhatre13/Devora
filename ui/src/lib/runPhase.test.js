import { describe, expect, it } from "vitest";
import {
  deriveRunPhase,
  isValidGitHubUrl,
  RUN_PHASES,
  safeNextPath,
  sanitizeRepoName,
  validateTargetSubdir,
} from "./runPhase.js";

describe("deriveRunPhase", () => {
  const future = new Date(Date.now() + 3600_000).toISOString();
  const past = new Date(Date.now() - 3600_000).toISOString();

  it("maps queued, running, failed", () => {
    expect(deriveRunPhase({ status: "queued" })).toBe(RUN_PHASES.QUEUED);
    expect(deriveRunPhase({ status: "running" })).toBe(RUN_PHASES.RUNNING);
    expect(deriveRunPhase({ status: "failed" })).toBe(RUN_PHASES.FAILED);
  });

  it("maps awaiting_review and approval_expired", () => {
    expect(
      deriveRunPhase({ status: "waiting_approval", approval: { status: "pending", expires_at: future } })
    ).toBe(RUN_PHASES.AWAITING_REVIEW);
    expect(
      deriveRunPhase({ status: "waiting_approval", approval: { status: "pending", expires_at: past } })
    ).toBe(RUN_PHASES.APPROVAL_EXPIRED);
  });

  it("maps rejected even when run.status is waiting_approval", () => {
    expect(
      deriveRunPhase({ status: "waiting_approval", approval: { status: "rejected" } })
    ).toBe(RUN_PHASES.REJECTED);
  });

  it("maps approved-unconfigured, queued_publish, publishing, publish_failed, published", () => {
    expect(
      deriveRunPhase({
        status: "waiting_approval",
        approval: { status: "approved" },
        publish_job: { status: "pending" },
      })
    ).toBe(RUN_PHASES.APPROVED_UNCONFIGURED);

    expect(
      deriveRunPhase({
        status: "waiting_approval",
        approval: { status: "approved" },
        publish_job: { status: "pending", github_username: "alice" },
      })
    ).toBe(RUN_PHASES.QUEUED_PUBLISH);

    expect(
      deriveRunPhase({
        status: "waiting_approval",
        approval: { status: "approved" },
        publish_job: { status: "in_progress" },
      })
    ).toBe(RUN_PHASES.PUBLISHING);

    expect(
      deriveRunPhase({
        status: "waiting_approval",
        approval: { status: "approved" },
        publish_job: { status: "failed", error: "err" },
      })
    ).toBe(RUN_PHASES.PUBLISH_FAILED);

    expect(
      deriveRunPhase({
        status: "completed",
        approval: { status: "approved" },
        publish_job: { status: "done", repo_url: "https://github.com/alice/demo" },
      })
    ).toBe(RUN_PHASES.PUBLISHED);
  });
});

describe("safeNextPath, sanitizeRepoName, isValidGitHubUrl", () => {
  it("rejects open redirects", () => {
    expect(safeNextPath("//evil.com")).toBe("/app");
    expect(safeNextPath("https://evil.com")).toBe("/app");
    expect(safeNextPath("\\evil")).toBe("/app");
    expect(safeNextPath("/app/runs/123")).toBe("/app/runs/123");
  });

  it("sanitizes repo names", () => {
    expect(sanitizeRepoName("  --my app!!-- ")).toBe("my-app");
  });

  it("validates GitHub URLs", () => {
    expect(isValidGitHubUrl("https://github.com/a/b")).toBe(true);
    expect(isValidGitHubUrl("javascript:alert(1)")).toBe(false);
  });

  it("validates target_subdir", () => {
    expect(validateTargetSubdir("")).toBe("");
    expect(validateTargetSubdir("tools/demo")).toBe("");
    expect(validateTargetSubdir("/abs")).not.toBe("");
    expect(validateTargetSubdir("../evil")).not.toBe("");
    expect(validateTargetSubdir("a\\b")).not.toBe("");
    expect(validateTargetSubdir("C:evil")).not.toBe("");
  });
});
