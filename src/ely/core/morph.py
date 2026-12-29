"""Dependency-free Russian morphology with a Snowball Porter stemmer and stop words."""

from __future__ import annotations

import functools
import re

_VOWELS = set("аеиоуыэюя")

def _by_length(*endings: str) -> tuple[str, ...]:

    return tuple(sorted(endings, key=len, reverse=True))


_PERFECTIVE_1 = _by_length("вшись", "вши", "в")
_PERFECTIVE_2 = _by_length("ившись", "ывшись", "ивши", "ывши", "ив", "ыв")
_ADJECTIVE = _by_length("ими", "ыми", "его", "ого", "ему", "ому", "ее", "ие", "ые", "ое",
              "ей", "ий", "ый", "ой", "ем", "им", "ым", "ом", "их", "ых", "ую",
              "юю", "ая", "яя", "ою", "ею")
_PARTICIPLE_1 = _by_length("ем", "нн", "вш", "ющ", "щ")
_PARTICIPLE_2 = _by_length("ивш", "ывш", "ующ")
_REFLEXIVE = _by_length("ся", "сь")
_VERB_1 = _by_length("ла", "на", "ете", "йте", "ли", "й", "л", "ем", "н", "ло", "но",
           "ет", "ют", "ны", "ть", "ешь", "нно")
_VERB_2 = _by_length("ила", "ыла", "ена", "ейте", "уйте", "ите", "или", "ыли", "ей",
           "уй", "ил", "ыл", "им", "ым", "ен", "ило", "ыло", "ено", "ят",
           "ует", "уют", "ит", "ыт", "ены", "ить", "ыть", "ишь", "ую", "ю")
_NOUN = _by_length("иями", "ями", "ами", "ией", "иям", "ием", "иях", "ев", "ов", "ие",
         "ье", "еи", "ии", "ей", "ой", "ий", "ям", "ем", "ам", "ом", "ах",
         "ях", "ию", "ью", "ия", "ья", "а", "е", "и", "й", "о", "у", "ы",
         "ь", "ю", "я")
_SUPERLATIVE = _by_length("ейше", "ейш")
_DERIVATIONAL = _by_length("ость", "ост")


def _regions(word: str) -> tuple[int, int]:

    rv = len(word)
    for i, ch in enumerate(word):
        if ch in _VOWELS:
            rv = i + 1
            break

    def after_vc(start: int) -> int:
        for i in range(start + 1, len(word)):
            if word[i] not in _VOWELS and word[i - 1] in _VOWELS:
                return i + 1
        return len(word)

    r1 = after_vc(0)
    r2 = after_vc(r1) if r1 < len(word) else len(word)
    return rv, r2


def _strip(word: str, rv: int, endings: tuple[str, ...]) -> str | None:

    for ending in endings:
        if word.endswith(ending) and len(word) - len(ending) >= rv:
            return word[:len(word) - len(ending)]
    return None


def _strip_group(word: str, rv: int, group1: tuple[str, ...],
                 group2: tuple[str, ...]) -> str | None:

    best, first = "", False
    for group, is_first in ((group1, True), (group2, False)):
        for ending in group:
            if (len(ending) > len(best) and word.endswith(ending)
                    and len(word) - len(ending) >= rv):
                best, first = ending, is_first
    if not best:
        return None
    start = len(word) - len(best)
    if first and (start - 1 < rv or word[start - 1] not in "ая"):
        return None
    return word[:start]


@functools.lru_cache(maxsize=65536)
def stem(word: str) -> str:

    word = word.lower().replace("ё", "е")
    if not word or not re.fullmatch(r"[а-я-]+", word):
        return word
    rv, r2 = _regions(word)


    cut = _strip_group(word, rv, _PERFECTIVE_1, _PERFECTIVE_2)
    if cut is not None:
        word = cut
    else:
        cut = _strip(word, rv, _REFLEXIVE)
        if cut is not None:
            word = cut
        adjective = _strip(word, rv, _ADJECTIVE)
        if adjective is not None:
            word = adjective
            participle = _strip_group(word, rv, _PARTICIPLE_1, _PARTICIPLE_2)
            if participle is not None:
                word = participle
        else:
            verb = _strip_group(word, rv, _VERB_1, _VERB_2)
            if verb is not None:
                word = verb
            else:
                noun = _strip(word, rv, _NOUN)
                if noun is not None:
                    word = noun


    if word.endswith("и") and len(word) - 1 >= rv:
        word = word[:-1]


    for ending in _DERIVATIONAL:
        if word.endswith(ending) and len(word) - len(ending) >= r2:
            word = word[:-len(ending)]
            break


    if word.endswith("нн") and len(word) - 2 >= rv:
        word = word[:-1]
    else:
        superlative = _strip(word, rv, _SUPERLATIVE)
        if superlative is not None:
            word = superlative
            if word.endswith("нн") and len(word) - 2 >= rv:
                word = word[:-1]
        elif word.endswith("ь") and len(word) - 1 >= rv:
            word = word[:-1]
    return word


STOPWORDS = frozenset({
    "а", "без", "более", "бы", "был", "была", "были", "было", "быть", "в",
    "вам", "вас", "весь", "во", "вот", "все", "всего", "всех", "вы", "где",
    "да", "даже", "для", "до", "его", "ее", "если", "есть", "еще", "ещё",
    "же", "за", "здесь", "и", "из", "или", "им", "их", "к", "как", "какая",
    "какие", "каким", "какое", "какой", "когда", "кого", "кому", "кто", "ли",
    "либо", "мне", "меня", "мной", "мы", "на", "над", "надо", "нам", "нас",
    "наш", "наша", "наше", "наши", "не", "него", "нее", "нельзя", "нет", "ни",
    "них", "но", "ну", "нужно", "о", "об", "обычно", "однако", "он", "она",
    "они", "оно", "от", "очень", "по", "под", "при", "про", "просто", "раз",
    "с", "сам", "себя", "свой", "своя", "со", "так", "также", "такой", "там",
    "твой", "те", "тебе", "тебя", "тем", "то", "тогда", "того", "тоже", "той",
    "только", "том", "тот", "ту", "тут", "ты", "у", "уже", "хотя", "чего",
    "чей", "чем", "что", "чтобы", "чье", "чья", "эта", "эти", "это", "этого",
    "этой", "этом", "этот", "я", "почему", "зачем", "который", "которая",
    "которое", "которые", "можно", "будет", "вообще",
})

_WORD = re.compile(r"[\w-]+", re.UNICODE)
_STOP_STEMS: frozenset[str] = frozenset()


def is_stopword(word: str) -> bool:

    global _STOP_STEMS
    word = word.lower().replace("ё", "е")
    if word in STOPWORDS:
        return True
    if not _STOP_STEMS:
        _STOP_STEMS = frozenset(stem(w) for w in STOPWORDS if len(w) >= 4)
    return len(word) >= 4 and stem(word) in _STOP_STEMS


_CONSONANTS = set("бвгджзйклмнпрстфхцчшщ")


def search_prefixes(word: str) -> list[str]:

    base = stem(word)
    if len(base) < 3:
        base = word.lower().replace("ё", "е")
    out = [base]
    if (len(base) >= 6 and base[-1] in _CONSONANTS and base[-2] in "ое"
            and base[-3] in _CONSONANTS):
        out.append(base[:-2])
    return out


def words(text: str, min_len: int = 2) -> list[str]:

    out = []
    for raw in _WORD.findall(str(text or "").lower().replace("ё", "е")):
        raw = raw.strip("-_")
        if len(raw) >= min_len and not raw.isdigit() and not is_stopword(raw):
            out.append(raw)
    return out


def stems(text: str, min_len: int = 2) -> list[str]:

    return list(_stems(str(text or ""), min_len))


@functools.lru_cache(maxsize=8192)
def _stems(text: str, min_len: int) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for word in words(text, min_len):
        seen.setdefault(stem(word), None)
    return tuple(s for s in seen if s)


def overlap(query: str, text: str) -> float:

    wanted = stems(query, min_len=3)
    if not wanted:
        return 0.0
    have = set(stems(text, min_len=2))
    hits = 0
    for s in wanted:
        if s in have or (len(s) >= 4 and any(h.startswith(s) or s.startswith(h)
                                            for h in have if len(h) >= 4)):
            hits += 1
    return hits / len(wanted)


_NEGATION = frozenset({"не", "нет", "ни", "никогда", "ничего", "без", "нельзя"})


def _polarity(text: str) -> int:
    return sum(1 for w in _WORD.findall(str(text or "").lower()) if w in _NEGATION)


def similarity(left: str, right: str) -> float:

    a, b = set(stems(left, 2)), set(stems(right, 2))
    if not a or not b:
        return 0.0
    score = len(a & b) / len(a | b)
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    if len(small) >= 3 and small <= big:
        score = max(score, 0.85)
    if _polarity(left) % 2 != _polarity(right) % 2:
        score *= 0.5
    return score
