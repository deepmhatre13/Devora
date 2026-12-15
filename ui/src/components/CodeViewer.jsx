import React, { useState } from "react";
import { Highlight, themes } from "prism-react-renderer";
import { Download, WrapText } from "lucide-react";
import { detectLanguage } from "../lib/fileTree.js";
import { Button } from "./ui/Button.jsx";
import { CopyButton } from "./ui/StateViews.jsx";

export function CodeViewer({ path, content, meta }) {
  const [wrap, setWrap] = useState(() => localStorage.getItem("devora_wrap_code") === "1");
  const text = content || "";
  const isLarge = text.length > 200_000;
  const lang = detectLanguage(path);

  function handleDownload() {
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = (path || "file.txt").split("/").pop();
    a.click();
    URL.revokeObjectURL(url);
  }

  if (!path) {
    return (
      <div style={{ padding: "24px", color: "var(--text-secondary)", fontSize: "13px" }}>
        Select a file from the explorer to inspect its contents.
      </div>
    );
  }

  return (
    <div style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-panel)", overflow: "hidden" }}>
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "space-between",
          alignItems: "center",
          gap: "8px",
          padding: "8px 12px",
          background: "var(--surface-muted)",
          borderBottom: "1px solid var(--border)",
        }}
      >
        <div>
          <span className="mono" style={{ fontSize: "13px", fontWeight: 600 }}>{path}</span>
          {meta?.sha256 && (
            <span className="mono" style={{ marginLeft: "10px", fontSize: "11px", color: "var(--text-secondary)" }}>
              sha256: {meta.sha256.slice(0, 12)}… · {meta.size} B
            </span>
          )}
        </div>
        <div style={{ display: "flex", gap: "6px" }}>
          <Button
            variant="ghost"
            size="sm"
            aria-pressed={wrap}
            onClick={() => setWrap((w) => !w)}
          >
            <WrapText size={14} aria-hidden="true" />
            <span>{wrap ? "Unwrap" : "Wrap"}</span>
          </Button>
          <CopyButton text={text} label="Copy" />
          <Button variant="ghost" size="sm" onClick={handleDownload}>
            <Download size={14} aria-hidden="true" />
            <span>Download</span>
          </Button>
        </div>
      </div>

      {isLarge ? (
        <div style={{ padding: "12px" }}>
          <p style={{ margin: "0 0 8px", fontSize: "12px", color: "var(--warning-text)" }}>
            File exceeds 200 KB; syntax highlighting disabled for performance.
          </p>
          <pre
            className="mono"
            style={{
              margin: 0,
              overflowX: "auto",
              fontSize: "12.5px",
              whiteSpace: wrap ? "pre-wrap" : "pre",
            }}
          >
            {text}
          </pre>
        </div>
      ) : (
        <Highlight theme={themes.github} code={text} language={lang}>
          {({ style, tokens, getLineProps, getTokenProps }) => (
            <pre
              className="mono"
              style={{
                ...style,
                margin: 0,
                padding: "12px",
                overflowX: "auto",
                fontSize: "12.5px",
                lineHeight: 1.5,
                background: "#FFFFFF",
                whiteSpace: wrap ? "pre-wrap" : "pre",
              }}
            >
              {tokens.map((line, i) => (
                <div key={i} {...getLineProps({ line })}>
                  <span
                    className="tabular"
                    style={{
                      display: "inline-block",
                      width: "36px",
                      userSelect: "none",
                      color: "var(--text-secondary)",
                      fontSize: "11px",
                    }}
                  >
                    {i + 1}
                  </span>
                  {line.map((token, key) => (
                    <span key={key} {...getTokenProps({ token })} />
                  ))}
                </div>
              ))}
            </pre>
          )}
        </Highlight>
      )}
    </div>
  );
}
