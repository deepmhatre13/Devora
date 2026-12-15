from __future__ import annotations

import ast
import sys
from typing import Dict, List, Set

from app.domain.models import GenerationArtifact, ValidationReport

ALLOWED_PACKAGES: Dict[str, str] = {
    "pydantic": "2.14.3",
    "requests": "2.32.3",
    "pytest": "9.2.0",
    "numpy": "2.2.0",
}


def _extract_top_level_imports(tree: ast.AST) -> Set[str]:
    """Extract top-level module names imported in an AST."""
    imports: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imports.add(node.module.split(".")[0])
    return imports


def _local_module_names(artifact: GenerationArtifact) -> Set[str]:
    names: Set[str] = set()
    for f in artifact.files:
        if f.path.endswith(".py"):
            names.add(f.path.split("/")[0].removesuffix(".py"))
    return names


def validate_artifact_static(
    artifact: GenerationArtifact,
    allowed_packages: Dict[str, str] | None = None,
) -> ValidationReport:
    """
    Perform deterministic static validation:
    1. Parse every Python file with ast.
    2. Reconcile declared dependencies against the allowlist.
    3. Reconcile imports against stdlib, local modules, and declared dependencies.
    """
    allowlist = allowed_packages if allowed_packages is not None else ALLOWED_PACKAGES
    issues: List[str] = []
    syntax_ok = True
    imports_ok = True

    declared_deps = {d.split("==")[0].strip().lower() for d in artifact.dependencies if d.strip()}
    for dep in sorted(declared_deps):
        if dep not in allowlist:
            imports_ok = False
            issues.append(f"Disallowed dependency declared: {dep!r}")

    local_mods = _local_module_names(artifact)
    stdlib_mods = sys.stdlib_module_names

    for f in [*artifact.files, *artifact.tests]:
        if not f.path.endswith(".py"):
            continue
        try:
            tree = ast.parse(f.content, filename=f.path)
        except SyntaxError as exc:
            syntax_ok = False
            issues.append(f"Syntax error in {f.path}:{exc.lineno}: {exc.msg}")
            continue

        imported = _extract_top_level_imports(tree)
        for mod in sorted(imported):
            if mod in stdlib_mods or mod in local_mods or mod == "pytest":
                continue
            if mod.lower() not in declared_deps:
                imports_ok = False
                issues.append(f"Undeclared third-party import {mod!r} in {f.path}")
            elif mod.lower() not in allowlist:
                imports_ok = False
                issues.append(f"Disallowed third-party import {mod!r} in {f.path}")

    return ValidationReport(
        passed=syntax_ok and imports_ok,
        syntax_ok=syntax_ok,
        imports_ok=imports_ok,
        issues=issues,
    )
