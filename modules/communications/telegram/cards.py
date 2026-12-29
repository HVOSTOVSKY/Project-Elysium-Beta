"""Format compact service messages for the Telegram feed."""
import re
from pathlib import Path

_WORK = re.compile(r"\n(?:---|—)\nФакты работы:\s*\nСтатус: (done|blocked|partial) [—–-] (.+)")
_STATUSES = {"blocked": "Работа остановлена", "partial": "Проверка не завершена",
             "done": "Результат проверок"}

def _fold(title, lines):
    body = "\n".join(lines).replace("<", "‹").replace("```", "ˋˋˋ")
    return f"<details><summary>{title}</summary>\n\n{body}\n\n</details>"

def _inline(value):
    return "`" + value.replace("`", "ˋ").replace("<", "‹") + "`"

def _report(text, match):
    before = text[:match.start()].rstrip()
    status, reason = match.groups()
    tail = text[match.end():].strip().splitlines()
    for i, field in enumerate(tail):
        if field.startswith("Проверено: ") and "; последняя проверка: " in field:
            end = len(tail) - int(tail[-1] == "Осталось: " + reason)
            tail[i:end] = [" ".join(line.strip() for line in tail[i:end])]
            break
    head = [] if status == "done" else [_STATUSES[status]]
    if status == "blocked" and before.strip() == "Остановилась.":
        before = ""
    extra = []
    for line in tail:
        if line == "Осталось: " + reason:
            continue
        files = re.fullmatch(r"Изменено: (\d+) [—–-] (.+)", line)
        checks = re.fullmatch(r"Проверено: (\d+/\d+)(?:;| ·) последняя проверка: (.+)", line)
        if files:
            head.append("Изменено файлов — " + files[1])
            extra.extend(_inline(p) for p in files[2].split(", "))
        elif checks:
            head.append("Проверки — " + checks[1])
            extra.append("Последняя проверка " + _inline(checks[2]))
        else:
            return text
    parts = [before] if before else []
    parts.append("**" + (" · ".join(head) or "Проверки пройдены") + "**")
    if status != "done":
        cause = re.sub(r"^последняя операция не удалась: [\w./-]+: (?:ОШИБКА: )?", "", reason)
        cause = cause.partition(" [цель #")[0]
        exists = re.fullmatch(r"(.+) уже существует\.(?: Правь через .*)?", cause)
        if exists:
            cause = "Файл " + _inline(Path(exists[1]).name) + " уже существует."
        if len(cause) > 165:
            extra.insert(0, _inline(cause))
            cause = cause[:160].rsplit(" ", 1)[0] + "…"
        parts.append(cause)
    if extra:
        parts.append(_fold("Подробности работы", extra))
    return "\n\n".join(parts)

def _morning(lines):
    title = lines[0].removeprefix("🩺 Утро системы, ")
    main, log, commits, failures = [], [], [], []
    section = None
    for line in lines[1:]:
        if line.startswith("🧪 Не прошли проверку · "):
            main.append(line)
            section = failures
            continue
        if line.startswith("📜 "):
            section = log
            line = line[2:]
        elif line.startswith("🛠 "):
            section = commits
            commits.append(line[2:].removesuffix(". Последние:"))
            continue
        elif line.startswith(("🧪", "⚠", "🔁", "💾")):
            section = None
        if section is None:
            line = line.replace("🧪 Тесты зелёные — Все наборы прошли.", "🧪 Все тесты прошли")
            main.append(line.replace("💾 память свободна ", "💾 Свободно памяти "))
        elif line.strip():
            section.append(re.sub(r"\bturn=(?:[\da-f]+|-)\s+", "", line.strip()))
    parts = [f"**Утро системы · {title}**", "\n".join(main)]
    if failures:
        parts.append(_fold("Ошибки тестов", failures))
    if log == ["В журнале нового нет."]:
        parts.append(log[0])
    elif log:
        label = " · ".join(s.rstrip(":") for s in log if re.fullmatch(
            r"(?:Новое в журнале|Участилось) \(\d+\):", s))
        if label and log[0] == label + ":" and len(log) > 1:
            log = log[1:]
        parts.append(_fold(label or "Журнал", log))
    if commits:
        parts.append(_fold(commits[0], commits[1:]))
    return "\n\n".join(parts)

def _paragraphs(text):
    if len(text) < 460 or not text[0].isalpha() or re.search(r"[\n`*_|<>#\[\]~]", text):
        return text
    paragraphs = []
    start = 0
    for match in re.finditer(r"(?<=[а-яёa-z][.!?]) +(?=[А-ЯЁA-Z])", text):
        if match.start() - start >= 190 and len(text) - match.end() >= 90:
            paragraphs.append(text[start:match.start()])
            start = match.end()
    return "\n\n".join([*paragraphs, text[start:]])

def present(text):
    if text.startswith("🖥 ") and (len(text) > 220 or text.count("\n") >= 4):
        return _fold("🖥 Сообщение с компьютера", [text[2:]])
    if re.match(r"^🩺 Утро системы, \d\d\.\d\d\n🧪", text):
        return _morning(text.splitlines())
    if "Факты работы:" in text and (match := _WORK.search(text)):
        if text[:match.start()].count("```") % 2 == 0:
            return _report(text, match)
    return _paragraphs(text)
