"""Order checks to run before delivery."""
from __future__ import annotations

import json
import re
import shutil
import tomllib
from pathlib import Path


def parse_json(path: Path) -> str:
    """Return an empty string on parse success or a diagnostic with its location."""
    try:
        json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return (f"строка {error.lineno}, знак {error.colno}: {error.msg}. "
                f"Чаще всего это лишняя запятая перед закрывающей скобкой "
                f"либо одинарные кавычки вместо двойных.")
    except OSError as error:
        return f"файл не прочитался: {error}"
    return ""

def parse_toml(path: Path) -> str:

    try:
        with path.open("rb") as handle:
            tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        return f"{error}{_toml_hint(path, error)}"
    except OSError as error:
        return f"файл не прочитался: {error}"
    return ""

def _toml_hint(path: Path, error: tomllib.TOMLDecodeError) -> str:

    line_no = getattr(error, "lineno", 0)
    if not line_no:
        found = re.search(r"at line (\d+)", str(error))
        line_no = int(found.group(1)) if found else 0
    if not line_no:
        return ""
    try:
        line = path.read_text(encoding="utf-8").splitlines()[line_no - 1]
    except (OSError, IndexError):
        return ""
    key = line.split("=")[0]
    if any(ord(c) > 127 for c in key):
        return (". Похоже на КИРИЛЛИЦУ В ИМЕНИ ключа: TOML такие принимает "
                'только в кавычках — "имя" = "да".')
    return ""

def parse_markdown(path: Path) -> str:

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        return f"файл не прочитался: {error}"
    fences = text.count("\n```") + (1 if text.startswith("```") else 0)
    if fences % 2:
        return (f"нечётное число блоков кода ``` ({fences}): последний не "
                f"закрыт, и весь остаток документа стал кодом.")
    if text.startswith("---"):
        head = text.splitlines()[1:60]
        if not any(line.strip() in ("---", "...") for line in head):
            return ("не закрыт frontmatter: нет второй строки «---». "
                    "Навык или страница с такой шапкой не загрузятся: "
                    "имя и описание останутся пустыми, и файл молча "
                    "выпадет из указателя и поиска.")
    return ""

PARSERS = {
    ".json": parse_json,
    ".toml": parse_toml,
    ".md": parse_markdown,
    ".markdown": parse_markdown,
}

def missing_tools() -> list[str]:

    wanted = {
        "ruff": "линтер Python",
        "mypy": "проверка типов Python",
        "pytest": "запуск тестов",
        "node": "синтаксис JavaScript",
        "shellcheck": "линтер shell",
    }
    return [f"{name} — {why}" for name, why in wanted.items()
            if not shutil.which(name)]
