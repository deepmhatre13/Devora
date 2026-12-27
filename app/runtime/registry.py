from __future__ import annotations

import re
from typing import Dict, List, Optional

from app.runtime.models import RuntimeProfile
from app.runtime.profiles import ALL_PROFILES

UNSUPPORTED_TECH_PATTERNS: Dict[str, str] = {
    "rust": r"\b(rust|cargo)\b",
    "go": r"\b(golang|go\s+module|go\.mod)\b",
    "php": r"\b(php|laravel|symfony)\b",
    "ruby": r"\b(ruby|rails)\b",
    "swift": r"\b(swift|swiftui)\b",
    "kotlin": r"\b(kotlin)\b",
    "flutter": r"\b(flutter|dart)\b",
    "csharp": r"\b(c#|csharp|\.net|dotnet)\b",
}


class RuntimeRegistryError(ValueError):
    """Raised on duplicate or unknown runtime profile operations."""


class RuntimeRegistry:
    """Centralized registry of officially supported Devora runtime profiles."""

    def __init__(self) -> None:
        self._profiles: Dict[str, RuntimeProfile] = {}

    def register(self, profile: RuntimeProfile) -> None:
        if profile.runtime_id in self._profiles:
            raise RuntimeRegistryError(f"Duplicate runtime profile ID: {profile.runtime_id!r}")
        self._profiles[profile.runtime_id] = profile

    def get(self, profile_id: str) -> RuntimeProfile:
        if profile_id not in self._profiles:
            raise RuntimeRegistryError(f"Unknown runtime profile ID: {profile_id!r}")
        return self._profiles[profile_id]

    def list_profiles(self) -> List[RuntimeProfile]:
        return list(self._profiles.values())

    def as_dict(self) -> Dict[str, RuntimeProfile]:
        return dict(self._profiles)

    def detect_unsupported_technology(self, text: str) -> Optional[str]:
        """Return the name of an explicitly requested unsupported technology, or None."""
        lower = (text or "").lower()
        for tech, pattern in UNSUPPORTED_TECH_PATTERNS.items():
            if re.search(pattern, lower):
                return tech
        return None


def build_default_registry() -> RuntimeRegistry:
    reg = RuntimeRegistry()
    for profile in ALL_PROFILES:
        reg.register(profile)
    return reg


RUNTIME_REGISTRY = build_default_registry()
