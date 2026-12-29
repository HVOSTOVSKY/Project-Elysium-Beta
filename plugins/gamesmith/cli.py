"""GameSmith standalone and installed-profile command line."""

import argparse
import json
import sqlite3
import sys
from types import SimpleNamespace

from ely.kernel.config import Config

from .plugin import GameSmith


def parser():
    root = argparse.ArgumentParser(prog="gamesmith")
    sub = root.add_subparsers(dest="cmd")
    ui = sub.add_parser("ui")
    ui.add_argument("--steam-appid")
    ui.add_argument("--select", default="")
    ui.add_argument("--play", action="store_true")
    lib = sub.add_parser("library")
    lib.add_argument("--local", action="store_true")
    lib.add_argument("--recommend", action="store_true")
    lib.add_argument("--cards", action="store_true")
    lib.add_argument("--detail")
    lib.add_argument("--query", default="")
    lib.add_argument("--suggest", action="store_true")
    lib.add_argument("--limit", type=int)
    lib.add_argument("--minutes", type=int, default=0)
    lib.add_argument("--mood", default="")
    for op in ("progress", "history", "play", "mods"):
        cmd = sub.add_parser(op)
        cmd.add_argument("--query", default="")
        cmd.add_argument("--limit", type=int, default=20)
        if op == "history":
            cmd.add_argument("--active", action="store_true")
        if op == "play":
            cmd.add_argument("--steam", choices=("ask", "keep", "close"), default="ask")
            cmd.add_argument("--allow-download", action="store_true")
        if op == "progress":
            cmd.add_argument("--add")
        elif op == "mods":
            cmd.add_argument(
                "op",
                choices=(
                    "list",
                    "conflicts",
                    "inspect",
                    "import",
                    "enable",
                    "disable",
                    "up",
                    "down",
                    "profile-save",
                    "profile-apply",
                ),
            )
            for key in ("file", "profile", "id", "name"):
                cmd.add_argument("--" + key)
    return root


def resolve(lib, query):
    if not query.strip():
        raise ValueError("Select a game")
    if query.startswith("steam:"):
        return lib.lookup(query)[0]["key"]
    rows = lib.cards(query)
    if len(rows) != 1:
        raise ValueError("Select one title by Steam app ID")
    return rows[0]["key"]


def command(lib, args):
    if not args.cmd or args.cmd == "ui":
        from .window import open_window

        selection = getattr(args, "select", "")
        if getattr(args, "steam_appid", None):
            selection = "steam:" + args.steam_appid
        open_window(lib, selection, getattr(args, "play", False))
        return None
    if args.cmd == "library":
        if args.detail:
            return lib.detail(resolve(lib, args.detail))
        if args.suggest or args.recommend:
            return lib.suggest(args.mood or args.query, args.minutes, args.limit or 10)
        rows = lib.cards(args.query)
        return rows if args.limit is None else rows[: max(1, args.limit)]
    if args.cmd == "history" or (args.cmd == "progress" and not args.add):
        lib.observe()
        return lib.recent(
            args.query,
            args.limit,
            notes=args.cmd == "progress",
            active=getattr(args, "active", False),
        )
    key = resolve(lib, args.query)
    if args.cmd == "progress":
        if args.add:
            return lib.control("note", key, args.add)
        return lib.detail(key)["notes"]
    if args.cmd == "play":
        return lib.control("play", key)
    if args.op in ("list", "conflicts"):
        mods = lib.detail(key)["mods"]
        if args.op == "list":
            return [dict(mod, priority=i) for i, mod in enumerate(mods)]
        owners = {}
        for mod in mods:
            if mod["enabled"]:
                for path in mod["paths"]:
                    owners.setdefault(path, []).append(mod["id"])
        return [
            {"path": p, "mods": ids, "winner": ids[-1]}
            for p, ids in owners.items()
            if len(ids) > 1
        ]
    if args.op in ("inspect", "import"):
        raw = json.dumps({"path": args.file, "name": args.name})
        if args.op == "inspect":
            return lib.control("mod_inspect", key, raw)["plan"]
        return lib.control("mod_install", key, raw)["mods"][-1]
    op = {
        "enable": "mod_on",
        "disable": "mod_off",
        "up": "mod_up",
        "down": "mod_down",
    }.get(args.op)
    return lib.control(
        op or args.op.replace("-", "_"), key, args.id if op else args.profile
    )


def _open_draft():
    from contextlib import closing

    from ely.app import App
    from ely.workstation import run_workstation

    try:
        raw = sys.stdin.buffer.read(16_385)
        if len(raw) > 16_384 or not raw.decode("utf-8").strip():
            raise ValueError("Invalid draft")
        with closing(App()) as app:
            return run_workstation(app, draft=raw)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        print(str(error), file=sys.stderr)
        return 1


def main(argv):
    import os
    from importlib.util import find_spec
    from pathlib import Path

    folder = Path(__file__).resolve().parent / "app"
    if argv == ["draft"]:
        return _open_draft()
    if argv[:1] == ["compact"]:
        return compact(argv[1:])
    if (not argv or argv[0] == "ui") and (
        sys.platform != "linux" or not find_spec("PySide6") or not find_spec("numpy")
    ):
        print(
            "GameSmith compact UI. Full Linux desktop requires PySide6 and NumPy.",
            file=sys.stderr,
        )
        return compact(argv)
    if (
        argv
        and argv[0] in {"library", "progress", "play", "history", "mods"}
        and (
            sys.platform != "linux"
            or any(
                x.startswith(("--detail=steam:", "--query=steam:"))
                or x.startswith("steam:")
                and i
                and argv[i - 1] in {"--detail", "--query"}
                for i, x in enumerate(argv)
            )
        )
    ):
        return compact(argv)
    cfg = Config.load()
    home = cfg.paths.home
    os.environ["GAMESMITH_LOCALE"] = cfg.locale
    os.environ["GAMESMITH_HOME"] = str(home / "gamesmith")
    os.environ["GAMESMITH_ELYSIUM_HOME"] = str(home)
    options = cfg.raw_sections.get("gamesmith", {})
    if options.get("root"):
        os.environ["GAMESMITH_STEAM_ROOT"] = str(options["root"])
    if options.get("elysium_port") and not os.environ.get("GAMESMITH_HINT_KEY"):
        os.environ["GAMESMITH_ELYSIUM_PORT"] = str(int(options["elysium_port"]))
    sys.path.insert(0, str(folder))
    from gamesmith.cli import main as launcher

    if (
        argv[:1] == ["library"]
        and not (home / "gamesmith/config/library.json").exists()
    ):
        from gamesmith.libscan import rescan

        rescan()
    args = [
        "--steam-appid=" + x.split(":", 1)[1]
        if x.startswith("--select=steam:")
        and x.removeprefix("--select=steam:").isdecimal()
        else x
        for x in argv
    ]
    return launcher(args)


def compact(argv):
    args = parser().parse_args(argv)
    try:
        cfg = Config.load()
        lib = GameSmith()
        lib.setup(SimpleNamespace(cfg=cfg))
        try:
            value = command(lib, args)
            if value is not None:
                print(json.dumps(value, ensure_ascii=False))
        finally:
            lib.teardown()
    except (ImportError, ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
