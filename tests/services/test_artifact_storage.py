from __future__ import annotations

import io
from pathlib import Path

import pytest

from app.core.config import ConfigValidationError, Settings
from app.services.migrate_artifacts_to_s3 import migrate_local_artifacts
from app.services.storage import (
    LocalArtifactStorage,
    ObjectNotFoundError,
    S3ArtifactStorage,
    StorageError,
    build_artifact_storage,
    make_artifact_object_key,
)


class _FakeS3Client:
    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}
        self.fail_put = False

    def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str = "application/octet-stream"):
        if self.fail_put:
            raise RuntimeError("S3 outage")
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket: str, Key: str):
        if (Bucket, Key) not in self.objects:
            err = Exception("NoSuchKey")
            err.response = {"Error": {"Code": "NoSuchKey"}}
            raise err
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def head_object(self, Bucket: str, Key: str):
        if (Bucket, Key) not in self.objects:
            raise RuntimeError("NotFound")
        return {}

    def delete_object(self, Bucket: str, Key: str):
        self.objects.pop((Bucket, Key), None)

    def generate_presigned_url(self, ClientMethod: str, Params: dict, ExpiresIn: int = 300) -> str:
        return f"https://s3.example.com/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"


def test_local_artifact_storage_lifecycle_and_security(tmp_path: Path):
    store = LocalArtifactStorage(tmp_path)
    key = make_artifact_object_key("dev", "u1", "r1", "a1", "main.py")
    store.put_object(key, b"print('hi')")
    assert store.exists(key)
    assert store.get_object(key) == b"print('hi')"
    assert store.presign_get_url(key) is None

    store.delete_object(key)
    assert not store.exists(key)
    with pytest.raises(ObjectNotFoundError):
        store.get_object(key)

    with pytest.raises(StorageError, match="Unsafe object key"):
        make_artifact_object_key("dev", "u1", "r1", "a1", "../secret.txt")


def test_s3_artifact_storage_mocked_lifecycle_and_errors():
    with pytest.raises(ConfigValidationError):
        S3ArtifactStorage(bucket_name="")

    fake = _FakeS3Client()
    store = S3ArtifactStorage(bucket_name="devora-bucket", client=fake)
    key = make_artifact_object_key("prod", "u1", "r1", "a1", "app.py")

    store.put_object(key, b"x = 1", content_type="text/x-python")
    assert store.exists(key)
    assert store.get_object(key) == b"x = 1"
    url = store.presign_get_url(key, expires_in=120)
    assert "devora-bucket" in url and "expires=120" in url

    store.delete_object(key)
    assert not store.exists(key)
    with pytest.raises(ObjectNotFoundError):
        store.get_object(key)

    fake.fail_put = True
    with pytest.raises(StorageError, match="Failed to upload"):
        store.put_object(key, b"x = 2")


def test_build_artifact_storage_factory(tmp_path: Path):
    local = build_artifact_storage(Settings(artifacts_dir=str(tmp_path)))
    assert isinstance(local, LocalArtifactStorage)

    with pytest.raises(ConfigValidationError, match="S3_BUCKET_NAME"):
        build_artifact_storage(Settings(artifact_storage_backend="s3"))


def test_migrate_local_artifacts_idempotent(tmp_path: Path):
    (tmp_path / "run-1" / "abc").mkdir(parents=True)
    (tmp_path / "run-1" / "abc" / "main.py").write_bytes(b"print(1)")

    fake = _FakeS3Client()
    s3 = S3ArtifactStorage(bucket_name="devora-bucket", client=fake)

    first = migrate_local_artifacts(tmp_path, s3)
    assert first == {"scanned": 1, "uploaded": 1, "skipped_existing": 0, "failed": 0}
    assert (tmp_path / "run-1" / "abc" / "main.py").exists()

    second = migrate_local_artifacts(tmp_path, s3)
    assert second == {"scanned": 1, "uploaded": 0, "skipped_existing": 1, "failed": 0}


def test_artifact_service_cross_process_s3_seal_and_verify(tmp_path: Path):
    from app.db.database import Database
    from app.services.artifacts import ArtifactService, ArtifactTamperError

    db = Database(tmp_path / "devora.db")
    db.init_schema()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (user_id, email, created_at) VALUES (?, ?, ?)",
            ("user-1", "u1@example.com", "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO runs (run_id, user_id, request_text, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("run-s3", "user-1", "req", "running", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )

    fake_s3 = _FakeS3Client()
    worker_s3 = S3ArtifactStorage(bucket_name="devora-bucket", client=fake_s3)
    api_s3 = S3ArtifactStorage(bucket_name="devora-bucket", client=fake_s3)

    worker_svc = ArtifactService(db, artifacts_root=tmp_path / "worker_disk", storage=worker_s3)
    sealed = worker_svc.seal_artifact("run-s3", {"main.py": b"print('s3')"})
    assert sealed.storage_path.startswith("s3://")

    api_svc = ArtifactService(db, artifacts_root=tmp_path / "api_disk", storage=api_s3)
    loaded = api_svc.load_and_verify(sealed.storage_path, sealed.manifest_sha256)
    assert loaded == {"main.py": b"print('s3')"}

    # Tamper with S3 object -> must raise ArtifactTamperError
    prefix = sealed.storage_path[len("s3://"):]
    fake_s3.objects[("devora-bucket", f"{prefix}/main.py")] = b"print('tampered')"
    with pytest.raises(ArtifactTamperError, match="manifest mismatch"):
        api_svc.load_and_verify(sealed.storage_path, sealed.manifest_sha256)
