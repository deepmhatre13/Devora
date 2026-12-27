from __future__ import annotations

import os
import posixpath
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Optional

from app.core.config import ConfigValidationError, Settings


class StorageError(RuntimeError):
    """Raised when an artifact storage operation fails."""


class ObjectNotFoundError(StorageError):
    """Raised when a requested artifact object does not exist."""


def _safe_object_key(key: str) -> str:
    if not key or key.startswith(("/", "\\")) or ".." in key.replace("\\", "/").split("/"):
        raise StorageError(f"Unsafe object key: {key!r}")
    norm = posixpath.normpath(key.replace("\\", "/"))
    if norm in (".", "..") or norm.startswith("../"):
        raise StorageError(f"Unsafe object key: {key!r}")
    return norm


def make_artifact_object_key(
    environment: str,
    user_id: str,
    run_id: str,
    artifact_id: str,
    rel_path: str,
) -> str:
    """Build a deterministic, collision-resistant object key."""
    safe_rel = _safe_object_key(rel_path)
    return _safe_object_key(f"artifacts/{environment}/{user_id}/{run_id}/{artifact_id}/{safe_rel}")


class ArtifactStorageBackend(ABC):
    """Provider-neutral interface for artifact object storage."""

    @abstractmethod
    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        ...

    @abstractmethod
    def get_object(self, key: str) -> bytes:
        ...

    @abstractmethod
    def exists(self, key: str) -> bool:
        ...

    @abstractmethod
    def delete_object(self, key: str) -> None:
        ...

    @abstractmethod
    def presign_get_url(self, key: str, expires_in: int = 300) -> Optional[str]:
        ...


class LocalArtifactStorage(ArtifactStorageBackend):
    """Local filesystem artifact storage for development and tests."""

    def __init__(self, root_dir: str | Path = "artifacts"):
        self.root_dir = Path(root_dir).resolve()

    def _resolve(self, key: str) -> Path:
        safe = _safe_object_key(key)
        target = (self.root_dir / safe).resolve()
        if not str(target).startswith(str(self.root_dir) + os.sep):
            raise StorageError(f"Path escaped storage root: {key!r}")
        return target

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def get_object(self, key: str) -> bytes:
        target = self._resolve(key)
        if not target.exists():
            raise ObjectNotFoundError(f"Artifact object not found: {key}")
        return target.read_bytes()

    def exists(self, key: str) -> bool:
        return self._resolve(key).exists()

    def delete_object(self, key: str) -> None:
        target = self._resolve(key)
        if target.exists():
            target.unlink()

    def presign_get_url(self, key: str, expires_in: int = 300) -> Optional[str]:
        return None


class S3ArtifactStorage(ArtifactStorageBackend):
    """S3-compatible object storage (AWS S3, Cloudflare R2, MinIO)."""

    def __init__(
        self,
        bucket_name: str,
        endpoint_url: Optional[str] = None,
        region: str = "us-east-1",
        access_key_id: Optional[str] = None,
        secret_access_key: Optional[str] = None,
        force_path_style: bool = False,
        client: Any = None,
    ):
        if not bucket_name:
            raise ConfigValidationError("S3_BUCKET_NAME is required for S3ArtifactStorage")
        self.bucket_name = bucket_name
        if client is not None:
            self._client = client
            return

        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:
            raise StorageError("boto3 is required for S3ArtifactStorage") from exc

        cfg = Config(
            s3={"addressing_style": "path" if force_path_style else "auto"},
            retries={"max_attempts": 3, "mode": "standard"},
        )
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=region,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=cfg,
        )

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        safe = _safe_object_key(key)
        try:
            self._client.put_object(
                Bucket=self.bucket_name,
                Key=safe,
                Body=data,
                ContentType=content_type,
            )
        except Exception as exc:
            raise StorageError(f"Failed to upload artifact object: {exc.__class__.__name__}") from exc

    def get_object(self, key: str) -> bytes:
        safe = _safe_object_key(key)
        try:
            resp = self._client.get_object(Bucket=self.bucket_name, Key=safe)
            return resp["Body"].read()
        except Exception as exc:
            code = getattr(getattr(exc, "response", None), "get", lambda *_: {})("Error", {}).get("Code")
            if code in ("NoSuchKey", "404"):
                raise ObjectNotFoundError(f"Artifact object not found: {safe}") from exc
            raise StorageError(f"Failed to download artifact object: {exc.__class__.__name__}") from exc

    def exists(self, key: str) -> bool:
        safe = _safe_object_key(key)
        try:
            self._client.head_object(Bucket=self.bucket_name, Key=safe)
            return True
        except Exception:
            return False

    def delete_object(self, key: str) -> None:
        safe = _safe_object_key(key)
        try:
            self._client.delete_object(Bucket=self.bucket_name, Key=safe)
        except Exception as exc:
            raise StorageError(f"Failed to delete artifact object: {exc.__class__.__name__}") from exc

    def presign_get_url(self, key: str, expires_in: int = 300) -> Optional[str]:
        safe = _safe_object_key(key)
        try:
            return self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket_name, "Key": safe},
                ExpiresIn=expires_in,
            )
        except Exception as exc:
            raise StorageError(f"Failed to generate presigned URL: {exc.__class__.__name__}") from exc


def build_artifact_storage(settings: Settings) -> ArtifactStorageBackend:
    """Factory that selects LocalArtifactStorage or S3ArtifactStorage from Settings."""
    if settings.artifact_storage_backend == "s3":
        if not settings.s3_bucket_name:
            raise ConfigValidationError("S3_BUCKET_NAME must be set when ARTIFACT_STORAGE_BACKEND=s3")
        return S3ArtifactStorage(
            bucket_name=settings.s3_bucket_name,
            endpoint_url=settings.s3_endpoint_url,
            region=settings.s3_region,
            access_key_id=settings.s3_access_key_id.get_secret_value() if settings.s3_access_key_id else None,
            secret_access_key=settings.s3_secret_access_key.get_secret_value() if settings.s3_secret_access_key else None,
            force_path_style=settings.s3_force_path_style,
        )
    return LocalArtifactStorage(settings.artifacts_dir)
