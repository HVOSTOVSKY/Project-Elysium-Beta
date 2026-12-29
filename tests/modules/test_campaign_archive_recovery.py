"""Archive gaps must not hide older public events or repeat a cursor."""

import json
import shutil

import pytest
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
