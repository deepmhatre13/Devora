import json

import pytest

from app.agents.state import GenerateState
from app.domain.models import MAX_FILE_BYTES
from app.services.generation import ArtifactFormatError, parse_generation_artifact


def _valid_payload(**overrides):
    base = {
        "files": [{"path": "main.py", "content": "print('hello')\n"}],
        "entrypoint": "main.py",
        "dependencies": [],
        "tests": [{"path": "test_main.py", "content": "def test_ok():\n    assert True\n"}],
        "readme": "# Hello\nRun `python main.py`.\n",
        "repo_name_slug": "hello-world-cli",
    }
    base.update(overrides)
    return json.dumps(base)


def test_valid_multi_file_artifact_with_fences_and_preamble():
    raw = f"Sure! Here is the project:\n```json\n{_valid_payload()}\n```\nEnjoy!"
    artifact = parse_generation_artifact(raw)
    assert artifact.entrypoint == "main.py"
    assert artifact.repo_name_slug == "hello-world-cli"
    file_bytes = artifact.to_file_bytes()
    assert "README.md" in file_bytes
    assert "test_main.py" in file_bytes


@pytest.mark.parametrize(
    "raw,finish_reason",
    [
        ("", None),
        ("not json at all", None),
        ('{"files": [{"path": "main.py"', None),
        (_valid_payload(), "length"),
        (_valid_payload(files=[]), None),
        (_valid_payload(files=[{"path": "../../etc/passwd", "content": "x"}]), None),
        (_valid_payload(files=[{"path": "/etc/passwd", "content": "x"}]), None),
        (_valid_payload(files=[{"path": "C:\\evil.py", "content": "x"}]), None),
        (_valid_payload(files=[{"path": "main.py", "content": "a\x00b"}]), None),
        (_valid_payload(files=[{"path": "main.py", "content": "a" * (MAX_FILE_BYTES + 1)}]), None),
        (
            _valid_payload(
                files=[
                    {"path": "main.py", "content": "x"},
                    {"path": "MAIN.PY", "content": "y"},
                ]
            ),
            None,
        ),
        (_valid_payload(entrypoint="missing.py"), None),
    ],
)
def test_malformed_and_hostile_fixtures_rejected(raw, finish_reason):
    with pytest.raises(ArtifactFormatError):
        parse_generation_artifact(raw, finish_reason=finish_reason)


def test_generate_state_is_compact_and_versioned():
    state = GenerateState(run_id="run-1", request="build a calculator")
    assert state.schema_version == 1
    assert state.attempts == 0
    assert state.history == []
