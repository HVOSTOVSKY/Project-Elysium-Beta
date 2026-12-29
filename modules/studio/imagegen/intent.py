"""Detect requests to draw and references to a particular image model."""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

DRAW_RX = re.compile(
    r"(?<![а-яё])(на|пере|до)?рису|(?<![а-яё])нарис|изобраз|сгенер|генерир|"
    r"генерац|картин|рисун|(?<![а-яё])арт(?![а-яё])|артик|(?<![а-яё])кадр|"
    r"портрет|аватар|логотип|(?<![а-яё])лого(?![а-яё])|(?<![а-яё])мем|"
    r"иллюстрац|(?<![а-яё])обои|скетч|набросо?к|маскот|стилистик|"
    r"в\s+стиле|"
    r"пока[жз]\w*\s+(\w+\s+)?(как|кадр|геро|сцен|мест|себя|его|е[её]|их)|"
    r"(сделай|создай)\s.{0,40}(фото|изображ|картин)|"
    r"描いて|描け(?:[。！\s]|$)|描き直して|(?:画像|イラスト|ポスター|絵|写真|ロゴ)を?(?:生成|作|描)|"
    r"(?:画|绘制|生成|制作|设计).{0,12}(?:张|幅|图|画|海报|头像|插画|标志|壁纸)|"
    r"(?:帮我|请|给我)画|^画(?:一|两|个|只)|"
    r"\b(?:create|make|design)\b.{0,32}\b(?:logo|poster|portrait|avatar|wallpaper|icon)s?\b|"
    r"\b(draw|paint|picture|image|render|sketch|illustrat|generate)",
    re.I)

AGREE_RX = re.compile(
    r"^\W*(да|ага|угу|давай|ок|окей|хорошо|конечно|согласен|согласна|"
    r"рисуй|генерируй|продолжа\w*|го|валяй|можно|будь добр\w*|пожалуйста|"
    r"на\s+(свой|твой)\s+вкус|как\s+хочешь|сама\s+реши|любо[йую]|"
    r"yes|sure|ok|go ahead|はい|お願い(?:します)?|うん|好的|好啊|可以|行|没问题)\b", re.I)

OFFER_RX = re.compile(
    r"нарис(?:у|ова)|картин|сгенерир|изображ|рисун|промпт|кадр|"
    r"\b(?:shall i|could i|would you like me to|can i)\s+(?:draw|sketch|render|paint|illustrate)|"
    r"(?:描き|作り|生成し)ましょうか|(?:需要|要不要|要我).{0,12}(?:画|绘制|生成图片)", re.I)

_DECLINE = re.compile(
    r"\b(?:не|не надо|не нужно)\s+(?:рису|нарис|генерир|создава|создай)|"
    r"\b(?:do not|don't|don’t|never)\s+(?:draw|render|generate|paint|create|make)\b|"
    r"\b(?:drawing|painting|image generation) tutorial\b|"
    r"(?:描かないで|(?:生成|作成)しないで|画像は(?:不要|いらない))|"
    r"(?:不要|别|不用|无需)(?:再|给我|帮我)?(?:画|生成|绘制|做图)", re.I)


RECENT_DRAW_SEC = 3 * 3600

SEVERAL_RX = re.compile(
    r"(?<![а-яё])(?:две|двух|три|трёх|трех|четыре|пять|несколько|пару|"
    r"парочку|серию|вариант(?:а|ов|ы)|ещё одн|еще одн)(?![а-яё])|"
    r"\d+\s*(?:картин|рисун|штук|вариант|кадр)|"
    r"\b(?:two|three|four|five|several|multiple|a few|[2-9]|[1-9]\d+)\s+"
    r"(?:images|illustrations|pictures|variations|versions|sketches|posters|renders|portraits)\b|"
    r"(?:[2-9]|[1-9]\d+|[二两三四五六七八九十几数多])\s*(?:枚|张|幅)", re.I)

def asks_several(text: str) -> bool:
    """Detect requests for multiple images at once."""
    return bool(SEVERAL_RX.search(human_words(text)))

_BRACKETS = re.compile(r"\[[^\[\]]*\]", re.S)
_SERVICE = re.compile(r"навык|skill_load|вложени|изображени|from_last_image|"
                      r"denoise|уточнение по ходу", re.I)

def human_words(text: str) -> str:
    """Remove bracketed service hints from the user's message."""
    return _BRACKETS.sub(
        lambda m: "" if _SERVICE.search(m.group(0)) else m.group(0),
        str(text or "")).strip()

def asks_to_draw(text: str, last_reply: str = "", drew_recently: bool = False) -> bool:
    """Identify an explicit or contextual request for an image."""
    words = human_words(text)
    if not words or _DECLINE.search(words):
        return False
    if DRAW_RX.search(words):
        return True
    if last_reply and OFFER_RX.search(last_reply) and AGREE_RX.search(words):
        return True

    return drew_recently

_GENERIC_WORDS = {"mix", "model", "image", "qwen", "anima", "pony", "flux",
                  "krea", "turbo", "style", "diffusion", "edit", "remix",
                  "xl", "v6", "fp8"}

def _keys(entry: Any) -> set[str]:
    """List complete and shortened names a user may use for a model."""
    out: set[str] = set()
    for raw in (getattr(entry, "title", ""), getattr(entry, "name", "")):
        name = str(raw or "").split("|")[0].split(".safetensors")[0]
        words = [w for w in re.split(r"[^a-z0-9а-яё]+", name.lower()) if w]
        if not words:
            continue
        joined = "".join(words)
        if len(joined) >= 5:
            out.add(joined)
        first = words[0]
        if len(first) >= 5 and first not in _GENERIC_WORDS:
            out.add(first)
    return out

_TRANSLIT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya"})

def _near(key: str, token: str) -> bool:
    """Match approximate spellings of a model name."""
    from difflib import SequenceMatcher

    if len(token) < 5 or abs(len(token) - len(key)) > 3:
        return False
    return SequenceMatcher(None, key, token).ratio() >= 0.8

def _family(entry: Any) -> str:
    """Normalize family names such as Krea 2 to krea2."""
    return re.sub(r"[^a-z0-9]+", "", str(getattr(entry, "base", "") or "").lower())

def named_models(text: str, models: Iterable[Any]) -> list[Any]:

    words = human_words(text).lower()
    flat = re.sub(r"[^a-z0-9а-яё]+", "", words)
    tokens = {t for t in re.split(r"[^a-z0-9а-яё]+", words) if t}
    tokens |= {t.translate(_TRANSLIT) for t in tokens}
    models = list(models)
    strong = [e for e in models
              if any(k in tokens or (len(k) >= 8 and k in flat)
                     or any(_near(k, t) for t in tokens) for k in _keys(e))]
    family = [e for e in models if len(_family(e)) >= 4
              and (_family(e) in tokens or _family(e) in flat)]
    if strong and family:
        strong = [e for e in strong if e in family] or strong
    out, seen = [], set()
    for entry in strong or family:
        title = str(getattr(entry, "title", "") or getattr(entry, "name", ""))
        if title not in seen:
            seen.add(title)
            out.append(entry)
    return out

def named_model(text: str, models: Iterable[Any]) -> Any | None:

    words = human_words(text).lower()
    flat = re.sub(r"[^a-z0-9а-яё]+", "", words)
    tokens = {t for t in re.split(r"[^a-z0-9а-яё]+", words) if t}
    tokens |= {t.translate(_TRANSLIT) for t in tokens}
    found: list[Any] = []
    for entry in models:
        keys = _keys(entry)
        if any(k in tokens or (len(k) >= 8 and k in flat)
               or any(_near(k, t) for t in tokens) for k in keys):
            found.append(entry)

    titles = {str(getattr(e, "title", "") or getattr(e, "name", "")) for e in found}
    return found[0] if len(titles) == 1 else None
