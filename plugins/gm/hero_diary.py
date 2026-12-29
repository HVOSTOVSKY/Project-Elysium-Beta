"""Per-hero snapshots and a bounded history of visible changes."""

CAP = 60


def snapshot(hero):
    data = {
        zone: {key: str(value) for key, value in hero.get(zone, {}).items()
               if key not in {"голод", "гигиена", "усталость"} or zone != "conditions"}
        for zone in ("conditions", "features", "scales")
    }
    data["appearance"] = {"race": hero.get("race", "human"), "form": hero.get("form")}
    transition = hero.get("transition")
    data["stage"] = {}
    if transition:
        data["stage"][transition["to"]] = f'{transition["stage"] + 1}/3'
    return data


def changes(old, new):
    for zone, now in new.items():
        was = old[zone]
        for key in sorted(was.keys() | now.keys()):
            before, after = was.get(key), now.get(key)
            if before != after:
                yield [zone, key, before, after]


def append(row, day, **entry):
    row["entries"].append({"day": day, **entry})
    del row["entries"][:-CAP]


def edit(world, hero, op, data, labels):
    from .table import name, require

    day = world["hour"] // 24 + 1
    row = hero.get("_diary")
    if op == "diary_start":
        require(not row)
        initial = snapshot(hero)
        row = hero["_diary"] = {"start": initial, "last": initial, "entries": []}
        append(row, day, started=True)
        return labels["started"]
    require(row)
    if op == "diary_write":
        append(row, day, note=name(data.get("value"), 200))
        return labels["saved"]
    require(op == "diary_clear" and data.get("confirm") is True)
    del hero["_diary"]
    return labels["cleared"]


def track(world):
    for hero in (world, *world.get("heroes", {}).values()):
        row = hero.get("_diary")
        if row:
            now = snapshot(hero)
            delta = list(changes(row["last"], now))
            if delta:
                row["last"] = now
                append(row, world["hour"] // 24 + 1, changes=delta[:6])


def card(row, hero, lines):
    labels = lines["diary"]
    info = {"enabled": bool(row), "labels": labels, "entries": [], "comparison": []}
    if not row:
        return info
    races = lines["master"]["ancestry"]

    def describe(change):
        zone, key, before, after = change
        if zone == "appearance":
            if key == "race":
                before, after = races[before], races[after]
            key = labels[key]
        elif zone == "stage":
            key = races[key]
        elif zone == "features":
            key = lines["master"]["features"].get(key, key)
        return f"{key}: {str(before or '—')[:40]} → {str(after or '—')[:40]}"

    info["comparison"] = [describe(c) for c in changes(row["start"], snapshot(hero))][:24]
    for entry in reversed(row["entries"]):
        content = (entry.get("note") or ". ".join(map(describe, entry.get("changes", ())))
                   or labels["started"])
        info["entries"].append(labels["day"].format(day=entry["day"]) + " · " + content[:300])
    return info


def project(world, lines, *, selected=False):
    result = dict(world)
    result.pop("_seen_looks", None)
    result.pop("_attitude_echo", None)
    row = result.pop("_diary", None)
    if "heroes" in world:
        result["heroes"] = {
            key: {field: value for field, value in actor.items() if field not in {"_diary", "_seen_looks", "_family_notes", "family_name", "papers", "kinship", "relations", "declined_kin"}}
            for key, actor in world["heroes"].items()
        }
    if lines and not world.get("awaiting_hero"):
        result["diary"] = card(row, world, lines) if selected else {
            "enabled": bool(row), "labels": lines["diary"]
        }
    return result
