"""Resume a reviewed classic journal and its shared world in a fresh profile."""

from copy import deepcopy

import pytest
from test_campaign_employment import act, legacy, opened, view

from plugins.gm import conflicts, factions, quests
from plugins.gm.campaigns import Party
from tools.import_campaign import transfer


def journal():
    party = Party({"ledger": {"ходов": 42}, "hour": 23, "minute": 50})
    for operation in [
        "Beacon | Repair the light | Find the lamp; Climb the tower; Test",
        "шаг Beacon",
        "поручить Beacon | Kai",
        "Old map | Survey | Visit",
        "+ Old map",
    ]:
        assert quests.record(party, operation)
    for operation in [
        "Guild | Sailors | Protect harbour",
        "Watch",
        "союз|Guild|Watch",
        "отношение|Guild|+20",
        "событие|Guild|15|Vote|влияние:+30|отношение:-5",
    ]:
        assert factions.record(party, operation)
    assert conflicts.record(party, "начать | Debate | Save the ferry | Council")
    assert conflicts.record(party, "шаг | частичный успех | A second vote")
    world = party.world()
    world["фракции_ранги"] = {"Guild": {"Kai": {"ранг": 1, "заслуг": 5}}}
    return world


def prepare(tmp_path, world):
    return legacy(tmp_path, [], other=[], world=world, minute=1430)


def test_private_fields_and_history_are_filtered_by_default(tmp_path):
    src = prepare(tmp_path, journal())
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        state = view(gm)
        assert not state["quests"] and not state["conflict"] and not state["groups"]


def test_resume_shared_story_after_midnight_and_rewind(tmp_path):
    world = journal()
    world["private"] = "omitted"
    for row in (
        world[quests.KEY][0],
        world[conflicts.KEY],
        world[factions.KEY]["Guild"],
        world["фракции_ранги"]["Guild"]["Kai"],
        world["события_фракций"][0],
    ):
        row["unexpected"] = "omitted"
    source = prepare(tmp_path, world)
    raw = source.read_bytes()
    target = tmp_path / "game.db"
    preview = transfer(source, target, "p", "bay", with_story=True)
    assert not target.exists() and "Beacon" not in str(preview)
    assert preview["quests"] == 2 and preview["active_quests"] == 1
    assert preview["factions"] == 2 and preview["memberships"] == 1
    assert preview["faction_events"] == 1 and preview["conflicts"] == 1
    assert transfer(
        source, target, "p", "bay", apply=True, with_story=True
    ) == preview | {"applied": True}
    assert source.read_bytes() == raw
    with opened(tmp_path) as gm:
        state = view(gm)
        assert "omitted" not in str(gm._read("bay"))
        assert state["quests"][0]["этапы"][1]["поручено"] == "Kai"
        assert state["quests"][1]["статус"] == "завершено"
        assert state["conflict"]["прогресс"] == 12
        assert state["groups"]["Watch"]["союзы"] == ["Guild"]
        assert act(gm, "wait 14m")["groups"]["Guild"]["влияние"] == 50
    with opened(tmp_path) as gm:
        after = act(gm, "wait 1m")
        assert after["groups"]["Guild"]["влияние"] == 80
        assert after["groups"]["Guild"]["отношение"] == 15
        gm.rewind("bay", after["revision"])
        assert view(gm)["groups"]["Guild"]["влияние"] == 50
        assert act(gm, "wait 5m")["groups"]["Guild"]["влияние"] == 80
        assert act(gm, "wait 20m")["groups"]["Guild"]["влияние"] == 80
        assert (
            act(gm, "quest шаг Beacon")["quests"][0]["этапы"][2]["статус"] == "текущий"
        )
        assert act(gm, "conflict шаг | успех")["conflict"]["прогресс"] == 37
        assert act(gm, "quest + Beacon")["quests"][0]["статус"] == "завершено"


@pytest.mark.parametrize(
    "fault",
    [
        "score",
        "target",
        "rank",
        "duplicate",
        "status",
        "hidden",
        "label",
        "effect",
        "conflict",
    ],
)
def test_bad_story_fails_before_destination_is_created(tmp_path, fault):
    world = journal()
    if fault == "score":
        world[factions.KEY]["Guild"]["отношение"] = True
    if fault == "target":
        world["события_фракций"][0]["фракция"] = "Lost"
    if fault == "rank":
        world["фракции_ранги"]["Guild"]["Kai"]["ранг"] = 5
    if fault == "duplicate":
        world[quests.KEY][1]["id"] = world[quests.KEY][0]["id"]
    if fault == "status":
        world[quests.KEY][0]["этапы"][2]["статус"] = "текущий"
    if fault == "hidden":
        world[quests.KEY][0]["название"] = "Camp\nName"
    if fault == "label":
        world[quests.KEY][0]["название"] = "Step | Entry"
    if fault == "effect":
        world["события_фракций"][0]["эффекты"]["влияние"] = "other"
    if fault == "conflict":
        world[conflicts.KEY]["прогресс"] = 101
    src = prepare(tmp_path, world)
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True, with_story=True)
    assert not dest.exists()


def test_quest_concurrent_additions_cannot_share_ids():
    party = Party({"ledger": {}, "hour": 1, "minute": 0})
    stale = quests.items(party)
    assert quests.record(party, "Old quay")
    duplicate = deepcopy(quests.items(party)[0])
    duplicate["название"] = "New quay"
    stale.append(duplicate)
    assert not quests._save(party, stale)
    assert [x["название"] for x in quests.items(party)] == ["Old quay"]
    rows = quests.items(party)
    rows.append(deepcopy(rows[0]))
    assert not quests._save(party, rows)
