"""Storytelling choices shared by the campaign wizard and the in-game controls."""

import re

METHODS = {
    "pace": (
        "Сцена и ответ",
        {
            "slow_scene": "Разворачивать сцену постепенно",
            "fast_cut": "Переходить между ключевыми событиями без пауз",
            "long_reply": "Развёрнутые ответы",
            "short_reply": "Короткие ответы",
            "cliffhanger": "Остановиться в момент выбора",
            "tension_hold": "Поддерживать напряжение, не раскрывая развязку",
        },
    ),
    "perspective": (
        "Точка зрения",
        {
            "five_senses": "Передавать ощущения через звук, запах, прикосновения и свет",
            "inner_voice": "Давать место размышлениям героя, оставляя выбор игроку",
            "quiet_moments": "Показывать тихие моменты между событиями",
            "npc_minds": "Показывать намерения знакомых через поступки",
            "cinematic": "Выстраивать сцену как последовательность кадров",
            "close_up": "Выделять жесты и мелкие детали",
            "dialogue_heavy": "Раскрывать события в диалогах",
            "real_clock": "Учитывать время суток и расписание",
            "body_realism": "Учитывать самочувствие и усталость",
        },
    ),
    "mood": (
        "Атмосфера",
        {
            "noir": "Мрачный тон и моральные компромиссы",
            "drama": "Конфликт интересов и невысказанные чувства",
            "melancholy": "Меланхоличная интонация",
            "cozy": "Уют и домашние мелочи",
            "lighthearted": "Добрый юмор",
            "awkward_fun": "Комические недоразумения",
            "tender_tone": "Мягкая интонация и забота",
        },
    ),
}

PROFILES = {
    "novel": (
        "Роман",
        "slow_scene long_reply five_senses inner_voice quiet_moments npc_minds",
    ),
    "cinema": ("Кино", "fast_cut cinematic close_up cliffhanger dialogue_heavy"),
    "thriller": ("Триллер", "fast_cut tension_hold cliffhanger npc_minds noir"),
    "drama": ("Драма", "dialogue_heavy npc_minds inner_voice drama melancholy"),
    "life": (
        "Жизнь",
        "real_clock body_realism five_senses quiet_moments cozy dialogue_heavy",
    ),
    "light": (
        "Лёгкость",
        "dialogue_heavy lighthearted awkward_fun short_reply fast_cut",
    ),
    "tender": (
        "Близко",
        "slow_scene close_up five_senses body_realism tender_tone tension_hold",
    ),
    "dark": ("Тьма", "slow_scene tension_hold noir body_realism melancholy"),
}

GROUPS = {
    "Жанр": "mystery crime expedition politics survival heist travel legends",
    "Мир": "storm siege plague hospital magic trade guild civic craft",
    "Сюжет": "debt friends betrayal recovery rescue explore",
}

CLOSED_CAST = re.compile(
    r"\b(?:одн[аи] (?:на|посреди|в|среди) |в одиночку\b|никого нет|ни души|"
    r"последн\w* (?:человек|выживш)|пуст\w+ (?:корабл|станци|лайнер|бункер)|"
    r"(?:всего|только) (?:\w+ ){0,2}(?:двое|трое|четверо|два|три|четыре) (?:человек|люд|жител)|"
    r"(?:никто|новые люди) (?:больше )?не (?:может|могут) (?:попасть|прийти)|"
    r"(?:last|sole|only) survivor|no one else|alone (?:on|in|aboard) |uninhabited\b)"
    r"|唯一的?幸存者|无人居住|孤身一人|最後の生存者|ただ一人|誰もいない",
    re.I,
)


EXCLUSIVE = (("slow_scene", "fast_cut"), ("long_reply", "short_reply", "brief"))


def normalize(keys):
    result = []
    for key in keys:
        for group in EXCLUSIVE:
            if key in group:
                result = [item for item in result if item not in group]
        if key not in result:
            result.append(key)
    return result


def themes(labels):
    return [
        {
            "title": title,
            "items": [{"key": k, "label": labels[k]} for k in keys.split()],
        }
        for title, keys in GROUPS.items()
    ]


def cast(ctx, s, count, direction):
    from .director import response

    fields = {"name": 40, "role": 80, "motive": 140, "bond": 80, "voice": 80}
    data = {k: s[k] for k in ("world", "premise", "era", "hero", "tone", "freeplay", "objective")}
    data["direction"] = direction
    data["facts"] = [v["note"] for v in s.get("notes", [])][:12]
    result = response(
        ctx,
        f"Create {count} different supporting characters at the starting location. "
        "Give each a short unique name, occupation, concrete goal, connection to the hero and speech pattern. "
        "Use the setting and era. Do not include the hero. Keep each field under ten words.",
        data,
        {
            f"{key}_{i}": size
            for i in range(1, count + 1)
            for key, size in fields.items()
        },
    )
    if not result:
        return None
    seen = {s["name"].casefold()}
    people = {}
    for i in range(1, count + 1):
        person = {key: result[f"{key}_{i}"] for key in fields}
        who = person.pop("name")
        if who.casefold() in seen or "|" in who or "," in who:
            return None
        seen.add(who.casefold())
        people[who] = {
            **person,
            "location": s["location"],
            "trust": 0,
            "introduced": True,
        }
    return people
