from __future__ import annotations

import math
import statistics
from typing import Iterable, List, Optional, Sequence

from app.evaluation.models import (
    BenchmarkCaseResult,
    CaseOutcome,
    ConfusionMatrixMetrics,
    PerformanceStats,
    RateMetric,
)


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[Optional[float], Optional[float]]:
    """Compute 95% Wilson score confidence interval. Returns (None, None) when total == 0."""
    if total <= 0:
        return None, None
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2)


def compute_rate(numerator: int, denominator: int) -> RateMetric:
    """Compute percentage and Wilson CI, handling zero denominators explicitly."""
    if denominator <= 0:
        return RateMetric(numerator=numerator, denominator=denominator, percentage=None, ci_low=None, ci_high=None)
    pct = round((numerator / denominator) * 100.0, 2)
    ci_low, ci_high = wilson_interval(numerator, denominator)
    return RateMetric(numerator=numerator, denominator=denominator, percentage=pct, ci_low=ci_low, ci_high=ci_high)


def compute_confusion_matrix(results: Sequence[BenchmarkCaseResult]) -> ConfusionMatrixMetrics:
    """
    Compute TP, FP, TN, FN, Precision, Recall, F1, Specificity.
    Here 'positive' = defective/invalid project (expect_valid == False),
    'detected' = validation blocked/failed (actual_valid == False).
    Zero denominators return None rather than fabricated 1.0/0.0.
    """
    tp = fp = tn = fn = 0
    for r in results:
        if r.outcome in (CaseOutcome.SKIPPED, CaseOutcome.BLOCKED_INFRA):
            continue
        is_defect = not r.expected_valid
        detected = not r.actual_valid
        if is_defect and detected:
            tp += 1
        elif not is_defect and detected:
            fp += 1
        elif not is_defect and not detected:
            tn += 1
        else:
            fn += 1

    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if (precision is not None and recall is not None and (precision + recall) > 0)
        else None
    )
    specificity = round(tn / (tn + fp), 4) if (tn + fp) > 0 else None
    return ConfusionMatrixMetrics(
        tp=tp, fp=fp, tn=tn, fn=fn, precision=precision, recall=recall, f1=f1, specificity=specificity
    )


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


def compute_performance_stats(durations_ms: Iterable[float]) -> PerformanceStats:
    vals = sorted(float(d) for d in durations_ms if d is not None)
    n = len(vals)
    if n == 0:
        return PerformanceStats(sample_size=0)
    return PerformanceStats(
        sample_size=n,
        min_ms=round(vals[0], 2),
        max_ms=round(vals[-1], 2),
        mean_ms=round(statistics.mean(vals), 2),
        median_ms=round(statistics.median(vals), 2),
        p90_ms=round(_percentile(vals, 90.0), 2),
        p95_ms=round(_percentile(vals, 95.0), 2),
        stddev_ms=round(statistics.stdev(vals), 2) if n > 1 else 0.0,
    )
