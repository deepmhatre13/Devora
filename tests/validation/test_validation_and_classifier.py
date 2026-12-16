import pytest

from app.domain.models import (
    ArtifactFile,
    ErrorClass,
    ExecutionResult,
    ExitClass,
    GenerationArtifact,
)
from app.services.testing import classify_execution_error, validate_tests_sanity
from app.services.validation import validate_artifact_static


def _make_artifact(
    code: str = "import json\nprint(json.dumps({'ok': True}))\n",
    test_code: str = "def test_ok():\n    assert 1 + 1 == 2\n",
    deps: list[str] | None = None,
) -> GenerationArtifact:
    return GenerationArtifact(
        files=[ArtifactFile(path="main.py", content=code)],
        entrypoint="main.py",
        dependencies=deps or [],
        tests=[ArtifactFile(path="test_main.py", content=test_code)] if test_code else [],
        readme="# Test\n",
        repo_name_slug="test-proj",
    )


def test_valid_stdlib_artifact_passes():
    art = _make_artifact()
    rep = validate_artifact_static(art)
    assert rep.passed is True
    assert validate_tests_sanity(art) == []


def test_syntax_error_rejected():
    art = _make_artifact(code="def broken(:\n    pass\n")
    rep = validate_artifact_static(art)
    assert rep.passed is False
    assert rep.syntax_ok is False


def test_undeclared_import_rejected():
    art = _make_artifact(code="import requests\n")
    rep = validate_artifact_static(art)
    assert rep.passed is False
    assert rep.imports_ok is False
    assert any("Undeclared third-party import" in i for i in rep.issues)


def test_disallowed_dependency_rejected():
    art = _make_artifact(code="import evilpkg\n", deps=["evilpkg"])
    rep = validate_artifact_static(art)
    assert rep.passed is False
    assert any("Disallowed dependency" in i for i in rep.issues)


def test_allowlisted_declared_dependency_passes():
    art = _make_artifact(code="import pydantic\n", deps=["pydantic"])
    rep = validate_artifact_static(art)
    assert rep.passed is True


def test_vacuous_and_missing_tests_flagged():
    no_tests = _make_artifact(test_code="")
    assert "No test files provided" in validate_tests_sanity(no_tests)

    vacuous = _make_artifact(test_code="def test_empty():\n    x = 1\n")
    assert any("Vacuous tests" in i for i in validate_tests_sanity(vacuous))


@pytest.mark.parametrize(
    "exit_class,stderr,expected",
    [
        (ExitClass.TIMEOUT, "", ErrorClass.TIMEOUT),
        (ExitClass.OOM_KILLED, "", ErrorClass.OOM),
        (ExitClass.NONZERO_EXIT, "ModuleNotFoundError: No module named 'foo'", ErrorClass.MISSING_DEP),
        (ExitClass.NONZERO_EXIT, "FAILED test_main.py::test_a - AssertionError", ErrorClass.TEST_FAIL),
        (ExitClass.NONZERO_EXIT, "SyntaxError: invalid syntax", ErrorClass.SYNTAX),
        (ExitClass.NONZERO_EXIT, "ZeroDivisionError: division by zero", ErrorClass.CRASH),
    ],
)
def test_deterministic_error_classifier(exit_class, stderr, expected):
    res = ExecutionResult(exit_code=1, exit_class=exit_class, duration_ms=10, stderr=stderr)
    report = classify_execution_error(res)
    assert report.error_class == expected
    assert len(report.signature) == 16


def test_allowed_packages_matches_sandbox_lock():
    from app.services.validation import ALLOWED_PACKAGES, load_allowed_packages

    assert ALLOWED_PACKAGES == load_allowed_packages()
    assert "pydantic" in ALLOWED_PACKAGES
    assert "numpy" in ALLOWED_PACKAGES
