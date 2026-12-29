"""Player decisions about family names and fictional identity documents."""

import re

from .knowledge import roster, roster_key

FAMILY = {"фамилия", "surname", "姓", "名字"}
DOCUMENTS = {"документы", "documents", "書類", "证件"}
KINDS = {"современность": "passport", "будущее": "chip", "старина": "charter"}
MENTION = re.compile(
    r"паспорт|документ|грамот|удостовер|идент-?чип|пропуск|passport|identity papers|identity chip|id card|旅券|身分証|パスポート|护照|证件",
    re.I,
)


def adapt(last, female):
    if "-" in last:
        return "-".join(adapt(part, female) for part in last.split("-"))
    if female is None:
        return last
    endings = (
        (("ский", "ская"), ("цкий", "цкая"), ("ой", "ая"), ("ый", "ая"))
        if female
        else (("ская", "ский"), ("цкая", "цкий"), ("ая", "ой"))
    )
    for suffix, replacement in endings:
        if last.lower().endswith(suffix):
            return last[: -len(suffix)] + replacement
    if female and last.lower().endswith(("ов", "ев", "ёв", "ин", "ын")):
        return last + "а"
    if not female and last.lower().endswith(("ова", "ева", "ёва", "ина", "ына")):
        return last[:-1]
    return last


def feminine(hero):
    gender = hero.get("identity") or hero.get("conditions", {}).get(
        "пол", hero.get("sex", "")
    )
    if gender in ("женщина", "ж", "female"):
        return True
    if gender in ("мужчина", "м", "male"):
        return False
    first, _, last = hero["name"].partition(" ")
    if adapt(last, False) != last:
        return True
    if adapt(last, True) != last:
        return False
    if re.fullmatch("[а-яё-]+", first, re.I):
        word = roster_key(first)
        if word in {
            "саша",
            "женя",
            "валя",
            "шура",
            "слава",
            "ким",
            "алекс",
            "крис",
            "сэм",
            "мики",
            "ники",
            "джей",
            "габриэль",
        }:
            return None
        if word in {
            "любовь",
            "нинель",
            "эсфирь",
            "юдифь",
            "рахиль",
            "руфь",
            "ассоль",
            "кармен",
            "элизабет",
            "николь",
            "изабель",
            "рейчел",
            "кейт",
            "кэт",
            "эмили",
            "мэри",
            "бетти",
            "зои",
            "руби",
            "эбигейл",
            "мишель",
        }:
            return True
        return word.endswith(("а", "я")) and word not in {
            "никита",
            "илья",
            "кузьма",
            "фома",
            "дима",
            "миша",
            "вова",
            "боря",
            "витя",
            "петя",
            "коля",
            "леша",
            "ваня",
            "гена",
            "юра",
            "вася",
            "паша",
            "сережа",
            "ильюша",
            "костя",
        }
    return None


def mates(hero):
    return [
        who for who, status in hero.get("relations", {}).items() if status == "брак"
    ]


def full(state, who):
    return state["npcs"][who].get("details", {}).get("полное_имя") or who


def name_parts(state, person):
    """Return the given name and surname, keeping the campaign's naming convention."""
    from .regional_names import family_first

    if " " not in person:
        return person, ""
    if family_first(state):
        last, _, first = person.partition(" ")
        return first, last
    first, _, last = person.partition(" ")
    return first, last


def compose(state, first, last):
    from .regional_names import family_first

    return (
        (last + " " + first) if family_first(state) else (first + " " + last)
    ).strip()


def kind(state):
    from .campaigns import Party

    era = Party(state).era()
    text = " ".join(state.get(key, "") for key in ("world", "premise", "era"))
    return KINDS.get(era) or ("passport" if MENTION.search(text) else "")


def card(state, hero, labels):
    data = hero.get("family_name", {})
    docs = hero.get("papers")
    rows, choices = [], {}
    if "previous" in data:
        rows.append(labels["previous"] + " · " + (data["previous"] or "—"))
    mismatch = False
    if docs:
        doc = docs["kind"]
        rows.append(
            f"{labels.get(doc, doc) if doc in KINDS.values() else doc} · {docs['name']}"
        )
        mismatch = docs["forged"] or roster_key(docs["name"]) != roster_key(
            hero["name"]
        )
        if mismatch:
            rows.append(labels["forged" if docs["forged"] else "mismatch"])
    if mismatch or (not docs and kind(state)):
        choices["docs"] = labels["update" if docs else "issue"]
    married = mates(hero)
    if len(married) == 1 and married[0] in state["npcs"] and not data.get("decided"):
        mate = full(state, married[0])
        mine, other = name_parts(state, hero["name"])[1], name_parts(state, mate)[1]
        if mine or other:
            rows.append(labels["ask"] + " · " + mate)
            if other:
                choices["take"] = labels["take"] + " · " + adapt(other, feminine(hero))
                if mine:
                    choices["double"] = (
                        labels["double"]
                        + " · "
                        + adapt(mine + "-" + other, feminine(hero))
                    )
            if mine:
                choices["spouse"] = labels["spouse"]
            choices["keep"] = labels["keep"]
    if not married and "previous" in data:
        choices["restore"] = labels["restore"]
    return {
        "title": labels["title"],
        "line": "\n".join(rows),
        "choices": choices,
        "mismatch": mismatch,
    }


def rename(state, hero, last):
    from .appearance import rename_to
    from .table import name

    updated = name(
        compose(state, name_parts(state, hero["name"])[0], adapt(last, feminine(hero))),
        40,
    )
    if updated != hero["name"]:
        ensure_free(state, updated, hero["name"])
        rename_to(state, hero, updated)


def ensure_free(state, new, old):
    from .table import actor_names, require

    names = [n for n in actor_names(state) if n != old]
    names.extend(
        candidate
        for who in state["npcs"]
        if who != old
        for candidate in (who, full(state, who))
    )
    require(all(roster_key(new) != roster_key(n) for n in names))


def contact(state, who, last):
    from .table import name

    first = name_parts(state, who)[0]
    updated = name(compose(state, first, last), 80)
    ensure_free(state, updated, who)
    state["npcs"][who].setdefault("details", {})["полное_имя"] = updated


def choose(state, hero, action, labels):
    from .table import require

    require(not state.get("initiative") and not state.get("awaiting_hero"))
    allowed = card(state, hero, labels)["choices"]
    require(isinstance(action, str) and action in allowed)
    if action == "docs":
        hero["papers"] = {
            "kind": kind(state) or "passport",
            "name": hero["name"],
            "forged": False,
        }
    elif action == "restore":
        rename(state, hero, hero["family_name"]["previous"])
        hero.pop("family_name")
    else:
        who = mates(hero)[0]
        data = hero.setdefault("family_name", {})
        mine = name_parts(state, hero["name"])[1]
        if action == "spouse":
            role = hero.get("kinship", {}).get(who, {}).get("role")
            female = {"wife": True, "husband": False}.get(
                role, feminine({"name": full(state, who)})
            )
            contact(state, who, adapt(mine, female))
        elif action in ("take", "double"):
            other = name_parts(state, full(state, who))[1]
            rename(state, hero, (mine + "-" if action == "double" else "") + other)
            data.setdefault("previous", mine)
        data["decided"] = True
    return {"hero": hero["name"], "result": allowed[action] + " · " + hero["name"]}


def record(state, key, value, selected):
    from .table import name, require

    actors = {h["name"]: h for h in (state, *state.get("heroes", {}).values())}
    verb, _, target = key.strip().partition(" ")
    aliases = roster([*actors, *state["npcs"]])
    for contact_name in state["npcs"]:
        key_name = roster_key(full(state, contact_name))
        aliases[key_name] = (
            contact_name
            if aliases.get(key_name, contact_name) == contact_name
            else None
        )
    who = aliases.get(roster_key(target or selected or state["name"]))
    require(who)
    hero = actors.get(who)
    if verb.casefold() in FAMILY:
        last = name(value.strip(" ."), 40)
        require(any(c.isalpha() for c in last))
        if hero:
            rename(state, hero, last)
        else:
            contact(state, who, last)
        return
    head, _, tail = value.partition("|")
    found = re.fullmatch(
        r"(?:(.+?)\s+)?(?:на(?: имя)?|for|on behalf of|名義|姓名)\s+(.+)",
        head.strip(),
        re.I,
    )
    doc = name(found[1], 40) if found and found[1] else kind(state) or "passport"
    printed = name(found[2] if found else head, 120)
    require(any(c.isalpha() for c in printed))
    forged = bool(
        re.fullmatch(
            r"поддел\w*|фальш\w*|чуж\w*|forged|fake|偽造|伪造", tail.strip(), re.I
        )
    )
    (hero or state["npcs"][who])["papers"] = {
        "kind": doc,
        "name": printed,
        "forged": forged,
    }
