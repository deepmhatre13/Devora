from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

JAVASCRIPT_PROFILE = RuntimeProfile(
    runtime_id="javascript",
    display_name="JavaScript (Node.js 20)",
    languages=["javascript", "js"],
    frameworks=[],
    runtime_version="Node.js 20 LTS",
    extensions=[".js", ".mjs", ".cjs"],
    sandbox_image="devora-sandbox-node:1",
    exec_command=["node", "{entrypoint}"],
    test_command=["npm", "test"],
    static_analysis_command=["npx", "eslint", "."],
    dependency_files=["package.json"],
    entrypoint_candidates=["index.js", "src/index.js", "main.js"],
    timeout_seconds=15,
    mem_limit="256m",
    capabilities=RuntimeCapabilities(
        code_generation=True,
        static_validation=True,
        build=False,
        execution=True,
        test=True,
        preview=False,
    ),
    validation_stages=["structure", "dependencies", "static_analysis", "tests", "runtime"],
    quality_rules=[
        "Handle async/await errors with try/catch.",
        "Validate inputs and avoid blocking the event loop.",
    ],
)
