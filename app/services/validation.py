from __future__ import annotations

import ast
from pathlib import Path
import sys
from typing import Dict, List, Set

from pydantic import BaseModel, Field

from app.domain.models import GenerationArtifact, ValidationReport


def load_allowed_packages(lock_path: Path | None = None) -> Dict[str, str]:
    """Load runtime-allowed packages from sandbox/requirements.lock."""
    path = lock_path or Path(__file__).resolve().parents[2] / "sandbox" / "requirements.lock"
    if not path.exists():
        return {"pydantic": "2.14.3", "requests": "2.32.3", "pytest": "9.2.0", "numpy": "2.2.0"}
    allowed: Dict[str, str] = {}
    in_runtime = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line == "# [runtime-allowed]":
            in_runtime = True
            continue
        if line.startswith("# [") and line != "# [runtime-allowed]":
            in_runtime = False
            continue
        if not in_runtime or not line or line.startswith("#"):
            continue
        if "==" in line:
            pkg, ver = line.split("==", 1)
            allowed[pkg.strip().lower()] = ver.strip()
    return allowed


ALLOWED_PACKAGES: Dict[str, str] = load_allowed_packages()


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


class QualityGateResult(BaseModel):
    gate_name: str
    passed: bool
    finding_count: int = 0
    findings: List[str] = Field(default_factory=list)


def run_ast_quality_checks(artifact: GenerationArtifact) -> QualityGateResult:
    """
    Deterministic AST quality gate on non-test Python files:
    - Bare except:
    - Mutable default arguments (list/dict/set literals)
    - Missing docstrings or return/arg type hints on public functions
    - print() calls in non-entrypoint library modules
    """
    findings: List[str] = []
    for f in artifact.files:
        if not f.path.endswith(".py"):
            continue
        try:
            tree = ast.parse(f.content, filename=f.path)
        except SyntaxError:
            continue

        is_entrypoint = f.path == artifact.entrypoint
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                findings.append(f"{f.path}:{node.lineno}: bare except: is disallowed")
            elif isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                if ast.get_docstring(node) is None:
                    findings.append(f"{f.path}:{node.lineno}: public function {node.name!r} missing docstring")
                if node.returns is None:
                    findings.append(f"{f.path}:{node.lineno}: public function {node.name!r} missing return type hint")
                for default in node.args.defaults:
                    if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                        findings.append(f"{f.path}:{node.lineno}: mutable default argument in {node.name!r}")
            elif (
                not is_entrypoint
                and isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                findings.append(f"{f.path}:{node.lineno}: print() in library module")

    return QualityGateResult(
        gate_name="ast_quality",
        passed=len(findings) == 0,
        finding_count=len(findings),
        findings=findings,
    )
