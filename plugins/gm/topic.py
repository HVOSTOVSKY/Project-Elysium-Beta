"""One optional public story theme at a time, decided by the players."""

import re

_SIGNALS = {
    "storm": r"\b(?:бур[яию]|наводнени\w*|storm|flood)\b|洪水|暴風雨|风暴",
    "siege": r"\b(?:осад[аеуыой]+|siege|besieged)\b|攻城|包囲戦|围城",
    "plague": r"\b(?:эпидеми\w*|epidemic|plague)\b|疫病|流行病|疫情",
    "crime": r"\b(?:криминал\w*|преступлени\w*|crime)\b|犯罪",
    "politics": r"\b(?:политик[аиуе]|фракци\w*|politics|factions)\b|政争|派閥|派系|政治",
    "expedition": r"\b(?:экспедици\w*|expedition)\b|遠征|探検隊|远征|探险队",
    "trade": r"\b(?:торговл\w*|торговый путь|trading|trade)\b|貿易|交易|贸易",
    "debt": r"\b(?:долги|долгов\w*|debts?)\b|借金|债务",
    "hospital": r"\b(?:госпитал\w*|больниц\w*|hospital)\b|病院|医院",
    "magic": r"\b(?:маги[яиюей]+|колдовств\w*|magic|sorcery)\b|魔法",
    "mystery": r"\b(?:детектив\w*|расследовани\w*|mystery|detective)\b|探偵|推理|侦探",
    "friends": r"\b(?:дружб\w*|friendship)\b|友情|友谊",
    "betrayal": r"\b(?:предательств\w*|betrayal)\b|裏切り|背叛",
    "recovery": r"\b(?:выздоровлени\w*|реабилитаци\w*|recovery)\b|リハビリ|康复",
    "survival": r"\b(?:выживани\w*|survival)\b|サバイバル|求生",
    "guild": r"\b(?:гильди\w*|guilds?)\b|ギルド|公会",
    "rescue": r"\b(?:спасательн\w* операци\w*|спасени\w*|rescue)\b|救出|救援",
    "travel": r"\b(?:путешестви\w*|дальн\w* дорог\w*|journey|road trip)\b|旅路|旅行",
    "heist": r"\b(?:ограблени\w*|heist|robbery)\b|強盗|抢劫",
    "civic": r"\b(?:городск\w* жизн\w*|city life)\b|都会生活|城市生活",
    "craft": r"\b(?:ремесл\w*|craftsmanship|crafting)\b|工芸|手工艺",
    "legends": r"\b(?:легенд[ауыойе]+|legends?)\b|伝説|传说",
    "explore": r"\b(?:исследовани\w* мира|exploration)\b|世界探索|探索世界",
}
_PATTERNS = {k: re.compile(v, re.I) for k, v in _SIGNALS.items()}
_NEGATION = re.compile(
    r"\b(?:не|нет|без|никак\w*|исключ\w*|no|not|never|without|avoid|exclude)\b|n['’]t\b|ない|なし|禁止|排除|没有|不要|不含|无|[?？]",
    re.I,
)


def pending(s):
    if (
        s.get("mode") != "open"
        or s.get("ended")
        or s.get("awaiting_hero")
        or s.get("scene_retry")
        or s.get("pending_scene")
        or s.get("initiative")
    ):
        return ""
    excluded = set(s.get("themes", [])) | set(s.get("skipped_topics", []))
    sources = [s.get("premise", ""), s["world"]]
    sources.extend(
        n["note"]
        for n in s.get("notes", [])
        if n.get("status", "confirmed") == "confirmed"
    )
    for row in s.get("history", [])[-4:]:
        if not row["action"].startswith(("gm_", "panel_", "_")):
            sources.extend((row["action"], row["text"]))
    matches = []
    for source in sources:
        for line in re.findall(r"[^.!?。！？\n]+[?？]?", source):
            negative = _NEGATION.search(line)
            for k, pattern in _PATTERNS.items():
                if k not in excluded and pattern.search(line):
                    if negative:
                        excluded.add(k)
                    else:
                        matches.append(k)
    return next((k for k in reversed(matches) if k not in excluded), "")


def offer(s, lines):
    key = pending(s)
    if not key:
        return {}
    label = lines["topics"][key]
    ui = lines["recovery"]
    return {
        "theme_offer": {
            "key": key,
            "label": label,
            "question": ui["question"].format(label=label),
            "about": ui["about"],
            "title": ui["offer"],
            "yes": ui["yes"],
            "no": ui["no"],
        }
    }


def skip(s, key):
    skipped = s.setdefault("skipped_topics", [])
    if key not in skipped:
        skipped.append(key)


def answer(s, data, lines):
    key = pending(s)
    yes = data.get("yes")
    if not key or data.get("value") != key or type(yes) is not int or yes not in (0, 1):
        raise ValueError("invalid theme answer")
    if yes:
        s.setdefault("themes", []).append(key)
    else:
        skip(s, key)
    return lines["recovery"]["accepted" if yes else "declined"].format(
        label=lines["topics"][key]
    )
