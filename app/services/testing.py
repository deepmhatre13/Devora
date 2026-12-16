from __future__ import annotations

import ast
import hashlib
import xml.etree.ElementTree as ET
from typing import List

from pydantic import BaseModel, Field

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
    - For Python-entrypoint projects, require at least one test file, test_* function, and assertion.
    - For non-Python (e.g. HTML/JS/Three.js) projects, tests are optional.
    """
    if not artifact.entrypoint.endswith(".py") and not artifact.tests:
        return []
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


class TestCaseResult(BaseModel):
    name: str
    status: str  # "passed", "failed", "error", "skipped"
    message: str = ""


class TestReport(BaseModel):
    total: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    cases: List[TestCaseResult] = Field(default_factory=list)


def parse_junit_xml(xml_text: str) -> TestReport:
    """Parse pytest JUnit XML output into a structured TestReport."""
    if not xml_text or not xml_text.strip():
        return TestReport()
    root = ET.fromstring(xml_text)
    cases: List[TestCaseResult] = []
    passed = failed = errors = 0

    for tc in root.iter("testcase"):
        name = tc.attrib.get("name", "unknown")
        failure = tc.find("failure")
        error = tc.find("error")
        skipped = tc.find("skipped")
        if failure is not None:
            failed += 1
            cases.append(TestCaseResult(name=name, status="failed", message=(failure.attrib.get("message") or failure.text or "")[:500]))
        elif error is not None:
            errors += 1
            cases.append(TestCaseResult(name=name, status="error", message=(error.attrib.get("message") or error.text or "")[:500]))
        elif skipped is not None:
            cases.append(TestCaseResult(name=name, status="skipped"))
        else:
            passed += 1
            cases.append(TestCaseResult(name=name, status="passed"))

    return TestReport(
        total=len(cases),
        passed=passed,
        failed=failed,
        errors=errors,
        cases=cases,
    )
