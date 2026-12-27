from __future__ import annotations

import json
from typing import Dict, List, Optional

from app.runtime.models import RuntimeClassification
from app.runtime.registry import RUNTIME_REGISTRY


def classify_project(
    request_text: str = "",
    explicit_language: Optional[str] = None,
    explicit_framework: Optional[str] = None,
    files: Optional[Dict[str, str]] = None,
) -> RuntimeClassification:
    """
    Deterministically classify a project into one of the official runtime profiles
    using explicit selection, file manifests, build configs, and request text.
    """
    files = files or {}
    file_paths = {p.lower(): p for p in files.keys()}
    reasons: List[str] = []

    # 1. Explicit framework / language check
    fw = (explicit_framework or "").strip().lower()
    lang = (explicit_language or "").strip().lower()
    if fw in ("nextjs", "next.js", "next"):
        return RuntimeClassification(profile_id="nextjs", confidence=1.0, reasons=["Explicit framework: nextjs"])
    if fw in ("react", "vite"):
        return RuntimeClassification(profile_id="react", confidence=1.0, reasons=["Explicit framework: react"])
    if lang in ("c",):
        return RuntimeClassification(profile_id="c", confidence=1.0, reasons=["Explicit language: c"])
    if lang in ("cpp", "c++"):
        return RuntimeClassification(profile_id="cpp", confidence=1.0, reasons=["Explicit language: cpp"])
    if lang in ("java",):
        return RuntimeClassification(profile_id="java", confidence=1.0, reasons=["Explicit language: java"])
    if lang in ("python", "py"):
        return RuntimeClassification(profile_id="python", confidence=1.0, reasons=["Explicit language: python"])
    if lang in ("typescript", "ts"):
        return RuntimeClassification(profile_id="typescript", confidence=1.0, reasons=["Explicit language: typescript"])
    if lang in ("javascript", "js"):
        return RuntimeClassification(profile_id="javascript", confidence=1.0, reasons=["Explicit language: javascript"])
    if lang in ("html", "css", "html_css"):
        return RuntimeClassification(profile_id="html_css", confidence=1.0, reasons=["Explicit language: html_css"])

    # 2. Unsupported technology check in request text
    unsupported = RUNTIME_REGISTRY.detect_unsupported_technology(request_text)
    if unsupported:
        return RuntimeClassification(
            profile_id="unsupported",
            confidence=1.0,
            reasons=[f"Unsupported technology requested: {unsupported}"],
            unsupported_technology=unsupported,
        )

    # 3. Manifest & config-file-based classification
    if any(k in file_paths for k in ("next.config.js", "next.config.mjs", "next.config.ts")):
        return RuntimeClassification(profile_id="nextjs", confidence=0.98, reasons=["Detected next.config.*"])

    if "package.json" in file_paths:
        pkg_raw = files[file_paths["package.json"]]
        try:
            pkg = json.loads(pkg_raw)
        except Exception:
            pkg = {}
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        if "next" in deps:
            return RuntimeClassification(profile_id="nextjs", confidence=0.98, reasons=["Detected 'next' in package.json"])
        if "react" in deps or "react-dom" in deps or any(k in file_paths for k in ("vite.config.js", "vite.config.ts")):
            return RuntimeClassification(profile_id="react", confidence=0.95, reasons=["Detected React/Vite in package.json"])
        if "typescript" in deps or "tsconfig.json" in file_paths:
            return RuntimeClassification(profile_id="typescript", confidence=0.9, reasons=["Detected TypeScript in package.json/tsconfig.json"])
        return RuntimeClassification(profile_id="javascript", confidence=0.9, reasons=["Detected package.json without React/Next/TS"])

    if "tsconfig.json" in file_paths:
        return RuntimeClassification(profile_id="typescript", confidence=0.9, reasons=["Detected tsconfig.json"])

    if any(k in file_paths for k in ("pom.xml", "build.gradle", "build.gradle.kts")) or any(
        p.endswith(".java") for p in file_paths
    ):
        return RuntimeClassification(profile_id="java", confidence=0.95, reasons=["Detected Java build config or .java sources"])

    if any(p.endswith((".cpp", ".cc", ".cxx", ".hpp")) for p in file_paths):
        return RuntimeClassification(profile_id="cpp", confidence=0.95, reasons=["Detected C++ source/header files"])

    if "cmakelists.txt" in file_paths:
        cmake_content = files[file_paths["cmakelists.txt"]].lower()
        if "cxx" in cmake_content or "c++" in cmake_content:
            return RuntimeClassification(profile_id="cpp", confidence=0.9, reasons=["Detected CMakeLists.txt with C++"])
        return RuntimeClassification(profile_id="c", confidence=0.85, reasons=["Detected CMakeLists.txt"])

    if any(p.endswith(".c") for p in file_paths):
        return RuntimeClassification(profile_id="c", confidence=0.95, reasons=["Detected .c source files"])

    if any(k in file_paths for k in ("pyproject.toml", "requirements.txt")) or any(
        p.endswith(".py") for p in file_paths
    ):
        return RuntimeClassification(profile_id="python", confidence=0.95, reasons=["Detected Python config or .py files"])

    if any(p.endswith((".html", ".htm")) for p in file_paths):
        return RuntimeClassification(profile_id="html_css", confidence=0.9, reasons=["Detected HTML files"])

    if any(p.endswith((".tsx", ".jsx")) for p in file_paths):
        return RuntimeClassification(profile_id="react", confidence=0.85, reasons=["Detected JSX/TSX files"])

    if any(p.endswith((".ts", ".mts", ".cts")) for p in file_paths):
        return RuntimeClassification(profile_id="typescript", confidence=0.85, reasons=["Detected TypeScript files"])

    if any(p.endswith((".js", ".mjs", ".cjs")) for p in file_paths):
        return RuntimeClassification(profile_id="javascript", confidence=0.85, reasons=["Detected JavaScript files"])

    # 4. Request text heuristics
    lower = (request_text or "").lower()
    if "next.js" in lower or "nextjs" in lower:
        return RuntimeClassification(profile_id="nextjs", confidence=0.85, reasons=["Request mentions Next.js"])
    if "react" in lower:
        return RuntimeClassification(profile_id="react", confidence=0.85, reasons=["Request mentions React"])
    if "typescript" in lower:
        return RuntimeClassification(profile_id="typescript", confidence=0.85, reasons=["Request mentions TypeScript"])
    if "javascript" in lower or "node.js" in lower or "nodejs" in lower:
        return RuntimeClassification(profile_id="javascript", confidence=0.85, reasons=["Request mentions JavaScript/Node.js"])
    if "c++" in lower or "cpp" in lower:
        return RuntimeClassification(profile_id="cpp", confidence=0.85, reasons=["Request mentions C++"])
    if "java" in lower and "javascript" not in lower:
        return RuntimeClassification(profile_id="java", confidence=0.85, reasons=["Request mentions Java"])
    if "html" in lower or "css" in lower or "landing page" in lower or "website" in lower:
        return RuntimeClassification(profile_id="html_css", confidence=0.8, reasons=["Request mentions HTML/CSS/website"])
    if " c " in f" {lower} " or "c program" in lower:
        return RuntimeClassification(profile_id="c", confidence=0.8, reasons=["Request mentions C"])

    return RuntimeClassification(profile_id="python", confidence=0.7, reasons=["Defaulting to Python 3.12"])
