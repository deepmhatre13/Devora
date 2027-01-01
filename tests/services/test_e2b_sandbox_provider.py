from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.config import ConfigValidationError, Settings
from app.domain.models import ExitClass
from app.services.sandbox import ArchiveValidationError, DockerSandboxExecutor, SandboxLimits
from app.services.sandbox_e2b import E2BSandboxExecutor, build_sandbox_executor


class _FakeFiles:
    def __init__(self):
        self.written: dict[str, bytes] = {}

    def write(self, path: str, content: bytes):
        self.written[path] = content


class _FakeCommands:
    def __init__(self, exit_code: int = 0, stdout: str = "ok\n", stderr: str = "", raise_timeout: bool = False):
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        self.raise_timeout = raise_timeout

    def run(self, cmd: str, timeout: int = 15):
        if self.raise_timeout:
            raise TimeoutError("execution timed out")
        return SimpleNamespace(exit_code=self.exit_code, stdout=self.stdout, stderr=self.stderr)


class _FakeE2BSandbox:
    def __init__(self, commands: _FakeCommands):
        self.files = _FakeFiles()
        self.commands = commands
        self.killed = False

    def kill(self):
        self.killed = True


def test_build_sandbox_executor_selection():
    local = build_sandbox_executor(Settings(sandbox_provider="docker"))
    assert isinstance(local, DockerSandboxExecutor)

    with pytest.raises(ConfigValidationError, match="SANDBOX_API_KEY"):
        build_sandbox_executor(Settings(sandbox_provider="e2b"))

    e2b_exec = build_sandbox_executor(Settings(sandbox_provider="e2b", sandbox_api_key="test-key"))
    assert isinstance(e2b_exec, E2BSandboxExecutor)


def test_e2b_executor_success_timeout_and_cleanup():
    sbx = _FakeE2BSandbox(_FakeCommands(exit_code=0, stdout="hello\n"))
    executor = E2BSandboxExecutor(api_key="test-key", sandbox_factory=lambda **_: sbx)
    res = executor.execute({"main.py": b"print('hello')"}, "main.py", limits=SandboxLimits(timeout_seconds=5))
    assert res.exit_class == ExitClass.OK
    assert res.exit_code == 0
    assert res.stdout == "hello\n"
    assert "/workspace/main.py" in sbx.files.written
    assert sbx.killed is True

    sbx_timeout = _FakeE2BSandbox(_FakeCommands(raise_timeout=True))
    executor_t = E2BSandboxExecutor(api_key="test-key", sandbox_factory=lambda **_: sbx_timeout)
    res_t = executor_t.execute({"main.py": b"while True: pass"}, "main.py")
    assert res_t.exit_class == ExitClass.TIMEOUT
    assert sbx_timeout.killed is True

    with pytest.raises(ArchiveValidationError):
        executor.execute({"../evil.py": b"x"}, "main.py")


def test_e2b_executor_accepts_command_list_and_rejects_invalid_type() -> None:
    import pytest

    class _FakeRes:
        exit_code = 0
        stdout = "ok\n"
        stderr = ""

    class _FakeFiles:
        def write(self, path: str, content: bytes) -> None:
            pass

    class _FakeCommands:
        def __init__(self) -> None:
            self.last_cmd = ""

        def run(self, cmd: str, timeout: int = 10) -> _FakeRes:
            self.last_cmd = cmd
            return _FakeRes()

    class _FakeSbx:
        def __init__(self) -> None:
            self.files = _FakeFiles()
            self.commands = _FakeCommands()

        def kill(self) -> None:
            pass

    sbx = _FakeSbx()
    from app.services.sandbox_e2b import E2BSandboxExecutor

    executor = E2BSandboxExecutor(api_key="test-key", sandbox_factory=lambda **_kw: sbx)
    res = executor.execute({"main.py": b"print('ok')"}, ["python", "main.py"])
    assert res.exit_code == 0
    assert "/workspace/main.py" in sbx.commands.last_cmd

    with pytest.raises(TypeError):
        executor.execute({"main.py": b"print('ok')"}, 123)  # type: ignore[arg-type]
