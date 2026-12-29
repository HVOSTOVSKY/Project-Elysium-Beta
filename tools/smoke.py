"""Exercise the configured model and tools with short independent turns."""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

if __package__ in (None, ""):
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "src"), str(root)]

from ely.app import App, setup_logging
from ely.kernel import Config


def run(app: App, title: str, text: str, preset: str | None = None) -> None:
    print(f"── {title}")
    started = time.monotonic()
    agent = app.agent(approve=lambda *_: False)
    try:
        turn = agent.ask(text, preset=preset)
    finally:
        agent.close()
    spent = time.monotonic() - started
    body = (turn.text or "(пусто)").strip()
    print(body[:600])
    print(
        f"   [{spent:.0f} с · {turn.steps} шаг · {turn.tool_calls} вызовов"
        + (f" · {turn.stopped}" if turn.stopped else "")
        + "]\n"
    )
    if turn.stopped or not (turn.text or "").strip():
        raise RuntimeError(f"Smoke check failed ({title})")


def main() -> int:
    setup_logging("ERROR")
    app = App(Config.load())
    try:
        ok, msg = app.llm.health()
        print(f"модель: {msg}\n")
        if not ok:
            print("Проверьте доступность выбранной модели.", file=sys.stderr)
            return 1
        entry = app.registry.plugins.get("router")
        if entry and entry.instance:
            entry.instance.enabled = False
        with tempfile.TemporaryDirectory(prefix="ely-smoke-") as folder:
            run(
                app, "разговор и личность", "Привет. Коротко: кто ты и чем занимаешься?"
            )
            run(
                app,
                "русский язык",
                "Перепиши по-человечески: «Необходимо осуществить "
                "проверку наличия ошибок в конфигурационном файле».",
            )
            run(
                app,
                "вызов инструмента",
                "Сколько сейчас времени? Используй инструмент.",
            )
            run(
                app,
                "файлы и терминал",
                f"Создай файл {folder}/ely-smoke.txt со строкой «проверка связи», "
                "затем прочитай его и скажи, что внутри.",
            )
            run(
                app,
                "знание пределов",
                "Посмотри, сколько свободно памяти и видеопамяти.",
            )
            run(
                app,
                "точный режим",
                "Посчитай через execute_code: сколько секунд в 37 часах и 12 минутах.",
                preset="code",
            )

            print("── итог")
            print("фактов в памяти:", len(app.store.facts()))
            print("записей в базе знаний:", len(app.store.kb_list()))
        return 0
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
