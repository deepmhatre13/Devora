from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

TYPESCRIPT_PROFILE = RuntimeProfile(
    runtime_id="typescript",
    display_name="TypeScript 5 (Node.js 20)",
    languages=["typescript", "ts"],
    frameworks=[],
    runtime_version="TypeScript 5.x / Node.js 20 LTS",
    extensions=[".ts", ".mts", ".cts"],
    sandbox_image="devora-sandbox-node:1",
    type_check_command=["npx", "tsc", "--noEmit"],
    build_command=["npx", "tsc"],
    exec_command=["node", "dist/index.js"],
    test_command=["npm", "test"],
    dependency_files=["package.json", "tsconfig.json"],
    entrypoint_candidates=["src/index.ts", "index.ts", "main.ts"],
    required_files=["tsconfig.json"],
    timeout_seconds=20,
    mem_limit="512m",
    capabilities=RuntimeCapabilities(
        code_generation=True,
        static_validation=True,
        type_checking=True,
        build=True,
        execution=True,
        test=True,
        preview=False,
    ),
    validation_stages=["structure", "dependencies", "type_checking", "compilation", "tests", "runtime"],
    quality_rules=[
        "Enable strict mode in tsconfig.json and avoid implicit any.",
        "Export typed interfaces and validate runtime inputs.",
    ],
)
