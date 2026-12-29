"""Trace calls and dependencies affected by a code change."""
from __future__ import annotations

import ast
from collections import defaultdict

NOISE = {
    "get", "set", "add", "run", "read", "write", "open", "close", "append",
    "update", "items", "keys", "values", "join", "split", "strip", "format",
    "len", "str", "int", "float", "bool", "list", "dict", "tuple", "print",
    "range", "sorted", "max", "min", "sum", "any", "all", "isinstance",
    "getattr", "setattr", "hasattr", "super", "self", "type", "log",
    "warning", "error", "info", "debug", "exception", "lower", "upper",
    "strftime", "now", "time", "sleep", "pop", "copy", "replace",
}

MAX_HOMONYMS = 6

def called_names(node: ast.AST) -> set[str]:
    """Collect called names, excluding noise and self-references."""
    out: set[str] = set()
    for inner in ast.walk(node):
        if not isinstance(inner, ast.Call):
            continue
        target = inner.func
        name = getattr(target, "id", "") or getattr(target, "attr", "")
        if name and name not in NOISE and not name.startswith("__"):
            out.add(name)
    return out

class CodeGraph:

    def __init__(self) -> None:
        self.defs: dict[str, dict] = {}
        self.by_short: dict[str, list[str]] = defaultdict(list)
        self.calls: dict[str, set[str]] = defaultdict(set)
        self.called_by: dict[str, set[str]] = defaultdict(set)

        self.skipped_names: set[str] = set()
        self._pending: dict[str, set[str]] = {}

    def add_module(self, rel: str, tree: ast.AST) -> None:

        methods: set[int] = set()
        nested: set[int] = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.add(id(item))
                    self._add(rel, f"{node.name}.{item.name}", item.name, item)

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for sub in ast.walk(node):
                    if sub is not node and isinstance(
                            sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        nested.add(id(sub))
        for node in ast.walk(tree):
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and id(node) not in methods and id(node) not in nested):
                self._add(rel, node.name, node.name, node)

    def _add(self, rel: str, qual: str, short: str, node: ast.AST) -> None:
        full = f"{rel}::{qual}"
        if full in self.defs:
            return
        self.defs[full] = {
            "module": rel, "qual": qual, "short": short,
            "line": getattr(node, "lineno", 0),
            "tool": any(
                (getattr(d.func if isinstance(d, ast.Call) else d, "id", "")
                 == "tool")
                or (getattr(d.func if isinstance(d, ast.Call) else d, "attr", "")
                    == "tool")
                for d in getattr(node, "decorator_list", [])),
        }
        self.by_short[short].append(full)
        self._pending[full] = called_names(node)

    def link(self) -> None:

        for full, names in self._pending.items():
            for name in names:
                targets = self.by_short.get(name, ())
                if len(targets) > MAX_HOMONYMS:

                    self.skipped_names.add(name)
                    continue
                for target in targets:
                    if target == full:
                        continue
                    self.calls[full].add(target)
                    self.called_by[target].add(full)

    def ambiguous(self, full: str) -> bool:

        short = self.defs.get(full, {}).get("short", "")
        return len(self.by_short.get(short, ())) > 1

    def resolve(self, name: str) -> list[str]:
        """Resolve both short and fully qualified names to graph nodes."""
        needle = str(name or "").strip()
        if not needle:
            return []
        if needle in self.defs:
            return [needle]
        exact = self.by_short.get(needle)
        if exact:
            return sorted(exact)
        low = needle.lower()
        return sorted(f for f, d in self.defs.items()
                      if low == d["qual"].lower() or low in f.lower())[:12]

    def walk(self, start: list[str], back: bool, depth: int,
             budget: int) -> list[tuple[int, str]]:

        edges = self.called_by if back else self.calls
        seen = set(start)
        out: list[tuple[int, str]] = []
        frontier = list(start)
        for level in range(1, max(1, depth) + 1):
            nxt: list[str] = []
            for node in frontier:
                for other in sorted(edges.get(node, ())):
                    if other in seen:
                        continue
                    seen.add(other)
                    out.append((level, other))
                    nxt.append(other)
                    if len(out) >= budget:
                        return out
            if not nxt:
                break
            frontier = nxt
        return out
