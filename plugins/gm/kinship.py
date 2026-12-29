"""Hero-specific family relations, shared family events and individual support."""

from . import bank, barter, economy
from .knowledge import roster_key

ROLES = {
    "mother": ("Mother", "Мать", "母", "母亲"),
    "father": ("Father", "Отец", "父", "父亲"),
    "daughter": ("Daughter", "Дочь", "娘", "女儿"),
    "son": ("Son", "Сын", "息子", "儿子"),
    "sister": ("Sister", "Сестра", "姉妹", "姐妹"),
    "brother": ("Brother", "Брат", "兄弟", "兄弟"),
    "grandmother": ("Grandmother", "Бабушка", "祖母", "祖母"),
    "grandfather": ("Grandfather", "Дедушка", "祖父", "祖父"),
    "granddaughter": ("Granddaughter", "Внучка", "孫娘", "孙女"),
    "grandson": ("Grandson", "Внук", "孫息子", "孙子"),
    "aunt": ("Aunt", "Тётя", "叔母", "姑妈"),
    "uncle": ("Uncle", "Дядя", "叔父", "叔叔"),
    "cousin_f": ("Female cousin", "Кузина", "従姉妹", "表姐妹"),
    "cousin_m": ("Male cousin", "Кузен", "従兄弟", "表兄弟"),
    "spouse": ("Spouse", "Супруг(а)", "配偶者", "配偶"),
    "wife": ("Wife", "Жена", "妻", "妻子"),
    "husband": ("Husband", "Муж", "夫", "丈夫"),
    "adoptive_mother": ("Adoptive mother", "Приёмная мать", "養母", "养母"),
    "adoptive_father": ("Adoptive father", "Приёмный отец", "養父", "养父"),
    "adoptive_daughter": ("Adopted daughter", "Приёмная дочь", "養女", "养女"),
    "adoptive_son": ("Adopted son", "Приёмный сын", "養子", "养子"),
    "stepmother": ("Stepmother", "Мачеха", "継母", "继母"),
    "stepfather": ("Stepfather", "Отчим", "継父", "继父"),
    "stepdaughter": ("Stepdaughter", "Падчерица", "継娘", "继女"),
    "stepson": ("Stepson", "Пасынок", "継息子", "继子"),
    "stepsister": ("Stepsister", "Сводная сестра", "義姉妹", "继姐妹"),
    "stepbrother": ("Stepbrother", "Сводный брат", "義兄弟", "继兄弟"),
    "husbands_mother": ("Husband’s mother", "Свекровь", "夫の母", "婆婆"),
    "husbands_father": ("Husband’s father", "Свёкор", "夫の父", "公公"),
    "wifes_mother": ("Wife’s mother", "Тёща", "妻の母", "岳母"),
    "wifes_father": ("Wife’s father", "Тесть", "妻の父", "岳父"),
}
BASIS = {
    "blood": ("Blood", "Кровное", "血縁", "血亲"),
    "legal": ("Legal", "Законное", "法律上", "法定"),
    "agreement": ("By agreement", "По договору", "合意", "约定"),
    "contract": ("By contract", "По контракту", "契約", "契约"),
    "adoptive": ("Adoption", "Приёмное", "養子縁組", "收养"),
    "chosen": ("Chosen family", "По чувству", "心の家族", "自选家人"),
}
BLOOD = frozenset(
    [
        "mother",
        "father",
        "daughter",
        "son",
        "sister",
        "brother",
        "grandmother",
        "grandfather",
        "granddaughter",
        "grandson",
        "aunt",
        "uncle",
        "cousin_f",
        "cousin_m",
    ]
)
ALIASES = {
    "мама": "mother",
    "папа": "father",
    "супруг": "husband",
    "супруга": "wife",
    "двоюродная сестра": "cousin_f",
    "двоюродный брат": "cousin_m",
    "приемная мама": "adoptive_mother",
    "приемный папа": "adoptive_father",
    "姉": "sister",
    "妹": "sister",
    "姐": "sister",
    "兄": "brother",
    "弟": "brother",
    "哥哥": "brother",
    "妹妹": "sister",
    "姐姐": "sister",
    "弟弟": "brother",
    "cousin": "cousin_m",
}
ADOPTION = {
    "mother": "adoptive_mother",
    "father": "adoptive_father",
    "son": "adoptive_son",
    "daughter": "adoptive_daughter",
    "sister": "stepsister",
    "brother": "stepbrother",
}
SPOUSES = frozenset(("wife", "husband", "spouse"))
SUPPORT = 65
AID = 70
DAY_LIMIT = 12


def lookup(table, raw):
    if not isinstance(raw, str):
        raise ValueError("invalid family relation")
    key = roster_key(raw)
    if table is ROLES and key in ALIASES:
        return ALIASES[key]
    for code, labels in table.items():
        if key == code or any(key == roster_key(label) for label in labels):
            return code
    raise ValueError("unknown family relation")


def link(state, hero, who, degree, basis="", *, mutual=True):
    if (
        not isinstance(who, str)
        or who not in state["npcs"]
        or roster_key(who) == roster_key(hero["name"])
    ):
        raise ValueError("unknown relative")

    def reset_choice():
        hero.get("family_name", {}).pop("decided", None)

    if degree == "remove":
        if who not in hero.get("kinship", {}):
            raise ValueError("missing relative")
        if hero["kinship"].pop(who)["role"] in SPOUSES:
            reset_choice()
            hero.setdefault("relations", {})[who] = "расстались"
        hero.setdefault("declined_kin", {})[who] = True
        hero.get("_family_notes", {}).pop(who, None)
        return None
    if isinstance(degree, str) and degree.casefold().startswith(("как ", "like ")):
        degree = degree.split(" ", 1)[1]
        basis = "chosen"
    role = lookup(ROLES, degree)
    if not isinstance(basis, str) or type(mutual) is not bool:
        raise ValueError("invalid family basis")
    if basis:
        basis = lookup(BASIS, basis)
    elif role.startswith("adoptive_"):
        basis = "adoptive"
    else:
        basis = "blood" if role in BLOOD else "legal"
    if basis == "blood" and role not in BLOOD:
        raise ValueError("inconsistent family basis")
    row = hero.setdefault("kinship", {}).setdefault(who, {"warmth": 40, "tension": 0})
    if role in SPOUSES:
        if hero.get("relations", {}).get(who) != "брак":
            reset_choice()
        hero.setdefault("relations", {})[who] = "брак"
    elif hero.get("relations", {}).get(who) == "брак":
        reset_choice()
        hero["relations"][who] = "расстались"
    hero.get("declined_kin", {}).pop(who, None)
    row.update(role=role, basis=basis, mutual=mutual)
    return row


def restore(state):
    """Complete missing counterpart records in old saves without replacing explicit choices."""
    cast = state.get("npcs", {})
    for hero in (state, *state.get("heroes", {}).values()):
        relatives = hero.get("kinship", {})
        for who, row in relatives.items():
            if who in cast and row["role"] in SPOUSES:
                hero.setdefault("relations", {}).setdefault(who, "брак")
        for who, status in hero.get("relations", {}).items():
            if (
                status == "брак"
                and who in cast
                and who not in relatives
                and who not in hero.get("declined_kin", {})
                and roster_key(who) != roster_key(hero["name"])
            ):
                link(state, hero, who, "spouse")


def relationship(state, hero, who, status, spouse=""):
    current = hero.get("kinship", {}).get(who)
    role = current and current["role"]
    if status == "брак":
        if (
            (role and role not in SPOUSES)
            or not isinstance(spouse, str)
            or (spouse and spouse not in SPOUSES)
        ):
            raise ValueError("conflicting family role")
        if not role:
            link(state, hero, who, spouse or "spouse")
        elif spouse and spouse != role:
            link(state, hero, who, spouse, current["basis"], mutual=current["mutual"])
    elif role in SPOUSES:
        link(state, hero, who, "remove")
    if status:
        hero.setdefault("relations", {})[who] = status
    else:
        hero.get("relations", {}).pop(who, None)


def nudge(row, day, key, delta):
    if key not in ("warmth", "tension") or type(delta) is not int:
        raise ValueError("invalid family change")
    if row.get("day") != day:
        row.update(day=day, change={})
    moved = row["change"].get(key, 0)
    step = max(-DAY_LIMIT - min(moved, 0), min(DAY_LIMIT - max(moved, 0), delta))
    old = row[key]
    row[key] = max(0, min(100, old + step))
    row["change"][key] = moved + row[key] - old


def supporters(state):
    return [
        h["name"]
        for h in (state, *state.get("heroes", {}).values())
        if any(
            row["warmth"] >= SUPPORT for row in list(h.get("kinship", {}).values())[:10]
        )
    ]


def events(party, labels):
    state = party.state
    rows = state.get("kinship", {})
    day = party.day
    if not rows or state.get("family_day") == day:
        return []
    if not barter.active(state):
        for who, row in list(rows.items())[:10]:
            if (
                row["warmth"] < AID
                or day - state.get("family_aid", {}).get(who, -3) < 3
            ):
                continue
            amount = (
                1500
                if state.get("economy", {}).get("unit") == "CR"
                else economy.price(state, 150)
            )
            if state["coins"] + amount > 10**9:
                continue
            state["coins"] += amount
            state.setdefault("family_aid", {})[who] = day
            bank.entry(party, labels["aid"] + " · " + who, amount)
            unit = state.get("economy", {}).get("unit", "")
            return [
                f"{labels['aid']} · {who} → {state['name']} · +{amount} {unit}".rstrip()
            ]

    def strength(name):
        return max(rows[name]["warmth"] - 40, rows[name]["tension"])

    who = max(rows, key=strength)
    score = strength(who)
    if score < 12:
        return []
    state["family_day"] = day
    choices = labels["tense"] if rows[who]["tension"] >= 55 else labels["warm"]
    return [f"{who} → {state['name']} · {choices[score % len(choices)]}"]


def context(hero):
    return {
        who: {k: row[k] for k in ("role", "basis", "mutual", "warmth", "tension")}
        for who, row in hero.get("kinship", {}).items()
    }


def brief(hero, labels, *, selected=False):
    if not labels or not hero.get("kinship"):
        return {}
    idx = labels["index"]
    parts = [labels["title"] + " · " + hero["name"]]
    for who, row in hero["kinship"].items():
        flags = [
            who,
            ROLES[row["role"]][idx],
            *(
                []
                if row["basis"] == "adoptive" and row["role"].startswith("adoptive_")
                else [BASIS[row["basis"]][idx]]
            ),
            f"{labels['warmth']} {row['warmth']}",
            f"{labels['tension']} {row['tension']}",
        ]
        if not row["mutual"]:
            flags.append(labels["unknown"])
        if row["warmth"] >= SUPPORT:
            flags.append(labels["support"])
        if row["tension"] >= 55:
            flags.append(labels["warning"])
        if selected and (note := hero.get("_family_notes", {}).get(who)):
            flags.append(labels["secret"] + " · " + note)
        parts.append(" · ".join(flags))
    return {"kinship_line": "\n".join(parts)}


def editor(hero, labels):
    i = labels["index"]
    return {
        **labels,
        "roles": {k: v[i] for k, v in ROLES.items()},
        "bases": {k: v[i] for k, v in BASIS.items()},
        "blood_roles": sorted(BLOOD),
        "rows": context(hero),
    }
