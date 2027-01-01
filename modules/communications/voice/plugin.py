"""Check grammatical gender in Russian replies."""

from __future__ import annotations

import re

from ely.kernel import Context, Manifest, Plugin, hook, tool

SELF_VERBS = ["выбрал", "предложил", "подумал", "устал", "сделал", "делал", "проверил", "перепроверил", "нашёл", "нашел", "написал", "переписал", "прочитал", "запустил", "перезапустил", "поставил", "поправил", "исправил", "починил", "добавил", "удалил", "создал", "собрал", "разобрал", "заметил", "понял", "увидел", "услышал", "забыл", "вспомнил", "решил", "начал", "закончил", "отправил", "получил", "скачал", "установил", "обновил", "выгрузил", "загрузил", "посмотрел", "попробовал", "успел", "хотел", "думал", "знал", "ждал", "взял", "дал", "сказал", "ответил", "спросил", "помог", "смог", "мог", "был", "стал", "остался", "пришёл", "пришел", "ушёл", "ушел", "пошёл", "пошел", "открыл", "закрыл", "включил", "выключил", "сменил", "заменил", "перенёс", "перенес", "вернул", "убрал", "пропустил", "ошибся", "оставил", "принял", "сравнил", "измерил", "замерил", "собирался"]

IRREGULAR_VERBS = {
    "нашёл": "нашла", "нашел": "нашла", "пошёл": "пошла", "пошел": "пошла",
    "пришёл": "пришла", "пришел": "пришла", "ушёл": "ушла", "ушел": "ушла",
    "перенёс": "перенесла", "перенес": "перенесла", "ошибся": "ошиблась",
    "разобрался": "разобралась", "остался": "осталась",
    "собирался": "собиралась",

    "мог": "могла", "смог": "смогла", "помог": "помогла", "лёг": "легла",
    "принёс": "принесла", "принес": "принесла", "привык": "привыкла",
    "исчез": "исчезла", "предпочёл": "предпочла", "предпочел": "предпочла",
}

IRREGULAR = {
    "готов": "готова", "уверен": "уверена", "рад": "рада", "должен": "должна",
    "прав": "права", "сам": "сама", "занят": "занята", "согласен": "согласна",
    "виноват": "виновата", "намерен": "намерена", "вынужден": "вынуждена",
    "способен": "способна", "доволен": "довольна", "нужен": "нужна",
}

PROTECTED = re.compile(r"```.*?```|`[^`]+`|«[^»]*»|\"[^\"]*\"|“[^”]*”|„[^“]*“|"
                       r"(?m:^[ \t>*_]*[—–][^\n]*|^[ \t]*>[^\n]*)", re.S)

_FORMS = "|".join(sorted(set(SELF_VERBS) | IRREGULAR.keys() | IRREGULAR_VERBS.keys(), key=len, reverse=True))
_PARTICLES = r"(?:[ \t]+(?:бы|б|и|же|уже|ещ[её]|не|тоже|так|сразу|только|даже|всё-таки|пока|тогда|сейчас)){0,4}"
_FIRST = re.compile(r"\bя" + _PARTICLES + r"[ \t]+(" + _FORMS + r")\b", re.I)
_ACK = re.compile(r"^\s*(Понял|Согласен)(?=[,.!]|$)", re.I)
_COMPLEMENT = re.compile(_PARTICLES + r"[ \t]+(" + _FORMS + r")\b", re.I)
_NEXT = re.compile(r"(?:(?!\b(?:и|но|а|он|она|ты|вы|мы|они|я)\b)[^,;:.!?\n]){0,100}?"
                   r",?[ \t]*\b(?:и|но|поэтому|затем|потом)\b"
                   + _PARTICLES + r"[ \t]+(" + _FORMS + r")\b", re.I)


def _feminize_word(word: str) -> str:
    low = word.lower()
    if low in IRREGULAR_VERBS:
        result = IRREGULAR_VERBS[low]
    elif low in IRREGULAR:
        result = IRREGULAR[low]
    elif low.endswith("л"):
        result = low + "а"
    else:
        return word
    return result.capitalize() if word[0].isupper() else result


def _continuation(text: str, word: str, pos: int, end: int) -> re.Match[str] | None:
    if word.lower() in {"сам", "был", "стал", "должен", "вынужден", "готов"}:
        part = _COMPLEMENT.match(text, pos, end)
        if part and not re.search(r"\bи\b", text[pos:part.start(1)], re.I):
            return part
    other = _NEXT.match(text, pos, end)
    if other:
        tail = text[other.end():end].lstrip()
        if tail[:1].isupper() or (other[1].lower() in {"пришёл", "пришел", "ушёл", "ушел", "остался"}
                                   and re.match(r"[а-яё]+(?:ый|ий|й|ь|[бвгджзклмнпрстфхцчшщ])\b", tail)):
            return None
    return other


def feminize(text: str) -> tuple[str, int]:

    if not text:
        return text, 0

    out: list[str] = []
    pos = count = 0

    def prose(end: int) -> None:
        nonlocal pos, count
        match = _ACK.match(text, pos, end) or _FIRST.search(text, pos, end)
        while match:
            out.append(text[pos:match.start(1)])
            replacement = _feminize_word(match[1])
            out.append(replacement)
            count += int(replacement != match[1])
            pos = match.end()
            match = _continuation(text, match[1], pos, end) or _FIRST.search(text, pos, end)
        out.append(text[pos:end])

    for protected in PROTECTED.finditer(text):
        prose(protected.start())
        out.append(protected[0])
        pos = protected.end()
    prose(len(text))
    return "".join(out), count


class VoicePlugin(Plugin):
    manifest = Manifest(name="voice", version="0.1.0",
                        provides=["hook:turn.finishing", "tool:check_voice"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        raw = getattr(ctx.cfg, "voice", None) or {}
        self.enabled = ctx.cfg.locale == "ru" and raw.get("enabled", True)
        self.fixed_total = 0

    def health(self) -> tuple[bool, str]:
        return True, f"исправлено форм рода: {self.fixed_total}"

    @hook("turn.finishing", priority=80)
    def on_turn_finishing(self, ev) -> None:
        if not self.enabled:
            return
        text = ev.get("text")
        if not isinstance(text, str) or not text:
            return

        from ely.core.store import is_game_session
        if is_game_session(str(ev.get("session") or "")):
            return
        fixed, count = feminize(text)
        if count:
            ev.data["text"] = fixed
            self.fixed_total += count
            self.log.info("поправлено форм рода: %d", count)

    @tool("Check Russian first-person wording for masculine forms and suggest feminine "
          "corrections.")
    def check_voice(self, text: str) -> str:
        fixed, count = feminize(text)
        return f"исправлений: {count}\n\n{fixed}" if count else "всё в женском роде"
