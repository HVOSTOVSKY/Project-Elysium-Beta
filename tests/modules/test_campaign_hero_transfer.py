"""Continue a reviewed character sheet without importing the player's account."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_employment import opened, view
from test_campaign_transfer import prepare

from tools.import_campaign import transfer


def legacy(tmp_path):
    src = prepare(tmp_path)
    with closing(sqlite3.connect(src)) as db, db:
        db.executescript("""
        ALTER TABLE gm_heroes ADD COLUMN backstory TEXT NOT NULL DEFAULT '';
        ALTER TABLE gm_heroes ADD COLUMN pose TEXT NOT NULL DEFAULT '';
        ALTER TABLE gm_heroes ADD COLUMN aka TEXT NOT NULL DEFAULT '';
        UPDATE gm_heroes SET backstory='Chart maker',pose='At the helm' WHERE name='Iris';
        UPDATE gm_heroes SET aka='Ash, Ray, ASH, kai',pose='On watch' WHERE name='Kai';
        UPDATE gm_heroes SET backstory='Offstage',aka='HiddenName' WHERE party_key='other';
        """)
        db.execute(
            "UPDATE gm_heroes SET backstory=? WHERE name='Kai'", ("North\r\nSouth",)
        )
    return src


def edit(gm, who, **data):
    response = gm.panel_action(
        "bay", view(gm, who)["revision"], "edit", {"hero": who, **data}
    )
    assert "error" not in response


@pytest.mark.parametrize("lang", ["en", "ru", "zh", "ja"])
def test_reviewed_details_and_handoff_after_restart(tmp_path, lang):
    source = legacy(tmp_path)
    original = source.read_bytes()
    dest = tmp_path / "game.db"
    preview = transfer(source, dest, "p", "bay", with_hero_details=True)
    assert (
        not dest.exists()
        and preview["backstories"] == preview["former_names"] == preview["poses"] == 2
    )
    assert all(
        x not in json.dumps(preview)
        for x in ("Chart maker", "North", "On watch", "Ash")
    )
    report = transfer(source, dest, "p", "bay", with_hero_details=True, apply=True)
    assert preview | {"applied": True} == report
    with opened(tmp_path, lang) as gm:
        state = gm._read("bay")
        assert all(
            x not in str(state)
            for x in ("personal", "Offstage", "HiddenName", "private-id")
        )
        assert state["backstory"] == "Chart maker" and state["pose"] == "At the helm"
        hero = state["heroes"]["Kai"]
        assert hero["backstory"] == "North South" and hero["pose"] == "On watch"
        assert hero["aka"] == "Ash, Ray"
        edit(gm, "Kai", op="rename", first="Jay")
        edit(gm, "Jay", op="rename", first="Ray")
    with opened(tmp_path, lang) as gm:
        state = gm._read("bay")
        assert state["heroes"]["Ray"]["aka"] == "Ash, Kai, Jay"
        assert state["heroes"]["Ray"]["backstory"] == "North South"
        assert not state.get("aka")
        phrase = {
            "en": "Give Ash: wire",
            "ru": "Передать Ash: wire",
            "zh": "交给Ash：wire",
            "ja": "Ashに渡す：wire",
        }[lang]
        reply = json.loads(gm.play("bay", phrase, state["turn"], hero="Iris"))
        assert reply.get("revision") == state["turn"] + 1, reply.get("error")
        assert view(gm, "Ray")["bag"]["wire"] == 1
        assert view(gm, "Iris")["bag"]["wire"] == 1
    assert source.read_bytes() == original


def test_details_are_opt_in_and_old_columns_optional(tmp_path):
    source = legacy(tmp_path)
    dest = tmp_path / "game.db"
    report = transfer(
        source, dest, "p", "bay", with_scene=True, with_characters=True, apply=True
    )
    assert report["backstories"] == report["former_names"] == report["poses"] == 0
    with opened(tmp_path) as gm:
        assert all(
            x not in str(gm._read("bay"))
            for x in ("Chart maker", "On watch", "Ash", "North")
        )
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("ALTER TABLE gm_heroes DROP COLUMN aka")
    preview = transfer(source, dest, "p", "port", with_hero_details=True)
    assert preview["former_names"] == 0 and preview["backstories"] == 2


@pytest.mark.parametrize(
    "field,value",
    [
        ("backstory", "b" * 2001),
        ("pose", "p" * 161),
        ("aka", "a" * 41),
        ("backstory", "bad\x00record"),
        ("aka", "ok, bad\x01name"),
    ],
)
def test_invalid_details_do_not_create_target(tmp_path, field, value):
    source = legacy(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(f"UPDATE gm_heroes SET {field}=? WHERE name='Kai'", (value,))
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "bay", with_hero_details=True, apply=True)
    assert not dest.exists()


def test_multiple_renames_and_ambiguous_recipient(tmp_path):
    transfer(prepare(tmp_path), tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        edit(gm, "Kai", op="rename", first="Sky")
        edit(gm, "Sky", op="rename", first="Jay")
        assert gm._read("bay")["heroes"]["Jay"]["aka"] == "Kai, Sky"
        edit(gm, "Iris", op="text", field="aka", value="Kai")
        state = gm._read("bay")
        assert gm.local_command(state, "Give Kai: wire") == "handoff invalid"
        edit(gm, "Jay", op="text", field="aka", value="-")
        state = gm._read("bay")
        assert gm.local_command(state, "Give Sky: wire") == "handoff invalid"
        assert not state["heroes"]["Jay"].get("former_names")


def test_full_length_biography_can_still_be_edited(tmp_path):
    transfer(prepare(tmp_path), tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        story = "S" * 2000
        gm.gm_backstory("bay", "Kai", story)
        assert gm._read("bay")["heroes"]["Kai"]["backstory"] == story
        edit(gm, "Kai", op="text", field="backstory", value="Z" * 2000)
        assert gm._read("bay")["heroes"]["Kai"]["backstory"] == "Z" * 2000


def fight(tmp_path):
    source = legacy(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        ALTER TABLE gm_parties ADD COLUMN combat INTEGER DEFAULT 1;
        ALTER TABLE gm_parties ADD COLUMN round_no INTEGER DEFAULT 4;
        ALTER TABLE gm_parties ADD COLUMN turn_order TEXT DEFAULT '["Ash","Iris"]';
        ALTER TABLE gm_parties ADD COLUMN whose_turn TEXT DEFAULT 'Ash';
        CREATE TABLE gm_enemies(party_key TEXT,name TEXT,hp INTEGER,hp_max INTEGER);
        INSERT INTO gm_enemies VALUES('p','Guard',4,8);
        """)
    return source


def test_import_reconnects_a_renamed_fighter(tmp_path):
    source = fight(tmp_path)
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "bay", apply=True)
    assert not dest.exists()
    preview = transfer(source, dest, "p", "bay", with_hero_details=True)
    assert preview["relinked_fighters"] == 1 and not preview["combat_closed"]
    transfer(source, dest, "p", "bay", with_hero_details=True, apply=True)
    with opened(tmp_path) as gm:
        world = gm._read("bay")
        assert (
            world["initiative"] == ["Kai", "Iris", "Guard"] and world["round_no"] == 4
        )
        gm.gm_turn("bay")
    with opened(tmp_path) as gm:
        assert gm._read("bay")["initiative"] == ["Iris", "Guard", "Kai"]


@pytest.mark.parametrize(
    "update",
    [
        "UPDATE gm_heroes SET aka='Ash' WHERE name='Iris'",
        "UPDATE gm_heroes SET name='Ash' WHERE name='Iris'",
        "UPDATE gm_parties SET whose_turn='Unknown'",
        'UPDATE gm_parties SET turn_order=\'["Ash","Ray"]\'',
        "UPDATE gm_parties SET combat=3",
    ],
)
def test_unknown_and_ambiguous_seats_block_the_whole_import(tmp_path, update):
    source = fight(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(update)
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "bay", with_hero_details=True, apply=True)
    assert not dest.exists()


def test_party_can_resume_after_every_hero_was_knocked_out(tmp_path):
    source = fight(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        ALTER TABLE gm_heroes ADD COLUMN condition TEXT DEFAULT 'нокаут';
        UPDATE gm_heroes SET hp=0;
        UPDATE gm_heroes SET condition='мёртв' WHERE name='Kai';
        UPDATE gm_parties SET turn_order='["Kai","Iris"]', whose_turn='Iris';
        """)
    report = transfer(source, tmp_path / "game.db", "p", "bay", apply=True)
    assert report["combat_closed"] and report["relinked_fighters"] == 0
    with opened(tmp_path) as gm:
        world = gm._read("bay")
        assert not world["initiative"] and not world["round_no"]
        assert world["heroes"]["Kai"]["dead"] and not world["dead"]
        assert world["enemies"]["Guard"]["hp"] == 4
        assert "death_save" in view(gm)["actions"]
        gm.gm_death_save("bay", "Iris")
        assert gm._read("bay")["death_saves"]["dice"]


@pytest.mark.parametrize(("who", "other"), [("Iris", "Kai"), ("Kai", "Iris")])
def test_renaming_hero_keeps_note_owner_and_prevents_duplicate(tmp_path, who, other):
    transfer(legacy(tmp_path), tmp_path / "game.db", "p", "bay", apply=True)
    note = f"{who} found a compass"
    with opened(tmp_path) as gm:
        gm.gm_note("bay", note, who)
        gm.gm_note("bay", note, other)
        gm.gm_note("bay", note)
        before = gm._read("bay")["notes"]
        assert [n["subject"] for n in before] == [who, other, ""]
        edit(gm, who, op="rename", first="Sky")
    with opened(tmp_path) as gm:
        renamed = gm._read("bay")["notes"]
        assert renamed == [dict(before[0], subject="Sky"), *before[1:]]
        gm.rewind("bay", view(gm, "Sky")["revision"], steps=1)
        assert gm._read("bay")["notes"] == before
        edit(gm, who, op="rename", first="Sky")
        gm.gm_note("bay", note, "Sky")
        assert gm._read("bay")["notes"] == renamed


@pytest.mark.parametrize("op", ["race", "racetf"])
@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_padded_ancestry_does_not_break_the_character_panel(tmp_path, op, lang):
    transfer(legacy(tmp_path), tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path, lang) as gm:
        edit(gm, "Kai", op=op, value=" elf ", pace="медленно")
    with opened(tmp_path, lang) as gm:
        current = view(gm, "Kai")
        assert gm.panel_view(current, current)["hero_details"]
        if op == "racetf":
            for _ in range(3):
                edit(gm, "Kai", op="racectl", value="+1")
        assert view(gm, "Kai")["race"] == "elf"
        assert view(gm, "Iris").get("race", "human") == "human"
        edit(gm, "Kai", op="racectl", value="прежнее")
        assert view(gm, "Kai")["race"] == "human"


def test_previously_stored_ancestry_can_resume_and_rewind_without_rewriting_on_read(tmp_path):
    dest = tmp_path / "game.db"
    transfer(legacy(tmp_path), dest, "p", "bay", apply=True)
    with closing(sqlite3.connect(dest)) as db, db:
        doc = json.loads(db.execute("SELECT world FROM gm_campaign").fetchone()[0])
        doc["race"] = " elf "
        doc["previous_race"] = " human "
        doc["heroes"]["Kai"]["transition"] = {
            "to": " android ", "stage": 2, "pace": 1, "days": 0, "paused": False
        }
        raw = json.dumps(doc)
        db.execute("UPDATE gm_campaign SET world=?", (raw,))
    with opened(tmp_path) as gm:
        for who in ("Iris", "Kai"):
            state = view(gm, who)
            assert gm.panel_view(state, state)["hero_details"]
        assert gm.db.execute("SELECT world FROM gm_campaign").fetchone()[0] == raw
        edit(gm, "Kai", op="racectl", value="+1")
        assert view(gm, "Kai")["race"] == "android"
        gm.rewind("bay", view(gm, "Kai")["revision"])
        assert view(gm, "Kai")["transition"]["to"] == "android"
        edit(gm, "Iris", op="racectl", value="прежнее")
        assert view(gm, "Iris")["race"] == "human"
