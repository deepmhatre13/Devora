from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

C_PROFILE = RuntimeProfile(
    runtime_id="c",
    display_name="C (GCC 13)",
    languages=["c"],
    frameworks=[],
    runtime_version="gcc 13.2.0 (C11/C17)",
    extensions=[".c", ".h"],
    sandbox_image="devora-sandbox-c:1",
    build_command=["gcc", "-Wall", "-Wextra", "-std=c11", "-o", "/tmp/app_bin"],
    exec_command=["/tmp/app_bin"],
    test_command=["ctest", "--output-on-failure"],
    static_analysis_command=["cppcheck", "--enable=warning,style", "--error-exitcode=1", "."],
    dependency_files=["Makefile", "CMakeLists.txt"],
    entrypoint_candidates=["main.c", "src/main.c", "app.c"],
    timeout_seconds=15,
    mem_limit="256m",
    capabilities=RuntimeCapabilities(
        code_generation=True,
        static_validation=True,
        build=True,
        execution=True,
        test=True,
        preview=False,
    ),
    validation_stages=["structure", "static_analysis", "compilation", "tests", "runtime"],
    quality_rules=[
        "Use explicit bounds checking and memory management (free every malloc).",
        "Check return codes for I/O and allocation calls.",
        "Compile cleanly with -Wall -Wextra.",
    ],
)
