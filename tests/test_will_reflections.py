"""A diary paragraph, an intention and a lasting disposition have separate roles."""

import pytest

from plugins.will.diary import parse, trait_of

BODY = "Сегодня оставила первый дубль. В нём слышно дыхание перед припевом."
PLAN = "сравнить дубли"
VIEW = "Я предпочитаю живые записи"


@pytest.mark.parametrize("separator", ["\n", "\r\n", "\n\n"])
@pytest.mark.parametrize("empty", ["Во мне:", "Во мне —", "**Во мне**:", "Во мне:  "])
def test_empty_trait_cannot_absorb_a_plan(empty, separator):
    answer = separator.join([BODY, empty, "Завтра хочу: " + PLAN])
    assert trait_of(answer) == ""
    assert parse(answer) == (BODY, [PLAN])


@pytest.mark.parametrize("empty", ["Завтра хочу:", "**Завтра хочу:**", "Завтра хочу —"])
def test_empty_plan_cannot_promote_diary_prose(empty):
    answer = f"{empty}\n{BODY}\nВо мне: {VIEW}."
    assert parse(answer) == (BODY, [])
    assert trait_of(answer) == VIEW


@pytest.mark.parametrize("label", ["Во мне:", "Завтра хочу:"])
def test_empty_label_does_not_consume_following_paragraph(label):
    text = f"{BODY}\n{label}\n\nЭтот абзац остаётся в дневнике."
    body, wants = parse(text)
    assert body.splitlines()[0] == BODY
    assert body.splitlines()[-1] == "Этот абзац остаётся в дневнике."
    assert not wants and not trait_of(text)


@pytest.mark.parametrize("template", ["{}:", "**{}**:", "**{}:**", "- **{}:**", "* {} —"])
def test_formatted_labels_and_two_intentions(template):
    plans = template.format("Завтра хочу") + " " + PLAN + "; записать вокал; пересвести припев"
    trait = template.format("Во мне") + " " + VIEW + "."
    answer = "\n".join([BODY, plans, trait])
    assert parse(answer) == (BODY, [PLAN, "записать вокал"])
    assert trait_of(answer) == VIEW


@pytest.mark.parametrize("absent", ["Нет.", "НИЧЕГО", "—", "**—**", "–", "  "])
def test_placeholders_are_not_observations(absent):
    assert not trait_of("Во мне: " + absent)


def test_conflicting_fields_cannot_establish_a_trait():
    answer = BODY + "\nВо мне: " + VIEW + ".\nВо мне: Я не предпочитаю живые записи."
    assert trait_of(answer) == ""
    assert parse(answer) == (BODY, [])


def test_repeated_intentions_do_not_create_identical_tasks():
    answer = f"{BODY}\nЗавтра хочу: {PLAN}.\nЗавтра хочу: {PLAN}; записать вокал."
    assert parse(answer) == (BODY, [PLAN, "записать вокал"])


def test_quote_and_emphasis_in_prose_are_not_fields():
    answer = 'Я написала «Во мне: —».\n\n**Завтра хочу** послушать это снова.'
    assert parse(answer) == (answer, [])
    assert trait_of(answer) == ""
