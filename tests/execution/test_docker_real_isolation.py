from __future__ import annotations

import time

import docker
import pytest

from app.domain.models import ExitClass
from app.execution.judge import ExecutionEngine
from app.execution.models import (
    ExecutionLimits,
    ExecutionMode,
    ExecutionRequest,
    ExecutionVerdict,
    TestCaseInput,
)
from app.execution.provider import DockerExecutionProvider
from app.execution.runtimes import get_runtime


def _docker_available() -> bool:
    try:
        client = docker.from_env()
        client.ping()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _docker_available(),
    reason="Local Docker daemon is not reachable",
)


def test_real_docker_container_security_inspection() -> None:
    provider = DockerExecutionProvider()
    runtime = get_runtime("python312")
    limits = ExecutionLimits(wall_time_seconds=5, memory_mb=128, max_processes=32)
    t0 = time.monotonic()
    session = provider.provision(runtime, limits, "real-inspect-1", 1)
    provision_ms = int((time.monotonic() - t0) * 1000)
    try:
        client = docker.from_env()
        ctr = client.containers.get(session.sandbox_id)
        cfg = ctr.attrs["Config"]
        hc = ctr.attrs["HostConfig"]

        assert cfg["User"] == "65534:65534"
        assert cfg["NetworkDisabled"] is True
        assert hc["Privileged"] is False
        assert hc["CapDrop"] == ["ALL"]
        assert "no-new-privileges:true" in (hc["SecurityOpt"] or [])
        assert hc["ReadonlyRootfs"] is True
        assert hc["PidsLimit"] == 32
        assert hc["Memory"] == 128 * 1024 * 1024
        assert hc["NanoCpus"] == 500_000_000
        assert not hc.get("Binds")
        env_str = "\n".join(cfg.get("Env") or [])
        assert "GOOGLE_API_KEY" not in env_str
        assert "GITHUB_TOKEN" not in env_str

        res = provider.run_command(session, ["python3", "-c", "import os; print(os.getuid())"], 5, limits)
        assert res.exit_class == ExitClass.OK
        assert res.stdout.strip() == "65534"
        print(f"\n[PERF] Docker provision_ms={provision_ms}, uid_exec_ms={res.duration_ms}")
    finally:
        t1 = time.monotonic()
        assert provider.terminate(session) is True
        cleanup_ms = int((time.monotonic() - t1) * 1000)
        print(f"[PERF] Docker cleanup_ms={cleanup_ms}")


@pytest.mark.parametrize(
    "lang,code,stdin_data,expected",
    [
        ("python312", "import sys; print('py:' + sys.stdin.read().strip() + ':✓')", "hello", "py:hello:✓"),
        ("javascript", "const fs=require('fs'); console.log('js:' + fs.readFileSync(0,'utf8').trim() + ':✓');", "hello", "js:hello:✓"),
        ("cpp17", '#include <iostream>\n#include <string>\nint main(){std::string s; std::cin>>s; std::cout<<"cpp17:"<<s<<std::endl;}', "hello", "cpp17:hello"),
        ("cpp20", '#include <iostream>\n#include <string>\nint main(){std::string s; std::cin>>s; std::cout<<"cpp20:"<<s<<std::endl;}', "hello", "cpp20:hello"),
        ("java", 'import java.util.*; public class Main { public static void main(String[] args){ Scanner sc=new Scanner(System.in); System.out.println("java:"+sc.next()); } }', "hello", "java:hello"),
    ],
)
def test_real_docker_all_five_runtimes_smoke(lang: str, code: str, stdin_data: str, expected: str) -> None:
    provider = DockerExecutionProvider()
    engine = ExecutionEngine(provider)
    outcome = engine.execute_request(
        ExecutionRequest(
            language=lang,
            source_code=code,
            mode=ExecutionMode.JUDGE,
            test_cases=[TestCaseInput(case_id="smoke", stdin=stdin_data, expected_output=expected)],
        ),
        execution_id=f"smoke-{lang}",
    )
    assert outcome.verdict == ExecutionVerdict.ACCEPTED, f"{lang} failed: compile_err={outcome.compile_stderr} stderr={outcome.stderr}"
    print(f"\n[PERF] {lang}: compile_ms={outcome.compile_duration_ms}, exec_ms={outcome.duration_ms}")


def test_real_docker_adversarial_isolation_and_limits() -> None:
    provider = DockerExecutionProvider()
    engine = ExecutionEngine(provider)
    limits = ExecutionLimits(wall_time_seconds=2, memory_mb=64, max_output_bytes=1024)

    # 1. Infinite loop -> TIME_LIMIT_EXCEEDED
    tle = engine.execute_request(
        ExecutionRequest(language="python312", source_code="while True: pass"),
        execution_id="adv-tle",
        limits=limits,
    )
    assert tle.verdict == ExecutionVerdict.TIME_LIMIT_EXCEEDED

    # 2. Excessive output -> OUTPUT_LIMIT_EXCEEDED
    ole = engine.execute_request(
        ExecutionRequest(language="python312", source_code="print('A' * 5000)"),
        execution_id="adv-ole",
        limits=limits,
    )
    assert ole.verdict == ExecutionVerdict.OUTPUT_LIMIT_EXCEEDED

    # 3. Network disabled -> cannot reach localhost or external or metadata
    net = engine.execute_request(
        ExecutionRequest(
            language="python312",
            source_code=(
                "import urllib.request\n"
                "for url in ['http://127.0.0.1:8000', 'http://169.254.169.254/latest/meta-data/', 'https://example.com']:\n"
                "    try:\n"
                "        urllib.request.urlopen(url, timeout=1)\n"
                "        print('REACHED', url)\n"
                "    except Exception as e:\n"
                "        print('BLOCKED', type(e).__name__)\n"
            ),
        ),
        execution_id="adv-net",
        limits=limits,
    )
    assert net.verdict == ExecutionVerdict.ACCEPTED
    assert "REACHED" not in net.stdout
    assert net.stdout.count("BLOCKED") == 3

    # 4. Read-only rootfs -> cannot write outside /workspace and /tmp
    ro = engine.execute_request(
        ExecutionRequest(
            language="python312",
            source_code=(
                "try:\n"
                "    open('/etc/pwned', 'w').write('x')\n"
                "    print('WRITABLE')\n"
                "except Exception as e:\n"
                "    print('BLOCKED', type(e).__name__)\n"
            ),
        ),
        execution_id="adv-ro",
        limits=limits,
    )
    assert ro.verdict == ExecutionVerdict.ACCEPTED
    assert "BLOCKED" in ro.stdout
