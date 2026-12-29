"""Character routines are recorded as events, never interpreted as game commands."""

import re

from . import daily

TIMES = ("после сна", "перед сном", "перед выходом", "дома", "при встрече", "всегда")
SHOWER = {
    "душ",
    "принять душ",
    "помыться",
    "shower",
    "take a shower",
    "洗澡",
    "シャワーを浴びる",
}
MEAL = {
    "завтрак",
    "позавтракать",
    "завтракает",
    "поесть",
    "ужин",
    "поужинать",
    "breakfast",
    "eat breakfast",
    "have breakfast",
    "吃早餐",
    "朝食をとる",
}
CLEAN = {"снять макияж", "смыть макияж", "remove makeup", "卸妆", "メイクを落とす"}


LIMIT = 40
TEMPLATES = (
    (
        "wash",
        "hair",
        "water",
        "bedding",
        "breakfast",
        "plans",
        "study",
        "makeup",
        "shave",
        "beard",
        "coat",
    ),
    ("teeth", "shower", "face", "clothes", "diary", "locks", "tools", "clean", "groom"),
    ("phone", "purse", "weather", "shoes", "kit", "gear"),
    ("tidy", "cook", "pets", "supplies", "practice"),
    ("greet", "elders", "names", "listen"),
    ("thanks", "sorry", "promise", "sleeves", "exits", "hum", "joke"),
)
MODERN = {
    "water",
    "bedding",
    "plans",
    "shower",
    "clothes",
    "phone",
    "weather",
    "kit",
    "makeup",
    "clean",
    "groom",
}
TRADITIONAL = {"face", "purse", "elders", "tools"}


def normal(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def matches(rows, when, what, labels=None):
    target = normal(what)
    return any(
        h["when"] == when
        and (
            normal(h["what"]) == target
            or labels
            and normal(describe(h, labels)) == target
        )
        for h in rows
    )


def describe(habit, labels):
    return labels.get(habit.get("template"), habit["what"])


def available(hero, era, labels):
    rows = hero.get("habits", [])
    if len(rows) >= LIMIT:
        return {}
    skip = set(TRADITIONAL if era in ("современность", "будущее") else MODERN)
    if era == "современность":
        skip.add("practice")
    sex = hero.get("conditions", {}).get("пол")
    if sex != "женщина":
        skip.update(("makeup", "clean", "groom"))
    if sex != "мужчина" or era == "фэнтези":
        skip.update(("shave", "beard"))
    skin = hero.get("features", {}).get("кожа", "")
    if re.search(r"шерст|мех|\bfur(?:ry)?\b|毛皮|体毛", skin, re.I):
        skip.update(("shave", "groom", "beard"))
    else:
        skip.add("coat")
    installed = {(h["when"], h.get("template")) for h in rows}
    return {
        key: (when, labels[key])
        for when, keys in zip(TIMES, TEMPLATES, strict=True)
        for key in keys
        if key not in skip and (when, key) not in installed and not matches(rows, when, labels[key])
    }


def at_home(hero, place):
    from .housing import another_home, contains
    from .wardrobe import HOME

    home = hero.get("home") or {}
    if another_home(hero, place):
        return False
    return bool(
        HOME.search(place) or contains(home, place)
        or not home.get("floor") and place in home.get("rooms", {})
    )


def expire(state, day):
    for hero in (state, *state.get("heroes", {}).values()):
        if hero.get("habits"):
            keep = [
                h for h in hero["habits"] if not h.get("until") or day <= h["until"]
            ]
            if len(keep) != len(hero["habits"]):
                hero["habits"] = [dict(h, index=i) for i, h in enumerate(keep)]


def _matches(who, met):
    def stem(value):
        first = value.split()[0].casefold().replace("ё", "е")
        return re.sub(r"(?<=[а-я]{3})(?:ом|ем|ой|ей|а|я|у|ю|е|ы|и)$", "", first)

    return bool(met and stem(who) == stem(met))


def run(state, *triggers, met="", labels=None):
    if not state.get("habits") or state.get("dead"):
        return []
    done = []
    for when in triggers:
        for habit in state["habits"]:
            if habit["when"] != when or not habit.get("on", True):
                continue
            who = habit.get("who", "")
            if who and not _matches(who, met):
                continue
            what = describe(habit, labels or {})
            action = what.strip().casefold()
            key = habit.get("template")
            if when == "дома" and state.get("pet") and (
                key == "pets" or action in {"покормить домашних животных", "feed the pets", "ペットに餌をやる", "喂宠物"}
            ):
                from . import pets

                if pets.at_home(state, state):
                    pets.feed(state["pet"], state["hour"] * 60 + state.get("minute", 0))
            if action in CLEAN or key == "clean":
                from .appearance import apply_style

                apply_style(state, "makeup", {"wash": True})
            elif key == "makeup":
                from .appearance import apply_style

                apply_style(state, "makeup", {"look": "дневной"})
            if daily.enabled(state, "needs"):
                if action in SHOWER or key == "shower":
                    daily.set_need(state, "гигиена", 100)
                elif action in MEAL or key == "breakfast":
                    daily.set_need(state, "голод", 5)
                elif key == "water":
                    daily.set_need(state, "жажда", 0)
            done.append(f"{what} ({who})" if who else what)
    return done
