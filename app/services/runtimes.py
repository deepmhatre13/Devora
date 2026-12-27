from __future__ import annotations

from typing import Dict

from app.runtime.classifier import classify_project
from app.runtime.models import RuntimeCapabilities, RuntimeProfile
from app.runtime.registry import RUNTIME_REGISTRY as _REGISTRY

RUNTIME_REGISTRY: Dict[str, RuntimeProfile] = _REGISTRY.as_dict()


def detect_runtime_profile(entrypoint: str, files: Dict[str, str] | None = None, request_text: str = "") -> RuntimeProfile:
    """Resolve the RuntimeProfile for a given entrypoint filename and optional project context."""
    file_map = dict(files or {})
    if entrypoint and entrypoint not in file_map:
        file_map[entrypoint] = ""
    classification = classify_project(request_text=request_text, files=file_map)
    if classification.profile_id == "unsupported":
        return _REGISTRY.get("python")
    return _REGISTRY.get(classification.profile_id)
