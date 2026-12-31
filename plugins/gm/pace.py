"""Deterministic durations for everyday actions and explicit player time skips."""

import re

DAY = 1440
CLOCK = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])")
ANCHORS = {
    word: hour
    for hour, words in (
        (8, ("morning", "утра", "朝", "早上", "明早")),
        (12, ("noon", "полудня", "正午", "中午")),
        (13, ("lunch", "обеда", "昼食", "午餐")),
        (19, ("dinner", "evening", "ужина", "вечера", "夕方", "晚上")),
        (23, ("night", "ночи", "夜", "夜里")),
        (0, ("midnight", "полуночи", "真夜中", "午夜")),
    )
    for word in words
}
WAIT = r"wait|подождать|подожду|ждать|жду|等待|等|待つ|待ちます"
REST = r"rest|sleep|спать|поспать|сплю|посплю|отдохнуть|休息|睡觉|睡|寝る|休む|眠る"
COMMAND = f"(?:{WAIT}|{REST})"
HOURS = r"([0-9]{1,4})\s*(?:h|hours?|ч\.?|час(?:а|ов)?|小时|小時|時間)"
MINUTES = r"([0-9]{1,4})\s*(?:m|min\.?|minutes?|мин\.?|минут[ауы]?|分钟|分鐘|分)"
DURATION = re.compile(
    rf"{HOURS}(?:(?:\s+(?:and|и)\s+|\s*){MINUTES})?|{MINUTES}"
)
COSTS = {
    "wash": 15,
    "eat": 25,
    "dine": 25,
    "drink": 6,
    "travel": 3,
    "talk": 1,
    "meet": 1,
    "message": 1,
    "reply": 1,
    "look": 2,
}
STEPS = (
    (15, r"\b(?:умыва|умыл|моюсь|душ|wash|shower)|洗澡|シャワー"),
    (25, r"\b(?:ем\b|завтрака|обеда|ужина|eat|breakfast)|吃饭|食べ"),
    (10, r"\b(?:одева|надева|dress)|穿衣|着替"),
    (6, r"\b(?:пью|выпива|кофе|drink|coffee)|喝|飲"),
    (40, r"\b(?:пишу отч[её]т|write a report)|写报告|報告書を書く"),
    (3, r"\b(?:иду|вхожу|выхожу|захожу|подхожу|walk|enter|leave)|走进|歩く"),
    (
        1,
        r"\b(?:говорю|отвечаю|спрашиваю|киваю|улыба|say|ask|nod|smile|reply)|说|点头|話す|頷",
    ),
    (2, r"\b(?:осматрива|смотрю|думаю|слушаю|look|think|listen)|观察|眺め|見回"),
)


def estimate(message, fallback):
    clean = re.sub(
        r'«[^»]*»|"[^"]*"|“[^”]*”|「[^」]*」|\[[^\]]*\]', "", message.casefold()
    )
    steps = re.split(
        r"[,，、;。]|\b(?:и|а потом|затем|потом|and|then)\b|然后|それから", clean
    )
    return (
        sum(
            next((cost for cost, pattern in STEPS if re.search(pattern, step)), 0)
            for step in steps
        )
        or fallback
    )


def spoken(message):
    """Only a complete instruction can skip time without model classification."""
    clean = message.casefold().strip().rstrip(".!。！")
    match = re.fullmatch(rf"({COMMAND})\s*(?:for |на )?(.+)", clean)
    if match:
        verb, arg = match.groups()
    elif match := re.fullmatch(r"(.+?)(待つ|待ちます|寝る|休む|眠る)", clean):
        arg, verb = match.groups()
    else:
        return None
    action = "wait" if re.fullmatch(WAIT, verb) else "rest"
    if duration := DURATION.fullmatch(arg):
        hours, extra, standalone = duration.groups()
        minutes = int(hours or 0) * 60 + int(extra or standalone or 0)
        return f"{action} {minutes}m"
    target = re.sub(r"^(?:до |until |到)|まで$", "", arg)
    if target in ANCHORS:
        target = f"{ANCHORS[target]:02}:00"
    if re.fullmatch(r"[0-9]{1,2}:[0-9]{2}", target):
        return f"{action} {target}"
    return None


def until(arg, start):
    match = CLOCK.fullmatch(arg)
    if not match:
        raise ValueError("invalid clock")
    hour, minute = map(int, match.groups())
    return (hour * 60 + minute - start) % DAY or DAY


def natural_sleep(start):
    """Keep waking time stable when a turn is replayed."""
    import random

    day, minute = divmod(start, DAY)
    rng = random.Random(f"{day + 1}:{minute}")
    if minute < 240:
        return 540 + 30 * rng.randint(0, 7) - minute
    wake = minute + 420 + 30 * rng.randint(0, 3)
    if wake % DAY < 330:
        wake += 330 - wake % DAY + 30 * rng.randint(0, 3)
    return wake - minute
