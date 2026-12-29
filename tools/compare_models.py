"""Render a local comparison sheet for the selected image models."""

from __future__ import annotations

import argparse
import html
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]


ASKS = {
    "портрет": "close-up portrait of a woman, natural light, detailed skin",
    "фурри": "anthro red fox character, forest background, full body",
    "аниме": "anime girl with a sword, dynamic pose, cel shading",
    "пейзаж": "mountain lake at sunset, wide landscape, dramatic clouds",
    "предмет": "a worn leather backpack on a wooden table, product photo",
}
SEED = 20260910


def report(rows: list[dict], out: Path) -> Path:
    """Display images side by side for visual inspection."""
    parts = [
        "<!doctype html><html lang='ru'><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<title>Сравнение моделей</title>",
        "<style>body{background:#12151a;color:#e8ecf2;"
        "font:15px/1.5 system-ui;margin:24px}"
        "table{border-collapse:collapse}td,th{padding:6px;"
        "vertical-align:top;border-bottom:1px solid #232833}"
        "img{width:260px;border-radius:8px;display:block}"
        "</style>",
        "<h1>Чем модели отличаются</h1>",
        "<p>Общий seed для каждой задачи. "
        "Размер и шаги по умолчанию берутся из профиля модели.</p><div style='overflow:auto' role='region' aria-label='Сравнение' tabindex='0'><table>",
    ]
    titles = sorted({r["задача"] for r in rows})
    parts.append(
        "<tr><th>модель</th>"
        + "".join(f"<th>{html.escape(n)}</th>" for n in titles)
        + "</tr>"
    )
    for model in sorted({r["модель"] for r in rows}):
        own_ones = {r["задача"]: r for r in rows if r["модель"] == model}
        cells = []
        for task_row in titles:
            row = own_ones.get(task_row)
            if not row or not row.get("путь"):
                cells.append(
                    f"<td>{html.escape(str(row and row.get('беда') or '—'))[:80]}</td>"
                )
                continue
            uri = Path(row["путь"]).resolve().as_uri()
            label = html.escape(f"{model} — {task_row}")
            cells.append(
                f"<td><img src='{html.escape(uri)}' alt='{label}' loading='lazy'>"
                f"<small>{html.escape(str(row.get('числа', '')))}<br>"
                f"{row['секунды']:.0f} с</small></td>"
            )
        parts.append(
            f"<tr><td><b>{html.escape(model)}</b></td>" + "".join(cells) + "</tr>"
        )
    parts.append("</table></div></html>")
    out.write_text("\n".join(parts), encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry", action="store_true")
    parser.add_argument(
        "--steps", type=int, default=0, help="0 — родное число шагов каждой модели"
    )
    parser.add_argument(
        "--size", type=int, default=0, help="0 — родной размер каждой модели"
    )
    parser.add_argument("--only", default="", help="часть имени модели")
    parser.add_argument("--tasks", default="", help="через запятую")
    args = parser.parse_args()

    from contextlib import closing

    from ely.app import App
    from modules.studio.imagegen import auto

    with closing(App()) as app:
        return compare(app, auto, args)


def compare(app, auto, args):
    plugin = getattr(app.registry.plugins.get("imagegen"), "instance", None)
    if not plugin:
        raise SystemExit("Install and enable the imagegen module first")
    free = auto.free_ram_gb()
    tasks = {
        k: v for k, v in ASKS.items() if not args.tasks or k in args.tasks.split(",")
    }

    models_list = [
        m for m in plugin.registry.models() if args.only.lower() in m.name.lower()
    ]
    fit = [m for m in models_list if auto.fits(m, free)]
    heavy = [m for m in models_list if m not in fit]

    print(
        f"свободно {free:.1f} ГБ; моделей {len(models_list)}, "
        f"задач {len(tasks)} → {len(models_list) * len(tasks)} генераций"
    )
    if heavy:
        print(
            f"тяжелее свободной памяти ({len(heavy)}): "
            + ", ".join(m.name[:28] for m in heavy)
        )
        print("  они пойдут тоже, но медленно — веса будут подкачиваться")
    if args.dry:
        for m in models_list:
            print(f"  {m.size_gb:>6.1f} ГБ  {m.name}")
        return 0

    rows: list[dict] = []
    out_dir = app.cfg.paths.home / "imagegen" / "сравнение"
    out_dir.mkdir(parents=True, exist_ok=True)

    models_svc = app.registry.services.get("models")
    profile = getattr(models_svc, "current", "") if models_svc else ""
    if models_svc and profile:
        print(f"выгружаю языковую ({profile}) на время опыта")
        models_svc.model_stop()
    try:
        rows = run_it(plugin, app, models_list, tasks, args)
    finally:
        if models_svc and profile:
            print(f"возвращаю языковую ({profile})…")
            models_svc.model_start(profile)

    page = report(rows, out_dir / "сравнение.html")
    print(f"\nстраница: {page}")
    print("Открой её и размечай: что каждая модель делает лучше прочих.")
    return 0


def run_it(plugin, app, models_list, tasks, args) -> list[dict]:
    scope = plugin._scope()
    before = plugin._setting("draw_model", "")
    rows: list[dict] = []
    try:
        for model in models_list:
            app.store.set_user_setting(scope, "draw_model", model.name)
            check_src = plugin._setting("draw_model", "")
            if check_src != model.name:
                print(
                    f"  ! настройка не встала: просили {model.name[:28]}, "
                    f"стоит {check_src[:28]} — пропускаю"
                )
                continue
            for task_row, prompt in tasks.items():
                started = time.time()

                decided, overridden = plugin._chosen_model(model.name, prompt)

                print(
                    f"  {model.name[:34]:<36} {task_row:<9} "
                    f"решил: {decided[:26]} "
                    f"({model.steps or '?'} шагов, CFG {model.cfg or '?'}, "
                    f"{'×'.join(map(str, model.sizes[0])) if model.sizes else 'размер по умолчанию'})"
                    + ("  ПЕРЕБИТО МЕНЮ" if overridden else ""),
                    flush=True,
                )
                try:
                    answer = plugin.imagine_draw(
                        prompt=prompt,
                        model=model.name,
                        steps=args.steps,
                        width=args.size,
                        height=args.size,
                        seed=SEED,
                    )
                except Exception as error:
                    answer = f"упало: {error}"
                spent = time.time() - started
                path_of = ""
                for line in str(answer).splitlines():
                    if line.strip().startswith("файл:"):
                        path_of = line.partition(":")[2].strip()
                        break
                rows.append(
                    {
                        "модель": model.name,
                        "задача": task_row,
                        "секунды": spent,
                        "путь": path_of,
                        "числа": (
                            f"{model.steps or '?'} шагов, "
                            f"CFG {model.cfg or '?'}, "
                            f"{str(model.sampler or '?')[:12]}"
                        ),
                        "беда": "" if path_of else str(answer)[:120],
                    }
                )
                print(
                    f"      {'готово' if path_of else 'НЕ ВЫШЛО'} за {spent:.0f} с",
                    flush=True,
                )
    finally:
        app.store.set_user_setting(scope, "draw_model", before)
        print(f"настройка модели возвращена: «{before or 'пусто'}»")
    return rows


if __name__ == "__main__":
    raise SystemExit(main())
