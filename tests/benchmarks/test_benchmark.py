import json
from pathlib import Path

from benchmarks.run import compute_summary, load_completed_ids, wilson_ci


def test_wilson_ci_and_compute_summary():
    lo, hi = wilson_ci(8, 10)
    assert 0.4 < lo < 0.8 < hi <= 1.0

    records = [
        {"id": "e01", "tier": "easy", "infra_error": False, "succeeded": True, "succeeded_first_attempt": True, "attempts": 1, "wall_clock_s": 2.0, "tokens_in": 100, "tokens_out": 50, "terminal_reason": "READY_FOR_APPROVAL", "final_exit_class": "OK"},
        {"id": "e02", "tier": "easy", "infra_error": False, "succeeded": True, "succeeded_first_attempt": False, "attempts": 2, "wall_clock_s": 4.0, "tokens_in": 200, "tokens_out": 100, "terminal_reason": "READY_FOR_APPROVAL", "final_exit_class": "OK"},
        {"id": "m01", "tier": "medium", "infra_error": False, "succeeded": False, "succeeded_first_attempt": False, "attempts": 3, "wall_clock_s": 6.0, "tokens_in": 300, "tokens_out": 150, "terminal_reason": "FAILED_EXHAUSTED", "final_exit_class": "NONZERO_EXIT"},
        {"id": "h01", "tier": "hard", "infra_error": True, "wall_clock_s": 1.0},
    ]

    summary = compute_summary(records)
    assert summary["total_runs"] == 4
    assert summary["infra_errors_excluded"] == 1
    assert summary["valid_runs"] == 3
    assert summary["overall_success"]["succeeded"] == 2
    assert summary["first_attempt_success"]["succeeded"] == 1
    assert summary["recovered_by_repair"]["n"] == 2
    assert summary["recovered_by_repair"]["recovered"] == 1
    assert summary["median_wall_clock_s"] == 3.0


def test_load_completed_ids_for_resume(tmp_path: Path):
    p = tmp_path / "results.jsonl"
    p.write_text(json.dumps({"id": "e01"}) + "\n" + json.dumps({"id": "e02"}) + "\n", encoding="utf-8")
    assert load_completed_ids(p) == {"e01", "e02"}
