"""Keep public skill routing and the desktop turn feed focused on the request."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.agent.skills.library import Library
from modules.agent.skills.suggest import asks, build_hint, matches
from modules.communications.local_web.plugin import LocalWebPlugin
from modules.integrations.research.plugin import world_question

GUIDES = Library(Path(__file__).resolve().parents[1] / "bundled_skills")


def hint(text, *extra):
    names = ("image-prompting", "memory-hygiene", "elysium-craft", "gm-system-dev")
    return build_hint([*(GUIDES.find(name) for name in names), *extra], text, set())[1]


@pytest.mark.parametrize(
    "text",
    [
        "Он тогда так и не нарисовал эту небольшую модель.",
        "Как ты помнишь, мы давно вернулись домой.",
        "Элизиум появился прошлым летом.",
        "Правила в этом случае совершенно ни при чём.",
        "Любопытно, что там изображена именно ты.",
    ],
)
def test_chatter_gets_no_skill_hint(text):
    assert hint(text) == []


def test_prompt_body_is_not_the_task():
    quoted = [
        SimpleNamespace(name=w, tags=[w]) for w in ("composer", "secret", "testing")
    ]
    assert hint(
        "Нарисуй по этому промту: composer desk, secret garden, testing", *quoted
    ) == ["image-prompting"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Нарисуй вокзал на рассвете", "image-prompting"),
        ("нарисую попозже", "image-prompting"),
        ("что не так с картинкой", "image-prompting"),
        ("Запомни, что я люблю поезда", "memory-hygiene"),
        ("Попробуем ещё что-нибудь нарисовать вместе?", "image-prompting"),
    ],
)
def test_real_requests_still_hinted(text, expected):
    assert expected in hint(text)


def test_world_question_needs_a_question():
    for text in (
        "Уже сегодня воскресенье",
        "Сегодня не суббота",
        "Держу курс на магазин",
    ):
        assert not world_question(text)
    for text in (
        "Кто такой Леонардо да Винчи",
        "Что нового в Linux 7.3?",
        "Какой сегодня курс доллара?",
        "Вышла новая версия Krita?",
    ):
        assert world_question(text), text


def test_phrase_tag_does_not_shrink_to_its_first_word():
    assert not matches("Скажи, что вошло и почему.", ["почему ты"])
    assert matches("почему ты так ответила?", ["почему ты"]) == "почему ты"
    for text in ("почему не сработало сегодня", "почему не сработала кнопка"):
        assert matches(text, ["почему не сработало"]) == "почему не сработало"


def test_cheat_menu_request_is_not_debugging():
    subset = [GUIDES.find(n) for n in ("debugging", "shell-linux", "explaining")]
    message = "Разбери список команд игры и собери меню. Начни с gamesmith_unity_code. В конце скажи, что вошло и почему."
    assert asks(message)
    assert not build_hint(subset, message, set())[1]
    assert build_hint(subset, "разберись, почему падает сборка", set())[1] == [
        "debugging"
    ]
    assert build_hint(subset, "открой консоль и глянь journalctl", set())[1] == [
        "shell-linux"
    ]


def test_request_that_names_its_tool_gets_no_skill_hint():
    subset = [GUIDES.find(n) for n in ("debugging", "web-research", "code-reading")]
    assert not build_hint(
        subset,
        "Разбери код игры через gamesmith_unity_code и поищи в интернете описание",
        set(),
    )[1]
    assert build_hint(subset, "разберись, почему падает test_abilities", set())[1] == [
        "debugging"
    ]
    assert build_hint(subset, "поищи в интернете отзывы про ноутбук", set())[1] == [
        "web-research"
    ]


def test_feed_turn_shows_the_request_not_the_skill_hint():
    seen = []
    web = SimpleNamespace(feed=SimpleNamespace(add=lambda kind, **kw: seen.append(kw)))
    hint_text = "[похоже, сюда просятся навыки: " + "слово " * 40 + "]"
    for request in ("Разбери список полей", "[Служебно: дневник] Материал дня"):
        LocalWebPlugin._feed_turn_start(web, {"text": hint_text + "\n" + request})
        assert seen[-1]["about"] == request


def test_service_prompt_gets_no_skill_hint():
    skills = [GUIDES.find("ui-ux-design")]
    assert not build_hint(
        skills, "[Служебно: дневник. Напиши, что узнала про интерфейс.]", set()
    )[1]
    assert build_hint(skills, "сделай мне интерфейс для заметок", set())[1] == [
        "ui-ux-design"
    ]


@pytest.mark.parametrize(
    "locale,message",
    [
        ("ru", "Проверь мой код через code_review"),
        ("en", "Please use code_review to review my code"),
        ("zh", "请调用 code_review 检查代码"),
        ("ja", "code_review を使ってコードレビューをしてください"),
    ],
)
def test_explicit_tool_routing_in_each_locale(locale, message):
    from modules.agent.skills.suggest import explicit_route

    assert explicit_route(message)
    assert not explicit_route("Please use test_example.py to check a failing test")
