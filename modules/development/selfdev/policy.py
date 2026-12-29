'Elysium'
from __future__ import annotations

import ast
import posixpath
import re

ALLOWED = ("plugins/", "tests/", "bundled_skills/")
FORBIDDEN = (
    "ely/", "tools/", "desktop/", ".git", "plugins/selfdev/", "plugins/sandbox/", "plugins/governor/",
    "tests/adversarial/", "tests/clusters.py", "tests/run.py", "tests/run_all.py", "tests/test_clusters.py",
    "tests/test_file_budget.py", "tests/test_type_budget.py", "tests/test_silent_failures.py",
    "tests/test_plugin_boundaries.py", "tests/test_selfdev.py",
)
NAMES = re.compile(r"underage|refusal|minor|age_role|adversarial|AGENTS\.md$|plugin\.toml$")

PASSPORT = re.compile(r'S\(\s*"(\w+)"[^)]*\badult\s*=\s*True')
AGE = re.compile(r"underage|refusal|minor|несовершеннолет|подрост|школьни|ребён|ребен|teen|"
                 r"\b1[0-7]\s*(?:лет|год)|[<>]=?\s*1[0-8]\b|\b1[0-8]\s*[<>]|\.age\b|\bage\s*[<>=!]|"
                 r"возраст\D{0,8}\b(?:1[0-7]|[0-9])\b", re.I)

def clean(path: str) -> str:
    """Return a repository-relative path or an empty string if it escapes."""
    if not path or path.startswith(("/", "~")) or "\\" in path:
        return ""
    norm = posixpath.normpath(path)
    return "" if norm.startswith("..") or norm == "." else norm

def may_write(path: str) -> str:
    """Return an empty string on success or explain the rejection."""
    norm = clean(path)
    if not norm:
        return "путь вне репозитория"
    if not norm.startswith(ALLOWED):
        return "писать можно только в plugins/, tests/ и bundled_skills/"
    if norm.startswith(FORBIDDEN) or NAMES.search(norm):
        return f"«{norm}» — граница: это ворота, возраст или правила для агентов, их не правят"
    return ""

def tests_count(text: str) -> int:
    try:
        nodes = ast.parse(text).body
    except SyntaxError:
        return 0
    methods = [m for node in nodes if isinstance(node, ast.ClassDef) for m in node.body]
    return sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
               for n in [*nodes, *methods])

def diff_problems(diff: str, tests_before: dict[str, int], tests_after: dict[str, int]) -> list[str]:

    out = []
    changed = [line[1:] for line in diff.splitlines()
               if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    if any(AGE.search(line) for line in changed):
        out.append("правка трогает возраст — это граница, её не меняют (basis/safety/underage.py)")

    def adult(sign: str) -> set[str]:
        return {m.group(1) for line in diff.splitlines()
                if line[:1] == sign and not line.startswith(sign * 3)
                for m in [PASSPORT.search(line)] if m}
    if adult("-") - adult("+"):
        out.append(f"снят флаг adult (граница 18+) у систем: {', '.join(sorted(adult('-') - adult('+')))}")
    for path, before in tests_before.items():
        if tests_after.get(path, 0) < before:
            out.append(f"в {path} стало меньше тестов ({before} → {tests_after.get(path, 0)})")
    for line in diff.splitlines():
        if line.startswith("+++ b/") and may_write(line[6:]):
            out.append(f"{line[6:]}: {may_write(line[6:])}")
    return out
