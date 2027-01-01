"""Detect language drift in Russian replies and check embedded code."""

from __future__ import annotations

import ast
import builtins
import re
from pathlib import Path

_CODE = re.compile(
    r"```.*?(?:```|\Z)"
    r"|(?i:<pre\b[^>]*>.*?(?:</pre>|\Z)|<code\b[^>]*>.*?(?:</code>|\Z))"
    r"|`[^`\n]*`"
    r"|https?://\S+|www\.\S+"
    r"|\S+@\S+"
    r"|<[^>\n]{1,80}>"
    r"|^[ \t]*>.*$"
    r"|\S*[/\\]\S*"
    r"|\b[\w-]+\.(?:[a-z]{1,5})\b"
    r"|\b\w*[_\d]\w*\b",
    re.S | re.M)


_QUOTES = re.compile(r"«[^»\n]*»|\"[^\"\n]*\"|“[^”\n]*”")


def _strip(text: str, quotes: bool = True) -> str:
    out = _CODE.sub(" ", text or "")
    return _QUOTES.sub(" ", out) if quotes else out


_LETTER = re.compile(r"[A-Za-zА-Яа-яЁё]")
_CYR = re.compile(r"[А-Яа-яЁё]")


_STRAY = re.compile(
    r"(?:^[\s,.!?:;(—-]*|[А-Яа-яЁё][\s,.!?:;(—-]+)"
    r"(?P<word>[A-Za-z][A-Za-z'’-]{2,})(?=$|[\s,.!?:;)—])")


_TECH = frozenset(["api", "cpu", "gpu", "ram", "vram", "url", "ssh", "git", "http", "https", "json", "yaml", "toml", "html", "css", "sql", "shell", "bash", "fish", "python", "linux", "windows", "telegram", "webui", "comfyui", "searxng", "rss", "lora", "vae", "clip", "unet", "seed", "sampler", "scheduler", "cfg", "steps", "checkpoint", "checkpoints", "prompt", "prompts", "token", "tokens", "context", "cache", "kv", "mmproj", "gguf", "llama", "qwen", "ornith", "flux", "pony", "sdxl", "krea", "danbooru", "inpaint", "upscale", "workflow", "node", "nodes", "output", "input", "temp", "tmp", "log", "logs", "debug", "release", "commit", "push", "pull", "merge", "branch", "diff", "patch", "lint", "ruff", "mypy", "pytest", "eslint", "regex", "cron", "systemd", "zram", "swap", "mlock", "mmap", "headless", "chrome", "firefox", "canvas", "hero", "fallback", "observer", "viewport", "ok", "hover", "footer", "header", "body", "opacity", "grid", "flex", "pattern", "timeline", "crop", "capture", "raw", "inode", "hardlink", "venv", "chroot", "timeout", "endpoint", "markdown", "chat", "admin", "browser", "file", "fix", "issue", "bug", "snap", "health", "roadmap", "tagline", "stdlib", "governor", "swappiness", "bento", "layout", "frontend", "backend", "server", "client", "docker", "script", "scripts", "tool", "tools", "skill", "skills", "stack", "cookie", "session", "sandbox", "proxy", "vpn", "wifi", "router", "driver", "kernel"])

WANTS_ENGLISH = re.compile(
    r"по-английск|на английск|английским|english|translate|переведи на англ|"
    r"in english|промпт|prompt", re.I)


def prose(text: str, quotes: bool = True) -> str:

    return _strip(text, quotes)


def english_share(text: str) -> float | None:

    letters = _LETTER.findall(prose(text))
    if len(letters) < 40:
        return None
    return sum(ch.isascii() for ch in letters) / len(letters)


def mostly_english(text: str, limit: float = 0.6) -> bool:
    share = english_share(text)
    return share is not None and share > limit


_LATIN_PHRASE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z'’]*(?:[ -][A-Za-z][A-Za-z'’]*)*(?![A-Za-z0-9_])")


BRANDS = frozenset({
    "whatsapp", "telegram", "instagram", "iphone", "android", "google",
    "youtube", "tiktok", "uber", "sms", "mms", "wi-fi", "wifi", "onlyfans",
    "tinder", "playstation", "xbox", "nintendo", "switch", "netflix",
    "spotify", "discord", "steam", "twitch", "vk", "facebook", "macbook",
    "ipad", "airpods", "apple", "samsung", "mortal", "kombat", "dota",
    "minecraft", "fifa", "gta", "ok", "dj", "vip", "sos", "id", "pin",
    "bmw", "audi", "mercedes", "porsche", "toyota", "zara", "gucci",
    "prada", "chanel", "dior", "starbucks", "mcdonald's", "ikea",
})


def stray_english(text: str, known: str = "", strict: bool = False) -> list[str]:

    if strict:
        clean = prose(text)
        if not _CYR.search(clean):
            return []
        seen_before = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’-]+",
                                                     known or "")} | BRANDS
        phrases: list[str] = []
        for match in _LATIN_PHRASE.finditer(clean):
            phrase = match.group(0).strip("'’- ")
            words = [w.lower() for w in re.findall(r"[A-Za-z'’]+", phrase)]
            if (len(phrase) < 2 or phrase in phrases
                    or all(w in seen_before for w in words)):
                continue
            phrases.append(phrase)
        return phrases[:8]


    if "`" in (text or ""):
        return []
    clean = prose(text)
    if not _CYR.search(clean):
        return []
    seen_before = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’-]+",
                                                 _named(known))}
    found: list[str] = []
    for match in _STRAY.finditer(clean):


        tail = _LOWER_RUN.match(clean, match.start("word"))
        phrase = (tail.group(0) if tail else match.group("word")).strip("'’- ")
        words = re.findall(r"[a-z'’-]+", phrase.lower())
        if (len(phrase) < 3 or "-" in phrase or phrase in found
                or all(w in _TECH or w in seen_before for w in words)):
            continue
        found.append(phrase)
    return found[:8]


_LOWER_RUN = re.compile(r"[a-z][a-z'’]*(?: [a-z][a-z'’]*)*")


def _named(known: str) -> str:

    keep = []
    for line in (known or "").splitlines():
        words = _LATIN_WORDS.findall(prose(line))
        if len(words) >= 6 and (english_share(line) or 0) >= 0.6:
            continue
        keep.append(line)
    return "\n".join(keep)


_LATIN_WORDS = re.compile(r"[A-Za-z]{2,}")


def parse_replacements(reply: str, words: list[str],
                       options: dict[str, list[str]] | None = None) -> dict[str, str]:

    wanted = {w.lower(): w for w in words}
    allowed = {k.lower(): {o.lower().replace("ё", "е") for o in v}
               for k, v in (options or {}).items()}
    out: dict[str, str] = {}
    for line in (reply or "").splitlines():

        m = re.match(r"\s*[-—•*]?\s*«?([A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё'’ -]*?)»?"
                     r"\s*(?:=|→|->)\s*(.+?)\s*$", line) or re.match(
            r"\s*[-—•*]?\s*«?([A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё'’-]*)»?"
            r"\s*:\s*(.+?)\s*$", line)
        if not m:
            continue
        key = m.group(1).lower()
        value = m.group(2).strip(" .;«»\"")
        if value.lower() in OK_MARKS:
            continue
        if key in allowed and value.lower().replace("ё", "е") not in allowed[key]:
            continue
        if (key in wanted and value and _CYR.search(value)
                and not re.search(r"[A-Za-z]", value) and len(value) <= 40
                and len(value.split()) <= 3 and value.lower() != key):
            out[wanted[key]] = value
    return out


OK_MARKS = frozenset({"верно", "ок", "ok", "правильно", "так и надо",
                      "без ошибки", "нет ошибки", "оставить"})


def parse_accepted(reply: str, words: list[str]) -> list[str]:

    wanted = {w.lower(): w for w in words}
    found: list[str] = []
    for line in (reply or "").splitlines():
        m = re.match(r"\s*[-—•*]?\s*«?([А-Яа-яЁё][А-Яа-яЁё-]*)»?\s*(?:=|→|->|:)"
                     r"\s*(.+?)\s*$", line)
        if m and m.group(1).lower() in wanted \
                and m.group(2).strip(" .;«»\"").lower() in OK_MARKS:
            found.append(wanted[m.group(1).lower()])
    return found


LITERAL = re.compile(f"(?:{_CODE.pattern})|(?:{_QUOTES.pattern})", _CODE.flags)
_WITH_SPEECH = re.compile(
    LITERAL.pattern + r"|^[ \t]*[—–][ \t]+(?P<line>[^\n]+?)(?=[ \t]+[—–][ \t]+|$)", LITERAL.flags)
_COPY = re.compile(r"\b(?:повтори|напечатай|воспроизведи|верни|скопируй|выведи) "
                   r"(?:это )?(?:дословно|буквально|без изменений)\b", re.I)


def exact_copy(text: str, asked: str) -> bool:
    return bool(asked and _COPY.search(asked) and text.strip() in asked)


def _mask(text: str, quoted_from: str, *, all_quotes: bool) -> tuple[str, list[str]]:
    protected: list[str] = []

    def keep(match: re.Match) -> str:
        protected.append(match.group())
        return f"\x00{len(protected) - 1}\x00"

    def literal(match: re.Match) -> str:
        part = match.group()
        if not all_quotes and _QUOTES.fullmatch(part) and part[1:-1] not in quoted_from:
            return _CODE.sub(keep, part)
        return keep(match)

    def protect(match: re.Match) -> str:
        if line := match["line"]:
            words = line.rstrip(".,!?… ")
            if not words or words not in quoted_from:
                return LITERAL.sub(literal, match.group())
        return literal(match)

    if quoted_from:
        return _WITH_SPEECH.sub(protect, text), protected
    pattern = LITERAL if all_quotes else _CODE
    return pattern.sub(keep, text), protected


def apply_replacements(text: str, table: dict[str, str], *, quoted_from: str = "") -> str:

    if not table:
        return text
    body, protected = _mask(text, quoted_from, all_quotes=True)
    for word, value in table.items():
        body = re.sub(rf"(?<![A-Za-zА-Яа-яЁё]){re.escape(word)}(?![A-Za-zА-Яа-яЁё])",
                      value.replace("\\", "\\\\"), body)
    return re.sub(r"\x00(\d+)\x00", lambda m: protected[int(m.group(1))], body)


_GREEK = "Α-Ωα-ωάέήίόύώϊϋΐΰ"
_MIXED = re.compile(rf"[A-Za-z{_GREEK}А-Яа-яЁё]+")
_LATIN_RUN = re.compile(r"[A-Za-z]+")
_GLUED_ENGLISH = re.compile(r"([А-Яа-яЁё]{2,})([a-z]*(?:c(?!h)|[wqx]|th)[a-z]*)")


_GREEK_RUN = re.compile(f"[{_GREEK}]+")
_GREEK_SOUND = str.maketrans({
    "α": "а", "ά": "а", "β": "б", "γ": "г", "δ": "д", "ε": "е", "έ": "е",
    "ζ": "з", "η": "и", "ή": "и", "θ": "ф", "ι": "и", "ί": "и", "ϊ": "и",
    "ΐ": "и", "κ": "к", "λ": "л", "μ": "м", "ν": "н", "ξ": "кс", "ο": "о",
    "ό": "о", "π": "п", "ρ": "р", "σ": "с", "ς": "с", "τ": "т", "υ": "у",
    "ύ": "у", "ϋ": "у", "ΰ": "у", "φ": "ф", "χ": "х", "ψ": "пс", "ω": "о",
    "ώ": "о"})
_TWIN = str.maketrans("aAeEoOpPcCxXyBHTMK", "аАеЕоОрРсСхХуВНТМК")
_TWINS = frozenset("aAeEoOpPcCxXyBHTMK")
_LATIN_WORD = re.compile(r"(?<![A-Za-zА-Яа-яЁё])[A-Za-z]{1,4}(?![A-Za-zА-Яа-яЁё])")
_PRONOUNS = {"he": "он", "she": "она", "they": "они", "we": "мы",
             "him": "его", "them": "их"}
_CYR_TAIL = re.compile(r"[А-Яа-яЁё][^\w]*$")
_CYR_HEAD = re.compile(r"^[^\w]*[А-Яа-яЁё]")
_SOUND = (("shch", "щ"), ("sch", "щ"), ("sh", "ш"), ("ch", "ч"), ("zh", "ж"),
          ("kh", "х"), ("ts", "ц"), ("ya", "я"), ("yu", "ю"), ("yo", "ё"),
          ("ye", "е"))
_SOUND_ONE = str.maketrans("abcdefghijklmnopqrstuvwxz",
                           "абкдефгхийклмнопкрстуввкз")


def _by_sound(run: str) -> str:
    low = run.lower()
    for latin, cyr in _SOUND:
        low = low.replace(latin, cyr)
    low = re.sub(r"(?<=[аеёиоуыэюя])y", "й", low).replace("y", "ы")
    low = low.translate(_SOUND_ONE)
    return low.upper() if run.isupper() and len(run) > 1 else (
        low[:1].upper() + low[1:] if run[:1].isupper() else low)


def _keep_case(was: str, now: str) -> str:
    return now.upper() if was.isupper() and len(was) > 1 else (
        now[:1].upper() + now[1:] if was[:1].isupper() else now)


def unmix_scripts(text: str, *, quoted_from: str = "") -> tuple[str, list[str]]:

    if not text or exact_copy(text, quoted_from) or not (_LATIN_RUN.search(text) or _GREEK_RUN.search(text)):
        return text or "", []
    fixes: list[str] = []

    def one(match: re.Match) -> str:
        word = match.group(0)
        latin = sum(len(run) for run in _LATIN_RUN.findall(word))
        greek = sum(len(run) for run in _GREEK_RUN.findall(word))
        cyr = len(_CYR.findall(word))
        brand = latin > cyr and bool(_LATIN_RUN.match(word))
        glued = _GLUED_ENGLISH.fullmatch(word)
        if glued and not brand:
            fixed = f"{glued.group(1)} {glued.group(2)}"
            fixes.append(f"{word} → {fixed}")
            return fixed
        fix_latin = bool(latin) and cyr >= 2 and not brand
        fix_greek = bool(greek) and cyr >= 1
        if not (fix_latin or fix_greek):
            return word
        fixed = _LATIN_RUN.sub(
            lambda run: (run.group(0).translate(_TWIN) if run.group(0) in _TWINS
                         else _by_sound(run.group(0))) if len(run.group(0)) == 1
            else _by_sound(run.group(0)), word) if fix_latin else word
        fixed = fixed if not fix_greek else _GREEK_RUN.sub(
            lambda run: _keep_case(run.group(0),
                                   run.group(0).lower().translate(_GREEK_SOUND)),
            fixed)
        if fixed != word:
            fixes.append(f"{word} → {fixed}")
        return fixed

    body, protected = _mask(text, quoted_from, all_quotes=False)
    text = _MIXED.sub(one, body)

    def pronoun(match: re.Match) -> str:
        word = match.group(0)
        before = text[:match.start()].rstrip()[-20:]
        after = text[match.end():].lstrip()[:20]
        russian = _PRONOUNS.get(word.lower())
        if not russian or not _CYR_HEAD.match(after or "") or (
                before and _CYR_TAIL.search(before) is None):
            return word
        fixed = russian.capitalize() if word[:1].isupper() else russian
        fixes.append(f"{word} → {fixed}")
        return fixed

    text = _LATIN_WORD.sub(pronoun, text)
    return re.sub(r"\x00(\d+)\x00", lambda m: protected[int(m.group(1))], text), fixes


NAMED_TOOL = re.compile(r"(?:начни|начинай|начать|вызови|используй)\s+(?:с\s+|со\s+)?`?[a-z][a-z0-9]*_[a-z0-9_]+",
                        re.I)

def mend_step(text: str, asked: str) -> str:

    if not text or WANTS_ENGLISH.search(asked or ""):
        return text
    return unmix_scripts(text, quoted_from=asked or "")[0]

_WORD = re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*")
_HUNSPELL_DICT = "ru_RU"


KNOWN_STEMS: tuple[str, ...] = (
    "своп", "промпт", "баг", "рендер", "токен", "пресет", "бриф", "скрин",
    "фурри", "фембо", "хаб", "имплант", "нейро", "кибер", "планшетник",
    "аниме", "анимешн", "чиби", "кошкодевоч", "лор", "квест", "дебаф",
    "баф", "скилл", "ачив", "стрим", "лайк", "чекпоинт", "лора", "апскейл",
    "инпейнт", "семпл", "сэмпл", "вайб", "кринж", "фича", "фикс", "коммит",
    "деплой", "логин", "юзер",


    "кофемашин", "сглатыва", "холдер", "питчер", "капучин", "латте",
    "эспрессо", "бариста", "дых", "вагин", "обмяк", "стринг", "пирсинг",
    "распира", "гиперчувств", "стекаешь", "растворяйся",
)


def known_word(word: str, learned: set[str] | frozenset[str] = frozenset()) -> bool:
    low = word.lower().replace("ё", "е")
    return low in learned or low.startswith(KNOWN_STEMS)


def load_learned(path) -> set[str]:

    try:
        return {w.strip().lower().replace("ё", "е")
                for w in path.read_text(encoding="utf-8").split() if w.strip()}
    except (OSError, AttributeError):
        return set()


def remember_learned(path, words: list[str]) -> None:
    if not words or path is None:
        return
    have = load_learned(path)
    fresh = [w.lower().replace("ё", "е") for w in words
             if w.lower().replace("ё", "е") not in have]
    if not fresh:
        return
    try:
        with Path(path).open("a", encoding="utf-8") as fh:
            fh.write("\n".join(fresh) + "\n")
    except OSError:
        pass


_MORPH_UNKNOWN = None


def register_morph_unknown(fn) -> None:

    global _MORPH_UNKNOWN
    _MORPH_UNKNOWN = fn


def unknown_words(text: str, limit: int = 10,
                  learned: set[str] | frozenset[str] = frozenset()) -> list[str]:

    import shutil
    import subprocess

    clean = prose(text, quotes=False)
    if not _CYR.search(clean):
        return []
    has_hunspell = bool(shutil.which("hunspell"))
    if not has_hunspell and _MORPH_UNKNOWN is None:
        return []
    candidates: list[str] = []
    for m in _WORD.finditer(clean):
        word = m.group(0)
        if len(word) < 3 or word in candidates:
            continue
        if word[0].isupper():
            before = clean[:m.start()].rstrip(" «\"(—-–")
            if before and before[-1] not in ".!?\n:":
                continue
        candidates.append(word)
    if not candidates:
        return []
    if not has_hunspell:


        checker = _MORPH_UNKNOWN
        if checker is None:
            return []
        return list(checker(candidates, limit=limit))[:limit]
    try:
        done = subprocess.run(
            ["hunspell", "-d", _HUNSPELL_DICT, "-l"], input="\n".join(candidates),
            capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    bad = [w for w in done.stdout.split() if w and not known_word(w, learned)]
    return list(dict.fromkeys(bad))[:limit]


def suggestions(words: list[str], limit: int = 4) -> dict[str, list[str]]:

    import subprocess

    if not words:
        return {}
    try:
        done = subprocess.run(
            ["hunspell", "-d", _HUNSPELL_DICT, "-a"], input="\n".join(words),
            capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return {}
    out: dict[str, list[str]] = {}
    for line in done.stdout.splitlines():
        m = re.match(r"& (\S+) \d+ \d+: (.+)$", line)
        if m:
            word = m.group(1)


            opts = [o.strip() for o in m.group(2).split(",")
                    if o.strip() and " " not in o.strip()
                    and _one_typo(word, o.strip())]
            if opts:
                out[word] = opts[:limit]
    return out


def _one_typo(a: str, b: str) -> bool:

    a = a.lower().replace("ё", "е")
    b = b.lower().replace("ё", "е")
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return (len(diff) == 2 and diff[1] == diff[0] + 1
                and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


_EQUATION = re.compile(
    r"(?<![\w.])(\d+(?:\s*[+\-−]\s*\d+)+)\s*=\s*(-?\d+)(?!\w|\.\d)")
_PY_BLOCK = re.compile(r"```(?:python|py)[ \t]*\n(.*?)```", re.S | re.I)


def _number(node: ast.AST) -> int:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _number(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        left, right = _number(node.left), _number(node.right)
        return left + right if isinstance(node.op, ast.Add) else left - right
    raise ValueError("не целочисленное выражение")


def arithmetic_errors(text: str) -> list[str]:

    found: list[str] = []
    plain = _QUOTES.sub(" ", re.sub(r"```.*?```|`[^`\n]*`", " ", text or "", flags=re.S))
    for match in _EQUATION.finditer(plain):
        try:
            tree = ast.parse(match.group(1).replace("−", "-"), mode="eval")
            actual = _number(tree.body)
        except (ValueError, SyntaxError):
            continue
        if actual != int(match.group(2)):
            expression = " ".join(match.group(1).split())
            found.append(f"{expression}: результат {actual}")
    return found[:4]


_COUNT_NOUNS = {
    "файл": ("файл", "файла", "файлов"),
    "тест": ("тест", "теста", "тестов"),
    "ошибка": ("ошибка", "ошибки", "ошибок"),
    "предупреждение": ("предупреждение", "предупреждения", "предупреждений"),
    "вызов": ("вызов", "вызова", "вызовов"),
    "шаг": ("шаг", "шага", "шагов"),
    "строка": ("строка", "строки", "строк"),
    "слово": ("слово", "слова", "слов"),
    "факт": ("факт", "факта", "фактов"),
    "параметр": ("параметр", "параметра", "параметров"),
    "команда": ("команда", "команды", "команд"),
    "модель": ("модель", "модели", "моделей"),
    "час": ("час", "часа", "часов"),
    "минута": ("минута", "минуты", "минут"),
    "день": ("день", "дня", "дней"),
}
_COUNT_NOUN = re.compile(
    r"(?<![\w.])(\d+)\s+(" + "|".join(
        sorted({form for forms in _COUNT_NOUNS.values() for form in forms}, key=len, reverse=True))
    + r")(?![а-яё])", re.I)


def _count_form(number: int, forms: tuple[str, str, str]) -> str:
    tail = number % 100
    if 11 <= tail <= 14:
        return forms[2]
    if tail % 10 == 1:
        return forms[0]
    if 2 <= tail % 10 <= 4:
        return forms[1]
    return forms[2]


def number_agreement_errors(text: str) -> list[str]:

    clean = _QUOTES.sub(" ", re.sub(r"```.*?```|`[^`\n]*`", " ", text or "", flags=re.S))
    found = []
    for match in _COUNT_NOUN.finditer(clean):
        number = int(match.group(1))
        actual = match.group(2).lower()
        forms = next((forms for forms in _COUNT_NOUNS.values() if actual in forms), None)
        if forms is None:
            continue
        expected = _count_form(number, forms)
        if actual != expected:
            found.append(f"{number} {actual}: правильно «{number} {expected}»")
    return found[:4]


def _for_typos(tree: ast.AST) -> list[tuple[int, str, str, str, bool]]:
    defined = set(dir(builtins))
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            defined.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
        elif isinstance(node, ast.alias):
            defined.add(node.asname or node.name.split(".", 1)[0])
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) \
                or not isinstance(node.iter, ast.Name):
            continue
        word = node.iter.id
        if word in defined:
            continue
        near = next((name for name in sorted(defined)
                     if _one_typo(word, name)), "")
        if near:
            found.append((getattr(node, "lineno", 0), ast.unparse(node.target),
                          word, near, isinstance(node, (ast.For, ast.AsyncFor))))
    return found


def python_issues(text: str) -> list[str]:

    found: list[str] = []
    for match in _PY_BLOCK.finditer(text or ""):
        try:
            tree = ast.parse(match.group(1))
        except SyntaxError as error:
            found.append(f"Python, строка {error.lineno}: {error.msg}")
            continue
        found.extend(f"Python, строка {line}: «{word}» не объявлено; "
                     f"похоже на «{near}»"
                     for line, _target, word, near, _statement in _for_typos(tree))
    return found[:6]


def python_repairs(text: str) -> list[str]:

    found = []
    for match in _PY_BLOCK.finditer(text or ""):
        try:
            tree = ast.parse(match.group(1))
        except SyntaxError:
            continue
        for _line, target, word, near, statement in _for_typos(tree):
            colon = ":" if statement else ""
            found.append(f"`for {target} in {near}{colon}` вместо "
                         f"`for {target} in {word}{colon}`")
    return found[:6]


def _repair_python_block(code: str) -> tuple[str, list[str]]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code, []
    typos = {(line, word): near
             for line, _target, word, near, _statement in _for_typos(tree)}
    starts = [0]
    for line in code.splitlines(keepends=True):
        starts.append(starts[-1] + len(line.encode("utf-8")))
    raw = code.encode("utf-8")
    edits = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) \
                or not isinstance(node.iter, ast.Name):
            continue
        near = typos.get((getattr(node, "lineno", 0), node.iter.id))
        if not near:
            continue
        start = starts[node.iter.lineno - 1] + node.iter.col_offset
        end_line, end_col = node.iter.end_lineno, node.iter.end_col_offset
        if end_line is None or end_col is None:
            continue
        end = starts[end_line - 1] + end_col
        if raw[start:end].decode("utf-8") == node.iter.id:
            edits.append((start, end, node.iter.id, near, node.iter.lineno))
    for start, end, _word, near, _line in reversed(edits):
        raw = raw[:start] + near.encode("utf-8") + raw[end:]
    changes = [f"строка {line}: {word} → {near}"
               for _start, _end, word, near, line in edits]
    return raw.decode("utf-8"), changes


def repair_python(text: str) -> tuple[str, list[str]]:

    changes = []

    def repair(match: re.Match) -> str:
        code, found = _repair_python_block(match.group(1))
        changes.extend(found)
        before = match.start(1) - match.start(0)
        after = match.end(1) - match.start(0)
        return match.group(0)[:before] + code + match.group(0)[after:]

    return _PY_BLOCK.sub(repair, text or ""), changes


def precision_issues(text: str) -> list[str]:

    return arithmetic_errors(text) + number_agreement_errors(text) + python_issues(text)


NUDGE = ("[Служебно, не от человека: прошлую реплику ты написала "
         "по-английски. Разговор идёт по-русски — дальше пиши по-русски, "
         "и мысли, и ответ.]")
