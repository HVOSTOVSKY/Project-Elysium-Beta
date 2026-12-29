"""Resolve a player's direct care request or a completed action in the current scene."""

import re

from . import pets, scene_reports
from .knowledge import roster_key


def forms(word):
    word = roster_key(word)
    yield word
    if re.fullmatch("[а-я]{2,}", word):
        if word.endswith("а"):
            yield word[:-1] + "у"
            yield word[:-1] + "ой"
        elif word.endswith("я"):
            yield word[:-1] + "ю"
            yield word[:-1] + "ей"
        else:
            yield word + "а"
            yield word + "ом"


def match(state, owner, sentence, *, direct):
    pet = owner["pet"]
    targets = set(forms(pet["name"]))
    if pets.at_home(state, owner):
        targets.update(("pet", "питомца", "питомцем", "ペット", "宠物"))
        kind = pets.KINDS[pet["kind"]]
        for alias, code in pets.KINDS.items():
            if code == kind:
                targets.update(forms(alias))
        if kind == "dog":
            targets.update(("пса", "псом"))
    line = roster_key(sentence)
    if len(line) > 180 or scene_reports._UNCERTAIN.search(line):
        return ""
    name = re.escape(roster_key(owner["name"]))
    who = r"(?:(?:i|я) )?" if direct else rf"(?:you|ты|вы|{name}) "
    ja = r"(?:私は)?" if direct else rf"(?:あなた|{name})[はが]"
    zh = r"我?" if direct else rf"(?:你|{name})"
    if direct:
        feed = r"feed|fed|кормлю|покормил[аи]?|накормил[аи]?|насыпаю корм"
        play = r"play with|pet|stroke|walk|глажу|чешу|играю с|выгуливаю|гуляю с|обнимаю"
    else:
        feed = r"feed|fed|кормишь|кормите|покормил[аи]?|накормил[аи]?|насыпаешь корм"
        play = r"play(?:ed)? with|pet(?:ted)?|stroke[ds]?|walk(?:ed)?|гладишь|погладил[аи]?|чешешь|играешь с|поиграл[аи]? с|выгуливаешь|гуляешь с|обнимаешь|берешь на руки"
    for action, verbs in (("feed", feed), ("play", play)):
        if found := re.fullmatch(
            who + rf"(?:{verbs}) (?:(?:my|your|the|свою|своего) )?(.+)", line
        ):
            if found[1] in targets:
                return action
    for action, pattern in (
        (
            "feed",
            ja
            + r"(.+)に(?:餌|エサ|ご飯|ごはん)を"
            + (r"(?:やる|あげる|あげた)" if direct else r"(?:やった|あげた)"),
        ),
        ("play", ja + r"(.+)と" + (r"(?:遊ぶ|遊んだ)" if direct else "遊んだ")),
        (
            "play",
            ja
            + r"(.+)を"
            + (r"(?:撫でる|なでる|撫でた)" if direct else r"(?:撫でた|なでた)"),
        ),
        ("feed", zh + (r"喂了?(.+)" if direct else r"喂了(.+)")),
        (
            "play",
            zh
            + r"(?:和|陪)(.+)玩"
            + (r"(?:了|了一会儿)?" if direct else r"了(?:一会儿)?"),
        ),
        ("play", zh + (r"摸(?:了摸)?(.+)" if direct else r"摸了摸(.+)")),
    ):
        if (found := re.fullmatch(pattern, line)) and found[1] in targets:
            return action
    return ""


def spoken(state, message):
    if not state.get("pet"):
        return ""
    if message in {"pet feed", "pet play"}:
        return message
    if action := match(state, state, message.strip().rstrip(".!。！"), direct=True):
        return "pet " + action
    return ""


def observe(party, last, labels):
    state = party.state
    actor = last.get("actor", state["name"])
    owner = state if state["name"] == actor else state.get("heroes", {}).get(actor, {})
    if not owner.get("pet") or owner.get("dead") or owner["hp"] <= 0:
        return []
    done = set()
    notes = []
    for sentence in scene_reports.sentences(last["text"]):
        action = match(state, owner, sentence, direct=False)
        if action and action not in done:
            done.add(action)
            notes.append(pets.care(owner, action, party.total(), labels))
    return notes
