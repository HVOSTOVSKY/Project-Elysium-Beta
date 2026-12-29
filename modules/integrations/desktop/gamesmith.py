"""Access the GameSmith library and game sessions through its CLI."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

_MODULE = Path(__file__).resolve()
_CHECKOUT = _MODULE.parts[-4:-1] == ("modules", "integrations", "desktop")
APP_ROOT = _MODULE.parents[3 if _CHECKOUT else 2]

def command(*args: str) -> tuple[list[str], Path | None]:
    if not os.environ.get("ELY_GAMESMITH_ROOT") and (APP_ROOT / "plugins/gamesmith/cli.py").is_file() and (APP_ROOT / "run.py").is_file():
        return [sys.executable, "-E", str(APP_ROOT / "run.py"), "gamesmith", *args], APP_ROOT
    root = Path(os.environ.get("ELY_GAMESMITH_ROOT", str(APP_ROOT)))
    if not root.is_absolute() or not (root / "gamesmith" / "__main__.py").is_file():
        raise ValueError("Пакет gamesmith не найден в Элизиуме")
    return [sys.executable, "-m", "gamesmith", *args], root.resolve()


def _child_command(*args: str):
    cmd, cwd = command(*args)
    if cmd[:2] == [sys.executable, "-m"]:
        cmd[1:1] = ["-E", "-s"]
    return cmd, cwd

def _workshop_call(*args: str, input_text: str | None = None) -> dict | list:
    cmd, cwd = _child_command("workshop", *args)
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=35,
                              input=input_text)
    except (OSError, subprocess.SubprocessError) as fault:
        raise ValueError(f"Мастерская GameSmith недоступна: {fault}") from fault
    if proc.returncode:
        raise ValueError((proc.stderr or "Мастерская GameSmith завершилась с ошибкой").strip()[:400])
    try:
        result = json.loads(proc.stdout)
    except ValueError as fault:
        raise ValueError("GameSmith вернул некорректный разбор игры") from fault
    if not isinstance(result, (dict, list)):
        raise ValueError("GameSmith вернул некорректный разбор игры")
    return result

def workshop_inspect(query: str) -> str:
    data = _workshop_call("inspect", f"--query={query.strip()[:120]}")
    if not isinstance(data, dict):
        raise ValueError("GameSmith вернул некорректный разбор игры")
    lines = [f"Игра: {data.get('name', '')}; движок: {data.get('engine', '')}."]
    modding = data.get('modding')
    if isinstance(modding, dict):
        lines.append(f"Файлов просмотрено: {modding.get('files_scanned', 0)}"
                     + (" (достигнут предел обхода)." if modding.get('truncated') else "."))
        lines.append("Признаки: " + "; ".join(str(x) for x in modding.get('evidence', [])[:10]))
        lines.append("Путь моддинга: " + str(modding.get('route', ''))[:500])
        lines.append("Порядок работы: " + "; ".join(str(x) for x in modding.get('steps', [])[:8]))
        lines.append("Ограничение: " + str(modding.get('limit', ''))[:500])
        lines.append("Примеры файлов: " + ", ".join(str(x) for x in modding.get('sample_paths', [])[:40]))
        if modding.get('documentation'):
            lines.append("Документация движка: " + str(modding['documentation'])[:250])
    if data.get("protected"):
        lines.append(str(data.get("message") or "Данные игры защищены; разбор недоступен."))
    if data.get("memory_scan"):
        lines.append("Для этой игры доступен ручной поиск числовых значений в памяти во время запуска.")
    loader = data.get("loader")
    if isinstance(loader, dict):
        phase = {"missing": "не установлен", "broken": "файлы неполные",
                 "degraded": "загрузился, но меню не открылось",
                 "installed": "файлы на месте, запуск не проверен",
                 "started": "запускался в игре", "unmanaged": "установлен вне GameSmith"}.get(
                     str(loader.get("phase")), "состояние неизвестно")
        lines.append(f"Загрузчик {str(loader.get('name') or '')[:80]}: {phase}. "
                     f"Клавиши: {str(loader.get('hotkeys') or '')[:120]}.")
    for row in (data.get("memory_findings") or [])[:20]:
        if isinstance(row, dict):
            lines.append(f"Найденное игроком: {str(row.get('label') or '')[:60]} — "
                         f"{str(row.get('dtype') or '')[:15]}, пример {row.get('sample')}.")
    for key, title in (("switches", "Переключатели"), ("variables", "Переменные"),
                       ("items", "Предметы")):
        rows = data.get(key) or []
        if rows:
            lines.append(title + ": " + "; ".join(
                f"#{r.get('id')} [{r.get('k', '')}] {str(r.get('n') or '')[:60]} "
                f"({str(r.get('ctx') or '')[:100]})"
                for r in rows[:15] if isinstance(r, dict)))
    if data.get("actions"):
        lines.append("Готовые действия: " + ", ".join(str(a.get("label")) for a in data["actions"][:20]))
    return "\n".join(lines)[:10000]

def mod_guide(query: str) -> str:
    data = _workshop_call("guide", f"--query={query.strip()[:120]}")
    if not isinstance(data, dict) or not isinstance(data.get('workflow'), list):
        raise ValueError("GameSmith не вернул руководство по движку")
    lines = [f"Моддинг игры «{data.get('game', '')}» · {data.get('engine', '')}",
             str(data.get('status') or ''), "Общие шаги:"]
    lines.extend(f"{i}. {item}" for i, item in enumerate(data.get('common', [])[:10], 1))
    lines.append("По этому движку и установке:")
    lines.extend(f"{i}. {item}" for i, item in enumerate(data['workflow'][:15], 1))
    lines.append("Как проверить:")
    lines.extend(f"• {item}" for item in data.get('verify', [])[:8])
    if data.get('evidence'):
        lines.append("Найдено: " + "; ".join(str(x) for x in data['evidence'][:10]))
    if data.get('sample_paths'):
        lines.append("Файлы для дальнейшего разбора: " + ", ".join(str(x) for x in data['sample_paths'][:25]))
    if data.get('docs'):
        lines.append("Документация: " + "; ".join(str(x) for x in data['docs'][:5]))
    return "\n".join(lines)[:14000]

def game_file(query: str, relative_path: str) -> str:
    data = _workshop_call("read", f"--query={query.strip()[:120]}",
                          f"--file={relative_path.strip()[:300]}")
    if not isinstance(data, dict) or not isinstance(data.get('content'), str):
        raise ValueError("GameSmith не вернул текст файла игры")
    return f"Файл {data.get('path', '')} ({data.get('size', 0)} байт):\n{data['content']}"

def mod_draft(query: str, name: str, filename: str, code: str) -> str:
    if not code.strip() or len(code.encode('utf-8')) > 64 * 1024:
        raise ValueError("Исходник должен содержать от 1 до 64 КБ текста")
    data = _workshop_call("draft", f"--query={query.strip()[:120]}",
                          f"--name={name.strip()[:80]}", f"--file={filename.strip()[:100]}",
                          input_text=code)
    if not isinstance(data, dict) or data.get('status') != 'исходник; требуется сборка или подтверждённый загрузчик':
        raise ValueError("GameSmith не подтвердил черновик исходника")
    return (f"Исходник «{data.get('name', name)}» сохранён: {data.get('path', '')}. "
            "Он не установлен в игру; проверь сборку и механизм загрузки перед установкой.")

def workshop_add(query: str, label: str, kind: str, target: int, value: int) -> str:
    args = ["add", f"--query={query.strip()[:120]}", f"--label={label.strip()[:60]}",
            f"--kind={kind.strip()[:40]}"]
    if kind != "gold_add":
        args.append(f"--target={target}")
    if not kind.startswith("switch"):
        args.append(f"--value={value}")
    result = _workshop_call(*args)
    if not isinstance(result, dict) or result.get("label") != label.strip():
        raise ValueError("GameSmith не подтвердил игровое действие")
    return f"Готово: «{label}» появится в F10 при следующем запуске игры."

def workshop_script(query: str, name: str, code: str) -> str:
    if not code.strip() or len(code.encode('utf-8')) > 32_000:
        raise ValueError("JS-мод должен содержать от 1 до 32 000 байт кода")
    result = _workshop_call("script", f"--query={query.strip()[:120]}",
                            f"--name={name.strip()[:100]}", input_text=code)
    if not isinstance(result, dict) or result.get("enabled") is not False \
            or result.get("generated") is not True:
        raise ValueError("GameSmith не подтвердил черновик мода")
    return (f"Черновик «{result.get('name', name)}» готов. Исходник и файлы видны "
            "в GameSmith → Моды; мод начнёт работать после включения там.")

def _mods_call(action: str, query: str, order: str = "", **options: str) -> list | dict:
    cmd, cwd = _child_command("mods", action, f"--query={query.strip()[:120]}",
                       *([f"--order={order}"] if order else []),
                       *(f"--{key.replace('_', '-')}={value[:200]}" for key, value in options.items()))
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=35)
    except (OSError, subprocess.SubprocessError) as fault:
        raise ValueError(f"Менеджер модов GameSmith недоступен: {fault}") from fault
    if proc.returncode:
        raise ValueError((proc.stderr or "Менеджер модов завершился с ошибкой").strip()[:400])
    try:
        result = json.loads(proc.stdout)
    except ValueError as fault:
        raise ValueError("GameSmith вернул некорректный список модов") from fault
    if not isinstance(result, (dict, list)):
        raise ValueError("GameSmith вернул некорректный список модов")
    return result

def mods_report(query: str) -> str:
    mods = _mods_call("list", query)
    conflicts = _mods_call("conflicts", query)
    if not isinstance(mods, list) or not isinstance(conflicts, list):
        raise ValueError("GameSmith вернул некорректный список модов")
    lines = ["Порядок файлов от низкого приоритета к высокому:"]
    for row in mods[:150]:
        if isinstance(row, dict):
            lines.append(f"{row.get('priority', 0) + 1}. {str(row.get('name', ''))[:80]} "
                         f"[id={row.get('id', '')}]: "
                         f"{'включён' if row.get('enabled') else 'выключен'}")
    lines.append(f"Конфликтных путей: {len(conflicts)}.")
    by_id = {row.get("id"): row.get("name") for row in mods if isinstance(row, dict)}
    for row in conflicts[:50]:
        if isinstance(row, dict):
            owners = " → ".join(str(by_id.get(mid, mid))[:50] for mid in row.get("mods", []))
            lines.append(f"{str(row.get('path', ''))[:160]}: {owners}; "
                         f"победитель {by_id.get(row.get('winner'), 'нет')}; "
                         f"{'занят вне GameSmith' if row.get('external') else 'управляется GameSmith'}")
    lines.append("Порядок ESP/ESM/ESL проверяется отдельным планом GameSmith (action='plugins').")
    return "\n".join(lines)[:10000]

def mods_reorder(query: str, ids: str) -> str:
    parts = [part.strip() for part in ids.split(",")]
    if not parts or len(parts) > 500 or any(not part or len(part) > 32 for part in parts):
        raise ValueError("Укажи ID всех модов через запятую")
    result = _mods_call("reorder", query, ",".join(parts))
    if not isinstance(result, list) or [row.get("id") for row in result] != parts:
        raise ValueError("GameSmith не подтвердил новый порядок модов")
    return "Порядок файлов модов сохранён. Проверь план ESP/ESM/ESL отдельно."

def plugins_report(query: str) -> str:
    report = _mods_call("plugin-plan", query)
    if not isinstance(report, dict) or not isinstance(report.get("order"), list):
        raise ValueError("GameSmith не вернул план порядка плагинов")
    lines = ["План ESP/ESM/ESL (сверху вниз):"]
    lines += [f"{index}. {name}" for index, name in enumerate(report["order"][:300], 1)]
    for row in report.get("plugins", [])[:300]:
        if isinstance(row, dict) and row.get("masters"):
            lines.append(f"{row.get('name')}: мастера {', '.join(row['masters'][:20])}")
    if report.get("errors"):
        lines += ["Ошибки:"] + [str(item)[:200] for item in report["errors"][:30]]
    if report.get("rules"):
        lines += ["Правила:"] + [f"{row.get('plugin')} после {row.get('after')}: "
                                  f"{str(row.get('reason') or '')[:120]}"
                                  for row in report["rules"][:100] if isinstance(row, dict)]
    if not report.get("config_ready"):
        lines.append("Префикс Steam не найден; сначала запусти игру один раз.")
    lines.append("GameSmith проверяет зависимости и циклы; смысловые конфликты оцени отдельно.")
    return "\n".join(lines)[:14000]

def plugin_rule(query: str, plugin: str, after: str, reason: str) -> str:
    result = _mods_call("plugin-rule", query, plugin=plugin, after=after, reason=reason)
    if not isinstance(result, dict) or result.get("plugin") != plugin or result.get("after") != after:
        raise ValueError("GameSmith не подтвердил правило порядка")
    return f"Правило сохранено: {plugin} после {after}. Теперь проверь план плагинов."

def plugin_sort(query: str) -> str:
    result = _mods_call("plugin-apply", query)
    if not isinstance(result, dict) or not isinstance(result.get("order"), list):
        raise ValueError("GameSmith не подтвердил сортировку плагинов")
    return ("Порядок ESP/ESM/ESL применён; копия прежнего plugins.txt: "
            + str(result.get("backup") or "без изменений"))

def open_launcher(query: str, home: Path, port: int, play: bool = False, *, bridge=None) -> str:
    from re import fullmatch

    query = query.strip()
    args: tuple[str, ...]
    if fullmatch(r"steam:[1-9][0-9]{0,9}", query):
        args = ("ui", f"--steam-appid={query.removeprefix('steam:')}")
    else:
        args = ("ui", f"--select={query[:120]}") if query else ("ui",)
    if play:
        args = (*args, "--play")
    cmd, cwd = _child_command(*args)
    from ely.workstation import game_launcher_env
    env = game_launcher_env(home, port, bridge)
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, start_new_session=True)
    try:
        code = proc.wait(timeout=0.25)
    except subprocess.TimeoutExpired:
        from threading import Thread

        def reap() -> None:
            try:
                proc.wait()
            except (OSError, subprocess.SubprocessError):
                pass

        Thread(target=reap, daemon=True).start()
        return "Открываю GameSmith."
    if code:
        raise ValueError(f"GameSmith завершился с кодом {code}")
    return "Команда открытия GameSmith выполнена."

def _library_names(query: str) -> list[str]:
    """Find Steam and local game titles to launch by query."""
    cmd, cwd = _child_command("library", "--limit", "20", f"--query={query[:120]}")
    try:
        rows = json.loads(subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                                         timeout=8, check=True).stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as fault:
        raise ValueError(f"Не удалось прочитать GameSmith: {fault}") from fault
    return [r["name"] for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str)]

def play_game(query: str, home: Path, port: int, allow_download: bool = False,
              steam: str = "ask", *, bridge=None) -> dict:

    if steam not in ("ask", "close", "keep"):
        raise ValueError("steam: ask, close или keep")
    args = ["play", f"--query={query.strip()[:600]}", f"--steam={steam}"]
    if allow_download:
        args.append("--allow-download")
    cmd, cwd = _child_command(*args)

    from ely.workstation import game_launcher_env
    env = game_launcher_env(home, port, bridge)
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as fault:
        raise ValueError(f"Запуск не дождался ответа: {fault}") from fault
    if proc.returncode not in (0, 3):
        raise ValueError((proc.stderr or "Запустить не получилось").strip()[-400:])
    try:
        result = json.loads(proc.stdout)
    except ValueError as fault:
        raise ValueError("GameSmith вернул непонятный ответ о запуске") from fault
    if not isinstance(result, dict):
        raise ValueError("GameSmith вернул непонятный ответ о запуске")
    return result

def play(query: str, home: Path, port: int, *, bridge=None) -> str:

    query = query.strip()
    if not query:
        raise ValueError("Какую игру запустить?")
    names = _library_names(query)
    exact = [n for n in names if n.casefold() == query.casefold()]
    pick = exact[0] if len(exact) == 1 else (names[0] if len(names) == 1 else None)
    if pick is None:
        if not names:
            raise ValueError(f"В библиотеке GameSmith нет игры «{query}».")
        raise ValueError("Подходит несколько игр: " + ", ".join(names[:8]) + ". Какую запустить?")
    got = play_game(pick, home, port, bridge=bridge)
    if got.get("need"):

        return (f"«{pick}» пока не запущена: нужно согласие хозяина — {got.get('text')}. "
                "Нажми «Играть» в Игровом центре, там спросят.")
    return f"Передала запрос на запуск «{pick}»."

KIND_WORD = {"continue": "продолжить", "new": "новое", "return": "вернуться", "tried": "пробовал"}

def suggest_rows(mood: str, minutes: int, limit: int) -> list[dict]:
    """Return game suggestions with title, type, reason and compatibility."""
    args = ["library", "--suggest", "--limit", str(max(1, min(30, limit)))]
    if minutes:
        args += ["--minutes", str(max(5, min(600, int(minutes))))]
    args.append(f"--mood={mood.strip()[:160]}")
    cmd, cwd = _child_command(*args)
    try:
        rows = json.loads(subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                                         timeout=8, check=True).stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as fault:
        raise ValueError(f"Не удалось прочитать GameSmith: {fault}") from fault
    keys = ("name", "engine", "label", "kind", "why", "fits", "usual_minutes", "last_note")
    return [{k: r.get(k) for k in keys} for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str)]

def suggest_report(mood: str, minutes: int, limit: int) -> str:
    """Suggest games based on progress, play time and mood via gamesmith library --suggest."""
    rows = suggest_rows(mood, minutes, min(12, limit))
    lines = [f"{r['name']} — {KIND_WORD.get(str(r.get('kind') or ''), '')}: {r.get('why', '')}".strip() for r in rows]
    return "\n".join(lines) or "В библиотеке GameSmith пока нечего предложить."

_CARD_TEXT = ("key", "name", "engine", "run", "source", "appid", "last_note")
_CARD_ART = ("capsule", "hero", "logo", "header", "icon")
_CARD_NUM = ("launches", "minutes", "notes", "mods", "mods_on")

def hub_cards(query: str) -> list[dict]:

    cmd, cwd = _child_command("library", "--cards", f"--query={query[:120]}")
    try:
        result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=15, check=True)
        rows = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as fault:
        raise ValueError(f"Не удалось прочитать GameSmith: {fault}") from fault
    if not isinstance(rows, list):
        raise ValueError("GameSmith вернул некорректный список")
    out = []
    for row in rows:
        if not isinstance(row, dict) or not str(row.get("name") or "").strip():
            continue
        card: dict = {k: str(row.get(k) or "") for k in _CARD_TEXT}
        card.update({k: (str(row[k]) if row.get(k) and Path(str(row[k])).is_file() else "")
                     for k in _CARD_ART})
        card.update({k: int(row.get(k) or 0) for k in _CARD_NUM})
        card["last_played"] = float(row.get("last_played") or 0)
        card["protected"] = bool(row.get("protected"))
        out.append(card)
    return out

def _cli_json(*args: str, timeout: int = 20) -> dict | list:
    cmd, cwd = _child_command(*args)
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as fault:
        raise ValueError(f"GameSmith недоступен: {fault}") from fault
    if proc.returncode:
        raise ValueError((proc.stderr or "GameSmith завершился с ошибкой").strip()[:400])
    try:
        return json.loads(proc.stdout)
    except ValueError as fault:
        raise ValueError("GameSmith вернул некорректный ответ") from fault

def game_detail(root: str) -> dict:

    raw = _cli_json("library", f"--detail={root[:600]}")
    if not isinstance(raw, dict):
        raise ValueError("GameSmith вернул некорректную карточку")
    rows = lambda key: [r for r in raw.get(key) or [] if isinstance(r, dict)]  # noqa: E731
    return {
        "key": str(raw.get("key") or root),
        "launch": [{"what": str(r.get("what") or "")[:300], "why": str(r.get("why") or "")[:600]}
                   for r in rows("launch")[:30]],
        "warnings": [str(w)[:400] for w in (raw.get("warnings") or [])[:10]],
        "mods": [{"id": str(r.get("id") or ""), "name": str(r.get("name") or "")[:120],
                  "enabled": bool(r.get("enabled")), "files": int(r.get("files") or 0),
                  "conflicts": int(r.get("conflicts") or 0),
                  "paths": [str(p)[:200] for p in (r.get("paths") or [])[:8]],
                  "issue": str(r.get("issue") or "")[:400],
                  "clash_with": [str(n)[:80] for n in (r.get("clash_with") or [])[:8]]}
                 for r in rows("mods")[:300] if r.get("id")],
        "profiles": {"active": str((raw.get("profiles") or {}).get("active") or "")[:80],
                     "list": [str(n)[:80] for n in ((raw.get("profiles") or {}).get("list") or [])[:30]]},
        "plugin_order": bool(raw.get("plugin_order")),
        "locked": bool(raw.get("locked")),
        "sessions": [{"started": float(r.get("started") or 0), "minutes": int(r.get("minutes") or 0),
                      "state": str(r.get("state") or "")} for r in rows("sessions")[:12]],
        "notes": [{"created": float(r.get("created") or 0), "text": str(r.get("text") or "")[:700]}
                  for r in rows("notes")[:20]],
    }

def game_act(op: str, root: str, arg: str) -> dict:

    query = f"--query={root[:600]}"
    if op in ("mod_on", "mod_off"):
        _cli_json("mods", "enable" if op == "mod_on" else "disable", query, f"--id={arg[:32]}")
    elif op in ("mod_up", "mod_down"):
        order = [m["id"] for m in game_detail(root)["mods"]]
        if arg not in order:
            raise ValueError("Такого мода у игры нет")
        i = order.index(arg)
        j = i - 1 if op == "mod_up" else i + 1
        if 0 <= j < len(order):
            order[i], order[j] = order[j], order[i]
            _cli_json("mods", "reorder", query, f"--order={','.join(order)}")
    elif op == "note":
        _cli_json("progress", query, f"--add={arg.strip()[:700]}")
    elif op == "set":
        try:
            want = json.loads(arg)
        except ValueError as fault:
            raise ValueError("Настройка не разобрана") from fault
        _cli_json("settings", "set", query, f"--key={str(want.get('key') or '')[:40]}",
                  f"--value={json.dumps(want.get('value'), ensure_ascii=False)[:600]}")
        return game_settings(root)
    elif op == "do":
        if arg not in GAME_OPS:
            raise ValueError("Неизвестное действие с игрой")

        done = _cli_json("settings", "do", query, f"--op={arg}", timeout=240)
        message = str(done.get("message") or "")[:600] if isinstance(done, dict) else ""
        if arg == "forget":
            return {"message": message, "forgotten": True}
        return dict(game_settings(root), message=message)
    elif op.startswith("lib_"):
        return library_act(op, arg)
    elif op.startswith("proton_"):
        return proton_act(op, arg)
    elif op.startswith(("mod_inspect", "mod_install", "profile_", "plugin_")):
        return _mods_act(op, root, arg)
    elif op.startswith("mem_"):
        from .gamesmith_mem import mem_act
        return mem_act(op[4:], root, arg)
    elif op in ("cheat_remove", "cheat_install"):
        if op == "cheat_remove":
            _cli_json("cheats", "remove", query, f"--label={arg[:60]}")
        else:
            _cli_json("cheats", "install", query, timeout=240)
        return unity_cheats(root)
    else:
        raise ValueError("Неизвестное действие с игрой")
    return game_detail(root)

def _mod_path(path: object) -> str:
    path = str(path or "").strip()
    if not Path(path).is_absolute() or not Path(path).exists():
        raise ValueError("Нужен полный путь к архиву или папке мода")
    return path[:1000]

def _mods_act(op: str, root: str, arg: str) -> dict:

    query = f"--query={root[:600]}"
    if op == "mod_inspect":
        want = json.loads(arg) if arg.strip().startswith("{") else {"path": arg}
        arg = _mod_path(want.get("path"))
        extra = [f"--target={str(want['target'])[:200]}"] if want.get("target") is not None else []
        raw = _cli_json("mods", "inspect", query, f"--file={arg}", *extra, timeout=120)
        if not isinstance(raw, dict):
            raise ValueError("GameSmith вернул некорректный разбор")
        strs = lambda key, n: [str(x)[:300] for x in (raw.get(key) or [])[:n]]  # noqa: E731
        dests = list((raw.get("files") or {}).values()) + list(raw.get("extra") or {})
        return {"plan": {"kind": str(raw.get("kind") or ""), "label": str(raw.get("label") or "")[:120],
                         "name": str(raw.get("name") or "")[:100], "target": str(raw.get("target") or "")[:200],
                         "strip": str(raw.get("strip") or "")[:200], "count": int(raw.get("count") or 0),
                         "dests": [str(d)[:300] for d in dests[:12]], "skip": strs("skip", 10),
                         "warnings": strs("warnings", 6), "notes": strs("notes", 6), "ok": raw.get("ok") is True,
                         "path": arg}}
    if op == "mod_install":
        try:
            want = json.loads(arg)
        except ValueError as fault:
            raise ValueError("Установка не разобрана") from fault
        extra = [f"--target={str(want['target'])[:200]}"] if want.get("target") is not None else []
        entry = _cli_json("mods", "import", query, f"--file={_mod_path(want.get('path'))}",
                          f"--name={str(want.get('name') or '').strip()[:100]}", *extra, timeout=1800)
        name = str(entry.get("name") or "") if isinstance(entry, dict) else ""
        message = f"«{name}» поставлен (выключен)."
        if want.get("enable") is True and isinstance(entry, dict) and entry.get("id"):
            try:
                _cli_json("mods", "enable", query, f"--id={str(entry['id'])[:32]}", timeout=240)
                message = f"«{name}» поставлен и включён."
            except ValueError as fault:
                message = f"«{name}» поставлен, но не включён: {fault}"
        return dict(game_detail(root), message=message)
    if op in ("profile_save", "profile_apply"):
        _cli_json("mods", op.replace("_", "-"), query, f"--profile={arg.strip()[:80]}", timeout=240)
        return dict(game_detail(root), message=f"Профиль «{arg.strip()[:80]}» "
                    + ("сохранён." if op == "profile_save" else "применён."))
    if op in ("plugin_plan", "plugin_apply"):
        done = _cli_json("mods", op.replace("_", "-"), query, timeout=120)
        raw = _cli_json("mods", "plugin-plan", query) if op == "plugin_apply" else done
        if not isinstance(raw, dict):
            raise ValueError("GameSmith вернул некорректный порядок")
        message = ""
        if op == "plugin_apply" and isinstance(done, dict):
            message = "Порядок записан в plugins.txt." if done.get("changed") else "Порядок уже такой."
        return {"plugins": {"order": [str(n)[:120] for n in (raw.get("order") or [])[:400]],
                            "errors": [str(e)[:300] for e in (raw.get("errors") or [])[:10]],
                            "rules": len(raw.get("rules") or []),
                            "config_ready": raw.get("config_ready") is True}, "message": message}
    raise ValueError("Неизвестное действие с модами")

def library_act(op: str, arg: str) -> dict:

    action = {"lib_rescan": "rescan", "lib_add_root": "add-root", "lib_remove_root": "remove-root",
              "lib_add_game": "add-game"}.get(op)
    if not action:
        raise ValueError("Неизвестное действие с библиотекой")
    args = [] if action == "rescan" else [f"--path={_mod_path(arg) if action != 'remove-root' else arg[:1000]}"]
    got = _cli_json("lib", action, *args, timeout=300)
    if not isinstance(got, dict):
        raise ValueError("GameSmith вернул некорректный ответ")
    if action == "add-game":
        return {"message": f"Добавлена: {str(got.get('name') or '')[:120]} — {str(got.get('label') or '')[:120]}."}
    new = [str(n)[:120] for n in (got.get("new") or [])[:20]]
    message = (f"В библиотеке игр: {int(got.get('total') or 0)}"
               + (f", новые: {', '.join(new)}" if new else ", новых нет")
               + (f"; убрано из библиотеки: {int(got['forgotten'])} (файлы не тронуты)" if got.get("forgotten") else "")
               + ".")
    return {"message": message}

def system_rows(force: bool = False) -> dict:

    raw = _cli_json("lib", "system", *(["--force"] if force else []), timeout=60)
    if not isinstance(raw, dict):
        raise ValueError("GameSmith вернул некорректную проверку")
    rows: list[dict] = [{"kind": "line", "name": str(x)[:300]} for x in (raw.get("lines") or [])[:10]]
    for t in (raw.get("tools") or [])[:20]:
        rows.append({"kind": "tool", "name": str(t.get("tool") or "")[:40], "text": str(t.get("why") or "")[:200],
                     "ok": t.get("ok") is True, "hint": str(t.get("hint") or "")[:200]})
    run = raw.get("runtimes") or {}
    for key, label in (("proton", "Proton"), ("nwjs", "NW.js"), ("steam", "Steam")):
        items = [str(x)[:120] for x in (run.get(key) or [])[:8]]
        rows.append({"kind": "runtime", "name": label, "text": ", ".join(items) or "не найден", "ok": bool(items)})
    rows += [{"kind": "kernel", "name": str(x)[:300]} for x in (raw.get("kernel") or [])[:6]]
    rows += [{"kind": "root", "name": str(r.get("path") or "")[:600], "text": f"игр: {int(r.get('games') or 0)}",
              "path": str(r.get("path") or "")[:600]} for r in (raw.get("roots") or [])[:30]]
    rows += [{"kind": "folder", "name": str(f.get("name") or "")[:40], "path": str(f.get("path") or "")[:600]}
             for f in (raw.get("folders") or [])[:6]]
    return {"rows": rows}

def _mb(n: object) -> int:
    return round(int(n or 0) / 1e6) if isinstance(n, (int, float)) else 0

def _day(at: object) -> str:
    """Normalize release dates from protonman timestamps and GitHub ISO strings."""
    if isinstance(at, (int, float)) and at > 0:
        return time.strftime("%d.%m.%Y", time.localtime(at))
    return str(at or "")[:10]

def proton_rows(force: bool = False) -> dict:

    raw = _cli_json("proton", "status", *(["--force"] if force else []), timeout=60)
    if not isinstance(raw, dict):
        raise ValueError("GameSmith вернул некорректный ответ о Proton")
    rows: list[dict] = []
    got_job = raw.get("job")
    job: dict = got_job if isinstance(got_job, dict) else {}
    if job.get("state"):
        rows.append({"kind": "job", "state": str(job["state"])[:20], "name": str(job.get("tag") or "")[:80],
                     "done": _mb(job.get("done")), "total": _mb(job.get("total")),
                     "text": str(job.get("message") or "")[:300]})
    rows.append({"kind": "auto", "ok": raw.get("auto") is True, "name": "Обновлять сам"})
    for u in (raw.get("updates") or [])[:6]:
        rows.append({"kind": "update", "family": str(u.get("family") or "")[:20], "name": str(u.get("tag") or "")[:80],
                     "label": str(u.get("label") or "")[:60], "size": _mb(u.get("size")),
                     "published": _day(u.get("published")), "text": str(u.get("newest_installed") or "")[:80]})
    for a in (raw.get("advice") or [])[:20]:
        rows.append({"kind": "advice", "family": str(a.get("family") or "")[:20], "name": str(a.get("tag") or "")[:80],
                     "game": str(a.get("game") or "")[:120], "text": str(a.get("why") or "")[:400],
                     "size": _mb(a.get("size"))})
    old = {str(c.get("name")): _mb(c.get("bytes")) for c in (raw.get("cleanup") or []) if isinstance(c, dict)}
    for b in (raw.get("installed") or [])[:40]:
        name = str(b.get("name") or "")[:120]
        rows.append({"kind": "build", "name": name, "where": str(b.get("kind") or "")[:20],
                     "held": [str(h)[:160] for h in (b.get("held_by") or [])[:6]],
                     "removable": b.get("removable") is True, "old": name in old, "size": old.get(name, 0),
                     "path": str(b.get("path") or "")[:600]})
    return {"rows": rows, "offline": raw.get("offline") is True, "checked": int(raw.get("checked") or 0),
            "target": str(raw.get("target") or "")[:600]}

def proton_act(op: str, arg: str) -> dict:

    if op == "proton_install":
        try:
            want = json.loads(arg)
        except ValueError as fault:
            raise ValueError("Не понял, какую сборку ставить") from fault
        family, tag = str(want.get("family") or "")[:20], str(want.get("tag") or "")[:80]
        _cli_json("proton", "start", f"--family={family}", f"--tag={tag}", timeout=60)
        return {"message": f"Ставлю {tag} — прогресс во вкладке Proton."}
    if op == "proton_remove":
        got = _cli_json("proton", "remove", "--names", arg[:120])
        gone = got.get("removed") if isinstance(got, dict) else []
        return {"message": f"В корзине: {', '.join(str(g) for g in gone or [])}. Вернуть можно из корзины."}
    if op == "proton_auto":
        on = arg == "on"
        _cli_json("proton", "auto", *(["--on"] if on else []))
        return {"message": "Новые сборки буду ставить сама." if on else "Буду только сообщать о новых сборках."}
    raise ValueError("Неизвестное действие с Proton")

GAME_OPS = ("stop", "forget", "log", "loader_install", "loader_remove", "revert_patch", "restore_steam", "index")

def game_settings(root: str) -> dict:
    """Expose GameSmith preferences in the settings tab."""
    raw = _cli_json("settings", "show", f"--query={root[:600]}")
    if not isinstance(raw, dict):
        raise ValueError("GameSmith вернул некорректные настройки")
    return raw

def unity_cheats(query: str) -> dict:

    raw = _cli_json("cheats", "menu", f"--query={query[:600]}")
    if not isinstance(raw, dict):
        raise ValueError("GameSmith вернул некорректное меню")
    return {
        "backend": str(raw.get("backend") or ""), "plugin": str(raw.get("plugin") or ""),
        "interop": bool(raw.get("interop")), "ue4ss": bool(raw.get("ue4ss")),
        "cheats": [{"label": str(c.get("label") or "")[:60], "type": str(c.get("type") or "")[:160],
                    "field": str(c.get("field") or "")[:80], "kind": str(c.get("kind") or ""),
                    "value": float(c.get("value") or 0), "reach": str(c.get("reach") or "")[:200]}
                   for c in (raw.get("cheats") or [])[:80] if isinstance(c, dict)],
    }

RECON_NUDGE = 12
_RECON: dict[str, list[float]] = {}

def _recon_note(game: str) -> str:
    now = time.time()
    seen = _RECON.get(game)
    if not seen or now - seen[1] > 1800:
        seen = [0, now]
    seen = [seen[0] + 1, now]
    _RECON[game] = seen
    if seen[0] < RECON_NUDGE:
        return ""

    return (f"\n\n[Разбор: {int(seen[0])} вызовов подряд без пунктов. "
            "Что уже нашла — добавь сейчас через gamesmith_unity_cheat, потом ищи дальше.]")

def unity_code(game: str, find: str, cls: str) -> str:
    """Provide Eliza with a code map, keyword search or class lookup."""
    query = f"--query={game[:600]}"
    if cls.strip():
        got = _cli_json("cheats", "class", query, f"--cls={cls.strip()[:160]}")
    elif find.strip():
        got = _cli_json("cheats", "search", query, f"--words={find.strip()[:200]}")
    else:
        got = _cli_json("cheats", "map", query)
    text = str(got.get("text") or "") if isinstance(got, dict) else ""
    if not find.strip() and not cls.strip():
        menu = unity_cheats(game)
        text += "\n\nПлагин меню: " + menu["plugin"] + (

            "." if menu["backend"] == "ue4ss" else ". В меню F10 сейчас: " + (
            "; ".join(f"{c['label']} ({c['kind']} {c['value']:g})" for c in menu["cheats"]) or "пусто"))
    return text[:9000] + _recon_note(game)

def unity_cheat_add(query: str, cls: str, field: str, label: str, kind: str, value: float,
                    reach: str = "") -> dict:
    args = ["cheats", "add", f"--query={query[:600]}", f"--cls={cls[:160]}", f"--field={field[:80]}",
            f"--label={label[:60]}", f"--kind={kind[:10]}", f"--value={float(value)}"]
    if reach.strip():
        args.append(f"--reach={reach.strip()[:300]}")
    got = _cli_json(*args)
    if not isinstance(got, dict) or got.get("field") != field:
        raise ValueError("GameSmith не подтвердил пункт меню")
    _RECON.pop(query, None)
    return got

def public_rows(action: str, query: str, limit: int) -> list[dict]:
    if action not in ("library", "recommend", "status", "history", "progress"):
        raise ValueError("Неизвестный раздел GameSmith")
    limit = max(1, min(100, limit))
    section = "history" if action in ("history", "status") else ("progress" if action == "progress" else "library")
    args = [section, "--limit", str(limit)]
    if action == "recommend":
        args.append("--recommend")
    if action in ("library", "recommend"):
        args.append("--local")
    if action == "status":
        args.append("--active")
    args.append(f"--query={query[:120]}")
    cmd, cwd = _child_command(*args)
    try:
        result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                                timeout=8, check=True)
        rows = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as fault:
        raise ValueError(f"Не удалось прочитать GameSmith: {fault}") from fault
    if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get("name"), str)
                                         or not r["name"].strip() for r in rows):
        raise ValueError("GameSmith вернул некорректный список")
    if action == "progress":
        for row in rows:
            text = row.get("text")
            session = row.get("session_id")
            if not isinstance(text, str) or not text.strip() or len(text) > 700 \
                    or (session is not None and (type(session) is not int or session <= 0)):
                raise ValueError("GameSmith вернул неполную заметку")
            _check_time(row.get("created"))
        return [{key: row.get(key) for key in ("name", "created", "session_id", "text")} for row in rows]
    if action in ("history", "status"):
        for row in rows:
            duration = row.get("duration_seconds")
            if not isinstance(row.get("started"), (int, float)) or not isinstance(row.get("state"), str) \
                    or (duration is not None and (not isinstance(duration, int) or duration < 0)):
                raise ValueError("GameSmith вернул неполную запись журнала")
            _check_time(row["started"])
    keys = (("name", "started", "duration_seconds", "state", "exit_code")
            if action in ("history", "status") else
            ("name", "engine", "protondb", "runner", "last_played", "launches", "reason"))
    return [{key: row.get(key) for key in keys} for row in rows]

def _check_time(value: object) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError("Некорректное время в журнале GameSmith")
    try:
        datetime.fromtimestamp(value)
    except (OSError, OverflowError, ValueError) as fault:
        raise ValueError("Некорректное время в журнале GameSmith") from fault

def report(action: str, query: str, limit: int) -> str:
    rows = public_rows(action, query, limit)
    if action == "progress":
        return "\n\n".join(f"«{r['name']}» · {datetime.fromtimestamp(r['created']):%d.%m %H:%M}\n"
                           f"Запись игрока: «{r['text']}»" for r in rows) or "Игровых заметок пока нет."
    if action in ("history", "status"):
        empty = ("В GameSmith сейчас нет активных сессий." if action == "status" else
                 "Игровых сессий в журнале пока нет.")
        return "\n".join(_session_line(r) for r in rows) or empty
    return "\n".join(_game_line(r) for r in rows) or "В библиотеке подходящих игр нет."

def _game_line(row: dict) -> str:
    detail = " · ".join(str(v) for v in (row.get("engine"), row.get("runner"),
                      row.get("protondb"), row.get("reason")) if v)
    return f"{row['name']} — запусков {row['launches']}" + (f" · {detail}" if detail else "")

def _session_line(row: dict) -> str:
    date = datetime.fromtimestamp(row["started"]).strftime("%d.%m %H:%M")
    detail = {"running": "идёт", "starting": "запускается", "ended": "завершена", "failed": "ошибка запуска",
              "interrupted": "монитор завершился",
              "unconfirmed": "старт игры не подтверждён"}.get(row["state"], "")
    if row["duration_seconds"] is not None:
        minutes, seconds = divmod(row["duration_seconds"], 60)
        detail = " · ".join(x for x in (detail, f"{minutes} мин {seconds:02d} с") if x)
    if row["exit_code"] not in (None, 0):
        detail += f" · код завершения {row['exit_code']}"
    return f"{date}  {row['name']} · {detail}"

STEAM_VIEWS = ("library", "installed", "recommend", "deals", "free", "news", "watch", "alerts")
_READ_CACHE: dict[tuple, tuple[float, dict]] = {}
_READ_LOCK = threading.Lock()
STEAM_CACHE_SECONDS = 60.0
PROTON_CACHE_SECONDS = 300.0

def _cached_read(key: tuple, loader, ttl: float) -> dict:
    """Return fresh data or mark the last successful response as stale after failure."""
    now = time.monotonic()
    with _READ_LOCK:
        cached = _READ_CACHE.get(key)
    if cached and now - cached[0] < ttl:
        return copy.deepcopy(cached[1])
    try:
        fresh = loader()
    except Exception as error:
        if cached is None:
            raise
        stale = copy.deepcopy(cached[1])
        stale["stale"] = True
        stale["errors"] = [*stale.get("errors", []), str(error)[:200]]
        return stale
    if not isinstance(fresh, dict):
        raise ValueError("GameSmith вернул некорректный ответ")
    with _READ_LOCK:
        _READ_CACHE[key] = (now, copy.deepcopy(fresh))
    return fresh

def _drop_steam_cache() -> None:
    with _READ_LOCK:
        for key in list(_READ_CACHE):
            if key and key[0] == "steam":
                _READ_CACHE.pop(key, None)

_STEAM_FIELDS = (
    "id", "appid", "name", "installed", "owned", "minutes", "last_played", "reason",
    "following", "live", "discount", "price", "currency", "formatted_price", "deadline",
    "wishlist", "priority", "confirmed", "source", "ends", "title", "summary", "published",
    "codes", "bonus", "created", "url", "offer_ref",
)

def _steam_call(*args: str, timeout: int = 8) -> dict:
    cmd, cwd = _child_command("steam", *args)
    try:
        result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                                timeout=timeout, check=True)
        data = json.loads(result.stdout)
    except subprocess.CalledProcessError as fault:
        message = (fault.stderr or "").strip().splitlines()
        raise ValueError(message[-1][:200] if message else "GameSmith не принял команду Steam") from fault
    except (OSError, ValueError, subprocess.SubprocessError) as fault:
        raise ValueError("Не удалось получить данные Steam из GameSmith") from fault
    if not isinstance(data, dict):
        raise ValueError("GameSmith вернул некорректный ответ Steam")
    return data

def _steam_url(value: object) -> str:
    from urllib.parse import urlsplit

    if not isinstance(value, str) or not value or len(value) > 500 or any(ord(c) < 33 for c in value):
        return ""
    try:
        url = urlsplit(value)
    except ValueError:
        return ""
    return value if url.scheme == "https" and url.netloc in (
        "store.steampowered.com", "steamcommunity.com", "www.gamerpower.com", "endfield.gryphline.com") else ""

def steam_view(view: str, query: str, limit: int) -> dict:
    if view not in STEAM_VIEWS:
        raise ValueError("Неизвестный раздел Steam")
    data = _cached_read(
        ("steam", view, query[:160], max(1, min(250, limit))),
        lambda: _steam_call(view, "--limit", str(max(1, min(250, limit))), f"--query={query[:160]}"),
        STEAM_CACHE_SECONDS,
    )
    rows = data.get("rows")
    if not isinstance(rows, list):
        raise ValueError("GameSmith не вернул список Steam")
    allowed = ("connected", "account", "current", "updated", "full_library", "wishlist_count", "errors", "stale")
    result = {key: data[key] for key in allowed if key in data}
    result["rows"] = []
    for item in rows:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        row = {key: item[key] for key in _STEAM_FIELDS if key in item}
        row["url"] = _steam_url(row.get("url"))
        result["rows"].append(row)
    return result

def proton_alerts() -> dict:
    return _cached_read(("proton", "alerts"),
                        lambda: {"rows": _cli_json("proton", "alerts")}, PROTON_CACHE_SECONDS)

def steam_refresh(force: bool = False) -> None:
    _steam_call(*(("refresh", "--force") if force else ("refresh",)), timeout=55)
    _drop_steam_cache()

def steam_verify(ref: str) -> dict:
    import re

    if not re.fullmatch(r"(?:(?:free|keys):)?[1-9][0-9]{0,11}", ref):
        raise ValueError("Укажи Steam App ID или номер раздачи из GameSmith")
    data = _steam_call("verify", f"--appid={ref}", timeout=15)
    result = {key: str(data.get(key, ""))[:260] for key in ("status", "name", "message")}
    aid = str(data.get("appid", ""))
    url = f"https://store.steampowered.com/app/{aid}/"
    if (result["status"] == "confirmed" and re.fullmatch(r"[1-9][0-9]{0,9}", aid)
            and int(aid) <= 0xFFFFFFFF and data.get("url") == url
            and (ref.startswith("keys:") or ref.removeprefix("free:") == aid)):
        result["url"] = url
    elif result["status"] == "confirmed":
        result.update(status="unavailable", message="Steam вернул адрес другой игры.")
    return result

def steam_action(op: str, appid: str) -> str:
    import re

    if op not in ("install", "follow", "unfollow") or not re.fullmatch(r"[1-9][0-9]{0,9}", appid) \
            or int(appid) > 0xFFFFFFFF:
        raise ValueError("Неизвестное действие или неверный Steam App ID")
    return str(_steam_call(op, f"--appid={appid}").get("message", ""))

def steam_report(view: str, query: str, limit: int) -> str:
    data = steam_view(view, query, limit)
    if not data.get("connected") and view != "installed":
        return "Локального аккаунта Steam нет. Войдите в Steam на этом компьютере."
    lines = []
    if data.get("current"):
        lines.append(f"В Steam сейчас запущена игра «{data['current']}».")
    if view in ("library", "recommend") and not data.get("full_library"):
        lines.append("Игры из локального кэша Steam. Доступность игры проверяет клиент Steam.")
    if view not in ("library", "installed", "recommend", "watch") and not data.get("updated"):
        lines.append("Синхронизация Steam пока не завершена.")
    if not data["rows"]:
        lines.append("В этом разделе по запросу ничего нет.")
    for row in data["rows"]:
        aid = row.get("appid")
        text = f"«{row['name']}»" + (f" (Steam App ID {aid})" if aid else "")
        if view in ("library", "installed", "recommend"):
            minutes = row.get("minutes", 0)
            text += f" · {'установлена' if row.get('installed') else 'не установлена'} · {minutes} мин"
            if row.get("reason"):
                text += f" · {row['reason']}"
        elif view in ("news", "alerts"):
            text += f" · «{row.get('title', '')}»"
            if row.get("codes"):
                text += " · промокоды из объявления, срок проверяйте в источнике: " + ", ".join(row["codes"])
            if row.get("bonus") and row.get("summary"):
                text += f" · фрагмент объявления «{row['summary']}»"
        elif view == "deals":
            text += f" · скидка {row.get('discount', 0)}%"
            text += " · список желаемого" if row.get("wishlist") else ""
            price = row.get("formatted_price") or f"{row.get('price', 0) / 100:.2f} {row.get('currency', '')}"
            text += f" · {price}"
        elif view == "free":
            text += (" · бесплатно навсегда по акции Steam" if row.get("confirmed") else
                     " · сторонняя раздача ключей GamerPower, наличие зависит от организатора")
        elif view == "watch":
            text += " · сейчас в игре" if row.get("live") else " · в отслеживании"
        if ref := row.get("offer_ref"):
            text += f" · для повторной проверки скидки вызови steam_verify с query={ref}"
        elif row["url"]:
            text += f" · {row['url']}"
        lines.append(text)
    return "\n".join(lines)
