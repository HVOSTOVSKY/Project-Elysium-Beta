"""Split a Python class by a JSON plan with validation and rollback."""

from __future__ import annotations

import ast
import json
import keyword
import os
import shutil
import sys
import tempfile
from pathlib import Path


def members_of(cls: ast.ClassDef) -> list[tuple[str, ast.stmt]]:
    out = []
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append((node.name, node))
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            out.append((node.targets[0].id, node))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.append((node.target.id, node))
    return out


def names_of(node: ast.stmt) -> list[str]:
    """List names introduced by a module-level statement."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    targets = (
        node.targets
        if isinstance(node, ast.Assign)
        else [node.target]
        if isinstance(node, ast.AnnAssign)
        else []
    )
    return [x.id for t in targets for x in ast.walk(t) if isinstance(x, ast.Name)]


def _write(source: Path, original: str, updated: str, outputs: dict[Path, str]) -> None:
    if source.is_symlink():
        raise ValueError("Нужен сам исходный файл, а не ссылка")
    for path, code in [*outputs.items(), (source, updated)]:
        compile(code, str(path), "exec", dont_inherit=True)
    with tempfile.TemporaryDirectory(dir=source.parent) as folder:
        staged = Path(folder) / "source"
        staged.write_text(updated, encoding="utf-8")
        shutil.copymode(source, staged)
        created = []
        try:
            for path, code in outputs.items():
                with path.open("x", encoding="utf-8") as stream:
                    created.append((path, os.fstat(stream.fileno())))
                    stream.write(code)
            if source.read_text(encoding="utf-8") != original:
                raise ValueError("Исходный файл изменён во время разделения")
            staged.replace(source)
        except BaseException:
            for path, info in created:
                if path.exists() and os.path.samestat(path.lstat(), info):
                    path.rename(Path(folder) / path.name)
            raise


def _prepare(plan: dict, source: Path) -> None:
    units = plan["mixins"]
    if not units:
        raise ValueError("Не указаны примеси")
    modules = [unit["module"] for unit in units]
    if plan.get("texts"):
        modules.append(plan["texts"]["module"])
    classes = [unit["class"] for unit in units]
    for group in (modules, classes + [plan["class"]]):
        if len(group) != len(set(group)) or any(
            not name.isidentifier() or keyword.iskeyword(name) for name in group
        ):
            raise ValueError("Нужны уникальные имена классов и модулей")
    for name in modules:
        path = source.parent / f"{name}.py"
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)


def _member(node: ast.stmt, lines: list[str], start: int, old: str, new: str) -> str:
    block = lines[start - 1 : node.end_lineno]
    refs = [
        (n.value.lineno - start, n.value.col_offset, n.value.end_col_offset)
        for n in ast.walk(node)
        if isinstance(n, ast.Attribute)
        and isinstance(n.value, ast.Name)
        and n.value.id == old
    ]
    for i, left, right in sorted(refs, reverse=True):
        line = block[i].encode()
        block[i] = (line[:left] + new.encode() + line[right:]).decode()
    return "".join(block)


def main() -> int:
    plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    source = Path(plan["source"])
    _prepare(plan, source)
    outputs: dict[Path, str] = {}
    text = source.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    cls = next(
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == plan["class"]
    )
    first = min([cls.lineno, *(d.lineno for d in cls.decorator_list)])
    imports = [
        n
        for n in tree.body
        if isinstance(n, (ast.Import, ast.ImportFrom)) and n.lineno < cls.lineno
    ]
    import_text = "".join(
        "".join(lines[n.lineno - 1 : n.end_lineno])
        for n in imports
        if not (isinstance(n, ast.ImportFrom) and n.module == "__future__")
    )
    package = source.parent
    level_names: list[str] = []
    end_of_class = len(lines)

    texts = plan.get("texts")
    if texts:
        body = [
            n
            for n in tree.body
            if n.lineno < cls.lineno
            and not isinstance(n, (ast.Import, ast.ImportFrom))
            and not (isinstance(n, ast.Expr) and n is tree.body[0])
        ]
        doc_end = tree.body[0].end_lineno if ast.get_docstring(tree) is not None else 0
        last_import = max((n.end_lineno for n in imports), default=doc_end)
        cut_from = max(last_import + 1, 1)
        chunk = "".join(lines[cut_from - 1 : first - 1])

        after = (
            [n for n in tree.body if n.lineno > cls.end_lineno]
            if texts.get("after")
            else []
        )
        if after:
            chunk += "\n\n" + "".join(lines[cls.end_lineno :]).strip() + "\n"
            end_of_class = cls.end_lineno
        for n in body + after:
            level_names += names_of(n)
        outputs[package / f"{texts['module']}.py"] = (
            f'"""{texts["doc"]}"""\n\nfrom __future__ import annotations\n\n'
            f"{import_text}\n{chunk.strip()}\n"
        )

        export = texts.get("export", [])
        reexport = (
            f"from .{texts['module']} import (\n"
            + "".join(f"    {n},\n" for n in level_names)
            + ")\n\n"
            + (f"__all__ = {sorted(export + [plan['class']])!r}\n" if export else "")
            + "\n\n"
        )
    else:
        cut_from = first
        reexport = ""

    members = members_of(cls)
    ends = {}
    nodes = dict(members)
    if len(nodes) != len(members):
        raise ValueError("В классе несколько определений одного имени")
    by_node = {node: name for name, node in members}
    previous_end = cls.lineno
    for stmt in cls.body:
        start = min(
            [stmt.lineno, *(d.lineno for d in getattr(stmt, "decorator_list", ()))]
        )
        if start <= previous_end:
            raise ValueError("Разнеси инструкции класса по разным строкам")
        if stmt in by_node:
            while start > previous_end + 1 and (
                not lines[start - 2].strip()
                or lines[start - 2].lstrip().startswith("#")
            ):
                start -= 1
            ends[by_node[stmt]] = (start, stmt.end_lineno)
        previous_end = stmt.end_lineno
    taken: set[str] = set()
    bases = []
    for mix in plan["mixins"]:
        chunks = []
        source_import = ""
        for name in mix["members"]:
            if name not in ends:
                raise SystemExit(f"нет члена {name} в {plan['class']}")
            if name in taken:
                raise ValueError(f"Повторный перенос {name}")
            start, _ = ends[name]
            replacement = mix["class"]
            if any(
                isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name)
                and n.value.id == cls.name
                and n.attr not in mix["members"]
                for n in ast.walk(nodes[name])
            ):
                source_import = f"from . import {source.stem} as _split_source\n"
                replacement = f"_split_source.{cls.name}"
            chunks.append(_member(nodes[name], lines, start, cls.name, replacement))
            taken.add(name)
        level = (
            f"from .{texts['module']} import (\n"
            + "".join(f"    {n},\n" for n in level_names)
            + ")\n"
            if texts
            else ""
        )

        body = "".join(chunks).rstrip() + "\n"
        outputs[package / f"{mix['module']}.py"] = (
            f'"""{mix["doc"]}"""\n\nfrom __future__ import annotations\n\n'
            f"{import_text}{level}{source_import}\n\nclass {mix['class']}:\n{body}"
        )
        bases.append((mix["module"], mix["class"]))

    omitted = {i for name in taken for i in range(ends[name][0], ends[name][1] + 1)}
    keep: list[str] = []
    empty = len(cls.body) == len(taken)
    for i, line in enumerate(lines[cls.lineno - 1 : end_of_class], start=cls.lineno):
        if i not in omitted:
            keep.append(line)
        elif empty:
            keep.append('    """Реализация в примесях."""\n')
            empty = False
    names = ", ".join(b for _m, b in bases)
    if "(" in keep[0].split("#", 1)[0]:
        keep[0] = keep[0].replace("(", f"({names}, ", 1)
    else:
        keep[0] = keep[0].replace(":", f"({names}):", 1)
    mixin_imports = "".join(f"from .{m} import {c}\n" for m, c in bases)
    before = "".join(lines[: cut_from - 1]).rstrip() + "\n"
    decorators = "".join(lines[first - 1 : cls.lineno - 1])
    _write(
        source,
        text,
        before + mixin_imports + reexport + decorators + "".join(keep),
        outputs,
    )
    print(f"{source}: вынесено {len(taken)} членов в {len(bases)} модуля(ей)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
