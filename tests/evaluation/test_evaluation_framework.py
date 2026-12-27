from __future__ import annotations

import csv
import json
from pathlib import Path

from app.evaluation.datasets import BENCHMARK_DATASET
from app.evaluation.metrics import (
    compute_confusion_matrix,
    compute_performance_stats,
    compute_rate,
    wilson_interval,
)
from app.evaluation.models import BenchmarkCaseResult, CaseOutcome, Difficulty
from app.evaluation.reporting import write_benchmark_reports
from app.evaluation.runner import run_unit_evaluation


def test_dataset_has_90_cases_10_per_official_profile():
    assert len(BENCHMARK_DATASET) == 90
    ids = [c.case_id for c in BENCHMARK_DATASET]
    assert len(set(ids)) == 90

    counts = {}
    for c in BENCHMARK_DATASET:
        counts[c.profile_id] = counts.get(c.profile_id, 0) + 1
    expected_profiles = {"c", "cpp", "java", "python", "html_css", "javascript", "typescript", "react", "nextjs"}
    assert set(counts.keys()) == expected_profiles
    assert all(v == 10 for v in counts.values())


def test_zero_denominator_and_wilson_ci():
    r_zero = compute_rate(0, 0)
    assert r_zero.percentage is None
    assert r_zero.ci_low is None
    assert r_zero.ci_high is None

    lo, hi = wilson_interval(8, 10)
    assert lo is not None and hi is not None
    assert 40.0 < lo < 80.0 < hi < 100.0


def test_confusion_matrix_and_skipped_exclusion():
    results = [
        BenchmarkCaseResult(case_id="1", profile_id="python", difficulty=Difficulty.EASY, outcome=CaseOutcome.PASSED, expected_valid=False, actual_valid=False),  # TP
        BenchmarkCaseResult(case_id="2", profile_id="python", difficulty=Difficulty.EASY, outcome=CaseOutcome.PASSED, expected_valid=True, actual_valid=True),   # TN
        BenchmarkCaseResult(case_id="3", profile_id="python", difficulty=Difficulty.EASY, outcome=CaseOutcome.FAILED, expected_valid=True, actual_valid=False),  # FP
        BenchmarkCaseResult(case_id="4", profile_id="python", difficulty=Difficulty.EASY, outcome=CaseOutcome.SKIPPED, expected_valid=False, actual_valid=True), # excluded
    ]
    cm = compute_confusion_matrix(results)
    assert cm.tp == 1
    assert cm.tn == 1
    assert cm.fp == 1
    assert cm.fn == 0
    assert cm.precision == 0.5
    assert cm.recall == 1.0
    assert cm.specificity == 0.5


def test_performance_percentiles():
    stats = compute_performance_stats([10, 20, 30, 40, 50, 60, 70, 80, 90, 100])
    assert stats.sample_size == 10
    assert stats.min_ms == 10.0
    assert stats.max_ms == 100.0
    assert stats.median_ms == 55.0
    assert stats.p90_ms is not None and stats.p95_ms is not None


def test_unit_evaluation_and_reproducible_reports(tmp_path: Path):
    summary = run_unit_evaluation(profile_filter="python")
    assert summary.total_cases == 10
    assert summary.executed_cases == 10
    out_dir = write_benchmark_reports(summary, base_dir=tmp_path)
    assert (out_dir / "summary.json").exists()
    assert (out_dir / "summary.md").exists()
    assert (out_dir / "case_results.csv").exists()

    parsed = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert parsed["total_cases"] == 10
    with (out_dir / "case_results.csv").open("r", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 11  # header + 10 cases
