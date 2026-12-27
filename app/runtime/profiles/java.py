from __future__ import annotations

from app.runtime.models import RuntimeCapabilities, RuntimeProfile

JAVA_PROFILE = RuntimeProfile(
    runtime_id="java",
    display_name="Java (OpenJDK 21)",
    languages=["java"],
    frameworks=["maven", "gradle"],
    runtime_version="OpenJDK 21",
    extensions=[".java"],
    sandbox_image="devora-sandbox-java:1",
    build_command=["javac", "-d", "/tmp/classes"],
    exec_command=["java", "-cp", "/tmp/classes", "{entrypoint_class}"],
    test_command=["mvn", "-q", "test"],
    dependency_files=["pom.xml", "build.gradle", "build.gradle.kts"],
    entrypoint_candidates=["Main.java", "src/Main.java", "src/main/java/Main.java"],
    timeout_seconds=30,
    mem_limit="512m",
    capabilities=RuntimeCapabilities(
        code_generation=True,
        static_validation=True,
        build=True,
        execution=True,
        test=True,
        preview=False,
    ),
    validation_stages=["structure", "dependencies", "compilation", "tests", "runtime"],
    quality_rules=[
        "Use proper encapsulation, typed interfaces, and try-with-resources for I/O.",
        "Handle checked exceptions explicitly.",
    ],
)
