"""Build and run reproducible image sampler comparisons in the active profile."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from ely.paths import resolve_paths
from modules.studio.imagegen import ablate, paths

LAYOUT = resolve_paths()
HOME = LAYOUT.data
CONFIG_HOME = LAYOUT.config
PANEL = "http://127.0.0.1:8770"


def run_folder(root, name):
    if (
        not name
        or name in (".", "..")
        or any(c in name for c in "/\\:")
        or (root / name).is_symlink()
    ):
        raise ValueError("Invalid comparison folder")
    return root / name


def config() -> tuple[str, str]:
    """Read the same engine and model paths as Imagine."""
    try:
        config = tomllib.loads((CONFIG_HOME / "ely.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        config = {}
    section = config.get("imagegen", {})
    if not isinstance(section, dict):
        section = {}
    roots = paths.model_roots(section)
    return paths.comfy_directory(section, config.get("comfyui"), home=HOME), roots[0] if roots else ""


def panel(path: str, data: dict | None = None, url: str = PANEL) -> dict:
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(
        url + path,
        data=body,
        method="POST" if body else "GET",
        headers={"Content-Type": "application/json"} if body else {},
    )
    with urllib.request.urlopen(request, timeout=300) as reply:
        return json.loads(reply.read().decode("utf-8") or "{}")


def llama_busy(log: Path = HOME / "llama-server.log") -> bool:
    """Check whether the most recent slot acquisition follows its last release."""
    try:
        with log.open("rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - 400_000))
            tail = handle.read().decode("utf-8", "replace")
    except OSError:
        return False
    return tail.rfind("launch_slot_") > tail.rfind("release")


def resolver():
    from modules.studio.imagegen.choose import plan as recipe_plan
    from modules.studio.imagegen.registry import Registry

    registry = Registry(HOME / "imagegen" / "registry.json")
    registry.load()
    return lambda name: recipe_plan(registry, name, allow_nsfw=True)


def build_plan(args) -> ablate.Plan:
    if args.plan:
        plan = ablate.load_plan(args.plan, resolver())
    else:
        bases = []
        if args.passport:
            bases += [ablate.from_passport(p) for p in args.passport]
        if args.model:
            recipe = resolver()(args.model)
            if not recipe.model_path:
                raise SystemExit("; ".join(recipe.warnings) or "нет модели")
            for prompt in args.prompt or []:
                bases.append(ablate.from_recipe(recipe, prompt, args.negative))
        if not bases:
            raise SystemExit(
                "нечего рисовать: дай план, --passport или --model с --prompt"
            )
        plan = ablate.Plan(
            name=args.name or "абляция", bases=bases, seeds=[1234], grid={}
        )
    if args.preset:
        plan.grid = {**ablate.PRESETS[args.preset], **plan.grid}
    if args.grid:
        plan.grid.update(ablate.parse_grid(args.grid))
    if args.seeds:
        plan.seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    if args.name:
        plan.name = args.name
    return plan


def report(folder: Path) -> None:
    results = ablate.read_results(folder)
    print(f"{folder}\n")
    print("скорость и память:")
    for name, count, seconds, vram in ablate.speed_table(results):
        print(f"  {name:48} {count:3} шт · {seconds:6.0f} с · {vram:5.1f} ГБ")
    rows = ablate.tally(folder)
    if rows:
        print("\nслепое сравнение (доля побед, ничья — половина):")
        for name, games, share in rows:
            print(f"  {name:48} {share * 100:5.1f}% из {games}")
    else:
        print("\nголосов ещё нет — меню «Рисование» → «Слепое сравнение»")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("plan", nargs="?", help="план .toml/.json")
    parser.add_argument(
        "--passport", action="append", help="база из паспорта прошлой картинки"
    )
    parser.add_argument("--model", help="модель из реестра")
    parser.add_argument("--prompt", action="append", help="промпт базы")
    parser.add_argument("--negative", default="")
    parser.add_argument("--preset", choices=sorted(ablate.PRESETS))
    parser.add_argument("--grid", action="append", help="ручка=a,b,c")
    parser.add_argument("--seeds", help="сиды через запятую")
    parser.add_argument("--name", help="имя прогона (папка)")
    parser.add_argument(
        "--limit", type=int, default=0, help="нарисовать не больше N (проба)"
    )
    parser.add_argument("--dry-run", action="store_true", help="только показать случаи")
    parser.add_argument(
        "--no-unload",
        action="store_true",
        help="не выгружать языковую модель (демон погашен)",
    )
    parser.add_argument(
        "--skip",
        action="append",
        default=[],
        help="не рисовать базы, чья метка содержит это",
    )
    parser.add_argument(
        "--panel", default=None, help="Optional local panel URL to release model memory"
    )
    parser.add_argument(
        "--report", metavar="ИМЯ", help="показать итоги прогона и голоса"
    )
    args = parser.parse_args()

    out_root = HOME / "imagegen" / "ablations"
    if args.report:
        report(run_folder(out_root, args.report))
        return 0
    plan = build_plan(args)
    for note in plan.notes:
        print("⚠", note)
    all_cases = ablate.cases(plan)
    folder = run_folder(out_root, plan.name)
    print(
        f"«{plan.name}»: баз {len(plan.bases)}, вариантов "
        f"{len({c.variant for c in all_cases})}, случаев {len(all_cases)}"
    )
    if args.dry_run:
        for case in all_cases:
            print(f"  {case.case:14} {case.variant}")
        return 0

    comfy_root, models_root = config()
    profile = ""
    if args.panel and not args.no_unload:
        try:
            status = panel("/api/status", url=args.panel)
        except (urllib.error.URLError, OSError) as error:
            raise SystemExit(
                f"панель демона не отвечает ({error}); если "
                f"демон погашен — запусти с --no-unload"
            ) from error
        runtime = status.get("runtime") or {}
        if int(runtime.get("queue") or 0) or llama_busy():
            raise SystemExit("Элиза сейчас отвечает — подожди конца хода")
        profile = str(runtime.get("profile") or "")

    from modules.studio.imagegen.engine import Request
    from modules.studio.imagegen.worker import run_worker

    def draw(request: dict) -> dict:
        fields = set(Request.__dataclass_fields__)
        clean = {k: v for k, v in request.items() if k in fields}
        clean["loras"] = [tuple(x) for x in clean.get("loras") or []]
        return run_worker(
            Request(**clean),
            comfy_root=comfy_root,
            models_root=models_root,
            out_dir=str(folder / "raw"),
            app_root=str(ROOT),
            log=lambda text: None,
        )

    stopping = {"now": False}

    def on_int(*_a) -> None:

        stopping["now"] = True
        print("\nостанавливаюсь после текущей картинки…")

    from ely.core.heavy import Busy, heavy_job

    job = heavy_job(HOME, f"абляция «{plan.name}»")
    try:
        job.__enter__()
    except Busy as busy:
        raise SystemExit(f"идёт другая тяжёлая задача — {busy}") from None
    previous = signal.signal(signal.SIGINT, on_int)
    try:
        released = False
        try:
            if profile:
                try:
                    answer = panel(
                        "/api/control",
                        {"action": "model_release", "reason": "абляция рисования"},
                        url=args.panel,
                    )
                except urllib.error.HTTPError:
                    answer = panel(
                        "/api/control", {"action": "model_stop"}, url=args.panel
                    )
                released = True
                print("языковая модель уступила память:", answer.get("result"))
            ablate.run(
                plan,
                folder,
                draw,
                limit=args.limit,
                stop=lambda: stopping["now"],
                skip=lambda c: any(
                    x.lower() in plan.bases[c.base].label.lower() for x in args.skip
                ),
            )
        finally:
            if released:
                answer = panel(
                    "/api/control",
                    {"action": "model_start", "profile": profile},
                    url=args.panel,
                )
                print("языковая модель возвращена:", answer.get("result"))
    finally:
        signal.signal(signal.SIGINT, previous)
        job.__exit__(None, None, None)
    print(f"\nконтакт-лист: {folder / 'index.html'}")
    report(folder)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
