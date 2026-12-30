"""Archive gaps must not hide older public events or repeat a cursor."""

import json
import shutil
import sqlite3
from contextlib import closing

import pytest
from test_campaign_restore_points import damage, records
from test_campaign_resume import open_party


@pytest.fixture(scope="module")
def voyage(tmp_path_factory):
    directory = tmp_path_factory.mktemp("voyage")
    with open_party(directory) as (gm, _):
        gm.gm_create("bay", "Port", "Pilot", "Iris")
        for turn in range(1, 91):
            action = "gm_note" if turn == 3 else f"Row {turn}"
            result = gm._resolve_turn(
                "bay", "look", turn - 1, player_text=action, narrate=False
            )
            assert json.loads(result)["revision"] == turn
        assert gm.db.execute("SELECT count(*) FROM gm_journal").fetchone()[0] == 30
    return directory / "party.db"


def replace(gm, turn, entry):
    assert (
        gm.db.execute(
            "UPDATE gm_journal SET entry=? WHERE scope='default' AND campaign='bay' AND turn=?",
            (entry, turn),
        ).rowcount
        == 1
    )


def rows(gm):
    return [
        tuple(r)
        for r in gm.db.execute(
            "SELECT turn, CAST(entry AS BLOB) FROM gm_journal ORDER BY turn"
        )
    ]


@pytest.mark.parametrize("raw", ["{", "[]", "null", b"\xff", "[" * 2000, "{}"])
def test_gaps_larger_than_a_page_preserve_older_events_across_restart(
    tmp_path, voyage, raw
):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        for turn in range(9, 29):
            replace(gm, turn, raw)
        gm.db.commit()
        before = rows(gm)
    with open_party(tmp_path) as (gm, _):
        page = gm.journal_page("bay", 38, 90)
        assert [r["turn"] for r in page["entries"]] == [
            *range(37, 28, -1),
            *range(8, 2, -1),
        ]
        last = page["entries"][-1]
        assert last["action"] == "gm_note" and last["spoken"]
        assert page["before"] == 3
        final = gm.journal_page("bay", page["before"], 90)
        assert [r["turn"] for r in final["entries"]] == [2, 1]
        assert final["before"] == 0
        assert rows(gm) == before


@pytest.mark.parametrize(
    "change",
    [
        {"turn": 300},
        {"turn": 21.0},
        {"turn": 20},
        {"action": ["bad"]},
        {"action": "gm_note"},
        {"text": {}},
        {"actor": ["Kai"]},
    ],
)
def test_only_well_formed_public_rows_can_advance_a_cursor(tmp_path, voyage, change):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        replace(
            gm,
            21,
            json.dumps({"turn": 21, "action": "look", "text": "unavailable"} | change),
        )
        gm.db.commit()
        page = gm.journal_page("bay", 36, 90)
        assert [r["turn"] for r in page["entries"]] == [*range(35, 21, -1), 20]
        assert "unavailable" not in str(page) and page["before"] == 20


def test_hidden_rows_at_end_do_not_create_an_empty_page(tmp_path, voyage):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        replace(gm, 1, json.dumps({"turn": 1, "action": "gm_note", "text": "private"}))
        gm.db.commit()
        page = gm.journal_page("bay", 17, 90)
        assert len(page["entries"]) == 15
        assert page["before"] == 0
        assert gm.journal_page("bay", 2, 90)["entries"] == []
        assert gm.journal_page("bay", 2, 89) == {"error": "stale"}


def test_old_entry_cannot_supply_a_panel_caption(tmp_path, voyage):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        entry = {
            "turn": 1,
            "action": "look",
            "text": "The pier",
            "caption": "obsolete title",
        }
        replace(gm, 1, json.dumps(entry))
        gm.db.commit()
        page = gm.journal_page("bay", 2, 90)
        assert page["entries"] == [{"turn": 1, "action": "look", "text": "The pier"}]


@pytest.mark.parametrize(
    "change",
    [
        {"action": "Go \ud800"},
        {"text": "\udfff"},
        {"actor": "Iris\ud800"},
    ],
)
def test_unencodable_entry_cannot_block_older_pages(tmp_path, voyage, change):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        replace(
            gm, 21, json.dumps({"turn": 21, "action": "look", "text": "Pier"} | change)
        )
        replace(
            gm,
            20,
            json.dumps(
                {"turn": 20, "action": "Sail 🚢", "text": "港", "actor": "Ирис"}
            ),
        )
        gm.db.commit()
        before = rows(gm)
    with open_party(tmp_path) as (gm, web):
        page = web.game_journal("bay", 36, 90)
        json.dumps(page, ensure_ascii=False).encode("utf-8")
        assert [r["turn"] for r in page["entries"]] == [*range(35, 21, -1), 20]
        assert page["entries"][-1] == {
            "turn": 20,
            "action": "Sail 🚢",
            "text": "港",
            "actor": "Ирис",
        }
        assert page["before"] == 20
        assert web.game_journal("bay", 20, 90)["entries"][0]["turn"] == 19
        assert rows(gm) == before


@pytest.mark.parametrize(
    "action,detail,label",
    [
        ("gm_hero", {"name": "Jo\ud800"}, "roster"),
        ("gm_turn", ["Jo\udc00"], "order_updated"),
        ("gm_place", {"Pier\udfff": {}}, "gm_place"),
    ],
)
def test_invalid_embedded_name_keeps_event_and_sheet_readable(
    tmp_path, voyage, action, detail, label
):
    shutil.copyfile(voyage, tmp_path / "party.db")
    query = "SELECT CAST(world AS BLOB) FROM gm_campaign WHERE campaign='bay'"
    with open_party(tmp_path) as (gm, _):
        world = json.loads(gm.db.execute(query).fetchone()[0])
        world["last"] = json.dumps(detail)
        row = {"action": action, "text": world["last"]}
        world["history"][-1] = {"turn": 90, **row}
        original = json.dumps(world)
        gm.db.execute(
            "UPDATE gm_campaign SET world=? WHERE campaign='bay'", (original,)
        )
        replace(gm, 21, json.dumps({"turn": 21, **row}))
        gm.db.commit()
        archive = rows(gm)
    with open_party(tmp_path) as (gm, web):
        sheet = web.game_state("bay")
        chat = web.game_history("bay")
        card = json.loads(gm.gm_state("bay"))
        for view in (sheet, chat, card):
            assert "error" not in view
            json.dumps(view, ensure_ascii=False).encode("utf-8")
        fallback = gm.lines["panel"]["timeline"][label]
        for turn in (90, 21):
            page = web.game_journal("bay", turn + 1, 90)
            assert page["entries"][0]["turn"] == turn
            assert page["entries"][0]["text"] == fallback
        assert gm.db.execute(query).fetchone()[0] == original.encode()
        assert rows(gm) == archive


def test_unicode_names_and_literal_player_text_survive_archive_gaps(tmp_path, voyage):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, web):
        name = "Jo 🚢"
        detail = json.dumps({"name": name})
        for turn in range(3, 27):
            replace(
                gm, turn, json.dumps({"turn": turn, "action": "look", "text": "\udfff"})
            )
        player = {"turn": 2, "action": "gm_hero", "text": r"literal \ud800"}
        replace(gm, 2, json.dumps({"minute": 30, **player}))
        replace(gm, 1, json.dumps({"turn": 1, "action": "gm_hero", "text": detail}))
        gm.db.commit()
        page = web.game_journal("bay", 27, 90)
        assert page["before"] == 0
        reply, update = page["entries"]
        assert reply == player
        assert update["turn"] == 1
        assert update["text"] == gm.lines["panel"]["timeline"]["roster_name"].format(
            name=name
        )


@pytest.mark.parametrize("field", ["text", "action", "actor", "minute", "resolved"])
def test_rewind_stops_at_the_first_conflicting_archive_entry(tmp_path, voyage, field):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        point = json.loads(dict(records(gm))[88])
        oldest = point["history"][0]
        assert oldest["turn"] == 28
        if field == "resolved":
            del oldest[field]
        else:
            oldest[field] = 59 if field == "minute" else "Other"
        damage(gm, 88, json.dumps(point))
        saved = gm._read_snapshot("bay")[0], records(gm), rows(gm)
    with open_party(tmp_path) as (gm, web):
        for replacement in (None, "look"):
            with pytest.raises(ValueError, match="no matching snapshot"):
                gm.rewind("bay", 90, replacement, steps=3)
            assert (gm._read_snapshot("bay")[0], records(gm), rows(gm)) == saved
        assert [r["revision"] for r in gm.snapshots("bay", 90)] == [90, 89]
        assert web.game_state("bay")["can_undo"]
        gm.rewind("bay", 90, steps=2)
    with open_party(tmp_path) as (gm, web):
        assert not web.game_state("bay")["can_undo"]
        assert rows(gm) == saved[2][:-2]
        assert gm.journal_page("bay", 29, 91)["entries"][0]["action"] == "Row 28"


@pytest.mark.parametrize("raw", [b"\xff", "{", "null", "[" * 2000])
def test_rewind_cannot_erase_an_unreadable_archive_entry(tmp_path, voyage, raw):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, web):
        replace(gm, 30, raw)
        gm.db.commit()
        saved = gm._read_snapshot("bay")[0], records(gm), rows(gm)
        with pytest.raises(ValueError, match="no matching snapshot"):
            gm.rewind("bay", 90)
        assert (gm._read_snapshot("bay")[0], records(gm), rows(gm)) == saved
        assert not web.game_state("bay")["can_undo"]
        assert web.game_journal("bay", 31, 90)["entries"][0]["turn"] == 29


def test_rewind_restores_a_private_note_without_publishing_it(tmp_path):
    with open_party(tmp_path) as (gm, _):
        gm.gm_create("bay", "Port", "Pilot", "Iris")
        assert json.loads(gm.gm_note("bay", "Hidden map"))["revision"] == 1
        for n in range(1, 61):
            assert json.loads(gm.gm_act("bay", "look", n))["revision"] == n + 1
        assert not rows(gm)
    with open_party(tmp_path) as (gm, web):
        gm.rewind("bay", 61)
        assert gm._read("bay")["history"][0]["action"] == "gm_note"
        assert web.game_journal("bay", 2, 62)["entries"] == []
        assert not rows(gm)


def test_rewind_requires_the_archived_copy_of_a_visible_event(tmp_path, voyage):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, web):
        gm.db.execute("DELETE FROM gm_journal WHERE turn=30")
        gm.db.commit()
        saved = gm._read_snapshot("bay")[0], records(gm), rows(gm)
        with pytest.raises(ValueError, match="no matching snapshot"):
            gm.rewind("bay", 90, "look")
        assert (gm._read_snapshot("bay")[0], records(gm), rows(gm)) == saved
        assert not web.game_state("bay")["can_undo"]


@pytest.mark.parametrize("turn", [31, 90, 102])
def test_rewind_never_prunes_an_archive_overlapping_live_turns(tmp_path, voyage, turn):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        entry = {"turn": turn, "action": "look", "text": "A different branch"}
        gm.db.execute(
            "INSERT INTO gm_journal VALUES('default', 'bay', ?, ?)",
            (turn, json.dumps(entry)),
        )
        gm.db.commit()
        saved = gm._read_snapshot("bay")[0], records(gm), rows(gm)
    with open_party(tmp_path) as (gm, web):
        with pytest.raises(ValueError, match="no matching snapshot"):
            gm.rewind("bay", 90)
        assert (gm._read_snapshot("bay")[0], records(gm), rows(gm)) == saved
        assert not web.game_state("bay")["can_undo"]


@pytest.mark.parametrize("replacement", [None, "look"])
def test_archive_repaired_after_validation_survives_a_concurrent_rewind(
    tmp_path, voyage, replacement, monkeypatch
):
    database = tmp_path / "party.db"
    shutil.copyfile(voyage, database)
    with open_party(tmp_path) as (gm, _):
        chain = gm._chain
        before = gm._read_snapshot("bay")[0], records(gm)
        archive = rows(gm)
        repaired = json.loads(archive[-1][1])
        repaired["text"] = "Recovered entry"
        raw = json.dumps(repaired)

        def concurrent_repair(key, current):
            yield from chain(key, current)
            with closing(sqlite3.connect(database)) as writer, writer:
                writer.execute("UPDATE gm_journal SET entry=? WHERE turn=30", (raw,))

        monkeypatch.setattr(gm, "_chain", concurrent_repair)
        with pytest.raises(ValueError, match="stale"):
            gm.rewind("bay", 90, replacement)
        assert not gm.db.in_transaction
    with open_party(tmp_path) as (gm, web):
        assert (gm._read_snapshot("bay")[0], records(gm)) == before
        assert rows(gm) == [*archive[:-1], (30, raw.encode())]
        assert not web.game_state("bay")["can_undo"]
