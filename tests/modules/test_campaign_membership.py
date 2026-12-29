"""Personal ranks, shared influence and assignment continuity across saves."""

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import act, opened, view
from test_campaign_story import journal, prepare

from plugins.gm import quests
from tools.import_campaign import transfer


def pick(state, verb, i=0):
    return state["membership"]["groups"][i]["offers"][verb]["command"]


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_crew_and_ranks(tmp_path, lang):
    with opened(tmp_path, lang) as gm:
        start(gm)
        book = view(gm)["membership"]
        assert len(book["presets"]) == 6
        created = act(gm, book["presets"][0]["command"])
        assert len(created["membership"]["presets"]) == 5
        title, group = next(iter(created["groups"].items()))
        assert group["влияние"] == 20 and group["отношение"] == 10
        join = pick(view(gm, "Kai"), "join")
        act(gm, join, reject=True)
        joined = act(gm, join, "Kai")
        assert joined["groups"][title]["отношение"] == 20
        act(gm, join, "Kai", reject=True)
        assert not view(gm).get("memberships")
        task = pick(joined, "task")
        assigned = act(gm, task, "Kai")
        assert "task" not in assigned["membership"]["groups"][0]["offers"]
        assert assigned["quests"][-1]["этапы"][0]["поручено"] == "Kai"
        act(gm, task, "Kai", reject=True)
        other = act(gm, pick(view(gm), "join"))
        assert len(act(gm, pick(other, "task"))["quests"]) == 2
        for _ in range(10):
            promoted = act(gm, pick(view(gm, "Kai"), "merit"), "Kai")
        assert promoted["memberships"][title]["rank"] == 3
        assert view(gm)["memberships"][title]["rank"] == 0
    with opened(tmp_path, lang) as gm:
        assert view(gm, "Kai")["memberships"][title]["merits"] == 10
        removed = act(gm, "faction -" + title)
        assert not removed.get("memberships") and not view(gm, "Kai").get("memberships")
        gm.rewind("bay", removed["revision"])
        assert view(gm, "Kai")["memberships"][title]["rank"] == 3


def test_preserve_assignments_and_put_new_tasks_first(tmp_path):
    world = journal()
    src = prepare(tmp_path, world)
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_story=True)
    with opened(tmp_path) as gm:
        before = view(gm, "Kai")
        assert "Vote" in before["membership"]["groups"][0]["detail"]
        result = act(gm, pick(before, "merit"), "Kai")
        assert result["memberships"]["Guild"]["rank"] == 2
        accepted = act(gm, pick(result, "task"), "Kai")
        assert quests.scene_brief(accepted["quests"], 1)[0]["assigned"] == "Kai"
        assert quests.scene_brief(accepted["quests"], 1)[0]["title"] != "Beacon"
        act(gm, "wait 1")
        assert pick(view(gm, "Kai"), "task")


def test_spoken_requests(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        s = act(gm, "faction Guild | Sailors | Rescue")
        for prefix in ("Join faction", "Вступить во фракцию", "派閥に加入", "加入派系"):
            assert gm.local_command(s, prefix + ": guild") == pick(s, "join")
        assert gm.local_command(s, "Do not join faction: Guild") != pick(s, "join")


def test_shared_table_cannot_award_itself_merits(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        created = act(gm, "faction Guild")
        joined = act(gm, pick(created, "join"))
        gm.play(
            "bay", "Award merit: Guild", joined["revision"], hero="Iris", manage=False
        )
        assert view(gm) == joined
        gm.play("bay", "Award merit: Guild", joined["revision"], hero="Iris")
        assert view(gm)["memberships"]["Guild"]["merits"] == 1


def test_assignment_survives_rename_and_migration(tmp_path):
    from plugins.gm import appearance, membership

    world = journal()
    title, _ = membership.assignment("p", "Kai", "Guild", 1, "поручение")
    world[quests.KEY][0]["название"] = title
    src = prepare(tmp_path, world)
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_story=True)
    with opened(tmp_path, "ja") as gm:
        before = view(gm, "Kai")
        assert "task" not in before["membership"]["groups"][0]["offers"]
        s = gm._read("bay")
        appearance.rename_to(s, s["heroes"]["Kai"], "Kim")
        assert s["ledger"][quests.KEY][0]["этапы"][1]["поручено"] == "Kim"
        assert s["heroes"]["Kim"]["memberships"]["Guild"]["day"] == 1
