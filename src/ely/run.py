"""Launch selected clients against one conversation service."""

import json
import signal
import threading
from contextlib import ExitStack, closing

from . import desktop, web
from .channels import Transport, validate_credentials
from .conversation import Conversations
from .core.file_lock import acquire


def serve_classic(app):
    """Start native channels and background services together under the profile lock."""
    stopped = threading.Event()

    def interrupt(*_):
        stopped.set()

    with ExitStack() as stack:
        lock = stack.enter_context((app.cfg.paths.home / "clients.lock").open("a"))
        acquire(lock)
        for sig in (signal.SIGINT, signal.SIGTERM):
            stack.callback(signal.signal, sig, signal.signal(sig, interrupt))
        if not app.start_background():
            return 1
        from .classic_panel import publish
        with publish(app):
            stopped.wait()
        return 0


def launch(app, args):
    cfg = app.cfg
    settings = cfg.raw_sections.get("clients", {})
    names = list(dict.fromkeys(args.channel or settings.get("enabled", ["web"])))
    if not names or set(names) - {
        "desktop",
        "workstation",
        "web",
        "miniapp",
        "telegram",
        "discord",
        "matrix",
    }:
        raise ValueError("Invalid client list")
    with ExitStack() as stack:
        chat = stack.enter_context(closing(Conversations(app)))
        telegram = app.registry.channels.get("telegram")
        owns_polling = callable(getattr(telegram, "start", None))
        if telegram:
            telegram.conversations = chat
            if not owns_polling:
                telegram.agents = chat.agents
        stopped = threading.Event()

        def interrupt(*_):
            stopped.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            stack.callback(signal.signal, sig, signal.signal(sig, interrupt))
        if set(names) & {"telegram", "discord", "matrix"}:
            lock = stack.enter_context((cfg.paths.home / "clients.lock").open("a"))
            acquire(lock)
        if "workstation" in names and "desktop" in names:
            raise ValueError("Select one desktop frontend")
        services = cfg.raw_sections.get("services", {}).get("enabled", [])
        if not isinstance(services, list) or any(x not in app.registry.services for x in services):
            raise ValueError("Unknown background service")
        if owns_polling and "telegram" in names:
            if not callable(getattr(telegram, "stop", None)):
                raise ValueError("Telegram channel must support shutdown")
            validate_credentials("telegram", cfg.telegram.token)
            if not cfg.telegram.allowed_chats or not all(map(str, cfg.telegram.allowed_chats)):
                raise ValueError("empty allowlist")
            if "telegram" in services or any(app.registry.services[key] is telegram for key in services):
                raise ValueError("Telegram channel already selected as a service")
        if services:
            app.start_background(only=set(services))
        workers = []
        mini_service = mini_server = None
        for name in names:
            if name in {"desktop", "workstation"}:
                continue
            if name in ("web", "miniapp"):
                mini = name == "miniapp"
                if mini and not (cfg.telegram.token and cfg.telegram.allowed_chats):
                    raise ValueError("Mini App credentials")
                port = settings.get(name + "_port", 8766 if mini else 8765)
                if mini and "miniapp" in app.registry.services:
                    from .workstation import backend
                    stack.enter_context(backend(app))
                    mini_service = app.registry.services["miniapp"]
                    server = mini_server = mini_service.make(port)
                    stack.callback(server.server_close)
                    workers.append((server.serve_forever, server.shutdown))
                    continue
                http = stack.enter_context(web.server(chat, port, mini=mini))
                print(name, http.entry, flush=True)
                workers.append((http.serve_forever, http.shutdown))
            else:
                options = cfg.raw_sections.get(name, {})
                if name == "telegram" and owns_polling:
                    stack.callback(telegram.stop)
                    telegram.start()
                    continue
                if name == "telegram":
                    options = {"users": cfg.telegram.allowed_chats}
                token = (
                    cfg.telegram.token
                    if name == "telegram"
                    else cfg.environment.get(f"ELY_{name.upper()}_TOKEN", "")
                )
                channel = Transport(chat, name, options, token)
                workers.append((channel.run, channel.stop.set))
        for run, stop in workers:
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            stack.callback(worker.join, 25)
            stack.callback(stop)
        if mini_service and "telegram" in names:
            stack.enter_context(mini_service.active(
                mini_server, cfg.telegram.webapp_url,
                quick=settings.get("quick_tunnel") is True,
            ))
        if "workstation" in names:
            from .workstation import run_workstation
            return run_workstation(app)
        if "desktop" in names:
            return desktop.run(chat)
        stopped.wait()
        return 0


def command(app, args):
    with closing(Conversations(app)) as chat:
        if args.cmd == "ask":
            print(chat.reply("default", args.text, local=True, image=args.image))
        elif args.cmd == "say":
            entry = app.registry.plugins.get("tts")
            if not entry or not entry.instance:
                raise ValueError(chat.ui["offline"])
            print(entry.instance.synthesize(args.text))
        elif args.cmd == "listen":
            entry = app.registry.plugins.get("stt")
            if not entry or not entry.instance:
                raise ValueError(chat.ui["offline"])
            try:
                print(entry.instance.transcribe(args.file))
            except RuntimeError as error:
                if getattr(error, "incomplete_transcript", False):
                    raise ValueError(chat.ui["incomplete_speech"]) from None
                raise
        elif args.cmd == "roles":
            from .providers import ROLES

            print(
                json.dumps(
                    {role: app.model_for(role).cfg.name for role in ROLES},
                    ensure_ascii=False,
                )
            )
        else:
            return launch(app, args)
    return 0
