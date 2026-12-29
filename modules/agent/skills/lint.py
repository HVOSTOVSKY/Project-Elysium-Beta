"""Identify issues that could prevent the model from using a skill."""

from __future__ import annotations

import re

from .library import NAME_RX, STAGES, TOKENS_ADVICE, Skill, contract_of

ERROR, ADVICE = "ошибка", "совет"

TRIGGER = re.compile(r"\b(use this guide|when |load |груз|когда|если|при\s|перед\s|для\s)", re.I)

def lint(skill: Skill, known_tools: set[str] | None = None,
         known_skills: set[str] | None = None) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []

    def add(level: str, text: str) -> None:
        issues.append((level, text))

    if not skill.description:
        add(ERROR, "нет описания: указатель покажет пустую строку, и навык "
                   "не выберут никогда")
    elif len(skill.description) < 40:
        add(ADVICE, "описание короче 40 знаков — по нему трудно понять, "
                    "подходит ли навык к задаче")
    if skill.description and not TRIGGER.search(skill.description):
        add(ADVICE, "в описании не сказано, КОГДА грузить («Грузи, когда…»): "
                    "модель узнает о навыке, но не поймёт, что пора")
    if skill.stage not in STAGES:
        add(ERROR, f"неизвестная ступень «{skill.stage}»")
    if not skill.tags:
        add(ADVICE, "нет тегов — подсказчик не сможет предложить навык "
                    "по словам задачи")
    words = len(skill.body.split())
    if words < 60:
        add(ADVICE, f"тело в {words} слов — это заметка, а не навык")
    if skill.tokens > TOKENS_ADVICE:
        add(ADVICE, f"≈{skill.tokens} токенов: маленькая модель дочитывает "
                    "такое хуже. Вынеси справочное в файлы рядом и сошлись "
                    "на них, или раздели навык")
    if not contract_of(skill.body):
        add(ADVICE, "не из чего собрать короткий контракт (строки с «не», "
                    "«обязательно», «всегда», «проверь», «1.»): маленькая "
                    "модель потеряет обязательное в prose")
    if known_tools is not None:
        missing = [t for t in skill.tools if t not in known_tools]
        if missing:
            add(ERROR, "велит позвать то, чего нет среди инструментов: "
                       + ", ".join(missing))
    if known_skills is not None:
        missing = [r for r in skill.requires if r.lower() not in known_skills]
        if missing:
            add(ADVICE, "ссылается на навыки, которых нет: " + ", ".join(missing))
    if skill.name != skill.folder.name:
        add(ADVICE, f"имя «{skill.name}» не совпадает с каталогом "
                    f"«{skill.folder.name}» — искать его будут по имени, "
                    "а править по каталогу")
    if not NAME_RX.match(skill.name):
        add(ADVICE, "имя не латиницей через дефис — навык не найдётся, если "
                    "модель наберёт его с ошибкой раскладки")
    return issues

def report(skill: Skill, issues: list[tuple[str, str]]) -> str:
    if not issues:
        return f"{skill.name}: замечаний нет"
    lines = [f"{skill.name}:"]
    for level, text in sorted(issues, key=lambda i: i[0] != ERROR):
        lines.append(f"  {'✗' if level == ERROR else '·'} {level}: {text}")
    return "\n".join(lines)
