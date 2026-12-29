"""Simulated broadcasts belong to one hero and earn only in-game money."""

import json

import pytest
from test_campaign_employment import act, opened, view


def start(gm, era="modern", world="Port"):
    gm.gm_create("bay", world, "Find a pilot", "Iris", era=era)
    gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})


def choose(gm, key, who="Iris"):
    button = view(gm, who)["broadcast"]["offers"][key]
    return act(gm, button["command"], who)


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_on_air_choices_are_personal_and_paid_once(tmp_path, lang):
    with opened(tmp_path, lang) as gm:
        start(gm)
        before = view(gm, "Kai")
        first = choose(gm, "start", "Kai")
        air = first["channel"]["live"]
        assert air["online"] >= 3 and 120 <= air["until"] - air["start"] <= 240
        assert not view(gm).get("channel")
        task = first["broadcast"]["offers"]["task"]["command"]
        act(gm, task, reject=True)
        done = act(gm, task, "Kai")
        assert "task" not in done["broadcast"]["offers"]
        assert done["coins"] - before["coins"] == done["channel"]["earned"] >= 100
        assert done["channel"]["followers"] > 0
        act(gm, task, "Kai", reject=True)
        assert json.loads(gm.gm_story("bay"))["simulation"]["broadcast"]["online"] > 0
    with opened(tmp_path, lang) as gm:
        again = choose(gm, "chat", "Kai")
        assert again["channel"]["live"]["ticks"] == 2
        assert again["channel"]["live"]["mood"] > air["mood"]
        finished = choose(gm, "end", "Kai")
        channel = finished["channel"]
        assert channel["sessions"] == 1 and not channel.get("live")
        assert channel["history"][-1]["income"] == channel["earned"]
        assert finished["coins"] == before["coins"] + channel["earned"]
        assert not view(gm).get("channel")
        gm.rewind("bay", finished["revision"])
        assert view(gm, "Kai")["channel"] == again["channel"]


@pytest.mark.parametrize(
    "era,world", [("old", "Port"), ("fantasy", "Tower"), ("modern", "Barter village")]
)
def test_no_broadcast_before_modern_worlds_or_in_barter(tmp_path, era, world):
    with opened(tmp_path) as gm:
        start(gm, era, world)
        assert not view(gm).get("broadcast")
        act(gm, "broadcast start", reject=True)


def test_another_hero_advances_deadline_but_not_the_live_chat(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        first = choose(gm, "start", "Kai")["channel"]["live"]
        act(gm, f"wait {first['until'] - first['start'] + 179}m")
        assert view(gm, "Kai")["channel"]["live"] == first
        act(gm, "wait 1m")
        lost = view(gm, "Kai")["channel"]
        assert lost["sessions"] == 1 and lost["history"][-1]["reason"] == "timeout"
        assert not view(gm).get("channel")


@pytest.mark.parametrize(
    "lang,begin,end",
    [
        ("ru", "Начинаю стрим", "Завершаю эфир"),
        ("en", "Go live", "End stream"),
        ("ja", "配信を始める", "配信を終了"),
        ("zh", "开始直播", "结束直播"),
    ],
)
def test_direct_request_uses_only_the_selected_hero(tmp_path, lang, begin, end):
    with opened(tmp_path, lang) as gm:
        start(gm)
        assert not gm.local_command(gm._read("bay"), '"' + begin + '"')
        for text in (begin, end):
            reply = json.loads(gm.play("bay", text, view(gm)["revision"], hero="Kai"))
            assert "error" not in reply
        assert view(gm, "Kai")["channel"]["sessions"] == 1
        assert not view(gm).get("channel")


def test_room_does_not_follow_player_outside(tmp_path):
    rewards = []
    for index, at_home in enumerate((False, True)):
        folder = tmp_path / str(index)
        folder.mkdir()
        with opened(folder) as gm:
            start(gm)
            gm.gm_resources("bay", "Iris", money=2000)
            act(gm, "rent спальный|квартира")
            home = choose(gm, "studio")
            assert not home["broadcast"]["offers"].get("studio")
            if at_home:
                act(gm, "travel Дом")
            else:
                act(gm, "wait 3m")
            choose(gm, "start")
            rewards.append(choose(gm, "task")["channel"]["live"]["bonus"])
    assert rewards[1] == rewards[0] + rewards[0] // 4


def test_shop_in_credits_and_free_first_moderator(tmp_path):
    with opened(tmp_path) as gm:
        start(gm, era="future")
        first = view(gm)
        choose(gm, "mods")
        assert first["coins"] == view(gm)["coins"]
        gm.gm_resources("bay", "Iris", money=30000)
        for level, cost in enumerate((400, 3500, 12000), 1):
            previous = view(gm)["coins"]
            bought = choose(gm, "camera")
            assert bought["channel"]["gear"]["camera"] == level
            assert bought["coins"] == previous - cost
        assert "camera" not in bought["broadcast"]["offers"]
        assert not view(gm, "Kai").get("channel")


def test_patrol_and_sleep(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        with gm.db.transaction():
            gm.db.execute(
                "UPDATE gm_campaign SET world=json_set(world,'$.ledger.закон.Iris.внимание',45)"
            )
        first = choose(gm, "start")
        assert any(r["key"] == "patrol" for r in first["crises"])
        after = act(gm, "rest 1")
        assert after["channel"]["history"][-1]["reason"] == "sleep"
        assert not after["crises"]


def test_patrol_expires_at_deadline_when_someone_else_waits(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        with gm.db.transaction():
            gm.db.execute(
                "UPDATE gm_campaign SET world=json_set(world,'$.ledger.закон.Kai.внимание',45)"
            )
        first = choose(gm, "start", "Kai")
        assert any(c["key"] == "patrol" for c in first["crises"])
        act(gm, "wait 480m")
        after = view(gm, "Kai")
        assert not after["crises"]
        assert (
            after["crisis_log"][-1]["until"] == first["channel"]["live"]["until"] + 180
        )


def test_instant_end_does_not_farm_followers_or_income(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        choose(gm, "start")
        ended = choose(gm, "end")["channel"]
        assert ended["sessions"] == 1
        assert ended["followers"] == ended["earned"] == 0
