from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Optional


@dataclass
class FakeModelOutput:
    content: str
    tokens_in: int = 100
    tokens_out: int = 50
    finish_reason: Optional[str] = "stop"


class ScriptedFakeModel:
    """Deterministic fake model for unit and integration tests."""

    def __init__(self, responses: List[Any]):
        self._responses = list(responses)
        self.calls: List[str] = []

    def __call__(self, prompt: str) -> Any:
        self.calls.append(prompt)
        if not self._responses:
            raise RuntimeError("ScriptedFakeModel exhausted")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
