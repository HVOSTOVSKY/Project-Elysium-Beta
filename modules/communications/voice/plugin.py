"""Check grammatical gender in Russian replies."""

from __future__ import annotations

import re

from ely.kernel import Context, Manifest, Plugin, hook, tool

SELF_VERBS = ["сделал", "делал", "проверил", "перепроверил", "нашёл", "нашел", "написал", "переписал", "прочитал", "запустил", "перезапустил", "поставил", "поправил", "исправил", "починил", "добавил", "удалил", "создал", "собрал", "разобрал", "заметил", "понял", "увидел", "услышал", "забыл", "вспомнил", "решил", "начал", "закончил", "отправил", "получил", "скачал", "установил", "обновил", "выгрузил", "загрузил", "посмотрел", "попробовал", "успел", "хотел", "думал", "знал", "ждал", "взял", "дал", "сказал", "ответил", "спросил", "помог", "смог", "мог", "был", "стал", "остался", "пришёл", "пришел", "ушёл", "ушел", "пошёл", "пошел", "открыл", "закрыл", "включил", "выключил", "сменил", "заменил", "перенёс", "перенес", "вернул", "убрал", "пропустил", "ошибся", "оставил", "принял", "сравнил", "измерил", "замерил", "собирался"]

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

VERB_RX = re.compile(r"\b(" + "|".join(sorted(SELF_VERBS, key=len, reverse=True))
                     + r")\b", re.I)
WORD_RX = re.compile(r"\b(" + "|".join(sorted(IRREGULAR, key=len, reverse=True))
                     + r")\b", re.I)
FIRST_PERSON = re.compile(r"(^|[\s(,])[яЯ]([\s,.!?]|$)")

PROTECTED = re.compile(r"```.*?```|`[^`]+`|«[^»]*»|\"[^\"]*\"|"
                       r"(?m:^[ \t>*_]*[—–][^\n]*)", re.S)

OTHERS = re.compile(r"\b(он|ты|вы|мы|они|пользователь|пользовател\w+|модель\s+\w+л)\b", re.I)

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

def feminize(text: str) -> tuple[str, int]:

    if not text:
        return text, 0

    slots: list[str] = []

    def stash(m: re.Match) -> str:
        slots.append(m.group(0))
        return f"\x00{len(slots) - 1}\x00"

    body = PROTECTED.sub(stash, text)
    count = 0
    out: list[str] = []

    for chunk in re.split(r"(?<=[.!?\n])", body):
        if FIRST_PERSON.search(chunk) and not OTHERS.search(chunk):
            def fix(m: re.Match) -> str:
                nonlocal count
                new = _feminize_word(m.group(1))
                if new != m.group(1):
                    count += 1
                return new
            chunk = VERB_RX.sub(fix, chunk)
            chunk = WORD_RX.sub(fix, chunk)
        out.append(chunk)

    body = "".join(out)
    for i, payload in enumerate(slots):
        body = body.replace(f"\x00{i}\x00", payload)
    return body, count

class VoicePlugin(Plugin):
    manifest = Manifest(name="voice", version="0.1.0",
                        provides=["hook:turn.end", "tool:check_voice"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        raw = getattr(ctx.cfg, "voice", None) or {}
        self.enabled = ctx.cfg.locale == "ru" and raw.get("enabled", True)
        self.fixed_total = 0

    def health(self) -> tuple[bool, str]:
        return True, f"исправлено форм рода: {self.fixed_total}"

    @hook("turn.end", priority=80)
    def on_turn_end(self, ev) -> None:
        if not self.enabled:
            return
        turn = ev.get("turn")
        if turn is None or not getattr(turn, "text", ""):
            return

        from ely.core.store import is_game_session
        if is_game_session(str(ev.get("session") or "")):
            return
        fixed, count = feminize(turn.text)
        if count:
            turn.text = fixed
            self.fixed_total += count
            self.log.info("поправлено форм рода: %d", count)

    @tool("Check Russian first-person wording for masculine forms and suggest feminine "
          "corrections.")
    def check_voice(self, text: str) -> str:
        fixed, count = feminize(text)
        return f"исправлений: {count}\n\n{fixed}" if count else "всё в женском роде"
