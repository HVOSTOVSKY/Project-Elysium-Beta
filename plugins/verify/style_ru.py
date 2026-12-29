"""Check Russian prose for repeated phrases, calques and gender agreement."""

import re
import sys

STAMPS = [
    "отличный вопрос",
    "конечно!",
    "надеюсь, это поможет",
    "если есть вопросы — обращайся",
    "как ии, я",
    "важно отметить, что",
    "давай погрузимся",
    "в заключение хочу сказать",
]
CALQUE = {
    "в конце дня": "в итоге / в конечном счёте",
    "это делает смысл": "это разумно / логично",
    "адресовать": "заняться проблемой / решить",
    "на ежедневной основе": "каждый день",
    "драматически выросло": "резко выросло",
    "критически важно": "очень важно",
    "выглядит как ошибка": "похоже на ошибку",
    "иметь опыт в": "разбираться в / уметь",
    "предоставить": "дать",
    "базироваться на": "основываться на / опираться на",
    "эвентуально": "в итоге / со временем",
}
NOUNISH = [
    "провести проверку",
    "осуществить запуск",
    "оказать помощь",
    "принять решение",
    "является причиной",
    "имеет место",
]
MALE = ["я сделал", "я нашёл", "я понял", "я был готов", "я уверен", "я рад", "я сам"]
NE_SLIT = ["незнаю", "небуду", "немгу", "немогу", "нехочу"]


def _contains(text: str, phrase: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) is not None


def lint(text: str) -> list[str]:
    flags = []
    low = text.lower()
    n = max(1, len(text) // 1000)
    dash = text.count("—")
    if dash > 2 * n:
        flags.append(f"тире: {dash} на {n} тыс. знаков (норма ≤ {2 * n})")
    for s in STAMPS:
        if _contains(low, s):
            flags.append(f"штамп сервиса: «{s}»")
    for c, fix in CALQUE.items():
        if _contains(low, c):
            flags.append(f"калька «{c}» → {fix}")
    for c in NOUNISH:
        if _contains(low, c):
            flags.append(f"существительное вместо глагола: «{c}»")
    for m in MALE:
        if _contains(low, m):
            flags.append(f"мужской род о себе: «{m}»")
    for m in NE_SLIT:
        if _contains(low, m):
            flags.append(f"«не» с глаголом слитно: «{m}»")
    heads = [
        re.sub(r"\W+", " ", s.lower().strip()).split()[:3]
        for s in re.split(r"(?<=[.!?])\s+", text)
    ]
    heads3 = [h for h in heads if len(h) == 3]
    seen: dict[str, int] = {}
    for h in heads3:
        key = " ".join(h)
        seen[key] = seen.get(key, 0) + 1
    for key, count in seen.items():
        if count > 1:
            flags.append(f"повтор начала ×{count}: «{key}»")
    return flags


if __name__ == "__main__":
    text = sys.stdin.read()
    if not text.strip():
        print("Передай текст для проверки через стандартный ввод.", file=sys.stderr)
        raise SystemExit(2)
    found = lint(text)
    print("ЧИСТО" if not found else "\n".join(found))
    raise SystemExit(1 if found else 0)
