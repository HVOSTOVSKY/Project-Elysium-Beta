"""Check Russian prose for mechanical problems beyond spelling."""
from __future__ import annotations

import logging
import re

from ely.core import quiet

_log = logging.getLogger("ely.verify.prose")

CYRILLIC = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ")
LATIN = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")

BUREAU = {
    "является": "просто «это» или глагол по смыслу",
    "являются": "просто «это» или глагол по смыслу",
    "осуществляется": "делается, идёт, работает",
    "осуществлять": "делать",
    "производится": "делается",
    "данный": "этот",
    "данная": "эта",
    "данное": "это",
    "в настоящее время": "сейчас",
    "в данный момент": "сейчас",
    "имеет место": "есть, происходит",
    "в связи с тем что": "потому что",
    "с целью": "чтобы",
    "в случае если": "если",
    "по причине того что": "потому что",
    "необходимо отметить": "просто скажите то, что хотели",
    "следует отметить": "просто скажите то, что хотели",
    "в рамках": "в, при, для",
    "на сегодняшний день": "сегодня, сейчас",
}

PLEONASM = {
    "более лучш": "лучше",
    "более хуже": "хуже",
    "самый наилучш": "лучший",
    "наиболее оптимальн": "оптимальный (он и так «наилучший»)",
    "первый дебют": "дебют",
    "период времени": "период или время",
    "в конечном итоге": "в итоге",
    "полностью уничтожен": "уничтожен",
    "свободная вакансия": "вакансия",
    "прейскурант цен": "прейскурант",
    "внутренний интерьер": "интерьер",
}

MAX_SENTENCE_WORDS = 40

ORTHO = (
    (r"сидлю", "сижу"),
    (r"проверять я пока не на чем", "проверять мне пока не на чем"),
    (r"вообщем", "в общем"),
    (r"в кратце", "вкратце"),
    (r"как-будто", "как будто"),
    (r"то-есть", "то есть"),
    (r"из за", "из-за"),
    (r"из под", "из-под"),
    (r"вс[её]-равно", "всё равно"),
    (r"что-ли", "что ли"),
    (r"по-этому", "поэтому"),
    (r"координально", "кардинально"),
    (r"будующ(\w*)", r"будущ\1"),
    (r"здела(\w*)", r"сдела\1"),
    (r"по приезду", "по приезде"),
    (r"по прибытию", "по прибытии"),
    (r"по окончанию", "по окончании"),
    (r"по завершению", "по завершении"),
    (r"по возвращению", "по возвращении"),
    (r"по истечению", "по истечении"),

    (r"впринципе", "в принципе"),
    (r"какбы", "как бы"),
    (r"тоесть", "то есть"),
    (r"вцелом", "в целом"),
    (r"вобщем", "в общем"),

    (r"кистк(а|и|е|у|ой|ою)", r"киск\1"),
    (r"в течении (часа|дня|недели|месяца|года|минуты|минут|секунды|суток|"
     r"ночи|всего|нескольких|двух|трёх|пяти|десяти|этого|того)",
     r"в течение \1"),
)

USAGE = (
    (r"\bлож(у|ишь|ит|им|ите|ат|ил|ила|ило|или|ить)\b",
     "употребление: «ложить» — просторечие, нужно «класть» или «положить»"),
    (r"\bоплат\w*\s+за\b",
     "употребление: «оплатить за» — нужно «оплатить что» или «заплатить за что»"),
    (r"\bсогласно\s+(плана|договора|приказа|закона|графика|расписания|"
     r"правил|инструкции|документа|решения)\b",
     "употребление: «согласно» требует дательного — «согласно плану, приказу»"),
    (r"\bблагодаря\s+(того|этого|чего)\b",
     "употребление: «благодаря» требует дательного — «благодаря тому, этому»"),
    (r"\bоде(ть|ла|л|ли|ну|нь|вать)\s+(куртку|шапку|очки|пальто|платье|костюм|"
     r"маску|перчатки|кольцо|наушники|футболку|свитер)",
     "употребление: вещь на себя НАдевают — «надеть куртку»; одевают кого-то"),
    (r"\bв следствии(?!\s+по)",
     "употребление: «вследствие» (= из-за) пишется слитно; «в следствии» — "
     "только о расследовании"),
    (r"\bв последствии\b",
     "употребление: «впоследствии» (= потом) пишется слитно"),
    (r"\bне смотря на (то|это)\b",
     "употребление: «несмотря на то что» (= хотя) пишется слитно"),
    (r"\bих(ний|няя|нее|ние|него|ней|них|ним)\b",
     "употребление: «ихний» — просторечие, нужно «их»"),
    (r"\bиграет\s+(большое\s+)?значение\b",
     "употребление: смешаны «играет роль» и «имеет значение»"),
)

def mixed_alphabet(word: str) -> bool:

    for piece in re.split(r"[-–—_./\\]", word):
        letters = [c for c in piece if c.isalpha()]
        if not letters:
            continue
        if any(c in CYRILLIC for c in letters) and \
                any(c in LATIN for c in letters):
            return True
    return False

def check_prose(text: str, spell: bool = False) -> list[str]:
    """List detected issues, returning an empty list when none are found."""
    troubles: list[str] = []

    text = re.sub(r"```.*?```", "·", text, flags=re.S)
    text = re.sub(r"`[^`\n]+`", "·", text)

    text = re.sub(r"https?://\S+", "·", text)
    low = text.lower()

    for word in re.findall(r"[^\s,.;:!?()\[\]«»\"'/]+", text):
        if mixed_alphabet(word):
            latin = "".join(c for c in word if c in LATIN)
            troubles.append(
                f"«{word}»: кириллица и латиница в одном слове (латинские: "
                f"{latin}). Поиск по такому слову не найдёт ничего, а глаз "
                f"разницы не увидит.")

    troubles += _language_slip(text)

    strange = re.findall(r"[\u4e00-\u9fff\u3040-\u30ff\u0600-\u06ff"
                         r"\u0e00-\u0e7f\uac00-\ud7af]+", text)
    if strange:
        troubles.append(
            f"чужое письмо в тексте: {' '.join(strange[:5])} — модель "
            f"сорвалась в другой язык. На глаз это заметно только если "
            f"смотреть, а смотрят обычно на смысл.")

    if re.search(r"(?<=\S) - (?=\S)", text):
        troubles.append("дефис между словами вместо тире: « - » → « — ». "
                        "Дефис соединяет части слова, тире разделяет части "
                        "предложения.")
    if re.search(r'"[^"]{2,}"', text):
        troubles.append('прямые кавычки "так" в русском тексте → «ёлочки». '
                        'Прямые — след машинного набора.')

    if re.search(r"\S[ \t]{2,}\S", text):
        troubles.append("двойные пробелы — след правки, который остался.")
    if re.search(r"\S[ \t]+[,.;:!?]", text):
        troubles.append("пробел перед знаком препинания.")
    if re.search(r"\.{4,}", text):
        troubles.append("многоточие — это ровно три точки.")

    if re.search(r"[а-яёa-z]{2,}\.[А-ЯЁ][а-яё]{2,}", text):
        troubles.append("пропущен пробел после точки: «слово.Слово».")
    if re.search(r"[а-яё]{2,},[а-яё]{2,}", text, re.I):
        troubles.append("пропущен пробел после запятой: «слово,слово». "
                        "Цифры не в счёт: «1,5» — число, а не ошибка.")
    if (re.search(r"([,;])\1+", text)
            or re.search(r"(?<=[а-яёa-z])\.\.(?=\s|$)", text)):
        troubles.append("знак препинания продублирован: «,,», «..». "
                        "Три точки — многоточие, а не ошибка.")

    for phrase, better in BUREAU.items():
        if re.search(rf"(?<![а-яё]){re.escape(phrase)}", low):
            troubles.append(f"канцелярит «{phrase}» → {better}.")

    for phrase, better in PLEONASM.items():
        if phrase in low:
            troubles.append(f"сказано дважды: «{phrase}» → {better}.")

    for pattern, note in USAGE:
        found = re.search(pattern, low)
        if found:
            troubles.append(f"{note} («{found.group(0)}»).")

    for match in re.finditer(r"\b(\w{3,})\s+\1\b", low):
        troubles.append(f"слово повторено подряд: «{match.group(1)}».")

    prose_only = "\n".join(
        line for line in text.splitlines()
        if line.strip() and not re.match(r"\s*([-*+>#|]|\d+[.)])", line))
    for sentence in re.split(r"(?<=[.!?])\s+", prose_only):
        words = len(sentence.split())
        if words > MAX_SENTENCE_WORDS:
            troubles.append(
                f"предложение на {words} слов: «{sentence[:60]}…». Длиннее "
                f"{MAX_SENTENCE_WORDS} читатель теряет начало к концу.")

    if spell:
        troubles += _spelling(text)
    return troubles

def _spelling(text: str) -> list[str]:

    known = {
        "фреймворк", "сэмплер", "латент", "эмбеддинг", "промпт", "токен",
        "плагин", "линтер", "хук", "бэкенд", "рендер", "апскейл", "чекпоинт",
        "телеграм", "гитхаб", "ядро", "элизиум", "элиза",
    }
    try:
        from spellchecker import SpellChecker
    except Exception as fault:                                    # noqa: BLE001
        quiet.warn(_log, "prose._spelling: %s", fault)
        return ["словарная проверка недоступна: нет pyspellchecker"]
    checker = SpellChecker(language="ru")
    words = [w.lower() for w in re.findall(r"[а-яёА-ЯЁ]{3,}", text)]
    bad = sorted(set(checker.unknown(words)) - known)
    return [f"незнакомое слово: {w}" for w in bad[:20]]

PROTECTED = re.compile(
    r"<(pre|code)\b[^>]*>.*?</\1>"
    r"|```.*?```|`[^`\n]+`|<[^>\n]{1,300}>|https?://\S+", re.S | re.I)

TYPO_FIXES = (

    (re.compile(r"(?<=\S)[ \t]{2,}(?=\S)"), " "),
    (re.compile(r"[ \t]+(?=[,;:!?])|[ \t]+(?=\.(?:\s|$))"), ""),
    (re.compile(r"\.{4,}"), "..."),

    (re.compile(r"(?<=\S) - (?=\S)"), " — "),

    (re.compile(r"\"([^\"\n]{1,300})\""), r"«\1»"),

    (re.compile(r"([а-яёa-z]{2,})\.([А-ЯЁ][а-яё]{2,})"), r"\1. \2"),

    (re.compile(r"([а-яё]{2,}),([а-яё]{2,})", re.I), r"\1, \2"),

    (re.compile(r"([,;])\1+"), r"\1"),
    (re.compile(r"(?<=[а-яёa-z])\.\.(?=\s|$)"), "."),
)

def _ortho_rule(wrong: str, right: str):

    rx = re.compile(rf"(?<![А-Яа-яЁё]){wrong}(?![А-Яа-яЁё])", re.I)

    def replace(match: re.Match[str]) -> str:
        fixed = match.expand(right)
        return fixed[:1].upper() + fixed[1:] if match.group(0)[:1].isupper() \
            else fixed
    return rx, replace

ORTHO_FIXES = tuple(_ortho_rule(wrong, right) for wrong, right in ORTHO)

def _fix(chunk: str) -> str:
    for pattern, replacement in TYPO_FIXES:
        chunk = pattern.sub(replacement, chunk)
    for pattern, replace in ORTHO_FIXES:
        chunk = pattern.sub(replace, chunk)
    return chunk

def polish(text: str) -> tuple[str, list[str]]:

    saved: list[str] = []

    def stash(match: re.Match[str]) -> str:
        saved.append(match.group(0))
        return f"\x00{len(saved) - 1}\x00"

    masked = _fix(PROTECTED.sub(stash, text))
    mark = re.compile(r"\x00(\d+)\x00")
    fixed = mark.sub(lambda m: saved[int(m.group(1))], masked)

    plain = mark.sub("ъ", masked)
    notes = check_prose(plain)

    prose = " ".join(line for line in plain.splitlines()
                     if not line.lstrip().startswith(("—", "-", "*", ">", "#", "•")))
    if prose.count(" — ") >= max(3, len(prose) // 250 + 1):
        notes.append("ритм: много тире подряд. Раздели длинную мысль на предложения, начни с сути.")
    if len(re.findall(r"\bне [^.!?\n]{1,65}, а ", prose, re.I)) >= 2:
        notes.append("ритм: повторяется противопоставление. Скажи прямо, что произошло, без лишних оговорок.")
    return fixed, notes

ENGLISH_STOPWORDS = frozenset(["a", "an", "the", "and", "or", "but", "if", "then", "than", "that", "this", "these", "those", "of", "in", "on", "at", "to", "for", "with", "from", "by", "as", "is", "are", "was", "were", "be", "been", "being", "do", "does", "did", "have", "has", "had", "you", "your", "yours", "he", "she", "it", "its", "they", "them", "their", "we", "our", "i", "me", "my", "not", "no", "what", "when", "where", "who", "whom", "which", "how", "why", "can", "could", "will", "would", "shall", "should", "about", "into", "over", "under", "again", "more", "most", "some", "any", "all", "one", "two", "there", "here"])

ФРАЗОЙ_ПОДРЯД = 4

_LATIN_RUN = re.compile(
    r"[A-Za-z][A-Za-z'’\-]*(?:[ \t,:;]+[A-Za-z][A-Za-z'’\-]*){3,}")

def english_phrases(text: str) -> list[str]:

    words = re.findall(r"[^\W\d_]+", text or "", flags=re.UNICODE)
    cyrillic = [w for w in words if w[0] in CYRILLIC]
    if len(words) < 12 or len(cyrillic) < len(words) * 0.15:
        return []
    out = []
    for hit in _LATIN_RUN.finditer(text):
        chunk = hit.group(0).strip(" ,:;")
        if any(w.lower() in ENGLISH_STOPWORDS
               for w in re.findall(r"[A-Za-z]+", chunk)):
            out.append(chunk)
    return out

def _language_slip(text: str) -> list[str]:

    words = re.findall(r"[^\W\d_]+", text, flags=re.UNICODE)
    if len(words) < 12:
        return []
    cyrillic = [w for w in words if w[0] in CYRILLIC]

    if len(cyrillic) < len(words) * 0.15:
        return []

    longest: list[str] = []
    run: list[str] = []
    for word in words:
        run = run + [word] if word[0] in LATIN else []
        if len(run) > len(longest):
            longest = run
    if len(longest) < ФРАЗОЙ_ПОДРЯД:
        return []
    if not any(w.lower() in ENGLISH_STOPWORDS for w in longest):
        return []
    return [f"речь съехала в другой язык: «{' '.join(longest[:8])}». "
            f"Отдельные английские имена законны, английские ФРАЗЫ в "
            f"русском ответе — нет."]
