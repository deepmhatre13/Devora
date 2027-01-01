# Devora Runtime Support Matrix

Devora officially supports **only** the following 10 technologies across 9 runtime profiles:

| Profile ID | Technologies | Runtime Version | Docker Image | Build | Execution | Tests | Preview |
|---|---|---|---|---|---|---|---|
| `c` | C | gcc 13.2.0 (C11/C17) | `devora-sandbox-c:1` (`sandbox/Dockerfile.c`) | Yes | Yes | Yes | No |
| `cpp` | C++ | g++ 13.2.0 (C++17/C++20) | `devora-sandbox-cpp:1` (`sandbox/Dockerfile.cpp`) | Yes | Yes | Yes | No |
| `java` | Java | OpenJDK 21 | `devora-sandbox-java:1` (`sandbox/Dockerfile.java`) | Yes | Yes | Yes | No |
| `python` | Python | Python 3.12 | `devora-sandbox:1` (`Dockerfile.sandbox`) | N/A | Yes | Yes | No |
| `html_css` | HTML, CSS | HTML5 / CSS3 | `devora-sandbox-web:1` (`sandbox/Dockerfile.web`) | N/A | Browser | Browser | Yes |
| `javascript` | JavaScript | Node.js 20 LTS | `devora-sandbox-node:1` (`sandbox/Dockerfile.node`) | N/A | Yes | Yes | No |
| `typescript` | TypeScript | TypeScript 5.x / Node.js 20 LTS | `devora-sandbox-node:1` (`sandbox/Dockerfile.node`) | Yes | Yes | Yes | No |
| `react` | React | React 18 / Vite 5 | `devora-sandbox-node:1` (`sandbox/Dockerfile.node`) | Yes | Browser | Yes | Yes |
| `nextjs` | Next.js | Next.js 14/15 | `devora-sandbox-node:1` (`sandbox/Dockerfile.node`) | Yes | Yes | Yes | Yes |

Unsupported technologies (such as Rust, Go, PHP, Ruby, Swift, Kotlin, Flutter, C#/.NET) are explicitly rejected with `UNSUPPORTED_TECHNOLOGY` rather than silently substituted.
