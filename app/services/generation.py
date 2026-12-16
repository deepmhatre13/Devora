from __future__ import annotations

import json
import re
from typing import Dict, Optional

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


_DELIM_BLOCK_RE = re.compile(r"===FILE:\s*([^\n=]+?)===\r?\n(.*?)\r?\n===END===", re.DOTALL)


def parse_delimited_files(raw_text: str) -> Dict[str, str]:
    """Parse ===FILE: path=== ... ===END=== blocks, detecting unclosed/truncated blocks."""
    text = (raw_text or "").strip()
    if not text:
        raise ArtifactFormatError("Empty model response")

    matches = list(_DELIM_BLOCK_RE.finditer(text))
    if not matches:
        if "===FILE:" in text:
            raise ArtifactFormatError("Truncated ===FILE: block (missing ===END===)")
        raise ArtifactFormatError("No ===FILE: ... ===END=== blocks found")

    # Check for trailing unclosed ===FILE: block
    last_end = matches[-1].end()
    if "===FILE:" in text[last_end:]:
        raise ArtifactFormatError("Truncated trailing ===FILE: block (missing ===END===)")

    files: Dict[str, str] = {}
    for m in matches:
        path = m.group(1).strip()
        content = m.group(2)
        if not path:
            raise ArtifactFormatError("Empty file path in ===FILE: block")
        files[path] = content
    return files
