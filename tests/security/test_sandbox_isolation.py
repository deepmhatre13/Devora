import docker
import pytest

from app.domain.models import ExitClass
from app.services.sandbox import (
    DEVORA_LABEL_MANAGED,
    DockerSandboxExecutor,
    SandboxLimits,
)


def _docker_available() -> bool:
    try:
        client = docker.from_env()
        client.ping()
        client.images.get("python:3.12-slim")
        return True
    except Exception:
        return False


DOCKER_READY = _docker_available()
skip_no_docker = pytest.mark.skipif(
    not DOCKER_READY,
    reason="Docker daemon or python:3.12-slim image not available",
)


@skip_no_docker
def test_sandbox_non_root_readonly_and_caps():
    executor = DockerSandboxExecutor()
    code = (
        "import os, pathlib\n"
        "print('uid:', os.getuid())\n"
        "try:\n"
        "    pathlib.Path('/root_write_test').write_text('x')\n"
        "    print('root_writable: true')\n"
        "except Exception as e:\n"
        "    print('root_writable: false')\n"
        "status = pathlib.Path('/proc/self/status').read_text()\n"
        "for line in status.splitlines():\n"
        "    if line.startswith('CapEff:'):\n"
        "        print(line.strip())\n"
    )
    res = executor.execute({"main.py": code.encode()}, ["python", "main.py"])
    assert res.exit_class == ExitClass.OK
    assert "uid: 65534" in res.stdout
    assert "root_writable: false" in res.stdout
    assert "CapEff:\t0000000000000000" in res.stdout


@skip_no_docker
def test_sandbox_network_disabled():
    executor = DockerSandboxExecutor()
    code = (
        "import socket\n"
        "try:\n"
        "    socket.create_connection(('1.1.1.1', 80), timeout=2)\n"
        "    print('connected')\n"
        "except Exception as e:\n"
        "    print('blocked:', type(e).__name__)\n"
    )
    res = executor.execute({"main.py": code.encode()}, ["python", "main.py"])
    assert res.exit_class == ExitClass.OK
    assert "blocked:" in res.stdout
    assert "connected" not in res.stdout


@skip_no_docker
def test_nonzero_exit_empty_stderr_is_not_ok():
    executor = DockerSandboxExecutor()
    res = executor.execute({"main.py": b"import sys; sys.exit(3)"}, ["python", "main.py"])
    assert res.exit_class == ExitClass.NONZERO_EXIT
    assert res.exit_code == 3
    assert res.success is False
    assert "3" in res.error


@skip_no_docker
def test_timeout_classification():
    executor = DockerSandboxExecutor()
    limits = SandboxLimits(timeout_seconds=2)
    res = executor.execute(
        {"main.py": b"import time; time.sleep(10)"},
        ["python", "main.py"],
        limits=limits,
    )
    assert res.exit_class == ExitClass.TIMEOUT
    assert res.success is False


@skip_no_docker
def test_stdout_flood_is_capped():
    executor = DockerSandboxExecutor()
    limits = SandboxLimits(max_output_bytes=4096)
    res = executor.execute(
        {"main.py": b"print('A' * 50000)"},
        ["python", "main.py"],
        limits=limits,
    )
    assert res.exit_class == ExitClass.OK
    assert res.stdout_truncated is True
    assert len(res.stdout.encode("utf-8")) <= 4096


@skip_no_docker
def test_absent_image_fails_closed():
    executor = DockerSandboxExecutor(image="devora/nonexistent-image:0.0.0")
    res = executor.execute({"main.py": b"print(1)"}, ["python", "main.py"])
    assert res.exit_class == ExitClass.DOCKER_ERROR
    assert res.success is False


@skip_no_docker
def test_no_stray_containers_left():
    executor = DockerSandboxExecutor()
    executor.execute({"main.py": b"print('hi')"}, ["python", "main.py"], run_id="test-cleanup")
    client = docker.from_env()
    strays = client.containers.list(all=True, filters={"label": f"{DEVORA_LABEL_MANAGED}=true"})
    assert len(strays) == 0
