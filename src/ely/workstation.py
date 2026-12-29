"""Start the profile-local editor and its private loopback API together."""

import os
import subprocess
import sys
from contextlib import contextmanager


def game_bridge(app):
    web = getattr(getattr(app, "registry", None), "channels", {}).get("local_web")
    return web.game_environment() if web and hasattr(web, "game_environment") else {}


def game_launcher_env(home, port=0, bridge=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ELY_WORKSTATION_", "GAMESMITH_ELYSIUM_"))
           and k not in {"GAMESMITH_HINT_LOCALE", "GAMESMITH_HINT_KEY", "GAMESMITH_RELEASE_KEY"}}
    env["GAMESMITH_ELYSIUM_HOME"] = str(home)
    if port:
        env["GAMESMITH_ELYSIUM_PORT"] = str(port)
    if bridge and not os.environ.get("ELY_GAMESMITH_ROOT"):
        for key in ("GAMESMITH_ELYSIUM_PORT", "GAMESMITH_HINT_KEY", "GAMESMITH_RELEASE_KEY"):
            env[key] = bridge[key]
        if bridge.get("GAMESMITH_HINT_LOCALE") in ("en", "ru", "ja", "zh"):
            env["GAMESMITH_HINT_LOCALE"] = bridge["GAMESMITH_HINT_LOCALE"]
    return env


@contextmanager
def backend(app):
    channel = app.registry.channels.get("local_web")
    if not channel or not channel.enabled:
        raise ValueError("The workstation needs local_web and [webui] enabled")
    started = channel.server is None
    if started:
        channel.port = 0
        channel.start()
    try:
        yield {
            "ELY_WORKSTATION_PORT": str(channel.port),
            "ELY_WORKSTATION_KEY": channel.access_key,
            "ELY_HOME": str(app.cfg.paths.home),
            "ELY_WORKSTATION_PYTHON": sys.executable,
            "ELY_LOCALE": app.cfg.locale,
        }
    finally:
        if started:
            channel.stop()


def executable_name():
    return "elysium-desktop.exe" if sys.platform == "win32" else "elysium-desktop"


def run_workstation(app, *, draft: bytes | None = None):
    binary = app.cfg.paths.home / "bin" / executable_name()
    if not binary.is_file():
        raise ValueError("Missing workstation binary")
    args = [str(binary)]
    if draft is not None:
        args.append("--chat-draft-stdin")
    with backend(app) as env:
        return subprocess.run(args, input=draft, env={**os.environ, **env}).returncode
