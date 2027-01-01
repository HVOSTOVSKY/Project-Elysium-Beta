"""Transient guidance for Russian dialogue and narration."""

from __future__ import annotations

import re

from . import language

_CHAT = ("Говори как в дружеском разговоре, своими словами. Доведи мысль до конца. "
         "Без выдуманных воспоминаний. Спрашивай, только если нужно уточнение.")
_SCENE = ("Пиши сцену на «ты», живо и просто. Покажи, что видно и слышно. "
          "Свяжи предмет с действием, проверь, к чему относится каждая деталь. "
          "Мысли и решения оставь игроку.")
_OPENING = ("Сразу начни со сцены на «ты», в настоящем времени. Пиши простыми русскими фразами. "
            "Сохрани, что на ком надето и в каком состоянии вещи. У каждой детали свой предмет. "
            "Покажи, что происходит, без домыслов о причинах. Решения оставь игроку.")
_SUPPORT = re.compile(
    r"\b(?:без советов|совет(?:ов|ы|а)? (?:мне )?не (?:надо|нуж\w*)|"
    r"не (?:надо|нужно|хочу) (?:мне |ничего )?(?:совет\w*|решений)|"
    r"просто (?:послушай|выслушай|побудь рядом))\b", re.I)
_CORRECTION = re.compile(
    r"\bне (?!только\b|просто\b|столько\b)[^.,!?\n]{1,60},? а (?!также\b)|"
    r"^(?:нет,? я (?:про |имел[аи]? в виду)|поправка\b|ты перепутал[аи]?\b)", re.I)
_CHOICE = re.compile(
    r"^(?:а |давай |тогда |беру )?(?:перв|втор|трет|последн)"
    r"(?:ый|ой|ий|ую|ое|ая|юю|ье|ья|ью|ее|яя)\b(?=\s*(?:$|[.,!?…]|вариант|название|из ))|^[1-9][.)]?$", re.I)
_REF = re.compile(r"^(?:а |и |так )?(?:он[аои]?|его|е[её]|там|тогда|это|с ним|с ней)\b", re.I)
_IRONY = re.compile(r"^ну (?:да|конечно)[,!.…].*(?:всего[- ]то|обожаю|как же|ещ[её] бы)", re.I)
_INTENT = re.compile(r"\b(?:пока не|пока [а-яё]+ не|только собираюсь|собираюсь|если бы|хочу|думаю,? стоит ли)\b", re.I)
_OTHER = re.compile(
    r"\b(?:переведи|перевод на|перевести|(?:ответь|напиши|скажи)(?: это)? на (?!русском)\w+ском|по-(?!русски)\w+ски|json|yaml|xml|sql|"
    r"python|javascript|код|задай\w* (?:\w+ ){0,3}вопрос\w*|команду|скрипт|дословно|буквально|без изменений|стих\w*|"
    r"напиши (?:рассказ|сцену|текст|письмо|песню)|только (?:число|ответ))\b", re.I)
_FORMAT = re.compile(r"\b(?:только|верни|формат[ае]?)\s+(?:json|yaml|xml|код)\b", re.I)
_SPEECH = re.compile(
    r'(?:^|[.!?]\s*|(?<!не )\b(?:говорю|спрашиваю|отвечаю|шепчу|кричу|произношу)'
    r'(?:\s+[а-яё-]+){0,3}[:, ]+)[«“"]', re.I)
_END = re.compile(r"\[ЗАПИСИ\]|^[ \t]*\**Варианты\**[ \t]*(?=[:：]|$)", re.I | re.M)


def _conversation(text: str, previous: str) -> str:
    if _SUPPORT.search(text):
        return "Просто посочувствуй в одной-двух фразах. Без советов, расспросов и разбора чувств."
    if previous.rstrip().endswith("?") and re.fullmatch(
            r"да нет(?:[, ]+спасибо)?[!.,… ]*", text, re.I):
        return "Это мягкий отказ от предложения. Не считай первое слово согласием."
    if _CORRECTION.search(text):
        if re.search(r"как (?:ты )?понял[аи]?\b|повтори|что (?:ты )?понял[аи]?\b", text, re.I):
            return "Прими поправку. Одной фразой передай уточнённый смысл, сохрани роли и время. На этом остановись."
        return "Учти поправку. Различай отвергнутый и верный варианты, сохрани роли и время."
    if _IRONY.search(text):
        return "Проверь, нет ли здесь иронии. Ориентируйся на то, что случилось с человеком."
    if previous and _CHOICE.search(text) and re.search(r"\bили\b|\bлибо\b|\d[.)]|\|", previous, re.I):
        return "Свяжи выбор с вариантами в прошлой реплике. Назови выбранный вариант и ответь по существу."
    if previous and len(text) <= 110 and _REF.search(text):
        return "Сверь отсылку с прошлой репликой. Если подходят двое или два предмета, уточни, о ком или о чём речь."
    if re.search(r"^(?:с (?:новым годом|праздником|дн[её]м рождения)|поздравляю)\b", text, re.I):
        if "?" in text:
            return ("Это тёплое поздравление, здесь никто не спорит. Поздравь в ответ и откликнись на вопрос. "
                    "Если не уверена, скажи «кажется» или «не помню». Поделись, чему рада сейчас.")
        return "Ответь тепло на поздравление. Скажи прямо, чему рада сейчас."
    if _CLIPPED.match(language.prose(previous).strip()):
        return "Назови сам предмет разговора и что с ним происходит. Прочти фразу целиком, как вслух."
    return ""


_CLIPPED = re.compile(
    r"^(?:перв|втор|последн)(?:ый|ой|ий|ая|яя|ое|ее) "
    r"(?:официально|формально|буквально|фактически|технически)[.!](?:\s|$)", re.I)


def guide(said: str, history: list[dict], *, game: bool) -> str:
    """Select fixed hints without copying user text into instructions."""
    raw = said.strip()[:1800]
    if not raw or raw.startswith(("/", "[Служебно")) or language.WANTS_ENGLISH.search(raw):
        return ""
    if game:
        if raw.startswith("[Игрок просит") or _FORMAT.search(raw):
            return ""
        if raw.startswith("[сборка партии]"):
            return _OPENING if "\nДай вступление" in said and "1. gm_hero" not in said else ""
        opening = re.search(r"\b(?:дай|напиши|начни|покажи) (?:\w+ )?вступление\b", raw, re.I)
        hints = [_OPENING if opening else _SCENE]
        if _SPEECH.search(raw) and language.prose(raw) != language.prose(raw, quotes=False):
            hints.append("Сначала приведи слова игрока дословно, затем покажи реакцию собеседника.")
        if _INTENT.search(language.prose(raw)):
            hints.append("Различай намерение и поступок. Сохрани отрицания и условия.")
        return " ".join(hints)
    if raw.startswith("[") or "`" in raw or _OTHER.search(raw) or len(said) > 1800:
        return ""
    text = language.prose(raw).strip()
    if not re.search("[А-Яа-яЁё]", text) and not re.fullmatch(r"[1-9][.)]?", text):
        return ""
    previous = ""
    for msg in reversed(history[-6:]):
        if msg.get("role") == "user":
            break
        if msg.get("role") == "assistant" and not msg.get("tool_calls"):
            value = msg.get("content")
            previous = value[-1000:] if isinstance(value, str) else ""
            break
    hint = _conversation(text, previous)
    return f"{_CHAT} {hint}" if hint else _CHAT


def mend_parts(text: str, asked: str, *, game: bool) -> tuple[str, str]:
    """Keep options and state records outside the proofreading pass."""
    marker = _END.search(text) if game else None
    end = marker.start() if marker else len(text)
    return _mend_words(text[:end], asked, game=game), text[end:]


_CASE = re.compile(
    r"(?P<device>\b(?:[Тт]елефон|[Сс]мартфон|[Пп]ланшет|[Аа]йфон|[Мм]обильник) в )"
    r"(?P<detail>треснутом|треснувшем|кожаном|силиконовом|прозрачном|потрёпанном) чекане\b")

_AGREEMENT = re.compile(r"\b((?i:наш|ваш|этот|мой|твой|первый|второй|последний) )совместний\b")


def mend_prose(text: str, asked: str, *, game: bool) -> str:
    """Use the same local corrections in streamed and final text."""
    return "".join(mend_parts(text, asked, game=game))


def _mend_words(text: str, asked: str, *, game: bool) -> str:
    if not text or language.WANTS_ENGLISH.search(asked or ""):
        return text
    fixed = language.unmix_scripts(text, quoted_from=asked or "")[0]
    source = (asked or "").lower()
    case = game and "чекане" in fixed and "чекане" not in source
    agreement = "совместний" in fixed and "совместний" not in source
    if not (case or agreement):
        return fixed

    def replace(match: re.Match) -> str:
        detail = match["detail"].replace("треснутом", "треснувшем")
        return f"{match['device']}{detail} чехле"

    def correct(part: str) -> str:
        if agreement:
            part = _AGREEMENT.sub(r"\1совместный", part)
        return _CASE.sub(replace, part) if case else part

    chunks = []
    start = 0
    for literal in language.LITERAL.finditer(fixed):
        chunks.extend((correct(fixed[start:literal.start()]), literal.group()))
        start = literal.end()
    return "".join([*chunks, correct(fixed[start:])])


def word_task(english: list[str], russian: list[str], options: dict[str, list[str]]) -> str:
    """Request a short review of unresolved words."""
    points = []
    if english:
        points.append("английские слова и фразы посреди русской речи: "
                      f"{', '.join(english)} — для каждого дай русскую "
                      "замену в той форме, что подходит по смыслу и "
                      "падежу во фразе; фразу переводи целиком")
    if russian:
        lines = [f"{w}: {' / '.join(options.get(w) or [])} / оставить"
                 for w in russian]
        points.append("слова, которых нет в словаре, — выбери для каждого "
                      "вариант, подходящий по смыслу фразы, или «оставить», "
                      "если слово верное (имя, термин, разговорное):\n"
                      + "\n".join(lines))
    return ("Проверь слова из предыдущего ответа.\n— " + ";\n— ".join(points)
           + "\nОтвечай только строками вида «слово = замена», по одному "
           "слову в строке, без пояснений.")
