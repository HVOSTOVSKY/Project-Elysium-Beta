"""The Salt Ward. Actions are resolved against a copy of the last committed turn."""

from copy import deepcopy

from .dice import death_save, roll

ROLES = {"medic": (23, 4, 1), "guard": (32, 1, 4), "scout": (26, 2, 2)}
FOES = {
    "cutthroat": (10, 5, 10),
    "deserter": (14, 6, 11),
    "hound": (8, 4, 9),
    "captain": (24, 8, 13),
}
CRISES = ("fever", "blockade", "flood")


def start(name, role):
    if role not in ROLES or not 1 <= len(name.strip()) <= 40 or not name.isprintable():
        raise ValueError("invalid character")
    hp, bandages, power = ROLES[role]
    return {
        "name": name.strip(),
        "role": role,
        "hp": hp,
        "max_hp": hp,
        "weapon": power,
        "bleed": 0,
        "wounds": [],
        "trauma": 0,
        "illness": 0,
        "dependence": 0,
        "hunger": 0,
        "exhaustion": 0,
        "coins": 12,
        "bag": {"bandage": bandages, "ration": 3, "ember": 1},
        "heat": 0,
        "custody": False,
        "factions": {"ward": 0, "watch": 0, "smugglers": 0},
        "reputation": 0,
        "crisis": "blockade",
        "danger": 3,
        "weather": "rain",
        "rescued": 0,
        "hour": 6,
        "turn": 0,
        "enemy": None,
        "level": 1,
        "xp": 0,
        "clues": 0,
        "events": ["arrival"],
        "history": [],
        "ended": "",
        "rolls": [],
    }


def actions(s):
    if s["ended"]:
        return []
    if s["custody"]:
        return ["serve"] + (["appeal"] if s["reputation"] >= 2 else [])
    bag = s["bag"]
    moves = []
    if bag["bandage"] and (s["bleed"] or s["hp"] < s["max_hp"]):
        moves.append("bandage")
    if bag["ember"]:
        moves.append("ember")
    if s["enemy"]:
        return moves + ["attack", "guard", "flee"]
    moves += ["rest", "hunt", "talk", "patrol", "steal", "work"]
    if bag["ration"]:
        moves += ["eat", "aid"]
    if s["coins"] >= price(s):
        moves.append("buy")
    if s["coins"] >= 6:
        moves.append("hospital")
    if s["coins"] >= 10 and s["weapon"] < 8:
        moves.append("forge")
    if s["clues"] >= 3:
        if s["rescued"] >= 3:
            moves.append("break_siege")
        if s["factions"]["smugglers"] >= 3:
            moves.append("betray")
    return moves


def price(s):
    return max(1, 3 + 2 * (s["crisis"] == "blockade") - (s["factions"]["ward"] >= 3))


def check(s, rng, dc, bonus=0, record="d20"):
    r = roll(f"{record}{bonus:+d}", dc, rng.randint)
    s["rolls"].append([r.record, r.dice, r.total, dc])
    return r


def encounter(s, kind):
    hp, damage, dc = FOES[kind]
    s["enemy"] = {"kind": kind, "hp": hp, "damage": damage, "dc": dc}
    s["events"].append("ambush")


def combat(s, move, rng):
    e = s["enemy"]
    guarded = move == "guard"
    if (
        move == "flee"
        and check(
            s, rng, 10 + 2 * ("leg" in s["wounds"]), 3 * (s["role"] == "scout")
        ).success
    ):
        s["enemy"] = None
        s["events"].append("escaped")
        s["trauma"] += 1
        return
    if move in ("attack", "guard"):
        bonus = (
            s["level"]
            + 2 * (s["role"] == "guard")
            - 2 * ("arm" in s["wounds"])
            - s["exhaustion"] // 6
        )
        hit = check(s, rng, e["dc"] + 2 * guarded, bonus)
        if hit.success:
            damage = check(s, rng, 1, s["weapon"], "d6").total
            e["hp"] -= damage * (1 + hit.critical)
            s["events"].append("strike")
        else:
            s["events"].append("miss")
    if e["hp"] <= 0:
        s["enemy"] = None
        s["xp"] += 4
        s["coins"] += 5
        s["factions"]["watch"] += 1
        s["danger"] -= 1
        s["clues"] = min(3, s["clues"] + 1)
        s["events"].append("victory")
        if e["kind"] == "captain":
            s["ended"] = "liberated"
        return
    hit = check(s, rng, 11 + 5 * guarded, s["danger"] // 4)
    if hit.success:
        s["hp"] -= max(1, e["damage"] - 3 * guarded)
        s["events"].append("hit")
        if hit.total >= 17 and not guarded:
            s["bleed"] += 1
            limb = rng.choice(["arm", "leg", "chest"])
            if limb not in s["wounds"]:
                s["wounds"].append(limb)
            s["trauma"] += 2
            s["events"].append("blood")
    else:
        s["events"].append("parried")


def city(s, move, rng):
    bag = s["bag"]
    f = s["factions"]
    if move == "hospital":
        s["coins"] -= 6
        s.update(
            hp=s["max_hp"],
            bleed=0,
            wounds=[],
            illness=0,
            trauma=0,
            dependence=max(0, s["dependence"] - 35),
        )
    elif move == "rest":
        s["hp"] += 4
        s["trauma"] -= 2
        s["exhaustion"] -= 9
    elif move == "work":
        s["coins"] += 3 + (f["ward"] >= 3)
        s["xp"] += 1
    elif move == "buy":
        s["coins"] -= price(s)
        bag["ration"] += 2
        bag["bandage"] += 1
    elif move == "forge":
        s["coins"] -= 10
        s["weapon"] += 1
    elif move == "eat":
        bag["ration"] -= 1
        s["hunger"] -= 12
    elif move == "aid":
        bag["ration"] -= 1
        f["ward"] += 2
        s["rescued"] += 1
        s["reputation"] += 1
        s["xp"] += 2
        s["danger"] -= 2
    elif move == "talk":
        if check(s, rng, 10, s["reputation"] - s["trauma"] // 3).success:
            s["clues"] = min(3, s["clues"] + 1)
            s["events"].append("tip" if f["watch"] >= 0 else "warning")
        else:
            s["events"].append("rejected")
    elif move == "steal":
        s["reputation"] -= 1
        f["watch"] -= 1
        f["smugglers"] += 1
        if check(
            s, rng, 13, 3 * (s["role"] == "scout") + min(f["smugglers"], 4)
        ).success:
            s["coins"] += 7
            bag["ember"] += 1
            s["heat"] += 12
            s["events"].append("loot")
        else:
            s["heat"] += 45
            s["events"].append("witness")
    elif move in ("serve", "appeal"):
        if move == "serve" or check(s, rng, 14, s["reputation"] + f["watch"]).success:
            s["custody"] = False
            s["heat"] = 0
            s["hunger"] = 0
            s["events"].append("released")
        else:
            s["events"].append("denied")
    elif move == "hunt":
        if check(
            s, rng, 11 + 2 * (s["weather"] == "storm"), 4 * (s["role"] == "scout")
        ).success:
            bag["ration"] += 3
            s["xp"] += 2
        else:
            encounter(s, "hound")
    elif move == "patrol":
        encounter(s, rng.choice(("cutthroat", "deserter")))
    elif move == "break_siege":
        encounter(s, "captain")
    elif move == "betray":
        s["ended"] = "sold_out"
    else:
        raise ValueError("unknown action")


def advance(s, hours, rng):
    old = s["hour"]
    s["hour"] += hours
    s["exhaustion"] += hours // 3
    s["hunger"] += hours
    s["hp"] -= s["bleed"] + max(0, s["hunger"] - 15) // 4 + s["illness"] // 2
    if "chest" in s["wounds"]:
        s["exhaustion"] += 1
    if s["dependence"] >= 40 and s["events"][0] != "ember":
        s["hp"] -= 1
        s["trauma"] += 1
        s["events"].append("withdrawal")
    if old // 12 != s["hour"] // 12:
        s["dependence"] -= 5
        s["weather"] = rng.choice(("storm", "rain", "clear"))
        s["danger"] += 1
        s["heat"] -= 5
        if rng.randrange(6) < 1 + (s["crisis"] == "fever") + bool(s["wounds"]):
            s["illness"] += 1
            s["events"].append("sick")
        if s["crisis"] == "flood" and s["weather"] == "storm":
            s["bag"]["ration"] = max(0, s["bag"]["ration"] - 1)
            s["events"].append("lost_food")
        if s["hour"] // 24 != old // 24:
            s["crisis"] = rng.choice([c for c in CRISES if c != s["crisis"]])
            s["events"].append(s["crisis"])
    for key in ("heat", "trauma", "danger", "exhaustion", "hunger", "dependence"):
        s[key] = max(0, min(100, s[key]))
    if s["hp"] <= 0:
        save = death_save(rng.randint)
        s["rolls"].extend([r.record, r.dice, r.total, r.target] for r in save.dice)
        s.update(hp=int(save.stood), bleed=0, enemy=None)
        s["events"].append("revived" if save.stood else "fallen")
        if save.died:
            s["ended"] = "dead"
    s["hp"] = min(s["hp"], s["max_hp"] - len(s["wounds"]) * 2)
    if not s["ended"] and not s["enemy"] and not s["custody"] and s["heat"] >= 75:
        s["custody"] = True
        s["events"].append("arrest")
    if s["xp"] >= 8 * s["level"]:
        s["xp"] -= 8 * s["level"]
        s["level"] += 1
        s["max_hp"] += 2
        s["events"].append("level_up")


def resolve(state, action, rng):
    if action not in actions(state):
        raise ValueError("illegal action")
    s = deepcopy(state)
    s.update(turn=s["turn"] + 1, events=[action], rolls=[])
    if action == "bandage":
        s["bag"]["bandage"] -= 1
        s["bleed"] = 0
        s["hp"] += 3 + 4 * (s["role"] == "medic")
    elif action == "ember":
        s["bag"]["ember"] -= 1
        s["dependence"] += 25
        s["trauma"] -= 4
        s["exhaustion"] -= 5
    elif not s["enemy"]:
        city(s, action, rng)
    if state["enemy"]:
        combat(s, action, rng)
    hours = {"hospital": 4, "rest": 6, "work": 4, "hunt": 3, "serve": 12}.get(action, 1)
    advance(s, hours, rng)
    s["history"] = (
        s["history"]
        + [{"action": action, "events": s["events"], "hour": s["hour"], "hp": s["hp"]}]
    )[-12:]
    return s
