"""Load plugins and register their contributions."""

from __future__ import annotations

import importlib.util
import logging
import re
import sys
import time
import tomllib
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contracts import Context, Manifest, Plugin, Status, ToolSpec

log = logging.getLogger("ely.registry")


BREAK_AFTER_TRANSIENT = 3
BREAK_AFTER_PERMANENT = 2
BREAK_AFTER = BREAK_AFTER_TRANSIENT
COOLDOWN = 60.0


@dataclass
class Loaded:
    manifest: Manifest
    instance: Plugin | None = None
    status: Status = Status.LOADED
    error: str = ""
    failures: int = 0
    tools: list[str] = field(default_factory=list)
    hooks: list[str] = field(default_factory=list)
    cooldown_until: float = 0.0
    last_failure: str = ""


class Registry:
    def __init__(self, ctx: Context, dirs: list[Path], disabled: list[str] | None = None):
        self.ctx = ctx
        self.dirs = dirs
        self._packages: dict[str, str] = {}
        self.disabled = set(disabled or [])
        self.plugins: dict[str, Loaded] = {}
        self._discovered: dict[str, Loaded] = {}
        self.tools: dict[str, ToolSpec] = {}
        self.services: dict[str, Any] = {}
        self.channels: dict[str, Any] = {}


    def discover(self) -> list[Manifest]:
        found: list[Manifest] = []
        for root in self.dirs:
            if not root.exists():
                continue
            for manifest_path in sorted(root.glob("*/plugin.toml")):


                try:
                    raw = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
                    raw.setdefault("name", manifest_path.parent.name)
                    known = {"name", "version", "description", "provides",
                             "requires", "permissions", "enabled"}
                    clean = {k: v for k, v in raw.items() if k in known}


                    for key in ("provides", "requires", "permissions"):
                        value = clean.get(key)
                        if value is not None and not (
                                isinstance(value, list)
                                and all(isinstance(x, str) for x in value)):
                            raise TypeError(f"{key} должен быть списком строк")
                    for key in ("name", "version", "description"):
                        if key in clean and not isinstance(clean[key], str):
                            raise TypeError(f"{key} должен быть строкой")
                    if "enabled" in clean and not isinstance(clean["enabled"], bool):
                        raise TypeError("enabled должен быть true или false")
                    m = Manifest(**clean, path=manifest_path.parent)
                except Exception as e:
                    log.error("манифест %s не разобран (%s: %s) — плагин пропущен",
                              manifest_path, type(e).__name__, e)
                    continue
                found.append(m)
        return found

    def load_all(self) -> None:
        pending = {m.name: m for m in self.discover()}
        names = tuple(pending)
        # Only retire entries owned by the previous scan. A direct load()
        # can install an independent replacement under the same name.
        for name, entry in self._discovered.items():
            if name not in pending and self.plugins.get(name) is entry:
                self._unwire(entry)
                self._forget_package(name)
                del self.plugins[name]
        self._enforce_requires()
        while pending:
            available = [m for m in pending.values()
                         if not m.enabled or m.name in self.disabled
                         or not any(req in pending for req in m.requires)]
            if not available:
                for name, manifest in pending.items():
                    if previous := self.plugins.get(name):
                        self._unwire(previous)
                        self._forget_package(name)
                    self.plugins[name] = Loaded(manifest, status=Status.DISABLED,
                                                error="Цикл зависимостей или зависимость от цикла")
                self._enforce_requires()
                break
            for m in available:
                pending.pop(m.name)
                self.load(m)
        self._discovered = {name: self.plugins[name] for name in names}
        self._enforce_permissions()

    def load(self, m: Manifest) -> Loaded:
        replacing = m.name in self.plugins
        entry = self._load(m)
        if replacing and entry.instance is None:
            self._enforce_requires()
        return entry

    def _enforce_requires(self) -> None:
        # A failed reload can invalidate chains in any registration order.
        changed = True
        while changed:
            changed = False
            for name, entry in list(self.plugins.items()):
                if entry.instance is None:
                    continue
                missing = [req for req in entry.manifest.requires
                           if req not in self.plugins or self.plugins[req].instance is None]
                if missing:
                    self._unwire(entry)
                    self._forget_package(name)
                    entry.error = "Нет зависимостей: " + ", ".join(missing)
                    changed = True

    def _load(self, m: Manifest) -> Loaded:
        if prev := self.plugins.get(m.name):
            log.warning(
                "плагин «%s» из %s перекрывает уже загруженный из %s",
                m.name, m.path or "?",
                getattr(prev.manifest, "path", None) or "?")
            self._unwire(prev)
            self._forget_package(m.name)
        entry = Loaded(manifest=m)
        self.plugins[m.name] = entry

        if not m.enabled or m.name in self.disabled:
            entry.status = Status.DISABLED
            return entry

        missing = [name for name in m.requires
                   if name not in self.plugins or self.plugins[name].instance is None
                   or self.plugins[name].status in (Status.DISABLED, Status.FAILED, Status.BROKEN)]
        if missing:
            entry.status = Status.DISABLED
            entry.error = "Нет зависимостей: " + ", ".join(missing)
            return entry

        try:
            module = self._import(m)
            cls = self._find_plugin_class(module)
            if cls is None:
                raise RuntimeError("в модуле нет класса-наследника Plugin")
            inst = cls()
            inst.manifest = m
            entry.instance = inst
            inst.ctx = self.ctx
            inst.setup(self.ctx)
            self._wire(entry, inst)
            log.info("плагин %s v%s загружен (%d инстр., %d хуков)",
                     m.name, m.version, len(entry.tools), len(entry.hooks))
        except Exception as e:
            self._unwire(entry)
            self._forget_package(m.name)
            entry.status = Status.FAILED
            entry.error = f"{type(e).__name__}: {e}"
            log.error("плагин %s не поднялся: %s", m.name, entry.error)
            log.debug(traceback.format_exc())
        return entry

    def _unwire(self, entry: Loaded) -> None:

        entry.status = Status.DISABLED
        name = entry.manifest.name
        for tool_name in entry.tools:
            spec = self.tools.get(tool_name)
            if spec is not None and spec.owner == name:
                self.tools.pop(tool_name, None)
        entry.tools.clear()
        entry.hooks.clear()
        self.ctx.bus.off(name)
        for bucket in (self.services, self.channels):
            if bucket.get(name) is entry.instance:
                bucket.pop(name, None)
        self._drop_llm_extensions(name)
        instance, entry.instance = entry.instance, None
        if instance is not None:
            try:
                instance.teardown()
            except Exception:
                log.exception("teardown %s", name)
            finally:
                if isinstance(instance, Plugin):
                    instance.ctx = None

    def _drop_llm_extensions(self, owner: str) -> None:

        llm = getattr(self.ctx, "llm", None)
        if llm is None or not hasattr(llm, "remove_extensions_of"):
            return
        try:
            llm.remove_extensions_of(owner)
        except Exception as error:                     # noqa: BLE001
            log.debug("расширения LLM плагина %s не снялись: %s", owner, error)


    _TOOL_PERM = {
        "shell": "shell", "execute_code": "shell",
        "job_status": "shell", "job_kill": "shell",
        "read_file": "fs_read", "list_dir": "fs_read", "search_files": "fs_read",
        "write_file": "fs_write", "patch": "fs_write",
        "web_search": "net", "web_fetch": "net", "browse": "net",
    }

    @staticmethod
    def _norm_perm(raw: str) -> str:
        p = (raw or "").strip().lower().replace("-", "_")
        aliases = {
            "fs": "fs_write", "fs:read": "fs_read", "fs:write": "fs_write",
            "network": "net", "http": "net",
        }

        raw_l = (raw or "").strip().lower()
        if raw_l in ("fs:read", "fs:write"):
            return "fs_read" if raw_l.endswith("read") else "fs_write"
        return aliases.get(p, p)

    def _enforce_permissions(self) -> None:

        stripped = 0
        for name, entry in self.plugins.items():
            if entry.instance is None:
                continue
            claimed = {self._norm_perm(p)
                       for p in (entry.manifest.permissions or [])}
            if not claimed:
                continue
            if "fs_write" in claimed:
                claimed.add("fs_read")
            keep: list[str] = []
            for tool_name in list(entry.tools):
                need = self._TOOL_PERM.get(tool_name)
                if need and need not in claimed:
                    spec = self.tools.get(tool_name)
                    if spec is not None and spec.owner == name:
                        self.tools.pop(tool_name, None)
                        stripped += 1
                        log.warning(
                            "плагин «%s»: инструмент %s снят — нужен «%s», "
                            "permissions=%s",
                            name, tool_name, need, sorted(claimed))
                    continue
                keep.append(tool_name)
            entry.tools = keep
        if stripped:
            log.info("permissions: снято инструментов %d", stripped)

    def _forget_package(self, name: str) -> None:
        package = self._packages.pop(name, None)
        if package:
            for key in tuple(sys.modules):
                if key == package or key.startswith(package + "."):
                    sys.modules.pop(key, None)

    def _import(self, m: Manifest):
        path = (m.path or Path()) / "plugin.py"
        if not path.exists():
            raise FileNotFoundError(f"нет {path}")


        safe_name = re.sub(r"\W", "_", m.name)
        module_name = f"ely_plugin_{safe_name}_{uuid.uuid4().hex}"
        spec = importlib.util.spec_from_file_location(
            module_name, path, submodule_search_locations=[str(path.parent)])
        if spec is None or spec.loader is None:
            raise ImportError(f"не удалось загрузить {path}")
        module = importlib.util.module_from_spec(spec)


        self._packages[m.name] = module_name
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    @staticmethod
    def _find_plugin_class(module):


        found = [obj for obj in vars(module).values()
                 if isinstance(obj, type) and issubclass(obj, Plugin) and obj is not Plugin]
        own = [obj for obj in found if obj.__module__ == module.__name__]

        for pool in (own, found):
            leaves = [c for c in pool if not any(o is not c and issubclass(o, c) for o in pool)]
            if leaves:
                return leaves[0]
        return None

    def _wire(self, entry: Loaded, inst: Plugin) -> None:

        name = entry.manifest.name
        for attr in dir(inst):
            if attr.startswith("__"):
                continue


            if isinstance(getattr(type(inst), attr, None), property):
                continue
            member = getattr(inst, attr)
            if not callable(member):
                continue

            if meta := getattr(member, "__ely_tool__", None):
                spec = ToolSpec(name=meta["name"], description=meta["description"],
                                params=meta["params"], fn=self._guard(entry, member, tool=True),
                                risk=meta["risk"], owner=name, core=meta["core"],
                                side_effects=meta.get("side_effects", False))
                existing = self.tools.get(spec.name)
                if existing and (name, spec.name, existing.owner) in {
                    ("will", "remember", "memory"),
                    ("will", "recall", "memory"),
                    ("toolbox", "tool_search", "router"),
                    ("imagine", "imagine", "comfyui"),
                }:
                    continue
                if existing is not None:
                    if existing.core:
                        log.warning("плагин %s не может заменить core-инструмент %s",
                                    name, spec.name)
                        continue
                    log.warning("инструмент %s переопределён плагином %s", spec.name, name)
                self.tools[spec.name] = spec
                entry.tools.append(spec.name)

            if meta := getattr(member, "__ely_hook__", None):
                self.ctx.bus.on(meta["event"], self._guard(entry, member),
                                owner=name, priority=meta["priority"],
                                blocking=meta.get("blocking", False))
                entry.hooks.append(meta["event"])

        for kind, bucket in (("service", self.services), ("channel", self.channels)):
            if any(p.startswith(f"{kind}:") for p in entry.manifest.provides):
                bucket[name] = inst


    TOOL_ANSWERS = (ValueError, PermissionError)

    def _guard(self, entry: Loaded, fn, *, tool: bool = False):

        answers: tuple[type[Exception], ...] = self.TOOL_ANSWERS if tool else ()

        instance = entry.instance

        def wrapper(*args, **kwargs):
            # Event queues and selected tools can outlive the registration.
            if entry.status is Status.DISABLED or entry.instance is not instance:
                raise RuntimeError(f"Plugin {entry.manifest.name} is no longer loaded")
            now = time.monotonic()
            if entry.status is Status.BROKEN:
                if now < entry.cooldown_until:
                    left = max(1, int(entry.cooldown_until - now))
                    raise RuntimeError(
                        f"плагин {entry.manifest.name} на паузе ещё {left} с")
                entry.status = Status.LOADED
                entry.failures = 0
                entry.error = ""
            try:
                result = fn(*args, **kwargs)
            except answers:
                raise
            except Exception as error:
                transient = isinstance(error, (ConnectionError, TimeoutError, OSError))
                entry.failures += 1
                entry.last_failure = "transient" if transient else "permanent"
                entry.error = (f"{entry.last_failure}, {entry.failures} подряд: "
                               f"{error}")


                limit = BREAK_AFTER_TRANSIENT if transient else BREAK_AFTER_PERMANENT
                if entry.failures >= limit:
                    entry.status = Status.BROKEN
                    pause = COOLDOWN if transient else COOLDOWN * 2
                    entry.cooldown_until = time.monotonic() + pause
                    log.error("плагин %s на паузе %.0f с после %d сбоев (%s)",
                              entry.manifest.name, pause, entry.failures,
                              entry.last_failure)
                raise
            entry.failures = 0
            entry.last_failure = ""
            entry.error = ""
            return result
        wrapper.__name__ = getattr(fn, "__name__", "wrapped")
        return wrapper


    def core_tools(self) -> list[ToolSpec]:

        return [t for t in self.tools.values() if t.core]

    def schemas(self, names: list[str] | None = None) -> list[dict]:
        pool = ([self.tools[n] for n in names if n in self.tools]
                if names is not None else self.core_tools())
        return [t.function_schema() for t in pool]

    def status_table(self) -> list[dict]:
        return [{
            "name": n, "version": e.manifest.version, "status": e.status.value,
            "tools": len(e.tools), "hooks": len(e.hooks),
            "failures": e.failures, "error": e.error,
            "failure_type": e.last_failure,
            "cooldown": max(0, int(e.cooldown_until - time.monotonic())),
        } for n, e in sorted(self.plugins.items())]

    def teardown(self) -> None:
        for entry in list(self.plugins.values()):
            if entry.instance is not None:
                self._unwire(entry)
        for name in list(self._packages):
            self._forget_package(name)
