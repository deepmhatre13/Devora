from __future__ import annotations

from typing import Dict, List

from app.execution.models import RuntimeDefinition


class UnsupportedLanguageError(ValueError):
    """Raised when a requested language/version is not in the runtime registry."""


SUPPORTED_RUNTIMES: Dict[str, RuntimeDefinition] = {
    "cpp17": RuntimeDefinition(
        language="cpp17",
        version="C++17 (GCC 12)",
        display_name="C++17",
        source_filename="main.cpp",
        binary_path="/workspace/main",
        compile_command=[
            "g++",
            "-std=c++17",
            "-O2",
            "-Wall",
            "-Wextra",
            "/workspace/main.cpp",
            "-o",
            "/workspace/main",
        ],
        run_command=["/workspace/main"],
        compile_timeout_seconds=15,
        run_timeout_seconds=5,
        default_memory_mb=256,
        image="devora-sandbox-cpp:1",
        supports_stdin=True,
    ),
    "cpp20": RuntimeDefinition(
        language="cpp20",
        version="C++20 (GCC 12)",
        display_name="C++20",
        source_filename="main.cpp",
        binary_path="/workspace/main",
        compile_command=[
            "g++",
            "-std=c++20",
            "-O2",
            "-Wall",
            "-Wextra",
            "/workspace/main.cpp",
            "-o",
            "/workspace/main",
        ],
        run_command=["/workspace/main"],
        compile_timeout_seconds=15,
        run_timeout_seconds=5,
        default_memory_mb=256,
        image="devora-sandbox-cpp:1",
        supports_stdin=True,
    ),
    "python312": RuntimeDefinition(
        language="python312",
        version="3.12",
        display_name="Python 3.12",
        source_filename="main.py",
        binary_path=None,
        compile_command=None,
        run_command=["python3", "/workspace/main.py"],
        compile_timeout_seconds=1,
        run_timeout_seconds=10,
        default_memory_mb=256,
        image="python:3.12-slim",
        supports_stdin=True,
    ),
    "javascript": RuntimeDefinition(
        language="javascript",
        version="Node.js 20",
        display_name="JavaScript (Node.js)",
        source_filename="main.js",
        binary_path=None,
        compile_command=None,
        run_command=["node", "/workspace/main.js"],
        compile_timeout_seconds=1,
        run_timeout_seconds=10,
        default_memory_mb=256,
        image="devora-sandbox-node:1",
        supports_stdin=True,
    ),
    "java": RuntimeDefinition(
        language="java",
        version="Java 17",
        display_name="Java 17",
        source_filename="Main.java",
        binary_path="/workspace/Main.class",
        compile_command=["javac", "-d", "/workspace", "/workspace/Main.java"],
        run_command=["java", "-cp", "/workspace", "Main"],
        compile_timeout_seconds=20,
        run_timeout_seconds=10,
        default_memory_mb=512,
        image="devora-sandbox-java:1",
        supports_stdin=True,
    ),
}


def get_runtime(language: str) -> RuntimeDefinition:
    """Return the RuntimeDefinition for a supported language or raise UnsupportedLanguageError."""
    key = (language or "").strip().lower()
    if key not in SUPPORTED_RUNTIMES:
        supported = ", ".join(sorted(SUPPORTED_RUNTIMES.keys()))
        raise UnsupportedLanguageError(f"Unsupported language {language!r}. Supported: {supported}")
    return SUPPORTED_RUNTIMES[key]


def list_runtimes() -> List[RuntimeDefinition]:
    """Return all supported runtime definitions."""
    return list(SUPPORTED_RUNTIMES.values())
