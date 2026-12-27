from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

REACT_PROFILE = RuntimeProfile(
    runtime_id="react",
    display_name="React (Vite)",
    languages=["javascript", "typescript"],
    frameworks=["react", "vite"],
    runtime_version="React 18 / Vite 5",
    extensions=[".jsx", ".tsx", ".js", ".ts", ".css", ".html"],
    sandbox_image="devora-sandbox-node:1",
    build_command=["npm", "run", "build"],
    test_command=["npm", "test"],
    static_analysis_command=["npx", "eslint", "."],
    dependency_files=["package.json", "vite.config.js", "vite.config.ts"],
    entrypoint_candidates=["src/main.jsx", "src/main.tsx", "src/App.jsx", "src/App.tsx", "index.html"],
    required_files=["package.json", "index.html"],
    timeout_seconds=30,
    mem_limit="512m",
    capabilities=RuntimeCapabilities(
        code_generation=True,
        static_validation=True,
        type_checking=True,
        build=True,
        execution=False,
        test=True,
        browser_validation=True,
        preview=True,
    ),
    validation_stages=["structure", "dependencies", "static_analysis", "build", "tests", "browser_validation"],
    quality_rules=[
        "Keep components modular with clear props and hooks rules.",
        "Ensure accessibility (semantic elements, labels) and responsive layout.",
    ],
)
