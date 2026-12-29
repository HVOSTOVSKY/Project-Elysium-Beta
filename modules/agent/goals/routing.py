"""Prioritize the owner's explicit request over the planner's complexity estimate."""

import json
import re
from pathlib import Path

CODER_ROUTES = ("implementation", "complex", "explicit")
HANDOFF = "Сначала передай реализацию через delegate_to_coder и дождись изменённых исходников."

_CODER = r"(?:кодер(?:а|ом)?|программист(?:а|ом)?|(?:the )?coder)"
_REQUEST = re.compile(
    rf"(?:^|[,;.!]\s*|\s+)(?:используя|используй|подключи|задействуй|с помощью|с участием|use|using)\s+{_CODER}"
    r"\s*[.!]*\s*$",
    re.I,
)
_LOCAL = re.compile(
    rf"\b(?:без\s+(?:{_CODER}|кода|переключени\w*|делегировани\w*)|не\s+(?:использу\w*|подключа\w*|задейству\w*)\s+{_CODER}|"
    r"(?:делай|сделай|продолжай)\s+сама(?!\s+(?:дизайн|сюжет|содержание|оформление|текст)\b)|"
    r"(?:сайт|презентацию|приложение|код|проект|реализацию|всё|все)\s+(?:(?:напиши|сделай)\s+)?сама)\b",
    re.I,
)

_QUOTED = re.compile(
    r'«[^»]*»|"[^"]*"|“[^”]*”|「[^」]*」|『[^』]*』|```.*?```|`[^`]*`', re.S
)
_NO_DELEGATION = re.compile(
    r"\b(?:without(?: using)?|(?:do not|don't|never|avoid) (?:use|using)) (?:the )?coder\b"
    r"|(?:不用|不使用|不要使用|别用|禁止使用)编程助手|コーダーを(?:使わない|使わず|使用しない)",
    re.I,
)


def unquoted(text):
    return _QUOTED.sub("…", text).replace("’", "'").strip()


def _named_coder(text, profiles):
    for name in profiles:
        if not isinstance(name, str) or not 2 <= len(name) <= 160:
            continue
        pieces = re.split(r"[ _-]+", name.strip())
        if not all(pieces):
            continue
        alias = r"[ _-]+".join(map(re.escape, pieces))
        text = re.sub(rf"(使用|不用){alias}(?![a-z0-9_])", r"\1编程助手", text, flags=re.I)
        text = re.sub(rf"{alias}(?=を使|を使用)", "コーダー", text, flags=re.I)
        text = re.sub(rf"(?<![\w./-]){alias}(?![\w/-])", "coder", text, flags=re.I)
        if len(pieces) > 1 and len(pieces[0]) >= 3:
            prefix = re.escape(pieces[0])
            text = re.sub(
                rf"\b(без|не\s+использу\w*|without|do not use|don't use)\s+{prefix}[.!]*$",
                r"\1 coder", text, flags=re.I,
            )
    return text


def direct_route(text, *, profiles=()):
    text = _named_coder(unquoted(text), profiles)
    if _LOCAL.search(text) or _NO_DELEGATION.search(text):
        return "local"
    if _REQUEST.search(text) or re.search(
        r"使用编程助手[。！]?$|^(?:どうぞ)?コーダーを使って|コーダーを使って(?:ください)?[。！]?$",
        text,
    ):
        return "explicit"
    return None


def stop_status(kind, text):
    if kind == "pause" or (
        re.search(
            r"(?:^|[.!?]\s*)(?:приостанови\b|поставь\b[^.!?]*\bна паузу\b)", text, re.I
        )
        and not re.search(r"\bотмен\w*", text, re.I)
    ):
        return "paused"
    return "abandoned"


def full_project(text):

    text = unquoted(text)
    if re.search(r"\b(?:pptx?|powerpoint|keynote)\b", text, re.I):
        return None
    request = (
        re.match(
            r"^(?:please\s+)?(?:create|build|develop|implement|make|write|design)\s+"
            r"(?:(?:a|an|the|new|my|our|html|web|mobile|telegram|simple|interactive)\s+){0,5}"
            r"(?:(?P<web>presentation|website|site|landing page|slide deck)|"
            r"application|app|game|plugin|module|bot|service)\b",
            text,
            re.I,
        )
        or re.match(
            r"^(?:请|请帮我|帮我)?(?:创建|设计|开发|制作|编写|实现)(?:一个|这个|一份)?(?:HTML)?"
            r"(?:(?P<web>网页|网站|演示文稿|幻灯片)|应用|游戏|插件|模块|机器人|服务)",
            text,
            re.I,
        )
        or re.match(
            r"^(?:コーダーを使って[、 ]*)?(?:(?P<web>ウェブサイト|サイト|プレゼン資料|スライド)|"
            r"アプリ|ゲーム|プラグイン|モジュール|ボット|サービス)を(?:作って|作成して|開発して|実装して)"
            r"(?:ください)?(?:[。！]|$)",
            text,
        )
    )
    if request:
        return "presentation" if request["web"] else "engineering"
    match = re.search(
        r"\b(?<!не )(?:создай|сделай|разработай|собери|реализуй|напиши|перепиши|сверстай)\s+"
        r"(?:для\s+[\w-]+(?:\s+[\w-]+)?\s+)?"
        r"(?:(?:[\w-]+(?:ую|ый|ой|ое|ий|ее)|мне|нам|html|веб)\s+){0,4}"
        r"(?:(?:html|веб|web|telegram)[-–])?(презентацию|сайт|лендинг|приложение|игру|плагин|модуль|бота|сервис)\b",
        text,
        re.I,
    )
    if not match:
        return None
    return (
        "presentation"
        if match[1].lower() in ("презентацию", "сайт", "лендинг")
        else "engineering"
    )


def needs_coder(value):
    return (
        value.get("workflow") in ("engineering", "presentation")
        and value.get("code_route") in CODER_ROUTES
        and not value.get("coder_changed")
    )


def source_file(path):
    return bool(path.suffix and path.suffix.lower() not in {".md", ".txt", ".rst"})


def blocked_write(ev, value):
    if ev.get("tool") not in ("write_file", "patch") or not needs_coder(value):
        return False
    return source_file(Path(str((ev.get("args") or {}).get("path") or "")))


def project_route(work, key, text, *, configured, resume=False, profiles=()):
    row = work.get(key)
    previous = json.loads(row.get("work_quality") or "{}")
    quality = previous.copy()
    requests = re.split(
        r"\n(?:Принято уточнение|Уточнение): ", row.get("work_request") or ""
    )
    inferred = full_project(requests[0])
    route = direct_route(text, profiles=profiles)
    if quality.get("workflow") not in ("presentation", "engineering"):
        if route == "explicit" or (not route and quality.get("code_route") == "explicit"):
            quality["workflow"] = inferred or "engineering"
        elif configured and inferred and not resume and route != "local":
            quality["workflow"] = inferred
        else:
            return quality
    if resume and route:
        work.db.execute(
            "UPDATE goals SET work_request=work_request||? WHERE id=?",
            ("\nУточнение: " + text, key),
        )
        work.db.commit()

    if not route:
        route = next(
            (r for note in reversed(requests) if (r := direct_route(note, profiles=profiles))), None
        )
    if not route:
        route = quality.get("code_route", "local")
        if (
            route == "local"
            and "implementation" not in quality.get("stages", {})
            and inferred
        ):
            route = "implementation"
    if not configured and route != "explicit":
        route = "local"
    quality["code_route"] = route
    if quality != previous:
        work.db.execute(
            "UPDATE goals SET work_quality=? WHERE id=?", (json.dumps(quality), key)
        )
        work.db.commit()
    return quality
