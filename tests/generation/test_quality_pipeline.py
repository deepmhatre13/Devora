import json

import pytest

from app.agents.prompts import PROMPT_VERSION
from app.domain.models import ArtifactFile, GenerationArtifact
from app.services.generation import ArtifactFormatError, parse_delimited_files
from app.services.planning import parse_project_plan, validate_plan_constraints
from app.services.testing import parse_junit_xml
from app.services.validation import run_ast_quality_checks


def test_project_plan_and_constraint_validation():
    raw = json.dumps(
        {
            "files": [{"path": "main.py", "responsibility": "CLI entrypoint"}],
            "public_api": ["def run() -> None"],
            "edge_cases": ["empty input"],
            "test_plan": [{"name": "test_run", "asserts": "exits 0"}],
            "dependencies": [],
            "complexity": "simple",
        }
    )
    plan = parse_project_plan(raw)
    assert validate_plan_constraints(plan) == []

    bad = json.dumps(
        {
            "files": [{"path": "../evil.py", "responsibility": "call input()"}],
            "public_api": [],
            "edge_cases": [],
            "test_plan": [],
            "dependencies": [],
        }
    )
    bad_plan = parse_project_plan(bad)
    issues = validate_plan_constraints(bad_plan)
    assert len(issues) >= 2


def test_parse_delimited_files_and_truncation():
    raw = "===FILE: main.py===\nprint('hi')\n===END===\n===FILE: util.py===\nx = 1\n===END==="
    files = parse_delimited_files(raw)
    assert files["main.py"] == "print('hi')"
    assert files["util.py"] == "x = 1"

    with pytest.raises(ArtifactFormatError, match="Truncated"):
        parse_delimited_files("===FILE: main.py===\nprint('hi')")


def test_parse_junit_xml():
    xml = """<testsuite tests="2" failures="1">
        <testcase name="test_ok" time="0.01"/>
        <testcase name="test_fail" time="0.02"><failure message="assert 1 == 2">AssertionError</failure></testcase>
    </testsuite>"""
    rep = parse_junit_xml(xml)
    assert rep.total == 2
    assert rep.passed == 1
    assert rep.failed == 1
    assert rep.cases[1].name == "test_fail"


def test_ast_quality_checks_catches_antipatterns():
    art = GenerationArtifact(
        files=[
            ArtifactFile(
                path="main.py",
                content='def run():\n    """Run."""\n    print("ok")\n',
            ),
            ArtifactFile(
                path="lib.py",
                content="def bad(items=[]):\n    try:\n        print(items)\n    except:\n        pass\n",
            ),
        ],
        entrypoint="main.py",
        tests=[ArtifactFile(path="test_main.py", content="def test_ok():\n    assert True\n")],
        readme="# App\n",
        repo_name_slug="demo-app",
    )
    res = run_ast_quality_checks(art)
    assert res.passed is False
    assert res.finding_count >= 5
    assert PROMPT_VERSION == "v2.0"
