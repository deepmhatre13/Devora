import React, { useState } from "react";
import { AlertCircle, Check, Copy } from "lucide-react";
import { Button } from "./Button.jsx";

export function EmptyState({ title, description, action }) {
  return (
    <div style={{ padding: "32px 16px", textAlign: "center", border: "1px dashed var(--border)", borderRadius: "var(--radius-panel)" }}>
      <p style={{ margin: "0 0 6px", fontWeight: 600, color: "var(--text)" }}>{title}</p>
      {description && <p style={{ margin: "0 0 16px", color: "var(--text-secondary)", fontSize: "13px" }}>{description}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ message, onRetry }) {
  return (
    <div
      role="alert"
      style={{
        padding: "16px",
        border: "1px solid #FCA5A5",
        background: "var(--error-bg)",
        color: "var(--error)",
        borderRadius: "var(--radius-panel)",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "12px",
      }}
    >
      <span style={{ display: "inline-flex", alignItems: "center", gap: "8px", fontSize: "13px" }}>
        <AlertCircle size={16} aria-hidden="true" />
        <span>{message || "Something went wrong."}</span>
      </span>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}

export function LoadingState({ label = "Loading..." }) {
  return (
    <div aria-busy="true" style={{ padding: "24px 0", color: "var(--text-secondary)", fontSize: "13px" }}>
      {label}
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(text || "");
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard unavailable
    }
  }

  return (
    <Button variant="ghost" size="sm" onClick={handleCopy} aria-label={copied ? "Copied" : label}>
      {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
      <span>{copied ? "Copied" : label}</span>
    </Button>
  );
}

export function TimeDisplay({ iso }) {
  if (!iso) return <span className="mono">—</span>;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return <span className="mono">{iso}</span>;
  return (
    <time dateTime={iso} title={date.toISOString()} className="tabular">
      {date.toLocaleString()}
    </time>
  );
}
