"""Learn recurring, explicit player actions for the selected campaign hero."""

import re

from . import hero_habits as habits

CUES = {
    "после сна": r"утром|с утра|проснувшись|встав с кровати|in the morning|after waking(?: up)?|when I wake up|朝起きて|起床後|朝|起床后|早上",
    "перед сном": r"перед сном|на ночь|ложась спать|before (?:bed|sleep|going to bed)|寝る前に|就寝前|睡前",
    "перед выходом": r"перед выходом|выходя из дома|before (?:leaving|going out)|出かける前に|外出前|出门前",
    "дома": r"вернувшись домой|придя домой|дома первым делом|when I get home|back home|on arriving home|帰宅後|家に帰って|回家后",
}

ACTIONS = {
    "face": r"умываюсь|умыл(?:ся|ась)|wash my face|顔を洗う|洗脸",
    "shower": r"(?:принимаю|принял[а]?) душ|take a shower|shower|シャワーを浴びる|洗澡",
    "teeth": r"(?:чищу|почистил[а]?) зубы|brush my teeth|歯を磨く|刷牙",
    "makeup": r"крашусь|делаю макияж|накрашиваюсь|put on makeup|メイクをする|化妆",
    "clean": r"(?:смываю|снимаю|смыл[а]?) макияж|remove my makeup|メイクを落とす|卸妆",
    "hair": r"расчесываю волосы|причесываюсь|comb my hair|髪をとかす|梳头",
    "exercise": r"делаю (?:зарядку|разминку|растяжку)|stretch|exercise|体操する|做早操",
    "coffee": r"(?:пью|выпиваю|выпил[а]?) (?:чашку )?кофе|(?:drink|have) (?:a cup of )?coffee|コーヒーを飲む|喝咖啡",
    "tea": r"(?:пью|выпиваю|выпил[а]?) (?:чашку )?ча[йюя]|(?:drink|have) (?:a cup of )?tea|お茶を飲む|喝茶",
    "breakfast": r"завтракаю|позавтракал[а]?|(?:eat|have) breakfast|朝食をとる|吃早餐",
    "messages": r"(?:проверяю|смотрю|листаю) (?:телефон|сообщения|ленту|соцсети)|check my (?:phone|messages)|スマホを見る|看手机",
    "pray": r"молюсь|помолил(?:ся|ась)|pray|祈る|祈祷",
    "read": r"(?:читаю|почитал[а]?) (?:книгу|книги|газету)|read (?:a book|the paper)|本を読む|看书",
    "pets": r"(?:кормлю|покормил[а]?) (?:питомца|кота|кошку|собаку|пса)|feed (?:my|the) (?:cat|dog|pets?)|ペットに餌をやる|喂宠物",
    "legs": r"(?:брею|побрил[а]?) ноги|shave my legs|脚の毛を剃る|刮腿毛",
    "cream": r"(?:наношу|нанес|нанесла) (?:крем|лосьон)|apply (?:cream|lotion)|クリームを塗る|涂护肤霜",
}

_CUES = [
    (when, re.compile(r"(?:" + expr + r")(?:[ ,，、]+|(?<=[ぁ-鿿]))", re.I))
    for when, expr in CUES.items()
]
_ACTIONS = [(key, re.compile(expr, re.I)) for key, expr in ACTIONS.items()]


def observations(message, context):
    if not message or len(message) > 600 or any(c in message for c in '[]"«»“”「」'):
        return
    for part in re.findall(r"[^.!?。！？]+[.!?。！？]?", message):
        if part.endswith(("?", "？")):
            continue
        words = habits.normal(part.rstrip(".!。！"))
        words = re.sub(r"^(?:я |i |私は|我)", "", words)
        when = context
        for cue, pattern in _CUES:
            if match := pattern.match(words):
                when = cue
                words = words[match.end() :]
                break
        if not when:
            continue
        words = re.sub(r"^(?:я |i |私は|我)", "", words)
        parts = re.split(r" и | and |、|然后", words)
        found = [
            next((k for k, p in _ACTIONS if p.fullmatch(text)), None) for text in parts
        ]
        if all(found):
            for key in found:
                yield when, key


def observe(hero, message, day, lines, trigger=""):
    turn = hero["turn"]
    context = hero.get("habit_context", {})
    when = context.get("when", "") if context.get("turn") == turn - 1 else ""
    if trigger:
        hero["habit_context"] = {"when": trigger, "turn": turn}
    else:
        hero.pop("habit_context", None)
    notes = []
    labels = lines["practice"]
    for cue, key in sorted(set(observations(message, when))):
        what = labels.get(key) or lines["routines"][key]
        rows = hero.get("habits", [])
        if len(rows) >= habits.LIMIT or habits.matches(
            rows, cue, what, lines["routines"]
        ):
            continue
        if any(h["when"] == cue and h.get("template") == key for h in rows):
            continue
        progress = hero.setdefault("habit_progress", {})
        code = f"{cue}|{key}"
        record = progress.setdefault(code, {"count": 0, "first_day": day})
        record["count"] = min(3, record["count"] + 1)
        if record["count"] < 3 or record["first_day"] == day:
            continue
        event = labels["formed"].format(
            when=lines["recovery"]["times"][habits.TIMES.index(cue)], what=what
        )
        hero.setdefault("habits", []).append(
            {
                "index": len(rows),
                "source": "learned",
                "template": key,
                "what": what,
                "when": cue,
                "on": True,
                "canon": event,
            }
        )
        del progress[code]
        notes.append(event)
    return notes


def review(hero, lines):
    labels = lines["practice"]
    times = dict(zip(habits.TIMES, lines["recovery"]["times"], strict=True))
    summary = {key: labels[key] for key in ("title", "help", "reset", "confirm")}
    rows = []
    for code, record in sorted(hero.get("habit_progress", {}).items()):
        cue, _, key = code.partition("|")
        if cue in times and key in ACTIONS:
            count = min(record["count"], 3)
            hint = " · " + labels["next_day"] if count == 3 else ""
            rows.append(f"{times[cue]} · {lines['routines'][key]} · {count}/3{hint}")
    return {**summary, "rows": rows}
