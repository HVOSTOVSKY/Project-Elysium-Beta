"""Restore reviewed story records without copying the classic world's free-form data."""

from plugins.gm import conflicts, factions, membership, quests
from plugins.gm.campaigns import Party, checked, public
from plugins.gm.table import name, require

EVENTS = "события_фракций"
RANKS = "фракции_ранги"


def _number(value, low=0, high=10**9):
    require(type(value) is int and low <= value <= high)
    return value


def _text(row, field, limit):
    return public(checked(row.get(field, ""), limit))


def _label(value, limit):
    label = name(value, limit)
    require("|" not in label and label == value)
    return label


def _rows(row, key, limit):
    values = row.get(key, [])
    require(isinstance(values, list) and len(values) <= limit)
    require(all(isinstance(x, dict) for x in values))
    return values


def _map(row, key, limit):
    values = row.get(key, {})
    require(isinstance(values, dict) and len(values) <= limit)
    require(all(isinstance(x, dict) for x in values.values()))
    return values


def _stamp(data):
    require(isinstance(data, dict))
    return {
        k: _number(data[k])
        for k in ("день", "минута", "ход")
        if data.get(k) is not None
    }


def _step(row, status):
    phase = row["статус"]
    require(phase in {"готово", "текущий", "ожидает", "провалено"})
    if phase in {"текущий", "ожидает"} and status in {"завершено", "провалено"}:
        phase = "готово" if status == "завершено" else "провалено"
    step = {"текст": name(row["текст"], 180), "статус": phase}
    if row.get("поручено"):
        step["поручено"] = name(row["поручено"], 60)
    if "закрыто" in row:
        step["закрыто"] = _stamp(row["закрыто"])
    return step


def _journal(world):
    result = []
    ids, active = set(), set()
    for index, row in enumerate(_rows(world, quests.KEY, quests.LIMIT)):
        title = _label(row["название"], 120)
        status = row["статус"]
        require(status in quests.CLOSED or status == quests.ACTIVE)
        key = _label(row.get("id", f"import-{index}"), 80)
        require(key not in ids)
        ids.add(key)
        require(title.casefold() not in active)
        if status == quests.ACTIVE:
            active.add(title.casefold())
        steps = [_step(r, status) for r in _rows(row, "этапы", 500)]
        require(sum(step["статус"] == "текущий" for step in steps) <= 1)
        item = {
            "id": key,
            "название": title,
            "статус": status,
            "этапы": steps,
            "описание": _text(row, "описание", 400),
            "история": [
                {
                    "действие": name(r["действие"], 80),
                    "подробность": _text(r, "подробность", 180),
                }
                for r in _rows(row, "история", 20)
            ],
        }
        for stamp in ("создано", "обновлено"):
            if stamp in row:
                item[stamp] = _stamp(row[stamp]) | {"imported": True}
        if "итог" in row:
            item["итог"] = _text(row, "итог", 240)
        result.append(item)
    return result


def _conflict(row):
    require(isinstance(row, dict))
    status = row["статус"]
    require(status in {"активен", "успех", "провал", "отступление", "ничья"})
    result = {
        "тип": name(row["тип"], 60),
        "ставки": name(row["ставки"], 240),
        "противодействие": _text(row, "противодействие", 200),
        "прогресс": _number(row.get("прогресс", 0), 0, 100),
        "раунды": _number(row.get("раунды", 0)),
        "статус": status,
        "создано": _stamp(row.get("создано", {})),
        "история": [],
    }
    if "итог" in row:
        result["итог"] = _text(row, "итог", 240)
    for record in _rows(row, "история", 20):
        outcome = record["исход"]
        require(outcome in conflicts.OUTCOMES or outcome in {"провал", "ничья"})
        result["история"].append(
            _stamp(record)
            | {"исход": outcome, "последствие": _text(record, "последствие", 240)}
        )
    return result


def _groups(world):
    groups = _map(world, factions.KEY, 40)
    result = {}
    for key, row in groups.items():
        group = {
            "описание": _text(row, "описание", 240),
            "цель": _text(row, "цель", 240),
            "отношение": _number(row.get("отношение", 0), -100, 100),
            "влияние": _number(row.get("влияние", 50), 0, 100),
            "известна": row.get("известна", True),
        }
        require(type(group["известна"]) is bool)
        for tag in ("союзы", "конфликты"):
            links = row.get(tag, [])
            require(isinstance(links, list) and len(links) <= 20)
            require(all(other in groups and other != key for other in links))
            group[tag] = list(dict.fromkeys(links))
        require(not set(group["союзы"]).intersection(group["конфликты"]))
        result[_label(key, 100)] = group
    return result


def _events(world, groups, now):
    pending = []
    skipped = 0
    for index, row in enumerate(_rows(world, EVENTS, 80)):
        status = row["статус"]
        require(status in {"выполнено", "отменено", "ожидает"})
        if status != "ожидает" or _number(row["срок"]) <= now:
            skipped += 1
            continue
        require(row["фракция"] in groups)
        effects = row.get("эффекты", {})
        require(isinstance(effects, dict))
        pending.append(
            {
                "id": f"import-event-{index}",
                "статус": status,
                "срок": row["срок"],
                "название": name(row["название"], 200),
                "фракция": row["фракция"],
                "эффекты": {
                    k: _number(v, -(10**9))
                    for k, v in effects.items()
                    if k in ("отношение", "влияние")
                },
            }
        )
    return pending, skipped


def restore(state, world, source_key):
    ledger = state["ledger"]
    groups = _groups(world)
    events, skipped = _events(world, groups, Party(state).total())
    for key, value in [
        (quests.KEY, _journal(world)),
        (factions.KEY, groups),
        (EVENTS, events),
    ]:
        if value:
            ledger[key] = value
    if world.get(conflicts.KEY) != {} and conflicts.KEY in world:
        ledger[conflicts.KEY] = _conflict(world[conflicts.KEY])
    players = {h["name"]: h for h in (state, *state["heroes"].values())}
    day = Party(state).day
    titles = {q["название"] for q in ledger.get(quests.KEY, [])}
    orphaned = 0
    for group, members in _map(world, RANKS, 1000).items():
        for player, row in members.items():
            if group not in groups or player not in players:
                orphaned += 1
                continue
            require(isinstance(row, dict))
            players[player].setdefault("memberships", {})[group] = {
                "rank": _number(row.get("ранг", 0), 0, 3),
                "merits": _number(row.get("заслуг", 0)),
            }
            if (
                membership.assignment(source_key, player, group, day, "поручение")[0]
                in titles
            ):
                players[player]["memberships"][group]["day"] = day
    return skipped, orphaned


def counts(state):
    ledger = state["ledger"]
    journal = ledger.get(quests.KEY, [])
    return {
        "quests": len(journal),
        "active_quests": sum(q["статус"] == quests.ACTIVE for q in journal),
        "factions": len(ledger.get(factions.KEY, {})),
        "faction_events": len(ledger.get(EVENTS, [])),
        "conflicts": int(bool(ledger.get(conflicts.KEY))),
        "memberships": sum(
            len(h.get("memberships", {})) for h in (state, *state["heroes"].values())
        ),
    }
