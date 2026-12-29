"""Track the names known to each side of an encounter, including hearsay."""

import re

from . import knowledge, scene_runtime

DIRECTIONS = ("to_contact", "to_hero")
ADDRESS = {"обращение", "address", "呼び方", "称呼"}
HEADS = {"знакомство", "introduction", "面識", "认识"}
GROUPS = {"знакомства рядом", "nearby introductions", "周囲の面識", "在场关系"}
ACTIONS = {
    "reset": {
        "-",
        "—",
        "нет",
        "незнакомы",
        "чужие",
        "strangers",
        "reset",
        "初対面",
        "陌生人",
    },
    "heard": {
        "слышал",
        "слышала",
        "слышал имя",
        "слышала имя",
        "heard",
        "heard the name",
        "名前を聞いた",
        "听说过",
    },
    "hero": {
        "назвался",
        "назвалась",
        "представился",
        "представилась",
        "знает его",
        "introduced",
        "knows them",
        "名乗った",
        "已介绍",
    },
    "npc": {
        "знает её",
        "знает ее",
        "знает его имя",
        "знает меня",
        "knows me",
        "こちらの名前を知っている",
        "知道我的名字",
    },
    "both": {"оба", "обе", "знакомы", "both", "お互い", "双方"},
}
BY_TEXT = {word: action for action, words in ACTIONS.items() for word in words}
_HYPOTHETICAL = re.compile(
    r"[?？]|\b(?:if|not|never|would|might|perhaps|imagine|pretend|tomorrow|dream|"
    r"если|не|бы|во сне|кажется|наверное|якобы|представь|завтра)\b|"
    r"もし|夢の中|だったら|かもしれ|なかった|ではない|なら|如果|也许|没有|听说|梦里|不是|假如"
)
_PREFACE = (
    r"(?:\b(?:меня зовут|зовут меня|мо[её] имя|зови меня|называй меня|"
    r"его зовут|е[её] зовут|представил(?:ся|ась)|назвал(?:ся|ась)|"
    r"my name is|call me|i am|i['’]m|introduced (?:himself|herself|themselves) as)\s+|"
    r"\bя\s*[—–-]\s*|(?:私の名前は|私は|我叫|我的名字是)\s*)[«“「\"]?"
)
_SELF = re.compile(
    r"\b(?:ты представил(?:ся|ась)|ты представляешься|ты называешь (?:(?:ему|ей|им) )?(?:сво[её] )?имя|"
    r"you (?:introduce|introduced) yourself|you (?:give|gave) your name)\b|"
    r"あなたは(?:自己紹介した|名乗った)|你介绍了自己|你说出了自己的名字"
)


_FAMILIAR = re.compile(
    r"\b(?:солнышк\w*|зай(?:к|ч)\w*|зая|котик\w*|кот[её]нок|малыш(?:ка|у|е|ой|и)?|"
    r"лапочк\w*|пупсик\w*|хорош(?:ий|ая) мо[йя]|мо[йя] (?:хорош(?:ий|ая)|"
    r"мил(?:ый|ая)|дорог(?:ой|ая)|любим(?:ый|ая))|sweetheart|darling|honey)\b|"
    r"ダーリン|ハニー|亲爱的|小宝贝", re.I
)


def address_hint(state, labels):
    """Suggest a manual journal entry only for one unambiguous, known speaker."""
    from .scene_reports import _OPTIONS

    text = _OPTIONS.split(state.get("narration") or "", 1)[0]
    history = state.get("history") or []
    said = history[-1].get("action", "") if history else ""
    if not _FAMILIAR.search(text + " " + said):
        return ""
    named = [
        who for who in state["simulation"]["nearby"]
        if re.search(r"(?<![a-zа-яё])" + re.escape(who) + r"(?![a-zа-яё])", text, re.I)
    ]
    if len(named) != 1:
        return ""
    who = named[0]
    npc = state["npcs"][who]
    if npc.get("address") or not npc.get("meeting", {}).get("hero_knows", True):
        return ""
    return labels["hint"].format(name=who)


def handles(key):
    return key in GROUPS or key.partition(" ")[0] in HEADS | ADDRESS


def save(npc, hero, contact, heard=False, nickname=""):
    if hero and contact and not nickname:
        npc.pop("meeting", None)
        return
    row = {"hero_knows": hero, "npc_knows": contact}
    if heard and not hero:
        row["heard"] = True
    if nickname:
        row["nickname"] = nickname
    npc["meeting"] = row


def change(npc, action):
    old = npc.get("meeting", {})
    if action == "heard":
        save(npc, False, False, True)
    elif action == "reset":
        save(npc, False, False)
    else:
        save(
            npc,
            old.get("hero_knows", True) or action in ("both", "hero"),
            old.get("npc_knows", True) or action in ("both", "npc"),
            old.get("heard", False),
            old.get("nickname", ""),
        )
    return old != npc.get("meeting", {})


def form(raw):
    from .campaigns import checked, public

    value = public(checked(raw, 60))
    if "|" in value:
        raise ValueError("expected one form of address")
    return value


def address(npc, value):
    fields = value.split("|")
    if len(fields) > 2:
        raise ValueError("too many forms of address")
    pair = dict(npc.get("address", {}))
    for field, part in zip(DIRECTIONS, fields, strict=False):
        word = part.strip().strip("«»“”「」\"'.,!?—- ")
        if word:
            pair[field] = form(word)
    if pair == npc.get("address", {}):
        raise ValueError("unchanged forms of address")
    npc["address"] = pair


def record(s, key, value):
    action = BY_TEXT.get(value.strip(" .。").casefold())
    people = s["npcs"]
    if key in GROUPS:
        if action not in ("both", "reset"):
            raise ValueError("expected both or strangers")
        names = [who for who in people if scene_runtime.present(s, who)]
    else:
        who = knowledge.roster(people).get(knowledge.roster_key(key.partition(" ")[2]))
        if key.partition(" ")[0] in ADDRESS and who and not people[who].get("dead"):
            address(people[who], value)
            return
        if not who or people[who].get("dead") or not action:
            raise ValueError("unknown introduction")
        names = [who]
    changed = False
    for who in names:
        if change(people[who], action):
            changed = True
    if not changed:
        raise ValueError("no change to introductions")


def initialize(s, who, npc):
    from . import regional_names

    if regional_names.role_name(who):
        return
    first = who.split()[0]
    premise = " ".join((s.get("premise", ""), s.get("objective", "")))
    if not re.search(r"(?<!\w)" + re.escape(first) + r"(?!\w)", premise, re.I):
        save(npc, False, False)


def alias(npc):
    role = re.split(r"[,;(，；（]", npc.get("role", ""))[0].strip()
    if role and len(role.split()) <= 4:
        return role[:80]
    look = npc.get("details", {}).get("облик", "")
    return " ".join(re.split(r"[.;,。，；]", look)[0].split()[:6])[:80]


def snapshot(s):
    result = {}
    for who, npc in s["npcs"].items():
        row = npc.get("meeting")
        if not row or not scene_runtime.present(s, who):
            continue
        label = who if row["hero_knows"] or row.get("heard") else alias(npc)
        result[who] = dict(row, call_as=label)
    return result


def describe(npc, labels):
    row = npc.get("meeting")
    if not row:
        return []
    lines = []
    if not row["hero_knows"]:
        lines.append(labels["heard" if row.get("heard") else "unknown"])
    if not row["npc_knows"]:
        lines.append(labels["hidden"])
    if nickname := row.get("nickname"):
        lines.append(labels["nickname"].format(name=nickname))
    return lines


def narrator(npc):
    if not npc.get("meeting", {}).get("hero_knows", True):
        details = npc.get("details", {})
        visible = {k: npc[k] for k in ("location", "pose", "dead") if k in npc}
        visible["details"] = {
            k: details[k] for k in ("облик", "телосложение") if k in details
        }
        return visible
    from .attitudes import points

    visible = {"attitude_points": points(npc)} | {
        k: v
        for k, v in npc.items()
        if k not in {"emotions", "quotes", "initiative_left", "activity_at", "meeting"}
    }
    if "address" in visible and not npc.get("meeting", {}).get("npc_knows", True):
        incoming = visible.pop("address").get("to_contact")
        if incoming:
            visible["address"] = {"to_contact": incoming}
    return visible


def observes_name(text, name):
    return re.search(
        _PREFACE + re.escape(name) + r"(?=です|と申します|[。！、，]|$|[^\w-])",
        text,
        re.I,
    )


def observe(s, prose, *, speaker=""):
    from .scene_reports import _OPTIONS

    pending = [
        name
        for name, npc in s["npcs"].items()
        if npc.get("meeting") and scene_runtime.present(s, name)
    ]
    if not pending:
        return
    roster = knowledge.roster(s["npcs"])
    body = _OPTIONS.split(prose, 1)[0]
    for line in re.split(r"[.。!！;；\n]", body):
        text = line.strip().casefold()
        if not text or _HYPOTHETICAL.search(text):
            continue
        reveals = (
            observes_name(text, speaker.split()[0]) if speaker else _SELF.search(text)
        )
        for who in pending:
            npc = s["npcs"][who]
            if reveals:
                change(npc, "npc")
            first = who.split()[0]
            named = observes_name(text, who)
            if first != who and roster.get(knowledge.roster_key(first)) == who:
                named = named or observes_name(text, first)
            if named:
                change(npc, "hero")
