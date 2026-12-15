"use client";

import React, { useEffect, useState } from "react";

const DEFAULT_API = process.env.NEXT_PUBLIC_DEVORA_API_URL || "http://127.0.0.1:8000";

interface RunState {
  run_id: string;
  status: string;
  approval_id?: string;
  artifact_manifest_sha256?: string;
  execution_id?: string;
  nonce?: string;
}

export default function HomePage() {
  const [apiKey, setApiKey] = useState("");
  const [prompt, setPrompt] = useState("");
  const [runId, setRunId] = useState<string | null>(null);
  const [runState, setRunState] = useState<RunState | null>(null);
  const [error, setError] = useState("");
  const [decisionResult, setDecisionResult] = useState<RunState | null>(null);

  async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
    const res = await fetch(`${DEFAULT_API}${path}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        "X-API-Key": apiKey,
        ...(options.headers || {}),
      },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error((data as { detail?: string }).detail || `Request failed (${res.status})`);
    }
    return data as T;
  }

  async function handleGenerate(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setDecisionResult(null);
    try {
      const data = await apiFetch<RunState>("/v1/runs", {
        method: "POST",
        body: JSON.stringify({ request: prompt }),
      });
      setRunId(data.run_id);
      setRunState(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    }
  }

  useEffect(() => {
    if (!runId || !apiKey) return;
    const status = runState?.status;
    if (status && !["queued", "running"].includes(status)) return;

    const timer = setInterval(async () => {
      try {
        const data = await apiFetch<RunState>(`/v1/runs/${runId}`);
        setRunState(data);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Polling error");
      }
    }, 2000);
    return () => clearInterval(timer);
  }, [runId, apiKey, runState?.status]);

  async function handleDecision(action: "approve" | "reject") {
    if (!runState?.approval_id || !runId) return;
    setError("");
    try {
      const data = await apiFetch<RunState>(`/v1/runs/${runId}/${action}`, {
        method: "POST",
        body: JSON.stringify({
          approval_id: runState.approval_id,
          artifact_manifest_sha256: runState.artifact_manifest_sha256,
          execution_id: runState.execution_id,
          nonce: runState.nonce,
        }),
      });
      setDecisionResult(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Decision error");
    }
  }

  return (
    <main style={{ maxWidth: 860, margin: "2rem auto", padding: "0 1rem" }}>
      <h1>Devora</h1>
      <p>Generate, validate, review, and publish software safely.</p>

      <section style={{ marginBottom: "1rem" }}>
        <label>
          API Key:{" "}
          <input
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="devora_..."
            style={{ width: 320 }}
          />
        </label>
      </section>

      <form onSubmit={handleGenerate} style={{ marginBottom: "1.5rem" }}>
        <textarea
          rows={4}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Describe what Devora should build..."
          style={{ width: "100%", marginBottom: "0.5rem" }}
        />
        <button type="submit" disabled={!apiKey || !prompt.trim()}>
          Create Run
        </button>
      </form>

      {error && <p style={{ color: "crimson" }}>{error}</p>}

      {runState && (
        <section style={{ border: "1px solid #ddd", padding: "1rem", borderRadius: 6 }}>
          <h2>Run {runId}</h2>
          <p>
            Status: <strong>{runState.status}</strong>
          </p>
          {runState.artifact_manifest_sha256 && (
            <p>
              Manifest SHA-256: <code>{runState.artifact_manifest_sha256}</code>
            </p>
          )}
          {runState.status === "waiting_approval" && !decisionResult && (
            <div style={{ display: "flex", gap: "0.5rem" }}>
              <button type="button" onClick={() => handleDecision("approve")}>
                Approve &amp; Publish
              </button>
              <button type="button" onClick={() => handleDecision("reject")}>
                Reject
              </button>
            </div>
          )}
          {decisionResult && (
            <p>
              Decision recorded: <strong>{decisionResult.status}</strong>
            </p>
          )}
        </section>
      )}
    </main>
  );
}
