from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

CPP_PROFILE = RuntimeProfile(
    runtime_id="cpp",
    display_name="C++ (G++ 13)",
    languages=["cpp", "c++"],
    frameworks=[],
    runtime_version="g++ 13.2.0 (C++17/C++20)",
    extensions=[".cpp", ".cc", ".cxx", ".hpp", ".hh", ".h"],
    sandbox_image="devora-sandbox-cpp:1",
    build_command=["g++", "-Wall", "-Wextra", "-std=c++17", "-o", "/tmp/app_bin"],
    exec_command=["/tmp/app_bin"],
    test_command=["ctest", "--output-on-failure"],
    static_analysis_command=["cppcheck", "--enable=warning,style", "--error-exitcode=1", "."],
    dependency_files=["CMakeLists.txt", "Makefile"],
    entrypoint_candidates=["main.cpp", "src/main.cpp", "app.cpp"],
    timeout_seconds=20,
    mem_limit="512m",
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
        "Prefer RAII, std::unique_ptr/std::shared_ptr, and standard containers over raw pointers.",
        "Use const-correctness and exception safety.",
        "Compile cleanly with -Wall -Wextra -std=c++17.",
    ],
)
