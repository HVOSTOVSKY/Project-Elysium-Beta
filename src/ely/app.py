"""Assemble the application and connect core services to plugins."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from threading import Lock

from .core.llm import LLM
from .core.loop import Agent
from .core.prompt import PromptBuilder
from .core.store import Store
from .kernel import Bus, Config, Context, Registry

log = logging.getLogger("ely")


LOG_BYTES = 10 * 2**20
LOG_KEEP = 5
_start_lock = Lock()


def setup_logging(level: str = "INFO", logfile: Path | None = None) -> None:

    file_level = getattr(logging, str(level).upper(), logging.INFO)
    if logfile is not None:

        file_level = min(file_level, logging.INFO)

    console = logging.StreamHandler()
    console.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    handlers: list[logging.Handler] = [console]
    if logfile:
        logfile.parent.mkdir(parents=True, exist_ok=True)


        from logging.handlers import RotatingFileHandler
        to_file = RotatingFileHandler(logfile, maxBytes=LOG_BYTES,
                                      backupCount=LOG_KEEP, encoding="utf-8")
        to_file.setLevel(file_level)
        handlers.append(to_file)
    logging.basicConfig(
        level=min(file_level,
                  getattr(logging, str(level).upper(), logging.INFO)),

        format="%(asctime)s %(levelname)-7s %(name)-14s turn=%(turn)s %(message)s",
        datefmt="%m-%d %H:%M:%S", handlers=handlers, force=True)


    from ely.kernel.turnctx import TurnIdFilter
    for handler in logging.root.handlers:
        handler.addFilter(TurnIdFilter())


class App:


    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config.load()
        self.bus = Bus()
        self.store = Store(self.cfg.paths.db)

        self.llm = LLM.isolated(self.cfg.model)
        self.ctx = Context(cfg=self.cfg, bus=self.bus, store=self.store,
                           log=logging.getLogger("ely.plugin"),
                           home=self.cfg.paths.home, llm=self.llm)


        from .kernel import flags
        flags.load(self.store)

        dirs = [Path(d).expanduser() for d in self.cfg.plugins.dirs]

        self.registry = Registry(self.ctx, dirs, self.cfg.plugins.disabled)
        self.registry.load_all()


        self.clients = {role: LLM.isolated(model) for role,model in self.cfg.roles.items() if role != 'chat'}
        models = self.registry.services.get("models")
        if models is not None and hasattr(models, "wait_until_ready"):
            self.llm.set_ready_waiter(models.wait_until_ready)

        self.prompt = PromptBuilder(self.cfg, self.store, self.registry)


        if entry := self.registry.plugins.get("skills"):
            self.prompt.skills = entry.instance


        for entry in self.registry.plugins.values():
            inst = entry.instance
            if inst is None:
                continue


            wants = isinstance(getattr(type(inst), "app", None), property) \
                or "app" in vars(inst)
            if wants:
                inst.app = self  # type: ignore[attr-defined]

    def execute_tool(self, name: str, args: dict, *, background: bool = False,
                     allowed_commands: set[str] | None = None) -> str:

        agent = self.agent(session_id=f"executor-{name}", scope="system",
                           role="admin", approve=lambda _a, _r: False)
        try:
            return agent._run_tool(name, args, unattended=background,
                                   allowed_commands=allowed_commands)
        finally:
            agent.close()


    def model_for(self, role):
        from .providers import ROLES
        if role not in ROLES:
            raise ValueError("Unknown model role")
        return self.clients.get(role, self.llm)

    def status(self) -> dict:
        from ely import build_info, version_line

        ok, msg = self.llm.health()
        return {
            "version": {**build_info(), "line": version_line()},
            "home": str(self.cfg.paths.home),
            "model": {"ok": ok, "detail": msg,
                      "name": self.cfg.model.name, "ctx": self.cfg.model.ctx},
            "plugins": self.registry.status_table(),
            "tools": sorted(self.registry.tools),
            "core_tools": sorted(t.name for t in self.registry.core_tools()),
            "listeners": self.bus.listeners(),
            "facts": len(self.store.facts()),
            "prompt": self.prompt.report(self.llm) if ok else None,
        }

    def agent(self, *, session_id: str | None = None, scope: str = "default",
              role: str = "admin", approve=None, on_event=None,
              should_stop=None, shared_history: tuple[str, str] | None = None) -> Agent:
        return Agent(cfg=self.cfg, llm=self.llm, store=self.store,
                     registry=self.registry, bus=self.bus,


                     prompt_builder=lambda **kw: self.prompt.build_parts(
                         scope, role, session=session_id or "", **kw),
                     tool_prompt=self.prompt.tool_context,
                     approve=approve, on_event=on_event, should_stop=should_stop,
                     session_id=session_id, scope=scope, role=role, shared_history=shared_history)


    def start_background(self, *, only: set[str] | None = None) -> list[str]:

        registered = list(self.registry.services.items()) + list(self.registry.channels.items())
        selected = [(name, inst) for name, inst in registered if only is None or name in only]
        # A service may also be a channel. Both registrations share one retry.
        stops = {key: threading.Event() for key in {id(inst) for _, inst in selected}}
        live = {id(inst) for _, inst in registered}
        with _start_lock:
            previous = getattr(self, "_background_stops", {})
            self._background_stops = {
                key: signal for key, signal in previous.items() if key in live and key not in stops
            }
            self._background_stops.update(stops)
            for key, signal in previous.items():
                if key not in live or key in stops:
                    signal.set()
        started = []
        seen: set[int] = set()
        running: set[int] = set()
        for name, inst in selected:
            stop = stops[id(inst)]
            entry = self.registry.plugins.get(name)
            if not _owns_start(self, name, inst, entry, stop):
                continue
            inst.app = self
            if not hasattr(inst, "start"):
                continue


            identity = id(inst)
            if identity in seen:
                if identity in running and name not in started:
                    started.append(name)
                continue
            seen.add(identity)
            try:
                inst.start()
                if not _finish_start(self, name, inst, entry, stop):
                    continue
                running.add(identity)
                started.append(name)
            except Exception as e:
                if not _owns_start(self, name, inst, entry, stop):
                    continue
                log.error("не запустился %s: %s", name, e)
                if entry:
                    entry.status = entry.status.__class__.FAILED
                    entry.error = str(e)


                if isinstance(e, OSError) or getattr(e, "transient", False):
                    _retry_start(self, name, inst, entry, stop)
        return started


    background_retry_delays = (5, 10, 20, 30, 60, 60, 120, 120)

    def stop_background(self) -> None:
        with _start_lock:
            for stop in getattr(self, "_background_stops", {}).values():
                stop.set()
            self._background_stops = {}
        stopped: set[int] = set()
        for inst in list(self.registry.channels.values()) + \
                    list(self.registry.services.values()):
            if id(inst) in stopped:
                continue
            stopped.add(id(inst))
            try:
                if hasattr(inst, "stop"):
                    inst.stop()
            except Exception:
                log.exception("остановка не удалась")

    def close(self) -> None:
        self.stop_background()
        try:
            self.registry.teardown()
        finally:
            try:
                self.bus.close()
            finally:
                self.store.db.close()


def _owns_start(app, name, inst, entry, stop) -> bool:
    registry = app.registry
    return (
        not stop.is_set()
        and registry.plugins.get(name) is entry
        and (registry.services.get(name) is inst or registry.channels.get(name) is inst)
    )


def _finish_start(app, name, inst, entry, stop) -> bool:
    with _start_lock:
        if _owns_start(app, name, inst, entry, stop):
            if entry and entry.status is entry.status.__class__.FAILED:
                entry.status = entry.status.__class__.LOADED
                entry.error = ""
            return True
        current = app._background_stops.get(id(inst))
    # A later start of the same instance now owns its resources.
    if (current is None or current is stop) and hasattr(inst, "stop"):
        inst.stop()
    return False


def _retry_start(app, name: str, inst, entry, stop) -> None:

    def run() -> None:
        for pause in getattr(app, "background_retry_delays", App.background_retry_delays):
            if stop.wait(pause) or not _owns_start(app, name, inst, entry, stop):
                return
            try:
                inst.start()
                if not _finish_start(app, name, inst, entry, stop):
                    return
            except Exception as e:
                if not _owns_start(app, name, inst, entry, stop):
                    return
                if isinstance(e, OSError) or getattr(e, "transient", False):
                    if entry:
                        entry.error = str(e)
                    continue
                log.error("не запустился %s и при повторе: %s", name, e)
                if entry:
                    entry.error = str(e)
                return
            log.warning("%s поднялся при повторе (сеть появилась)", name)
            return
        log.error("%s так и не поднялся: сеть не появилась", name)

    threading.Thread(target=run, name=f"retry-{name}", daemon=True).start()
