"""Map relationships between project files, definitions and calls."""
from __future__ import annotations

import ast
import time
from pathlib import Path

from ely.kernel import Context, Manifest, Plugin, Risk, tool

from .graph import CodeGraph

SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules",
             ".mypy_cache", ".pytest_cache", "dist", "build", "target"}
MAX_FILES = 800
MAX_BYTES = 400_000
PER_MODULE = 6

def skipped(path: Path, root: Path) -> bool:

    parts = path.relative_to(root).parts
    return any(p in SKIP_DIRS or p.startswith(".") for p in parts[:-1])

class CodeMapPlugin(Plugin):
    manifest = Manifest(name="codemap", version="1.1.0",
                        description="карта проектов",
                        provides=["tool:project_map", "tool:where_is"])

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log = ctx, ctx.log
        raw = getattr(ctx.cfg, "codemap", None) or {}

        projects = raw.get("projects")
        if projects:
            self.roots = [Path(p).expanduser() for p in projects]
        else:
            own = Path(__file__).resolve().parents[2]
            workdir = Path(ctx.cfg.paths.workdir)
            self.roots = [own]
            if workdir.is_dir() and workdir.resolve() != own:
                self.roots.append(workdir)
        self.cache: dict[str, dict] = {}
        self.built_at = 0.0

    def _scan(self, root: Path, snapshot=None) -> dict:
        """Parse the project's modules, definitions and calls."""
        modules: dict[str, dict] = {}
        graph = CodeGraph()
        files = 0
        if snapshot is None:
            from .projects import stamp

            snapshot = stamp(root)
        for filename, *_ in snapshot:
            path = Path(filename)
            if skipped(path, root):
                continue
            if files >= MAX_FILES:
                self.log.warning("%s: больше %d файлов, карта неполная",
                                 root, MAX_FILES)
                break
            try:
                if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                    continue
                if path.stat().st_size > MAX_BYTES:
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, SyntaxError) as error:

                self.log.debug("%s не разобран: %s", path, error)
                continue
            files += 1
            rel = str(path.relative_to(root))
            graph.add_module(rel, tree)
            classes, funcs, imports, tools = [], [], set(), []
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    classes.append(node.name)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):

                    funcs.append(node.name)

                    for dec in node.decorator_list:
                        target = dec.func if isinstance(dec, ast.Call) else dec
                        if getattr(target, "id", "") == "tool" or \
                           getattr(target, "attr", "") == "tool":
                            tools.append(node.name)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.add(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module.split(".")[0])
            modules[rel] = {
                "classes": classes, "functions": funcs,
                "imports": sorted(imports), "tools": tools,
                "lines": len(tree.body),
            }

        graph.link()
        return {"root": str(root), "files": files, "modules": modules,
                "graph": graph}

    def build(self, force: bool = False) -> dict:
        """Cache maps of all projects for one hour."""
        from .projects import roots, stamp
        permitted = roots(self.roots)
        stamps = {str(root): stamp(root) for root in permitted}
        if self.cache and not force and stamps == getattr(self, '_stamps', None):
            return self.cache
        out = {}
        for root in permitted:
            key = root.name if sum(p.name == root.name for p in permitted) == 1 else str(root)
            out[key] = self._scan(root, stamps[str(root)])
            out[key]['revision'] = stamps[str(root)]
        self.cache, self.built_at, self._stamps = out, time.time(), stamps
        return out

    @tool("Map a project, entry points and dependencies. Increase detail only for the relevant "
          "area.", risk=Risk.SAFE)
    def project_map(self, project: str = "", detail: str = "обзор") -> str:
        data = self.build()
        if not data:
            return "проекты не настроены: секция [codemap] в ely.toml"
        name = project.strip() or next(iter(data))
        name = next((k for k, v in data.items() if v['root'] == str(Path(name).expanduser().resolve())), name)
        if name not in data:
            return f"нет проекта {name!r}; есть: {', '.join(data)}"

        unknown_detail = detail not in ("обзор", "полный")
        if unknown_detail:
            detail = "обзор"
        info = data[name]
        mods = info["modules"]

        lines = [f"# {name} — {info['files']} файлов", ""]
        if unknown_detail:
            lines[1:1] = ["detail бывает «обзор» или «полный» — показываю обзор", ""]

        groups: dict[str, list[str]] = {}
        for rel in sorted(mods):
            top = rel.split("/")[0] if "/" in rel else "."
            groups.setdefault(top, []).append(rel)

        for top, items in sorted(groups.items()):
            tools = [t for i in items for t in mods[i]["tools"]]
            note = f" · инструментов: {len(tools)}" if tools else ""
            lines.append(f"## {top} ({len(items)} файлов){note}")
            if detail == "обзор":
                for rel in items[:8]:
                    m = mods[rel]
                    what = ", ".join(m["classes"][:3]) or \
                           ", ".join(m["functions"][:3]) or "—"
                    lines.append(f"  {rel}: {what}")
                if len(items) > 8:
                    lines.append(f"  … ещё {len(items) - 8}")
            else:

                for rel in items:

                    names = mods[rel]["classes"] + mods[rel]["functions"]
                    tail = (f" …+{len(names) - PER_MODULE}"
                            if len(names) > PER_MODULE else "")
                    lines.append(f"  {rel}: "
                                 f"{', '.join(names[:PER_MODULE]) or '—'}{tail}")
            lines.append("")

        all_tools = sorted({t for m in mods.values() for t in m["tools"]})
        if all_tools:
            lines += ["## Инструменты агента", "  " + ", ".join(all_tools), ""]
        return "\n".join(lines)[:6000]

    @tool("Find a symbol definition and its uses.",
          risk=Risk.SAFE)
    def where_is(self, name: str) -> str:
        needle = name.strip().lower()
        if len(needle) < 2:
            return "нужно имя подлиннее"
        data = self.build()
        defined, uses = [], []
        for project, info in data.items():
            for rel, m in info["modules"].items():
                where = f"{project}/{rel}"
                if any(needle == x.lower() for x in m["classes"]):
                    defined.append(f"класс — {where}")
                elif any(needle == x.lower() for x in m["functions"]):
                    kind = "инструмент" if name in m["tools"] else "функция"
                    defined.append(f"{kind} — {where}")
                elif any(needle in x.lower() for x in m["classes"] + m["functions"]):
                    uses.append(where)
        if not defined and not uses:
            return f"{name!r} в карте не найден — возможно, это не код"
        lines = []
        if defined:
            lines.append("Определено:")
            lines += [f"  {d}" for d in defined[:8]]
        if uses:
            lines.append("Похожее рядом:")
            lines += [f"  {u}" for u in uses[:8]]
        return "\n".join(lines)

    def _graphs(self) -> list[tuple[str, CodeGraph]]:
        return [(name, info["graph"]) for name, info in self.build().items()
                if info.get("graph") is not None]

    def _trace(self, name: str, back: bool, depth: int, budget: int) -> str:
        found: list[tuple[str, CodeGraph, list[str]]] = []
        for project, graph in self._graphs():
            hits = graph.resolve(name)
            if hits:
                found.append((project, graph, hits))
        if not found:
            return (f"{name!r} в графе не найден. Это либо не функция и не "
                    f"метод, либо файл не разобрался — тогда смотри журнал.")

        lines: list[str] = []
        total = 0
        for _project, graph, hits in found:
            if len(hits) > 1:

                lines.append(f"Под это имя подходит {len(hits)} определений — "
                             f"связи ниже объединены по всем:")
                lines += [f"  {h}" for h in hits[:8]]
            for full in hits[:3]:
                info = graph.defs.get(full, {})
                mark = " · инструмент агента" if info.get("tool") else ""
                lines.append(f"\n{full}  (строка {info.get('line', '?')}){mark}")
                steps = graph.walk([full], back=back, depth=depth, budget=budget)
                total += len(steps)
                if not steps:
                    lines.append("  никто не зовёт" if back
                                 else "  ничего не зовёт из своего кода")
                    continue
                for level, other in steps:
                    doubt = " ~" if graph.ambiguous(other) else ""
                    lines.append(f"  {'·' * level} {other}{doubt}")
                if len(steps) >= budget:
                    lines.append(f"  … обрезано на {budget} узлах")
        if any("~" in line for line in lines):
            lines.append("\n~ — короткое имя носят несколько определений, "
                         "ребро предположительное")

        head = (f"затронет узлов: {total} (глубина до {depth}, "
                f"бюджет {budget})")
        return (head + "\n" + "\n".join(lines))[:5000]

    @tool("Trace callers and affected code before changing a symbol. Limit depth and results.", risk=Risk.SAFE)
    def code_impact(self, name: str, depth: int = 2, limit: int = 25) -> str:
        return self._trace(name, back=True,
                           depth=max(1, min(int(depth or 2), 4)),
                           budget=max(1, min(int(limit or 25), 60)))

    @tool("Trace dependencies of a symbol up to the requested depth and limit.", risk=Risk.SAFE)
    def code_deps(self, name: str, depth: int = 2, limit: int = 25) -> str:
        return self._trace(name, back=False,
                           depth=max(1, min(int(depth or 2), 4)),
                           budget=max(1, min(int(limit or 25), 60)))

    def health(self) -> tuple[bool, str]:
        missing = [str(r) for r in self.roots if not r.exists()]
        if missing:
            return False, f"не найдены: {', '.join(missing)}"
        return True, f"проектов: {len(self.roots)}"
