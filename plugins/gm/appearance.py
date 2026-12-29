"""Public character appearance, staged fantasy changes and reversible styling."""

from . import addiction, bank, illness, kinship, knowledge, law, promises, quests, wear
from .actors import remember_names
from .campaigns import Party
from .table import actor_names, name, require, set_condition

RACES = {
    "human": "Человек",
    "elf": "Эльф",
    "dwarf": "Гном",
    "orc": "Орк",
    "goblin": "Гоблин",
    "sylvan": "Дриада",
    "android": "Андроид",
    "dragon": "Дракон",
}
FEATURES = ("голос", "глаза", "волосы", "уши", "кожа", "рост")
SIGNS = ("крылья", "рога", "хвост", "чешуя", "светящиеся глаза")
FACE = {
    "губы": ["коралл", "слива", "роза"],
    "веки": ["графит", "серебро", "лаванда"],
    "щёки": ["персик", "роза"],
}
NAILS = {
    "цвет": ["прозрачный", "графит", "коралл", "слива"],
    "форма": ["овал", "квадрат", "миндаль"],
    "длина": ["короткие", "средние", "длинные"],
    "покрытие": list(wear.FINISHES),
}
LOOKS = {
    "дневной": {"губы": "роза", "щёки": "персик"},
    "вечерний": {"губы": "слива", "веки": "графит"},
    "сценический": {"веки": "лаванда", "губы": "коралл"},
}
POLISH = {
    "нейтральный": {"форма": "овал", "цвет": "прозрачный"},
    "контрастный": {"форма": "квадрат", "цвет": "графит"},
}
SITES = ("уши", "хрящ", "нос", "септум", "бровь", "губа", "язык", "пупок")
RELATIONS = ("дружба", "симпатия", "пара", "помолвка", "брак", "расстались")
OPS = {
    "rename",
    "sex",
    "identity_npc",
    "romance",
    "makeup",
    "nails",
    "race",
    "raceentry",
    "racefield",
    "racetf",
    "racectl",
}


def restore(state):
    """Older sheets could validate a trimmed key but save the original string."""
    for hero in (state, *state.get("heroes", {}).values()):
        for row, key in ((hero, "race"), (hero, "previous_race"), (hero.get("transition") or {}, "to")):
            value = row.get(key)
            if isinstance(value, str) and value.strip() in RACES:
                row[key] = value.strip()


def rename(s, h, data):
    from .surnames import compose, name_parts

    first, last = name_parts(s, h["name"])
    first = name(data.get("first", first))
    if "last" in data:
        last = name(data["last"])
    new = name(compose(s, first, last), 40)
    rename_to(s, h, new)


def rename_to(s, h, new):
    old = h["name"]
    require(new.casefold() not in {k.casefold() for k in (*actor_names(s), *s["npcs"])})
    if h is not s:
        s["heroes"][new] = s["heroes"].pop(old)
    elif s.get("hero", "").split(",")[0].strip() == old:
        s["hero"] = new + s["hero"][len(old) :]
    if h.get("role", "").split(",")[0].strip() == old:
        h["role"] = new + h["role"][len(old) :]
    previous = h.get("former_names", [h.get("aka", "")])
    h["name"] = new
    remember_names(h, [*previous, old])
    for item in s.get("press", ()):
        if item["hero"] == old:
            item["hero"] = new
    for field in ("initiative", "turn_order"):
        if s.get(field):
            s[field] = [new if n == old else n for n in s[field]]
    for key in (bank.KEY, law.KEY, addiction.KEY, illness.KEY, knowledge.TIES, knowledge.NOTIFIED, promises.SCORES):
        bucket = s["ledger"].get(key, {})
        if old in bucket:
            require(new not in bucket)
            bucket[new] = bucket.pop(old)
    for quest in s["ledger"].get(quests.KEY, []):
        for step in quest.get("этапы", []):
            if step.get("поручено") == old:
                step["поручено"] = new
    for note in s.get("notes", []):
        if note.get("subject") == old:
            note["subject"] = new
    for row in s.get("rumors", []):
        if row["subject"] == old:
            row["subject"] = new
        if "about" in row:
            row["about"] = [new if value == old else value for value in row["about"]]
    for row in s["ledger"].get(promises.KEY, []):
        for field in ("кто", "кому"):
            if row[field] == old:
                row[field] = new
    for row in s["ledger"].get("долги", []):
        if row.get("герой") == old:
            row["герой"] = new


def slots(actor, options, field):
    current = actor.get(field, {})
    locked = actor.get(field + "_locked", [])
    return [
        {
            "key": k,
            "label": k,
            "options": v,
            "value": current.get(k, ""),
            "perm": k in locked,
        }
        for k, v in options.items()
    ]


def nail_slots(h, labels):
    result = slots(h, NAILS, "nail_style")
    for row in result:
        if row["key"] == "покрытие":
            row["option_keys"] = row["options"]
            row["value_key"] = row["value"]
            row["label"] = labels["покрытие"]
            row["value"] = labels.get(row["value"], "")
            row["options"] = [labels[k] for k in wear.FINISHES]
    return result


def describe(s, h, labels):
    races = [
        {"key": k, "label": labels["ancestry"][k], "group": labels["peoples"]}
        for k in RACES
    ]
    race = h.get("race", "human")
    transition = h.get("transition")
    marks = h.get("marks", [])
    body = h.get("conditions", {}).get("пол", "")
    return {
        "identity": {"value": h.get("identity", ""), "body": body},
        "sexes": ["женщина", "мужчина"],
        "romance_statuses": list(RELATIONS),
        "romance": [
            {"name": k, "status": v}
            for k, v in h.get("relations", {}).items()
            if k in s["npcs"]
        ],
        "race": race,
        "races": races,
        "race_info": {
            "lines": [labels["ancestry"][race]],
            "targets": [r for r in races if r["key"] != race],
            "sign_labels": labels["signs"],
            "entries": h.get("signs", []),
            "all_entries": list(SIGNS),
            "fields": [
                {
                    "name": k,
                    "label": labels["features"][k],
                    "own": k in h.get("features", {}),
                    "value": h.get("features", {}).get(k, ""),
                }
                for k in FEATURES
            ],
            "can_revert": bool(h.get("previous_race") and not transition),
            "tf": [f"{labels['ancestry'][transition['to']]} · {transition['stage']}/3"]
            if transition
            else [],
            "paused": bool(transition and transition["paused"]),
        },
        "beauty": {
            "slots": slots(h, FACE, "cosmetics"),
            "nails": nail_slots(h, labels["finish"]),
            "nails_perm": bool(h.get("nail_style_locked")),
            "looks": [{"key": k, "label": k} for k in LOOKS],
            "nail_looks": [{"key": k, "label": k} for k in POLISH],
        },
        "body_art": {
            "marks": marks,
            "healing": [r["value"] for r in marks if r["until"] > Party(s).day],
        },
    }


def apply_style(h, op, data):
    face = op == "makeup"
    field, options, looks = (
        ("cosmetics", FACE, LOOKS) if face else ("nail_style", NAILS, POLISH)
    )
    current = h.setdefault(field, {})
    locks = h.setdefault(field + "_locked", [])
    if "look" in data:
        key = name(data["look"])
        require(key in looks)
        h[field] = {**looks[key], **{k: v for k, v in current.items() if k in locks}}
    elif data.get("wash") or data.get("clear"):
        h[field] = {k: v for k, v in current.items() if k in locks}
    elif not face and data.get("perm"):
        h[field + "_locked"] = [] if locks else list(current)
    else:
        key = name(data.get("slot" if face else "field"))
        require(key in options)
        if data.get("perm"):
            require(key in current)
            if key in locks:
                locks.remove(key)
            else:
                locks.append(key)
        elif data.get("value") == "-":
            current.pop(key, None)
            if key in locks:
                locks.remove(key)
        else:
            require(data.get("value") in options[key])
            current[key] = data["value"]
    if face:
        if "look" in data or data.get("wash") or data.get("clear"):
            if not h.get("makeup_locked"):
                h.pop("makeup", None)
            wear.reset_face(h)
        else:
            wear.reset_face(h, data["slot"])
    elif "look" in data or data.get("clear") or data.get("perm") or data.get("field") in {"цвет", "покрытие"}:
        wear.reset_polish(h)


def advance(h, amount):
    t = h["transition"]
    t["stage"] = max(0, t["stage"] + amount)
    if t["stage"] >= 3:
        h["previous_race"] = h.get("race", "human")
        h["race"] = t["to"]
        del h["transition"]


def tick(s, start):
    for h in (s, *s.get("heroes", {}).values()):
        t = h.get("transition")
        if t and not t["paused"]:
            t["days"] += s["hour"] // 24 - start // 1440
            stages, t["days"] = divmod(t["days"], t["pace"])
            advance(h, stages)


def change(s, h, data):
    op = data["op"]
    value = data.get("value")
    if op == "rename":
        rename(s, h, data)
    elif op == "sex":
        require(value in ("женщина", "мужчина"))
        set_condition(h, "пол", value)
    elif op == "identity_npc":
        npc = s["npcs"].get(name(data.get("name")))
        require(npc and data.get("knows") in ("да", "нет"))
        known = h.setdefault("known_by", [])
        who = name(data["name"])
        if data["knows"] == "да" and who not in known:
            known.append(who)
        if data["knows"] == "нет" and who in known:
            known.remove(who)
    elif op == "romance":
        who = name(data.get("name"))
        status = data.get("status")
        require(who in s["npcs"] and (status == "" or status in RELATIONS))
        kinship.relationship(s, h, who, status, data.get("spouse", ""))
    elif op in {"makeup", "nails"}:
        apply_style(h, op, data)
    elif op == "racefield":
        key = name(data.get("field"))
        require(key in FEATURES)
        feature = name(value, 120)
        features = h.setdefault("features", {})
        if feature == "-":
            features.pop(key, None)
        else:
            features[key] = feature
    elif op == "raceentry":
        require(value in SIGNS)
        signs = h.setdefault("signs", [])
        if value in signs:
            signs.remove(value)
        else:
            signs.append(value)
    elif op in ("race", "racetf"):
        pace = data.get("pace", "сразу")
        value = name(value)
        require(value in RACES and pace in ("сразу", "быстро", "медленно"))
        require(h.get("race", "human") != value)
        h["transition"] = {
            "to": value,
            "pace": 3 if pace == "медленно" else 1,
            "stage": 0,
            "days": 0,
            "paused": False,
        }
        if op == "race" or pace == "сразу":
            advance(h, 3)
    elif op == "racectl":
        if value == "прежнее":
            require(h.get("previous_race") and not h.get("transition"))
            h["race"] = h.pop("previous_race")
            return
        require(h.get("transition"))
        if value in ("пауза", "дальше"):
            h["transition"]["paused"] = value == "пауза"
        elif value in ("+1", "откат"):
            advance(h, 1 if value == "+1" else -1)
        elif value in ("вернуть", "-"):
            del h["transition"]
        else:
            raise ValueError("unknown stage")


def mark(s, h, data):
    kind = data.get("kind")
    text = name(data.get("text"), 180)
    marks = h.setdefault("marks", [])
    matches = [r for r in marks if r["value"] == text or r["part"] == text]
    if kind == "remove":
        require(len(matches) == 1)
        marks.remove(matches[0])
    else:
        require(
            kind in ("tattoo", "piercing_jewelry") and len(marks) < 30 and not matches
        )
        part = "татуировка" if kind == "tattoo" else name(data.get("site"))
        require(kind == "tattoo" or part in SITES)
        marks.append({"part": part, "value": text, "until": Party(s).day + 7})
    return text
