FROM gcc:13.2.0-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
    cmake \
    cppcheck \
    && rm -rf /var/lib/apt/lists/*

USER 65534:65534
WORKDIR /workspace
