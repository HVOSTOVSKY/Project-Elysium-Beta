"""Transfer only the current, playable clinic records of the selected heroes."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_transfer import prepare
from test_party_health import connect, move

from tools.import_campaign import transfer

NOW = 2 * 1440 + 379


def classic(tmp_path, *, kind="стационар", stage="остро", change=None):
    source = prepare(tmp_path)
    case = {
        "вид": kind,
        "с": NOW - 1438,
        "до": NOW + 2,
        "счёт": 1480,
        "что": "private notes",
        "тяжесть": 1,
    }
    disease = {
        "что": "грипп",
        "стадия": stage,
        "с": 2,
        "тяжесть": 2,
        "текст": "private notes",
    }
    if change:
        change(case, disease)
    world = {
        "болезни_обычные": {
            "Kai": disease,
            "Neighbour": {"что": "private notes"},
        },
        "госпиталь": {
            "Kai": {"случай": case, "история": ["private notes"]},
            "Iris": {"история": ["private notes"]},
            "Neighbour": {"случай": "private notes"},
            "—врач": {"имя": "private notes"},
        },
    }
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE gm_parties SET world=?", (json.dumps(world),))
    return source


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_import_resumes_without_rebilling_on_another_heroes_turn(tmp_path, locale):
    source = classic(tmp_path)
    dest = tmp_path / "import.db"
    before = source.read_bytes()
    preview = transfer(source, dest, "p", "port", with_health=True)
    assert (
        not dest.exists()
        and preview["active_illnesses"] == preview["hospital_stays"] == 1
    )
    assert "private" not in str(preview) and preview["intensive_care"] == 0
    report = transfer(source, dest, "p", "port", with_health=True, apply=True)
    assert report == preview | {"applied": True} and before == source.read_bytes()
    with closing(sqlite3.connect(dest)) as db:
        raw = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
        assert "private" not in raw and "Neighbour" not in raw
    client = connect(dest, locale)
    try:
        patient = client.game_state("port", "Kai")
        assert patient["clinic"]["wait"]["minutes"] == 2
        assert patient["ward"]["fee"] == 1480
        assert patient["simulation"]["disease"] == {
            "что": "грипп",
            "стадия": "остро",
            "с": 2,
            "тяжесть": 2,
        }
        assert "travel" not in patient["actions"] and patient["coins"] == 3
        other = client.game_state("port", "Iris")
        assert not other["simulation"]["ward"] and not other["simulation"]["disease"]
        move(client, "Iris", "wait 1m")
    finally:
        client._gm().db.close()
    client = connect(dest, locale)
    try:
        assert client.game_state("port", "Kai")["clinic"]["wait"]["minutes"] == 1
        move(client, "Iris", "wait 1m")
        after = client.game_state("port", "Kai")
        assert after["coins"] == 3 and not after["simulation"]["debt"]
        assert after["hp"] == 12 and not after["simulation"]["ward"]
        assert not after["simulation"]["disease"] and "travel" in after["actions"]
        client._gm().rewind("port", after["revision"])
        assert client.game_state("port", "Kai")["ward"] == patient["ward"]
    finally:
        client._gm().db.close()


@pytest.mark.parametrize(
    "lang,label",
    [
        ("en", "Intensive care"),
        ("ru", "Реанимация"),
        ("ja", "集中治療室"),
        ("zh", "重症监护室"),
    ],
)
def test_imported_intensive_care_modifies_only_patient_checks(tmp_path, lang, label):
    source = classic(tmp_path, kind="реанимация")
    dest = tmp_path / "game.db"
    report = transfer(source, dest, "p", "port", with_health=True, apply=True)
    assert report["intensive_care"] == 1
    client = connect(dest, lang)
    game = client._gm()

    def modifier(who, trait):
        return json.loads(game.gm_check("port", who, trait))["result"]["modifier"]

    try:
        assert modifier("Kai", "body") == -5
        assert modifier("Kai", "agility") == -4
        assert modifier("Kai", "mind") == -2
        assert modifier("Iris", "body") == 0
        state = client.game_state("port", "Kai")
        assert label in state["clinic"]["status"]
        assert any(label in row for row in state["hero"]["state"])
        move(client, "Kai", "wait 2m")
        assert modifier("Kai", "body") == modifier("Kai", "agility") == 0
    finally:
        game.db.close()


@pytest.mark.parametrize("stage", ["хроника", "затихает"])
def test_existing_condition_is_not_cleared_before_discharge(tmp_path, stage):
    def change(case, disease):
        case.update({"с": NOW, "до": NOW + 2880})

    source = classic(tmp_path, stage=stage, change=change)
    dest = tmp_path / "game.db"
    transfer(source, dest, "p", "port", with_health=True, apply=True)
    client = connect(dest, "en")
    try:
        move(client, "Iris", "wait 24")
        state = client.game_state("port", "Kai")
        assert state["simulation"]["disease"]["стадия"] == stage
        assert state["clinic"]["wait"]["minutes"] == 1440
        move(client, "Kai", "wait 24")
        assert not client.game_state("port", "Kai")["simulation"]["disease"]
    finally:
        client._gm().db.close()


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("stay", "вид", "unrecognized"),
        ("stay", "с", NOW + 1),
        ("stay", "с", NOW - 1),
        ("stay", "до", NOW),
        ("stay", "до", NOW + 30 * 1440 + 2),
        ("stay", "счёт", -10),
        ("stay", "счёт", False),
        ("case", "что", " "),
        ("case", "стадия", "unrecognized"),
        ("case", "с", 4),
        ("case", "тяжесть", True),
        ("case", "тяжесть", 4),
    ],
)
def test_bad_health_is_ignored_by_default_and_stops_explicit_import(
    tmp_path, section, key, value
):
    def change(case, disease):
        (case if section == "stay" else disease)[key] = value

    source = classic(tmp_path, change=change)
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "port", with_health=True, apply=True)
    assert not dest.exists()
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "port", with_health=1, apply=True)
    assert not dest.exists()
    report = transfer(source, dest, "p", "port", apply=True)
    assert report["active_illnesses"] == report["hospital_stays"] == 0
    with closing(sqlite3.connect(dest)) as db:
        raw = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
        assert "private" not in raw and "грипп" not in raw
        assert not json.loads(raw)["heroes"]["Kai"].get("ward")


def test_import_skips_hospitalized_turns_without_erasing_order(tmp_path):
    source = classic(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        ALTER TABLE gm_parties ADD COLUMN combat INTEGER DEFAULT 1;
        ALTER TABLE gm_parties ADD COLUMN turn_order TEXT DEFAULT '["Kai","Iris","Fog"]';
        ALTER TABLE gm_parties ADD COLUMN whose_turn TEXT DEFAULT 'Kai';
        CREATE TABLE gm_enemies(party_key TEXT,name TEXT,hp INTEGER,hp_max INTEGER);
        INSERT INTO gm_enemies VALUES ('p','Fog',10,10);
        """)
    dest = tmp_path / "game.db"
    transfer(source, dest, "p", "port", with_health=True, apply=True)
    client = connect(dest, "en")
    try:
        state = client.game_state("port", "Iris")
        assert state["turn_order"] == ["Kai", "Iris", "Fog"]
        assert state["initiative"] == ["Iris", "Fog"]
    finally:
        client._gm().db.close()


def test_import_unadmitted_illness_keeps_day_and_chronic_quote(tmp_path):
    source = classic(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        world = json.loads(db.execute("SELECT world FROM gm_parties").fetchone()[0])
        del world["госпиталь"]
        world["болезни_обычные"]["Kai"].update({"стадия": "инкубация", "с": 3})
        world["болезни_обычные"]["Iris"] = {
            "что": "простуда",
            "стадия": "хроника",
            "с": 1,
            "тяжесть": 3,
        }
        db.execute("UPDATE gm_parties SET world=?", (json.dumps(world),))
    dest = tmp_path / "game.db"
    report = transfer(source, dest, "p", "port", with_health=True, apply=True)
    assert report["active_illnesses"] == 2 and report["hospital_stays"] == 0
    client = connect(dest, "en")
    try:
        patient = client.game_state("port", "Iris")
        assert patient["clinic"]["actions"][0]["price"] == 2400
        move(client, "Iris", "wait 1060m")
        assert (
            client.game_state("port", "Kai")["simulation"]["disease"]["стадия"]
            == "инкубация"
        )
        move(client, "Iris", "wait 1m")
        assert (
            client.game_state("port", "Kai")["simulation"]["disease"]["стадия"]
            == "остро"
        )
        move(client, "Kai", "clinic", what="hospital")
        assert not client.game_state("port", "Kai")["simulation"]["disease"]
        assert (
            client.game_state("port", "Iris")["simulation"]["disease"]["стадия"]
            == "хроника"
        )
    finally:
        client._gm().db.close()
