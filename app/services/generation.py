from __future__ import annotations

import json
import re
from typing import Dict, Optional

from pydantic import ValidationError

from app.domain.models import GenerationArtifact


class ArtifactFormatError(ValueError):
    """Raised when an LLM response cannot be parsed or validated."""


class ArtifactTruncationError(ArtifactFormatError):
    """Raised when model output is incomplete or truncated."""


_FENCE_RE = re.compile(
    r"```(?:json)?\s*(.*?)\s*```",
    re.DOTALL | re.IGNORECASE,
)

_TRUNCATION_REASONS = {
    "length",
    "max_tokens",
    "max_output_tokens",
}


def normalize_finish_reason(finish_reason: object) -> str:
    """Normalize provider-specific finish reasons."""

    if finish_reason is None:
        return ""

    reason = getattr(finish_reason, "name", finish_reason)

    return str(reason).strip().lower().rsplit(".", 1)[-1]


def check_truncation(finish_reason: object) -> None:
    """Reject responses truncated by the model provider."""

    normalized_reason = normalize_finish_reason(finish_reason)

    if normalized_reason in _TRUNCATION_REASONS:
        raise ArtifactTruncationError(
            f"Model output truncated "
            f"(finish_reason={finish_reason!r})"
        )


def extract_json_payload(raw_text: str) -> str:
    """Extract JSON from raw text or fenced markdown."""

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
        raise ArtifactFormatError(
            "No JSON object found in model response "
            "(possible truncation)"
        )

    return text[start:end + 1]


def parse_generation_artifact(
    raw_text: str,
    finish_reason: Optional[str] = None,
) -> GenerationArtifact:
    """Parse and validate a GenerationArtifact."""

    # Detect truncation before attempting JSON parsing.
    check_truncation(finish_reason)

    json_str = extract_json_payload(raw_text)

    try:
        data = json.loads(json_str)

    except json.JSONDecodeError as exc:
        raise ArtifactFormatError(
            f"Invalid JSON in model response: {exc}"
        ) from exc

    try:
        return GenerationArtifact.model_validate(data)

    except ValidationError as exc:
        raise ArtifactFormatError(
            f"Artifact schema validation failed: {exc}"
        ) from exc


_DELIM_BLOCK_RE = re.compile(
    r"===FILE:\s*([^\n=]+?)===\r?\n"
    r"(.*?)\r?\n===END===",
    re.DOTALL,
)


def parse_delimited_files(
    raw_text: str,
    finish_reason: Optional[str] = None,
) -> Dict[str, str]:
    """Parse complete delimited file blocks."""

    check_truncation(finish_reason)

    text = (raw_text or "").strip()

    if not text:
        raise ArtifactFormatError("Empty model response")

    matches = list(_DELIM_BLOCK_RE.finditer(text))

    if not matches:
        if "===FILE:" in text:
            raise ArtifactTruncationError(
                "Truncated ===FILE: block "
                "(missing ===END===)"
            )

        raise ArtifactFormatError(
            "No ===FILE: ... ===END=== blocks found"
        )

    files: Dict[str, str] = {}
    previous_end = 0

    for match in matches:

        # Detect incomplete blocks between valid blocks.
        gap = text[previous_end:match.start()]

        if "===FILE:" in gap:
            raise ArtifactTruncationError(
                "Incomplete file block detected"
            )

        path = match.group(1).strip()
        content = match.group(2)

        if not path:
            raise ArtifactFormatError(
                "Empty file path in ===FILE: block"
            )

        if path in files:
            raise ArtifactFormatError(
                f"Duplicate generated file path: {path}"
            )

        # Detect nested or unclosed file blocks.
        if re.search(r"(?m)^===FILE:", content):
            raise ArtifactTruncationError(
                f"Incomplete or nested file block: {path}"
            )

        files[path] = content
        previous_end = match.end()

    # Detect trailing incomplete file blocks.
    if "===FILE:" in text[previous_end:]:
        raise ArtifactTruncationError(
            "Truncated trailing ===FILE: block "
            "(missing ===END===)"
        )

    return files