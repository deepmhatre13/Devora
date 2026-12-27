from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict

from app.services.storage import ArtifactStorageBackend


def migrate_local_artifacts(
    artifacts_dir: str | Path,
    storage: ArtifactStorageBackend,
) -> Dict[str, int]:
    """
    Idempotently migrate local artifact files to an ArtifactStorageBackend.
    Verifies SHA-256 after upload and never deletes local originals.
    """
    root = Path(artifacts_dir).resolve()
    stats = {"scanned": 0, "uploaded": 0, "skipped_existing": 0, "failed": 0}
    if not root.exists():
        return stats

    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue
        stats["scanned"] += 1
        rel_key = file_path.relative_to(root).as_posix()
        if storage.exists(rel_key):
            stats["skipped_existing"] += 1
            continue
        try:
            data = file_path.read_bytes()
            expected_sha = hashlib.sha256(data).hexdigest()
            storage.put_object(rel_key, data)
            fetched = storage.get_object(rel_key)
            if hashlib.sha256(fetched).hexdigest() != expected_sha:
                stats["failed"] += 1
                continue
            stats["uploaded"] += 1
        except Exception:
            stats["failed"] += 1
    return stats
