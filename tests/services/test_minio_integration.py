from __future__ import annotations

import hashlib
import os
import urllib.request
import uuid
from pathlib import Path

import pytest

from app.db.database import Database
from app.services.artifacts import ArtifactService, ArtifactTamperError
from app.services.migrate_artifacts_to_s3 import migrate_local_artifacts
from app.services.storage import ObjectNotFoundError, S3ArtifactStorage, make_artifact_object_key

MINIO_ENDPOINT = os.getenv("DEVORA_MINIO_ENDPOINT", "http://127.0.0.1:9000")
MINIO_ACCESS_KEY = os.getenv("DEVORA_MINIO_ACCESS_KEY", "minioadmin")
MINIO_SECRET_KEY = os.getenv("DEVORA_MINIO_SECRET_KEY", "minioadmin")
MINIO_BUCKET = os.getenv("DEVORA_MINIO_BUCKET", "devora-test-bucket")


def _minio_available() -> bool:
    try:
        with urllib.request.urlopen(f"{MINIO_ENDPOINT}/minio/health/live", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _minio_available(), reason="MinIO is not running on 127.0.0.1:9000")


def _ensure_private_bucket(store: S3ArtifactStorage) -> None:
    try:
        store._client.head_bucket(Bucket=store.bucket_name)
    except Exception:
        store._client.create_bucket(Bucket=store.bucket_name)


def test_minio_real_storage_and_cross_client_artifact_service(tmp_path: Path):
    worker_s3 = S3ArtifactStorage(
        bucket_name=MINIO_BUCKET,
        endpoint_url=MINIO_ENDPOINT,
        region="us-east-1",
        access_key_id=MINIO_ACCESS_KEY,
        secret_access_key=MINIO_SECRET_KEY,
        force_path_style=True,
    )
    _ensure_private_bucket(worker_s3)

    key = make_artifact_object_key("test", "u1", "r1", "a1", "hello.txt")
    payload = b"hello minio"
    worker_s3.put_object(key, payload, content_type="text/plain")
    assert worker_s3.exists(key)
    assert worker_s3.get_object(key) == payload

    presigned = worker_s3.presign_get_url(key, expires_in=60)
    assert presigned is not None
    with urllib.request.urlopen(presigned, timeout=3) as resp:
        assert resp.read() == payload

    worker_s3.delete_object(key)
    assert not worker_s3.exists(key)
    with pytest.raises(ObjectNotFoundError):
        worker_s3.get_object(key)

    # Cross-client ArtifactService seal & verify
    db = Database(tmp_path / "devora.db")
    db.init_schema()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (user_id, email, created_at) VALUES (?, ?, ?)",
            ("u1", "u1@example.com", "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO runs (run_id, user_id, request_text, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("run-minio", "u1", "req", "running", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )

    worker_svc = ArtifactService(db, artifacts_root=tmp_path / "w", storage=worker_s3)
    sealed = worker_svc.seal_artifact("run-minio", {"src/main.py": b"print('minio')"})

    api_s3 = S3ArtifactStorage(
        bucket_name=MINIO_BUCKET,
        endpoint_url=MINIO_ENDPOINT,
        region="us-east-1",
        access_key_id=MINIO_ACCESS_KEY,
        secret_access_key=MINIO_SECRET_KEY,
        force_path_style=True,
    )
    api_svc = ArtifactService(db, artifacts_root=tmp_path / "a", storage=api_s3)
    recovered = api_svc.load_and_verify(sealed.storage_path, sealed.manifest_sha256)
    assert recovered == {"src/main.py": b"print('minio')"}

    # Migration utility against MinIO
    mig_dir = tmp_path / "mig"
    sub = f"mig-{uuid.uuid4().hex[:8]}"
    (mig_dir / sub).mkdir(parents=True)
    (mig_dir / sub / "sample.txt").write_bytes(b"migrate-me")
    res = migrate_local_artifacts(mig_dir, api_s3)
    assert res["uploaded"] == 1
    assert hashlib.sha256(api_s3.get_object(f"{sub}/sample.txt")).hexdigest() == hashlib.sha256(b"migrate-me").hexdigest()
