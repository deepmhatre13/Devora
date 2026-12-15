from __future__ import annotations

import ast
import hashlib
from typing import List

from app.domain.models import (
    ErrorClass,
    ErrorReport,
    ExecutionResult,
    ExitClass,
    GenerationArtifact,
)


def validate_tests_sanity(artifact: GenerationArtifact) -> List[str]:
    """
    Deterministic sanity checks on generated pytest files:
    - At least one test file
    - At least one test_* function
    - At least one assert statement or pytest.raises call
    """
    if not artifact.tests:
        return ["No test files provided"]

    issues: List[str] = []
    total_test_funcs = 0
    total_assertions = 0

    for tf in artifact.tests:
        try:
            tree = ast.parse(tf.content, filename=tf.path)
        except SyntaxError as exc:
            issues.append(f"Syntax error in test {tf.path}:{exc.lineno}: {exc.msg}")
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                total_test_funcs += 1
            elif isinstance(node, ast.Assert):
                total_assertions += 1
            elif isinstance(node, ast.Attribute) and node.attr == "raises":
                total_assertions += 1

    if total_test_funcs == 0:
        issues.append("No test_* functions found in test files")
    if total_assertions == 0:
        issues.append("Vacuous tests: no assert statements or pytest.raises found")

    return issues


def classify_execution_error(result: ExecutionResult) -> ErrorReport:
    """Deterministically classify an ExecutionResult into a structured ErrorReport."""
    text = (result.stderr or result.error or result.stdout or "").strip()
    truncated = text[-2000:] if len(text) > 2000 else text

    if result.exit_class == ExitClass.TIMEOUT:
        err_cls = ErrorClass.TIMEOUT
    elif result.exit_class == ExitClass.OOM_KILLED:
        err_cls = ErrorClass.OOM
    elif "SyntaxError" in text or "IndentationError" in text:
        err_cls = ErrorClass.SYNTAX
    elif "ModuleNotFoundError" in text or "ImportError" in text:
        err_cls = ErrorClass.MISSING_DEP
    elif "FAILED" in text or "AssertionError" in text:
        err_cls = ErrorClass.TEST_FAIL
    elif "no tests ran" in text.lower() or "collected 0 items" in text.lower():
        err_cls = ErrorClass.NO_TESTS
    else:
        err_cls = ErrorClass.CRASH

    sig_input = f"{err_cls.value}:{truncated.splitlines()[-1] if truncated else result.exit_code}"
    signature = hashlib.sha256(sig_input.encode("utf-8")).hexdigest()[:16]

    return ErrorReport(
        error_class=err_cls,
        signature=signature,
        truncated_traceback=truncated,
    )
