"""Request a correction when an agent claims an action without a tool call."""

from __future__ import annotations

import re

_CLAIM = re.compile(
    r"(?<![а-яё])(?:"
    r"запуска(?:ю|ла)\s+(?:\w+\s+){0,2}?(?:генерац|процесс|рисован|трансформ)|"
    r"(?:генерирую|перерисовываю|рисую)(?![а-яё])|"
    r"(?:процесс|генерация)\s+(?:\w+\s+)?(?:завершён|завершен|запущен)|"
    r"(?:картинка|изображение|рисунок|фото|презентация|файл|страница)\s+"
    r"(?:\w+\s+)?(?:готов[аоы]?|отправлен[аоы]?|сохранен[аоы]?|сохранён)|"
    r"(?:сохранила|записала|создала)\s+(?:\w+\s+){0,2}?(?:файл|страниц|"
    r"презентаци|документ)|"
    r"(?:отправила|отправляю)\s+(?:\w+\s+){0,2}?(?:картинк|изображени|"
    r"голосов|файл|аудио)|"
    r"(?:записала|записываю)\s+(?:\w+\s+){0,2}?голосов|"


    r"сейчас\s+(?:\w+\s+){0,4}?(?:отправлю|нарисую|сгенерирую|запущу|"
    r"перерисую|сохраню|запишу)|"
    r"подожди(?:те)?\s+(?:\w+\s+){0,2}?(?:минут|секунд)\w*,?\s+пока)", re.I)


_TAIL = 360
_PROMISE = re.compile(
    r"(?<![а-яё])(?:"
    r"(?:я\s+)?(?:сейчас\s+)?(?:создам|напишу|внедрю|запущу|допишу|перепишу|"
    r"займусь|приступлю)(?![а-яё])|"
    r"(?:начинаю|запускаю|приступаю\s+к)\s+(?:\w+\s+){0,3}?(?:процесс|погружени|"
    r"работ|писать|создани|реализаци|внедрени|изучени|правк|прототип)|"
    r"(?:погружаюсь|открываю\s+редактор)|"
    r"не\s+теряй\s+меня|буду\s+(?:\w+\s+)?отчитываться)", re.I)

_HONEST = re.compile(r"(?<![а-яё])(?:не могу|не смогла|не получилось|не вышло|"
                     r"не умею|нужно (?:твоё|твое) согласие|если хочешь|"
                     r"хочешь, (?:я|чтобы)|скажи, (?:и|если)|давай я)", re.I)

_STEP = ("СНАЧАЛА", "ОШИБКА аргументов")

CLAIM_DEMAND = (
    'You claimed to perform an action but made no tool calls this turn. Call the required tool '
    'now if authorized, or explain what you could not do and why. Do not describe imaginary '
    'progress.'
)
PROMISE_DEMAND = (
    'Your reply promises further work, but this turn ends here and there is no background '
    'worker. Take the next authorized step now or report what is done, what remains, and any '
    'input needed.'
)
STEP_DEMAND = (
    'The tool identified a required next step in its response above. Carry it out if authorized'
    ' or explain why it failed. A generic acknowledgement is insufficient.'
)


def empty_claim(text: str, tool_calls: int) -> bool:
    if tool_calls or not text:
        return False
    return bool(_CLAIM.search(text)) and not _HONEST.search(text)


_IF = re.compile(r"(?<![а-яё])если(?![а-яё])", re.I)


def _conditional(tail: str, at: int) -> bool:

    start = max(tail.rfind(mark, 0, at) for mark in ".!?\n")
    return bool(_IF.search(tail[start + 1:at]))


def trailing_promise(text: str) -> bool:

    tail = (text or "")[-_TAIL:]
    found = [m for m in _PROMISE.finditer(tail) if not _conditional(tail, m.start())]
    if not found:
        return False
    return "?" not in tail[-160:] and not _HONEST.search(tail)


def brushed_off(text: str, last_tool: str) -> bool:
    return bool(last_tool) and last_tool.lstrip().startswith(_STEP) \
        and len((text or "").strip()) < 80


_ATTRIBUTION = re.compile(
    r"ты(?:\s+[\w:.,-]+){0,3}\s+(?:ответил|сказал|написал|спросил|упомянул)\s*«([^»]+)»",
    re.I)


def _quoted_by(quote: str, text: str) -> bool:
    if quote in text:
        return True
    cursor = 0
    for word in re.findall(r"[\w-]+", quote.lower()):
        found = text.find(word, cursor)
        if found < 0:
            return False
        cursor = found + len(word)
    return True


def role_confusion(answer: str, recent_assistant: str, recent_user: str) -> str:

    own = " ".join((recent_assistant or "").split()).lower()
    theirs = " ".join((recent_user or "").split()).lower()
    for match in _ATTRIBUTION.finditer(answer or ""):
        quote = " ".join(match.group(1).split())
        if len(quote) >= 12 and _quoted_by(quote.lower(), own) \
                and not _quoted_by(quote.lower(), theirs):
            return f"«{quote[:160]}» — реплика самой Элизы, а не собеседника"
    return ""


def demand_for(text: str, tool_calls: int, last_tool: str, *,
               recent_assistant: str = "", recent_user: str = "") -> str:

    if brushed_off(text, last_tool):
        return STEP_DEMAND
    if empty_claim(text, tool_calls):
        return CLAIM_DEMAND
    if trailing_promise(text):
        return PROMISE_DEMAND
    confusion = role_confusion(text, recent_assistant, recent_user)
    if confusion:
        return ("Проверь субъект речи: " + confusion + ". Исправь только "
                "атрибуцию, сохрани остальной смысл и не выдумывай события.")
    from .language import precision_issues, python_repairs
    found = precision_issues(text)
    if found:
        demand = "Проверь точность ответа: " + "; ".join(found) + "."
        repairs = python_repairs(text)
        if repairs:
            demand += (" В Python примени точечные замены: " + "; ".join(repairs)
                       + ". Верни один ответ с уже исправленным кодом, без прежней "
                         "ошибочной строки и без оправданий её.")
        return demand + " Сохрани остальной смысл и формат."
    return ""


def turn_demand(agent, turn) -> str:

    from .store import is_game_session

    if is_game_session(agent.session_id or ""):
        return ""
    completion = agent.work.completion()
    if completion.status != "done":
        if not agent.russian:
            return agent.strings["review"]["partial"]
        return ("Машинное состояние задачи: " + completion.reason + ". "
                "Не объявляй завершение. Выполни проверку или честно назови "
                "работу частичной/заблокированной и скажи, что осталось.")
    last_tool = ""
    for message in reversed(agent.messages):
        if message.get("role") == "user":
            break
        if message.get("role") == "tool":
            last_tool = str(message.get("content") or "")
            break
    from .language import repair_python
    turn.text, repaired = repair_python(turn.text)
    if repaired:
        turn.notes.append("Python: " + "; ".join(repaired))
    previous = next((str(m.get("content") or "") for m in reversed(agent.messages)
                     if m.get("role") == "assistant" and not m.get("tool_calls")
                     and str(m.get("content") or "") != turn.text), "")
    if not agent.russian:
        from .language import arithmetic_errors, python_issues
        if arithmetic_errors(turn.text) or python_issues(turn.text):
            return agent.strings["review"]["precision"]
        return ""
    return demand_for(turn.text, turn.tool_calls, last_tool,
                      recent_assistant=previous, recent_user=agent._turn_input)
