from __future__ import annotations

import pytest

from app.domain.models import ArtifactFile, GenerationArtifact
from app.runtime.classifier import classify_project
from app.runtime.models import RuntimeProfile, ValidationStageStatus
from app.runtime.registry import RUNTIME_REGISTRY, RuntimeRegistry, RuntimeRegistryError
from app.runtime.validator import run_validation_pipeline


def test_all_official_profiles_registered():
    expected = {"c", "cpp", "java", "python", "html_css", "javascript", "typescript", "react", "nextjs"}
    actual = {p.runtime_id for p in RUNTIME_REGISTRY.list_profiles()}
    assert expected == actual


def test_registry_rejects_duplicate_and_unknown_profiles():
    reg = RuntimeRegistry()
    profile = RUNTIME_REGISTRY.get("python")
    reg.register(profile)
    with pytest.raises(RuntimeRegistryError, match="Duplicate"):
        reg.register(profile)
    with pytest.raises(RuntimeRegistryError, match="Unknown"):
        reg.get("rust")


def test_unsupported_technology_detected():
    res = classify_project(request_text="Build a CLI tool in Rust with cargo")
    assert res.profile_id == "unsupported"
    assert res.unsupported_technology == "rust"

    res_go = classify_project(request_text="Build a microservice in Golang")
    assert res_go.profile_id == "unsupported"
    assert res_go.unsupported_technology == "go"


def test_deterministic_project_classification():
    assert classify_project(files={"next.config.mjs": "export default {}"}).profile_id == "nextjs"
    assert classify_project(files={"package.json": '{"dependencies":{"react":"^18.0.0"}}'}).profile_id == "react"
    assert classify_project(files={"package.json": '{"devDependencies":{"typescript":"^5.0.0"}}'}).profile_id == "typescript"
    assert classify_project(files={"package.json": '{"name":"cli"}'}).profile_id == "javascript"
    assert classify_project(files={"pom.xml": "<project/>"}).profile_id == "java"
    assert classify_project(files={"main.cpp": "int main() { return 0; }"}).profile_id == "cpp"
    assert classify_project(files={"main.c": "int main(void) { return 0; }"}).profile_id == "c"
    assert classify_project(files={"pyproject.toml": "[project]"}).profile_id == "python"
    assert classify_project(files={"index.html": "<html><body>Hi</body></html>"}).profile_id == "html_css"


def test_html_css_validation_detects_broken_assets_and_marks_runtime_na():
    profile = RUNTIME_REGISTRY.get("html_css")
    artifact = GenerationArtifact(
        files=[
            ArtifactFile(path="index.html", content='<html><body><script src="missing.js"></script></body></html>'),
            ArtifactFile(path="style.css", content="body { color: red; "),
        ],
        entrypoint="index.html",
        readme="# Web",
        repo_name_slug="web-app",
    )
    result = run_validation_pipeline(profile, artifact)
    assert not result.passed
    sa = next(s for s in result.stages if s.stage_id == "static_analysis")
    assert sa.status == ValidationStageStatus.FAILED
    assert any("missing.js" in f for f in sa.findings)
    assert any("unbalanced CSS braces" in f for f in sa.findings)

    rt = next(s for s in result.stages if s.stage_id == "runtime")
    assert rt.status == ValidationStageStatus.NOT_APPLICABLE
