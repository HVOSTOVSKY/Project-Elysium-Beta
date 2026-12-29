"""Apply movements, the first legal offence and the first witnessed incident in story order."""

import re

from . import (
    daily,
    housing,
    knowledge,
    law,
    neighborhood,
    presence,
    progression,
    rumors,
    visits,
)

_PUBLIC = frozenset({
    "таверна", "рынок", "улица", "порт", "кафе", "храм",
    "tavern", "market", "street", "port", "café", "cafe", "temple",
    "酒場", "市場", "通り", "港", "カフェ", "寺院", "酒馆", "市场", "街道", "港口", "咖啡馆", "寺庙",
})
_UNCERTAIN = re.compile(
    r"[?？]|\b(?:не|если|бы|вчера|завтра|почти|якобы|во сне|представ\w*|приснил\w*|"
    r"if|unless|not|almost|never|allegedly|perhaps|yesterday|tomorrow|in a dream|would|might)\b|"
    r"なら|もし|夢の中|[ただ]ら|ない|なかった|と言|かもしれ|でしょう|らしい|そうだ|か$|"
    r"如果|假如|没有|不曾|也许|据说|听说|梦中|梦里|的话|吗$|了吗$")
_OPTIONS = re.compile(r"(?im)(?:^|(?<=[.!?。！？;；…»”」』\"])|(?<=‹quoted›))\s*[*#_> ]*(?:choices|options|варианты(?: действий)?|選択肢|选项|選項)\s*[*_ ]*[:：]")
_EVENTS = (
    ("blood", "кровь", re.compile(
        r"killed (?!time\b|the lights\b)|убил[аи]? (?!врем|горем)|"
        r"[^、，。！？]{1,24}を殺した|杀死了")),
    ("fight", "драка", re.compile(
        r"(?:got into|started|joined) a (?:fight|brawl)\b|punched (?:him|her|the guard)\b|"
        r"подрал(?:ся|ась|ись)|ввязыва\w* в драку|ударил[аи]? (?:его|ее|в лицо|по лицу|в челюсть)\b|"
        r"(?:警備員と)?(?:殴り合いを始めた|喧嘩した)|(?:和警卫)?(?:打了一架|打了起来)")),
    ("spell", "колдовство", re.compile(
        r"cast(?:s)? a spell\b|(?:произнес[алои]*|произносишь|сотворил[аи]?) заклинание\b|"
        r"колдовал[аи]?\b|呪文を唱えた|魔法を使った|施展了魔法|念了咒语")),
    ("deal", "сделка", re.compile(
        r"made a secret deal with |заключил[аи]? тайную сделку с |"
        r"[^、，。！？]{1,32}と密約を結んだ|和[^、，。！？]{1,32}达成了秘密协议")),
    ("theft", "кража", re.compile(
        r"stole (?!nothing\b|(?:a |the )?(?:glance|look|show|spotlight|heart|moment|kiss)\b)|"
        r"(?:украл[аи]?|стащил[аи]?|своровал[аи]?) (?!сердце\b|время\b)|"
        r"[^、，。！？]{1,24}を盗んだ|偷走了|偷了")),
    ("drunk", "пьянка", re.compile(
        r"got (?:very |extremely )?drunk\b|(?:напил(?:ся|ась|ись)|перебрал[аи]?) (?:вин|пив|водк|ром|виски|саке)|"
        r"酔いつぶれた|酩酊した|喝醉了")),
)


_GUARD = re.compile(
    r"\b(?:guard|guards|patrol|police|sheriff|constable|страж(?:а|и|ей|у|ник\w*)|охранник\w*|полиц\w*|патрул\w*)\b|"
    r"警備員|衛兵|警官|警察|警卫|守卫|巡警")
_OFFENCES = {key: pattern for key, _, pattern in _EVENTS if key in ("theft", "fight")}
_QUOTED = re.compile(r'‘[^’]*’|‹[^›]*›|“[^”]*[”]|«[^»]*»|「[^」]*」|『[^』]*』|"[^"]*"')


def sentences(prose):
    body = _OPTIONS.split(_QUOTED.sub("‹quoted›", prose), 1)[0]
    for raw in re.findall(r"(?:[^.!?。！？\n;；…]|(?<=[0-9])\.(?=[0-9]))+[?？]?", body):
        yield " ".join(raw.split())


def _lines(prose):
    for raw in sentences(prose):
        yield knowledge.roster_key(raw)


def _partner(sentence, near):
    for other in sorted(near, key=len, reverse=True):
        name = re.escape(knowledge.roster_key(other))
        if re.match(rf"(?:(?:made a secret deal with|заключил[аи]? тайную сделку с) {name}(?!\w)|"
                    rf"{name}と密約を結んだ|和{name}达成了秘密协议)", sentence):
            return other
    return ""


def _audience(party):
    s = party.state
    here = s["location"]
    place = s.get("map", {}).get(here, {})
    public = knowledge.roster_key(place.get("kind") or here) in _PUBLIC
    near = {n.name for n in party.near_npcs() if not s["npcs"][n.name].get("dead")}
    speakers = {n for n in near if rumors.speaker(s["npcs"][n])}
    return public, near if public or len(speakers) >= 2 else set()


def direct(party, verb, labels):
    public, near = _audience(party)
    if public or near:
        key, kind = ("theft", "кража") if verb == "steal" else ("fight", "драка")
        actor = party.state["name"]
        rumors.record(party, actor, labels[key].format(hero=actor), kind=kind, public=public)


_HOME_SEARCH = re.compile(
    r"^(?:(?:the )?(?:guards?|police|patrol) (?:searched|are searching) (?:your|the) (?:home|house|apartment)|"
    r"(?:стража|стражники|полиция|охранники|патруль) (?:обыскал[аи]?|обыскива(?:ет|ют)) "
    r"(?:(?:ваш|твой|вашу|твою) )?(?:дом|квартиру|жилье)|"
    r"(?:衛兵|警察|警官)が(?:あなたの)?(?:家|自宅)を捜索した|"
    r"(?:警卫|警察|守卫)搜查了(?:你的)?(?:房子|家|住所))$"
)


def notice(party, last, labels, visit_labels, residence, neighbors):
    s = party.state
    actor = last.get("actor", s["name"])
    subjects = [knowledge.roster_key(actor), "you", "ты", "вы", "あなた", "你"]
    head = re.compile(r"^(?:" + "|".join(map(re.escape, subjects)) + r")(?:\s+|[はが]|(?=[\u3400-\u9fff]))")
    known = actor == s["name"] or actor in s.get("heroes", {})
    observe = known and daily.enabled(s, "reputation")
    charge = known and daily.enabled(s, "law")
    roster = presence.roster(s)
    discovery = ""
    actions = []
    for line in _lines(last["text"]):
        if known and _HOME_SEARCH.fullmatch(line) and housing.can_search(party, actor):
            discovery = housing.search(party, actor, residence)
        visits.observe(party, line, roster, visit_labels)
        match = head.match(line)
        if not match or _UNCERTAIN.search(line):
            continue
        sentence = line[match.end():]
        if known:
            actions.append(sentence)
        if charge:
            guard = bool(_GUARD.search(sentence))
            if _OFFENCES["theft"].match(sentence):
                law.witness(party, "steal", actor=actor, guard=guard)
                charge = False
            elif _OFFENCES["fight"].match(sentence) and (guard or _audience(party)[0]):
                law.witness(party, "fight", actor=actor, guard=guard)
                charge = False
        if observe and _report(party, actor, sentence, labels):
            observe = False
    receipts = [discovery] if discovery else []
    if actions:
        theft = any(_OFFENCES["theft"].match(x) for x in actions)
        receipts.extend(neighborhood.observe(party, actor, actions, theft, *_audience(party), neighbors))
    return receipts


def _report(party, actor, sentence, labels):
    s = party.state
    public, near = _audience(party)
    if not public and not near:
        return False
    for key, kind, pattern in _EVENTS:
        if not pattern.match(sentence):
            continue
        if key == "spell" and not (daily.enabled(s, "magic") and progression.magic_world(
            s.get("era", ""), s["world"] + " " + s.get("premise", "")
        )):
            continue
        partner = _partner(sentence, near) if key == "deal" else ""
        if key == "deal" and not partner:
            continue
        claim = labels[key].format(hero=actor, other=partner)
        if len(claim) <= 160:
            rumors.record(party, actor, claim, kind=kind, public=public, partner=partner)
            return True
    return False
