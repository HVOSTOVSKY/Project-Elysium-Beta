"""Suggest relevant skills for a task."""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

from ely.core.language import NAMED_TOOL as _NAMED_TOOL
from ely.i18n import pack

STEM_THRESHOLD = 6

STEM_CUT = 2

MIN_STEM = 5

MIN_CUT_STEM = 5

MAX_HINTS = 2

def _normalize(text: str) -> str:
    return re.sub(r"[^\w-]+", " ", str(text or "").lower()).strip()

def triggers_for(skill) -> list[str]:
    """Combine tags and parts of the skill name into suggestion keywords."""
    words = [t.strip() for t in (skill.tags or []) if t and t.strip()]
    words += [part for part in re.split(r"[-_\s]+", skill.name) if len(part) > 3]
    return [w.lower() for w in words]

ANNOTATION_RX = re.compile(r"\n\s*\[[^\[\]]*\]\s*$")

def human_words(text: str) -> str:

    stripped = str(text or "").strip()
    while True:
        cut = ANNOTATION_RX.sub("", stripped).strip()
        if cut == stripped:
            return stripped
        stripped = cut

_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


_CJK_BOUNDARY = re.compile(
    rf"(?<=[a-z0-9])(?={_CJK.pattern})|(?<={_CJK.pattern})(?=[a-z0-9])"
)


def enough_text(text: str) -> bool:
    return len(text) >= 12 or (len(text) >= 4 and bool(_CJK.search(text)))


def _prepare(text: str) -> tuple[str, str]:
    haystack = _normalize(text)
    latin = _CJK_BOUNDARY.sub(" ", haystack) if _CJK.search(haystack) else haystack
    return haystack, latin


def _hits(prepared: tuple[str, str], words: list[str]) -> Iterator[str]:
    haystack, latin = prepared
    for word in words:
        needle = _normalize(word)
        if not needle:
            continue
        if _CJK.search(needle):
            if needle in haystack:
                yield word
            continue
        last = needle.rsplit(" ", 1)[-1]
        if len(last) < MIN_STEM or last.isascii():
            source = latin if needle.isascii() else haystack
            if needle in source and re.search(rf"\b{re.escape(needle)}\b", source):
                yield word
            continue
        stem = needle
        if len(last) >= STEM_THRESHOLD and len(last) - STEM_CUT >= MIN_CUT_STEM:
            stem = needle[:-STEM_CUT]
        if stem in haystack and re.search(rf"\b{re.escape(stem)}", haystack):
            yield word


def matches(text: str, words: list[str]) -> str:
    return next(_hits(_prepare(text), words), "")


def best_match(text: str, words: list[str]) -> str:
    """Prefer the longest matching keyword as the most specific one."""
    return max(_hits(_prepare(text), words), key=len, default="")


_ASK = re.compile(
    r"(?<![а-яё])(?:давай|можешь|сможешь|могла бы|попробуй|попробуем|помоги|"
    r"сделай|сделаем|напиши|нарисуй|сгенерируй|создай|сформируй|составь|придумай|"
    r"почини|исправь|поправь|найди|поищи|глянь|посмотри|проверь|запусти|настрой|"
    r"объясни|расскажи|переведи|покажи|добавь|убери|измени|продолжи|подбери|"
    r"улучши|прокачай|разберись|запомни|вспомни|перерисуй|отредактируй|"
    r"сочини|собери|перенеси|разбери|сравни|вычитай|подскажи|открой|пробегись|"
    r"напомни|напоминай|поставь|отмени|расшифруй|распознай|озвучь|оцени|"
    r"сократи|переделай|перепиши|забудь|посчитай|построй|ускорь|загугли)(?![а-яё])", re.I)

_REQUEST = re.compile(
    r"\b(?:please|can you|could you|help|start|create|build|write|review|check|fix|explain|restore|recover|how do I|how can I)\b"
    r"|^(?:draw|plan|sketch|illustrate|remove (?:the )?background|edit (?:a |this |the )?(?:photo|picture|image))\b|^画(?:一|个|张|幅|出)|描いて[。！？!?\s]*$"
    r"|背景を(?:消して|削除して|透過して)(?=[。、！？!?\s]|$)"
    r"|请|帮我|创建|开始|检查|修复|どうすれば|ください|作って|始めて|お願い|してほしい",
    re.I,
)

_QUESTION_HEAD = re.compile(r"(?:^|[.!?]\s+)(?:что|как(?!\s+ты\s+помнишь\s*,)|почему|зачем|где|когда|какой|какая|какие|"
                            r"можно ли|сколько)(?![а-яё])", re.I)

_PROMPT_BODY = re.compile(r"(?:промп?т\w*|\bprompt|プロンプト|提示[词詞])\s*[:：].*", re.I | re.S)

_NEGATED = re.compile(
    r"^(?:(?:please[,\s]+)?(?:do not|don['’]t|never)\b|(?:пожалуйста[,\s]+)?не\s+"
    r"|(?:请|請)?(?:不要|别|別|勿|先别))|ないで(?:ください|ほしい)?[。！？!?\s]*$", re.I,
)


def task_text(text: str) -> str:
    """Keep the request separate from the prompt supplied to a generator."""
    head = _PROMPT_BODY.sub("", human_words(text)).strip()
    return "" if _NEGATED.search(head) else head


_FUTURE = re.compile(r"\b(?:нарису|перерису|сгенериру|объясн|расскаж|напиш)[ую]\b", re.I)
def asks(text: str) -> bool:
    """Check whether the message contains a request or question that could benefit from a skill."""
    head = task_text(text)
    return bool(_ASK.search(head) or _REQUEST.search(head) or _QUESTION_HEAD.search(head.strip()))

_TOOL_NAME = r"`?[a-z][a-z0-9]*_[a-z0-9_]+"
_TOOL_ROUTE = re.compile(
    rf"(?:\b(?:через|use|call|via|start with)\s+|(?:使用|调用)\s*){_TOOL_NAME}"
    rf"|{_TOOL_NAME}(?=`?\s*を(?:使って|使用|呼び出))",
    re.I,
)
_PATH_SUFFIX = re.compile(r"\.[a-z0-9]|[/\\]", re.I)


def explicit_route(text: str) -> bool:
    """Skip service requests and direct tool calls, allowing ordinary filenames."""
    if text.lstrip().startswith("[Служебно"):
        return True
    return any(
        not _PATH_SUFFIX.match(text, match.end())
        for route in (_NAMED_TOOL, _TOOL_ROUTE)
        for match in route.finditer(text)
    )


def build_hint(skills, text: str, already: set[str], locale: str = "ru") -> tuple[str, list[str]]:

    candidates: list[tuple[int, int, str, str]] = []
    text = task_text(text)

    if explicit_route(text):
        return "", []
    if not asks(text):
        text = " ".join(_FUTURE.findall(text))
        if not text:
            return "", []
    prepared = _prepare(text)
    terms = pack(locale)["skill_terms"]
    for order, skill in enumerate(skills):
        aliases = terms.get(skill.name, "").split(",")
        words = triggers_for(skill) + [s.strip() for s in aliases if s.strip()]
        word = max(_hits(prepared, words), key=len, default="")
        if word:
            candidates.append((-len(word), order, skill.name, word))
    if any(word != "сгенер" for _, _, _, word in candidates):
        candidates = [row for row in candidates if row[3] != "сгенер"]
    candidates = sorted(row for row in candidates if row[2] not in already)
    found = [(name, word) for _l, _o, name, word in candidates[:MAX_HINTS]]
    names = [name for name, _ in found]
    left, right = {"ru": ("«", "»"), "ja": ("「", "」")}.get(locale, ("“", "”"))
    reasons = [f"{name} ({left}{_normalize(word)[:64]}{right})" for name, word in found]
    return format_hint(reasons, locale), names


def format_hint(names: list[str], locale: str) -> str:
    if not names:
        return ""
    label = pack(locale)["prompt"]["skill_hint"].format(names=", ".join(names))
    return f"[{label}]\n"


FILE_SUFFIX_SKILLS: tuple[tuple[tuple[str, ...], str], ...] = (
    ((".html", ".css", ".js"), "web-frontend"),
    ((".py",), "python-craft"),
)
WRITE_TOOLS = ("write_file", "patch")
GIT_REVIEW_TOOLS = ("git_commit", "git_diff", "git_review")
TEST_FILE_RX = re.compile(r"(^|[/\\])test_\w+\.py$")

def tool_skill_candidates(tool: str, args: dict) -> list[tuple[str, str]]:

    found: list[tuple[str, str]] = []
    if tool in WRITE_TOOLS:
        path = str(args.get("path") or args.get("file") or
                   args.get("filepath") or "")
        if TEST_FILE_RX.search(path):
            return [("testing", "пишется тест")]
        suffix = Path(path).suffix.lower()
        for suffixes, name in FILE_SUFFIX_SKILLS:
            if suffix in suffixes:
                found.append((name, f"пишется {path.rsplit('/', 1)[-1]}"))
                break
    elif tool in GIT_REVIEW_TOOLS:
        found.append(("code-review", "готовится коммит"))
    return found[:MAX_HINTS]

def format_tool_hint(found: list[tuple[str, str]], locale: str = "ru") -> str:
    calls = [f"skill_load({json.dumps(name, ensure_ascii=False)})" for name, _ in found]
    return format_hint(calls, locale)
