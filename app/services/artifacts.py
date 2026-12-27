from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from pydantic import BaseModel

from app.db.database import Database
from app.services.sandbox import ArchiveValidationError, _validate_rel_path
from app.services.storage import ArtifactStorageBackend, S3ArtifactStorage


class ArtifactTamperError(ValueError):
    """Raised when a sealed artifact fails integrity verification or contains unsafe entries."""


class SealedFileEntry(BaseModel):
    path: str
    sha256: str
    size: int


class SealedArtifact(BaseModel):
    artifact_id: str
    run_id: str
    manifest_sha256: str
    files: List[SealedFileEntry]
    storage_path: str
    created_at: str


def compute_manifest(files: Dict[str, bytes]) -> tuple[str, List[SealedFileEntry]]:
    """Compute per-file SHA-256 and canonical manifest SHA-256."""
    entries: List[SealedFileEntry] = []
    seen_lower: set[str] = set()

    for raw_path, content in sorted(files.items()):
        norm = _validate_rel_path(raw_path)
        if norm.lower() in seen_lower:
            raise ArchiveValidationError(f"Duplicate normalized path: {norm!r}")
        seen_lower.add(norm.lower())

        file_hash = hashlib.sha256(content).hexdigest()
        entries.append(SealedFileEntry(path=norm, sha256=file_hash, size=len(content)))

    entries.sort(key=lambda e: e.path)
    canonical = json.dumps(
        [{"path": e.path, "sha256": e.sha256, "size": e.size} for e in entries],
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    manifest_sha256 = hashlib.sha256(canonical).hexdigest()
    return manifest_sha256, entries


class ArtifactService:
    """Seals validated artifacts into immutable storage and verifies integrity."""

    def __init__(
        self,
        db: Database,
        artifacts_root: str | Path = "artifacts",
        storage: ArtifactStorageBackend | None = None,
    ):
        self.db = db
        self.artifacts_root = Path(artifacts_root)
        self.storage = storage

    def seal_artifact(self, run_id: str, files: Dict[str, bytes]) -> SealedArtifact:
        if not files:
            raise ValueError("Cannot seal an empty artifact")

        manifest_sha256, entries = compute_manifest(files)
        if isinstance(self.storage, S3ArtifactStorage):
            prefix = f"{run_id}/{manifest_sha256[:16]}"
            for entry in entries:
                raw = files[entry.path] if entry.path in files else _find_raw(files, entry.path)
                self.storage.put_object(f"{prefix}/{entry.path}", raw)
            storage_path_str = f"s3://{prefix}"
        else:
            storage_dir = (self.artifacts_root / run_id / manifest_sha256[:16]).resolve()
            storage_dir.mkdir(parents=True, exist_ok=True)

            for entry in entries:
                target = (storage_dir / entry.path).resolve()
                if not str(target).startswith(str(storage_dir) + os.sep):
                    raise ArtifactTamperError(f"Path escaped artifact directory: {entry.path!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(files[entry.path] if entry.path in files else _find_raw(files, entry.path))
            storage_path_str = str(storage_dir)

        artifact_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc).isoformat()
        files_json = json.dumps([e.model_dump() for e in entries], separators=(",", ":"))

        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO artifact_versions (artifact_id, run_id, manifest_sha256, files_json, storage_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (artifact_id, run_id, manifest_sha256, files_json, storage_path_str, created_at),
            )
            conn.execute("COMMIT")

        return SealedArtifact(
            artifact_id=artifact_id,
            run_id=run_id,
            manifest_sha256=manifest_sha256,
            files=entries,
            storage_path=storage_path_str,
            created_at=created_at,
        )

    def load_and_verify(self, storage_path: str | Path, expected_manifest_sha256: str) -> Dict[str, bytes]:
        """Load files from a sealed directory or S3 prefix, rejecting symlinks and verifying manifest hash."""
        sp_str = str(storage_path)
        if sp_str.startswith("s3://"):
            if self.storage is None:
                raise ArtifactTamperError("S3 storage backend not configured for s3:// artifact")
            prefix = sp_str[len("s3://"):]
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT files_json FROM artifact_versions WHERE storage_path = ? AND manifest_sha256 = ? LIMIT 1",
                    (sp_str, expected_manifest_sha256),
                ).fetchone()
            if row is None:
                raise ArtifactTamperError(f"Artifact metadata missing for {sp_str}")
            entries = json.loads(row[0] if isinstance(row, tuple) else row["files_json"])
            loaded: Dict[str, bytes] = {}
            for entry in entries:
                rel = _validate_rel_path(entry["path"])
                loaded[rel] = self.storage.get_object(f"{prefix}/{rel}")
            actual_manifest, _ = compute_manifest(loaded)
            if actual_manifest != expected_manifest_sha256:
                raise ArtifactTamperError(
                    f"Artifact manifest mismatch: expected {expected_manifest_sha256}, got {actual_manifest}"
                )
            return loaded

        root = Path(storage_path).resolve()
        if not root.is_dir():
            raise ArtifactTamperError(f"Artifact directory missing: {root}")

        loaded: Dict[str, bytes] = {}
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            for d in dirnames:
                if (Path(dirpath) / d).is_symlink():
                    raise ArtifactTamperError(f"Symlink directory detected in artifact: {d!r}")
            for fname in filenames:
                fpath = Path(dirpath) / fname
                if fpath.is_symlink():
                    raise ArtifactTamperError(f"Symlink file detected in artifact: {fname!r}")
                rel = fpath.relative_to(root).as_posix()
                loaded[rel] = fpath.read_bytes()

        actual_manifest, _ = compute_manifest(loaded)
        if actual_manifest != expected_manifest_sha256:
            raise ArtifactTamperError(
                f"Artifact manifest mismatch: expected {expected_manifest_sha256}, got {actual_manifest}"
            )
        return loaded


def _find_raw(files: Dict[str, bytes], norm_path: str) -> bytes:
    for k, v in files.items():
        if _validate_rel_path(k) == norm_path:
            return v
    raise KeyError(norm_path)
