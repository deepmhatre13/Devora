import React from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { Button } from "../components/ui/Button.jsx";
import { DevoraLogo, GitHubMark } from "../components/ui/Logo.jsx";
import { WorkflowAnimation } from "../components/landing/WorkflowAnimation.jsx";
import styles from "./LandingPage.module.css";

const CAPABILITIES = [
  ["Requirement-to-project generation", "Produces multi-file Python projects with pytest tests and a README."],
  ["Static validation & test-structure checks", "Parses Python AST, reconciles imports against allowed dependencies, and verifies test structure."],
  ["Sandboxed execution", "Runs the entrypoint in an isolated Docker container with network disabled, non-root user, and resource caps."],
  ["Bounded self-correction", "Feeds execution errors back for bounded repair attempts and stops on repeated identical errors."],
  ["SHA-256 sealed artifacts", "Seals every generated file set with per-file and manifest SHA-256 checksums before review."],
  ["Hash-bound human approval", "Requires explicit human approval bound to the exact artifact hash, execution ID, and nonce."],
  ["Secret scanning", "Scans generated files before approval and again immediately before publishing."],
  ["Private GitHub publishing", "Creates private repositories in your connected GitHub account only after your explicit confirmation."],
];

export default function LandingPage() {
  const { status } = useAuth();
  const isAuthed = status === "authenticated";

  return (
    <div>
      <header className={styles.nav}>
        <div className={styles.navInner}>
          <Link to="/" style={{ textDecoration: "none" }}>
            <DevoraLogo size={34} wordmarkSize={22} />
          </Link>
          <nav className={styles.navLinks} aria-label="Primary">
            <a href="#how-it-works">How it works</a>
            <a href="#github">GitHub integration</a>
          </nav>
          <div className={styles.navActions}>
            {isAuthed ? (
              <Link to="/app">
                <Button variant="primary" size="sm">Open app</Button>
              </Link>
            ) : (
              <>
                <Link to="/login">
                  <Button variant="ghost" size="sm">Sign in</Button>
                </Link>
                <Link to="/register">
                  <Button variant="primary" size="sm">Get started</Button>
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      <main id="main-content">
        <section className={styles.hero}>
          <h1 className={styles.heroTitle}>From ideas to validated, publishable code.</h1>
          <p className={styles.heroSub}>
            Devora turns a natural-language requirement into a validated Python project executed in an isolated sandbox, then waits for you to review and approve it before anything is published to GitHub.
          </p>
          <div className={styles.heroCtas}>
            <Link to={isAuthed ? "/app/new" : "/register"}>
              <Button variant="primary">Start building</Button>
            </Link>
            <a href="#how-it-works">
              <Button variant="secondary">Explore the workflow</Button>
            </a>
          </div>
          <div className={styles.markers}>
            Sandboxed execution · SHA-256 sealed artifacts · Human approval · Private GitHub repositories
          </div>
        </section>

        <section style={{ padding: "0 20px 32px" }}>
          <WorkflowAnimation />
        </section>

        <section id="how-it-works" className={styles.section}>
          <h2 className={styles.sectionTitle}>How Devora works</h2>
          <p style={{ color: "var(--text-secondary)", margin: 0 }}>
            Devora automates generation, validation, and sandbox execution; you review, approve, and confirm publishing.
          </p>
          <div className={styles.twoLane}>
            <div className={styles.lane}>
              <h3 style={{ marginTop: 0, fontSize: "16px", color: "var(--text-forest)" }}>You</h3>
              <ol style={{ margin: 0, paddingLeft: "18px", display: "grid", gap: "8px" }}>
                <li><strong>Describe</strong> the Python project you want to build.</li>
                <li><strong>Review</strong> the sealed files, SHA-256 hash, and sandbox exit status.</li>
                <li><strong>Approve</strong> or reject the exact sealed artifact.</li>
                <li><strong>Confirm</strong> the destination GitHub account and repository name.</li>
              </ol>
            </div>
            <div className={styles.lane}>
              <h3 style={{ marginTop: 0, fontSize: "16px", color: "var(--text-forest)" }}>Devora</h3>
              <ol style={{ margin: 0, paddingLeft: "18px", display: "grid", gap: "8px" }}>
                <li><strong>Generate</strong> structured Python files, tests, and README.</li>
                <li><strong>Validate</strong> syntax, imports, test structure, and secrets.</li>
                <li><strong>Execute</strong> the entrypoint in a network-disabled Docker sandbox.</li>
                <li><strong>Publish</strong> the verified files to a private GitHub repository.</li>
              </ol>
            </div>
          </div>
        </section>

        <section id="github" className={styles.darkBand}>
          <div className={styles.darkInner}>
            <h2 style={{ margin: "0 0 12px", fontSize: "28px", display: "inline-flex", alignItems: "center", gap: "10px" }}>
              <GitHubMark size={24} /> Private GitHub publishing
            </h2>
            <p style={{ color: "#CBD5E1", maxWidth: "680px", margin: "0 0 20px" }}>
              Approved artifact (SHA-256) → choose connected GitHub account &amp; repository name → private repository → atomic commit of the approved files. The publisher re-verifies the artifact hash and rescans for secrets before writing; tokens are never shown to the browser.
            </p>
            <Link to={isAuthed ? "/app/github" : "/register"}>
              <Button variant="primary">Connect GitHub after sign in</Button>
            </Link>
          </div>
        </section>
      </main>

      <footer className={styles.footer}>
        <span>© {new Date().getFullYear()} Devora</span>
        <div style={{ display: "flex", gap: "16px" }}>
          <a href="#how-it-works">How it works</a>
          <Link to="/login">Sign in</Link>
          <Link to="/register">Get started</Link>
        </div>
      </footer>
    </div>
  );
}
