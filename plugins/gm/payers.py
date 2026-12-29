"""Bind an explicit purchase for the acting hero to one nearby payer or the shared fund."""

import re

from . import economy, knowledge

_FAMILY = {
    "family",
    "family fund",
    "the family fund",
    "the family",
    "семья",
    "семейная касса",
    "касса семьи",
    "касса дома",
    "общак",
    "家族の共通資金",
    "家族",
    "家庭共同资金",
    "家庭基金",
    "家人",
}
_GIFTS = [
    (r"(.{1,80}?) (?:bought|purchased) (?:you|for you) (.+)", "You bought {}"),
    (r"(.{1,80}?) купил[аи]? (?:тебе|вам|для тебя|для вас) (.+)", "Ты купила {}"),
    (r"(.{1,80}?)[はが]あなたに(.+を(?:.+で)?買った)", "あなたは{}"),
    (r"あなた[はが](家族の共通資金)で(.+を(?:.+で)?買った)", "あなたは{}"),
    (r"你用(家庭共同资金|家庭基金)(.+)", "你{}"),
]
_PAYMENT = (
    r"(?:оплатил[аи]?|платит|заплатил[аи]?) (.{1,80})",
    r"(.{1,80}?) (?:платит|оплатил[аи]?|заплатил[аи]?)(?: за (?:тебя|вас))?",
    r"(?:оплачено из|из) (семейной кассы|кассы семьи|кассы дома)",
    r"(?:paid by|paid for by) (.{1,80})",
    r"(.{1,80}?) paid(?: for (?:it|you))?",
    r"(.{1,80}?)[はが](?:支払った|払った)",
    r"(.{1,80}?)(?:付款了|付了钱|付了款|支付了)",
)
_RICH = re.compile(
    r"власт|директор|миллионер|богат|хозяйк|владел|корпорац|бизнес|магнат|"
    r"\b(?:owner|director|wealthy|rich|tycoon|millionaire|billionaire|ceo)\b|"
    r"社長|富豪|経営者|大金持ち|富有|董事长|总裁|企业家",
    re.I,
)


def _payment(line):
    for pattern in _PAYMENT:
        if match := re.fullmatch(pattern, line, re.I):
            return match[1]
    return None


def identify(line):
    """Keep payment context local to one completed purchase."""
    for pattern, replacement in _GIFTS:
        if match := re.fullmatch(pattern, line, re.I):
            return replacement.format(match[2]), match[1]
    if match := re.fullmatch(r"(.{1,80}?)(花了[0-9 ]{1,14}[^给]*)?给你(买了.+)", line):
        return "你" + (match[2] or "") + match[3], match[1]
    if not re.match(
        r"(?:(?:ты|вы) купил[аи]? |you (?:bought|purchased) |あなた[はが].+買った|你.*买)",
        line,
        re.I,
    ):
        return line, None
    parts = re.split(r"\s*(?:,|，|、| — )\s*", line, maxsplit=1)
    if len(parts) == 2 and (who := _payment(parts[1])):
        return parts[0], who
    return line, None


def after(following, item):
    if len(following) > 280:
        return None
    who = _payment(following)
    if who:
        return who
    match = re.fullmatch(
        r"(.{1,80}?) (?:paid for|оплатил[аи]?|заплатил[аи]? за) (.+)", following, re.I
    )
    if match:

        def key(value):
            return re.sub(r"^(?:an?|the) ", "", knowledge.roster_key(value))

        if key(match[2]) == key(item):
            return match[1]
    return None


def resolve(state, raw, people):
    """Return an empty name for a household purchase. Reject ambiguous contacts."""
    if raw is None:
        return None
    key = knowledge.roster_key(raw)
    if key in _FAMILY or key in {"семейной кассы", "кассы семьи", "кассы дома"}:
        return ""
    names = [p["name"] for p in people]
    found = knowledge.roster(names).get(key)
    heroes = [state["name"], *state.get("heroes", {})]
    if not found or key in knowledge.roster(heroes):
        raise ValueError("unknown payer")
    return found


def funds(state, payer):
    if not payer:
        return state.get("family_cash", 0)
    npc = state["npcs"][payer]
    if "wallet" in npc:
        return npc["wallet"]
    starter = {"coins": 0}
    economy.fund(state, starter)
    base = max(8000, starter["coins"] * 4)
    details = npc.get("details", {})
    background = " ".join(
        [
            npc.get("role", ""),
            *(details.get(k, "") for k in ("характер", "статус", "профессия", "облик")),
        ]
    )
    return base * (4 if _RICH.search(background) else 1)


def charge(party, actor, payer, cost, item):
    from . import bank, barter

    s = party.state
    if barter.active(s) or cost <= 0 or funds(s, payer) < cost:
        raise ValueError("insufficient funds")
    if not payer:
        bank.family_entry(party, actor["name"], -cost, item)
        return
    npc = s["npcs"][payer]
    npc["wallet"] = funds(s, payer) - cost
    npc["spent"] = npc.get("spent", 0) + cost


WALLET = {"кошелек", "кошелёк", "wallet", "所持金", "钱包"}
RECORDS = WALLET | {"покупка", "purchase", "購入", "购买"}


def record(party, heading, value, goods, labels):
    """Apply one reviewed wallet adjustment or receipt inside the editor transaction."""
    from . import barter, npc_items, scene_inventory
    from .table import name, person, require

    state = party.state
    require(not barter.active(state))
    kind, _, subject = heading.partition(" ")
    who = name(subject)
    fields = [piece.strip() for piece in value.split("|")]
    if kind.casefold() in WALLET:
        require(who in state["npcs"] and len(fields) <= 2)
        npc = state["npcs"][who]
        if value == "-":
            npc.pop("wallet", None)
            return heading
        require(re.fullmatch(r"[+-]?[0-9]{1,15}", fields[0]))
        amount = int(fields[0])
        balance = npc.get("wallet", 0) + amount
        require(0 <= balance < 10**15)
        if len(fields) == 2:
            require(
                amount < 0
                and fields[1].casefold()
                in {"на тебя", "for you", "あなたのため", "为你"}
            )
            npc["spent"] = npc.get("spent", 0) - amount
        npc["wallet"] = balance
        return f"{heading} · {balance}"

    actor = person(state, who)
    require(2 <= len(fields) <= 4)
    item = name(fields[0])
    amount = re.fullmatch(scene_inventory._AMOUNT, fields[1], re.I)
    require(amount)
    shop = raw_payer = None
    paid = False
    for field in fields[2:]:
        if field.casefold() in {"оплачено", "prepaid", "支払済み", "已付款"}:
            require(not paid and not raw_payer)
            paid = True
        elif match := re.fullmatch(r"(?:payer|платит|支払者|付款人) (.+)", field, re.I):
            require(not paid and not raw_payer)
            raw_payer = name(match[1])
        else:
            require(shop is None and field in state.get("stores", {}))
            shop = field
    payer = resolve(state, raw_payer, npc_items.contacts(state))
    receipt = scene_inventory.trade(
        party,
        actor,
        item,
        amount,
        goods,
        labels,
        set(),
        payer=payer,
        shop_name=shop,
        prepaid=paid,
    )
    require(receipt)
    return receipt
