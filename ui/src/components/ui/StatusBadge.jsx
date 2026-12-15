import React from "react";
import { AlertCircle, Check, Clock, Eye, Loader2, TimerOff, Upload, X } from "lucide-react";
import { PHASE_META, RUN_PHASES } from "../../lib/runPhase.js";
import { GitHubMark } from "./Logo.jsx";
import styles from "./StatusBadge.module.css";

const ICONS = {
  [RUN_PHASES.QUEUED]: Clock,
  [RUN_PHASES.RUNNING]: Loader2,
  [RUN_PHASES.FAILED]: AlertCircle,
  [RUN_PHASES.AWAITING_REVIEW]: Eye,
  [RUN_PHASES.APPROVAL_EXPIRED]: TimerOff,
  [RUN_PHASES.REJECTED]: X,
  [RUN_PHASES.APPROVED_UNCONFIGURED]: Check,
  [RUN_PHASES.QUEUED_PUBLISH]: Upload,
  [RUN_PHASES.PUBLISHING]: Loader2,
  [RUN_PHASES.PUBLISH_FAILED]: AlertCircle,
  [RUN_PHASES.PUBLISHED]: Check,
};

export function StatusBadge({ phase }) {
  const meta = PHASE_META[phase] || { label: phase || "Unknown", tone: "neutral" };
  const Icon = ICONS[phase] || Clock;
  const isSpinning = phase === RUN_PHASES.RUNNING || phase === RUN_PHASES.PUBLISHING;

  return (
    <span className={`${styles.badge} ${styles[meta.tone] || styles.neutral}`}>
      <Icon size={13} className={isSpinning ? styles.spin : undefined} aria-hidden="true" />
      <span>{meta.label}</span>
      {phase === RUN_PHASES.PUBLISHED && <GitHubMark size={12} />}
    </span>
  );
}
