from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import subprocess
import tempfile
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def wilson_ci(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Compute 95% Wilson score confidence interval (lower, upper) for a proportion."""
    if n <= 0:
        return (0.0, 0.0)
    p = successes / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (max(0.0, round(center - margin, 4)), min(1.0, round(center + margin, 4)))


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * pct
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(sorted_vals[lo], 3)
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo), 3)


def compute_summary(records: List[Dict[str, Any]], metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Compute benchmark summary metrics from results.jsonl records.
    Formulas:
    - infra_errors: records with infra_error=True (excluded from success-rate denominator).
    - valid_runs = total_runs - infra_errors.
    - success_rate = succeeded / valid_runs.
    - first_attempt_success_rate = succeeded_first_attempt / valid_runs.
    - recovered_by_repair_rate = (succeeded with attempts > 1) / (runs where attempt 1 failed).
    """
    total_runs = len(records)
    infra_errors = sum(1 for r in records if r.get("infra_error"))
    valid = [r for r in records if not r.get("infra_error")]
    n_valid = len(valid)

    succeeded = [r for r in valid if r.get("succeeded")]
    first_ok = [r for r in valid if r.get("succeeded_first_attempt")]
    failed_first = [r for r in valid if not r.get("succeeded_first_attempt")]
    recovered = [r for r in succeeded if (r.get("attempts") or 0) > 1]

    by_tier: Dict[str, Any] = {}
    for tier in ("easy", "medium", "hard"):
        t_recs = [r for r in valid if r.get("tier") == tier]
        t_ok = sum(1 for r in t_recs if r.get("succeeded"))
        by_tier[tier] = {
            "n": len(t_recs),
            "succeeded": t_ok,
            "rate": round(t_ok / len(t_recs), 4) if t_recs else 0.0,
            "wilson_95_ci": wilson_ci(t_ok, len(t_recs)),
        }

    durations = sorted(float(r.get("wall_clock_s", 0.0)) for r in succeeded)
    tokens = [int(r.get("tokens_in", 0)) + int(r.get("tokens_out", 0)) for r in valid]

    return {
        "metadata": metadata or {},
        "total_runs": total_runs,
        "infra_errors_excluded": infra_errors,
        "valid_runs": n_valid,
        "overall_success": {
            "n": n_valid,
            "succeeded": len(succeeded),
            "rate": round(len(succeeded) / n_valid, 4) if n_valid else 0.0,
            "wilson_95_ci": wilson_ci(len(succeeded), n_valid),
        },
        "first_attempt_success": {
            "n": n_valid,
            "succeeded": len(first_ok),
            "rate": round(len(first_ok) / n_valid, 4) if n_valid else 0.0,
            "wilson_95_ci": wilson_ci(len(first_ok), n_valid),
        },
        "recovered_by_repair": {
            "n": len(failed_first),
            "recovered": len(recovered),
            "rate": round(len(recovered) / len(failed_first), 4) if failed_first else 0.0,
            "wilson_95_ci": wilson_ci(len(recovered), len(failed_first)),
        },
        "by_tier": by_tier,
        "terminal_reasons": dict(Counter(r.get("terminal_reason") or "unknown" for r in valid)),
        "exit_classes": dict(Counter(r.get("final_exit_class") or "none" for r in valid)),
        "median_wall_clock_s": _percentile(durations, 0.5),
        "p95_wall_clock_s": _percentile(durations, 0.95),
        "mean_tokens_per_run": round(sum(tokens) / n_valid, 1) if n_valid else 0.0,
    }


def load_completed_ids(results_path: Path) -> set[str]:
    if not results_path.exists():
        return set()
    done: set[str] = set()
    for line in results_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            done.add(str(json.loads(line)["id"]))
        except Exception:
            pass
    return done


def _git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Run Devora CLI benchmark")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--tier", choices=["easy", "medium", "hard"], default=None)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--out", type=Path, default=Path("benchmarks/out"))
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--sleep", type=float, default=1.0)
    args = parser.parse_args(argv)

    prompts_path = Path("benchmarks/prompts.json")
    prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
    prompts_sha = hashlib.sha256(prompts_path.read_bytes()).hexdigest()

    if args.tier:
        prompts = [p for p in prompts if p["tier"] == args.tier]
    if args.limit:
        prompts = prompts[: args.limit]

    args.out.mkdir(parents=True, exist_ok=True)
    results_path = args.out / "results.jsonl"
    completed = load_completed_ids(results_path) if args.resume else set()

    from app.agents.generate_graph import DevoraPipeline, MAX_GENERATION_ATTEMPTS
    from app.agents.state import GenerateState
    from app.core.config import Settings
    from app.core.models import create_model_gateway
    from app.db.database import Database
    from app.services.approval import ApprovalService
    from app.services.artifacts import ArtifactService
    from app.services.sandbox import DockerSandboxExecutor, SandboxLimits

    cfg = Settings.from_env()
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        db = Database(tmp / "bench.db")
        db.init_schema()
        artifacts = ArtifactService(db, artifacts_root=tmp / "artifacts")
        approvals = ApprovalService(db)
        sandbox = DockerSandboxExecutor(image=cfg.sandbox_image)
        gateway = create_model_gateway(cfg)
        pipeline = DevoraPipeline(gateway, sandbox, artifacts, approvals)

        for p in prompts:
            for rep in range(args.repeats):
                run_key = f"{p['id']}#{rep}" if args.repeats > 1 else p["id"]
                if run_key in completed:
                    continue
                t0 = time.monotonic()
                rec: Dict[str, Any] = {"id": run_key, "tier": p["tier"], "infra_error": False}
                try:
                    final = pipeline.run(GenerateState(run_id=str(uuid.uuid4()), request=p["prompt"]))
                    rec.update(
                        {
                            "terminal_reason": final.terminal_reason,
                            "attempts": final.attempts,
                            "format_repairs": final.format_repairs,
                            "succeeded": final.terminal_reason == "READY_FOR_APPROVAL",
                            "succeeded_first_attempt": final.terminal_reason == "READY_FOR_APPROVAL" and final.attempts == 1,
                            "final_exit_class": final.last_exit_class.value if final.last_exit_class else None,
                            "wall_clock_s": round(time.monotonic() - t0, 3),
                            "model_id": final.model_used,
                            "manifest_sha256": final.artifact_manifest_sha256,
                        }
                    )
                except Exception as exc:
                    rec.update({"infra_error": True, "error": str(exc), "wall_clock_s": round(time.monotonic() - t0, 3)})

                with open(results_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
                if args.sleep > 0:
                    time.sleep(args.sleep)

    all_records = [json.loads(line) for line in results_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    metadata = {
        "git_commit": _git_commit(),
        "model_name": cfg.model_name,
        "date": datetime.now(timezone.utc).isoformat(),
        "python_version": platform.python_version(),
        "max_generation_attempts": MAX_GENERATION_ATTEMPTS,
        "sandbox_limits": SandboxLimits().model_dump(),
        "prompts_sha256": prompts_sha,
    }
    summary = compute_summary(all_records, metadata=metadata)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
