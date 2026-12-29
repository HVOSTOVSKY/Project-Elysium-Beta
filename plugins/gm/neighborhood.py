"""Track audible disturbances and witness reactions for the current campaign day."""

import re

from . import circles, daily, housing, knowledge, rumors

RECORDS = {"neighbors", "neighbours", "соседи", "этаж", "隣人", "邻居"}
YES = {"yes", "есть", "да", "включить", "вкл", "true", "1", "いる", "有"}
NO = {"no", "нет", "отсутствуют", "отключить", "выкл", "false", "0", "いない", "没有"}
_KEY = "neighborhood"
_NEIGHBOR = re.compile(
    r"\b(?:neighbou?rs?|сосед(?:ка|и|ей|у|ом|кой)?|по соседству)\b|за стеной жив|隣人|お隣さん|邻居",
    re.I,
)
_NOT_HOME = re.compile(
    r"\b(?:дом (?:культуры|моды|торговли)|hospital|school|store|office|магазин|больница|школа|офис)\b|学校|医院|病院|商店",
    re.I,
)
_DEPENDENT = re.compile(
    r"\b(?:child|kid|baby|minor|dog|cat|pet|animal|ребенок|младенец|собака|кошка|кот|пес|питомец)\b|子供|子ども|幼児|孩子|儿童|小孩|犬|狗|猫"
)
_LOUD = re.compile(
    r"(?:shout|yell|scream)(?:s|ed|ing)?\b|(?:громко )?(?:кричишь|кричите|кричал[аи]?|крикнул[аи]?|закричал[аи]?)\b|"
    r"(?:大声で)?叫んだ|(?:大声)?(?:喊叫|叫喊|尖叫)"
)
_SLAM = re.compile(
    r"slam(?:med|s)? (?:the |a )?door\b|(?:хлопнул[аи]?|хлопа(?:ешь|ет|ете|ют)) дверью\b|ドアを叩きつけた|摔门"
)
_QUARREL = re.compile(
    r"(?:started a (?:quarrel|row|shouting match)|quarreled|quarrelled)\b|"
    r"(?:устроил[аи]? скандал|поссорил(?:ся|ась|ись)|ссоришься|ссоритесь|ругаешься|ругаетесь)\b|口論した|喧嘩した|吵了起来|吵架了"
)
_HELP = re.compile(
    r"helped (?:a |an |the )?(?:stranger|neighbor|passerby|guard|villager|merchant)\b|"
    r"(?:помог|помогла|помогли|помогаешь|помогаете) (?:прохожему|незнакомцу|соседу|торговцу|жителю)\b|"
    r"(?:通行人|隣人|村人)を助けた|帮助了(?:路人|邻居|村民)"
)


def _home(state):
    from . import wardrobe

    place = state["location"]
    for hero in (state, *state.get("heroes", {}).values()):
        if housing.contains(hero.get("home"), place):
            return knowledge.roster_key(hero["home"].get("place", "Дом"))
    if _NOT_HOME.search(place):
        return ""
    if wardrobe.HOME.match(place) or re.match(
        r"^(?:жиль[её]|пентхаус|особняк|усадьба|поместье|изба|хижина|апартаменты|вилла|коттедж|жилой дом|flat|cottage|villa|mansion|penthouse|アパート|マンション|公寓|住宅)(?:$|[ ·:/])",
        place,
        re.I,
    ):
        return knowledge.roster_key(place)
    return ""


def _present(party):
    enabled = party.world().get("neighbors_present")
    if enabled is not None:
        return enabled
    for npc in party.state["npcs"].values():
        if npc.get("dead"):
            continue
        card = npc.get("details", {})
        if any(
            _NEIGHBOR.search(str(value))
            for value in (
                npc.get("role"),
                npc.get("notes"),
                npc.get("place"),
                npc.get("location"),
                card.get("роль"),
                card.get("факты"),
                card.get("характер"),
            )
        ):
            return True
    return False


def _today(party):
    data = party.world().get(_KEY, {})
    return data if data.get("day") == party.day else {"day": party.day}


def _save(party, **change):
    party.world()[_KEY] = {**_today(party), **change}


def record(party, value):
    command = knowledge.roster_key(value)
    if command in YES | NO:
        party.world()["neighbors_present"] = command in YES
        _save(party, rooms={})
    elif command in {"quiet", "тихо", "тишина", "-", "—", "–", "静か", "安静"}:
        _save(party, rooms={})
    elif command in {"knock", "стук", "услышали", "ノック", "敲门"}:
        place = _home(party.state)
        if not place:
            raise ValueError("knocking requires a home")
        party.world()["neighbors_present"] = True
        _room(party, place, 3)
    else:
        raise ValueError("unknown neighbor command")


def _room(party, place, value):
    rooms = dict(_today(party).get("rooms", {}))
    rooms.pop(place, None)
    rooms[place] = value
    _save(party, rooms=dict(list(rooms.items())[-30:]))


def brief(party, labels=None):
    place = _home(party.state)
    if not place or not _present(party):
        return {}
    value = _today(party).get("rooms", {}).get(place, 0)
    result = {"neighborhood": {"noise": value % 3, "knock": value == 3}}
    if labels:
        line = labels["knock"] if value == 3 else labels["noise"].format(n=value)
        if value == 2:
            line += " · " + labels["alert"]
        result["neighborhood_line"] = line
    return result


def _adult(npc):
    age = npc.get("details", {}).get("возраст", npc.get("age"))
    if str(age).isdigit() and int(age) < 18:
        return False
    return rumors.speaker(npc) and not _DEPENDENT.search(
        knowledge.roster_key(npc.get("role", ""))
    )


def observe(party, actor, actions, theft, public, near, labels):
    s = party.state
    report = daily.enabled(s, "reputation")
    quarrel = any(_QUARREL.match(x) for x in actions)
    slam = any(_SLAM.match(x) for x in actions)
    amount = 2 if quarrel or slam else int(any(_LOUD.match(x) for x in actions))
    home = _home(s)
    if home:
        if not amount or not _present(party):
            return []
        current = _today(party).get("rooms", {}).get(home, 0)
        if current == 3:
            return []
        value = min(3, current + amount)
        _room(party, home, value)
        if value == 3:
            if report:
                rumors.record(
                    party,
                    actor,
                    labels["rumor"].format(hero=actor),
                    kind="noise",
                    public=True,
                )
            return [labels["knock"]]
        return [labels["alert"]] if value == 2 else []
    if public and report:
        _standing(party, theft, any(_HELP.match(x) for x in actions))
    if quarrel and (public or sum(_adult(s["npcs"][n]) for n in near) >= 2):
        place = knowledge.roster_key(s["location"])
        seen = _today(party).get("witnesses", [])
        if place not in seen:
            _save(party, witnesses=[*seen, place][-30:])
            return [labels["witness"]]
    return []


def _standing(party, theft, helped):
    delta = 6 * helped - 12 * theft
    if not delta:
        return
    scores = party.world().setdefault(circles.SCORES, {})
    name = circles.place_key(scores, party.state["location"])
    if name in circles.CODES or (name not in scores and len(scores) >= 500):
        return
    scores[name] = max(-100, min(100, scores.get(name, 0) + delta))


def restore_witnesses(party, places):
    _save(party, witnesses=[knowledge.roster_key(p) for p in places])


def restore_noise(party, place, noise, knock):
    home = _home(party.state)
    if (
        home
        and knowledge.roster_key(place)
        in {home, knowledge.roster_key(party.state["location"])}
        and _present(party)
    ):
        _room(party, home, 3 if knock else noise)
