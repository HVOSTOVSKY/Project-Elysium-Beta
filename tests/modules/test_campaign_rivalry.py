"""A channel can compete for an audience without crossing party or hero boundaries."""

import random

import pytest
from test_campaign_broadcast import choose, start
from test_campaign_employment import act, opened, view
from test_campaign_publicity import restore
from test_campaign_social import send


def instant(gm, key, hero="Iris"):
    offer = view(gm, hero)["social"]["offers"][key]
    assert offer["instant"] and offer["detail"]
    return act(gm, offer["command"], hero)


@pytest.mark.parametrize(
    "lang,phrase",
    [
        ("ru", "Соперница: Лея"),
        ("en", "Rival: Лея"),
        ("ja", "ライバル：Лея"),
        ("zh", "竞争对手：Лея"),
    ],
)
def test_race_is_personal_and_reversible(tmp_path, lang, phrase):
    with opened(tmp_path, lang) as gm:
        start(gm)
        first = act(gm, gm.local_command(gm._read("bay"), phrase) or "missing")
        assert first["channel"]["rival"]["followers"] == 500
        assert "Лея" in first["social"]["summary"]
        assert not view(gm, "Kai").get("channel")
        offer = first["social"]["offers"]["challenge"]["command"]
        act(gm, offer + "|bad", reject=True)
        hit = instant(gm, "challenge")
        assert hit["channel"]["rival"]["war"] == 1
        assert "Лея" in hit["channel"]["posts"][-1]["caption"]
        assert "challenge" not in hit["social"]["offers"]
        act(gm, offer, reject=True)
        for _ in range(3):
            act(gm, "wait 480m", "Kai")
        next_day = view(gm)
        rival = next_day["channel"]["rival"]
        raw = gm._read("bay")
        rng = random.Random(f"rivals:{raw.get('seed', raw['world'])}:1")
        assert rival["followers"] == 506 + rng.randint(0, 100)
        assert rival["gap"] == next_day["channel"]["followers"] - rival["followers"]
        assert "challenge" in next_day["social"]["offers"]
    with opened(tmp_path, lang) as gm:
        calm = instant(gm, "collab")
        assert calm["channel"]["rival"]["war"] == 0
        gm.rewind("bay", calm["revision"])
        assert view(gm)["channel"]["rival"] == rival
        assert "rival" not in instant(gm, "leave_race")["channel"]
        assert "Лея" in gm._read("bay")["npcs"]


def test_only_actual_rival_can_end_feud(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        for name in ("Jo Lin", "Jo Fox"):
            gm.gm_npc("bay", name, card="age=29")
        command = view(gm)["social"]["offers"]["rival"]["command"]
        for bad in ("Jo", "Kai", "Iris", "jo  ", "A|B"):
            act(gm, command + "|" + bad, reject=True)
        send(gm, "rival", "Jo Lin")
        for caption, want in [
            ("Post against Jo", 0),
            ("Post against Jo Fox", 0),
            ("Пост против Jo Lin", 1),
            ("Post against Jo Lin", 1),
        ]:
            assert send(gm, "post", caption)["channel"]["rival"]["war"] == want
        for guest, want in [("Jo Fox", 1), ("Jo Lin", 0)]:
            choose(gm, "start")
            assert send(gm, "guest", guest)["channel"]["rival"]["war"] == want
            choose(gm, "end")


@pytest.mark.parametrize(
    "place", ["Hospital ward", "Спальня", "ホテルの客室", "浴室", "Home"]
)
def test_photo_requires_public_place_and_recognition(tmp_path, place):
    restore(tmp_path)
    with opened(tmp_path) as gm:
        assert "photo" not in view(gm)["social"]["offers"]
        act(gm, "travel " + place, "Kai")
        assert "photo" not in view(gm, "Kai")["social"]["offers"]
        act(gm, "travel Market", "Kai")
        shot = instant(gm, "photo", "Kai")
        assert shot["evidence"][-1]["статус"] == "непроверена"
        assert "Market" in shot["evidence"][-1]["описание"]
        act(gm, "standing town|-70")
        assert "photo" not in view(gm)["social"]["offers"]


@pytest.mark.parametrize("who", ["Uma", "Missing"])
def test_import_only_links_reviewed_npc(tmp_path, who):
    import sqlite3
    from contextlib import closing

    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    race = {
        "имя": who,
        "подписчики": 1234,
        "война": 2,
        "с": 480,
        "дельта": -34,
        "выпад_день": 1,
        "note": "omit this",
    }
    world = {"эпоха": "современность", "соперницы": {"Kai": race}}
    src = legacy(tmp_path, [], world=world)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.execute("INSERT INTO gm_npcs VALUES('p','Uma','Dock')")
    dest = tmp_path / "game.db"
    assert transfer(src, dest, "p", "bay")["channels"] == 0
    report = transfer(src, dest, "p", "bay", apply=True, with_channels=True)
    assert report["rivals"] == int(who == "Uma")
    assert report["skipped_rivals"] == int(who != "Uma")
    with opened(tmp_path) as gm:
        s = view(gm, "Kai")
        if who == "Uma":
            assert s["channel"]["rival"] == {
                "name": "Uma",
                "followers": 1234,
                "war": 2,
                "since": 480,
                "gap": -34,
                "hit_day": 1,
            }
            assert "challenge" not in s["social"]["offers"]
        else:
            assert not s.get("channel")
        assert "omit this" not in str(gm._read("bay"))


def test_rumours_and_clues_after_escalation(tmp_path):
    import sqlite3
    from contextlib import closing

    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    race = {"имя": "Uma", "подписчики": 1200, "война": 2}
    world = {"эпоха": "современность", "соперницы": {"Kai": race}}
    src = legacy(tmp_path, [], day=4, world=world)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.execute("INSERT INTO gm_npcs VALUES('p','Uma','Dock')")
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_channels=True)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Mira")
        for _ in range(2):
            act(gm, "wait 480m")
        s = view(gm, "Kai")
        clue = s["evidence"][-1]
        assert clue["источник"] == s["channel"]["rival"]["name"]
        assert clue["статус"] == "непроверена" and clue["сила"] == 2
        assert s["channel"]["posts"][-1]["likes"] == 0
        assert s["channel"]["scandals"] == 1
        assert "Kai" in str(s["simulation"]["knowledge"]["Mira"])
        assert not view(gm).get("channel")


def test_interview_after_rename(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        move = gm.local_command(gm._read("bay"), "Critical article: Late train")
        before = act(gm, move)
        gm.panel_action(
            "bay",
            before["revision"],
            "edit",
            {"op": "rename", "hero": "Iris", "first": "Ria"},
        )
        send(gm, "interview", "Rail", "Ria")
        assert gm._read("bay")["press"][-1].get("closed")


def test_removed_contact_no_longer_competes_with_either_hero(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        send(gm, "rival", "Uma")
        send(gm, "rival", "Uma", "Kai")
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {"op": "npc", "delete": 1, "name": "Uma"},
        )
        for hero in ("Iris", "Kai"):
            s = view(gm, hero)
            assert "rival" not in s["channel"]
            assert "rival" in s["social"]["offers"]
