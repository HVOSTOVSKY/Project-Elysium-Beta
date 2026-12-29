"""Resolve family statements against the known cast and the selected hero."""

import re

from . import kinship, rumors, scene_reports
from .knowledge import roster_key

_ROLES = {
    roster_key(word): code for code, words in kinship.ROLES.items() for word in words
}
_ROLES.update(kinship.ALIASES)
_ROLES.update(
    {
        "матерью": "mother",
        "отцом": "father",
        "дочерью": "daughter",
        "сыном": "son",
        "братом": "brother",
        "сестрой": "sister",
        "мужем": "husband",
        "женой": "wife",
        "падчерицей": "stepdaughter",
        "пасынком": "stepson",
        "приемной дочерью": "adoptive_daughter",
        "приемным сыном": "adoptive_son",
        "приемной матерью": "adoptive_mother",
        "приемным отцом": "adoptive_father",
    }
)
_WORD = "|".join(map(re.escape, sorted(_ROLES, key=len, reverse=True)))
_OWNER = (
    r"(?:твой|твоя|ваш|ваша|его|ее|ей|ему|тебе|вам|моей|моим|твоей|твоим|вашей|вашим)"
)
_DIRECT = re.compile(
    rf"(.+?)(?: is your | [—–-] {_OWNER} | (?:стал[аи]?|был[аи]?|является) {_OWNER} |はあなたの|是你的)(как )?({_WORD})(?:です|だ)?"
)
_NAMED = re.compile(rf"(.+?)(?: [—–-] | (?:стал[аи]?|был[аи]?) )({_WORD})")
_INTRO = re.compile(rf"(?:your|{_OWNER}) ({_WORD}) (.+)")
_ADOPT = re.compile(
    r"(?:ты |вы |я |you |あなたは|你)(?:(удочерил[аи]?|усыновил[аи]?|adopted) |收养了)?(.+?)(?: as your (daughter|son)|を(養女|養子)にした|为(养女|养子))?"
)
_PARENT = re.compile(r"(.+?) (?:удочерил|усыновил)(а?) (?:тебя|меня|вас)(?: .*)?")
_CHOSEN = re.compile(r"(?:ты|я|вы) стал[аи]? (?:матерью|отцом) для (.+)")
_DOUBT = re.compile(
    r"\b(?:didn't|wasn't|никогда|неправда|возможно|может быть|или|maybe|either|or|would|could|seems?|untrue|показалось|якобы)\b|并非|没|不是|ずに"
)


def _cases(key, last=False):
    if "-" in key:
        parts = [_cases(piece, last) for piece in key.split("-")]
        return tuple("-".join(values) for values in zip(*parts, strict=True))
    if len(key) < 3 or not re.fullmatch("[а-я]+", key):
        return (key,) * 6
    if key == "петр":
        return (key, "петра", "петру", "петра", "петром", "петре")
    if last:
        if key.endswith(("ский", "цкий", "ый", "ой")):
            return (
                key,
                *(
                    key[:-2] + suffix
                    for suffix in (
                        "ого",
                        "ому",
                        "ого",
                        "им" if key.endswith("ий") else "ым",
                        "ом",
                    )
                ),
            )
        if key.endswith("ая"):
            return (
                key,
                *(key[:-2] + suffix for suffix in ("ой", "ой", "ую", "ой", "ой")),
            )
        if key.endswith(("ова", "ева", "ина", "ына")):
            return (
                key,
                *(key[:-1] + suffix for suffix in ("ой", "ой", "у", "ой", "ой")),
            )
        if key.endswith(("ов", "ев", "ин", "ын")):
            return (key, *(key + suffix for suffix in ("а", "у", "а", "ым", "е")))
        if key.endswith(("ых", "их", "ко")):
            return (key,) * 6
    if key.endswith("а"):
        stem, endings = (
            key[:-1],
            ("и" if key[-2] in "гкхжчшщ" else "ы", "е", "у", "ой", "е"),
        )
    elif key.endswith("я"):
        stem, endings = (
            key[:-1],
            (
                "и",
                "и" if key.endswith("ия") else "е",
                "ю",
                "ей",
                "и" if key.endswith("ия") else "е",
            ),
        )
    elif key.endswith(("й", "ь")):
        stem, endings = key[:-1], ("я", "ю", "я", "ем", "е")
    elif key[-1] not in "оеиуыэю":
        stem, endings = key, ("а", "у", "а", "ом", "е")
    else:
        return (key,) * 6
    return (key, *(stem + suffix for suffix in endings))


def forms(name):
    key = roster_key(name)
    if not key:
        return
    words = key.split()
    parts = [_cases(word, i > 0) for i, word in enumerate(words)]
    yield from dict.fromkeys(" ".join(row) for row in zip(*parts, strict=True))
    if len(words) == 1 and key.endswith(("а", "я", "ь")):
        for ending in {"а": ("ою",), "я": ("ею", "е"), "ь": ("и", "ью")}[key[-1]]:
            yield key[:-1] + ending


def aliases(names):
    cast = {}
    for name in names:
        labels = [name]
        if isinstance(names, dict):
            full = names[name].get("details", {}).get("полное_имя")
            if full:
                labels.append(full)
        for label in labels:
            for form in forms(label):
                if form in cast and cast[form] != name:
                    cast[form] = None
                else:
                    cast[form] = name
    return cast


def confirmed(text):
    for raw in scene_reports.sentences(text):
        line = roster_key(raw)
        if (
            "‹quoted›" not in line
            and not scene_reports._UNCERTAIN.search(line)
            and not _DOUBT.search(line)
        ):
            yield line


def _prefix(text, cast):
    for key in sorted(cast, key=len, reverse=True):
        if text == key or text.startswith((key + " ", key + ",")):
            return cast[key]
    return None


def match(line, cast, actor, *, addressed=True):
    """Return one relative, role and basis. Unattributed history needs an explicit owner."""
    key = roster_key(actor)
    if " is " in line:
        for sep in ("'s ", "’s "):
            who, _, role = line.partition(" is " + key + sep)
            if role in _ROLES and who in cast:
                return cast[who], _ROLES[role], ""
    for left, right in (("は", "の"), ("是", "的")):
        who, sep, role = line.partition(left + key + right)
        if sep and who in cast:
            role = role.removesuffix("です").removesuffix("だ")
            if role in _ROLES:
                return cast[who], _ROLES[role], ""
    for owner in forms(actor):
        if line.endswith(" " + owner):
            prefix = line.removesuffix(" " + owner)
            found = _NAMED.fullmatch(prefix)
            if found:
                return cast.get(found[1]), _ROLES[found[2]], ""
        if line.startswith(owner + " "):
            line = "ты " + line[len(owner) + 1 :]
            addressed = True
            break
    if not addressed:
        return None
    if found := _DIRECT.fullmatch(line):
        return cast.get(found[1]), _ROLES[found[3]], "chosen" if found[2] else ""
    if found := _INTRO.fullmatch(line):
        return _prefix(found[2], cast), _ROLES[found[1]], ""
    if found := _PARENT.fullmatch(line):
        return (
            cast.get(found[1]),
            "adoptive_mother" if found[2] else "adoptive_father",
            "",
        )
    if found := _CHOSEN.fullmatch(line):
        if who := cast.get(found[1]):
            return (
                who,
                "daughter" if roster_key(who).endswith(("а", "я")) else "son",
                "chosen",
            )
    if found := _ADOPT.fullmatch(line):
        verb, raw, english, ja, zh = found.groups()
        if verb and verb.startswith(("удочер", "усынов")):
            who = _prefix(raw, cast)
            if (
                who
                and raw not in cast
                and not re.search(r" (?:и |еще |давно|вчера)", raw)
            ):
                return None
            return (
                who,
                "adoptive_daughter" if verb.startswith("удочер") else "adoptive_son",
                "",
            )
        if (
            (verb == "adopted" and english)
            or (ja and line.startswith("あなたは"))
            or (zh and line.startswith("你收养了"))
        ):
            return (
                cast.get(raw),
                "adoptive_daughter"
                if english == "daughter" or ja == "養女" or zh == "养女"
                else "adoptive_son",
                "",
            )
    return None


def mentions(line, cast, who):
    return any(
        target == who and rumors.named(line, form) for form, target in cast.items()
    )
