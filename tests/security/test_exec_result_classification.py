import io
import tarfile
from pathlib import Path

import pytest

from app.domain.models import ExecutionResult, ExitClass
from app.services.sandbox import (
    ArchiveValidationError,
    build_tar_archive,
    safe_extract_tar,
)


def test_execution_result_success_iff_ok():
    ok = ExecutionResult(exit_code=0, exit_class=ExitClass.OK, duration_ms=10)
    assert ok.success is True

    for cls in ExitClass:
        if cls == ExitClass.OK:
            continue
        res = ExecutionResult(exit_code=1, exit_class=cls, duration_ms=10, error="err")
        assert res.success is False


def test_build_tar_archive_rejects_traversal_and_absolute():
    with pytest.raises(ArchiveValidationError):
        build_tar_archive({"../evil.py": b"print(1)"})

    with pytest.raises(ArchiveValidationError):
        build_tar_archive({"/etc/passwd": b"x"})

    with pytest.raises(ArchiveValidationError):
        build_tar_archive({"C:\\evil.py": b"x"})


def test_safe_extract_tar_rejects_symlink(tmp_path: Path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        info = tarfile.TarInfo(name="leak.txt")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)

    with pytest.raises(ArchiveValidationError, match="Links are not allowed"):
        safe_extract_tar(buf.getvalue(), tmp_path)


def test_safe_extract_tar_rejects_traversal(tmp_path: Path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        info = tarfile.TarInfo(name="../../outside.txt")
        data = b"pwn"
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))

    with pytest.raises(ArchiveValidationError, match="Path traversal"):
        safe_extract_tar(buf.getvalue(), tmp_path)


def test_safe_extract_tar_valid(tmp_path: Path):
    tar_bytes = build_tar_archive({"main.py": b"print('ok')", "pkg/util.py": b"x = 1"})
    extracted = safe_extract_tar(tar_bytes, tmp_path)
    assert len(extracted) == 2
    assert (tmp_path / "main.py").read_bytes() == b"print('ok')"
    assert (tmp_path / "pkg" / "util.py").read_bytes() == b"x = 1"
