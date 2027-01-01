# Devora Benchmarks

Deterministic 90-case benchmark dataset (10 cases per official runtime profile) and reproducible reporting under `benchmarks/reports/{benchmark_run_id}/`.

## Commands

```powershell
python -m app.evaluation.runner --mode unit
python -m app.evaluation.runner --mode unit --profile python
python -m pytest tests/evaluation -v
```
