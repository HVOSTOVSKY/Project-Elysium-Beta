"""Family names and in-world papers survive name changes and saves."""

import json

import pytest
from test_campaign_employment import opened, view
from test_campaign_kinship import setup
from test_campaign_payers import records


def edit(gm, op="surname", value="", hero="", **data):
    return gm.panel_action(
        "bay",
        gm._read("bay")["turn"],
        "edit",
        dict(op=op, hero=hero, value=value, **data),
    )


def card(gm, hero=""):
    h = view(gm, hero)
    return gm.panel_view(h, h)["edit"]["surname"]


def start(gm, name="Кира Орлова", era="modern"):
    gm.gm_create("bay", "Port", "Find a pilot", name, era=era)
    gm.gm_npc("bay", "Виктор")
    gm.panel_action(
        "bay", view(gm, "")["revision"], "records", {"text": "Фамилия Виктор: Волков"}
    )
    edit(gm, "romance", name="Виктор", status="брак", spouse="husband")


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
@pytest.mark.parametrize(
    "choice,result,mate",
    [
        ("keep", "Кира Орлова", "Виктор Волков"),
        ("take", "Кира Волкова", "Виктор Волков"),
        ("spouse", "Кира Орлова", "Виктор Орлов"),
        ("double", "Кира Орлова-Волкова", "Виктор Волков"),
    ],
)
def test_wedding_and_divorce(tmp_path, lang, choice, result, mate):
    with opened(tmp_path, lang) as gm:
        start(gm)
        edit(gm, value="docs")
        assert list(card(gm)["choices"]) == ["take", "double", "spouse", "keep"]
        assert edit(gm, value=choice)["hero"] == result
        with pytest.raises(ValueError):
            edit(gm, value=choice)
    with opened(tmp_path, lang) as gm:
        h = view(gm, result)
        assert h["relations"]["Виктор"] == "брак"
        assert h["npcs"]["Виктор"]["details"]["полное_имя"] == mate
        changed = choice in ("take", "double")
        c = card(gm)
        assert list(c["choices"]) == (["docs"] if changed else [])
        assert "Кира Орлова" in c["line"] and c["mismatch"] is changed
        if changed:
            edit(gm, value="docs")
            assert not card(gm)["mismatch"]
        edit(gm, "romance", name="Виктор", status="расстались")
        assert list(card(gm)["choices"]) == (["restore"] if changed else [])
        if changed:
            assert edit(gm, value="restore")["hero"] == "Кира Орлова"
            assert card(gm)["mismatch"]
        edit(gm, "romance", name="Виктор", status="брак")
        assert "take" in card(gm)["choices"]


def test_first_name_only_and_missing_names(tmp_path):
    with opened(tmp_path) as gm:
        start(gm, "Кира")
        assert list(card(gm)["choices"]) == ["docs", "take", "keep"]
        with pytest.raises(ValueError):
            edit(gm, value="double")
        assert edit(gm, value="take")["hero"] == "Кира Волкова"
        edit(gm, "kinship", name="Виктор", value="remove")
        assert edit(gm, value="restore")["hero"] == "Кира"


def test_doc_scope_and_old_names(tmp_path):
    setup(tmp_path)
    with opened(tmp_path, "en") as gm:
        gm.gm_npc("bay", "Lee Stone")
        edit(gm, "romance", hero="Kai", name="Lee Stone", status="брак")
        records(gm, "Documents Kai: pass for Shadow | forged")
        assert "Shadow" in card(gm, "Kai")["line"]
        assert "Shadow" not in json.dumps(view(gm, "Iris"))
        assert edit(gm, value="take", hero="Kai")["hero"] == "Kai Stone"
        assert card(gm, "Kai Stone")["mismatch"]
        edit(gm, value="docs", hero="Kai Stone")
        assert not card(gm, "Kai Stone")["mismatch"]
        assert "Shadow" not in card(gm, "Kai Stone")["line"]
        assert gm._read("bay")["name"] == "Iris"


@pytest.mark.parametrize(
    "era,doc",
    [
        ("modern", "паспорт"),
        ("future", "идент-чип"),
        ("old", "грамота"),
        ("fantasy", ""),
    ],
)
def test_era(tmp_path, era, doc):
    with opened(tmp_path, "ru") as gm:
        gm.gm_create("bay", "Port", "Find a pilot", "Ада", era=era)
        if doc:
            edit(gm, value="docs")
            assert doc in card(gm)["line"]
        else:
            assert not card(gm)["choices"]
            with pytest.raises(ValueError):
                edit(gm, value="docs")


@pytest.mark.parametrize(
    "family,docs", [(False, False), (False, True), (True, False), (True, True)]
)
def test_private_import(tmp_path, family, docs):
    import sqlite3
    from contextlib import closing

    from test_campaign_kinship import sample

    from tools.import_campaign import transfer

    path = sample(
        tmp_path,
        world={
            "фамилии": {"Kai": {"прежняя": "Bell", "решено": True, "notes": "SkipMe"}},
            "документы": {
                "Kai": {
                    "имя": "Ghost",
                    "вид": "pass",
                    "поддельные": True,
                    "notes": "SkipMe",
                }
            },
        },
    )
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("ALTER TABLE gm_npcs ADD COLUMN card")
        db.execute(
            "UPDATE gm_npcs SET card=? WHERE name='Bo'",
            (json.dumps({"фамилия": "Stone", "облик": "SkipMe"}),),
        )
    original = path.read_bytes()
    target = tmp_path / "game.db"
    options = {"with_family": family, "with_documents": docs}
    report = transfer(path, target, "p", "bay", **options)
    assert not target.exists() and "Ghost" not in str(report)
    assert report["documents"] == int(docs) and report["surname_choices"] == int(family)
    transfer(path, target, "p", "bay", apply=True, **options)
    with opened(tmp_path) as gm:
        raw = str(gm._read("bay"))
        assert "SkipMe" not in raw
        assert ("Ghost" in raw) == docs
        assert ("Bo Stone" in raw) == family
        assert ("restore" in card(gm, "Kai")["choices"]) == family
        assert ("Ghost" in card(gm, "Kai")["line"]) == docs
        assert "Ghost" not in str(view(gm))
    assert original == path.read_bytes()


@pytest.mark.parametrize(
    "section,entry,flag",
    [
        ("фамилии", {"решено": "no"}, "with_family"),
        ("документы", {"имя": "Kai", "поддельные": 1}, "with_documents"),
        ("документы", {"имя": "1"}, "with_documents"),
    ],
)
def test_failed_import_is_atomic(tmp_path, section, entry, flag):
    from test_campaign_kinship import sample

    from tools.import_campaign import transfer

    path = sample(tmp_path, world={section: {"Kai": entry}})
    target = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(path, target, "p", "bay", apply=True, **{flag: True})
    assert not target.exists()


def test_inflected_full_contacts_and_hero(tmp_path):
    from test_campaign_scene_inventory import scene

    setup(tmp_path)
    with opened(tmp_path, "ru") as gm:
        gm.gm_npc("bay", "Мира")
        gm.gm_npc("bay", "Нина Горская")
        records(gm, "Фамилия Мира: Орлова\nФамилия Kai: Bell")
        gm.gm_mode("bay", "narrated")
        scene(gm, "Ты удочерила Миру Орлову. Нина Горская — твоя мать.", "Kai Bell")
        state = view(gm, "Kai Bell")
        assert state["kinship"]["Мира"]["role"] == "adoptive_daughter"
        assert state["kinship"]["Нина Горская"]["role"] == "mother"
        scene(gm, "Ты обняла Нину Горскую.", "Kai Bell")
        assert view(gm, "Kai Bell")["kinship"]["Нина Горская"]["warmth"] == 43


def test_declension_and_identity(tmp_path):
    with opened(tmp_path, "ru") as gm:
        start(gm)
        edit(gm, value="docs")
        edit(gm, value="double")
        assert edit(gm, "identity", "мужчина")["hero"] == "Кира Орлов-Волков"
        assert edit(gm, "identity", "женщина")["hero"] == "Кира Орлова-Волкова"
        assert (
            "Кира Орлова"
            in json.loads(gm.gm_story("bay"))["simulation"]["identity_documents"]
        )


def test_collision_and_cancellation(tmp_path):
    with opened(tmp_path, "ru") as gm:
        start(gm)
        gm.gm_npc("bay", "Кира Волкова")
        before = gm._read("bay")
        with pytest.raises(ValueError):
            edit(gm, value="take")
        assert gm._read("bay") == before
        assert "keep" in card(gm)["choices"]
        edit(gm, value="keep")
        assert "keep" not in card(gm)["choices"]


def test_matching_actor_name_and_no_ambiguity():
    from plugins.gm.family_language import aliases, match

    cast = aliases(["Мира Орлова", "Мира Волкова", "Пётр Савицкий"])
    assert match("мира орлова — мать киры горской", cast, "Кира Горская") == (
        "Мира Орлова",
        "mother",
        "",
    )
    assert match("ты удочерила миру волкову", cast, "Кира Горская")[0] == "Мира Волкова"
    assert not match("ты удочерила миру", cast, "Кира Горская")[0]
    assert (
        match("ты усыновила петра савицкого", cast, "Кира Горская")[0]
        == "Пётр Савицкий"
    )
