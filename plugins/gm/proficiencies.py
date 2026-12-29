"""Shared skill names for the party sheet, legacy imports and checks."""

GROUPS = {
    "тело": (
        "атлетика|атлетизм|athletics|田径|陸上",
        "сила|strength|力量|筋力",
        "борьба|wrestling|摔跤|レスリング",
        "выносливость|выживание|endurance|耐力|持久力",
    ),
    "ловкость": (
        "танец|dance|舞蹈|ダンス",
        "каблуки|heels|高跟鞋|ヒール",
        "скрытность|незаметность|скрытность и тень|stealth|潜行|隠密",
        "воровство|ловкость рук|sleight of hand|巧手|手先の器用さ",
        "увёртливость|уклонение|акробатика|evasion|闪避|回避",
        "вождение|driving|驾驶|運転",
        "верховая езда|верховая|езда верхом|riding|骑术|乗馬",
        "стрельба|marksmanship|射击|射撃",
        "рисование|drawing|绘画|絵画",
        "шитьё|sewing|缝纫|裁縫",
    ),
    "ум": (
        "макияж|makeup|化妆|化粧",
        "готовка|кулинария|cooking|烹饪|料理",
        "внимательность|внимание|наблюдательность|восприятие|perception|感知|知覚",
        "техника|engineering|工程技术|工学",
        "смекалка|ingenuity|机智|機転",
        "медицина|лечение|первая помощь|medicine|医学|医療",
        "видеоигры|video games|电子游戏|ゲーム",
        "магия|колдовство|чародейство|волшебство|magic|魔法",
    ),
    "дух": (
        "манеры|etiquette|礼仪|礼儀",
        "убеждение|дипломатия|красноречие|харизма|persuasion|说服|説得",
        "обман|блеф|ложь|deception|欺骗|欺瞞",
        "запугивание|угрозы|intimidation|威吓|威圧",
        "уборка|cleaning|清洁|掃除",
        "пение|вокал|singing|歌唱",
        "музыка|игра на лютне|игра на инструменте|музицирование|music|音乐|音楽",
    ),
}


def key(value):
    return value.strip().casefold().replace("ё", "е")


CATALOG = {
    key(alias): (row.partition("|")[0], trait)
    for trait, rows in GROUPS.items()
    for row in rows
    for alias in row.split("|")
}


def lookup(skills, value):
    normalized = key(value)
    for label, spec in skills.items():
        if key(label) == normalized:
            return label, spec["trait"]
    return CATALOG.get(normalized, (value.strip(), None))


def level_for(skills, levels, label):
    return max(
        (v for k, v in levels.items() if lookup(skills, k)[0] == label),
        default=0,
    )
