import React, { useEffect, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import { Button } from "../ui/Button.jsx";
import { GitHubMark } from "../ui/Logo.jsx";
import styles from "./WorkflowAnimation.module.css";

const STAGES = [
  { id: "describe", label: "Describe", detail: "Sample requirement: 'Build a date-range CLI with tests'" },
  { id: "generate", label: "Generate", detail: "Model produces main.py, test_main.py, README.md" },
  { id: "validate", label: "Validate", detail: "Syntax, imports, and test structure checked" },
  { id: "execute", label: "Execute", detail: "Sandbox (network: none, exit: OK)" },
  { id: "review", label: "Review", detail: "Artifact sealed with SHA-256 for human review" },
  { id: "approve", label: "Approve", detail: "Human approves exact sealed artifact" },
  { id: "publish", label: "Publish", detail: "Private repository created on GitHub" },
];

export function WorkflowAnimation() {
  const prefersReduced =
    typeof window !== "undefined" &&
    window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const [activeStage, setActiveStage] = useState(prefersReduced ? 6 : 0);
  const [paused, setPaused] = useState(prefersReduced);
  const [inView, setInView] = useState(true);
  const containerRef = useRef(null);

  useEffect(() => {
    if (!containerRef.current || typeof IntersectionObserver === "undefined") return undefined;
    const obs = new IntersectionObserver(
      ([entry]) => setInView(entry.isIntersecting),
      { threshold: 0.15 }
    );
    obs.observe(containerRef.current);
    return () => obs.disconnect();
  }, []);

  useEffect(() => {
    if (paused || !inView || prefersReduced) return undefined;
    const timer = setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) return;
      setActiveStage((prev) => (prev + 1) % STAGES.length);
    }, 2000);
    return () => clearInterval(timer);
  }, [paused, inView, prefersReduced]);

  return (
    <div
      ref={containerRef}
      className={styles.wrapper}
      role="img"
      aria-label="Illustrative workflow showing Describe, Generate, Validate, Execute, Review, Approve, and Publish stages"
    >
      <div className={styles.header}>
        <span className={styles.caption}>Illustrative workflow (sample project)</span>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setPaused((p) => !p)}
          aria-label={paused ? "Play workflow animation" : "Pause workflow animation"}
        >
          {paused ? <Play size={14} aria-hidden="true" /> : <Pause size={14} aria-hidden="true" />}
          <span>{paused ? "Play" : "Pause"}</span>
        </Button>
      </div>

      <div className={styles.desktopStage} aria-hidden="true">
        <div className={`${styles.node} ${activeStage === 0 ? styles.nodeActive : ""}`}>
          <strong style={{ fontSize: "13px" }}>1. Requirement</strong>
          <p style={{ fontSize: "12px", color: "var(--text-secondary)", margin: "6px 0 0" }}>
            "Date-range CLI with unit tests"
          </p>
        </div>

        <div className={styles.pipelineCore}>
          <div style={{ fontSize: "13px", fontWeight: 600 }}>Devora Pipeline</div>
          <div className={styles.subNodes}>
            <div className={`${styles.subNode} ${activeStage === 1 ? styles.subNodeActive : ""}`}>
              Generate
            </div>
            <div className={`${styles.subNode} ${activeStage === 2 ? styles.subNodeActive : ""}`}>
              Validate
            </div>
            <div className={`${styles.subNode} ${activeStage === 3 ? styles.subNodeActive : ""}`}>
              Sandbox (net: none)
            </div>
            <div className={`${styles.subNode} ${activeStage >= 4 ? styles.subNodeActive : ""}`}>
              Seal SHA-256
            </div>
          </div>
          {activeStage >= 1 && (
            <div style={{ marginTop: "10px", fontSize: "11px", fontFamily: "var(--font-mono)", opacity: 0.9 }}>
              main.py · test_main.py · README.md
            </div>
          )}
        </div>

        <div className={`${styles.node} ${activeStage === 4 || activeStage === 5 ? styles.nodeActive : ""}`}>
          <strong style={{ fontSize: "13px" }}>Human Gate</strong>
          <div style={{ fontSize: "12px", color: "var(--text-secondary)", marginTop: "4px" }}>
            {activeStage >= 5 ? "Approved (hash bound)" : "Review sealed files"}
          </div>
          <span className={styles.chip}>sha256: 8c8d9ed8...</span>
        </div>

        <div className={`${styles.node} ${activeStage === 6 ? styles.nodeActive : ""}`}>
          <strong style={{ fontSize: "13px", display: "inline-flex", alignItems: "center", gap: "6px" }}>
            <GitHubMark size={14} /> GitHub
          </strong>
          <div style={{ fontSize: "12px", color: "var(--text-secondary)", marginTop: "4px" }}>
            Private repository
          </div>
        </div>
      </div>

      <div className={styles.mobileStage} aria-hidden="true">
        <div className={`${styles.node} ${styles.nodeActive}`}>
          <strong style={{ fontSize: "13px" }}>{STAGES[activeStage].label}</strong>
          <p style={{ fontSize: "13px", color: "var(--text-secondary)", margin: "4px 0 0" }}>
            {STAGES[activeStage].detail}
          </p>
        </div>
      </div>

      <ol className="sr-only">
        {STAGES.map((s) => (
          <li key={s.id}>
            {s.label}: {s.detail}
          </li>
        ))}
      </ol>

      <div className={styles.rail} role="tablist" aria-label="Workflow stages">
        {STAGES.map((s, idx) => (
          <button
            key={s.id}
            type="button"
            role="tab"
            aria-selected={activeStage === idx}
            className={`${styles.railBtn} ${activeStage === idx ? styles.railBtnActive : ""}`}
            onClick={() => {
              setActiveStage(idx);
              setPaused(true);
            }}
          >
            {idx + 1}. {s.label}
          </button>
        ))}
      </div>
    </div>
  );
}
