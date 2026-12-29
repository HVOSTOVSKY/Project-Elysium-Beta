"""Known languages, study thresholds and interpretation in a scene."""

import re
from types import SimpleNamespace

FANTASY, FUTURE = "фэнтези", "будущее"
KEY = "языки"


def all_langs(world: dict) -> dict:
    return dict((world or {}).get(KEY) or {})


def of(world: dict, name: str) -> list[str]:
    raw = all_langs(world).get(name)
    if not isinstance(raw, list):
        return []
    return list(
        dict.fromkeys(

                lang
                for value in raw
                if isinstance(value, str)
                if (lang := canonical_language(value))

        )
    )


_LEVEL = re.compile("^(.*?)\\s*[(:—–-]?\\s*(\\d{1,3})\\s*(?:%|/\\s*100)?\\s*\\)?$")


def _split_level(word: str) -> tuple[str, int | None]:
    m = _LEVEL.match(word)
    if m and m.group(1).strip():
        return (m.group(1).strip(" .:(—–-"), min(100, int(m.group(2))))
    return (word, None)


def record(world: dict, name: str, text: str, keep: bool = False) -> dict:
    text = (text or "").strip()
    have = of(world, name)
    out = dict(world or {})
    words = []
    for raw in re.split("[;,]|\\s+и\\s+", text.lstrip("+-—– ")):
        word, level = _split_level(raw.strip(" .").lower())
        word = canonical_language(word)
        if not word:
            continue
        if (
            level is not None
            and level < LEARNED
            and (not text.startswith(("-", "—", "–")))
        ):
            if keep:
                study = dict(out.get(STUDY) or {})
                mine = dict(study.get(name) or {})
                mine[word] = max(progress_value(mine.get(word)), level)
                study[name] = mine
                out[STUDY] = study
                continue
            if level < PARTIAL:
                continue
        words.append(word)
    if not text:
        return out
    if text.startswith("+") or (keep and (not text.startswith(("-", "—", "–")))):
        have += [w for w in words if w not in have]
    elif text.startswith(("-", "—", "–")):
        have = [w for w in have if w not in words]
        study_rows = dict(out.get(STUDY) or {})
        if isinstance(study_rows.get(name), dict):
            study_rows[name] = {
                key: value
                for key, value in study_rows[name].items()
                if canonical_language(key) not in words
            }
            out[STUDY] = study_rows
    else:
        have = words
    every = all_langs(out)
    every[name] = list(dict.fromkeys(have))
    out[KEY] = every
    return out


LOCAL = "общий"

NATIVE: tuple[tuple[str, str], ...] = (
    ("орочий", "(?<![а-яё])(?:орк|орч|орочь|полуорк)"),
    ("гоблинский", "гоблин|хобгоблин"),
    ("эльфийский", "(?<![а-яё])(?:эльф|дроу|полуэльф)"),
    ("гномий", "(?<![а-яё])(?:гном|дварф)"),
    ("драконий", "(?<![а-яё])дракон|драконид"),
    (
        "демонический",
        "(?<![а-яё])(?:демон|бес(?:а|ы)?(?![а-яё])|суккуб|инкуб|черт(?:а|ы)?(?![а-яё]))",
    ),
    ("волчий", "(?<![а-яё])(?:волк|волчиц|canid|лютоволк)"),
    ("лисий", "(?<![а-яё])(?:лис\\w*|фокс)"),
    ("кошачий", "(?<![а-яё])(?:кошк|тигр|лев\\w*|пантер|рысь)"),
    ("звериный", "(?<![а-яё])(?:зверолюд|кицунэ|оборотн|антро)"),
    ("английский", "англичан|американ|британ|англоязычн|из (?:лондона|сша|нью)"),
    ("китайский", "китаец|китаянк|китайск\\w* (?:студент|турист|бизнес)"),
    ("японский", "японец|японк|из токио"),
    ("немецкий", "(?<![а-яё])немец|(?<![а-яё])немк|из берлин"),
    ("французский", "француз|из парижа"),
    ("испанский", "испанец|испанк|мексикан"),
    ("итальянский", "итальян"),
    ("арабский", "(?<![а-яё])араб"),
    ("корейский", "(?<![а-яё])коре(?:ец|янк)"),
)

_FOREIGN = frozenset((lang for lang, _rx in NATIVE))

_TRANSLATOR = re.compile(
    "переводчик|толмач|interpreter|bilingu|двуязыч|полиглот|говорит\\s+на\\s+всех|знает\\s+языки",
    re.I,
)

LEARNED = 70

PARTIAL = 30

STUDY = "языки_учёба"

_ALIASES = {
    "общий язык": LOCAL,
    "общий": LOCAL,
    "common": LOCAL,
    "русский язык": "русский",
    "русском": "русский",
    "русском языке": "русский",
    "по-русски": "русский",
    "английский язык": "английский",
    "английском": "английский",
    "по-английски": "английский",
    "эльфийский язык": "эльфийский",
    "эльфийском": "эльфийский",
    "орочий язык": "орочий",
    "орочьем": "орочий",
    "гоблинский язык": "гоблинский",
    "язык жестов": "язык жестов",
}


def canonical_language(value: str) -> str:
    value = re.sub("\\s+", " ", (value or "").strip().lower().replace("ё", "е"))
    value = re.sub("^на\\s+", "", value)
    if value.startswith("по-") and value.endswith("ски"):
        value = value[3:-3] + "ский"
    return _ALIASES.get(value, value)


def native(npc) -> str:
    card = getattr(npc, "card", None) or {}
    text = " ".join(
        [
            str(getattr(npc, "who", "") or ""),
            *(str(card.get(k) or "") for k in ("облик", "раса", "тело", "характер")),
        ]
    )
    return next((lang for lang, rx in NATIVE if re.search(rx, text, re.I)), "")


def speaks(world: dict, npc) -> list[str]:
    name = getattr(npc, "name", npc)
    said = of(world, str(name))
    own = native(npc) if not isinstance(npc, str) else ""
    if own and (not said or said == [LOCAL]):
        return [own]
    return said


def level(world: dict, hero: str, lang: str) -> int:
    lang = canonical_language(lang)
    mine = ((world or {}).get(STUDY) or {}).get(hero, {})
    if not isinstance(mine, dict):
        return 0
    return max(
        (
            progress_value(value)
            for name, value in mine.items()
            if canonical_language(name) == lang
        ),
        default=0,
    )


def progress_value(raw) -> int:
    try:
        return max(0, min(100, int(raw or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def study(world: dict, hero: str, lang: str, gain: int) -> tuple[dict, str]:
    lang = canonical_language(lang)
    if not lang or not hero or gain <= 0:
        return (world, "")
    out = dict(world or {})
    every = dict(out.get(STUDY) or {})
    mine = dict(every.get(hero) or {})
    was = level(world, hero, lang)
    mine = {
        name: value for name, value in mine.items() if canonical_language(name) != lang
    }
    now = min(100, was + gain)
    mine[lang] = now
    every[hero] = mine
    out[STUDY] = every
    note = ""
    if was < LEARNED <= now:
        out = record(out, hero, f"+ {lang}")
        note = f"{hero} теперь говорит на языке «{lang}» (с акцентом)"
    elif was < PARTIAL <= now:
        note = f"{hero} начинает понимать отдельные слова — {lang}"
    return (out, note)


def strangers(
    world: dict, hero: str, near: list, local: bool = False
) -> list[tuple[str, list[str]]]:
    mine = set(of(world, hero))
    if not mine and (not local):
        mine = {LOCAL}
    if not mine:
        return []
    out = []
    for npc in near:
        name = str(getattr(npc, "name", npc))
        theirs = set(speaks(world, npc))
        if not theirs or mine & theirs:
            continue
        if local and LOCAL in mine | theirs:
            other = (theirs if LOCAL in mine else mine) - {LOCAL}
            if other - _FOREIGN:
                continue
        out.append((name, sorted(theirs)))
    return out


def translators(near: list) -> list[str]:
    out = []
    for npc in near:
        text = " ".join(
            [
                str(getattr(npc, "who", "") or ""),
                str(getattr(npc, "bond", "") or ""),
                str((getattr(npc, "card", None) or {}).get("характер") or ""),
                str((getattr(npc, "card", None) or {}).get("заметки") or ""),
            ]
        )
        if _TRANSLATOR.search(text):
            out.append(str(getattr(npc, "name", npc)))
    return out


def shared(world: dict, hero: str, npc) -> list[str]:
    mine = set(of(world, hero))
    theirs = set(speaks(world, npc))
    return sorted(mine & theirs)


def line(world: dict, hero: str, near: list, local: bool = False) -> str:
    lost = strangers(world, hero, near, local)
    if not lost:
        return ""
    mine = of(world, hero)
    if not mine and (not local):
        mine = [LOCAL]
    bits_ok = []
    for npc in near[:6]:
        common = shared(world, hero, npc)
        if common:
            bits_ok.append(f"{getattr(npc, 'name', npc)} — общий: {', '.join(common)}")
    if not lost and (not bits_ok) and (not mine):
        return ""
    parts = []
    if mine:
        study_bits = []
        for lang, got in ((world or {}).get(STUDY) or {}).get(hero, {}).items():
            got = progress_value(got)
            if got < PARTIAL:
                stage = "пока не разбирает речь"
            elif got < LEARNED:
                stage = "понимает отдельные слова"
            else:
                stage = "освоен"
            if got < LEARNED:
                study_bits.append(f"{lang} {got}/100 ({stage})")
        parts.append(
            f"{hero} знает: {', '.join(mine)}"
            + (f"; учит: {', '.join(study_bits)}" if study_bits else "")
        )
    if bits_ok:
        parts.append("понимает рядом: " + "; ".join(bits_ok))
    if lost:
        bits, partial = ([], [])
        for name, langs in lost:
            best = max(langs, key=lambda lang: level(world, hero, lang))
            got = level(world, hero, best)
            bits.append(
                f"{name} ({', '.join(langs)}"
                + (f"; учит: {got}/100" if got else "")
                + ")"
            )
            if got >= PARTIAL:
                partial.append(name)
        parts.append(
            f"не понимает — {'; '.join(bits)}. Их речь передавай как реально непонятную: звуки, интонация, жесты и отдельные слова; НЕ пересказывай смысл, НЕ давай героине отвечать на неслышанное содержание. При уровне 30–69 она улавливает только отдельные слова/простые фразы, не свободный перевод. Не позволяй ей свободно говорить на языке, который она не освоила; переводчик должен отдельно пересказать услышанное"
        )
        if partial:
            parts.append(f"речь {', '.join(partial)} — урывками (отдельные слова)")
        help_tr = translators(near)
        if help_tr:
            parts.append(
                "переводчик рядом: " + ", ".join(help_tr) + " — может пересказать смысл"
            )
        else:
            parts.append("поймёт, если найдётся общий язык или переводчик")
    return "ЯЗЫК: " + ". ".join(parts) + "."


_LESSON = re.compile(
    "(?<![а-яё])(?:учит тебя|учат тебя|урок\\w*|повторяешь (?:за (?:ним|ней|ними) )?слов|учишь (?:слов|язык|фраз)|запоминаешь слов|объясняет (?:тебе )?(?:слов|значени)|учу (?:слов|язык|фраз)|повторяю слов)",
    re.I,
)

BARRIER = "языковой_барьер"


def barrier_on(world: dict) -> bool:
    return (world or {}).get(BARRIER) is not False


def after_turn(party, hero, prose: str, said: str, block: str) -> list[str]:
    world = party.world()
    if not barrier_on(world):
        return []
    near = list(party.near_npcs())
    lost = strangers(world, hero.name, near, local=party.era() not in (FANTASY, FUTURE))
    if not lost:
        return []
    text = re.split("(?im)^[ \\t*_]*варианты\\s*:", prose or "")[0]
    lesson = bool(_LESSON.search(text) or _LESSON.search(said or ""))
    exposure = bool(
        re.search(
            '[«“\\"].+?[»”\\"]|(?:говорит|сказал[аои]?|спрашивает|ответил[аои]?|шепчет|произносит|переговарива(?:ются|ет)|объясняет|обращается)\\b',
            text,
            re.I | re.S,
        )
    )
    if not lesson and (not exposure):
        return []
    notes = []
    languages_heard = set()
    for npc_name, langs in lost:
        candidates = [canonical_language(lang) for lang in langs]
        if len(candidates) == 1:
            if len(lost) == 1 or re.compile(
                r"(?<!\w)" + re.escape(npc_name.lower().replace("ё", "е")) + r"(?!\w)"
            ).search(text.lower().replace("ё", "е")):
                languages_heard.add(candidates[0])
            continue
        scene_low = text.lower().replace("ё", "е")
        mentioned = [
            lang
            for lang in candidates
            if re.search("(?<![а-яё])" + re.escape(lang) + "(?![а-яё])", scene_low)
        ]
        if len(mentioned) == 1:
            languages_heard.add(mentioned[0])
    for lang in sorted(languages_heard):
        world, note = study(world, hero.name, lang, 6 if lesson else 1)
        if note:
            notes.append(note)
    party.set_world(world)
    return notes


def scene(party):
    state = party.state
    known = {}
    learning = {}
    for name, actor in [
        (state["name"], state),
        *state.get("heroes", {}).items(),
        *state["npcs"].items(),
    ]:
        known[name] = actor.get("languages", [])
        learning[name] = actor.get("learning", {})
    from . import scene_runtime

    near = [
        SimpleNamespace(
            name=k,
            who=v.get("role", ""),
            card=v.get("details", {}),
            bond=v.get("bond", ""),
        )
        for k, v in state["npcs"].items()
        if scene_runtime.present(state, k)
    ]
    return {KEY: known, STUDY: learning}, near, party.era() not in (FANTASY, FUTURE)


def barrier(party):
    world, near, local = scene(party)
    return line(world, party.actor.name, near, local)


def practice(party, who, *, lesson=False, language=""):
    state = party.state
    world, near, local = scene(party)
    speaker = next((npc for npc in near if npc.name == who), None)
    if speaker is None:
        raise ValueError("speaker unavailable")
    hero = state["name"]
    lost = dict(strangers(world, hero, [speaker], local))
    if not lesson and not lost:
        return ""
    options = speaks(world, speaker) if lesson else lost[who]
    if language:
        lang = canonical_language(language)
        if lang not in options or lang in of(world, hero):
            raise ValueError("unavailable language")
    elif len(options) == 1:
        lang = options[0]
    elif lesson:
        raise ValueError("specify language")
    else:
        return ", ".join(options)
    if lesson and lang in of(world, hero):
        raise ValueError("already learned")
    world, note = study(world, hero, lang, 6 if lesson else 1)
    state["learning"] = world[STUDY][hero]
    if level(world, hero, lang) >= LEARNED:
        existing = state.setdefault("languages", [])
        if lang not in map(canonical_language, existing):
            existing.append(lang)
    return f"{lang} · {level(world, hero, lang)}/100" + (" · " + note if note else "")
