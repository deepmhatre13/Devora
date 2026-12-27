from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

PYTHON_PROFILE = RuntimeProfile(
    runtime_id="python",
    display_name="Python 3.12",
    languages=["python"],
    frameworks=[],
    runtime_version="Python 3.12",
    extensions=[".py"],
    sandbox_image="devora-sandbox:1",
    test_command=["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short"],
    exec_command=["python", "{entrypoint}"],
    static_analysis_command=["ruff", "check", "."],
    dependency_files=["requirements.txt", "pyproject.toml"],
    entrypoint_candidates=["main.py", "app.py", "src/main.py"],
    timeout_seconds=15,
    mem_limit="256m",
    capabilities=RuntimeCapabilities(
        code_generation=True,
        static_validation=True,
        type_checking=True,
        build=False,
        execution=True,
        test=True,
        preview=False,
    ),
    validation_stages=["structure", "dependencies", "static_analysis", "tests", "runtime"],
    quality_rules=[
        "Use modular packages, type hints, and explicit exception handling.",
        "Do not use input() or start blocking servers in main.py.",
        "Include pytest tests with meaningful assertions.",
    ],
)
