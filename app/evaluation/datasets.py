from __future__ import annotations

from typing import Dict, List

from app.evaluation.models import BenchmarkCase, Difficulty


def _make_cases_for_profile(
    profile_id: str,
    entrypoint: str,
    valid_files: Dict[str, str],
    broken_files: Dict[str, str],
    topics: List[tuple[str, Difficulty, str]],
) -> List[BenchmarkCase]:
    cases: List[BenchmarkCase] = []
    for idx, (slug, diff, title) in enumerate(topics, start=1):
        is_broken = idx == len(topics)
        cases.append(
            BenchmarkCase(
                case_id=f"{profile_id}-{slug}-{idx:03d}",
                profile_id=profile_id,
                difficulty=diff,
                title=title,
                requirements=f"Build a {profile_id} project: {title}.",
                expected_files=list(valid_files.keys()),
                expect_valid=not is_broken,
                expected_failure_category="validation_error" if is_broken else None,
                files=broken_files if is_broken else valid_files,
                entrypoint=entrypoint,
            )
        )
    return cases


def build_benchmark_dataset() -> List[BenchmarkCase]:
    """Return 90 deterministic benchmark cases (10 per official runtime profile)."""
    dataset: List[BenchmarkCase] = []

    dataset.extend(
        _make_cases_for_profile(
            "c",
            "main.c",
            {"main.c": "#include <stdio.h>\nint main(void){printf(\"ok\\n\");return 0;}\n"},
            {"main.c": "#include <stdio.h>\nint main(void){return 0\n"},
            [
                ("console", Difficulty.EASY, "Basic console application"),
                ("multifile", Difficulty.MEDIUM, "Multiple source files"),
                ("headers", Difficulty.MEDIUM, "Header and implementation separation"),
                ("input-val", Difficulty.MEDIUM, "Input validation"),
                ("arrays", Difficulty.EASY, "Array and string processing"),
                ("file-io", Difficulty.MEDIUM, "File operations"),
                ("memory", Difficulty.HARD, "Dynamic memory management"),
                ("errors", Difficulty.MEDIUM, "Error handling"),
                ("bounds", Difficulty.HARD, "Boundary-condition tests"),
                ("broken", Difficulty.EASY, "Deliberately broken C compilation case"),
            ],
        )
    )

    dataset.extend(
        _make_cases_for_profile(
            "cpp",
            "main.cpp",
            {"main.cpp": "#include <iostream>\nint main(){std::cout<<\"ok\"<<std::endl;return 0;}\n"},
            {"main.cpp": "int main(){std::cout<<1;}\n"},
            [
                ("cpp17", Difficulty.EASY, "Basic C++17 application"),
                ("multi-tu", Difficulty.MEDIUM, "Multi-translation-unit project"),
                ("headers", Difficulty.MEDIUM, "Header and source separation"),
                ("stl", Difficulty.MEDIUM, "STL algorithms and containers"),
                ("classes", Difficulty.MEDIUM, "Class-based application"),
                ("raii", Difficulty.HARD, "RAII and resource management"),
                ("exceptions", Difficulty.MEDIUM, "Exception handling"),
                ("cmake", Difficulty.HARD, "CMake project"),
                ("tests", Difficulty.HARD, "Unit testing"),
                ("broken", Difficulty.EASY, "Deliberately broken C++ compilation case"),
            ],
        )
    )

    dataset.extend(
        _make_cases_for_profile(
            "java",
            "Main.java",
            {"Main.java": "public class Main { public static void main(String[] args) { System.out.println(\"ok\"); } }\n"},
            {"Main.java": "public class Main { public static void main(String[] args) { }\n"},
            [
                ("basic", Difficulty.EASY, "Basic Java application"),
                ("packages", Difficulty.MEDIUM, "Package-based project"),
                ("multiclass", Difficulty.MEDIUM, "Multiple classes"),
                ("maven", Difficulty.HARD, "Maven project"),
                ("gradle", Difficulty.HARD, "Gradle project"),
                ("generics", Difficulty.MEDIUM, "Collections and generics"),
                ("file-io", Difficulty.MEDIUM, "File operations"),
                ("exceptions", Difficulty.MEDIUM, "Exception handling"),
                ("junit", Difficulty.HARD, "JUnit tests"),
                ("broken", Difficulty.EASY, "Deliberately broken Java compilation case"),
            ],
        )
    )

    dataset.extend(
        _make_cases_for_profile(
            "python",
            "main.py",
            {"main.py": "def add(a: int, b: int) -> int:\n    return a + b\n"},
            {"main.py": "def broken(:\n    pass\n"},
            [
                ("basic", Difficulty.EASY, "Basic Python application"),
                ("package", Difficulty.MEDIUM, "Multi-module package"),
                ("cli", Difficulty.MEDIUM, "CLI application"),
                ("file-io", Difficulty.MEDIUM, "File processing"),
                ("transform", Difficulty.EASY, "Data transformation"),
                ("validation", Difficulty.MEDIUM, "Input validation"),
                ("exceptions", Difficulty.MEDIUM, "Exception handling"),
                ("deps", Difficulty.HARD, "Dependency-based project"),
                ("pytest", Difficulty.HARD, "Pytest suite"),
                ("broken", Difficulty.EASY, "Deliberately broken Python syntax case"),
            ],
        )
    )

    dataset.extend(
        _make_cases_for_profile(
            "html_css",
            "index.html",
            {
                "index.html": "<!doctype html><html><body><h1>Devora</h1></body></html>",
                "style.css": "body { margin: 0; }",
            },
            {
                "index.html": '<html><body><script src="missing.js"></script></body></html>',
                "style.css": "body { margin: 0; ",
            },
            [
                ("semantic", Difficulty.EASY, "Basic semantic HTML page"),
                ("responsive", Difficulty.MEDIUM, "Responsive layout"),
                ("multipage", Difficulty.MEDIUM, "Multi-page static website"),
                ("forms", Difficulty.MEDIUM, "Forms and accessibility"),
                ("grid", Difficulty.MEDIUM, "CSS Grid layout"),
                ("flexbox", Difficulty.EASY, "Flexbox layout"),
                ("assets", Difficulty.MEDIUM, "Local asset references"),
                ("cards", Difficulty.EASY, "Card components"),
                ("landing", Difficulty.HARD, "Full landing page"),
                ("broken", Difficulty.EASY, "Broken asset and invalid CSS case"),
            ],
        )
    )

    dataset.extend(
        _make_cases_for_profile(
            "javascript",
            "index.js",
            {"package.json": '{"name":"js-app","version":"1.0.0"}', "index.js": "console.log('ok');\n"},
            {"package.json": "{invalid json", "index.js": "console.log('ok');\n"},
            [
                ("basic", Difficulty.EASY, "Basic Node.js application"),
                ("esm", Difficulty.MEDIUM, "ES modules"),
                ("cjs", Difficulty.EASY, "CommonJS project"),
                ("async", Difficulty.MEDIUM, "Async operations"),
                ("fs", Difficulty.MEDIUM, "File operations"),
                ("deps", Difficulty.HARD, "Dependency-based project"),
                ("scripts", Difficulty.MEDIUM, "npm scripts"),
                ("tests", Difficulty.HARD, "Unit testing"),
                ("errors", Difficulty.MEDIUM, "Error handling"),
                ("broken", Difficulty.EASY, "Deliberately broken package.json case"),
            ],
        )
    )

    dataset.extend(
        _make_cases_for_profile(
            "typescript",
            "src/index.ts",
            {
                "package.json": '{"name":"ts-app","devDependencies":{"typescript":"^5.0.0"}}',
                "tsconfig.json": '{"compilerOptions":{"strict":true}}',
                "src/index.ts": "export const add = (a: number, b: number): number => a + b;\n",
            },
            {
                "package.json": '{"name":"ts-app"}',
                "tsconfig.json": "{bad-json",
                "src/index.ts": "export const x: number = 'bad';\n",
            },
            [
                ("strict", Difficulty.EASY, "Strict TypeScript project"),
                ("interfaces", Difficulty.EASY, "Interface and type definitions"),
                ("generics", Difficulty.MEDIUM, "Generic functions"),
                ("modules", Difficulty.MEDIUM, "Multiple modules"),
                ("node", Difficulty.MEDIUM, "Node.js execution"),
                ("tsconfig", Difficulty.MEDIUM, "tsconfig configuration"),
                ("narrowing", Difficulty.HARD, "Type inference and narrowing"),
                ("resolution", Difficulty.HARD, "Module resolution"),
                ("tests", Difficulty.HARD, "Unit tests"),
                ("broken", Difficulty.EASY, "Deliberately broken tsconfig case"),
            ],
        )
    )

    dataset.extend(
        _make_cases_for_profile(
            "react",
            "src/App.jsx",
            {
                "package.json": '{"name":"react-app","dependencies":{"react":"^18.3.0","react-dom":"^18.3.0"}}',
                "index.html": "<!doctype html><html><body><div id='root'></div></body></html>",
                "src/App.jsx": "export default function App(){ return <h1>Hello</h1>; }\n",
            },
            {
                "package.json": '{"name":"react-app"}',
                "src/App.jsx": "export default function App(){ return <h1>Broken; }\n",
            },
            [
                ("vite", Difficulty.EASY, "Vite React application"),
                ("composition", Difficulty.MEDIUM, "Component composition"),
                ("state", Difficulty.MEDIUM, "State management"),
                ("forms", Difficulty.MEDIUM, "Form validation"),
                ("api", Difficulty.HARD, "API integration"),
                ("testing", Difficulty.HARD, "Component testing"),
                ("a11y", Difficulty.MEDIUM, "Accessibility checks"),
                ("build", Difficulty.MEDIUM, "Production build"),
                ("interactive", Difficulty.HARD, "Browser interaction"),
                ("broken", Difficulty.EASY, "Deliberately broken React case missing index.html"),
            ],
        )
    )

    dataset.extend(
        _make_cases_for_profile(
            "nextjs",
            "app/page.tsx",
            {
                "package.json": '{"name":"next-app","dependencies":{"next":"15.0.0","react":"^18.3.0"}}',
                "next.config.mjs": "export default {};\n",
                "app/page.tsx": "export default function Page(){ return <main>Next.js</main>; }\n",
            },
            {
                "next.config.mjs": "export default {};\n",
                "app/page.tsx": "export default function Page(){ return <main>Broken</main>; }\n",
            },
            [
                ("app-js", Difficulty.EASY, "App Router JavaScript project"),
                ("app-ts", Difficulty.MEDIUM, "App Router TypeScript project"),
                ("pages", Difficulty.MEDIUM, "Pages Router project"),
                ("rsc", Difficulty.HARD, "Server components"),
                ("client", Difficulty.MEDIUM, "Client components"),
                ("dynamic", Difficulty.HARD, "Dynamic routes"),
                ("forms", Difficulty.MEDIUM, "Form submission"),
                ("fetch", Difficulty.HARD, "Data fetching"),
                ("prod", Difficulty.HARD, "Production build and server startup"),
                ("broken", Difficulty.EASY, "Deliberately broken Next.js case missing package.json"),
            ],
        )
    )

    return dataset


BENCHMARK_DATASET: List[BenchmarkCase] = build_benchmark_dataset()
