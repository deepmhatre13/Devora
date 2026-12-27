from __future__ import annotations

import argparse
import time
import uuid
from typing import List, Optional

from app.domain.models import ArtifactFile, GenerationArtifact
from app.evaluation.datasets import BENCHMARK_DATASET
from app.evaluation.models import BenchmarkCase, BenchmarkCaseResult, BenchmarkRunSummary, CaseOutcome
from app.evaluation.reporting import write_benchmark_reports
from app.runtime.registry import RUNTIME_REGISTRY
from app.runtime.validator import run_validation_pipeline


def run_unit_evaluation(
    cases: Optional[List[BenchmarkCase]] = None,
    profile_filter: Optional[str] = None,
    case_filter: Optional[str] = None,
) -> BenchmarkRunSummary:
    """Execute deterministic validation-accuracy evaluation without Docker."""
    selected = cases or BENCHMARK_DATASET
    if profile_filter:
        selected = [c for c in selected if c.profile_id == profile_filter]
    if case_filter:
        selected = [c for c in selected if c.case_id == case_filter]

    run_id = f"bench-{uuid.uuid4().hex[:12]}"
    results: List[BenchmarkCaseResult] = []
    for case in selected:
        t0 = time.monotonic()
        profile = RUNTIME_REGISTRY.get(case.profile_id)
        artifact = GenerationArtifact(
            files=[ArtifactFile(path=p, content=c) for p, c in case.files.items()],
            entrypoint=case.entrypoint or "main",
            readme=f"# {case.title}",
            repo_name_slug=case.case_id,
        )
        val_res = run_validation_pipeline(profile, artifact, sandbox=None)
        duration_ms = int((time.monotonic() - t0) * 1000)
        actual_valid = val_res.passed
        outcome = CaseOutcome.PASSED if (actual_valid == case.expect_valid) else CaseOutcome.FAILED
        results.append(
            BenchmarkCaseResult(
                case_id=case.case_id,
                profile_id=case.profile_id,
                difficulty=case.difficulty,
                outcome=outcome,
                generated_ok=True,
                first_pass_build_ok=actual_valid,
                duration_ms=duration_ms,
                expected_valid=case.expect_valid,
                actual_valid=actual_valid,
                failure_category="; ".join(val_res.blocked_reasons) if val_res.blocked_reasons else None,
            )
        )

    return BenchmarkRunSummary(
        benchmark_run_id=run_id,
        mode="unit",
        total_cases=len(results),
        executed_cases=len(results),
        passed_cases=sum(1 for r in results if r.outcome == CaseOutcome.PASSED),
        failed_cases=sum(1 for r in results if r.outcome == CaseOutcome.FAILED),
        results=results,
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Devora Runtime Benchmark Runner")
    parser.add_argument("--mode", choices=["unit", "docker", "e2e"], default="unit")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--case", default=None)
    args = parser.parse_args(argv)

    if args.mode == "unit":
        summary = run_unit_evaluation(profile_filter=args.profile, case_filter=args.case)
        out_dir = write_benchmark_reports(summary)
        print(f"Benchmark {summary.benchmark_run_id} ({summary.mode}): {summary.passed_cases}/{summary.executed_cases} passed -> {out_dir}")
        return 0 if summary.failed_cases == 0 else 1

    print(f"Mode '{args.mode}' requires external Docker/Gemini infrastructure.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
