"""Relatives belong to a hero, news and donor cooldowns to the shared table."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_employment import act, legacy, opened, restore, view
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

from tools.import_campaign import transfer


def setup(tmp_path):
    restore(tmp_path, [], place="Dock")


def edit(gm, who="Kai", name="Ada", value="mother", kind="blood"):
    return gm.panel_action(
        "bay",
        view(gm)["revision"],
        "edit",
        {
            "op": "kinship",
            "hero": who,
            "name": name,
            "value": value,
            "kind": kind,
        },
    )


@pytest.mark.parametrize(
    "lang,record,relation,change,care,conflict",
    [
        ("en", "Family", "mother", "warmth", "You hugged Ada.", "You shouted at Ada."),
        ("ru", "Семья", "мать", "тепло", "Ты обняла Ada.", "Ты накричала на Ada."),
        (
            "ja",
            "家族",
            "母",
            "親密度",
            "あなたはAdaを抱きしめた。",
            "あなたはAdaを怒鳴った。",
        ),
        ("zh", "家人", "母亲", "亲密度", "你拥抱了Ada。", "你对Ada大喊。"),
    ],
)
def test_records_scenes_and_hero_scope(
    tmp_path, lang, record, relation, change, care, conflict
):
    setup(tmp_path)
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Ada", place="Dock")
        gm.gm_mode("bay", "narrated")
        records(
            gm, f"{record} Kai: Ada | {relation}\n{record} Kai: Ada: {change} +5 | tea"
        )
        assert "kinship_line" not in view(gm)
        assert relation in view(gm, "Kai")["kinship_line"].lower()
        assert "Ada" in view(gm, "Kai")["kinship_line"]
        assert "45" in view(gm, "Kai")["kinship_line"]
        assert not view(gm).get("kinship")
        scene(gm, "«" + care + "»")
        assert view(gm, "Kai")["kinship"]["Ada"]["warmth"] == 45
        scene(gm, care)
        scene(gm, conflict)
        link = view(gm, "Kai")["kinship"]["Ada"]
        assert (link["warmth"], link["tension"]) == (48, 4)
        assert (
            json.loads(gm._story_for("bay", gm._read("bay"), actor="Kai"))[
                "simulation"
            ]["family"]["Ada"]["role"]
            == "mother"
        )
    with opened(tmp_path, lang) as gm:
        assert view(gm, "Kai")["kinship"]["Ada"] == link
        edit(gm, value="remove", kind="")
        assert "kinship_line" not in view(gm, "Kai")
        gm.rewind("bay", view(gm)["revision"])
        assert view(gm, "Kai")["kinship"]["Ada"] == link


def test_caps_boundaries_and_reassignment(tmp_path):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        edit(gm)
        records(
            gm,
            "Семья Kai: Ada: тепло +8\nСемья Kai: Ada: тепло +8\nСемья Kai: Ada: напряжение +20",
        )
        edit(gm, kind="adoptive")
        row = view(gm, "Kai")["kinship"]["Ada"]
        assert row["role"] == "adoptive_mother" and row["basis"] == "adoptive"
        assert (row["warmth"], row["tension"]) == (52, 12)
        act(gm, "wait 24", "Kai")
        records(gm, "Семья Kai: Ada: тепло +12\nСемья Kai: Ada: напряжение -20")
        row = view(gm, "Kai")["kinship"]["Ada"]
        assert (row["warmth"], row["tension"]) == (64, 0)
        before = gm._read("bay")
        with pytest.raises(ValueError):
            records(gm, "Family Kai: Ada: tension +3\nFamily Kai: Nobody | sister")
        assert gm._read("bay") == before


def sample(tmp_path, warmth=65, *, extra=None, world=None, day=11):
    row = {
        "степень": "мать",
        "кровное": True,
        "обоюдознающие": False,
        "динамика": {"тепло": warmth, "напр": 5, "секрет": "Private"},
        "extra": "Private",
    } | (extra or {})
    reports = [
        {
            "что": "Missing ferry",
            "о ком": [hero],
            "день": 1,
            "знают": ["Bo"],
            "руки": {"Bo": 0},
            "вид": "кража",
            "в народе": False,
        }
        for hero in ("Kai", "Iris")
    ]
    data = {"родство": {"Kai": {"Ada": row}}, "слухи": reports} | (world or {})
    src = legacy(tmp_path, [], world=data, day=day, minute=0)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.executemany("INSERT INTO gm_npcs VALUES('p',?,'Dock')", [("Ada",), ("Bo",)])
    return src


@pytest.mark.parametrize(
    "include,warmth,stale", [(False, 65, False), (True, 64, False), (True, 65, True)]
)
def test_import_and_rumor_age(tmp_path, include, warmth, stale):
    src = sample(tmp_path, warmth)
    dest = tmp_path / "game.db"
    opts = {"with_family": include, "with_rumors": True}
    preview = transfer(src, dest, "p", "bay", **opts)
    assert preview["family_links"] == int(include) and not dest.exists()
    assert "Private" not in str(preview)
    transfer(src, dest, "p", "bay", apply=True, **opts)
    with opened(tmp_path) as gm:
        state = view(gm, "Kai")
        assert "Private" not in str(gm._read("bay"))
        if include:
            assert not state["kinship"]["Ada"]["mutual"]
        assert [r["stale"] for r in state["simulation"]["rumors"]] == [stale, False]


@pytest.mark.parametrize(
    "patch",
    [
        {"степень": "invalid"},
        {"кровное": 1},
        {"обоюдознающие": "нет"},
        {"динамика": {"тепло": 101}},
        {"динамика": {"штамп": [11, 5, 99, 0]}},
    ],
)
def test_invalid_legacy_refused(tmp_path, patch):
    src = sample(tmp_path, extra=patch)
    with pytest.raises(ValueError):
        transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_family=True)
    assert not (tmp_path / "game.db").exists()


def test_money_and_no_duplicate_across_reopen(tmp_path):
    src = sample(tmp_path, 70, day=2)
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_family=True)
    with opened(tmp_path) as gm:
        assert act(gm, "look", "Kai")["coins"] == 160
        assert view(gm)["coins"] == 10
        assert view(gm, "Kai")["payments"][-1]["amount"] == 150
    with opened(tmp_path) as gm:
        assert act(gm, "look", "Kai")["coins"] == 160
        for expected in (160, 160, 310):
            assert act(gm, "wait 24", "Kai")["coins"] == expected


@pytest.mark.parametrize(
    "message,role,basis",
    [
        (
            "Родство Мира: связь Kai — Ada (мать/дочь по договору)",
            "mother",
            "agreement",
        ),
        (
            "Родство Мира: связь Ada — Kai (мать/дочь по договору)",
            "mother",
            "agreement",
        ),
        ("Родство Kai: сестра Ada | кровное", "sister", "blood"),
        ("Family Kai: Ada | like mother", "mother", "chosen"),
        ("Семья Kai: Ada | приёмная дочь", "adoptive_daughter", "adoptive"),
    ],
)
def test_legacy_forms_use_the_relative_side(tmp_path, message, role, basis):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        records(gm, message)
        row = view(gm, "Kai")["kinship"]["Ada"]
        assert (row["role"], row["basis"]) == (role, basis)
        assert not view(gm).get("kinship")


def test_selected_npc_and_daily_limits(tmp_path):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        records(gm, "Родство Ada: дочь")
        records(gm, "Связь Ada: мать/дочь по договору")
        assert view(gm)["kinship"]["Ada"]["role"] == "mother"
        records(gm, "Семья Ada: тепло +12")
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {"op": "family_adjust", "hero": "Iris", "name": "Ada", "value": "warmth"},
        )
        assert view(gm)["kinship"]["Ada"]["warmth"] == 62
        assert "Ada → Iris" in act(gm, "look")["last"]
        assert "Ada → Iris" not in act(gm, "look")["last"]
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {"op": "npc", "name": "Ada", "delete": 1},
        )
        assert not view(gm).get("kinship_line")


@pytest.mark.parametrize(
    "lang,sentence",
    [
        ("en", "Ada is your mother."),
        ("ru", "Ada — твоя мать."),
        ("ja", "Adaはあなたの母です。"),
        ("zh", "Ada是你的母亲。"),
    ],
)
def test_explicit_links_only_in_confirmed_narration(tmp_path, lang, sentence):
    setup(tmp_path)
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Ada", place="Dock")
        gm.gm_mode("bay", "narrated")
        scene(
            gm,
            "«" + sentence + "» If Ada is your mother, wait. Ada is not your mother.",
        )
        assert not view(gm, "Kai").get("kinship")
        scene(gm, sentence)
        assert view(gm, "Kai")["kinship"]["Ada"]["role"] == "mother"
        scene(
            gm, "You didn't hug Ada. You almost hugged Ada. You did not shout at Ada."
        )
        assert view(gm, "Kai")["kinship"]["Ada"]["warmth"] == 40
        scene(gm, "You hugged Ada. You hugged Ada.")
        assert view(gm, "Kai")["kinship"]["Ada"]["warmth"] == 43


@pytest.mark.parametrize("value,expected", [(65, True), (64, False)])
def test_natural_expiration_matches_only_the_supported_hero(tmp_path, value, expected):
    src = sample(tmp_path, value, day=10)
    transfer(
        src,
        tmp_path / "game.db",
        "p",
        "bay",
        apply=True,
        with_family=True,
        with_rumors=True,
    )
    with opened(tmp_path) as gm:
        assert all(not item["stale"] for item in view(gm)["simulation"]["rumors"])
        after = act(gm, "wait 24")
        assert [item["stale"] for item in after["simulation"]["rumors"]] == [
            expected,
            False,
        ]


def test_import_preserves_daily_budgets_and_donor_cooldown(tmp_path):
    src = sample(
        tmp_path,
        extra={"динамика": {"тепло": 72, "штамп": [11, 14400, 11, 0]}},
        world={"семья_помощь": {"Ada": 10}},
    )
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_family=True)
    with opened(tmp_path) as gm:
        records(gm, "Family Kai: Ada: warmth +9")
        assert view(gm, "Kai")["kinship"]["Ada"]["warmth"] == 73
        assert act(gm, "look", "Kai")["coins"] == 10
        assert act(gm, "wait 24", "Kai")["coins"] == 10
        assert act(gm, "wait 24", "Kai")["coins"] == 160


@pytest.mark.parametrize(
    "unit,amount",
    [("EUR", 140), ("KRW", 200000), ("CR", 1500), ("Cu", 150), ("barter", 0)],
)
def test_shared_donors_money_and_barter(tmp_path, unit, amount):
    from plugins.gm import kinship
    from plugins.gm.campaigns import Party

    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        for who in ("Iris", "Kai"):
            edit(gm, who)
        s = gm._read("bay")
        s["economy"] = {"mode": "barter"} if not amount else {"unit": unit}
        for h in (s, s["heroes"]["Kai"]):
            h["kinship"]["Ada"]["warmth"] = 70
        kinship.events(Party(s), gm.lines["kinship"])
        assert s["coins"] == 10 + amount
        from plugins.gm.actors import select

        select(s, "Kai")
        kinship.events(Party(s), gm.lines["kinship"])
        assert s["coins"] == 10


def test_family_notes_are_not_in_the_other_sheet_or_director_context(tmp_path):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada", place="Dock")
        edit(gm)
        gm.gm_mode("bay", "narrated")
        records(gm, "Семья Kai: Ada: секрет: сундук под маяком")
        assert "сундук под маяком" in view(gm, "Kai")["kinship_line"]
        assert "сундук под маяком" not in gm.actor_state("bay", "Iris")
        assert "сундук под маяком" not in gm.gm_state("bay")
        for actor in ("Kai", "Iris"):
            data = gm._story_for("bay", gm._read("bay"), actor=actor)
            assert "сундук под маяком" not in data
            if actor == "Iris":
                assert "kinship" not in json.loads(data)["heroes"]["Kai"]
        scene(gm, "Ada learned your secret.")
        assert view(gm, "Kai")["kinship"]["Ada"]["tension"] == 3
        records(gm, "Семья Kai: Ada: секрет снят")
        scene(gm, "Ada learned your secret.")
        assert view(gm, "Kai")["kinship"]["Ada"]["tension"] == 3
        assert "сундук под маяком" not in view(gm, "Kai")["kinship_line"]


@pytest.mark.parametrize(
    "line,role",
    [
        ("Ты удочерила Ada.", "adoptive_daughter"),
        ("You adopted Ada as your daughter.", "adoptive_daughter"),
        ("あなたはAdaを養女にした。", "adoptive_daughter"),
        ("你收养了Ada为养女。", "adoptive_daughter"),
        ("Твоя мама Ada вернулась.", "mother"),
        ("Your brother Ada arrived.", "brother"),
    ],
)
def test_hero_adoption_and_family_introductions(tmp_path, line, role):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada", place="Dock")
        gm.gm_mode("bay", "narrated")
        scene(
            gm,
            "You almost adopted Ada as your daughter. She adopted Ada as her daughter. Your brother Adalbert came.",
        )
        assert not view(gm, "Kai").get("kinship")
        scene(gm, line)
        assert view(gm, "Kai")["kinship"]["Ada"]["role"] == role


def test_selected_sheet_for_short_records(tmp_path):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "records",
            {"hero": "Kai", "text": "Родство Ada: мама"},
        )
        assert not view(gm).get("kinship")
        assert view(gm, "Kai")["kinship"]["Ada"]["role"] == "mother"


@pytest.mark.parametrize(
    "degree, expected",
    [
        ("mother", "adoptive_mother"),
        ("father", "adoptive_father"),
        ("daughter", "adoptive_daughter"),
        ("son", "adoptive_son"),
        ("brother", "stepbrother"),
        ("sister", "stepsister"),
        ("uncle", "uncle"),
    ],
)
def test_adoption_menu_maps_roles_before_saving(tmp_path, degree, expected):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        edit(gm, value=degree, kind="adoptive")
        item = view(gm, "Kai")["kinship"]["Ada"]
        assert item["role"] == expected
        assert item["basis"] == "adoptive"
        assert not view(gm).get("kinship")


def test_import_keeps_role_as_written_in_old_notebook(tmp_path):
    src = sample(
        tmp_path, extra={"степень": "мать", "основание": "приёмное", "кровное": False}
    )
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_family=True)
    with opened(tmp_path) as gm:
        assert view(gm, "Kai")["kinship"]["Ada"]["role"] == "mother"


@pytest.mark.parametrize(
    "lang,entry", [("ru", "Связь Ada: как дочь"), ("en", "Family Ada: like daughter")]
)
def test_ambiguous_role_does_not_replace_an_established_relative(tmp_path, lang, entry):
    setup(tmp_path)
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Ada")
        edit(gm, "Iris")
        with pytest.raises(ValueError):
            records(gm, entry)
        assert view(gm)["kinship"]["Ada"]["role"] == "mother"
