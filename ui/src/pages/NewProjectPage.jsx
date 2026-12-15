import React, { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { Button } from "../components/ui/Button.jsx";

const EXAMPLES = [
  {
    label: "Text statistics CLI",
    prompt: "Build a Python CLI tool using only the standard library that analyzes a text string for word count, character frequency, and reading time, with pytest unit tests and a README.",
  },
  {
    label: "Date-range utility",
    prompt: "Create a Python module using datetime that computes business days between two dates and formats ISO date ranges, with pytest unit tests and a README.",
  },
  {
    label: "In-memory LRU cache",
    prompt: "Implement a generic LRU cache in Python using collections.OrderedDict with get/put/evict operations, pytest unit tests, and a README.",
  },
];

export default function NewProjectPage() {
  const { request } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [text, setText] = useState(() => searchParams.get("prefill") || "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const trimmed = text.trim();
  const overLimit = text.length > 10000;

  async function handleSubmit(e) {
    e.preventDefault();
    if (!trimmed || overLimit || submitting) return;
    setError("");
    setSubmitting(true);
    try {
      const data = await request("/v1/runs", {
        method: "POST",
        body: JSON.stringify({ request: trimmed }),
      });
      navigate(`/app/runs/${data.run_id}`);
    } catch (err) {
      setError(err.message || "Could not create run.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div style={{ maxWidth: "760px" }}>
      <h1 style={{ margin: "0 0 6px", fontSize: "22px" }}>New project</h1>
      <p style={{ margin: "0 0 18px", color: "var(--text-secondary)", fontSize: "14px" }}>
        Describe a Python project whose entry point runs non-interactively and exits. Servers and{" "}
        <code className="mono">input()</code> aren&apos;t supported. The sandbox has no network access.
      </p>

      {error && (
        <div
          role="alert"
          style={{
            padding: "10px 12px",
            marginBottom: "14px",
            borderRadius: "var(--radius-control)",
            background: "var(--error-bg)",
            border: "1px solid #FCA5A5",
            color: "var(--error)",
            fontSize: "13px",
          }}
        >
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit}>
        <label htmlFor="project-prompt" style={{ display: "block", fontWeight: 500, marginBottom: "6px", fontSize: "13px" }}>
          Project requirement
        </label>
        <textarea
          id="project-prompt"
          rows={7}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Example: Write a Python CLI that parses CSV rows and outputs summary statistics..."
          style={{
            width: "100%",
            padding: "12px",
            border: "1px solid var(--border-control)",
            borderRadius: "var(--radius-panel)",
            fontFamily: "var(--font-sans)",
            fontSize: "14px",
            lineHeight: 1.5,
            resize: "vertical",
          }}
        />
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "8px" }}>
          <span className="tabular" style={{ fontSize: "12px", color: overLimit ? "var(--error)" : "var(--text-secondary)" }}>
            {text.length} / 10,000 characters
          </span>
          <Button type="submit" disabled={!trimmed || overLimit || submitting}>
            {submitting ? "Creating run..." : "Generate project"}
          </Button>
        </div>
      </form>

      <section style={{ marginTop: "28px", borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: "14px", color: "var(--text-secondary)" }}>
          Standard-library examples
        </h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
          {EXAMPLES.map((ex) => (
            <Button
              key={ex.label}
              variant="secondary"
              size="sm"
              onClick={() => setText(ex.prompt)}
            >
              {ex.label}
            </Button>
          ))}
        </div>
      </section>
    </div>
  );
}
