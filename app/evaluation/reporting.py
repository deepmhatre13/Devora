from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Dict, List

from app.evaluation.metrics import (
    compute_confusion_matrix,
    compute_performance_stats,
    compute_rate,
)
from app.evaluation.models import BenchmarkCaseResult, BenchmarkRunSummary, CaseOutcome


def write_benchmark_reports(summary: BenchmarkRunSummary, base_dir: Path | None = None) -> Path:
    """Persist reproducible JSON, Markdown, and CSV reports without overwriting prior runs."""
    root = base_dir or Path("benchmarks/reports")
    out_dir = root / summary.benchmark_run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. summary.json
    (out_dir / "summary.json").write_text(summary.model_dump_json(indent=2), encoding="utf-8")

    # 2. Per-runtime breakdown
    by_profile: Dict[str, List[BenchmarkCaseResult]] = {}
    for r in summary.results:
        by_profile.setdefault(r.profile_id, []).append(r)

    runtime_results = {}
    validation_metrics = {}
    performance_metrics = {}
    for pid, items in sorted(by_profile.items()):
        executed = [i for i in items if i.outcome not in (CaseOutcome.SKIPPED, CaseOutcome.BLOCKED_INFRA)]
        passed = [i for i in executed if i.outcome == CaseOutcome.PASSED]
        runtime_results[pid] = {
            "total": len(items),
            "executed": len(executed),
            "passed": len(passed),
            "pass_rate": compute_rate(len(passed), len(executed)).model_dump(),
        }
        validation_metrics[pid] = compute_confusion_matrix(items).model_dump()
        performance_metrics[pid] = compute_performance_stats([i.duration_ms for i in executed]).model_dump()

    (out_dir / "runtime_results.json").write_text(json.dumps(runtime_results, indent=2), encoding="utf-8")
    (out_dir / "validation_metrics.json").write_text(json.dumps(validation_metrics, indent=2), encoding="utf-8")
    (out_dir / "performance_metrics.json").write_text(json.dumps(performance_metrics, indent=2), encoding="utf-8")

    # 3. case_results.csv
    with (out_dir / "case_results.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["case_id", "profile_id", "difficulty", "outcome", "expect_valid", "actual_valid", "duration_ms", "failure_category"])
        for r in summary.results:
            writer.writerow([
                r.case_id,
                r.profile_id,
                r.difficulty.value,
                r.outcome.value,
                r.expected_valid,
                r.actual_valid,
                r.duration_ms,
                r.failure_category or "",
            ])

    # 4. summary.md
    lines = [
        f"# Devora Benchmark Report — `{summary.benchmark_run_id}`",
        "",
        f"- **Mode:** `{summary.mode}`",
        f"- **Total cases:** {summary.total_cases}",
        f"- **Executed:** {summary.executed_cases}",
        f"- **Passed:** {summary.passed_cases}",
        f"- **Failed:** {summary.failed_cases}",
        f"- **Skipped:** {summary.skipped_cases}",
        f"- **Blocked by infrastructure:** {summary.blocked_infra_cases}",
        "",
        "## Per-Runtime Results",
        "",
        "| Profile | Executed | Passed | Precision | Recall | F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for pid in sorted(by_profile):
        rr = runtime_results[pid]
        vm = validation_metrics[pid]
        lines.append(
            f"| `{pid}` | {rr['executed']} | {rr['passed']} | {vm['precision']} | {vm['recall']} | {vm['f1']} |"
        )
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_dir
