from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

HTML_CSS_PROFILE = RuntimeProfile(
    runtime_id="html_css",
    display_name="HTML5 & CSS3",
    languages=["html", "css"],
    frameworks=[],
    runtime_version="HTML5 / CSS3",
    extensions=[".html", ".htm", ".css"],
    sandbox_image="devora-sandbox-web:1",
    entrypoint_candidates=["index.html"],
    required_files=["index.html"],
    timeout_seconds=15,
    mem_limit="256m",
    capabilities=RuntimeCapabilities(
        code_generation=True,
        static_validation=True,
        build=False,
        execution=False,
        test=False,
        browser_validation=True,
        preview=True,
    ),
    validation_stages=["structure", "static_analysis", "asset_check", "browser_validation"],
    quality_rules=[
        "Use semantic HTML5 landmarks and accessible attributes (alt, aria-label, lang).",
        "Use responsive CSS (flexbox/grid, media queries) and avoid broken local asset links.",
    ],
)
