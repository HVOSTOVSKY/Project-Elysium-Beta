"""Turn-based encounters share hit rolls and initiative with the character sheet."""

from . import initiative, progression, table


def options(s):
    order = s["initiative"]
    if not any(n in s.get("enemies", {}) for n in order):
        return ["retreat"]
    if order[0] in s.get("enemies", {}):
        return ["counter"]
    return ["attack", "retreat", *progression.actions(s, fighting=True)]


def open_encounter(s, arg):
    fields = [v.strip() for v in arg.split("|")]
    table.require(len(fields) == 4)
    name, hp, defence, damage = fields
    table.register_enemy(s, name, int(hp), int(defence), damage, resume=True)
    order = [s["name"]]
    if s.get("party_mode") == "компания":
        order.extend(s.get("heroes", {}))
    initiative.start(s, [*order, name])
    return name


def run(s, verb, arg):
    table.require(verb in options(s))
    if verb == "retreat":
        table.require(not arg)
        initiative.finish(s)
        return ""
    first = s["initiative"][0]
    if verb == "counter":
        table.require(not arg)
        arg = next((n for n in s["initiative"] if n not in s["enemies"]), None)
        table.require(arg)
    else:
        table.require(arg in s["enemies"])
    hit = table.resolve_attack(s, first, arg)
    s["rolls"] = [hit["hit"]]
    return f"{first} → {arg} · −{hit['damage']} HP · {hit['hp']} HP"


def affordable(actor):
    return [
        title for title, info in actor.get("spells", {}).items()
        if info["cost"] <= actor.get("mana", 0) and "|" not in title
    ]


def _forms(target):
    word = target.casefold()
    yield word
    if word.endswith("а"):
        yield word[:-1] + "у"
    elif word.endswith("я"):
        yield word[:-1] + "ю"
    elif word.endswith(("ь", "й")):
        yield word[:-1] + "я"
    elif word[-1] in "бвгджзклмнпрстфхцчшщ":
        yield word + "а"


def _mentions(message, choices):
    import re

    cjk = r"[ぁ-ヿ一-鿿]"
    found = set()
    for choice in choices:
        for word in _forms(choice):
            if re.search(cjk, word):
                if word in message:
                    found.add(choice)
            elif re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", message):
                found.add(choice)
    return found


def spoken(ctx, state, message):
    """Resolve a spoken move against the actor and resources on this turn."""
    import re

    from .campaigns import options as legal
    from .director import response

    moves = legal(state)
    phrase = message.casefold().rstrip(".!。！").strip()
    for action, phrases in {
        "counter": ("ход противника", "ход врага", "enemy turn", "敌方回合", "敵のターン"),
        "retreat": ("отступаю", "отступить", "бегу из боя", "i retreat", "撤退", "撤退する"),
        "death_save": ("спасбросок", "death save", "死亡豁免", "死亡セーヴ"),
    }.items():
        if phrase in (*phrases, action):
            return action if action in moves else None
    if "attack" not in moves or re.search(
        r"\b(?:не|нет|not|never|don't|don’t|won't)\b|[?？]|不要|しない", phrase
    ):
        return None
    targets = [n for n in state["initiative"] if n in state["enemies"]]
    match = re.fullmatch(
        r"(?:(?:атакую|бью|ударяю|нападаю на|(?:i )?(?:attack|hit|strike))\s+|攻击)(.+)|(.+)を攻撃(?:する)?",
        phrase,
    )
    if match:
        wanted = match[1] or match[2]
        matches = [n for n in targets if wanted in _forms(n)]
        return "attack " + matches[0] if len(matches) == 1 else None
    if state.get("play_mode") != "narrated":
        return None
    named = _mentions(phrase, targets)
    if len(named) != 1:
        return None
    target = next(iter(named))
    spells = affordable(state) if "cast" in moves and "|" not in target else []
    plan = response(
        ctx,
        "Classify a single explicit combat action. For attack give the exact target. "
        "For cast give the exact known spell and target as spell|target. "
        "If uncertain or negated return verb none and argument -. Never decide the result.",
        {"actor": state["name"], "player": message, "targets": targets, "spells": spells},
        {"verb": 12, "argument": 161},
    )
    if not plan:
        raise ConnectionError
    if plan["verb"] == "attack" and plan["argument"] == target and not _mentions(phrase, spells):
        return "attack " + target
    if plan["verb"] == "cast":
        mentioned = _mentions(phrase, spells)
        if len(mentioned) == 1 and plan["argument"] == next(iter(mentioned)) + "|" + target:
            return "cast " + plan["argument"]
    return None
