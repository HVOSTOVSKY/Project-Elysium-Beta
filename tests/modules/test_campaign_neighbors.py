"""Check household noise, bystanders and local standing during narrated turns."""

import json

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import act, opened, view
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

CASES = [
    (
        "en",
        "Neighbors",
        "yes",
        "no",
        "quiet",
        "knock",
        "You shouted loudly.",
        "You slammed the door.",
    ),
    (
        "ru",
        "Соседи",
        "есть",
        "нет",
        "тихо",
        "стук",
        "Ты громко кричишь.",
        "Ты хлопнула дверью.",
    ),
    (
        "ja",
        "隣人",
        "いる",
        "いない",
        "静か",
        "ノック",
        "あなたは大声で叫んだ。",
        "あなたはドアを叩きつけた。",
    ),
    ("zh", "邻居", "有", "没有", "安静", "敲门", "你大声喊叫。", "你摔门了。"),
]


@pytest.mark.parametrize("lang,field,yes,no,quiet,knock,shout,slam", CASES)
def test_one_knock_per_day_shared_by_heroes(
    tmp_path, lang, field, yes, no, quiet, knock, shout, slam
):
    with opened(tmp_path, lang) as gm:
        start(gm, world="Home")
        gm.gm_mode("bay", "narrated")
        scene(gm, shout + shout)
        assert not view(gm).get("neighborhood")
        records(gm, field + ": " + yes)
        assert view(gm)["neighborhood"]["noise"] == 0
        scene(gm, shout + " " + shout, who="Iris")
        assert view(gm, "Kai")["neighborhood"]["noise"] == 1
        outcome = scene(gm, slam)
        state = view(gm)
        assert state["neighborhood"]["knock"] and state["neighborhood"]["noise"] == 0
        assert gm.lines["neighbors"]["knock"] in state["neighborhood_line"]
        assert (
            state["neighborhood_line"]
            in gm.panel_view(state, state)["hero_details"]["state"]
        )
        assert gm.lines["neighbors"]["knock"] in outcome["narration"]
        (row,) = state["simulation"]["rumors"]
        assert (
            row["about"] == ["Kai"]
            and row["kind"] == "noise"
            and slam not in row["text"]
        )
        assert json.loads(gm.gm_story("bay"))["neighborhood"]["knock"]
        gm.rewind("bay", outcome["revision"])
        assert not view(gm)["simulation"]["rumors"]
        assert view(gm)["neighborhood"]["noise"] == 1
        scene(gm, slam)
    with opened(tmp_path, lang) as gm:
        again = scene(gm, shout)
        assert gm.lines["neighbors"]["knock"] not in again["narration"]
        assert len(view(gm)["simulation"]["rumors"]) == 1
        act(gm, "wait 24")
        assert not view(gm)["neighborhood"]["knock"]
        scene(gm, slam)
        assert view(gm)["neighborhood"]["noise"] == 2
        assert gm.lines["neighbors"]["alert"] in view(gm)["neighborhood_line"]
        records(gm, field + ": " + quiet)
        assert view(gm)["neighborhood"]["noise"] == 0
        records(gm, field + ": " + no)
        assert not view(gm).get("neighborhood")
        records(gm, field + ": " + knock)
        assert view(gm)["neighborhood"]["knock"]
        old = gm._read("bay")
        with pytest.raises(ValueError):
            records(gm, field + ": " + quiet + "\n" + field + ": invalid")
        assert gm._read("bay") == old


@pytest.mark.parametrize(
    "lang,role",
    [
        ("en", "next-door neighbor"),
        ("ru", "соседка по лестничной клетке"),
        ("ja", "隣人"),
        ("zh", "隔壁邻居"),
    ],
)
def test_neighbor_must_exist_and_explicit_absence_takes_priority(tmp_path, lang, role):
    with opened(tmp_path, lang) as gm:
        start(gm, world="Apartment")
        gm.gm_mode("bay", "narrated")
        gm.gm_npc("bay", "Ada", who=role, place="Hall")
        assert view(gm)["neighborhood"]["noise"] == 0
        scene(gm, "You shouted.")
        assert view(gm)["neighborhood"]["noise"] == 1
        records(gm, "Этаж: нет")
        scene(gm, "You slammed the door.")
        assert not view(gm).get("neighborhood")
        assert not view(gm)["simulation"]["rumors"]


def test_unconfirmed_noise_does_not_cross_the_wall(tmp_path):
    with opened(tmp_path) as gm:
        start(gm, world="Home")
        records(gm, "Neighbors: yes")
        gm.gm_mode("bay", "narrated")
        for sentence in [
            "“You shouted.”",
            "You did not shout.",
            "You shouted?",
            "If you shouted, he would hear you.",
            "«Ты громко кричишь».",
            "Ты не кричишь.",
            "你没有大声喊叫。",
            "あなたは叫ばなかった。",
            "Options: You shouted.",
        ]:
            scene(gm, sentence)
            assert view(gm)["neighborhood"]["noise"] == 0


def test_outside_witnesses_and_place_standing(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_mode("bay", "narrated")
        records(gm, "Neighbors: yes")
        assert not view(gm).get("neighborhood")
        first = scene(gm, "You started a quarrel.")
        assert gm.lines["neighbors"]["witness"] in first["narration"]
        assert (
            gm.lines["neighbors"]["witness"]
            not in scene(gm, "You started a quarrel.")["narration"]
        )
        scene(gm, "You helped yourself. You stole a glance. You helped nobody.")
        assert view(gm)["simulation"]["place_standing"] == {}
        scene(gm, "You helped a stranger. You helped a stranger.")
        assert view(gm)["simulation"]["place_standing"] == {"Port": 6}
        scene(gm, "You stole a watch.")
        assert view(gm)["simulation"]["place_standing"] == {"Port": -6}
        scene(gm, "You stole a watch.", who="Iris")
        assert view(gm)["simulation"]["place_standing"] == {"Port": -18}


def test_nearby_adults_and_only_adults(tmp_path):
    with opened(tmp_path) as gm:
        start(gm, world="Hall")
        gm.gm_mode("bay", "narrated")
        for npc, role in [("Ada", "child"), ("Rex", "dog"), ("Joe", "baker")]:
            gm.gm_npc("bay", npc, who=role, place="Hall")
        assert (
            gm.lines["neighbors"]["witness"]
            not in scene(gm, "You started a quarrel.")["narration"]
        )
        gm.gm_npc("bay", "Eva", who="baker", place="Hall")
        assert (
            gm.lines["neighbors"]["witness"]
            in scene(gm, "You started a quarrel.")["narration"]
        )


@pytest.mark.parametrize("include,day", [(True, 1), (False, 1), (True, 2)])
def test_legacy_neighbors_are_opt_in(tmp_path, include, day):
    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    src = legacy(
        tmp_path,
        [],
        world={
            "соседи_есть": True,
            "соседи": {"шум": 2, "день": 1, "место": "дом", "имена": ["Private"]},
        },
        place="Дом",
        day=day,
    )
    transfer(src, tmp_path / "game.db", "p", "bay", with_rumors=include, apply=True)
    with opened(tmp_path) as gm:
        state = view(gm)
        assert "Private" not in str(gm._read("bay"))
        if include:
            assert state["neighborhood"]["noise"] == (2 if day == 1 else 0)
        else:
            assert not state.get("neighborhood")


def test_legacy_local_scores_precede_town_prices():
    from plugins.gm import shop_stock

    state = {"location": "Dock", "ledger": {"репутация": {"dock": 50, "город": -50}}}
    assert shop_stock.quote(state, 100) == 90


def test_noise_without_reputation_and_fullwidth_punctuation(tmp_path):
    from plugins.gm import campaigns, neighborhood

    with opened(tmp_path, "ja") as gm:
        start(gm, world="自宅")
        gm.gm_mode("bay", "narrated")
        records(gm, "隣人：いる")
        state = gm._read("bay")
        state.setdefault("disabled", []).append("reputation")
        party = campaigns.Party(state)
        for _ in range(3):
            neighborhood.observe(
                party, "Kai", ["叫んだ"], False, False, set(), gm.lines["neighbors"]
            )
        assert neighborhood.brief(party)["neighborhood"]["knock"]
        assert not party.world().get("слухи")


@pytest.mark.parametrize("place", ["Дом культуры", "School", "学校", "医院"])
def test_not_a_household(tmp_path, place):
    with opened(tmp_path) as gm:
        start(gm, world=place)
        records(gm, "Neighbors: yes")
        assert not view(gm).get("neighborhood")


def test_russian_sequence_matches_developer_campaign(tmp_path):
    with opened(tmp_path, "ru") as gm:
        start(gm, world="Дом")
        gm.gm_mode("bay", "narrated")
        records(gm, "Соседи: есть")
        scene(gm, "Ты громко кричишь.")
        scene(gm, "Ты хлопаешь дверью.")
        assert view(gm)["neighborhood"] == {"noise": 0, "knock": True}


def test_distinct_turns_affect_standing_even_with_the_same_actor(tmp_path):
    with opened(tmp_path, "ru") as gm:
        start(gm, world="Порт")
        gm.gm_mode("bay", "narrated")
        for text, score in [
            ("Ты помог прохожему.", 6),
            ("Ты украл часы.", -6),
            ("Ты украл часы.", -18),
        ]:
            scene(gm, text)
            assert view(gm)["simulation"]["place_standing"] == {"Порт": score}
