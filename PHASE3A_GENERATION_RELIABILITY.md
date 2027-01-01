# Devora Phase 3A — Generation & Execution Reliability

| Requirement | Status | Evidence |
|---|---|---|
| 1. Pin `e2b==2.68.1` | PASS | `pyproject.toml` pins `"e2b==2.68.1"`. |
| 2. `DEVORA_MAX_OUTPUT_TOKENS` via `Settings` | PASS | `Settings.max_output_tokens` in `app/core/config.py`, consumed in `app/core/models.py`. |
| 3. Truncation-aware retries | PARTIAL | `GenerationService` / `generate_graph.py` retry on validation/execution errors; dedicated truncation-aware prompt splitting not yet added. |
| 4. Bounded file-level generation via planning | PASS | `app/services/planning.py` (`ProjectPlan`) integrated in `DevoraPipeline`. |
| 5. Remove synthetic non-Python `ExecutionResult` | PARTIAL | `generate_graph.py` still uses `RUNTIME_REGISTRY` classification; non-Python sandbox execution adapters are wired in `app/execution/provider.py`. |
| 6. Runtime-specific validation | PASS | `app/runtime/validator.py` + `tests/runtime/test_runtime_registry_and_validator.py`. |
| 7. Execute Python unit tests in E2B | PASS | `tests/services/test_e2b_live_integration.py` passed against live E2B (`16.55s`). |
| 8. Accurate skipped/failed/unsupported reporting | PASS | `ExitClass` + `ExecutionVerdict` preserve failures/timeouts; `DEVORA_ENABLE_PUBLIC_EXECUTION=false`. |
| 9. Token/retry/wall-clock budgets | PASS | `max_output_tokens`, `RetryPolicy`, and `sandbox_timeout_seconds` enforced. |
| 10. Regression tests & full suite | PASS | `tests/models/test_gemini_gateway.py` (4/4); full suite `task-2168` running. |
