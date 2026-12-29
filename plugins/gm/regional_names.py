"""Stable contact names selected from the setting, independently of the UI language."""

import re
from itertools import islice
from zlib import crc32

from . import economy
from .knowledge import roster_key

POOLS = {
    "RUB": "Соколов Орлов Кузнецов Белов Морозов Лебедев Новиков Ершов Громов Савельев",
    "UAH": "Шевченко Коваленко Бондар Мельник Ткаченко",
    "KZT": "Нурланов Касымов Абдуллин Сагындыков",
    "USD": "Миллер Салливан Купер Донован Брукс Уолш Фостер Рид Хейс Прайс",
    "GBP": "Уитакер Грант Беннетт Кларк Хьюз",
    "EUR": "Вебер Росси Дюбуа Ковальский Линдквист",
    "KRW": "Ким Пак Ли Чон Чой",
    "JPY": "Сато Сузуки Танака Ватанабэ Ито",
    "CNY": "Ван Ли Чжан Чэнь Лю",
    "INR": "Шарма Патель Сингх Верма",
    "THB": "",
    "TRY": "Йылмаз Демир Кая Айдын",
    "AED": "Аль-Хашими Мансур Рахман",
    "CHF": "Майер Келлер Бруннер",
    "MXN": "Эрнандес Лопес Рамирес",
    "BRL": "Силва Оливейра Сантос",
}
_SINGLE = re.compile(
    r"без\s+фамили|фамили\w*\s+нет|нет\s+фамили|только\s+имена|одни\s+имена|клички|(?:first|given) names only|no (?:sur|family )names|姓なし|名前だけ|只有名字|没有姓氏",
    re.I,
)
_FAMILY = re.compile(
    r"фамили|по\s+отчеству|благородн\w+\s+род|дом\s+[а-яё]|surnames?|family names?|苗字|姓氏",
    re.I,
)
_CREATURES = re.compile(r"\bантро\w*|\banthro\w*|獣人|兽人", re.I)
_ROLE = re.compile(
    r"(?:незнаком(?:ец|ка)|незнакомы[йе]|страж(?:ник)?|прохож(?:ий|ая)|продав(?:ец|щица)|охранник|доктор|врач|капитан|водитель|гость|сосед(?:ка)?|путник|бариста|бармен|король|королева|принц(?:есса)?|рыцарь|слуга|пират|носильщик|матрос|моряк|кузнец|странник|рыбак|проводник|трактирщик|солдат|привратник|девушка|юноша|мужчина|женщина|официант(?:ка)?|кондуктор|клиент|гид|кассир|курьер|мастер|учитель(?:ница)?|свидетель|враг|торговец|хозя(?:ин|йка)|начальник|офицер|полицейский)",
    re.I,
)
_PET = re.compile(
    r"\b(?:кот|кошка|котенок|пес|собака|щенок|лошадь|попугай|питомец|хомяк|кролик|птица|волк|лиса|dog|cat|pet|kitten|puppy)\b",
    re.I,
)


_REFERENT = re.compile(
    r"\b(?:(?P<f>девушк|женщин|госпож|хозяйк|бабушк|мать|мама|сестр|дочь|дочк|медсестр|официантк|владелиц|продавщиц|учительниц|жена|подруг|woman\b|sister\b|mother\b)|"
    r"мужчин|парень|господин|хозяин|дед|отец|папа|брат|сын|дядя|муж\b|юноша|друг\b|man\b|brother\b|father\b)",
    re.I,
)


def role_name(name):
    return bool(_ROLE.fullmatch(name)) or name.casefold() in {
        "bartender", "sailor", "innkeeper", "traveler", "guard", "stranger", "traveller", "merchant", "courier", "waiter", "driver",
        "見知らぬ人", "陌生人", "旅客", "商人", "酒保", "衛兵", "店員", "旅人", "配達員", "警卫", "店员", "快递员",
    }


def setting(state):
    return " ".join(state.get(k, "") for k in ("world", "premise", "title"))


def expected(party):
    text = setting(party.state)
    if _SINGLE.search(text):
        return False
    if _FAMILY.search(text):
        return True
    return not _CREATURES.search(text) and party.era() in {
        "современность",
        "будущее",
        "старина",
    }


def family_first(state):
    return region(state, local=False) in {"CNY", "KRW"}


def region(state, *, local=True):
    for field in ((state.get("location", "") if local else ""), setting(state)):
        for unit, pattern in economy.LOCATION:
            if pattern.search(field):
                return unit
    money = state.get("economy", {})
    return "" if money.get("provisional") else money.get("unit", "")


def give(party):
    from . import surnames

    state = party.state
    if not state["npcs"] or not expected(party):
        return
    area = region(state)
    pool = POOLS.get(area, POOLS["RUB"]).split()
    if not pool:
        return
    assigned = 0
    for who, npc in islice(reversed(state["npcs"].items()), 40):
        if not re.fullmatch("[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?", who) or _ROLE.fullmatch(
            who
        ):
            continue
        if npc.get("details", {}).get("полное_имя") or _PET.search(
            roster_key(" ".join([who, npc.get("role", ""), npc.get("bond", "")]))
        ):
            continue
        last = pool[crc32(who.encode()) % len(pool)]
        if area in ("RUB", "KZT", "EUR", "UAH") or area not in POOLS:
            role = _REFERENT.search(npc.get("role", ""))
            female = bool(role["f"]) if role else surnames.feminine({"name": who})
            last = surnames.adapt(last, female)
        try:
            surnames.contact(state, who, last)
        except ValueError:
            continue
        assigned += 1
        if assigned == 3:
            break
