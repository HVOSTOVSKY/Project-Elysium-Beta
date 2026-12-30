"""Transfer only carried party property, using the selected character and turn."""

import json

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import act, opened, view


@pytest.mark.parametrize(
    "lang,phrase",
    [
        ("en", "Give Kai: Gate key"),
        ("ru", "Передать Kai: Gate key"),
        ("ja", "Kaiに渡す：Gate key"),
        ("zh", "交给Kai：Gate key"),
    ],
)
def test_spoken_transfer_and_rewind(tmp_path, lang, phrase):
    with opened(tmp_path, lang) as gm:
        start(gm)
        gm.gm_thing("bay", "Gate key", kind="key", who="Iris")
        old = view(gm)
        result = json.loads(gm.play("bay", phrase, old["revision"], hero="Iris"))
        assert result.get("revision") == old["revision"] + 1, result.get("error")
        assert not view(gm)["bag"].get("Gate key")
        assert view(gm, "Kai")["bag"]["Gate key"] == 1
        assert "Kai" in result["last"] and "Gate key" in result["last"]
        assert (
            json.loads(gm.play("bay", phrase, old["revision"], hero="Iris"))["error"]
            == "stale"
        )
        gm.rewind("bay", result["revision"])
        assert view(gm)["bag"] == old["bag"]
        assert not view(gm, "Kai")["bag"].get("Gate key")


def test_addressed_panel_and_stale_recipient(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        item = "Key, A: 1"
        gm.gm_item("bay", item, "Kai")
        state = view(gm, "Kai")
        (who,) = state["handoff"]["recipients"]
        assert set(who) == {"name", "token"} and who["name"] == "Iris"
        info = {
            "hero": "Kai",
            "target": who["token"],
            "item": item,
            "revision": state["revision"],
        }
        for patch in [
            {"hero": ""},
            {"hero": "Iris"},
            {"revision": 0},
            {"item": "Key"},
            {"target": "Iris"},
        ]:
            with pytest.raises(ValueError):
                gm.panel_command("bay", "handoff_move", info | patch)
        command = gm.panel_command("bay", "handoff_move", info)
        act(gm, command, reject=True)
        act(gm, command, "Kai")
        assert view(gm)["bag"][item] == 1
        act(gm, command, "Kai", reject=True)


def test_mixed_list_rolls_back_if_last_stack_is_full(tmp_path):
    with opened(tmp_path, "ru") as gm:
        start(gm)
        gm.panel_action("bay", 1, "hero_add", {"name": "Катя"})
        for _ in range(8):
            gm.gm_item("bay", "Перо", "Катя")
        gm.gm_item("bay", "Перо", "Iris")
        gm.gm_item("bay", "Ключ", "Iris")
        before = view(gm), view(gm, "Катя")
        assert before[1]["bag"]["Перо"] == 8
        for phrase in [
            "Передать Кате: Ключ, Перо",
            "Передать Кате: Ключ, Ключ",
            "Передать Iris: Ключ",
        ]:
            assert json.loads(
                gm.play("bay", phrase, before[0]["revision"], hero="Iris")
            ).get("error")
            assert before == (view(gm), view(gm, "Катя"))
        gm.play("bay", "Передаю Кате: Ключ", before[0]["revision"], hero="Iris")
        assert view(gm, "Катя")["bag"]["Ключ"] == 1


def test_equipment_and_addressing_are_unambiguous(tmp_path):
    from plugins.gm import handoff, mailbox
    from plugins.gm.campaigns import advance

    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_thing("bay", "Gloves", slot="hands", who="Iris")
        gm.gm_item("bay", "Phone", "Iris")
        state = gm._read("bay")
        state["dirty"] = ["Gloves"]
        state["damage_by_item"] = {"Gloves": {"wear": 15, "wet_until": 400}}
        state["heroes"]["Kai"].update(player="Pilot", aka="Ray", device_lost=True)
        for bad in ["Don't give Kai: Phone", "Give Kai: Phone?", "“Give Kai: Phone”"]:
            assert not handoff.spoken(state, bad, {})
        for name in ("Pilot", "Ray", "Kai"):
            move = gm.local_command(state, f"Give {name}: Gloves, Phone")
            result = advance(state, move, gm.lines)
            target = result["heroes"]["Kai"]
            assert target["dirty"] == ["Gloves"] and not result["dirty"]
            assert target["damage_by_item"] == state["damage_by_item"]
            assert not result["damage_by_item"]
            assert mailbox.reachable(target, "phone") and not mailbox.reachable(result, "phone")
            assert result["history"][-1]["elapsed_minutes"] == 0
        state["aka"] = "Ray"
        assert gm.local_command(state, "Give Ray: Phone") == "handoff invalid"
        state["heroes"]["Kai"]["dead"] = True
        assert not handoff.available(state)
        with pytest.raises(ValueError):
            advance(state, move, gm.lines)


@pytest.mark.parametrize("player,hero,person,address", [
    ("Фёдор", "Кай", "Федор", "Федору"),
    ("Фёдор", "Кай", "Федор", "Фёдор"),
    ("Pilot", "Лена", "Лене", "Лене"),
    ("Pilot", "Лия", "Лия Ветрова", "Лии"),
    ("Pilot", "Лия Ветрова", "Лия", "Лия"),
])
def test_spoken_handoff_does_not_choose_between_shadowed_names(
    tmp_path, player, hero, person, address
):
    with opened(tmp_path, "ru") as gm:
        gm.gm_create("bay", "Port", "Find a pilot", "Iris", era="modern")
        gm.gm_hero("bay", player, hero)
        gm.gm_npc("bay", person)
        gm.gm_item("bay", "Компас", "Iris")
        before = gm._read("bay")
        result = json.loads(gm.play("bay", f"Передать {address}: Компас", before["turn"], hero="Iris"))
        assert result.get("error") == "illegal"
        assert gm._read("bay") == before
        state = view(gm)
        choice = next(c for c in state["handoff"]["recipients"] if c["name"] == hero)
        move = gm.panel_command("bay", "handoff_move", {
            "hero": "Iris", "target": choice["token"], "item": "Компас", "revision": state["revision"],
        })
        act(gm, move)
        assert view(gm, hero)["bag"]["Компас"] == 1
        assert not gm._read("bay")["npcs"][person].get("inventory")


def test_normalized_unambiguous_name_works_without_guessing_a_prefix(tmp_path):
    with opened(tmp_path, "ru") as gm:
        gm.gm_create("bay", "Port", "Find a pilot", "Iris", era="modern")
        gm.gm_hero("bay", "Pilot", "Фёдор")
        gm.gm_npc("bay", "Федотов")
        gm.gm_item("bay", "Компас", "Iris")
        old = view(gm)
        assert json.loads(gm.play("bay", "Передать Фед: Компас", old["revision"], hero="Iris")).get("error")
        assert view(gm) == old
        gm.play("bay", "Передать Федору: Компас", old["revision"], hero="Iris")
        assert view(gm, "Фёдор")["bag"].get("Компас") == 1
