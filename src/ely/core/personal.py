"""Resolve private channel ownership and clean quoted content."""
import re


def owner_scopes(app) -> set[str]:
    return {'default', 'web:local'}


def personal_text(text: str) -> str:


    if re.search(r'```|цитат|\b(?:лог|журнал)[аеу]?\b|\[служеб|представь|отыгра|сыграй роль', text, re.I):
        return ''
    text = re.sub(r'«[^»]*»|"[^"\n]*"|(?m:^>.*$)', '', text)
    return re.sub(r'\[[^\]]*\]', '', text).strip()



def affirmative_match(pattern: re.Pattern, text: str) -> re.Match | None:
    for match in pattern.finditer(text):
        if not _NEGATION.search(text, max(0, match.start() - 128), match.start()):
            return match
    return None


_NEGATION = re.compile(r"\bне\s+$", re.I)


def owner_chat_id(telegram) -> int | None:
    admins = getattr(getattr(telegram, "tg", None), "admin_chats", None)
    if not isinstance(admins, (list, tuple)) or not admins:
        return None
    raw = str(admins[0])
    if len(raw) > 19 or not raw.isascii() or not raw.isdigit() or raw.startswith("0"):
        return None
    return int(raw)


def private_chat(app, setting):
    registry = getattr(app, "registry", None)
    tg = (
        getattr(registry.plugins.get("telegram"), "instance", None)
        if registry
        else None
    )
    return pinned_chat(tg, setting)


def pinned_chat(tg, setting):
    cfg = getattr(tg, "tg", None)
    pin = getattr(cfg, setting, "")
    if (
        type(pin) not in (str, int)
        or not pin
        or getattr(cfg, "enabled", False) is not True
    ):
        return None
    owner = owner_chat_id(tg)
    allowed = getattr(cfg, "allowed_chats", None)
    if not owner or str(owner) != str(pin) or not isinstance(allowed, (list, tuple)):
        return None
    if any(type(chat) in (int, str) and str(chat) == str(pin) for chat in allowed):
        return f"telegram:{owner}"
    return None
