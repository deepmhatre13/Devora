from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

from pydantic import BaseModel


class SecretFinding(BaseModel):
    """A single secret or risky-file finding."""

    location: str
    finding_type: str
    detail: str = ""


RISKY_FILENAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
RISKY_EXTENSIONS = (".pem", ".key", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3")

SECRET_PATTERNS: Dict[str, re.Pattern[str]] = {
    "github_classic_token": re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    "github_fine_grained_token": re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    "groq_key": re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    "google_api_key": re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private_key_pem": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "generic_assignment": re.compile(
        r"""(?:api_key|secret|token|password|passwd|private_key)\s*[:=]\s*['"][^'"]{8,}['"]""",
        re.IGNORECASE,
    ),
}


def scan_content(
    files: Dict[str, bytes],
    extra_texts: Optional[Dict[str, str]] = None,
    known_secrets: Optional[Iterable[str]] = None,
) -> List[SecretFinding]:
    """
    Scan artifact files (including README.md) and optional display texts (stdout/stderr)
    for secrets and risky filenames. Never silently drops files; caller must block on findings.
    """
    findings: List[SecretFinding] = []
    secret_values = [s for s in (known_secrets or []) if s and len(s) >= 6]

    for rel_path, raw in sorted(files.items()):
        name = rel_path.rsplit("/", 1)[-1].lower()
        if name in RISKY_FILENAMES or name.endswith(RISKY_EXTENSIONS):
            findings.append(
                SecretFinding(
                    location=rel_path,
                    finding_type="risky_file",
                    detail=f"Disallowed filename or extension: {name}",
                )
            )

        text = raw.decode("utf-8", errors="ignore")
        _scan_text(rel_path, text, secret_values, findings)

    if extra_texts:
        for label, text in sorted(extra_texts.items()):
            if text:
                _scan_text(label, text, secret_values, findings)

    return findings


def _scan_text(
    location: str,
    text: str,
    secret_values: List[str],
    findings: List[SecretFinding],
) -> None:
    for secret_val in secret_values:
        if secret_val in text:
            findings.append(
                SecretFinding(
                    location=location,
                    finding_type="configured_secret_leak",
                    detail="Exact match of configured application secret",
                )
            )

    for label, pattern in SECRET_PATTERNS.items():
        if pattern.search(text):
            findings.append(
                SecretFinding(
                    location=location,
                    finding_type=label,
                    detail=f"Matched pattern: {label}",
                )
            )
