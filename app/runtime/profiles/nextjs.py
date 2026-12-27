from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

NEXTJS_PROFILE = RuntimeProfile(
    runtime_id="nextjs",
    display_name="Next.js (App Router)",
    languages=["typescript", "javascript"],
    frameworks=["nextjs", "react"],
    runtime_version="Next.js 14/15",
    extensions=[".tsx", ".ts", ".jsx", ".js", ".css"],
    sandbox_image="devora-sandbox-node:1",
    type_check_command=["npx", "tsc", "--noEmit"],
    build_command=["npm", "run", "build"],
    test_command=["npm", "test"],
    static_analysis_command=["npm", "run", "lint"],
    dependency_files=["package.json", "next.config.js", "next.config.mjs", "next.config.ts"],
    entrypoint_candidates=["app/page.tsx", "src/app/page.tsx", "pages/index.tsx", "app/page.js"],
    required_files=["package.json"],
    timeout_seconds=45,
    mem_limit="1024m",
    capabilities=RuntimeCapabilities(
        code_generation=True,
        static_validation=True,
        type_checking=True,
        build=True,
        execution=True,
        test=True,
        browser_validation=True,
        preview=True,
    ),
    validation_stages=["structure", "dependencies", "type_checking", "static_analysis", "build", "tests", "browser_validation"],
    quality_rules=[
        "Separate Server Components and Client Components ('use client') cleanly.",
        "Include proper metadata, error boundaries, and typed route handlers.",
    ],
)
