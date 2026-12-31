'Elysium'
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any

SKIP = {".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".ruff_cache",
        ".pytest_cache", "dist", "build"}
MAX_FILE = 2 * 2**20
LANG = {".py": "python", ".js": "js", ".mjs": "js", ".ts": "js", ".css": "css", ".html": "html",
        ".toml": "toml", ".json": "json", ".md": "md", ".sh": "sh", ".txt": "text", ".yml": "yaml",
        ".yaml": "yaml", ".c": "c", ".h": "c", ".rs": "rust"}

def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]

from .workshop_actions import WorkshopActions


class WorkshopMixin(WorkshopActions):
    ctx: Any
    role: str
    app: Any
    log: Any

    def ide_roots(self) -> list[Path]:
        cfg = self.ctx.cfg
        extra = (getattr(cfg, "local_web", None) or {}).get("ide_roots") or []
        roots = [Path(cfg.paths.workdir), self.ctx.home / "sandbox",
                 *(Path(str(x)).expanduser() for x in extra)]
        from ely.core.source_version import worktree_roots
        return worktree_roots(roots)

    def _inside(self, raw: str, must_exist: bool = True) -> Path:
        path = Path(str(raw or "")).expanduser()
        real = path.resolve() if path.exists() or must_exist else path.parent.resolve() / path.name
        if not any(real == r or r in real.parents for r in self.ide_roots()):
            raise ValueError("вне рабочих каталогов IDE")
        if must_exist and not real.exists():
            raise ValueError("нет такого файла")
        return real

    def _root_of(self, path: Path) -> Path:
        return max((r for r in self.ide_roots() if path == r or r in path.parents), key=lambda r: len(r.parts))

    def ide_tree(self, path: str = "") -> dict:
        if not path:
            return {"path": "", "entries": [{"name": r.name, "path": str(r), "dir": True, "root": True}
                                            for r in self.ide_roots()]}
        base = self._inside(path)
        entries = []
        for item in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if item.name in SKIP or item.name.endswith((".pyc", ".pyo")):
                continue
            entries.append({"name": item.name, "path": str(item), "dir": item.is_dir(),
                            "size": item.stat().st_size if item.is_file() else 0})
        return {"path": str(base), "entries": entries[:800]}

    def ide_file(self, path: str) -> dict:
        real = self._inside(path)
        if real.is_dir():
            raise ValueError("это каталог")
        if real.stat().st_size > MAX_FILE:
            raise ValueError("файл больше 2 МБ — не для этого редактора")
        try:
            text = real.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise ValueError("не текст (бинарный файл)") from None
        from ely.core.source_version import revision
        return {"path": str(real), "text": text, "hash": _hash(text), 'revision': revision(self._root_of(real)),
                "lang": LANG.get(real.suffix.lower(), "text"), "root": str(self._root_of(real))}

    def ide_save(self, data: dict) -> dict:
        real = self._inside(str(data.get("path") or ""), must_exist=False)
        text = str(data.get("text") or "")
        if real.exists():
            current = real.read_text(encoding="utf-8")
            if data.get("hash") and _hash(current) != data["hash"]:

                return {"saved": False, "conflict": True, "hash": _hash(current),
                        "result": "файл изменили снаружи — открой заново или сохрани поверх"}
        elif not data.get("create"):
            raise ValueError("файла нет — создай его кнопкой «Новый файл»")
        real.parent.mkdir(parents=True, exist_ok=True)
        tmp = real.with_name(f".{real.name}.ide-tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(real)
        return {"saved": True, "hash": _hash(text), "result": f"сохранено: {real.name}"}

    def _run(self, argv: list[str], cwd: Path, timeout: int = 120) -> dict:
        try:
            done = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"ok": False, "output": f"дольше {timeout} с — остановлено"}
        except OSError as error:
            return {"ok": False, "output": f"не запустилось: {error}"}
        out = (done.stdout + ("\n" + done.stderr if done.stderr.strip() else "")).strip()
        return {"ok": done.returncode == 0, "output": out[-20000:] or "чисто"}

    def ide_check(self, data: dict) -> dict:
        from .code_checks import check
        real = self._inside(str(data.get("path") or ""))
        return check(real, self._root_of(real))

    def ide_test(self, data: dict) -> dict:
        real = self._inside(str(data.get('path') or ''))
        if not real.name.startswith('test_') or real.suffix != '.py':
            raise ValueError('нужен файл test_*.py')
        return self._source_test(real, self._root_of(real))

    def ide_git(self, root: str) -> dict:
        base = self._inside(root)
        if not (base / ".git").exists():
            return {"git": False}
        def g(*args: str) -> str:
            try:
                return subprocess.run(["git", *args], cwd=str(base), capture_output=True, text=True,
                                      timeout=30).stdout
            except (OSError, subprocess.TimeoutExpired):
                return ""
        status = [{"code": line[:2], "path": line[3:]} for line in
                  g("status", "--porcelain").splitlines() if line.strip()]
        from ely.core.source_version import revision
        return {"git": True, "revision": revision(base), "branch": g("branch", "--show-current").strip(), "status": status,
                "log": g("log", "-8", "--format=%h %ad %s", "--date=format:%d.%m %H:%M").splitlines()}

    def ide_diff(self, path: str) -> dict:
        real = self._inside(path)
        root = self._root_of(real)
        args = ["git", "diff", "HEAD", "--no-color"] + ([] if real.is_dir() else ["--", str(real)])
        got = self._run(args, root if real.is_dir() else real.parent, timeout=60)
        return {"diff": got["output"][:200000]}

    def _plug(self, name: str):
        entry = self.app.registry.plugins.get(name) if getattr(self, "app", None) else None
        plug = getattr(entry, "instance", None) if entry else None
        if plug is None:
            raise ValueError(f"плагин {name} не поднят")
        return plug

    def plugin_catalog(self) -> dict:
        from .catalog import plugin_catalog
        if self.role != "admin":
            raise ValueError("Каталог плагинов доступен только хозяину")
        return plugin_catalog(self.app.registry)

    def _launcher_available(self, key=""):
        import os
        import sys

        if os.environ.get("ELY_GAMESMITH_ROOT"):
            return True
        if sys.platform != "linux" or key.startswith("steam:"):
            return False
        entry = self.app.registry.plugins.get("desktop")
        return bool(entry and getattr(entry.instance, "enabled", False)
                    and (self.app.cfg.paths.home / "plugins/gamesmith/app/gamesmith/cli.py").is_file())

    def gamesmith_panel(self, view: str, query: str) -> dict:
        if self.role != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        if not self._launcher_available(query if view == "detail" else "") and view in {"cards", "library", "detail"}:
            return self._plug("gamesmith").panel(view, query)
        return self._plug("desktop").game_panel(view, query)

    def gamesmith_hint(self, data: dict) -> dict:

        if self.role != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return self._plug("desktop").game_hint(data)

    def selfdev_panel(self) -> dict:

        if self.role != "admin":
            raise ValueError("мастерская улучшений — только хозяину")
        return self._plug("selfdev").panel()

    def selfdev_action(self, data: dict) -> dict:
        """Review a proposed change, view its diff and accept or reject it."""
        if self.role != "admin":
            raise ValueError("мастерская улучшений — только хозяину")
        return self._plug("selfdev").action(data)

    def pulse_panel(self) -> dict:
        return self._plug("pulse").panel()

    def _design(self):
        entry = self.app.registry.plugins.get("design")
        return getattr(entry, "instance", None) if entry else None

    def studio_assets(self, source: str = "", limit: int = 24, offset: int = 0) -> dict:
        if self.role != "admin":
            raise ValueError("Студии доступны только владельцу")
        return self._plug("studios").assets(source, limit, offset)

    def studio_transfer(self, data: dict) -> dict:
        if self.role != "admin":
            raise ValueError("Студии доступны только владельцу")
        return self._plug("studios").transfer(str(data.get("id", "")), str(data.get("target", "")))

    def design_panel(self) -> dict:
        """List Eliza's design studio projects."""
        plug = self._design()
        return plug.panel() if plug is not None and hasattr(plug, "panel") \
            else {"projects": []}

    def design_doc(self, data: dict) -> dict:

        plug = self._design()
        if plug is None or not hasattr(plug, "docs"):
            return {"error": "плагин дизайна не загружен"}

        if data.get("action") == "assist":
            return plug.assist(self.app.llm, data)
        if data.get("action") == "look":
            return plug.look(self.app.llm, data, self._vision())
        return plug.docs.action(data)

    def imagine_api(self, data: dict) -> dict:

        entry = self.app.registry.plugins.get("imagegen")
        plug = getattr(entry, "instance", None) if entry else None
        if plug is None or not hasattr(plug, "imagine_api"):
            return {"error": "плагин картинок не загружен"}
        action = data.get("action")
        if action in ("assist_start", "assist_status"):
            # Only this authenticated workstation route owns the desktop namespace.
            fields = ("job",) if action == "assist_status" else (
                "job", "ask", "prompt", "negative", "model", "loras",
            )
            data = {"action": action, "_actor": "desktop",
                    **{key: data[key] for key in fields if key in data}}
        return plug.imagine_api(data)

    def _vision(self) -> bool:
        """Check whether the active model profile includes a vision projector."""
        registry = getattr(self.app, "registry", None)
        entry = registry.plugins.get("desktop") if registry is not None else None
        eyes = getattr(entry, "instance", None) if entry else None
        return bool(eyes is not None and hasattr(eyes, "_vision") and eyes._vision())

    def design_bytes(self, rest: str) -> tuple[bytes, str] | None:
        """Return project file bytes and media type only inside the project or its library."""
        import mimetypes
        plug = self._design()
        project, _sep, name = rest.partition("/")
        if plug is None or not hasattr(plug, "file_of"):
            return None
        target = plug.file_of(project, name or "index.html")
        if target is None:
            return None
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        return target.read_bytes(), kind

    def music_panel(self, *, projects: bool = False) -> dict:
        """Load the project shelf or the full panel with audio resources."""
        plugin = self._plug("music")
        return plugin.project_list() if projects else plugin.panel()

    def music_piece(self, piece_id: str) -> dict:
        return self._plug("music").panel_piece(piece_id)

    def music_action(self, data: dict) -> dict:
        music = self._plug("music")
        if data.get("action") == "studio_proposal":
            return music.studio_proposal(data, self.app.llm)
        return music.panel_action(data)

    def music_bytes(self, name: str) -> tuple[bytes, str] | None:
        try:
            return self._plug("music").file_bytes(name)
        except ValueError:
            return None

    def lab_panel(self) -> dict:
        return self._plug("will").lab_list()

    def will_panel(self) -> dict:
        """Show motivations, decisions, intentions and entries in the memory journal."""
        return self._plug("will").panel()

    def lab_action(self, data: dict) -> dict:
        return self._plug("will").lab_start(str(data.get("idea") or ""), by="хозяин")
