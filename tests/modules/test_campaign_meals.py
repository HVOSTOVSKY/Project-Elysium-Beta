"""Meals are consequences of a resolved player turn, never arbitrary model edits."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture()
def gm(tmp_path):
    store = Store(tmp_path / "game.db")
    game = GameMaster()
    game.setup(SimpleNamespace(store=store, cfg=SimpleNamespace(locale="en"), llm=None))
    game.gm_create("port", "Bay", "Meet the pilot", "Iris")
    game.panel_action("port", 0, "edit", {"op": "need", "name": "голод", "value": 80})
    try:
        yield game
    finally:
        store.db.close()


def play(gm, message, story, hero="", before=None):
    def answer(messages, schema, **kwargs):
        if "verb" in schema["properties"]:
            return {"verb": "look", "argument": "-"}
        if before is not None:
            before.update(json.loads(gm.gm_state("port")))
        return {"narration": story}

    gm.ctx.llm = SimpleNamespace(chat_json=answer)
    rev = gm._read("port")["turn"]
    return json.loads(gm.play("port", message, rev, hero=hero))


@pytest.mark.parametrize(
    "lang,said,scene,amount",
    [
        ("en", "I have dinner.", "You finish dinner at the inn.", 45),
        ("en", "I eat a snack.", "Iris ate a snack.", 15),
        ("en", "I drink tea.", "You sip tea.", 5),
        ("ru", "Обедаю в кафе.", "Ты обедаешь у окна.", 45),
        ("ru", "Перекусываю.", "Iris перекусила в кафе.", 15),
        ("ru", "Я пью чай.", "Ты пьёшь чай у окна.", 5),
        ("ja", "夕食を食べる。", "あなたは夕食を食べた。", 45),
        ("ja", "おやつを食べます。", "Irisはおやつを食べました。", 15),
        ("ja", "お茶を飲む。", "お茶を飲んだ。", 5),
        ("zh", "我吃晚饭。", "你吃完了晚饭。", 45),
        ("zh", "我吃点心。", "Iris吃了点心。", 15),
        ("zh", "我喝茶。", "你喝了一杯茶。", 5),
    ],
)
def test_spoken_meal_only_changes_hunger(gm, lang, said, scene, amount):
    reader = GameMaster()
    reader.setup(SimpleNamespace(store=gm.ctx.store, cfg=SimpleNamespace(locale=lang)))
    plain = {}
    result = play(reader, said, scene, before=plain)
    assert plain["scene_retry"]
    value = plain["needs"]["голод"] - amount
    assert result["needs"] == {**plain["needs"], "голод": value}
    assert result["hunger"] == value // 20
    assert result["bag"] == plain["bag"] and result["coins"] == plain["coins"]
    assert result["chronicle"][-1] == f'Iris · {reader.lines["need_labels"]["голод"]} −{amount}'


@pytest.mark.parametrize(
    "said,scene",
    [
        ("I eat dinner.", "You sip tea."),
        ("I drink tea.", "You ate dinner."),
        ("I eat dinner.", "You ate dinner yesterday."),
        ("I eat dinner.", "You eat dinner tomorrow."),
        ("Ты обедаешь.", "Ты обедаешь."),
        ("Обедаю.", "Обедает повар."),
        ("Обедаю.", "Ты обедаешь завтра."),
        ("I have dinner.", "The cook ate dinner. You watch."),
        ("I have dinner.", "You could eat dinner."),
        ("I have dinner.", "You eat dinner?"),
        ("I have dinner.", 'The cook asks, "You eat dinner."'),
        ("I have dinner.", "Nothing happens.\nChoices: You eat dinner."),
        ("I don't eat dinner.", "You eat dinner."),
        ("Обедаю.", "Ты так и не поела."),
        ("Обедаю.", "Ты обедаешь?"),
        ("Обедаю.", "Варианты:\nТы обедаешь."),
        ("Я не обедаю.", "Ты обедаешь."),
        ("我吃晚饭。", "你没有吃晚饭。"),
        ("我吃晚饭。", "你吃晚饭了吗？"),
        ("夕食を食べる。", "夕食を食べなかった。"),
        ("夕食を食べる。", "夕食を食べたら、出発しよう。"),
    ],
)
def test_no_credit_for_choices_or_unconfirmed_intent(gm, said, scene):
    assert play(gm, said, scene)["needs"]["голод"] >= 80


def test_meal_on_retry_is_atomic_and_undoable_for_the_acting_hero(gm):
    gm.gm_hero("port", "two", "Kai")
    gm.panel_action("port", 2, "edit", {"op": "need", "name": "голод", "value": 22, "hero": "Kai"})
    interrupted = json.loads(gm._resolve_turn("port", "look", 3, player_text="I eat dinner.", hero="Kai"))
    assert interrupted["scene_retry"]
    gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "Kai ate dinner. Kai ate dinner."})
    result = json.loads(gm.retry_narration("port", 4))
    assert result["needs"] == interrupted["needs"]
    assert result["heroes"]["Kai"]["needs"]["голод"] == 0
    assert result["chronicle"].count(f'Kai · Hunger −{interrupted["heroes"]["Kai"]["needs"]["голод"]}') == 1
    assert json.loads(gm.retry_narration("port", 4)) == {"error": "stale"}
    gm.rewind("port", 4)
    original = json.loads(gm.gm_state("port"))
    assert original["heroes"]["Kai"]["needs"]["голод"] == 22
    assert "Kai · Hunger" not in str(original["chronicle"])


def test_disabled_needs_ignore_a_meal(gm):
    gm.panel_action("port", 1, "system_toggle", {"name": "needs"})
    assert play(gm, "I eat dinner.", "You ate dinner.")["needs"]["голод"] == 80


def crew(gm):
    gm.gm_hero("port", "two", "Kai")
    gm.gm_hero("port", "three", "Ira")
    for revision, hero in enumerate(["Kai", "Ira"], 3):
        gm.panel_action(
            "port", revision, "edit",
            {"op": "need", "name": "голод", "value": 67, "hero": hero},
        )


def reductions(before, after):
    def hunger(s):
        return {
            **{n: h["needs"]["голод"] for n, h in s["heroes"].items()},
            s["name"]: s["needs"]["голод"],
        }
    new = hunger(after)
    return {key: value - new[key] for key, value in hunger(before).items()}


@pytest.mark.parametrize(
    "message,scene",
    [
        ("Kai and I have dinner.", "You and Kai finish dinner. Ira is still working."),
        ("Мы с Kai ужинаем.", "Вы с Kai поужинали. Ira читает книгу."),
        ("私はKaiと夕食を食べる。", "あなたとKaiは夕食を食べました。Iraは読書中。"),
        ("我和Kai吃晚饭。", "你和Kai吃完了晚饭。Ira在看书。"),
        ("Iris and Kai eat dinner.", "Iris ate dinner. Kai ate dinner. Kai ate dinner."),
    ],
)
def test_shared_dinner_requires_named_participants(gm, message, scene):
    crew(gm)
    before = {}
    after = play(gm, message, scene, before=before)
    assert reductions(before, after) == {"Iris": 45, "Kai": 45, "Ira": 0}
    assert after["chronicle"].count("Kai · Hunger −45") == 1
    assert after["chronicle"].count("Iris · Hunger −45") == 1
    gm.rewind("port", after["revision"])
    assert gm._read("port")["heroes"]["Kai"]["needs"]["голод"] == 67


@pytest.mark.parametrize(
    "message,scene,expected",
    [
        ("I eat a snack. Iris drinks tea.", "Kai ate a snack. Iris drank tea.", (15, 5)),
        ("I eat a snack. Iris drinks tea.", "Kai drank tea. Iris ate a snack.", (0, 0)),
        ("I eat dinner.", "Kai and Iris ate dinner.", (45, 0)),
        ("I eat dinner.", "Iris ate dinner. Kai watches.", (0, 0)),
        ("Iris and I eat dinner.", "Kai ate dinner. Iris did not eat dinner.", (45, 0)),
        ("Iris eats dinner.", "Iris ate dinner.", (0, 0)),
        ("I eat dinner.", "Kai ate dinner. Choices: Iris eats dinner.", (45, 0)),
        ("I eat dinner.", "Kai watches. Iris and Ira eat dinner.", (0, 0)),
        ("I eat dinner.", "Kai would have dinner if the cafe opened.", (0, 0)),
    ],
)
def test_meals_do_not_transfer_between_heroes(gm, message, scene, expected):
    crew(gm)
    before = {}
    after = play(gm, message, scene, hero="Kai", before=before)
    assert reductions(before, after) == {"Iris": expected[1], "Kai": expected[0], "Ira": 0}


def test_group_meal_does_not_decide_another_players_action(gm):
    crew(gm)
    gm.gm_mode("port", "group")
    before = {}
    after = play(gm, "Kai and I eat dinner.", "Kai and Iris ate dinner.", before=before)
    assert reductions(before, after) == {"Iris": 45, "Kai": 0, "Ira": 0}


@pytest.mark.parametrize(
    "message,scene",
    [
        ("I have dinner at the inn.", "You eat dinner at the inn."),
        ("Ужинаю в кафе.", "Ты ужинаешь в кафе."),
        ("夕食を食べる。", "あなたは夕食を食べました。"),
        ("我吃晚饭。", "你吃完了晚饭。"),
    ],
)
@pytest.mark.parametrize("has_food", [True, False])
def test_classifier_cannot_spend_inventory_on_a_dinner(gm, message, scene, has_food):
    crew(gm)
    hero = "Iris" if has_food else "Kai"
    before = json.loads(gm.actor_state("port", hero))
    assert bool(before["bag"].get("ration")) is has_food
    calls = []

    def answer(messages, schema, **kwargs):
        calls.append(schema["required"])
        if "verb" in schema["properties"]:
            return {"verb": "eat", "argument": "-"}
        return {"narration": scene}

    gm.ctx.llm = SimpleNamespace(chat_json=answer)
    result = json.loads(gm.play("port", message, before["revision"], hero=hero))
    assert "error" not in result and len(calls) == 2
    after = json.loads(gm.actor_state("port", hero))
    assert after["bag"] == before["bag"] and after["coins"] == before["coins"]
    assert after["history"][-1]["elapsed_minutes"] == 25
    assert after["needs"]["голод"] == before["needs"]["голод"] + 1 - 45


def test_unresolved_meal_is_not_consumed_before_narration(gm):
    before = gm._read("port")

    def answer(messages, schema, **kwargs):
        return {"verb": "eat", "argument": "-"} if "verb" in schema["properties"] else None

    gm.ctx.llm = SimpleNamespace(chat_json=answer)
    pending = json.loads(gm.play("port", "I eat dinner.", 1))
    assert pending["bag"] == before["bag"] and pending["needs"]["голод"] >= 80
    assert pending["scene_retry"]
    gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "You do not eat dinner."})
    after = json.loads(gm.retry_narration("port", 2))
    assert after["bag"] == before["bag"] and after["needs"] == pending["needs"]
    assert after["revision"] == 2 and not after.get("scene_retry")
