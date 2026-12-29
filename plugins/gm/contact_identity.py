"""Resolve a single introduction in confirmed narration and move the contact card."""

import re

from . import (
    attitudes,
    contact_links,
    knowledge,
    meetings,
    npc_dialogue,
    npc_items,
    npc_mood,
    regional_names,
    scene_runtime,
)

_NAME = r"(?:[А-ЯЁA-Z][а-яёa-z]+(?:-[А-ЯЁA-Z][а-яёa-z]+)?|[ァ-ヺー]{2,16}|[一-龥]{2,6})"
_REVEAL = re.compile(
    r"(?i:\b(?:меня зовут|зовут меня|мо[её] имя|зови меня|называй меня|его зовут|е[её] зовут|"
    r"my name is|call me|introduced (?:himself|herself|themselves) as)\s+|"
    r"\bя\s*[—–-]\s*|(?P<case>\b(?:представил(?:ся|ась)|назвал(?:ся|ась))\s+(?:тебе\s+)?)|"
    r"私の名前は|私の名は|我叫(?![你他她])|我的名字是)"
    rf"\s*[«“「\"]?(?P<name>{_NAME})(?=です|と申します|$|[^\w-])"
)
_INDIRECT = re.compile(
    r"\b(?:письм\w*|записк\w*|прочита\w*|пример|ты|вспомни\w*|вчера|притвор\w*|"
    r"letter|yesterday|message|read|example|you|pretend\w*)\b|手紙|あなた|回忆|短信|信中"
)


def candidates(body, state, role):
    others = [
        who
        for who in (*state["npcs"], state["name"], *state.get("heroes", {}))
        if who != role
    ]
    for line in re.split(r"[.。!！;；\n]", body):
        low = line.casefold()
        if meetings._HYPOTHETICAL.search(low) or _INDIRECT.search(low):
            continue
        for match in _REVEAL.finditer(line):
            prefix = low[: match.start()]
            suffix = low[match.end() :]
            attribution = re.search(
                r"(?:сказал[аи]?|ответил[аи]?|произн[её]с(?:ла)?|said|replied)\s+(\w+)",
                suffix,
            )
            if attribution and attribution[1] in knowledge.roster(others):
                continue
            if any(
                re.search(
                    r"(?<!\w)" + re.escape(who.split()[0].casefold()) + r"(?!\w)",
                    prefix,
                )
                for who in others
            ):
                continue
            name = match["name"]
            if match["case"] and len(name) > 4:
                if name.endswith(("еем", "ием", "аем")):
                    name = name[:-2] + "й"
                elif name.endswith("ией"):
                    name = name[:-2] + "я"
                elif name.endswith(("ом", "ем")):
                    name = name[:-2]
                elif name.endswith(("ой", "ей")):
                    name = name[:-2] + "а"
            yield name


def merge(source, target):
    if not target:
        return source
    for key in ("wallet", "project", "routine", "schedule"):
        if key in source and key in target and source[key] != target[key]:
            return None
    result = source | target
    if "inventory" in source:
        items = list(dict.fromkeys(target.get("inventory", []) + source["inventory"]))
        if len(items) > npc_items.LIMIT:
            return None
        result["inventory"] = items
    for key, limit in (("emotions", npc_mood.MAX_LIVE), ("quotes", npc_dialogue.LIMIT)):
        if key in source and key in target:
            entries = sorted(source[key] + target[key], key=lambda r: r["until"])
            result[key] = list({r["text"].casefold(): r for r in entries}.values())[
                -limit:
            ]
    for key in ("role", "motive", "notes", "wants", "voice", "bond", "faction", "pose"):
        if source.get(key) and not target.get(key):
            result[key] = source[key]
    for key in ("details", "axes", "address"):
        if key in source:
            result[key] = source[key] | target.get(key, {})
    if abs(attitudes.points(source)) > abs(attitudes.points(target)):
        result["trust"] = source["trust"]
    if "memories" in source:
        past = [
            row for row in source["memories"] if row not in target.get("memories", [])
        ]
        result["memories"] = sorted(
            past + target.get("memories", []), key=lambda r: r["day"]
        )[-attitudes.LIMIT :]
    if "facts" in source:
        result["facts"] = list(
            dict.fromkeys(source["facts"] + target.get("facts", []))
        )[-20:]
    if "meeting" not in target or "meeting" not in source:
        result.pop("meeting", None)
    elif source["meeting"]["npc_knows"]:
        meetings.change(result, "npc")
    return result


_PROPOSE = re.compile(
    r"(?i:\b(?:буду звать тебя|назову тебя|называю тебя|зовись|i['’]ll call you|i will call you)\s+|"
    r"あなたを|君を|我叫你|我就叫你)"
    rf"[«“「\"]?({_NAME})(?=と呼|$|[^\w-])"
)
_REFUSE = re.compile(
    r"\b(?:не зови|не называй|отказ\w*|отверг\w*|не мо[её] имя|don['’]t|refus\w*|no|reject\w*)\b|"
    r"呼ばないで|嫌だ|断った|别叫|不要叫|拒绝"
)


def accepted(said, body):
    if not said or meetings._HYPOTHETICAL.search(said.casefold()):
        return None
    choices = set(_PROPOSE.findall(said))
    if len(choices) != 1 or _REFUSE.search(body.casefold()):
        return None
    name = choices.pop()
    if name.casefold() in {
        "моей",
        "моим",
        "своей",
        "его",
        "её",
        "тебя",
        "тебе",
        "меня",
        "себя",
    }:
        return None
    mention = re.compile(r"(?<![а-яёa-z])" + re.escape(name) + r"(?![а-яёa-z])", re.I)
    for line in re.split(r"[.。!！;；\n]", body):
        if mention.search(line) and not meetings._HYPOTHETICAL.search(line.casefold()):
            return name
    return None


def reveal(state, body, *, said=""):
    from .table import name

    people = state["npcs"]
    near = [who for who in people if scene_runtime.present(state, who)]
    if not near:
        return None
    offered = accepted(said, body)
    if offered:
        if len(near) != 1:
            return None
        old, real = near[0], offered
    else:
        roles = [who for who in near if regional_names.role_name(who)]
        if len(roles) != 1:
            return None
        old = roles[0]
        found = set(candidates(body, state, old))
        if len(found) != 1:
            return None
        real = found.pop()
    try:
        real = name(real, 60)
    except ValueError:
        return None
    key = knowledge.roster_key(real)
    reserved = [state["name"], *state.get("heroes", {}), *state.get("enemies", {})]
    if (
        key in knowledge.roster(reserved)
        or key in {"constructor", "prototype"}
        or regional_names.role_name(real)
    ):
        return None
    roster = knowledge.roster(people)
    new = roster.get(key, real)
    if (
        not new
        or new == old
        or (new in people and (offered or not scene_runtime.available(state, new)))
    ):
        return None
    person = merge(people[old], people.get(new))
    if person is None:
        return None
    del people[old]
    if offered:
        person["former_names"] = [*person.get("former_names", []), old][-4:]
    people[new] = person
    contact_links.move(state, old, new)
    meetings.change(person, "hero")
    return old, new
