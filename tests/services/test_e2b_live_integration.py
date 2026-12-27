from __future__ import annotations

import os

import pytest

from app.domain.models import ExitClass
from app.services.sandbox import SandboxLimits
from app.services.sandbox_e2b import E2BSandboxExecutor

SANDBOX_API_KEY = os.getenv("SANDBOX_API_KEY", "").strip()


def _e2b_ready() -> bool:
    if not SANDBOX_API_KEY:
        return False
    try:
        import e2b  # noqa: F401
        return True
    except ImportError:
        return False


pytestmark = pytest.mark.skipif(not _e2b_ready(), reason="SANDBOX_API_KEY or e2b package not available")


def test_e2b_live_python_execution_and_failure():
    executor = E2BSandboxExecutor(api_key=SANDBOX_API_KEY)
    ok_res = executor.execute(
        {"main.py": b"print('devora-e2b-ok')\n"},
        "main.py",
        limits=SandboxLimits(timeout_seconds=15),
    )
    assert ok_res.exit_class == ExitClass.OK
    assert ok_res.exit_code == 0
    assert "devora-e2b-ok" in ok_res.stdout

    fail_res = executor.execute(
        {"main.py": b"import sys; sys.exit(2)\n"},
        "main.py",
        limits=SandboxLimits(timeout_seconds=15),
    )
    assert fail_res.exit_class == ExitClass.NONZERO_EXIT
    assert fail_res.exit_code == 2
