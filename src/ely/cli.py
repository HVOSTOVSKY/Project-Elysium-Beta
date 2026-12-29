"""Elysium command-line interface."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .i18n import pack, profile_locale

log = logging.getLogger("ely.cli")

from ely.core import quiet

from .app import App, setup_logging
from .kernel import Config
from .kernel.journal import Journal

C = {
    "dim": "\033[2m",
    "b": "\033[1m",
    "g": "\033[32m",
    "y": "\033[33m",
    "r": "\033[31m",
    "c": "\033[36m",
    "0": "\033[0m",
}


def col(s: str, c: str) -> str:
    return f"{C[c]}{s}{C['0']}" if sys.stdout.isatty() else s


def cli_approve(action: str, reason: str) -> bool:
    print(col(f"\n  ⚠ {reason}", "y"))
    print(col(f"  {action}", "dim"))
    try:
        return input(col("  выполнить? [y/N] ", "y")).strip().lower() in (
            "y",
            "д",
            "да",
        )
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def make_reporter(verbose: bool = False):

    from ely.kernel.progress import cli_handlers
    from ely.kernel.progress import make_reporter as build

    _ = verbose
    return build(cli_handlers(paint=col))


def cmd_status(app: App, args) -> int:
    state = app.status()
    print(json.dumps(state, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_chat(app: App, args) -> int:
    ui = pack(app.cfg.locale)["ui"]
    from .conversation import Conversations
    from .core.work import input_context

    router = Conversations(app)
    agent = app.agent(
        approve=cli_approve,
        on_event=make_reporter(True) if args.verbose else None,
        session_id=args.session,
    )
    if args.session and (n := agent.resume_from_journal()):
        print(col(f"восстановлено {n} сообщений из журнала", "dim"))

    print(ui["name"], ui["help"], "/q")
    while True:
        try:
            text = input(col("› ", "c")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text.partition(" ")[0] in {
            "/help",
            "/start",
            "/gm",
            "/fast",
            "/code",
            "/vision",
        }:
            try:
                print(router.reply("default", text, local=True))
            except (RuntimeError, OSError, ValueError):
                print(ui["error"])
            continue
        if text.startswith("/"):
            if _slash(app, agent, text):
                break
            continue
        try:
            with input_context("local"):
                turn = agent.ask(text, preset=args.preset)
        except KeyboardInterrupt:
            print(ui["stopped"])
            continue
        except Exception as error:
            print(ui["error"], type(error).__name__)
            continue
        print(turn.text or ui["error"])
        if args.verbose:
            print(f"{turn.elapsed:.1f}s · {turn.steps} · {turn.tool_calls}")

    router.close()
    agent.close()
    return 0


def _slash(app: App, agent, text: str) -> bool:
    cmd, _, rest = text[1:].partition(" ")
    if cmd in ("q", "quit", "exit"):
        return True
    if cmd == "status":
        cmd_status(app, None)
    elif cmd == "usage":
        used, share = agent.ctxman.usage(agent.messages)
        print(
            f"  {used} токенов из {app.cfg.model.ctx} ({share:.0%}), "
            f"{len(agent.messages)} сообщений"
        )
    elif cmd == "compact":
        agent.messages, note = agent.ctxman.compact(agent.messages)
        print(col(f"  {note}", "dim"))
    elif cmd == "new":
        agent.messages.clear()
        agent.journal.write("session.reset", reason="/new")
        print(col("  новая сессия", "dim"))
    elif cmd == "mem":
        for f in app.store.facts():
            print(f"  #{f.id} {f.text}")
    elif cmd == "remember":
        print(col("  " + app.store.add_fact(rest), "dim"))
    elif cmd == "tools":
        for name, spec in sorted(app.registry.tools.items()):
            flag = "★" if spec.core else " "
            print(f"  {flag} {name:<16} {spec.description[:70]}")
    else:
        print(col(f"  нет команды /{cmd}", "y"))
    return False


def cmd_skills(app, args, skills):
    if args.what == "check":
        print(skills.skill_check(args.name or ""))
        return int(bool(args.name) and skills.find(args.name) is None)
    if args.what == "sync":
        print(skills.sync(), skills.root / "core")
        return 0
    stats = {row["name"]: row["loads"] for row in app.store.skill_stats()}
    for skill in sorted(skills.all(), key=lambda item: (item.stage, item.name)):
        print(f"{skill.stage:7} {skill.name:28} ≈{skill.tokens:5} · {stats.get(skill.name, 0)}")
    return 0


def cmd_schedule(app, args, scheduler=None):
    direct = scheduler is None
    if direct:
        scheduler = app.registry.services.get("scheduler")
        if scheduler is None:
            return 1
    scheduler.app = app
    if args.action == "list":
        print(scheduler.schedule_list())
        return 0
    if args.action == "remove":
        result = scheduler.schedule_remove(args.task_id)
        print(result)
        return int(result.startswith("нет задачи"))
    if args.action != "run":
        return 1
    if direct:
        result = scheduler.run_task(args.task_id)
        print(result)
        return int(result.startswith("нет задачи"))
    ok, message = scheduler.run_once(args.task_id)
    print(message)
    return int(not ok)


def cmd_digest(app, args, memory=None):
    if memory is None:
        entry = app.registry.plugins.get("memory")
        memory = getattr(entry, "instance", None)
        if memory is None:
            print("memory", pack(profile_locale(getattr(app, "cfg", None)))["ui"]["offline"], file=sys.stderr)
            return 1
    message = memory.memory_digest(session_id=args.session or "", limit=args.limit)
    print(message)
    if getattr(message, "deferred", False) is True or "отложено" in message or "не вышло (" in message:
        return 1
    if args.persona:
        print("\n".join(memory.refresh_personas()))
    return 0


def cmd_images(app, args, images):
    if args.what == "rebuild":
        print(images.rebuild())
    elif args.what == "scan":
        message = images.rescan(limit=args.limit, roots=args.root or None)
        print(message)
        return int(message.startswith(("не задано", "ОШИБКА")))
    else:
        print(images.image_registry(model=args.model or "", query=args.query or ""))
    return 0


def cmd_models(app, args, models=None):
    if args.action not in ("list", "status", "start", "stop"):
        return 1
    if args.action == "start" and not getattr(args, "profile", None):
        return 1
    if models is None:
        models = app.registry.services.get("models")
        if models is None:
            return 1
    if args.action in ("list", "status"):
        print(models.model_status())
        return 0
    if args.action == "start":
        ok, message, _ = models.swap_to(args.profile)
    else:
        message = models.model_stop()
        ok = message == "нечего останавливать" or message.startswith("llama-server остановлен")
    print(message)
    return int(not ok)


PROFILE_COMMANDS = {
    "skills": cmd_skills,
    "schedule": cmd_schedule,
    "digest": cmd_digest,
    "images": cmd_images,
    "models": cmd_models,
}


def cmd_plugins(app: App, args) -> int:
    for p in app.registry.status_table():
        print(
            f"{p['status']:<9} {p['name']:<12} v{p['version']:<8} {p['tools']}  {p['error']}"
        )
    return 0


def cmd_config(app: App, args) -> int:
    from .paths import resolve_paths

    path = Path(args.path) if args.path else resolve_paths().config / "ely.toml"
    if args.init:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(DEFAULT_CONFIG)
        except FileExistsError:
            print(pack(profile_locale(getattr(app, "cfg", None)))["setup"]["exists"], file=sys.stderr)
            return 1
    print(path)
    return int(not path.is_file())


def cmd_doctor(app: App, args) -> int:
    from dataclasses import asdict

    from .hardware import detect

    models = {"chat": app.llm, **app.clients}
    health = {role: client.health()[0] for role, client in models.items()}
    broken = [
        p["name"]
        for p in app.registry.status_table()
        if p["status"] in ("failed", "broken")
    ]
    check = app.store.db.execute("PRAGMA quick_check").fetchone()[0]
    print(
        json.dumps(
            {
                "hardware": asdict(detect()),
                "models": health,
                "failed_plugins": broken,
                "sqlite": check,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return int(bool(broken) or not all(health.values()) or check != "ok")


def cmd_serve(app, args) -> int:
    from .core.file_lock import acquire
    from .run import launch

    path = app.cfg.paths.home / "serve.lock"
    with path.open("a+", encoding="utf-8", errors="replace") as stream:
        try:
            acquire(stream)
        except BlockingIOError:
            stream.seek(0)
            print("PID", stream.read(20).strip())
            return 1
        stream.seek(0)
        stream.truncate()
        stream.write(str(os.getpid()))
        stream.flush()
        from .kernel.config import classic_bundle
        from .run import serve_classic

        cfg = app.cfg
        if (cfg.legacy_profile and not {"clients", "services"}.intersection(cfg.raw_sections)
                and classic_bundle(cfg.paths.home) is not None):
            return serve_classic(app)
        args.channel = None
        return launch(app, args)


def cmd_users(app: App, args) -> int:
    users = app.store.users()
    if not users:
        print("собеседников пока не было")
        return 0
    import datetime as _dt

    for u in users:
        seen = _dt.datetime.fromtimestamp(u["last_seen"]).strftime("%d.%m %H:%M")
        facts = len(app.store.facts(scope=u["scope"], include_global=False))
        print(
            f"  {u['scope']:<16} {u['label'] or '—':<16} "
            f"ходов {u['turns']:<5} фактов {facts:<4} был(а) {seen}"
        )
    return 0


def cmd_explain(app: App, args) -> int:

    import json as _json

    root = app.cfg.paths.home / "journal"
    if args.session:
        path = root / f"{args.session}.jsonl"
    else:
        files = sorted(root.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        if not files:
            print("журналов нет")
            return 1
        path = files[-1]
    if not path.exists():
        print(col(f"нет журнала {path}", "y"))
        return 1

    print(col(f"\nСессия {path.stem}\n", "b"))
    steps = 0
    for rec in Journal(app.cfg.paths.home, path.stem).read():
        if rec.get("kind") != "message":
            continue
        msg = rec["message"]
        role = msg.get("role")
        when = (
            __import__("datetime").datetime.fromtimestamp(rec["t"]).strftime("%H:%M:%S")
        )

        if role == "user":
            print(col(f"[{when}] ты:", "c"), msg.get("content", "")[:400])
        elif role == "assistant" and msg.get("tool_calls"):
            steps += 1
            for call in msg["tool_calls"]:
                fn = call.get("function", {})
                raw = fn.get("arguments", "")
                try:
                    pretty = _json.dumps(_json.loads(raw), ensure_ascii=False)[:200]
                except Exception as fault:
                    quiet.warn(log, "cli.cmd_explain: %s", fault)
                    pretty = str(raw)[:200]
                print(col(f"[{when}]   → {fn.get('name')}", "y"), col(pretty, "dim"))
            if reasoning := (msg.get("content") or "").strip():
                print(col(f"           мысль: {reasoning[:300]}", "dim"))
        elif role == "tool":
            body = (msg.get("content") or "").strip().replace("\n", " ")
            mark = (
                "✗"
                if body.startswith(("ОШИБКА", "ОТМЕНЕНО", "ЗАПРЕЩЕНО", "ОТКЛОНЕНО"))
                else "←"
            )
            colour = "r" if mark == "✗" else "dim"
            print(col(f"[{when}]   {mark} {msg.get('name')}: {body[:220]}", colour))
        elif role == "assistant":
            print(col(f"[{when}] Элиза:", "g"), (msg.get("content") or "")[:600])
            print()

    print(col(f"\nшагов с инструментами: {steps}", "dim"))
    if args.session is None:
        print(
            col(
                "другая сессия: ely explain --session <id>  (список: ely resume)\n",
                "dim",
            )
        )
    return 0


def cmd_review(app: App, args) -> int:

    rows = app.store.candidates(limit=50)
    if not rows:
        print("нечего подтверждать")
        return 0
    print(col(f"\nКандидаты в память ({len(rows)}):\n", "b"))
    for r in rows:
        print(f"  #{r['id']} {r['text']}")
    print(
        col(
            "\nа — принять всё, номера через пробел — принять выборочно, "
            "н — отклонить всё, Enter — отложить",
            "dim",
        )
    )
    try:
        answer = input(col("› ", "c")).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    if not answer:
        return 0
    if answer in ("а", "a", "все", "всё"):
        chosen, approve = [r["id"] for r in rows], True
    elif answer in ("н", "n", "нет"):
        chosen, approve = [r["id"] for r in rows], False
    else:
        chosen = [int(x) for x in answer.split() if x.isdigit()]
        approve = True
    for cand_id in chosen:
        print("  " + app.store.resolve_candidate(cand_id, approve))
    return 0


def cmd_resume(app: App, args) -> int:
    unfinished = Journal.unfinished(app.cfg.paths.home)
    if not unfinished:
        print("оборванных сессий нет")
        return 0
    for i, p in enumerate(unfinished[:10], 1):
        j = Journal(app.cfg.paths.home, p.stem)
        msgs = j.messages()

        def _preview(m: dict) -> str:
            body = m.get("content")
            if isinstance(body, list):
                body = " ".join(
                    part.get("text", "") for part in body if isinstance(part, dict)
                )
            return (str(body or "").strip() or "(без текста)")[:60]

        first = next((_preview(m) for m in msgs if m.get("role") == "user"), "?")
        print(f"  {i}. {p.stem}  {len(msgs)} сообщ.  «{first}…»")
    print(col("\nпродолжить: ely chat --session <id>", "dim"))
    return 0


DEFAULT_CONFIG = """[model]
base_url = "http://127.0.0.1:8000/v1"
name = "Eliza"

[safety]
approvals = "manual"
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser("ely", description="Elysium Agent")
    ap.add_argument("--log", default="WARNING")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("roles")
    ask = sub.add_parser("ask")
    ask.add_argument("text")
    ask.add_argument("--image", type=Path)
    sub.add_parser("listen").add_argument("file", type=Path)
    sub.add_parser("say").add_argument("text")
    launch = sub.add_parser("run")
    launch.add_argument(
        "--channel",
        action="append",
        choices=["desktop", "workstation", "web", "miniapp", "telegram", "discord", "matrix"],
    )
    sub.add_parser("status", help="system status")
    plugins = sub.add_parser("plugins", help="list or configure installed modules")
    plugins.add_argument("operation", nargs="?", choices=["enable", "disable"])
    plugins.add_argument("modules", nargs="*")
    plugins.add_argument("--dry-run", action="store_true")
    sub.add_parser("doctor", help="check role endpoints, hardware and profile")
    sub.add_parser("resume", help="interrupted sessions")
    sub.add_parser("serve", help="run configured clients")
    sub.add_parser("users", help="conversation scopes")
    sub.add_parser("review", help="review memory candidates")

    ex = sub.add_parser("explain", help="session events")
    ex.add_argument("--session")

    c = sub.add_parser("chat", help="chat and local commands")
    c.add_argument("--session")
    c.add_argument("--preset", default=None)
    c.add_argument("-v", "--verbose", action="store_true")
    c.add_argument("--force", action="store_true", help=argparse.SUPPRESS)

    models = sub.add_parser("models", help="list roles or manage a local model profile")
    models.add_argument("action", choices=["list", "status", "start", "stop"], nargs="?", default="list")
    models.add_argument("profile", nargs="?")
    skills = sub.add_parser("skills", help="inspect skills or restore bundled versions with history")
    skills.add_argument("what", nargs="?", default="list", choices=["list", "check", "sync"])
    skills.add_argument("name", nargs="?")
    schedule = sub.add_parser("schedule", help="inspect or run local scheduled tasks")
    schedule.set_defaults(provider="scheduler")
    schedule.add_argument("action", nargs="?", default="list", choices=["list", "run", "remove"])
    schedule.add_argument("task_id", nargs="?")
    digest = sub.add_parser("digest", help="process conversations into memory")
    digest.set_defaults(provider="memory")
    digest.add_argument("--session")
    digest.add_argument("--limit", type=int, choices=range(1, 21), default=20)
    digest.add_argument("--persona", action="store_true")
    images = sub.add_parser("images", help="manage the image model catalog")
    images.set_defaults(provider="imagegen")
    images.add_argument("what", nargs="?", choices=["show", "scan", "rebuild"], default="show")
    images.add_argument("--root", action="append")
    images.add_argument("--limit", type=int, default=0)
    images.add_argument("--model")
    images.add_argument("--query")
    cf = sub.add_parser("config", help="show the configuration path")
    cf.add_argument("--init", action="store_true")
    cf.add_argument("--path")

    args = ap.parse_args(argv)
    if args.cmd == "models":
        if (args.action == "start") != bool(args.profile):
            ap.error("models start PROFILE")
        if args.action == "list":
            args.cmd = "roles"
    if args.cmd == "schedule" and (args.action != "list") != bool(args.task_id):
        ap.error("schedule list | run ID | remove ID")
    if args.cmd == "skills" and args.name and args.what != "check":
        ap.error("skills check NAME")
    if args.cmd == "images" and args.limit < 0:
        ap.error("--limit >= 0")
    if not args.cmd:
        ap.print_help()
        return 0

    try:
        cfg = Config.load()
    except Exception as error:
        from .paths import resolve_paths

        home = resolve_paths().config
        print("ely.toml", home, type(error).__name__, file=sys.stderr)
        return 2
    if args.cmd == "plugins" and (args.operation or args.dry_run):
        from .paths import resolve_paths
        from .plugin_selection import configure

        if not args.operation or not args.modules:
            ap.error("plugins enable|disable NAME [NAME ...] [--dry-run]")
        try:
            configure(cfg, resolve_paths().config / "ely.toml", args.operation, args.modules, args.dry_run)
        except (ValueError, OSError) as exc:
            print(exc, file=sys.stderr)
            return 2
        return 0
    if (args.cmd == "run" and args.channel == ["workstation"]
            and cfg.legacy_profile and sys.platform.startswith("linux")):
        from .classic_panel import open_window
        from .kernel.config import classic_bundle

        try:
            if classic_bundle(cfg.paths.home) and not {"clients", "services"}.intersection(cfg.raw_sections):
                return open_window(cfg)
        except (OSError, ValueError) as error:
            print("Cannot attach to ely serve", type(error).__name__, file=sys.stderr)
            return 1
    setup_logging(args.log, cfg.paths.home / "ely.log")
    app = App(cfg)
    try:
        if args.cmd in PROFILE_COMMANDS:
            key = getattr(args, "provider", args.cmd)
            handler = PROFILE_COMMANDS[args.cmd]
            entry = app.registry.plugins.get(key)
            if not entry or not entry.instance:
                print(key, pack(profile_locale(cfg))["ui"]["offline"], file=sys.stderr)
                return 1
            try:
                return handler(app, args, entry.instance)
            except (ValueError, RuntimeError, OSError) as error:
                print(key, type(error).__name__, file=sys.stderr)
                return 1
        if args.cmd in ("run", "ask", "listen", "say", "roles", "serve"):
            from .run import command

            try:
                return (
                    cmd_serve(app, args) if args.cmd == "serve" else command(app, args)
                )
            except (ValueError, RuntimeError, OSError) as error:
                from .i18n import tr

                print(tr(profile_locale(cfg), "ui.error"), type(error).__name__, file=sys.stderr)
                return 1
        return {
            "status": cmd_status,
            "chat": cmd_chat,
            "plugins": cmd_plugins,
            "config": cmd_config,
            "doctor": cmd_doctor,
            "resume": cmd_resume,
            "users": cmd_users,
            "explain": cmd_explain,
            "review": cmd_review,
        }[args.cmd](app, args)
    finally:
        app.close()


if __name__ == "__main__":
    sys.exit(main())
