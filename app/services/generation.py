from __future__ import annotations

import json
import re
from typing import Optional

from pydantic import ValidationError

from app.domain.models import GenerationArtifact


class ArtifactFormatError(ValueError):
    """Raised when an LLM response cannot be parsed or validated as a GenerationArtifact."""


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def extract_json_payload(raw_text: str) -> str:
    """Extract JSON object from raw text, fenced markdown, or reasoning preamble."""
    text = (raw_text or "").strip()
    if not text:
        raise ArtifactFormatError("Empty model response")

    if text.startswith("```"):
        fence_match = _FENCE_RE.match(text)
        if fence_match:
            text = fence_match.group(1).strip()

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ArtifactFormatError("No JSON object found in model response (possible truncation)")

    return text[start : end + 1]


def parse_generation_artifact(
    raw_text: str,
    finish_reason: Optional[str] = None,
) -> GenerationArtifact:
    """Parse and validate a GenerationArtifact from model output."""
    if finish_reason in ("length", "max_tokens"):
        raise ArtifactFormatError(f"Model output truncated (finish_reason={finish_reason!r})")

    json_str = extract_json_payload(raw_text)
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ArtifactFormatError(f"Invalid JSON in model response: {exc}") from exc

    try:
        return GenerationArtifact.model_validate(data)
    except ValidationError as exc:
        raise ArtifactFormatError(f"Artifact schema validation failed: {exc}") from exc
