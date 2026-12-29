"""Map explicit joint conditions to personal, timed injuries in a campaign."""

import re

from . import hospital

_JOINTS = {
    "ankle": "ankle лодыжка лодыжку лодыжке щиколотка щиколотку щиколотке 足首 脚踝 踝关节",
    "knee": "knee колено колене 膝 ひざ 膝盖 膝关节",
    "hand": "hand кисть кисти ладонь 手 手掌",
    "wrist": "wrist запястье запястья 手首 手腕",
    "elbow": "elbow локоть локтя локте 肘 ひじ 胳膊肘",
    "shoulder": "shoulder плечо плече 肩 肩膀",
    "foot": "foot стопа стопу стопе ступня ступню ступне 足 脚",
    "heel": "heel пятка пятку пятке かかと 脚跟",
    "shin": "shin голень голени すね 小腿",
    "rib": "rib ribs ребро ребра рёбра 肋骨",
    "finger": "finger палец пальца пальце 指 手指",
}
_SIDES = {
    "left": "left левая левую левой левое левом левый левого левые 左 左の",
    "right": "right правая правую правой правое правом правый правого правые 右 右の",
}
_JOINT = {word: joint for joint, words in _JOINTS.items() for word in words.split()}
_SIDE = {word: side for side, words in _SIDES.items() for word in words.split()}
_SEVERE = re.compile(
    r"fractured?|broken|dislocat(?:ion|ed)|перелом|сломан[аоы]?|вывих(?:нут[аоы]?)?|骨折|脱臼|脱位"
)
_MEDIUM = re.compile(
    r"sprain(?:ed)?|strain(?:ed)?|подв[её]рнут[аоы]?|растяжение|捻挫|扭伤"
)
_LIGHT = re.compile(
    r"bruis(?:e|ed)|swollen|swelling|cut|burn|sore|pain|aches"
    r"|ушиб(?:лен[аоы]?)?|от[её]к(?:ает|ло|ла)?|опух(?:ла|ло)?"
    r"|синяк|порез|рана|ожог|болит|ноет|боль|打撲|腫れ|痛い|挫伤|肿胀|疼痛"
)


def joint_key(part):
    text = " ".join(part.casefold().split())
    if text in _JOINT:
        return "", _JOINT[text]
    side, _, word = text.partition(" ")
    if text.startswith(("左", "右")):
        side, word = text[0], text[1:].removeprefix("の").strip()
    if side in _SIDE and word in _JOINT:
        return _SIDE[side], _JOINT[word]
    return None


_MENDING = re.compile(
    r"healing|recovering|getting better|bandaged|(?:уже )?(?:заживает|зажил[ао]?|лучше|перевязан[аоы]?)"
    r"|治りかけ|回復中|手当て済み|正在愈合|恢复中|已包扎"
)


def needs_care(row):
    """Old imports kept only the final deadline, possibly already shortened."""
    return (
        row.get("cause") != "overdose"
        and "until" in row
        and not row.get("care")
        and ("care" in row or row.get("turn") is not None)
    )


def tend(actor, row, now):
    if not needs_care(row):
        return False
    turn = row.get("turn")
    if turn is not None and turn in actor.get("wounds", []):
        actor["wounds"].remove(turn)
        if not actor["wounds"]:
            actor.update(bleed=0, bleed_minutes=0)
    row["care"] = True
    row["until"] -= hospital.HEAL_DAYS[row["severity"]] * hospital.DAY // 2
    hospital.recover(actor, now)
    return True


def record(actor, part, condition, now):
    """A condition changes checks, without charging HP again for a reported event."""
    key = joint_key(part)
    if not key:
        return False
    words = re.split(r"\s*[,，、]\s*", condition.casefold().strip(" .。"))
    if len(words) == 1 and _MENDING.fullmatch(words[0]):
        for row in actor.get("injuries", []):
            if joint_key(row["part"]) == key:
                tend(actor, row, now)
                break
        return True
    grades = [
        next(
            (
                i
                for i, pattern in enumerate((_LIGHT, _MEDIUM, _SEVERE), 1)
                if pattern.fullmatch(word)
            ),
            0,
        )
        for word in words
    ]
    if not all(grades):
        return False
    grade = max(grades)
    injuries = actor.setdefault("injuries", [])
    if (
        words[0] in {"pain", "aches", "sore", "болит", "ноет", "боль", "痛い", "疼痛"}
        and grade == 1
    ):
        for row in injuries:
            old = joint_key(row["part"])
            if old and old[1] == key[1] and (not key[0] or not old[0]):
                return True
    previous = next((row for row in injuries if joint_key(row["part"]) == key), None)
    if previous and previous["severity"] >= grade:
        return True
    row = hospital.injury(part, grade, now, turn=previous and previous.get("turn"))
    row["detail"] = condition
    if previous:
        injuries[injuries.index(previous)] = row
    else:
        injuries.append(row)
    return True


def untreated(actor):
    return next(
        (row for row in actor.get("injuries", ()) if needs_care(row)),
        None,
    )


def dress(actor, now, restore, part=""):
    """Keep the original wound and HP rules for battle damage."""
    if part:
        key = joint_key(part)
        matches = [
            row for row in actor.get("injuries", []) if joint_key(row["part"]) == key
        ]
        if not key or len(matches) != 1 or not tend(actor, matches[0], now):
            raise ValueError("missing, ambiguous or already treated injury")
        return matches[0]["part"]
    if actor.get("wounds"):
        turn = actor["wounds"].pop(0)
        actor["injuries"] = [
            row for row in actor.get("injuries", []) if row.get("turn") != turn
        ]
    elif row := untreated(actor):
        tend(actor, row, now)
    elif actor["hp"] >= actor["max_hp"] and not actor.get("bleed"):
        raise ValueError("no injury to dress")
    actor["hp"] = min(actor["max_hp"], actor["hp"] + restore)
    actor.update(bleed=0, bleed_minutes=0)
    return ""


def spoken(message):
    """Only the speaker's explicit first person action may spend a bandage."""
    text = " ".join(message.casefold().split()).rstrip(".!。！")
    match = re.fullmatch(
        r"(?:(?:i (?:bandage|wrap) my |(?:я )?(?:бинтую|перевязываю) (?:себе )?|我包扎(?:我的)?)(.+)"
        r"|(.+)に包帯を巻(?:く|きます))",
        text,
    )
    if match:
        part = match[1] or match[2]
        if joint_key(part):
            return "heal " + part
    return None


_EVENTS = (
    (r"i (?:sprain|sprained|twist|twisted) my (.+)", "sprain"),
    (r"i (?:break|broke|fractured) my (.+)", "fracture"),
    (r"i (?:bruise|bruised) my (.+)", "bruise"),
    (r"(?:я )?(?:подворачиваю|подвернула?|растянула?) (.+)", "растяжение"),
    (r"(?:я )?(?:сломала?|ломаю) (.+)", "перелом"),
    (r"(?:я )?(?:ушиб(?:ла)?|ушибаю) (.+)", "ушиб"),
    (r"(.+)を捻挫した", "捻挫"),
    (r"(.+)を骨折した", "骨折"),
    (r"(.+)を打撲した", "打撲"),
    (r"我扭伤了(.+)", "扭伤"),
    (r"我的(.+)骨折了", "骨折"),
    (r"我撞伤了(.+)", "挫伤"),
)


def reported(message):
    text = " ".join(message.casefold().split()).rstrip(".!。！")
    for pattern, detail in _EVENTS:
        match = re.fullmatch(pattern, text)
        if match and joint_key(match[1]):
            return match[1], detail
    return None


def apply_report(actor, report, now):
    from . import daily

    part, detail = report
    before = [row["severity"] for row in actor.get("injuries", ())]
    record(actor, part, detail, now)
    if daily.enabled(actor, "needs") and before != [
        row["severity"] for row in actor.get("injuries", ())
    ]:
        daily.set_need(actor, "боль", min(100, daily.needs(actor)["боль"] + 8))


def lines(injuries, now, labels):
    """Render personal recovery clocks for the sheet, chat and table receipt."""
    for injury in injuries:
        row = f"{labels['injury_label']} · {injury['part']} · {injury['severity']}/3"
        if injury.get("detail"):
            row += " · " + injury["detail"]
        if injury.get("care"):
            row += " · " + labels["dressed"]
        if "until" in injury:
            hours, minutes = divmod(max(0, injury["until"] - now), 60)
            row += f" · {labels['recovery_time']} · {hours:02}:{minutes:02}"
        yield row


def brief(actor):
    active = sorted(actor.get("injuries", []), key=lambda row: -row["severity"])
    return (
        {
            "injuries": [
                {k: row[k] for k in ("part", "severity", "detail", "care") if k in row}
                for row in active[:6]
            ]
        }
        if active
        else {}
    )
